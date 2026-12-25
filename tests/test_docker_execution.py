import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.docker_execution import _extract_pytest_result, _run_container, execute_sandboxed_test
from app.sandbox_runner import RESULT_MARKER


class DockerExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = Path(self.temp_dir.name) / "repo"
        self.repository.mkdir()
        self.addCleanup(self.temp_dir.cleanup)

    def test_subprocess_output_uses_utf8_replacement_for_invalid_bytes(self):
        command = [
            sys.executable,
            "-c",
            "import os; os.write(1, b'prefix\\x81suffix'); os.write(2, 'café ☃'.encode('utf-8'))",
        ]

        completed = _run_container(command, timeout=10)

        self.assertEqual(completed.stdout, "prefix\ufffdsuffix")
        self.assertEqual(completed.stderr, "café ☃")

    @patch("app.docker_execution.subprocess.run")
    def test_docker_subprocess_requests_explicit_utf8_replacement(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=0, stdout="", stderr=""
        )

        _run_container(["docker", "version"], timeout=10)

        self.assertEqual(mock_run.call_args.kwargs["encoding"], "utf-8")
        self.assertEqual(mock_run.call_args.kwargs["errors"], "replace")

    def test_extracts_machine_readable_pytest_result_without_leaking_marker(self):
        payload = (
            '{"schema_version":1,"pytest_started":true,"case_count":1,'
            '"cases":[{"file":"../tmp/test_generated.py","name":"test_example",'
            '"outcome":"failed"}],"truncated":false}'
        )
        visible, result = _extract_pytest_result("pytest output\n" + RESULT_MARKER + payload + "\n")
        self.assertEqual(visible, "pytest output\n")
        self.assertEqual(result["cases"][0]["name"], "test_example")

    @patch("app.docker_execution.subprocess.run")
    def test_captures_passed_execution(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=0, stdout="1 passed", stderr=""
        )
        result = execute_sandboxed_test(
            str(self.repository),
            "def test_example():\n    assert True\n",
        )
        self.assertEqual(result["status"], "passed")
        self.assertTrue(result["pytest_started"])
        self.assertEqual(result["exit_code"], 0)
        command = mock_run.call_args.args[0]
        self.assertIn("--network", command)
        self.assertIn("none", command)
        self.assertEqual(mock_run.call_args.kwargs["timeout"], 120)

    @patch("app.docker_execution.subprocess.run")
    def test_reports_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(
            cmd=["docker"], timeout=1, output="partial", stderr="stuck"
        )
        result = execute_sandboxed_test(
            str(self.repository),
            "def test_example():\n    assert True\n",
            timeout_seconds=1,
        )
        self.assertEqual(result["status"], "timed_out")
        self.assertIsNone(result["pytest_started"])
        self.assertEqual(result["stdout"], "partial")

    @patch("app.docker_execution.subprocess.run", side_effect=FileNotFoundError)
    def test_missing_docker_is_infrastructure_error(self, _mock_run):
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertFalse(result["pytest_started"])
        self.assertIn("executable was not found", result["stderr"])

    @patch("app.docker_execution.subprocess.run")
    def test_daemon_unavailable_is_infrastructure_error(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=1, stdout="", stderr="Cannot connect to the Docker daemon"
        )
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertFalse(result["pytest_started"])

    @patch("app.docker_execution.subprocess.run")
    def test_missing_image_is_infrastructure_error(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=125, stdout="", stderr="Unable to find image"
        )
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertEqual(result["infrastructure_stage"], "container_startup")
        self.assertFalse(result["pytest_started"])

    @patch("app.docker_execution.subprocess.run")
    def test_container_start_failure_is_infrastructure_error(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=125, stdout="", stderr="OCI runtime create failed"
        )
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertFalse(result["pytest_started"])

    @patch("app.docker_execution.subprocess.run")
    def test_pytest_assertion_failure_is_test_failure(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=1,
            stdout="FAILED test_generated.py::test_example - AssertionError",
            stderr="1 failed",
        )
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    value = 0\n    assert value == 1\n"
        )
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["pytest_started"])

    @patch("app.docker_execution.subprocess.run")
    def test_logs_are_bounded_and_secrets_redacted(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=1, stdout="api_key=topsecret", stderr="x" * 25_000
        )
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    value = 0\n    assert value == 1\n"
        )
        self.assertNotIn("topsecret", result["stdout"])
        self.assertLessEqual(len(result["stderr"]), 20_000)

    @patch("app.docker_execution.subprocess.run")
    def test_timeout_cleans_up_container(self, mock_run):
        def timeout_after_cidfile(command, **kwargs):
            if command[1] == "run":
                cid_index = command.index("--cidfile")
                Path(command[cid_index + 1]).write_text("a" * 64, encoding="ascii")
                raise subprocess.TimeoutExpired(command, kwargs["timeout"], output="partial")
            return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

        mock_run.side_effect = timeout_after_cidfile
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n", timeout_seconds=1
        )
        self.assertEqual(result["status"], "timed_out")
        self.assertEqual(mock_run.call_count, 2)
        cleanup_command = mock_run.call_args_list[1].args[0]
        self.assertEqual(cleanup_command[:3], ["docker", "rm", "--force"])

    @patch("app.docker_execution.subprocess.run")
    def test_tempfiles_cleaned_after_success(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=0, stdout="1 passed", stderr=""
        )
        execute_sandboxed_test(str(self.repository), "def test_example():\n    assert True\n")
        command = mock_run.call_args.args[0]
        cid_index = command.index("--cidfile")
        self.assertFalse(Path(command[cid_index + 1]).parent.exists())

    @patch("app.docker_execution.subprocess.run")
    def test_tempfiles_cleaned_after_test_failure(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["docker"], returncode=1,
            stdout="FAILED test_generated.py::test_example - AssertionError", stderr="",
        )
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    value = 0\n    assert value == 1\n"
        )
        self.assertEqual(result["status"], "failed")
        command = mock_run.call_args.args[0]
        cid_index = command.index("--cidfile")
        self.assertFalse(Path(command[cid_index + 1]).parent.exists())

    @patch("app.docker_execution.subprocess.run")
    def test_dependency_install_failure_is_not_a_pytest_failure(self, mock_run):
        (self.repository / "requirements.txt").write_text("madeup-package==1.0\n", encoding="utf-8")
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=["docker"], returncode=0, stdout="volume", stderr=""),
            subprocess.CompletedProcess(args=["docker"], returncode=1, stdout="", stderr="No matching distribution"),
            subprocess.CompletedProcess(args=["docker"], returncode=0, stdout="", stderr=""),
        ]
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "dependency_error")
        self.assertFalse(result["pytest_started"])
        self.assertIn("No matching distribution", result["stderr"])
        self.assertEqual(mock_run.call_count, 3)  # create, install, remove volume

    @patch("app.docker_execution.subprocess.run")
    def test_dependency_install_timeout_is_distinct_and_cleans_volume(self, mock_run):
        (self.repository / "requirements.txt").write_text("requests>=2\n", encoding="utf-8")
        def install_timeout_then_cleanup(command, **kwargs):
            if command[1:3] == ["volume", "create"]:
                return subprocess.CompletedProcess(args=command, returncode=0, stdout="volume", stderr="")
            if command[1] == "run":
                cid_index = command.index("--cidfile")
                Path(command[cid_index + 1]).write_text("b" * 64, encoding="ascii")
                raise subprocess.TimeoutExpired(command, kwargs["timeout"], output="partial")
            return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

        mock_run.side_effect = install_timeout_then_cleanup
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "dependency_error")
        self.assertFalse(result["pytest_started"])
        self.assertIn("timed out after 180 seconds", result["stderr"])
        calls = [call.args[0] for call in mock_run.call_args_list]
        self.assertEqual(calls[2][:3], ["docker", "rm", "--force"])
        self.assertEqual(calls[3][:3], ["docker", "volume", "rm"])

    @patch("app.docker_execution.subprocess.run")
    def test_dependency_stage_uses_network_only_for_install_then_none_for_test(self, mock_run):
        (self.repository / "requirements.txt").write_text("requests>=2\n", encoding="utf-8")
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=["docker"], returncode=0, stdout="volume", stderr=""),
            subprocess.CompletedProcess(args=["docker"], returncode=0, stdout="installed", stderr=""),
            subprocess.CompletedProcess(args=["docker"], returncode=0, stdout="1 passed", stderr=""),
            subprocess.CompletedProcess(args=["docker"], returncode=0, stdout="", stderr=""),
        ]
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "passed")
        install_command = mock_run.call_args_list[1].args[0]
        test_command = mock_run.call_args_list[2].args[0]
        self.assertIn("bridge", install_command)
        self.assertIn("none", test_command)
        self.assertIn("--only-binary=:all:", install_command)
        self.assertIn("--network", test_command)
        dependency_mount = next(arg for arg in test_command if "target=/opt/bugrepro-deps" in arg)
        self.assertIn("readonly", dependency_mount)
        self.assertEqual(mock_run.call_args_list[1].kwargs["timeout"], 180)

    @patch("app.docker_execution.subprocess.run")
    def test_malformed_manifest_skips_docker_and_returns_dependency_error(self, mock_run):
        (self.repository / "requirements.txt").write_text("-e .\n", encoding="utf-8")
        result = execute_sandboxed_test(
            str(self.repository), "def test_example():\n    assert True\n"
        )
        self.assertEqual(result["status"], "dependency_error")
        self.assertFalse(result["pytest_started"])
        mock_run.assert_not_called()

    def test_rejects_empty_or_oversized_code(self):
        with self.assertRaises(ValueError):
            execute_sandboxed_test(str(self.repository), " ")
        with self.assertRaisesRegex(ValueError, "too large"):
            execute_sandboxed_test(str(self.repository), "x" * 100_001)


if __name__ == "__main__":
    unittest.main()

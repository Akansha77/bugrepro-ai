import tempfile
import unittest
from pathlib import Path

from app.docker_sandbox import build_dependency_install_command, build_sandbox_command


class DockerSandboxTests(unittest.TestCase):
    def test_command_enforces_container_isolation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repository = root / "repo"
            repository.mkdir()
            test_file = root / "test_generated.py"
            test_file.write_text("def test_example(): pass", encoding="utf-8")

            command = build_sandbox_command(str(repository), str(test_file))
            joined = " ".join(command)

            self.assertEqual(command[:2], ["docker", "run"])
            self.assertIn("--network none", joined)
            self.assertIn("--memory 512m", joined)
            self.assertIn("--cpus 1", joined)
            self.assertIn("--pids-limit 64", joined)
            self.assertIn("--read-only", command)
            self.assertIn("--cap-drop ALL", joined)
            self.assertIn("no-new-privileges", joined)
            self.assertIn("target=/repo,readonly", joined)
            self.assertIn("target=/tmp/test_generated.py,readonly", joined)
            self.assertIn("target=/tmp/bugrepro-runner.py,readonly", joined)
            self.assertIn("PYTHONPATH=/repo:/repo/src", joined)
            self.assertIn("--entrypoint python", joined)
            self.assertEqual(command[-2:], ["/tmp/bugrepro-runner.py", "/tmp/test_generated.py"])

    def test_rejects_missing_repository_or_test(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repository = root / "missing"
            test_file = root / "missing_test.py"
            with self.assertRaises(FileNotFoundError):
                build_sandbox_command(str(repository), str(test_file))

    def test_dependency_install_stage_is_constrained_and_explicitly_networked(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repository = root / "repo"
            repository.mkdir()
            requirement_file = root / "requirements.txt"
            requirement_file.write_text("requests>=2\n", encoding="utf-8")
            command = build_dependency_install_command(
                str(repository), str(requirement_file), "bugrepro-deps-test"
            )
            joined = " ".join(command)
            self.assertIn("--network bridge", joined)
            self.assertIn("--memory 512m", joined)
            self.assertIn("--cpus 1", joined)
            self.assertIn("--pids-limit 64", joined)
            self.assertIn("--read-only", command)
            self.assertIn("--cap-drop ALL", joined)
            self.assertIn("--user 65532:65532", joined)
            self.assertIn("--only-binary=:all:", command)
            self.assertIn("TMPDIR=/tmp", command)
            self.assertIn("size=512m", joined)
            self.assertIn("target=/repo,readonly", joined)
            self.assertNotIn("setup.py", joined)

    def test_sandbox_image_precreates_writable_dependency_target(self):
        dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile.sandbox").read_text(
            encoding="utf-8"
        )
        self.assertIn("mkdir -p /opt/bugrepro-deps", dockerfile)
        self.assertIn("chown 65532:65532 /opt/bugrepro-deps", dockerfile)

    def test_execution_mounts_installed_dependencies_read_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            repository = root / "repo"
            repository.mkdir()
            test_file = root / "test_generated.py"
            test_file.write_text("def test_example(): pass", encoding="utf-8")
            command = build_sandbox_command(
                str(repository), str(test_file), dependency_volume="bugrepro-deps-test"
            )
            joined = " ".join(command)
            self.assertIn("--network none", joined)
            self.assertIn("target=/opt/bugrepro-deps,readonly", joined)
            self.assertIn("PYTHONPATH=/opt/bugrepro-deps:/repo:/repo/src", joined)


if __name__ == "__main__":
    unittest.main()

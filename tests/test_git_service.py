import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.git_service import clone_repository


class GitServiceTests(unittest.TestCase):
    @patch("app.git_service.subprocess.run")
    def test_clone_subprocess_uses_explicit_utf8_replacement(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            args=["git", "clone"], returncode=1, stdout="", stderr="repository not found: café"
        )
        with tempfile.TemporaryDirectory() as workspace:
            with patch("app.git_service.WORKSPACE", Path(workspace)):
                result = clone_repository("example", "repo")

        self.assertFalse(result["success"])
        self.assertIn("café", result["error"])
        self.assertEqual(mock_run.call_args.kwargs["encoding"], "utf-8")
        self.assertEqual(mock_run.call_args.kwargs["errors"], "replace")

    @patch("app.git_service.subprocess.run")
    def test_failed_clone_removes_only_its_partial_destination(self, mock_run):
        def fail_after_creating_destination(command, **_kwargs):
            partial_destination = Path(command[-1])
            partial_destination.mkdir(parents=True)
            (partial_destination / "partial.txt").write_text("partial", encoding="utf-8")
            return subprocess.CompletedProcess(command, 1, "", "remote unavailable")

        mock_run.side_effect = fail_after_creating_destination
        with tempfile.TemporaryDirectory() as workspace:
            with patch("app.git_service.WORKSPACE", Path(workspace)):
                result = clone_repository("example", "repo")
                self.assertFalse(result["success"])
                self.assertEqual(list(Path(workspace).iterdir()), [])

    @patch("app.git_service.subprocess.run", side_effect=subprocess.TimeoutExpired(["git"], 1))
    def test_clone_timeout_returns_clear_error(self, _mock_run):
        with tempfile.TemporaryDirectory() as workspace:
            with patch("app.git_service.WORKSPACE", Path(workspace)):
                result = clone_repository("example", "repo")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "Repository cloning timed out")


if __name__ == "__main__":
    unittest.main()

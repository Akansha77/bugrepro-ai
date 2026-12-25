import unittest
import os
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi import HTTPException

from app.ai_service import AIProviderUnavailableError
from app.main import RepositoryContextRequest, reproduce_repository_bug_endpoint


CLONE_ID = "00000000-0000-0000-0000-000000000001"


class AIWorkflowDiagnosticsTests(unittest.TestCase):
    def _request(self):
        return RepositoryContextRequest(clone_id=CLONE_ID, bug_description="Login fails")

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={
        "files": [{"path": "app/auth.py", "content": "def login(): pass"}],
    })
    @patch("app.main.analyze_bug")
    def test_provider_failure_logs_chained_traceback_without_credentials(
        self, mock_analysis, _context, _is_dir, _exists
    ):
        from app.ai_service import AIProviderUnavailableError

        cause = HTTPError("https://provider.invalid/", 503, "rejected secret-test-key", None, None)
        def fail_analysis(*_args):
            raise AIProviderUnavailableError("Gemini is temporarily unavailable.") from cause

        mock_analysis.side_effect = fail_analysis

        with patch.dict(os.environ, {"GEMINI_API_KEY": "secret-test-key"}):
            with self.assertLogs("app.main", level="ERROR") as captured:
                with self.assertRaises(HTTPException):
                    reproduce_repository_bug_endpoint(self._request())

        logs = "\n".join(captured.output)
        self.assertIn("provider_unavailable", logs)
        self.assertIn("HTTPError", logs)
        self.assertIn("503: rejected [REDACTED]", logs)
        self.assertNotIn("secret-test-key", logs)

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={
        "files": [{"path": "app/auth.py", "content": "def login(): pass"}],
        "file_count": 1,
        "total_characters": 17,
        "truncated": False,
    })
    @patch("app.main.analyze_bug", side_effect=AIProviderUnavailableError("Gemini is temporarily unavailable."))
    def test_reports_analysis_stage_without_changing_http_error(
        self, _analysis, _context, _is_dir, _exists
    ):
        with self.assertLogs("app.main", level="WARNING") as captured:
            with self.assertRaises(HTTPException) as raised:
                reproduce_repository_bug_endpoint(self._request())

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(raised.exception.detail["code"], "provider_unavailable")
        self.assertEqual(raised.exception.detail["message"], "Gemini is temporarily unavailable.")
        self.assertTrue(raised.exception.detail["retryable"])
        self.assertEqual(captured.records[-1].ai_stage, "bug_analysis")

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={
        "files": [{"path": "app/auth.py", "content": "def login(): pass"}],
    })
    @patch("app.main.analyze_bug", return_value={"summary": "s"})
    @patch("app.main.generate_reproduction_test", side_effect=AIProviderUnavailableError(
        "Gemini is temporarily unavailable."
    ))
    def test_reports_test_generation_stage_without_changing_http_error(
        self, _generation, _analysis, _context, _is_dir, _exists
    ):
        with self.assertLogs("app.main", level="WARNING") as captured:
            with self.assertRaises(HTTPException) as raised:
                reproduce_repository_bug_endpoint(self._request())

        self.assertEqual(raised.exception.status_code, 502)
        self.assertEqual(raised.exception.detail["code"], "provider_unavailable")
        self.assertEqual(raised.exception.detail["message"], "Gemini is temporarily unavailable.")
        self.assertTrue(raised.exception.detail["retryable"])
        self.assertEqual(captured.records[-1].ai_stage, "test_generation")


if __name__ == "__main__":
    unittest.main()

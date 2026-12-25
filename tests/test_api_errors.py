import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.ai_service import (
    AIConfigurationError,
    AIProviderAuthError,
    AIProviderRateLimitedError,
    AIProviderUnavailableError,
)
from app.docker_execution import DockerExecutionError
from app.main import (
    RepositoryContextRequest,
    RepositoryTestExecutionRequest,
    build_repository_context_endpoint,
    execute_repository_test_endpoint,
    reproduce_repository_bug_endpoint,
)


CLONE_ID = "00000000-0000-0000-0000-000000000001"


class APIErrorHandlingTests(unittest.TestCase):
    def test_provider_failures_have_distinct_safe_api_categories(self):
        from app.main import _provider_http_exception

        cases = (
            (AIProviderUnavailableError("Temporarily unavailable"), 502, "provider_unavailable", True),
            (AIProviderRateLimitedError("Rate limited"), 429, "provider_rate_limited", True),
            (AIProviderAuthError("Authentication failed"), 502, "provider_auth_error", False),
            (AIConfigurationError("GEMINI_API_KEY is not configured"), 503, "provider_configuration_error", False),
        )
        for error, status, code, retryable in cases:
            with self.subTest(code=code):
                response = _provider_http_exception(error)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.detail["code"], code)
                self.assertEqual(response.detail["message"], str(error))
                self.assertEqual(response.detail["retryable"], retryable)

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.execute_sandboxed_test", return_value={
        "status": "infrastructure_error",
        "pytest_started": False,
        "exit_code": None,
        "stdout": "",
        "stderr": "Docker daemon unavailable",
    })
    def test_execute_endpoint_returns_infrastructure_status(
        self, _execute, _is_dir, _exists
    ):
        result = execute_repository_test_endpoint(
            RepositoryTestExecutionRequest(
                clone_id=CLONE_ID, test_code="def test_x(): pass"
            )
        )
        self.assertEqual(result["execution"]["status"], "infrastructure_error")
        self.assertFalse(result["execution"]["pytest_started"])

    def test_context_endpoint_rejects_invalid_clone_id(self):
        with self.assertRaises(HTTPException) as caught:
            build_repository_context_endpoint(
                RepositoryContextRequest(clone_id="invalid", bug_description="Bug")
            )
        self.assertEqual(caught.exception.status_code, 400)

    @patch("app.main.Path.exists", return_value=False)
    def test_context_endpoint_returns_not_found_for_missing_clone(self, _exists):
        with self.assertRaises(HTTPException) as caught:
            build_repository_context_endpoint(
                RepositoryContextRequest(clone_id=CLONE_ID, bug_description="Bug")
            )
        self.assertEqual(caught.exception.status_code, 404)

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={"files": [{"path": "a.py", "content": "x"}]})
    @patch("app.main.analyze_bug", side_effect=AIConfigurationError("missing key"))
    def test_reproduce_endpoint_reports_missing_ai_configuration(
        self, _analyze, _context, _is_dir, _exists
    ):
        with self.assertRaises(HTTPException) as caught:
            reproduce_repository_bug_endpoint(
                RepositoryContextRequest(clone_id=CLONE_ID, bug_description="Bug")
            )
        self.assertEqual(caught.exception.status_code, 503)

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={"files": [{"path": "a.py", "content": "x"}]})
    @patch("app.main.analyze_bug", return_value={"summary": "s", "likely_root_cause": "r"})
    @patch("app.main.generate_reproduction_test", return_value={
        "test_code": "def test_x(): pass",
        "relevance_status": "relevant",
    })
    @patch("app.main.execute_sandboxed_test", side_effect=DockerExecutionError("Docker unavailable"))
    def test_reproduce_endpoint_reports_docker_unavailable(
        self, _execute, _generate, _analyze, _context, _is_dir, _exists
    ):
        with self.assertRaises(HTTPException) as caught:
            reproduce_repository_bug_endpoint(
                RepositoryContextRequest(clone_id=CLONE_ID, bug_description="Bug")
            )
        self.assertEqual(caught.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()

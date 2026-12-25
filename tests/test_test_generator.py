import json
import unittest
from unittest.mock import patch

from app.ai_service import AIServiceError
from app.test_generator import generate_reproduction_test


class TestGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "files": [
                {
                    "path": "app/auth.py",
                    "content": "def login(user):\n    return None\n",
                },
                {
                    "path": "app/home.py",
                    "content": "def render_home():\n    return 'home'\n",
                },
                {"path": "README.md", "content": "documentation"},
            ],
        }
        self.analysis = {
            "summary": "Login returns no user",
            "likely_root_cause": "The login implementation returns None.",
            "affected_files": [
                {"path": "app/auth.py", "reason": "Contains login implementation."},
            ],
            "evidence": ["login returns None"],
            "confidence": "medium",
        }
        self.test_code = (
            "from app.auth import login as perform_login\n\n"
            "def test_login_returns_user():\n"
            "    user_payload = {'name': 'Mira'}\n"
            "    actual_user = perform_login(user_payload)\n"
            "    assert actual_user is not None\n"
        )
        self.relevance = {
            "status": "relevant",
            "reason": "The test calls the affected login function and checks its result.",
            "code_evidence": "def login(user):",
            "test_evidence": "actual_user = perform_login(user_payload)",
        }

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_accepts_relevant_test_with_different_variable_names(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": self.test_code,
                "rationale": "Checks login result.",
                "target_files": ["app/auth.py", "../outside.py"],
                "relevance": self.relevance,
            }),
        }

        result = generate_reproduction_test(
            "Login succeeds but returns no user",
            self.context,
            self.analysis,
        )

        self.assertEqual(result["framework"], "pytest")
        self.assertEqual(result["test_name"], "test_login_returns_user")
        self.assertEqual(result["status"], "generated_not_run")
        self.assertEqual(result["relevance_status"], "relevant")
        self.assertEqual(result["target_files"], ["app/auth.py"])
        sent_context = mock_ai.call_args.args[1]
        self.assertEqual(len(sent_context["files"]), 2)
        self.assertEqual(sent_context["bug_analysis"], self.analysis)

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_rejects_test_targeting_unrelated_file(self, mock_ai):
        unrelated_code = (
            "from app.home import render_home as render_view\n\n"
            "def test_home_page():\n"
            "    page = render_view()\n"
            "    assert page == 'home'\n"
        )
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": unrelated_code,
                "rationale": "Claims to test login.",
                "target_files": ["app/home.py"],
                "relevance": {
                    **self.relevance,
                    "code_evidence": "def render_home():",
                    "test_evidence": "page = render_view()",
                },
            }),
        }

        result = generate_reproduction_test(
            "Login returns no user",
            self.context,
            self.analysis,
        )

        self.assertEqual(result["relevance_status"], "rejected")
        self.assertIn("do not overlap", result["relevance_reason"])

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_marks_semantically_ambiguous_test_for_review(self, mock_ai):
        ambiguous_code = (
            "def test_login_route():\n"
            "    response = client.get('/login')\n"
            "    assert response.status_code == 200\n"
        )
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": ambiguous_code,
                "rationale": "The route may be related to the login bug.",
                "target_files": ["app/auth.py"],
                "relevance": {
                    "status": "relevant",
                    "reason": "The route behavior might exercise login.",
                    "code_evidence": "def login(user):",
                    "test_evidence": "response = client.get('/login')",
                },
            }),
        }

        result = generate_reproduction_test(
            "Login returns no user",
            self.context,
            self.analysis,
        )

        self.assertEqual(result["relevance_status"], "needs_review")
        self.assertIn("No test identifier", result["relevance_reason"])

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_missing_bug_analysis_needs_review(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": self.test_code,
                "rationale": "Checks login result.",
                "target_files": ["app/auth.py"],
                "relevance": self.relevance,
            }),
        }

        result = generate_reproduction_test(
            "Login returns no user",
            self.context,
        )

        self.assertEqual(result["relevance_status"], "needs_review")

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_rejects_forced_failure_test(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": "def test_bug():\n    assert False\n",
                "rationale": "forced failure",
                "target_files": ["app/auth.py"],
                "relevance": self.relevance,
            }),
        }
        with self.assertRaisesRegex(AIServiceError, "unconditional failing assertion"):
            generate_reproduction_test("Bug", self.context, self.analysis)

    def test_requires_python_source(self):
        with self.assertRaisesRegex(ValueError, "No Python source files"):
            generate_reproduction_test(
                "Bug", {"files": [{"path": "app/main.js", "content": ""}]}
            )

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_rejects_syntax_error(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": "def test_broken(:\n    pass",
                "rationale": "This is malformed.",
                "target_files": [],
            }),
        }
        with self.assertRaisesRegex(AIServiceError, "invalid Python syntax"):
            generate_reproduction_test("Bug", self.context, self.analysis)

    @patch("app.test_generator.analyze_bug_with_ai")
    def test_requires_pytest_function(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "test_code": "def helper():\n    return True",
                "rationale": "Helper only.",
                "target_files": [],
            }),
        }
        with self.assertRaisesRegex(AIServiceError, "pytest test function"):
            generate_reproduction_test("Bug", self.context, self.analysis)


if __name__ == "__main__":
    unittest.main()

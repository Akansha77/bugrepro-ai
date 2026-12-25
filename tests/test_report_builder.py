import unittest
from unittest.mock import patch

from app.report_builder import build_final_report


class ReportBuilderTests(unittest.TestCase):
    def test_combines_analysis_test_execution_and_verification(self):
        report = build_final_report(
            "clone-1",
            "Login fails ",
            {
                "summary": "Login breaks",
                "likely_root_cause": "Returns None",
                "affected_files": [{"path": "app/auth.py", "reason": "Login code"}],
                "evidence": ["The function returns None"],
                "confidence": "medium",
            },
            {
                "framework": "pytest",
                "test_name": "test_login",
                "test_file": "test_bugrepro_generated.py",
                "test_code": "def test_login(): assert False",
                "rationale": "Checks login response",
                "status": "generated_not_run",
            },
            {
                "status": "failed",
                "exit_code": 1,
                "stdout": "AssertionError",
                "stderr": "",
                "duration_seconds": 0.2,
            },
            {
                "status": "reproduced",
                "reason": "Assertion failure",
                "evidence": ["test_login", "AssertionError"],
            },
        )
        self.assertEqual(report["status"], "reproduced")
        self.assertEqual(report["bug_description"], "Login fails")
        self.assertEqual(report["generated_test"]["name"], "test_login")
        self.assertEqual(report["execution"]["exit_code"], 1)
        self.assertEqual(report["verification"]["status"], "reproduced")

    def test_dependency_error_details_survive_final_report(self):
        report = build_final_report(
            "clone-1",
            "Import fails",
            {},
            {},
            {
                "status": "dependency_error",
                "dependency_stage": "installation",
                "pytest_started": False,
                "stderr": "No matching distribution",
            },
            {"status": "inconclusive", "category": "dependency_error"},
        )
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["execution"]["status"], "dependency_error")
        self.assertEqual(report["execution"]["dependency_stage"], "installation")
        self.assertFalse(report["execution"]["pytest_started"])
        self.assertEqual(report["verification"]["category"], "dependency_error")

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={"files": [{"path": "app/x.py", "content": "x"}]})
    @patch("app.main.analyze_bug", return_value={"summary": "s", "likely_root_cause": "r"})
    @patch("app.main.generate_reproduction_test", return_value={
        "test_code": "def test_x(): pass", "test_name": "test_x", "relevance_status": "relevant"
    })
    @patch("app.main.execute_sandboxed_test", return_value={
        "status": "dependency_error", "dependency_stage": "installation",
        "pytest_started": False, "exit_code": None, "stdout": "",
        "stderr": "No matching distribution", "duration_seconds": 1.0,
    })
    def test_reproduce_endpoint_preserves_dependency_error_and_does_not_reproduce(
        self, _execute, _generate, _analyze, _context, _is_dir, _exists
    ):
        from app.main import RepositoryContextRequest, reproduce_repository_bug_endpoint

        response = reproduce_repository_bug_endpoint(RepositoryContextRequest(
            clone_id="00000000-0000-0000-0000-000000000001",
            bug_description="Import fails",
        ))
        self.assertEqual(response["report"]["status"], "inconclusive")
        self.assertEqual(response["report"]["execution"]["status"], "dependency_error")
        self.assertEqual(response["report"]["execution"]["dependency_stage"], "installation")
        self.assertFalse(response["report"]["execution"]["pytest_started"])



    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={"files": [{"path": "app/x.py", "content": "x"}]})
    @patch("app.main.analyze_bug", return_value={"summary": "s", "likely_root_cause": "r"})
    @patch("app.main.generate_reproduction_test", return_value={"test_code": "def test_x(): pass", "test_name": "test_x", "relevance_status": "relevant"})
    @patch("app.main.execute_sandboxed_test", return_value={"status": "passed", "exit_code": 0})
    def test_end_to_end_endpoint_runs_pipeline(
        self, mock_execute, mock_generate, mock_analyze, mock_context,
        mock_is_dir, mock_exists
    ):
        from app.main import RepositoryContextRequest, app, reproduce_repository_bug_endpoint

        request = RepositoryContextRequest(
            clone_id="00000000-0000-0000-0000-000000000001",
            bug_description="Login fails",
        )
        result = reproduce_repository_bug_endpoint(request)

        self.assertEqual(result["report"]["status"], "not_reproduced")
        mock_context.assert_called_once()
        mock_analyze.assert_called_once()
        mock_generate.assert_called_once()
        mock_execute.assert_called_once()
        self.assertIn("/repositories/reproduce", {route.path for route in app.routes})

    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={"files": [{"path": "app/palindrome.py", "content": "def is_palindrome(value): return value == value[::-1]"}]})
    @patch("app.main.analyze_bug", return_value={"summary": "Mixed-case palindrome check fails", "likely_root_cause": "The comparison is case-sensitive"})
    @patch("app.main.generate_reproduction_test", return_value={
        "test_code": "def test_is_palindrome(): assert is_palindrome('Racecar') is True",
        "test_name": "test_is_palindrome",
        "rationale": "Checks the reported mixed-case palindrome behavior.",
        "relevance_status": "relevant",
        "relevance_reason": "The generated test targets the reported palindrome behavior.",
        "relevance_evidence": ["def is_palindrome(value):", "assert is_palindrome('Racecar') is True"],
    })
    @patch("app.main.execute_sandboxed_test", return_value={
        "status": "failed",
        "pytest_started": True,
        "exit_code": 1,
        "stdout": (
            "FAILED test_generated.py::test_is_palindrome - assert False is True\n"
                    ">       assert is_palindrome('Racecar') is True\n"
            "AssertionError: assert False is True\n"
            "E + where False = is_palindrome('Racecar')"
        ),
        "stderr": "",
        "duration_seconds": 0.1,
    })
    def test_reproduce_endpoint_passes_generated_test_relevance_to_verifier(
        self, _execute, _generate, _analyze, _context, _is_dir, _exists
    ):
        from app.main import RepositoryContextRequest, reproduce_repository_bug_endpoint

        response = reproduce_repository_bug_endpoint(RepositoryContextRequest(
            clone_id="00000000-0000-0000-0000-000000000001",
            bug_description="'Racecar' should be recognized as a palindrome",
        ))
        self.assertEqual(response["report"]["status"], "reproduced")
        self.assertEqual(response["report"]["verification"]["category"], "bug_related_assertion")
        self.assertIn(
            "is_palindrome('Racecar')",
            " ".join(response["report"]["verification"]["evidence"]),
        )


    @patch("app.main.Path.exists", return_value=True)
    @patch("app.main.Path.is_dir", return_value=True)
    @patch("app.main.build_code_context", return_value={"files": [{"path": "app/x.py", "content": "x"}]})
    @patch("app.main.analyze_bug", return_value={"summary": "s", "likely_root_cause": "r"})
    @patch("app.main.generate_reproduction_test", return_value={
        "test_code": "def test_x(): pass",
        "test_name": "test_x",
        "relevance_status": "needs_review",
        "relevance_reason": "No source link was established.",
    })
    @patch("app.main.execute_sandboxed_test")
    def test_reproduction_endpoint_does_not_execute_unreviewed_test(
        self, mock_execute, _generate, _analyze, _context, _is_dir, _exists
    ):
        from app.main import RepositoryContextRequest, reproduce_repository_bug_endpoint

        request = RepositoryContextRequest(
            clone_id="00000000-0000-0000-0000-000000000001",
            bug_description="Login fails",
        )
        result = reproduce_repository_bug_endpoint(request)

        self.assertEqual(result["report"]["status"], "inconclusive")
        self.assertEqual(
            result["report"]["generated_test"]["relevance_status"],
            "needs_review",
        )
        self.assertEqual(result["report"]["execution"]["status"], "not_run")
        mock_execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()

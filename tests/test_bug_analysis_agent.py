import json
import unittest
from unittest.mock import patch

from app.ai_service import AIServiceError
from app.bug_analysis_agent import analyze_bug


class BugAnalysisAgentTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "files": [
                {"path": "app/auth.py", "content": "def login(): return None"},
            ],
        }

    @patch("app.bug_analysis_agent.analyze_bug_with_ai")
    def test_returns_structured_hypothesis_and_filters_unknown_paths(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "summary": "Login returns no user",
                "likely_root_cause": "The login function returns None.",
                "affected_files": [
                    {"path": "app/auth.py", "reason": "Contains login implementation."},
                    {"path": "../secrets.py", "reason": "Invented path."},
                ],
                "evidence": ["login() returns None"],
                "confidence": "medium",
            }),
        }

        result = analyze_bug("Login fails", self.context)

        self.assertEqual(result["reproduction_status"], "not_run")
        self.assertEqual(len(result["affected_files"]), 1)
        self.assertEqual(result["affected_files"][0]["path"], "app/auth.py")
        self.assertEqual(result["confidence"], "medium")

    @patch("app.bug_analysis_agent.analyze_bug_with_ai")
    def test_rejects_invalid_json(self, mock_ai):
        mock_ai.return_value = {"model": "test-model", "analysis": "not json"}
        with self.assertRaisesRegex(AIServiceError, "not valid JSON"):
            analyze_bug("Login fails", self.context)

    @patch("app.bug_analysis_agent.analyze_bug_with_ai")
    def test_rejects_invalid_confidence(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "summary": "Issue",
                "likely_root_cause": "Hypothesis",
                "affected_files": [],
                "evidence": [],
                "confidence": "certain",
            }),
        }
        with self.assertRaisesRegex(AIServiceError, "confidence"):
            analyze_bug("Login fails", self.context)


    @patch("app.bug_analysis_agent.analyze_bug_with_ai")
    def test_normalizes_object_evidence(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "summary": "Palindrome check fails",
                "likely_root_cause": "Comparison is case-sensitive.",
                "affected_files": [],
                "evidence": [
                    {"observation": "The function does not normalize casing."},
                    {"description": "Input contains uppercase letters."},
                    "String evidence also works.",
                ],
                "confidence": "medium",
            }),
        }

        result = analyze_bug("Racecar fails", self.context)

        self.assertEqual(
            result["evidence"],
            [
                "The function does not normalize casing.",
                "Input contains uppercase letters.",
                "String evidence also works.",
            ],
        )

    @patch("app.bug_analysis_agent.analyze_bug_with_ai")
    def test_rejects_unsupported_evidence_object(self, mock_ai):
        mock_ai.return_value = {
            "model": "test-model",
            "analysis": json.dumps({
                "summary": "Issue",
                "likely_root_cause": "Hypothesis",
                "affected_files": [],
                "evidence": [{"unknown": "Some evidence"}],
                "confidence": "medium",
            }),
        }

        with self.assertRaisesRegex(
            AIServiceError, "evidence items must be text"
        ):
            analyze_bug("Test bug", self.context)


if __name__ == "__main__":
    unittest.main()

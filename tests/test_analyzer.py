import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.context_builder import build_code_context
from app.repository_analyzer import (
    analyze_repository,
    read_source_file,
    select_relevant_files,
)


class RepositoryAnalysisIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = Path(self.temp_dir.name)
        self.source_dir = self.repository / "src"
        self.source_dir.mkdir()
        self.auth_source = self.source_dir / "auth.py"
        self.auth_source.write_text(
            "def authenticate(token):\n    return token is not None\n",
            encoding="utf-8",
        )
        (self.repository / "requirements.txt").write_text("requests>=2\n", encoding="utf-8")
        (self.repository / "tests").mkdir()
        (self.repository / "tests" / "test_auth.py").write_text(
            "def test_auth(): pass\n", encoding="utf-8"
        )
        self.addCleanup(self.temp_dir.cleanup)

    def test_analysis_lists_repository_structure_and_dependencies(self):
        analysis = analyze_repository(str(self.repository))
        self.assertEqual(analysis["language"], "Python")
        self.assertEqual(analysis["dependency_files"], ["requirements.txt"])
        self.assertEqual(analysis["source_directories"], ["src"])
        self.assertEqual(analysis["test_directories"], ["tests"])
        self.assertIn("src/auth.py", analysis["repository_files"])

    def test_source_reader_and_relevance_selector_use_repository_paths(self):
        content = read_source_file(str(self.repository), "src/auth.py")
        self.assertIn("def authenticate", content)
        selected = select_relevant_files(
            str(self.repository), "authentication token is rejected"
        )
        self.assertIn("src/auth.py", selected)
        with self.assertRaises(ValueError):
            read_source_file(str(self.repository), "../outside.py")

    def test_relevance_scoring_skips_oversized_source_files(self):
        oversized = self.source_dir / "bug.py"
        oversized.write_text("needle = 'needle'\n" * 70_000, encoding="utf-8")
        selected = select_relevant_files(str(self.repository), "needle", max_results=10)
        self.assertNotIn("src/bug.py", selected)

    def test_repository_walk_stops_at_entry_limit(self):
        for index in range(10):
            (self.source_dir / f"module_{index}.py").write_text("value = 1\n", encoding="utf-8")
        with patch("app.repository_analyzer.MAX_DISCOVERED_ENTRIES", 3):
            from app.repository_analyzer import list_repository_files
            self.assertLessEqual(len(list_repository_files(str(self.repository))), 3)

    def test_context_builder_owns_context_api_and_returns_current_contract(self):
        context = build_code_context(
            str(self.repository), "authentication token is rejected"
        )
        self.assertEqual(context["bug_description"], "authentication token is rejected")
        self.assertGreater(context["file_count"], 0)
        self.assertGreater(context["total_characters"], 0)
        self.assertFalse(context["truncated"])
        self.assertTrue(
            any(item["path"] == "src/auth.py" for item in context["files"])
        )
        self.assertNotIn("code_context", context)
        self.assertNotIn("files_analyzed", context)


if __name__ == "__main__":
    unittest.main()

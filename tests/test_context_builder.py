import tempfile
import unittest
from pathlib import Path

from app.context_builder import build_code_context


class CodeContextBuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = Path(self.temp_dir.name)
        source = self.repository / "app"
        source.mkdir()
        (source / "auth.py").write_text(
            "def login(user):\\n    return user\\n",
            encoding="utf-8",
        )
        (source / "unrelated.py").write_text(
            "def render_home():\\n    return 'home'\\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_builds_context_from_relevant_source_file(self):
        context = build_code_context(
            str(self.repository),
            "login authentication",
        )
        self.assertEqual(context["bug_description"], "login authentication")
        self.assertEqual(context["file_count"], 1)
        self.assertEqual(context["files"][0]["path"], "app/auth.py")
        self.assertIn("def login(user)", context["files"][0]["content"])
        self.assertFalse(context["truncated"])

    def test_falls_back_to_application_source_when_terms_do_not_match(self):
        repository = self.repository
        context = build_code_context(str(repository), "obscure behavior")

        self.assertGreater(context["file_count"], 0)
        self.assertTrue(any(file["path"] == "app/auth.py" for file in context["files"]))

    def test_context_obeys_total_character_limit(self):
        context = build_code_context(
            str(self.repository),
            "login authentication",
            max_total_chars=8,
        )
        self.assertEqual(context["total_characters"], 8)
        self.assertTrue(context["truncated"])
        self.assertEqual(len(context["files"][0]["content"]), 8)

    def test_rejects_empty_bug_description(self):
        with self.assertRaisesRegex(ValueError, "Bug description must not be empty"):
            build_code_context(str(self.repository), "   ")


if __name__ == "__main__":
    unittest.main()

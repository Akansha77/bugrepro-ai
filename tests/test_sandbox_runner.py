import tempfile
import unittest
from pathlib import Path

from app.sandbox_runner import MAX_REPORTED_CASES, parse_junit_report


class SandboxRunnerTests(unittest.TestCase):
    def test_parses_assertion_failure_as_structured_case(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.xml"
            report.write_text(
                '<testsuite tests="1" failures="1"><testcase file="../tmp/test_generated.py" '
                'classname="test_generated" name="test_example"><failure type="AssertionError" '
                'message="assert [3, 0, 5] == [3, 5]">E assert [3, 0, 5] == [3, 5]</failure>'
                '</testcase></testsuite>', encoding="utf-8"
            )
            result = parse_junit_report(report, 1)
        self.assertEqual(result["case_count"], 1)
        self.assertEqual(result["cases"][0]["outcome"], "failed")
        self.assertEqual(result["cases"][0]["failure_type"], "AssertionError")

    def test_fills_missing_junit_file_and_exception_type_from_runner_context(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.xml"
            report.write_text(
                '<testsuite><testcase classname="test_generated" name="test_example">'
                '<failure message="AssertionError: assert False is True">'
                '> assert value is True\\nE assert False is True</failure>'
                '</testcase></testsuite>', encoding="utf-8"
            )
            result = parse_junit_report(report, 1, default_test_file="test_generated.py")
        self.assertEqual(result["cases"][0]["file"], "test_generated.py")
        self.assertEqual(result["cases"][0]["failure_type"], "AssertionError")

    def test_missing_or_invalid_report_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.xml"
            result = parse_junit_report(report, 2, pytest_started=False)
        self.assertEqual(result["report_error"], "JUnit report was missing or invalid")
        self.assertFalse(result["pytest_started"])

    def test_report_case_count_is_bounded_and_truncation_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.xml"
            cases = "".join(f'<testcase file="t.py" name="test_{i}" />' for i in range(MAX_REPORTED_CASES + 1))
            report.write_text(f'<testsuite>{cases}</testsuite>', encoding="utf-8")
            result = parse_junit_report(report, 0)
        self.assertEqual(result["case_count"], MAX_REPORTED_CASES + 1)
        self.assertEqual(len(result["cases"]), MAX_REPORTED_CASES)
        self.assertTrue(result["truncated"])


if __name__ == "__main__":
    unittest.main()

"""Run pytest in a child process and emit machine-readable JUnit evidence."""

import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


RESULT_MARKER = "BUGREPRO_PYTEST_RESULT="
REPORT_PATH = Path("/tmp/bugrepro-junit.xml")
MAX_REPORTED_CASES = 4
MAX_FAILURE_TEXT = 1500


def _bound_failure_details(value: str) -> str:
    """Keep both the beginning and end of a traceback within the size limit."""
    if len(value) <= MAX_FAILURE_TEXT:
        return value

    marker = "\n... traceback truncated ...\n"
    available = MAX_FAILURE_TEXT - len(marker)
    head_size = available // 2
    tail_size = available - head_size
    return value[:head_size] + marker + value[-tail_size:]


def _extract_failure_type(failure_type: str, failure_details: str) -> str:
    """Recover an exception class from traceback text if JUnit omits its type."""
    if isinstance(failure_type, str) and failure_type.strip():
        return failure_type.strip()

    patterns = (
        r"(?m)^\s*(?:E\s+)?([A-Za-z_][\w.]*(?:Error|Exception)):",
        r"(?m)^.+\.py:\d+:\s*([A-Za-z_][\w.]*(?:Error|Exception)):",
    )
    for pattern in patterns:
        match = re.search(pattern, failure_details)
        if match:
            return match.group(1).rsplit(".", 1)[-1]
    return ""


def parse_junit_report(
    report_path: Path,
    exit_code: int,
    pytest_started: bool = True,
    default_test_file: str = "",
) -> dict:
    """Extract bounded testcase results without parsing terminal summary text."""
    result = {
        "schema_version": 1,
        "pytest_started": pytest_started,
        "exit_code": exit_code,
        "case_count": 0,
        "cases": [],
        "truncated": False,
    }
    try:
        root = ET.parse(report_path).getroot()
    except (OSError, ET.ParseError):
        result["report_error"] = "JUnit report was missing or invalid"
        return result

    testcases = list(root.iter("testcase"))
    result["case_count"] = len(testcases)
    result["truncated"] = len(testcases) > MAX_REPORTED_CASES

    for testcase in testcases[:MAX_REPORTED_CASES]:
        failure = testcase.find("failure")
        error = testcase.find("error")
        skipped = testcase.find("skipped")
        element = failure if failure is not None else error

        if failure is not None:
            outcome = "failed"
        elif error is not None:
            outcome = "error"
        elif skipped is not None:
            outcome = "skipped"
        else:
            outcome = "passed"

        failure_message = (
            element.get("message", "")[:MAX_FAILURE_TEXT]
            if element is not None
            else ""
        )
        failure_details = (
            _bound_failure_details(element.text or "")
            if element is not None
            else ""
        )
        failure_type = element.get("type", "") if element is not None else ""
        failure_type = _extract_failure_type(failure_type, failure_details)
        if not failure_type and failure_message.startswith("AssertionError:"):
            failure_type = "AssertionError"

        result["cases"].append(
            {
                "file": testcase.get("file") or default_test_file,
                "class_name": testcase.get("classname", ""),
                "name": testcase.get("name", ""),
                "outcome": outcome,
                "failure_type": failure_type,
                "failure_message": failure_message,
                "failure_details": failure_details,
            }
        )
    return result


def _emit_result(result: dict) -> None:
    print(
        RESULT_MARKER
        + json.dumps(result, ensure_ascii=True, separators=(",", ":")),
        flush=True,
    )


def main() -> int:
    if len(sys.argv) != 2:
        _emit_result(
            {
                "schema_version": 1,
                "pytest_started": False,
                "exit_code": None,
                "case_count": 0,
                "cases": [],
                "runner_error": "Generated test path was not provided",
            }
        )
        return 125

    REPORT_PATH.unlink(missing_ok=True)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={REPORT_PATH}",
        sys.argv[1],
    ]
    try:
        completed = subprocess.run(command, check=False)
    except OSError:
        result = parse_junit_report(
            REPORT_PATH,
            125,
            pytest_started=False,
            default_test_file=Path(sys.argv[1]).name,
        )
        result["runner_error"] = "Pytest process could not be started"
        _emit_result(result)
        return 125

    result = parse_junit_report(
        REPORT_PATH,
        completed.returncode,
        default_test_file=Path(sys.argv[1]).name,
    )
    _emit_result(result)
    REPORT_PATH.unlink(missing_ok=True)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())

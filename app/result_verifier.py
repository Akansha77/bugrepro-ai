"""Classify test execution results using only supported evidence."""

import ast
import operator
import re


FAILED_TEST = re.compile(
    r"^FAILED\s+(.+?::test_[^\s]+)(?:\s+-\s+(.+?))?(?:\s+\d+\s+failed\b.*)?$",
    re.MULTILINE,
)
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PYTEST_ERROR = re.compile(r"^(?:ERROR\s+|ERRORS\s+-|ERROR collecting\b)", re.MULTILINE)

DOCKER_INFRASTRUCTURE_MARKERS = (
    "failed to connect to the docker api",
    "cannot connect to the docker daemon",
    "error during connect",
    "is the docker daemon running",
    "docker daemon is not running",
    "docker executable was not found",
    "unable to find image",
    "pull access denied",
    "manifest unknown",
    "error response from daemon",
)

RUNTIME_EXCEPTION_TYPES = {
    "typeerror",
    "valueerror",
    "attributeerror",
    "indexerror",
    "keyerror",
    "zerodivisionerror",
    "overflowerror",
    "runtimeerror",
    "lookuperror",
    "assertionerror",
}


def _result(status: str, category: str, reason: str, evidence=None) -> dict:
    """Keep the established status field and add a more specific category."""
    return {
        "status": status,
        "category": category,
        "reason": reason,
        "evidence": evidence or [],
    }


def _combined_output(execution: dict) -> str:
    output = "\n".join(
        value
        for value in (execution.get("stdout", ""), execution.get("stderr", ""))
        if isinstance(value, str)
    )
    return _normalize_pytest_text(output)


def _normalize_pytest_text(value: str) -> str:
    """Remove terminal styling and normalize line endings before evidence parsing."""
    return ANSI_ESCAPE.sub("", value).replace("\r\n", "\n").replace("\r", "\n")


def _is_infrastructure_failure(execution: dict, output: str) -> bool:
    explicit_status = execution.get("status")
    if explicit_status in {"blocked", "infrastructure_error", "docker_error"}:
        return True
    if execution.get("pytest_started") is True:
        return False
    lowered = output.lower()
    return any(marker in lowered for marker in DOCKER_INFRASTRUCTURE_MARKERS)


def _has_relevant_evidence(assessment: object, test_id: str, output: str) -> bool:
    """Require a relevance assessment tied to the failed test and actual log text."""
    if not isinstance(assessment, dict) or assessment.get("bug_related") is not True:
        return False
    if assessment.get("test_id") != test_id:
        return False

    expected = assessment.get("expected")
    actual = assessment.get("actual")
    reason = assessment.get("reason")
    evidence = assessment.get("evidence")
    if not all(
        isinstance(value, str) and value.strip()
        for value in (expected, actual, reason)
    ):
        return False
    if not isinstance(evidence, list) or not evidence:
        return False
    if not all(isinstance(line, str) and line.strip() for line in evidence):
        return False

    lowered_output = output.lower()
    if expected.lower() not in lowered_output or actual.lower() not in lowered_output:
        return False
    return all(line.lower() in lowered_output for line in evidence)


def _is_assertion_mismatch(failure_summary: str | None, output: str) -> bool:
    """Recognize pytest assertion summaries, including shortened terminal summaries."""
    failure_summary = _normalize_pytest_text(failure_summary or "").strip()
    output = _normalize_pytest_text(output)
    summary_is_assertion = bool(
        re.match(r"^assert\s+.+", failure_summary, re.IGNORECASE)
        or re.match(r"^AssertionErr(?:or)?(?:\b|\.{3})", failure_summary, re.IGNORECASE)
        or re.match(
            r"^Assert(?:ion(?:Err(?:or)?)?)?\.{3}$",
            failure_summary,
            re.IGNORECASE,
        )
    )
    output_has_assertion = bool(
        re.search(r"AssertionError:\s*assert\s+", output, re.IGNORECASE)
        or re.search(r"^\s*E\s+assert\s+", output, re.MULTILINE | re.IGNORECASE)
    )
    return bool(output_has_assertion and (summary_is_assertion or not failure_summary.strip()))


def _accepted_generated_test_metadata(generated_test: object, test_id: str) -> bool:
    """Tie a JUnit node to the previously accepted generated test metadata."""
    if not isinstance(generated_test, dict):
        return False
    if generated_test.get("relevance_status") != "relevant":
        return False

    expected_name = generated_test.get("test_name")
    if not isinstance(expected_name, str) or not expected_name.startswith("test_"):
        return False

    actual_file = test_id.split("::", 1)[0].replace("\\", "/").rsplit("/", 1)[-1]
    declared_file = generated_test.get("test_file")
    accepted_files = {"test_generated.py"}
    if isinstance(declared_file, str) and declared_file.strip():
        declared_basename = declared_file.strip().replace("\\", "/").rsplit("/", 1)[-1]
        accepted_files.add(declared_basename)
    if actual_file not in accepted_files:
        return False

    actual_name = test_id.rsplit("::", 1)[-1].split("[", 1)[0]
    if actual_name != expected_name:
        return False

    rationale = generated_test.get("rationale")
    relevance_reason = generated_test.get("relevance_reason")
    relevance_evidence = generated_test.get("relevance_evidence")
    if not isinstance(rationale, str) or not rationale.strip():
        return False
    if not isinstance(relevance_reason, str) or not relevance_reason.strip():
        return False
    if not isinstance(relevance_evidence, list) or not relevance_evidence:
        return False
    if not all(isinstance(item, str) and item.strip() for item in relevance_evidence):
        return False
    return True


def _matches_accepted_generated_test(
    generated_test: object, test_id: str, failure_summary: str, output: str
) -> bool:
    """Require metadata, the matching pytest node, and actual assertion evidence."""
    return (
        _accepted_generated_test_metadata(generated_test, test_id)
        and _generated_assertion_is_in_failure(generated_test, output)
        and _is_assertion_mismatch(failure_summary, output)
    )


def _generated_assertion_is_in_failure(
    generated_test: object, failure_details: str
) -> bool:
    """Require pytest's traceback to show an assertion from the accepted test source."""
    if not isinstance(generated_test, dict):
        return False

    traceback = _pytest_traceback(failure_details)
    normalized_details = " ".join(traceback.split())
    source = generated_test.get("test_code")

    if isinstance(source, str) and source.strip():
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return False
        assertions = [
            ast.get_source_segment(source, node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Assert)
        ]
    else:
        relevance_evidence = generated_test.get("relevance_evidence", [])
        assertions = []
        if isinstance(relevance_evidence, list):
            for item in relevance_evidence:
                if not isinstance(item, str) or not item.strip():
                    continue
                candidate = item.strip()
                if candidate.startswith("assert "):
                    assertions.append(candidate)
                else:
                    try:
                        ast.parse("assert " + candidate)
                    except SyntaxError:
                        continue
                    assertions.append("assert " + candidate)

    return any(
        assertion and " ".join(assertion.split()) in normalized_details
        for assertion in assertions
    )


def _generated_runtime_call_is_in_failure(
    generated_test: object, failure_details: str
) -> bool:
    """Require the generated call and evidence of a Python application-code location."""
    if not isinstance(generated_test, dict):
        return False

    source = generated_test.get("test_code")
    if not isinstance(source, str) or not source.strip():
        return False

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False

    parents = {
        child: node
        for node in ast.walk(tree)
        for child in ast.iter_child_nodes(node)
    }

    traceback = _pytest_traceback(failure_details)
    normalized_traceback = " ".join(traceback.split())
    if not normalized_traceback:
        return False

    exception_names = "|".join(
        re.escape(name) for name in sorted(RUNTIME_EXCEPTION_TYPES)
    )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        if isinstance(node.func, ast.Name):
            function_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            function_name = node.func.attr
        else:
            continue

        statement = node
        while statement in parents and not isinstance(statement, ast.stmt):
            statement = parents[statement]
        if not isinstance(statement, ast.stmt):
            continue

        statement_source = ast.get_source_segment(source, statement)
        if not statement_source:
            continue

        normalized_statement = " ".join(statement_source.split())
        if normalized_statement not in normalized_traceback:
            continue

        standard_frame_patterns = (
            re.compile(
                rf"(?m)^(?!.*(?:test_generated|test_bugrepro_generated))"
                rf".+\.py:\d+:\s+in\s+{re.escape(function_name)}\s*$"
            ),
            re.compile(
                rf'(?m)^\s*File\s+"([^\"]+\.py)",\s+line\s+\d+,'
                rf"\s+in\s+{re.escape(function_name)}\s*$"
            ),
        )
        if any(pattern.search(traceback) for pattern in standard_frame_patterns):
            return True

        compact_frame_pattern = re.compile(
            rf"(?mi)^(?!.*(?:test_generated|test_bugrepro_generated))"
            rf".+\.py:\d+:\s*(?:{exception_names})(?::|\s|$)"
        )
        if compact_frame_pattern.search(traceback):
            return True

    return False


def _pytest_traceback(failure_details: str) -> str:
    """Normalize pytest's source-line prefixes and exclude captured test output."""
    details = _normalize_pytest_text(failure_details)
    captured_output = re.search(
        r"(?m)^[-=]{3,}\s+Captured\s+(?:stdout|stderr|log)",
        details,
        re.IGNORECASE,
    )
    if captured_output:
        details = details[:captured_output.start()]

    # Pytest's compact traceback prefixes source lines with '> ' and context
    # lines with ordinary indentation. Remove only that display prefix.
    details = re.sub(r"(?m)^\s*>\s?", "", details)
    return details


def _has_failed_literal_comparison(
    failure_summary: str, failure_details: str
) -> bool:
    """Accept only pytest comparison expressions whose literal sides differ."""
    traceback = _pytest_traceback(failure_details)
    candidates = []

    for line in f"{failure_summary}\n{traceback}".splitlines():
        line = line.strip()
        if line.startswith("E "):
            line = line[2:].lstrip()
        if line.startswith("AssertionError:"):
            line = line[len("AssertionError:"):].strip()
        if line.startswith("assert "):
            candidates.append(line)

    allowed_comparisons = {
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
        ast.Is: operator.is_,
        ast.IsNot: operator.is_not,
    }

    for assertion in candidates:
        try:
            parsed = ast.parse(assertion)
        except SyntaxError:
            continue
        if len(parsed.body) != 1 or not isinstance(parsed.body[0], ast.Assert):
            continue

        comparison = parsed.body[0].test
        if not isinstance(comparison, ast.Compare) or len(comparison.ops) != 1:
            continue

        compare = allowed_comparisons.get(type(comparison.ops[0]))
        if compare is None:
            continue

        try:
            left = ast.literal_eval(comparison.left)
            right = ast.literal_eval(comparison.comparators[0])
        except (ValueError, TypeError, SyntaxError):
            continue

        try:
            if not compare(left, right):
                return True
        except (TypeError, ValueError):
            continue

    return False


def _runtime_exception_is_supported(
    failure_type: object, failure_details: str
) -> bool:
    """Require a supported runtime exception explicitly present in the traceback."""
    if not isinstance(failure_type, str) or not failure_type.strip():
        return False

    failure_type_name = failure_type.rsplit(".", 1)[-1].strip().lower()
    if failure_type_name not in RUNTIME_EXCEPTION_TYPES:
        return False

    traceback = _pytest_traceback(failure_details)
    return bool(
        re.search(
            rf"(?m)^\s*(?:E\s+)?{re.escape(failure_type_name)}:",
            traceback,
            re.IGNORECASE,
        )
    )


def _structured_case_id(case: dict) -> str | None:
    file_name = case.get("file")
    test_name = case.get("name")
    if not isinstance(file_name, str) or not file_name.strip():
        return None
    if not isinstance(test_name, str) or not test_name.startswith("test_"):
        return None
    return f"{file_name}::{test_name}"


def _verify_structured_pytest_result(
    generated_test: dict | None, pytest_result: dict
) -> dict:
    if (
        pytest_result.get("schema_version") != 1
        or pytest_result.get("pytest_started") is not True
    ):
        return _result(
            "inconclusive",
            "pytest_start_unconfirmed",
            "The structured sandbox report did not confirm that pytest started.",
        )

    cases = pytest_result.get("cases")
    if (
        pytest_result.get("truncated") is True
        or pytest_result.get("case_count") != 1
        or not isinstance(cases, list)
        or len(cases) != 1
        or not isinstance(cases[0], dict)
    ):
        return _result(
            "inconclusive",
            "ambiguous_test_failure",
            "Execution did not identify exactly one pytest testcase.",
        )

    case = cases[0]
    test_id = _structured_case_id(case)
    if test_id is None:
        return _result(
            "inconclusive",
            "ambiguous_test_failure",
            "The structured pytest report did not identify a valid test node.",
        )

    if case.get("outcome") == "error":
        return _result(
            "inconclusive",
            "ambiguous_test_failure",
            "Pytest reported a collection or setup error; this is not evidence of a bug-related test failure.",
            [test_id],
        )

    if case.get("outcome") == "skipped":
        return _result(
            "inconclusive",
            "test_skipped",
            "The generated testcase was skipped, so it did not verify the reported behavior.",
            [test_id],
        )

    if case.get("outcome") != "failed":
        return _result(
            "inconclusive",
            "incomplete_execution",
            "The structured pytest result did not contain one failed testcase.",
            [test_id],
        )

    failure_type = case.get("failure_type")
    failure_summary = case.get("failure_message")
    failure_details = case.get("failure_details")
    if not isinstance(failure_summary, str):
        failure_summary = ""
    if not isinstance(failure_details, str):
        failure_details = ""

    if not _accepted_generated_test_metadata(generated_test, test_id):
        return _result(
            "inconclusive",
            "unrelated_or_ambiguous_failure",
            "The failed testcase did not match accepted generated-test metadata.",
            [test_id],
        )

    if _has_failed_literal_comparison(failure_summary, failure_details):
        if not _generated_assertion_is_in_failure(generated_test, failure_details):
            return _result(
                "inconclusive",
                "unrelated_or_ambiguous_assertion",
                "An assertion failed, but its traceback does not match the accepted generated assertion.",
                [test_id, failure_summary[:500]],
            )

        rationale = generated_test["relevance_reason"].strip()
        return _result(
            "reproduced",
            "bug_related_assertion",
            rationale,
            [test_id, failure_summary[:500], *generated_test["relevance_evidence"]],
        )

    runtime_supported = _runtime_exception_is_supported(
        failure_type, failure_details
    )
    generated_call_matched = _generated_runtime_call_is_in_failure(
        generated_test, failure_details
    )

    if runtime_supported and generated_call_matched:
        return _result(
            "reproduced",
            "bug_related_runtime_exception",
            generated_test["relevance_reason"].strip(),
            [
                test_id,
                str(failure_type),
                failure_summary[:500],
                "Generated test call and matching application-code traceback evidence found.",
                *generated_test["relevance_evidence"],
            ],
        )

    failure_type_name = (
        failure_type.rsplit(".", 1)[-1].strip().lower()
        if isinstance(failure_type, str)
        else ""
    )
    if failure_type_name == "unknown failure type":
        failure_type_name = "unknown"

    if failure_type_name not in {"", "unknown", "assertionerror"}:
        return _result(
            "inconclusive",
            "non_assertion_failure",
            "The failed testcase reported an exception that could not be tied to the generated call in repository code.",
            [test_id, str(failure_type or "unknown failure type")],
        )

    return _result(
        "inconclusive",
        "non_assertion_failure",
        "The structured pytest traceback did not establish a verified assertion mismatch or a matching application runtime exception.",
        [test_id, failure_summary[:500]],
    )


def _verify_structured_pass(generated_test: dict | None, pytest_result: dict) -> dict:
    cases = pytest_result.get("cases")
    if (
        pytest_result.get("schema_version") != 1
        or pytest_result.get("pytest_started") is not True
        or pytest_result.get("truncated") is True
        or pytest_result.get("case_count") != 1
        or not isinstance(cases, list)
        or len(cases) != 1
        or not isinstance(cases[0], dict)
        or cases[0].get("outcome") != "passed"
    ):
        return _result(
            "inconclusive",
            "incomplete_execution",
            "Pytest did not confirm exactly one completed testcase.",
        )

    test_id = _structured_case_id(cases[0])
    if test_id is None or (
        generated_test is not None
        and not _accepted_generated_test_metadata(generated_test, test_id)
    ):
        return _result(
            "inconclusive",
            "ambiguous_test_failure",
            "The passing testcase did not match the generated test metadata.",
            [test_id] if test_id else [],
        )

    return _result(
        "not_reproduced",
        "test_passed",
        "The generated test passed; no failing assertion was observed.",
        [test_id],
    )


def verify_test_execution(execution: dict, generated_test: dict | None = None) -> dict:
    """Classify pass, failure, timeout, and infrastructure results conservatively."""
    if not isinstance(execution, dict):
        return _result(
            "inconclusive",
            "invalid_execution_result",
            "No valid execution result was provided.",
        )

    status = execution.get("status")
    if status == "passed":
        structured_result = execution.get("pytest_result")
        if isinstance(structured_result, dict):
            return _verify_structured_pass(generated_test, structured_result)
        return _result(
            "not_reproduced",
            "test_passed",
            "The generated test passed; no failing assertion was observed.",
        )

    if status == "timed_out":
        return _result(
            "inconclusive", "timeout", "The test exceeded the execution time limit."
        )

    if status == "dependency_error":
        return _result(
            "inconclusive",
            "dependency_error",
            "Repository dependencies could not be prepared; pytest did not run.",
            [line.strip() for line in _combined_output(execution).splitlines() if line.strip()][-3:],
        )

    output = _combined_output(execution)
    if _is_infrastructure_failure(execution, output):
        return _result(
            "inconclusive",
            "infrastructure_error",
            "Docker or sandbox infrastructure failed before pytest produced a test result.",
            [line.strip() for line in output.splitlines() if line.strip()][-3:],
        )

    if status != "failed" or execution.get("exit_code") in (None, 0):
        return _result(
            "inconclusive",
            "incomplete_execution",
            "No complete pytest failure result was available.",
        )

    if execution.get("pytest_started") is not True:
        return _result(
            "inconclusive",
            "pytest_start_unconfirmed",
            "Pytest was not confirmed to have started, so its failure cannot establish bug reproduction.",
        )

    structured_result = execution.get("pytest_result")
    if isinstance(structured_result, dict):
        return _verify_structured_pytest_result(generated_test, structured_result)

    if PYTEST_ERROR.search(output):
        return _result(
            "inconclusive",
            "ambiguous_test_failure",
            "Pytest reported a collection or setup error; this is not evidence of a bug-related assertion failure.",
            [line.strip() for line in output.splitlines() if line.strip()][-3:],
        )

    failures = FAILED_TEST.findall(output)
    if len(failures) != 1:
        return _result(
            "inconclusive",
            "ambiguous_test_failure",
            "Execution did not identify exactly one failed pytest test.",
        )

    test_id, failure_summary = failures[0]
    if not _is_assertion_mismatch(failure_summary, output):
        return _result(
            "inconclusive",
            "non_assertion_failure",
            "The failed test did not report an assertion mismatch.",
            [test_id, failure_summary],
        )

    assessment = execution.get("reproduction_assessment")
    accepted_generated_failure = _matches_accepted_generated_test(
        generated_test, test_id, failure_summary, output
    )
    if not accepted_generated_failure and not _has_relevant_evidence(
        assessment, test_id, output
    ):
        return _result(
            "inconclusive",
            "unrelated_or_ambiguous_assertion",
            "An assertion failed, but the result contains no matching evidence that it demonstrates the reported bug.",
            [test_id, failure_summary],
        )

    return _result(
        "reproduced",
        "bug_related_assertion",
        (
            generated_test["relevance_reason"].strip()
            if accepted_generated_failure
            else assessment["reason"].strip()
        ),
        [
            test_id,
            failure_summary,
            *(
                generated_test["relevance_evidence"]
                if accepted_generated_failure
                else assessment["evidence"]
            ),
        ],
    )

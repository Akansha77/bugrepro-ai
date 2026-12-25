"""Static pytest checks and conservative relevance assessment for generated tests."""

import ast
import operator
import re
from pathlib import Path


_COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _constant_false(expression):
    if isinstance(expression, ast.Constant):
        return not bool(expression.value)
    if isinstance(expression, ast.UnaryOp) and isinstance(expression.op, ast.Not):
        if isinstance(expression.operand, ast.Constant):
            return bool(expression.operand.value)
    if isinstance(expression, ast.Compare):
        values = [expression.left, *expression.comparators]
        if all(isinstance(value, ast.Constant) for value in values):
            try:
                left = values[0].value
                for operation, right_node in zip(expression.ops, values[1:]):
                    comparison = _COMPARISONS.get(type(operation))
                    if comparison is None or not comparison(left, right_node.value):
                        return True
                    left = right_node.value
                return False
            except (TypeError, ValueError):
                return False
    return False


def validate_pytest_source(source: str) -> ast.Module:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ValueError("Generated test code has invalid Python syntax") from error

    functions = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    ]
    if not functions:
        raise ValueError("Generated code does not define a pytest test function")

    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and _constant_false(node.test):
            raise ValueError("Generated test contains an unconditional failing assertion")
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            function = node.exc.func
            if isinstance(function, ast.Name) and function.id == "AssertionError":
                raise ValueError("Generated test raises AssertionError directly")
        if isinstance(node, ast.Call):
            function = node.func
            if (
                isinstance(function, ast.Attribute)
                and isinstance(function.value, ast.Name)
                and function.value.id == "pytest"
                and function.attr == "fail"
            ):
                raise ValueError("Generated test calls pytest.fail directly")
    return tree


def _normalized(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _defined_symbols(source: str, path: str) -> set[str]:
    symbols = {Path(path).stem}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return symbols
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.add(node.name)
    return symbols


def _referenced_symbols(test_tree: ast.Module) -> set[str]:
    symbols = set()
    for node in ast.walk(test_tree):
        if isinstance(node, ast.Name):
            symbols.add(node.id)
        elif isinstance(node, ast.Attribute):
            symbols.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for imported in node.names:
                symbols.add(imported.name.rsplit(".", 1)[-1])
                if imported.asname:
                    symbols.add(imported.asname)
    return symbols


def _relevance_result(status: str, reason: str, evidence=None) -> dict:
    return {"status": status, "reason": reason, "evidence": evidence or []}


def assess_test_relevance(
    bug_description: str,
    bug_analysis: dict | None,
    code_context: dict,
    test_code: str,
    target_files: list[str],
    model_assessment: dict | None,
) -> dict:
    """Require agreement between model review and verifiable source/test links."""
    if not bug_description.strip() or not isinstance(bug_analysis, dict):
        return _relevance_result(
            "needs_review",
            "Bug description or structured bug analysis is unavailable.",
        )

    affected_paths = {
        item.get("path")
        for item in bug_analysis.get("affected_files", [])
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    source_by_path = {
        item["path"]: item["content"]
        for item in code_context.get("files", [])
        if isinstance(item, dict)
        and isinstance(item.get("path"), str)
        and isinstance(item.get("content"), str)
    }
    valid_targets = set(target_files) & set(source_by_path)
    if not affected_paths:
        return _relevance_result(
            "needs_review",
            "Bug analysis did not identify affected source files.",
        )
    if not valid_targets:
        return _relevance_result(
            "needs_review",
            "The generated test did not identify a readable source target.",
        )

    affected_targets = valid_targets & affected_paths
    source_symbols = set()
    for path in affected_targets:
        source_symbols.update(_defined_symbols(source_by_path[path], path))

    try:
        test_tree = ast.parse(test_code)
    except SyntaxError:
        return _relevance_result("needs_review", "Generated test syntax could not be analyzed.")
    symbol_link = bool(source_symbols & _referenced_symbols(test_tree))

    assessment = model_assessment if isinstance(model_assessment, dict) else {}
    model_status = assessment.get("status")
    if not affected_targets and not symbol_link:
        return _relevance_result(
            "rejected",
            "Declared target files do not overlap the AI-identified affected files, and the test does not reference affected source symbols.",
        )
    if model_status == "unrelated":
        return _relevance_result(
            "needs_review",
            "The model marked the test unrelated, but static source links make that assessment ambiguous.",
        )
    if model_status != "relevant":
        return _relevance_result(
            "needs_review",
            "The model did not establish that this test addresses the reported bug.",
        )
    if not affected_targets:
        return _relevance_result(
            "needs_review",
            "The test references a possible affected symbol but does not target an AI-identified affected file.",
        )
    if not symbol_link:
        return _relevance_result(
            "needs_review",
            "No test identifier or import links the test to a symbol in an AI-identified affected file.",
        )

    code_evidence = assessment.get("code_evidence")
    test_evidence = assessment.get("test_evidence")
    reason = assessment.get("reason")
    if not all(isinstance(value, str) and value.strip()
               for value in (code_evidence, test_evidence, reason)):
        return _relevance_result(
            "needs_review",
            "The relevance assessment lacks a reason or source/test evidence.",
        )

    normalized_code_evidence = _normalized(code_evidence)
    matching_source = any(
        normalized_code_evidence in _normalized(source_by_path[path])
        for path in affected_targets
    )
    if not matching_source or _normalized(test_evidence) not in _normalized(test_code):
        return _relevance_result(
            "needs_review",
            "The proposed relevance evidence does not match the affected source and generated test.",
        )

    return _relevance_result(
        "relevant",
        reason.strip(),
        [code_evidence.strip(), test_evidence.strip()],
    )

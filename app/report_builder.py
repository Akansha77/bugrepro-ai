"""Assemble an evidence-based report from completed workflow stages."""


def build_final_report(
    clone_id: str,
    bug_description: str,
    analysis: dict,
    generated_test: dict,
    execution: dict,
    verification: dict,
) -> dict:
    return {
        "clone_id": clone_id,
        "bug_description": bug_description.strip(),
        "status": verification.get("status", "inconclusive"),
        "analysis": {
            "summary": analysis.get("summary"),
            "likely_root_cause": analysis.get("likely_root_cause"),
            "affected_files": analysis.get("affected_files", []),
            "evidence": analysis.get("evidence", []),
            "confidence": analysis.get("confidence"),
        },
        "generated_test": {
            "framework": generated_test.get("framework", "pytest"),
            "name": generated_test.get("test_name"),
            "file": generated_test.get("test_file"),
            "code": generated_test.get("test_code"),
            "rationale": generated_test.get("rationale"),
            "status": generated_test.get("status", "generated_not_run"),
            "relevance_status": generated_test.get("relevance_status", "needs_review"),
            "relevance_reason": generated_test.get("relevance_reason"),
            "relevance_evidence": generated_test.get("relevance_evidence", []),
        },
        "execution": {
            "status": execution.get("status", "unavailable"),
            "infrastructure_stage": execution.get("infrastructure_stage"),
            "dependency_stage": execution.get("dependency_stage"),
            "pytest_started": execution.get("pytest_started"),
            "exit_code": execution.get("exit_code"),
            "stdout": execution.get("stdout", ""),
            "stderr": execution.get("stderr", ""),
            "duration_seconds": execution.get("duration_seconds"),
            "pytest_result": execution.get("pytest_result"),
        },
        "verification": verification,
    }

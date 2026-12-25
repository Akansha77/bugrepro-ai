
import unittest

from app.result_verifier import verify_test_execution


class ResultVerifierTests(unittest.TestCase):
    def _structured_generated_test(self, name="test_filter_positive_numbers_excludes_zero"):
        return {
            "test_file": "test_bugrepro_generated.py",
            "test_name": name,
            "test_code": (
                "def test_filter_positive_numbers_excludes_zero():\n"
                "    result = filter_positive_numbers([3, 0, -2, 5])\n"
                "    assert result == [3, 5]\n"
            ),
            "rationale": "Checks that zero is excluded.",
            "relevance_status": "relevant",
            "relevance_reason": "The generated assertion checks the described positive-number behavior.",
            "relevance_evidence": ["assert result == [3, 5]"],
        }

    def _structured_result(self, case, **overrides):
        result = {
            "schema_version": 1,
            "pytest_started": True,
            "exit_code": 1,
            "case_count": 1,
            "truncated": False,
            "cases": [case],
        }
        result.update(overrides)
        return result

    def test_structured_list_assertion_and_runtime_path_reproduce(self):
        case = {
            "file": "../tmp/test_generated.py",
            "name": "test_filter_positive_numbers_excludes_zero",
            "outcome": "failed",
            "failure_type": "unknown failure type",
            "failure_message": "assert [3, 0, 5] == [3, 5]",
            "failure_details": (
                "def test_filter_positive_numbers_excludes_zero():\n"
                ">       result = filter_positive_numbers([3, 0, -2, 5])\n"
                ">       assert result == [3, 5]\n"
                "E       assert [3, 0, 5] == [3, 5]\n"
                "E       At index 1 diff: 0 != 5\n"
                "E       Left contains one more item: 5\n"
                "/tmp/test_generated.py:6: AssertionError"
            ),
        }
        result = verify_test_execution(
            {"status": "failed", "pytest_started": True, "exit_code": 1,
             "pytest_result": self._structured_result(case)},
            self._structured_generated_test(),
        )
        self.assertEqual(result["status"], "reproduced")

    def test_structured_failure_must_match_generated_function_and_assertion(self):
        other = {
            "file": "../tmp/test_generated.py", "name": "test_other",
            "outcome": "failed", "failure_type": "AssertionError",
            "failure_message": "assert False",
            "failure_details": "AssertionError: assert False",
        }
        result = verify_test_execution(
            {"status": "failed", "pytest_started": True, "exit_code": 1,
             "pytest_result": self._structured_result(other)},
            self._structured_generated_test(),
        )
        self.assertEqual(result["status"], "inconclusive")

    def test_structured_palindrome_assertion_rewrite_without_type_is_reproduced(self):
        generated = {
            "test_file": "test_bugrepro_generated.py",
            "test_name": "test_is_palindrome_mixed_case",
            "test_code": (
                'def test_is_palindrome_mixed_case():\n'
                '    assert is_palindrome("Racecar") is True\n'
            ),
            "rationale": "Checks the reported mixed-case palindrome behavior.",
            "relevance_status": "relevant",
            "relevance_reason": "The mixed-case input fails the expected palindrome assertion.",
            "relevance_evidence": ['assert is_palindrome("Racecar") is True'],
        }
        case = {
            "file": "../tmp/test_generated.py",
            "name": "test_is_palindrome_mixed_case",
            "outcome": "failed",
            "failure_type": "",
            "failure_message": "assert False is True",
            "failure_details": (
                'def test_is_palindrome_mixed_case():\n'
                '>       assert is_palindrome("Racecar") is True\n'
                "E       AssertionError: assert False is True\n"
                "E        + where False = is_palindrome('Racecar')\n"
                "/tmp/test_generated.py:5: AssertionError"
            ),
        }
        result = verify_test_execution(
            {"status": "failed", "pytest_started": True, "exit_code": 1,
             "pytest_result": self._structured_result(case)},
            generated,
        )
        self.assertEqual(result["status"], "reproduced")

    def test_structured_misleading_comparison_in_captured_stdout_is_inconclusive(self):
        generated = self._structured_generated_test()
        case = {
            "file": "../tmp/test_generated.py",
            "name": generated["test_name"],
            "outcome": "failed",
            "failure_type": "",
            "failure_message": "RuntimeError: fixture failed",
            "failure_details": (
                "def test_filter_positive_numbers_excludes_zero():\n"
                ">       result = filter_positive_numbers([3, 0, -2, 5])\n"
                ">       assert result == [3, 5]\n"
                "E       RuntimeError: fixture failed\n"
                "---------------------------- Captured stdout call -----------------------------\n"
                "E assert [3, 0, 5] == [3, 5]"
            ),
        }
        result = verify_test_execution(
            {"status": "failed", "pytest_started": True, "exit_code": 1,
             "pytest_result": self._structured_result(case)},
            generated,
        )
        self.assertEqual(result["status"], "inconclusive")

    def test_structured_equal_looking_comparison_is_not_mismatch(self):
        generated = self._structured_generated_test()
        case = {
            "file": "../tmp/test_generated.py",
            "name": generated["test_name"],
            "outcome": "failed",
            "failure_type": "unknown",
            "failure_message": "assert [3, 5] == [3, 5]",
            "failure_details": (
                ">       result = filter_positive_numbers([3, 0, -2, 5])\n"
                ">       assert result == [3, 5]\n"
                "E       assert [3, 5] == [3, 5]"
            ),
        }
        result = verify_test_execution(
            {"status": "failed", "pytest_started": True, "exit_code": 1,
             "pytest_result": self._structured_result(case)},
            generated,
        )
        self.assertEqual(result["status"], "inconclusive")

    def test_structured_unrelated_import_failure_remains_inconclusive(self):
        generated = self._structured_generated_test()
        case = {
            "file": "../tmp/test_generated.py",
            "name": generated["test_name"],
            "outcome": "failed",
            "failure_type": "ImportError",
            "failure_message": "cannot import dependency",
            "failure_details": "ImportError: cannot import dependency",
        }
        result = verify_test_execution(
            {"status": "failed", "pytest_started": True, "exit_code": 1,
             "pytest_result": self._structured_result(case)},
            generated,
        )
        self.assertEqual(result["status"], "inconclusive")

    def test_structured_import_collection_and_ambiguous_failures_stay_inconclusive(self):
        for case in (
            {"file": "../tmp/test_generated.py", "name": "test_filter_positive_numbers_excludes_zero",
             "outcome": "error", "failure_type": "ImportError", "failure_message": "missing module"},
            {"file": "../tmp/test_generated.py", "name": "test_filter_positive_numbers_excludes_zero",
             "outcome": "failed", "failure_type": "AssertionError", "failure_message": "assert False",
             "failure_details": "> assert True\\nAssertionError: assert False"},
        ):
            result = verify_test_execution(
                {"status": "failed", "pytest_started": True, "exit_code": 1,
                 "pytest_result": self._structured_result(case)},
                self._structured_generated_test(),
            )
            self.assertEqual(result["status"], "inconclusive")

    def test_structured_report_requires_exactly_one_case_and_confirmed_start(self):
        case = {"file": "../tmp/test_generated.py", "name": "test_filter_positive_numbers_excludes_zero",
                "outcome": "failed", "failure_type": "AssertionError",
                "failure_message": "assert [3, 0] == [3]",
                "failure_details": "AssertionError: assert [3, 0] == [3]"}
        for overrides in ({"pytest_started": False}, {"case_count": 2}, {"truncated": True}):
            result = verify_test_execution(
                {"status": "failed", "pytest_started": True, "exit_code": 1,
                 "pytest_result": self._structured_result(case, **overrides)},
                self._structured_generated_test(),
            )
            self.assertEqual(result["status"], "inconclusive")

    def test_passed_test_is_not_reproduced(self):
        result = verify_test_execution({
            "status": "passed", "exit_code": 0, "stdout": "1 passed", "stderr": "",
        })
        self.assertEqual(result["status"], "not_reproduced")
        self.assertEqual(result["category"], "test_passed")

    def test_assertion_failure_without_relevance_evidence_is_inconclusive(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": "FAILED test_generated.py::test_login - AssertionError: assert None is not None",
            "stderr": "",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "unrelated_or_ambiguous_assertion")

    def test_relevant_assertion_with_matching_evidence_is_reproduced(self):
        log_line = "E       assert 404 == 200"
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": (
                "FAILED test_generated.py::test_login - AssertionError: assert 404 == 200\n"
                + log_line
            ),
            "stderr": "",
            "reproduction_assessment": {
                "bug_related": True,
                "test_id": "test_generated.py::test_login",
                "expected": "200",
                "actual": "404",
                "reason": "The reported login route should return 200 but returned 404.",
                "evidence": [log_line],
            },
        })
        self.assertEqual(result["status"], "reproduced")
        self.assertEqual(result["category"], "bug_related_assertion")

    def test_unrelated_assertion_is_inconclusive_without_bug_evidence(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": "FAILED test_generated.py::test_config - AssertionError: assert 404 == 200",
            "stderr": "",
        })
        self.assertEqual(result["status"], "inconclusive")

    def test_assessment_for_another_test_is_inconclusive(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": "FAILED test_generated.py::test_login - AssertionError: assert 404 == 200",
            "stderr": "",
            "reproduction_assessment": {
                "bug_related": True,
                "test_id": "test_generated.py::test_other",
                "expected": "200",
                "actual": "404",
                "reason": "Expected login route behavior.",
                "evidence": ["assert 404 == 200"],
            },
        })
        self.assertEqual(result["status"], "inconclusive")

    def test_assessment_values_must_appear_in_actual_output(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": "FAILED test_generated.py::test_login - AssertionError: assert None is not None",
            "stderr": "",
            "reproduction_assessment": {
                "bug_related": True,
                "test_id": "test_generated.py::test_login",
                "expected": "200",
                "actual": "404",
                "reason": "Expected login route behavior.",
                "evidence": ["assert 404 == 200"],
            },
        })
        self.assertEqual(result["status"], "inconclusive")

    def test_generated_palindrome_assertion_failure_is_reproduced(self):
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": (
                    "FAILED test_generated.py::test_is_palindrome - assert False is True\n"
                    ">       assert is_palindrome('Racecar') is True\n"
                    "AssertionError: assert False is True\n"
                    "E        + where False = is_palindrome('Racecar')"
                ),
                "stderr": "",
            },
            generated_test={
                "test_name": "test_is_palindrome",
                "test_code": "def test_is_palindrome(): assert is_palindrome('Racecar') is True",
                "rationale": "Checks the reported mixed-case palindrome behavior.",
                "relevance_status": "relevant",
                "relevance_reason": "The generated test targets the reported palindrome behavior.",
                "relevance_evidence": [
                    "def is_palindrome(value):",
                    "assert is_palindrome('Racecar') is True",
                ],
            },
        )
        self.assertEqual(result["status"], "reproduced")
        self.assertEqual(result["category"], "bug_related_assertion")
        self.assertIn("is_palindrome('Racecar')", " ".join(result["evidence"]))

    def test_docker_path_matches_frontend_generated_test_metadata(self):
        actual_output = (
            "FAILED ../tmp/test_generated.py::test_is_palindrome_mixed_case - assert False is True\n"
            '>       assert is_palindrome("Racecar") is True\n'
            "AssertionError: assert False is True\n"
            "E + where False = is_palindrome('Racecar')"
        )
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": actual_output,
                "stderr": "",
            },
            generated_test={
                "test_file": "test_bugrepro_generated.py",
                "test_name": "test_is_palindrome_mixed_case",
                "test_code": (
                    'def test_is_palindrome_mixed_case(): '
                    'assert is_palindrome("Racecar") is True'
                ),
                "rationale": "Checks the reported mixed-case palindrome behavior.",
                "relevance_status": "relevant",
                "relevance_reason": "The case-sensitive comparison fails for the reported input.",
                "relevance_evidence": [
                    'assert is_palindrome("Racecar") is True',
                ],
            },
        )

        self.assertEqual(result["status"], "reproduced")
        self.assertEqual(result["category"], "bug_related_assertion")
        self.assertIn(
            "../tmp/test_generated.py::test_is_palindrome_mixed_case",
            result["evidence"],
        )

    def test_case_insensitive_palindrome_failure_matches_frontend_filename_and_docker_node(self):
        output = (
            "F                                                                        [100%]\n"
            "=================================== FAILURES ===================================\n"
            "________________ test_is_palindrome_case_insensitive ________________\n"
            "    def test_is_palindrome_case_insensitive():\n"
            '>       assert is_palindrome("Racecar") is True\n'
            "E       AssertionError: assert False is True\n"
            "E        + where False = is_palindrome('Racecar')\n"
            "/tmp/test_generated.py:5: AssertionError\n"
            "=========================== short test summary info ============================\n"
            "FAILED ../tmp/test_generated.py::test_is_palindrome_case_insensitive - Assert...\n"
            "1 failed in 0.16s"
        )
        generated_test = {
            "test_file": "test_bugrepro_generated.py",
            "test_name": "test_is_palindrome_case_insensitive",
            "test_code": (
                'def test_is_palindrome_case_insensitive(): '
                'assert is_palindrome("Racecar") is True'
            ),
            "rationale": "Checks the reported mixed-case palindrome behavior.",
            "relevance_status": "relevant",
            "relevance_reason": "The broken implementation compares case-sensitive strings.",
            "relevance_evidence": ['assert is_palindrome("Racecar") is True'],
        }
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": output,
                "stderr": "",
            },
            generated_test=generated_test,
        )

        self.assertEqual(result["status"], "reproduced")
        self.assertEqual(result["category"], "bug_related_assertion")
        self.assertIn(
            "../tmp/test_generated.py::test_is_palindrome_case_insensitive",
            result["evidence"],
        )

    def test_ansi_and_carriage_returns_do_not_hide_assertion_evidence(self):
        output = (
            "\x1b[31mFAILED\x1b[0m ../tmp/test_generated.py::test_is_palindrome_case_insensitive"
            " - AssertionErr...\r"
            '>       assert is_palindrome("Racecar") is True\r'
            "\x1b[1mAssertionError:\x1b[0m assert False is True\r"
            "E + where False = is_palindrome('Racecar')"
        )
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": output,
                "stderr": "",
            },
            generated_test={
                "test_file": "test_bugrepro_generated.py",
                "test_name": "test_is_palindrome_case_insensitive",
                "test_code": 'def test_is_palindrome_case_insensitive(): assert is_palindrome("Racecar") is True',
                "rationale": "Checks case handling.",
                "relevance_status": "relevant",
                "relevance_reason": "The mixed-case input exposes the reported behavior.",
                "relevance_evidence": ['assert is_palindrome("Racecar") is True'],
            },
        )
        self.assertEqual(result["status"], "reproduced")

    def test_pytest_node_without_failure_reason_uses_traceback_assertion_evidence(self):
        output = (
            "F                                                                        [100%]\n"
            "=================================== FAILURES ===================================\n"
            "________________ test_filter_positive_numbers_excludes_zero ________________\n"
            "    def test_filter_positive_numbers_excludes_zero():\n"
            ">       assert filter_positive_numbers([3, 0, -2, 5]) == [3, 5]\n"
            "E       assert [3, 0, 5] == [3, 5]\n"
            "E         At index 1 diff: 0 != 5\n"
            "E         Left contains one more item: 5\n"
            "/tmp/test_generated.py:2: AssertionError\n"
            "=========================== short test summary info ============================\n"
            "FAILED ../tmp/test_generated.py::test_filter_positive_numbers_excludes_zero 1 failed in 0.04s"
        )
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": output,
                "stderr": "",
            },
            generated_test={
                "test_file": "test_bugrepro_generated.py",
                "test_name": "test_filter_positive_numbers_excludes_zero",
                "rationale": "Checks that zero is excluded from positive values.",
                "relevance_status": "relevant",
                "relevance_reason": "The failing output shows zero in the returned list.",
                "relevance_evidence": ["filter_positive_numbers([3, 0, -2, 5]) == [3, 5]"],
            },
        )
        self.assertEqual(result["status"], "reproduced")
        self.assertEqual(result["category"], "bug_related_assertion")
        self.assertIn(
            "../tmp/test_generated.py::test_filter_positive_numbers_excludes_zero",
            result["evidence"],
        )

    def test_abbreviated_pytest_summary_uses_full_traceback_assertion_evidence(self):
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": (
                    "F                                                                        [100%]\n"
                    "=================================== FAILURES ===================================\n"
                    "________________ test_is_palindrome_mixed_case ________________\n"
                    "    def test_is_palindrome_mixed_case():\n"
                    '>       assert is_palindrome("Racecar") is True\n'
                    "E       AssertionError: assert False is True\n"
                    "E        + where False = is_palindrome('Racecar')\n"
                    "/tmp/test_generated.py:5: AssertionError\n"
                    "=========================== short test summary info ============================\n"
                    "FAILED ../tmp/test_generated.py::test_is_palindrome_mixed_case - AssertionErr...\n"
                    "1 failed in 0.16s"
                ),
                "stderr": "",
            },
            generated_test={
                "test_file": "test_bugrepro_generated.py",
                "test_name": "test_is_palindrome_mixed_case",
                "test_code": (
                    'def test_is_palindrome_mixed_case(): '
                    'assert is_palindrome("Racecar") is True'
                ),
                "rationale": "Checks the case-sensitive palindrome behavior.",
                "relevance_status": "relevant",
                "relevance_reason": "Mixed-case palindrome input fails due to case-sensitive comparison.",
                "relevance_evidence": [
                    'assert is_palindrome("Racecar") is True',
                ],
            },
        )

        self.assertEqual(result["status"], "reproduced")

    def test_abbreviated_assertion_summary_without_traceback_is_inconclusive(self):
        from app.result_verifier import _is_assertion_mismatch

        self.assertFalse(
            _is_assertion_mismatch(
                "AssertionErr...",
                "FAILED test_generated.py::test_example - AssertionErr...",
            )
        )
        self.assertFalse(
            _is_assertion_mismatch(
                "Assert...",
                "FAILED test_generated.py::test_example - Assert...",
            )
        )

    def test_unrelated_pytest_file_does_not_match_generated_test_metadata(self):
        output = (
            "FAILED tests/test_auth.py::test_is_palindrome_mixed_case - assert False is True\n"
            "AssertionError: assert False is True"
        )
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": output,
                "stderr": "",
            },
            generated_test={
                "test_file": "test_bugrepro_generated.py",
                "test_name": "test_is_palindrome_mixed_case",
                "rationale": "Checks palindrome behavior.",
                "relevance_status": "relevant",
                "relevance_reason": "Targets the stated behavior.",
                "relevance_evidence": ["assert is_palindrome('Racecar') is True"],
            },
        )

        self.assertEqual(result["status"], "inconclusive")

    def test_pytest_node_id_can_use_declared_generated_filename(self):
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": (
                    "FAILED test_bugrepro_generated.py::test_is_palindrome_mixed_case - assert False is True\n"
                    '>       assert is_palindrome("Racecar") is True\n'
                    "AssertionError: assert False is True\n"
                    "E + where False = is_palindrome('Racecar')"
                ),
                "stderr": "",
            },
            generated_test={
                "test_file": "test_bugrepro_generated.py",
                "test_name": "test_is_palindrome_mixed_case",
                "test_code": 'def test_is_palindrome_mixed_case(): assert is_palindrome("Racecar") is True',
                "rationale": "Checks the mixed-case palindrome behavior.",
                "relevance_status": "relevant",
                "relevance_reason": "The reported input fails because comparison is case-sensitive.",
                "relevance_evidence": ["assert is_palindrome('Racecar') is True"],
            },
        )

        self.assertEqual(result["status"], "reproduced")

    def test_generated_assertion_without_accepted_relevance_is_inconclusive(self):
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": (
                    "FAILED test_generated.py::test_is_palindrome - assert 404 == 200\n"
                    "E       AssertionError: assert 404 == 200"
                ),
                "stderr": "",
            },
            generated_test={
                "test_name": "test_is_palindrome",
                "rationale": "Some unrelated check.",
                "relevance_status": "needs_review",
            },
        )
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "unrelated_or_ambiguous_assertion")

    def test_generated_failure_for_different_test_is_inconclusive(self):
        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "stdout": (
                    "FAILED test_generated.py::test_other - assert False is True\n"
                    "E       AssertionError: assert False is True"
                ),
                "stderr": "",
            },
            generated_test={
                "test_name": "test_is_palindrome",
                "rationale": "Checks palindrome behavior.",
                "relevance_status": "relevant",
                "relevance_reason": "Relevant test.",
                "relevance_evidence": ["source evidence", "test evidence"],
            },
        )
        self.assertEqual(result["status"], "inconclusive")

    def test_assertion_failure_without_confirmed_pytest_start_is_inconclusive(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": False,
            "exit_code": 1,
            "stdout": (
                "FAILED test_generated.py::test_login - AssertionError: assert None is not None"
            ),
            "stderr": "",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "pytest_start_unconfirmed")

    def test_collection_error_remains_inconclusive(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": "ERROR collecting test_generated.py\nImportError: cannot import name 'x'",
            "stderr": "",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "ambiguous_test_failure")

    def test_setup_error_is_inconclusive(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": "ERROR test_generated.py::test_login - ImportError: missing dependency",
            "stderr": "",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "ambiguous_test_failure")

    def test_timeout_is_inconclusive(self):
        result = verify_test_execution({"status": "timed_out"})
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "timeout")

    def test_dependency_error_is_not_reported_as_a_test_failure(self):
        result = verify_test_execution({
            "status": "dependency_error",
            "dependency_stage": "installation",
            "pytest_started": False,
            "stderr": "No matching distribution found",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "dependency_error")

    def test_docker_daemon_failure_is_infrastructure_error(self):
        message = (
            "failed to connect to the docker API at npipe://dockerDesktopLinuxEngine; "
            "check if the path is correct"
        )
        result = verify_test_execution({
            "status": "failed",
            "exit_code": 1,
            "stdout": "",
            "stderr": message,
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "infrastructure_error")
        self.assertIn(message, result["evidence"][0])

    def test_explicit_infrastructure_status_is_distinguished(self):
        result = verify_test_execution({
            "status": "infrastructure_error",
            "exit_code": None,
            "stdout": "",
            "stderr": "Docker unavailable",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "infrastructure_error")

    def test_multiple_failures_are_inconclusive(self):
        result = verify_test_execution({
            "status": "failed",
            "pytest_started": True,
            "exit_code": 1,
            "stdout": (
                "FAILED test_generated.py::test_a - AssertionError: bad\n"
                "FAILED test_generated.py::test_b - AssertionError: bad"
            ),
            "stderr": "",
        })
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["category"], "ambiguous_test_failure")

    # ---------------------------------------------------------
    # Runtime exception reproduction tests
    # ---------------------------------------------------------

    def _runtime_exception_generated_test(self):
        return {
            "test_file": "test_bugrepro_generated.py",
            "test_name": "test_filter_positive_numbers_rejects_non_numeric",
            "test_code": (
                "def test_filter_positive_numbers_rejects_non_numeric():\n"
                "    assert filter_positive_numbers([5, 'hello', 0, 2]) == [5, 2]\n"
            ),
            "rationale": "Checks how the function handles non-numeric values.",
            "relevance_status": "relevant",
            "relevance_reason": "The generated test directly exercises the reported function.",
            "relevance_evidence": [
                "filter_positive_numbers([5, 'hello', 0, 2])",
            ],
        }

    def test_matching_repository_typeerror_from_generated_call_is_reproduced(self):
        generated = self._runtime_exception_generated_test()

        case = {
            "file": "../tmp/test_generated.py",
            "name": generated["test_name"],
            "outcome": "failed",
            "failure_type": "TypeError",
            "failure_message": "'>' not supported between instances of 'str' and 'int'",
            "failure_details": (
                "def test_filter_positive_numbers_rejects_non_numeric():\n"
                ">       assert filter_positive_numbers([5, 'hello', 0, 2]) == [5, 2]\n"
                "E       TypeError: '>' not supported between instances of 'str' and 'int'\n"
                "\n"
                "/workspace/debugging_lab/broken_examples.py:26: in filter_positive_numbers\n"
                "    return [x for x in numbers if x > 0]\n"
                "/tmp/test_generated.py:2: in test_filter_positive_numbers_rejects_non_numeric\n"
                "    assert filter_positive_numbers([5, 'hello', 0, 2]) == [5, 2]\n"
                "TypeError: '>' not supported between instances of 'str' and 'int'"
            ),
        }

        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "pytest_result": self._structured_result(case),
            },
            generated,
        )

        self.assertEqual(result["status"], "reproduced")
        self.assertEqual(result["category"], "bug_related_runtime_exception")

    def test_runtime_exception_without_repository_function_frame_is_inconclusive(self):
        generated = self._runtime_exception_generated_test()

        case = {
            "file": "../tmp/test_generated.py",
            "name": generated["test_name"],
            "outcome": "failed",
            "failure_type": "TypeError",
            "failure_message": "unsupported operand type",
            "failure_details": (
                "def test_filter_positive_numbers_rejects_non_numeric():\n"
                ">       assert filter_positive_numbers([5, 'hello', 0, 2]) == [5, 2]\n"
                "E       TypeError: unsupported operand type\n"
                "/tmp/test_generated.py:2: in test_filter_positive_numbers_rejects_non_numeric\n"
                "TypeError: unsupported operand type"
            ),
        }

        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "pytest_result": self._structured_result(case),
            },
            generated,
        )

        self.assertEqual(result["status"], "inconclusive")

    def test_import_error_is_not_accepted_as_runtime_reproduction(self):
        generated = self._runtime_exception_generated_test()

        case = {
            "file": "../tmp/test_generated.py",
            "name": generated["test_name"],
            "outcome": "failed",
            "failure_type": "ImportError",
            "failure_message": "cannot import name",
            "failure_details": (
                "ImportError: cannot import name 'filter_positive_numbers'\n"
                "/workspace/debugging_lab/broken_examples.py:1: in <module>\n"
                "ImportError: cannot import name 'filter_positive_numbers'"
            ),
        }

        result = verify_test_execution(
            {
                "status": "failed",
                "pytest_started": True,
                "exit_code": 1,
                "pytest_result": self._structured_result(case),
            },
            generated,
        )

        self.assertEqual(result["status"], "inconclusive")


if __name__ == "__main__":
    unittest.main()

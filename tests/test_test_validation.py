import unittest

from app.test_validation import validate_pytest_source


class GeneratedTestValidationTests(unittest.TestCase):
    def test_accepts_behavior_based_assertion(self):
        validate_pytest_source("def test_login():\n    assert login() is not None\n")

    def test_rejects_unconditional_false_assertion(self):
        with self.assertRaisesRegex(ValueError, "unconditional failing assertion"):
            validate_pytest_source("def test_bug():\n    assert False\n")

    def test_rejects_constant_false_comparison(self):
        with self.assertRaisesRegex(ValueError, "unconditional failing assertion"):
            validate_pytest_source("def test_bug():\n    assert 1 == 2\n")

    def test_rejects_direct_forced_failure(self):
        with self.assertRaisesRegex(ValueError, "pytest.fail"):
            validate_pytest_source("import pytest\ndef test_bug():\n    pytest.fail('bug')\n")


if __name__ == "__main__":
    unittest.main()

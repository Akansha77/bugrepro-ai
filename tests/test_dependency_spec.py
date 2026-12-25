import tempfile
import unittest
from pathlib import Path

from app.dependency_spec import DependencySpecError, collect_dependency_requirements
from app.repository_analyzer import detect_dependency_files


class DependencySpecTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repository = Path(self.temp_dir.name)
        self.addCleanup(self.temp_dir.cleanup)

    def write(self, name, content):
        (self.repository / name).write_text(content, encoding="utf-8")

    def test_reads_requirements_and_deduplicates(self):
        self.write("requirements.txt", "requests>=2.30\n# comment\nrequests>=2.30\n")
        self.assertEqual(collect_dependency_requirements(str(self.repository)), ["requests>=2.30"])

    def test_reads_pep621_dependencies_without_optional_groups(self):
        self.write(
            "pyproject.toml",
            '[project]\ndependencies = ["requests>=2", "pydantic"]\n'
            '[project.optional-dependencies]\ntest = ["pytest-cov"]\n',
        )
        self.assertEqual(
            collect_dependency_requirements(str(self.repository)),
            ["requests>=2", "pydantic"],
        )

    def test_reads_literal_setup_py_without_executing_it(self):
        self.write(
            "setup.py",
            'import os\nos.system("should not run")\n'
            'from setuptools import setup\nsetup(install_requires=["requests>=2"])\n',
        )
        self.assertEqual(collect_dependency_requirements(str(self.repository)), ["requests>=2"])

    def test_reads_setup_cfg_runtime_dependencies(self):
        self.write("setup.cfg", "[options]\ninstall_requires =\n    requests>=2\n    idna\n")
        self.assertEqual(
            collect_dependency_requirements(str(self.repository)), ["requests>=2", "idna"]
        )

    def test_repository_analyzer_detects_setup_cfg(self):
        self.write("setup.cfg", "[options]\ninstall_requires = requests\n")
        self.assertEqual(detect_dependency_files(str(self.repository)), ["setup.cfg"])

    def test_missing_dependency_files_means_no_install_needed(self):
        self.assertEqual(collect_dependency_requirements(str(self.repository)), [])

    def test_rejects_dependency_list_over_install_limit(self):
        from app.dependency_spec import MAX_DEPENDENCY_REQUIREMENTS

        requirements = "\n".join(f"package-{index}" for index in range(MAX_DEPENDENCY_REQUIREMENTS + 1))
        (self.repository / "requirements.txt").write_text(requirements, encoding="utf-8")

        with self.assertRaisesRegex(DependencySpecError, "exceeds the limit"):
            collect_dependency_requirements(str(self.repository))

    def test_malformed_requirements_are_rejected(self):
        self.write("requirements.txt", "not a valid requirement !!!\n")
        with self.assertRaisesRegex(DependencySpecError, "Malformed dependency"):
            collect_dependency_requirements(str(self.repository))

    def test_malformed_toml_setup_cfg_and_setup_py_are_rejected(self):
        malformed_specs = [
            ("pyproject.toml", "[project\ndependencies = [\"requests\"]"),
            ("setup.cfg", "[options\ninstall_requires = requests"),
            ("setup.py", "def setup(:\n"),
        ]
        for filename, content in malformed_specs:
            with self.subTest(filename=filename):
                self.write(filename, content)
                with self.assertRaises(DependencySpecError):
                    collect_dependency_requirements(str(self.repository))
                (self.repository / filename).unlink()

    def test_dynamic_setup_py_is_rejected_without_execution(self):
        self.write(
            "setup.py",
            'from setuptools import setup\nsetup(install_requires=read_requirements())\n',
        )
        with self.assertRaisesRegex(DependencySpecError, "never executed"):
            collect_dependency_requirements(str(self.repository))

    def test_package_install_directives_are_rejected(self):
        self.write("requirements.txt", "-e git+https://example.invalid/repo.git\n")
        with self.assertRaises(DependencySpecError):
            collect_dependency_requirements(str(self.repository))

    def test_poetry_dependencies_are_reported_as_unsupported(self):
        self.write("pyproject.toml", '[tool.poetry.dependencies]\nrequests = "^2"\n')
        with self.assertRaisesRegex(DependencySpecError, "Poetry dependency declarations"):
            collect_dependency_requirements(str(self.repository))


if __name__ == "__main__":
    unittest.main()

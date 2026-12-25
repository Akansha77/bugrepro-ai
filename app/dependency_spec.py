"""Read a deliberately small, static subset of Python dependency metadata."""

import ast
import configparser
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    from pip._vendor import tomli as tomllib

from pip._vendor.packaging.requirements import InvalidRequirement, Requirement


RECOGNIZED_FILES = ("requirements.txt", "pyproject.toml", "setup.py", "setup.cfg")
UNSUPPORTED_FILES = ("Pipfile", "Pipfile.lock", "poetry.lock")
MAX_DEPENDENCY_FILE_BYTES = 64_000
MAX_DEPENDENCY_REQUIREMENTS = 256


class DependencySpecError(ValueError):
    """A dependency file is unsafe, malformed, or outside the supported subset."""


def _parse_requirement(line: str, source: str) -> str:
    if line.startswith(("-", ".", "\\")) or " @ " in line:
        raise DependencySpecError(
            f"Unsupported dependency directive in {source}; only public package requirements are allowed"
        )
    try:
        requirement = Requirement(line)
    except InvalidRequirement as error:
        raise DependencySpecError(f"Malformed dependency specification in {source}") from error
    if requirement.url:
        raise DependencySpecError(f"Direct URL dependencies are unsupported in {source}")
    return str(requirement)


def _requirements_lines(value: str, source: str) -> list[str]:
    requirements = []
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if " #" in line:
            line = line.split(" #", 1)[0].rstrip()
        requirements.append(_parse_requirement(line, source))
    return requirements


def _read_manifest(path: Path, repository: Path) -> str:
    try:
        resolved = path.resolve()
    except OSError as error:
        raise DependencySpecError(f"Could not resolve dependency file {path.name}") from error
    if not resolved.is_relative_to(repository):
        raise DependencySpecError(f"Dependency file {path.name} resolves outside the repository")
    try:
        size = resolved.stat().st_size
    except OSError as error:
        raise DependencySpecError(f"Could not inspect dependency file {path.name}") from error
    if size > MAX_DEPENDENCY_FILE_BYTES:
        raise DependencySpecError(f"Dependency file {path.name} is too large")
    try:
        return resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise DependencySpecError(f"Could not read dependency file {path.name}") from error


def _setup_py_requirements(content: str) -> list[str]:
    try:
        tree = ast.parse(content)
    except SyntaxError as error:
        raise DependencySpecError("Malformed setup.py") from error

    requirements = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else (
            node.func.attr if isinstance(node.func, ast.Attribute) else ""
        )
        if name != "setup":
            continue
        install_requires = next(
            (keyword.value for keyword in node.keywords if keyword.arg == "install_requires"),
            None,
        )
        if install_requires is None:
            continue
        try:
            values = ast.literal_eval(install_requires)
        except (ValueError, TypeError) as error:
            raise DependencySpecError(
                "Dynamic setup.py install_requires is unsupported; repository setup code is never executed"
            ) from error
        if not isinstance(values, (list, tuple)) or not all(isinstance(item, str) for item in values):
            raise DependencySpecError("setup.py install_requires must be a literal list of strings")
        requirements.extend(_parse_requirement(item, "setup.py") for item in values)
    return requirements


def _pyproject_requirements(content: str) -> list[str]:
    try:
        data = tomllib.loads(content)
    except (ValueError, TypeError) as error:
        raise DependencySpecError("Malformed pyproject.toml") from error
    project = data.get("project", {})
    if not isinstance(project, dict):
        raise DependencySpecError("pyproject.toml [project] must be a table")
    dynamic = project.get("dynamic", [])
    if not isinstance(dynamic, list) or not all(isinstance(item, str) for item in dynamic):
        raise DependencySpecError("pyproject.toml project.dynamic must be an array of strings")
    if "dependencies" in dynamic:
        raise DependencySpecError("Dynamic pyproject dependencies are unsupported")
    values = project.get("dependencies", [])
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise DependencySpecError("pyproject.toml project.dependencies must be an array of strings")
    return [_parse_requirement(item, "pyproject.toml") for item in values]


def _setup_cfg_requirements(content: str) -> list[str]:
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        parser.read_string(content)
    except configparser.Error as error:
        raise DependencySpecError("Malformed setup.cfg") from error
    if not parser.has_option("options", "install_requires"):
        return []
    return _requirements_lines(parser.get("options", "install_requires"), "setup.cfg")


def collect_dependency_requirements(repository_path: str) -> list[str]:
    """Return deduplicated runtime requirements without executing repository code."""
    repository = Path(repository_path).resolve()
    if not repository.is_dir():
        raise FileNotFoundError("Repository directory not found")

    for filename in UNSUPPORTED_FILES:
        if (repository / filename).exists():
            raise DependencySpecError(
                f"{filename} is not supported by the isolated dependency installer"
            )

    requirements = []
    for filename in RECOGNIZED_FILES:
        path = repository / filename
        if not path.exists():
            continue
        content = _read_manifest(path, repository)
        if filename == "requirements.txt":
            current = _requirements_lines(content, filename)
        elif filename == "pyproject.toml":
            current = _pyproject_requirements(content)
        elif filename == "setup.py":
            current = _setup_py_requirements(content)
        else:
            current = _setup_cfg_requirements(content)
        requirements.extend(current)
    pyproject = repository / "pyproject.toml"
    if pyproject.is_file():
        try:
            pyproject_data = tomllib.loads(_read_manifest(pyproject, repository))
        except (ValueError, TypeError) as error:
            raise DependencySpecError("Malformed pyproject.toml") from error
        tool = pyproject_data.get("tool", {})
        if isinstance(tool, dict) and isinstance(tool.get("poetry"), dict):
            poetry = tool["poetry"]
            if poetry.get("dependencies") or poetry.get("group"):
                raise DependencySpecError(
                    "Poetry dependency declarations are unsupported; use static PEP 621 dependencies"
                )
    requirements = list(dict.fromkeys(requirements))
    if len(requirements) > MAX_DEPENDENCY_REQUIREMENTS:
        raise DependencySpecError(
            f"Dependency specification exceeds the limit of {MAX_DEPENDENCY_REQUIREMENTS} requirements"
        )
    return requirements

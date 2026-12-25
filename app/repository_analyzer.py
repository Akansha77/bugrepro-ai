import re
from pathlib import Path
from collections import Counter
import os


# Directories to skip while scanning
IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build"
}
MAX_DISCOVERED_ENTRIES = 20_000
MAX_ANALYZER_FILE_BYTES = 1_000_000


def _walk_repository(repository_path: str):
    """Yield a bounded set of repository entries without following symlinks.

    ``os.walk`` materializes every filename in a directory before yielding it,
    which can itself exhaust memory on a hostile, very large directory. Using
    ``scandir`` lets the entry cap apply as files are encountered.
    """
    repository = Path(repository_path).resolve()
    pending = [repository]
    seen = 0
    while pending and seen < MAX_DISCOVERED_ENTRIES:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if seen >= MAX_DISCOVERED_ENTRIES:
                        return
                    seen += 1
                    if entry.is_symlink():
                        continue
                    path = current / entry.name
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in IGNORED_DIRECTORIES:
                                yield "directory", path
                                pending.append(path)
                        elif entry.is_file(follow_symlinks=False):
                            yield "file", path
                    except OSError:
                        continue
        except OSError:
            continue


# Programming language detection
LANGUAGE_EXTENSIONS = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".cpp": "C++",
    ".c": "C",
    ".go": "Go",
    ".rs": "Rust"
}


def detect_language(repository_path: str):
    language_counts = Counter()
    for kind, path in _walk_repository(repository_path):
        if kind == "file":
            language = LANGUAGE_EXTENSIONS.get(path.suffix.lower())
            if language:
                language_counts[language] += 1

    if not language_counts:
        return "Unknown"

    return min(language_counts, key=lambda language: (-language_counts[language], language))


# Dependency and configuration files
DEPENDENCY_FILES = {
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "Pipfile",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "pom.xml"
}


def detect_dependency_files(repository_path: str):
    found_files = []
    repository = Path(repository_path).resolve()
    for kind, path in _walk_repository(str(repository)):
        if kind == "file" and path.name in DEPENDENCY_FILES:
            found_files.append(path.relative_to(repository).as_posix())

    return sorted(found_files)


# Test framework detection
def detect_test_framework(repository_path: str):
    repository = Path(repository_path).resolve()
    detected_frameworks = set()
    for kind, file_path in _walk_repository(str(repository)):
        if kind != "file" or file_path.suffix.lower() != ".py":
            continue
        if not (
            file_path.name.startswith("test_")
            or file_path.name.endswith("_test.py")
            or file_path.name == "conftest.py"
        ):
            continue
        try:
            if file_path.stat().st_size > MAX_ANALYZER_FILE_BYTES:
                continue
            content = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "import pytest" in content or "from pytest import" in content:
            detected_frameworks.add("pytest")
        if "import unittest" in content or "from unittest import" in content:
            detected_frameworks.add("unittest")

    if not detected_frameworks:
        return "Unknown"

    return " + ".join(sorted(detected_frameworks))


# Test directory detection
TEST_DIRECTORY_NAMES = {
    "test",
    "tests",
    "__tests__"
}


def detect_test_directories(repository_path: str):
    repository = Path(repository_path).resolve()
    found_directories = []
    for kind, full_path in _walk_repository(str(repository)):
        if kind == "directory" and full_path.name.lower() in TEST_DIRECTORY_NAMES:
            found_directories.append(full_path.relative_to(repository).as_posix())

    return sorted(found_directories)


# Source directory detection
SOURCE_DIRECTORY_NAMES = {
    "src",
    "app",
    "lib",
    "source"
}


def detect_source_directories(repository_path: str):
    repository = Path(repository_path).resolve()
    found_directories = []
    for kind, full_path in _walk_repository(str(repository)):
        if kind == "directory" and full_path.name.lower() in SOURCE_DIRECTORY_NAMES:
            found_directories.append(full_path.relative_to(repository).as_posix())

    return sorted(found_directories)


# Repository file listing
def list_repository_files(repository_path: str, max_files: int = 200):
    repository = Path(repository_path).resolve()
    if max_files <= 0:
        return []
    found_files = []
    for kind, file_path in _walk_repository(str(repository)):
        if kind == "file":
            found_files.append(file_path.relative_to(repository).as_posix())

    return sorted(found_files)[:max_files]


def select_relevant_files(
    repository_path: str,
    bug_description: str,
    max_results: int = 10
):
    repository = Path(repository_path).resolve()
    repository_files = list_repository_files(repository_path)

    keyword_aliases = {
        "authentication": ["authentication", "auth", "login", "session", "credential", "token"],
        "authorization": ["authorization", "permission", "access", "role", "auth"],
        "request": ["request", "session", "http", "api"],
        "connection": ["connection", "adapter", "socket", "network", "pool"],
    }
    ignored_keywords = {
        "the", "and", "for", "with", "when", "from", "that", "this",
        "into", "user", "users", "error", "issue", "bug", "fails", "failure",
    }
    bug_keywords = {
        word for word in re.findall(r"[a-zA-Z0-9]+", bug_description.lower())
        if len(word) > 2 and word not in ignored_keywords
    }
    expanded_keywords = set(bug_keywords)
    for keyword in bug_keywords:
        expanded_keywords.update(keyword_aliases.get(keyword, []))

    supported_extensions = {
        ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".cpp", ".c", ".go", ".rs"
    }
    candidates = []
    for file_path in repository_files:
        path = Path(file_path)
        if path.suffix.lower() not in supported_extensions:
            continue

        filename = path.stem.lower()
        directories = [part.lower() for part in path.parts[:-1]]
        score = 0
        for keyword in expanded_keywords:
            if keyword in filename:
                score += 4
            score += sum(2 for directory in directories if keyword in directory)

        absolute_path = (repository / path).resolve()
        try:
            if not absolute_path.is_relative_to(repository):
                continue
            if absolute_path.stat().st_size > MAX_ANALYZER_FILE_BYTES:
                continue
        except OSError:
            continue
        try:
            with absolute_path.open("r", encoding="utf-8", errors="ignore") as source:
                source_text = source.read(min(64_000, MAX_ANALYZER_FILE_BYTES)).lower()
        except OSError:
            source_text = ""
        for keyword in expanded_keywords:
            occurrences = len(re.findall(r"(?<![a-z0-9_])" + re.escape(keyword) + r"(?![a-z0-9_])", source_text))
            score += min(occurrences, 4)

        priority = 0
        if path.suffix.lower() == ".py":
            priority += 3
        if any(directory in {"src", "app", "lib", "source"} for directory in directories):
            priority += 4
        if any(directory in {"tests", "test", "__tests__"} for directory in directories):
            priority -= 2
        candidates.append((file_path, score, priority))

    if not candidates or max_results <= 0:
        return []

    candidates.sort(key=lambda item: (-item[1], -item[2], item[0]))
    if not any(score > 0 for _, score, _ in candidates):
        # Fall back to likely application source files when the report is vague
        # or uses different terms from the code's names.
        candidates.sort(key=lambda item: (-item[2], item[0]))
    else:
        candidates = [item for item in candidates if item[1] > 0]

    return [file_path for file_path, _, _ in candidates[:max_results]]

# Complete repository analysis
def analyze_repository(repository_path: str):
    """
    Analyze a repository and return its project structure.
    """

    analysis = {
        "language": detect_language(repository_path),
        "dependency_files": detect_dependency_files(repository_path),
        "test_framework": detect_test_framework(repository_path),
        "test_directories": detect_test_directories(repository_path),
        "source_directories": detect_source_directories(repository_path),
        "repository_files": list_repository_files(repository_path)
    }

    return analysis


def read_source_file(repository_path: str, relative_file_path: str, max_size: int = 100_000):
    repository = Path(repository_path).resolve()
    file_path = (repository / relative_file_path).resolve()

    # Prevent access outside the cloned repository
    if not file_path.is_relative_to(repository):
        raise ValueError("Access outside repository is not allowed")

    if not file_path.is_file():
        raise FileNotFoundError("File not found")

    if file_path.suffix.lower() not in {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".cpp", ".c", ".go", ".rs"}:
        raise ValueError("Unsupported source file type")

    if file_path.stat().st_size > max_size:
        raise ValueError("File is too large to read")

    return file_path.read_text(
        encoding="utf-8",
        errors="replace"
    )

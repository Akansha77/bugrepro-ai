"""Build bounded, structured source context for downstream AI analysis."""

from pathlib import Path

from app.repository_analyzer import select_relevant_files, read_source_file


DEFAULT_MAX_FILES = 10
DEFAULT_MAX_TOTAL_CHARS = 60_000


def build_code_context(
    repository_path: str,
    bug_description: str,
    max_files: int = DEFAULT_MAX_FILES,
    max_total_chars: int = DEFAULT_MAX_TOTAL_CHARS,
):
    """Collect relevant source files into a predictable, size-limited payload."""
    if not bug_description.strip():
        raise ValueError("Bug description must not be empty")
    if max_files < 1 or max_total_chars < 1:
        raise ValueError("Context limits must be positive")

    repository = Path(repository_path).resolve()
    if not repository.is_dir():
        raise FileNotFoundError("Repository directory not found")

    selected = select_relevant_files(
        str(repository),
        bug_description,
        max_results=max_files,
    )
    files = []
    total_chars = 0
    truncated = False

    for relative_path in selected:
        remaining = max_total_chars - total_chars
        if remaining <= 0:
            truncated = True
            break

        try:
            content = read_source_file(
                str(repository),
                relative_path,
            )
        except (OSError, ValueError) as error:
            files.append({"path": relative_path, "content": None, "error": str(error)})
            continue

        if len(content) > remaining:
            content = content[:remaining]
            truncated = True

        files.append({
            "path": relative_path,
            "content": content,
            "characters": len(content),
        })
        total_chars += len(content)
        if truncated:
            break

    return {
        "bug_description": bug_description.strip(),
        "files": files,
        "file_count": sum(file["content"] is not None for file in files),
        "total_characters": total_chars,
        "truncated": truncated,
    }


import subprocess
import shutil
import uuid
from pathlib import Path


WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"


def _remove_partial_clone(destination: Path) -> None:
    """Remove only this invocation's UUID destination, never a parent or sibling."""
    try:
        workspace = WORKSPACE.resolve()
        candidate = destination.resolve()
        if candidate != workspace and candidate.is_relative_to(workspace):
            shutil.rmtree(candidate, ignore_errors=True)
    except OSError:
        # Preserve the original clone error; a later workspace maintenance task
        # can report an undeletable partial clone without hiding this failure.
        pass


def clone_repository(owner: str, repository: str):
    """
    Clone a public GitHub repository into our workspace.
    """

    # Generate a unique directory for every clone
    clone_id = str(uuid.uuid4())
    destination = WORKSPACE / clone_id

    repository_url = (
        f"https://github.com/{owner}/{repository}.git"
    )

    try:
        WORKSPACE.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--",
                repository_url,
                str(destination.resolve())
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False
        )

        if result.returncode != 0:
            _remove_partial_clone(destination)
            return {
                "success": False,
                "error": (result.stderr or result.stdout or "Git clone failed").strip()[-2000:]
            }

        return {
            "success": True,
            "clone_id": clone_id,
            "repository_path": str(destination.resolve())
        }

    except subprocess.TimeoutExpired:
        _remove_partial_clone(destination)
        return {
            "success": False,
            "error": "Repository cloning timed out"
        }

    except FileNotFoundError:
        _remove_partial_clone(destination)
        return {
            "success": False,
            "error": "Git executable was not found"
        }
    except OSError:
        _remove_partial_clone(destination)
        return {
            "success": False,
            "error": "Repository cloning could not access the local workspace"
        }

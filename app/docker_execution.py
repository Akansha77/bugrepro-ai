"""Execute generated pytest code only in the configured Docker sandbox."""

import logging
import json
import re
import subprocess
import tempfile
import time
from uuid import uuid4
from pathlib import Path

from app.dependency_spec import DependencySpecError, collect_dependency_requirements
from app.sandbox_runner import RESULT_MARKER
from app.docker_sandbox import (
    build_dependency_install_command,
    build_sandbox_command,
)
from app.test_validation import validate_pytest_source


DEFAULT_TIMEOUT_SECONDS = 120
MAX_TEST_CODE_CHARS = 100_000
MAX_LOG_CHARS = 20_000
CLEANUP_TIMEOUT_SECONDS = 10
DEPENDENCY_INSTALL_TIMEOUT_SECONDS = 180
logger = logging.getLogger(__name__)
INFRASTRUCTURE_MARKERS = (
    "cannot connect to the docker daemon",
    "failed to connect to the docker api",
    "error during connect",
    "is the docker daemon running",
    "docker daemon is not running",
    "no such image",
    "pull access denied",
    "manifest unknown",
    "error response from daemon",
    "oci runtime create failed",
    "failed to create shim task",
    "container create",
)
_SECRET_PATTERNS = (
    re.compile(r"(?i)(\b(?:api[_-]?key|token|password|secret)\b\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s]+"),
)


class DockerExecutionError(RuntimeError):
    pass


def _safe_output(value: object) -> str:
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = value if isinstance(value, str) else ""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(r"\1[REDACTED]", text)
    return text[-MAX_LOG_CHARS:]


def _docker_error(completed: subprocess.CompletedProcess) -> bool:
    output = f"{completed.stdout or ''}\n{completed.stderr or ''}".lower()
    # Docker reserves 125-127 for CLI/runtime errors; pytest uses 0-5.
    return completed.returncode in {125, 126, 127} or any(
        marker in output for marker in INFRASTRUCTURE_MARKERS
    )


def _infrastructure_result(stage: str, message: str, duration: float) -> dict:
    return {
        "status": "infrastructure_error",
        "infrastructure_stage": stage,
        "pytest_started": False,
        "exit_code": None,
        "stdout": "",
        "stderr": _safe_output(message),
        "duration_seconds": round(duration, 3),
    }


def _dependency_result(message: str, duration: float, stdout: str = "", stderr: str = "") -> dict:
    return {
        "status": "dependency_error",
        "dependency_stage": "installation",
        "pytest_started": False,
        "exit_code": None,
        "stdout": _safe_output(stdout),
        "stderr": _safe_output(message if not stderr else f"{message}\n{stderr}"),
        "duration_seconds": round(duration, 3),
    }


def _cleanup_container(cid_path: Path) -> None:
    if not cid_path.is_file():
        return
    try:
        container_id = cid_path.read_text(encoding="ascii").strip()
        if container_id and re.fullmatch(r"[0-9a-fA-F]{12,64}", container_id):
            result = subprocess.run(
                ["docker", "rm", "--force", container_id],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=CLEANUP_TIMEOUT_SECONDS,
                check=False,
            )
            if result.returncode != 0:
                logger.warning(
                    "Could not remove temporary Docker container (Docker exit %s)",
                    result.returncode,
                )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        logger.warning("Could not remove temporary Docker container (cleanup error)")
    finally:
        try:
            cid_path.unlink(missing_ok=True)
        except OSError:
            pass


def _run_container(command: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _extract_pytest_result(stdout: str) -> tuple[str, dict | None]:
    """Remove the runner's final JSON marker from user-facing pytest logs."""
    lines = stdout.splitlines(keepends=True)
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index].rstrip("\r\n")
        if not line.startswith(RESULT_MARKER):
            continue
        try:
            result = json.loads(line[len(RESULT_MARKER):])
        except (json.JSONDecodeError, TypeError):
            return stdout, None
        if not isinstance(result, dict) or result.get("schema_version") != 1:
            return stdout, None
        visible = "".join(lines[:index] + lines[index + 1:])
        return visible, result
    return stdout, None


def _sanitize_pytest_result(result: dict | None) -> dict | None:
    if result is None:
        return None
    sanitized = dict(result)
    cases = result.get("cases")
    if isinstance(cases, list):
        sanitized["cases"] = [
            {
                key: _safe_output(case.get(key, ""))
                if key in {"file", "class_name", "name", "failure_type", "failure_message", "failure_details"}
                else case.get(key)
                for key in ("file", "class_name", "name", "outcome", "failure_type", "failure_message", "failure_details")
            }
            for case in cases[:4]
            if isinstance(case, dict)
        ]
    return sanitized


def execute_sandboxed_test(
    repository_path: str,
    test_code: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict:
    if not test_code.strip():
        raise ValueError("Generated test code must not be empty")
    if len(test_code) > MAX_TEST_CODE_CHARS:
        raise ValueError("Generated test code is too large")
    validate_pytest_source(test_code)
    if timeout_seconds < 1 or timeout_seconds > DEFAULT_TIMEOUT_SECONDS:
        raise ValueError("Timeout must be between 1 and 120 seconds")

    repository = Path(repository_path).resolve()
    if not repository.is_dir():
        raise FileNotFoundError("Repository directory not found")

    try:
        requirements = collect_dependency_requirements(str(repository))
    except DependencySpecError as error:
        return _dependency_result(str(error), 0)

    with tempfile.TemporaryDirectory(prefix="bugrepro-test-") as temp_dir:
        test_path = Path(temp_dir) / "test_generated.py"
        run_cid_path = Path(temp_dir) / "test-container.id"
        test_path.write_text(test_code, encoding="utf-8")
        started = time.monotonic()
        dependency_volume = None
        try:
            if requirements:
                dependency_volume = f"bugrepro-deps-{uuid4().hex}"
                try:
                    volume_created = _run_container(
                        ["docker", "volume", "create", dependency_volume],
                        CLEANUP_TIMEOUT_SECONDS,
                    )
                except subprocess.TimeoutExpired:
                    return _infrastructure_result(
                        "dependency_volume_create",
                        "Docker dependency volume creation timed out.",
                        time.monotonic() - started,
                    )
                if volume_created.returncode != 0:
                    return _infrastructure_result(
                        "dependency_volume_create",
                        volume_created.stderr or volume_created.stdout or "Docker volume creation failed",
                        time.monotonic() - started,
                    )

                manifest_path = Path(temp_dir) / "requirements.generated.txt"
                manifest_path.write_text("\n".join(requirements) + "\n", encoding="utf-8")
                install_cid_path = Path(temp_dir) / "install-container.id"
                install_command = build_dependency_install_command(
                    str(repository), str(manifest_path), dependency_volume,
                    cidfile=str(install_cid_path),
                )
                try:
                    install_result = _run_container(
                        install_command, DEPENDENCY_INSTALL_TIMEOUT_SECONDS
                    )
                except subprocess.TimeoutExpired as error:
                    return _dependency_result(
                        "Dependency installation timed out after 180 seconds.",
                        time.monotonic() - started,
                        stdout=_safe_output(error.stdout),
                        stderr=_safe_output(error.stderr),
                    )
                except FileNotFoundError:
                    return _infrastructure_result(
                        "dependency_install_startup", "Docker executable was not found",
                        time.monotonic() - started,
                    )
                except OSError as error:
                    return _infrastructure_result(
                        "dependency_install_startup", str(error) or "Docker execution could not be started",
                        time.monotonic() - started,
                    )
                finally:
                    _cleanup_container(install_cid_path)

                if install_result.returncode != 0:
                    if _docker_error(install_result):
                        return _infrastructure_result(
                            "dependency_install_startup",
                            install_result.stderr or install_result.stdout or "Docker could not start dependency installation",
                            time.monotonic() - started,
                        )
                    return _dependency_result(
                        _dependency_failure_message(
                            f"{install_result.stdout or ''}\n{install_result.stderr or ''}"
                        ),
                        time.monotonic() - started,
                        stdout=install_result.stdout,
                        stderr=install_result.stderr,
                    )

            command = build_sandbox_command(
                str(repository), str(test_path), cidfile=str(run_cid_path),
                dependency_volume=dependency_volume,
            )
            completed = _run_container(command, timeout_seconds)
        except subprocess.TimeoutExpired as error:
            stdout = error.stdout or ""
            stderr = error.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            return {
                "status": "timed_out",
                "pytest_started": None,
                "exit_code": None,
                "stdout": _safe_output(stdout),
                "stderr": _safe_output(stderr),
                "duration_seconds": round(time.monotonic() - started, 3),
            }
        except FileNotFoundError:
            return _infrastructure_result(
                "docker_startup", "Docker executable was not found", time.monotonic() - started
            )
        except OSError as error:
            return _infrastructure_result(
                "docker_startup", str(error) or "Docker execution could not be started",
                time.monotonic() - started,
            )
        finally:
            # --rm handles normal exits; explicitly remove leftovers if the Docker
            # client was interrupted while its container was still running.
            _cleanup_container(run_cid_path)
            if dependency_volume:
                try:
                    cleanup_result = _run_container(
                        ["docker", "volume", "rm", "--force", dependency_volume],
                        CLEANUP_TIMEOUT_SECONDS,
                    )
                    if cleanup_result.returncode != 0:
                        logger.warning(
                            "Could not remove temporary dependency volume %s (Docker exit %s)",
                            dependency_volume,
                            cleanup_result.returncode,
                        )
                except (OSError, subprocess.SubprocessError) as error:
                    logger.warning(
                        "Could not remove temporary dependency volume %s (%s)",
                        dependency_volume,
                        type(error).__name__,
                    )

    visible_stdout, pytest_result = _extract_pytest_result(completed.stdout or "")
    # Once the isolated runner confirms pytest started, error-like words in test
    # output cannot turn an actual pytest result into an infrastructure failure.
    infrastructure_error = (
        _docker_error(completed)
        if not (pytest_result and pytest_result.get("pytest_started") is True)
        else False
    )
    pytest_started = (
        pytest_result.get("pytest_started")
        if pytest_result is not None
        else not infrastructure_error
    )

    return {
        "status": (
            "infrastructure_error" if infrastructure_error else
            "passed" if completed.returncode == 0 else "failed"
        ),
        "infrastructure_stage": "container_startup" if infrastructure_error else None,
        "pytest_started": pytest_started,
        "exit_code": completed.returncode,
        "stdout": _safe_output(visible_stdout),
        "stderr": _safe_output(completed.stderr),
        "duration_seconds": round(time.monotonic() - started, 3),
        "pytest_result": _sanitize_pytest_result(pytest_result),
    }


def _dependency_failure_message(stderr: str | None) -> str:
    """Return a concise actionable reason while retaining sanitized pip output."""
    lowered = (stderr or "").lower()
    if "no space left on device" in lowered or "errno 28" in lowered:
        return (
            "Dependency installation ran out of temporary or volume storage. "
            "Pip temporary files are staged on the temporary dependency volume."
        )
    if "no matching distribution found" in lowered or "could not find a version" in lowered:
        return "No compatible binary wheel was found for one or more dependencies."
    if "resolutionimpossible" in lowered or "conflicting dependencies" in lowered:
        return "Repository dependency requirements conflict and could not be resolved."
    if "timed out" in lowered or "readtimeout" in lowered or "connection timed out" in lowered:
        return "Dependency installation failed because package-index access timed out."
    return "Repository dependencies could not be installed."

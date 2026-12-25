"""Build a restricted Docker invocation for later test execution."""

from pathlib import Path


DEFAULT_SANDBOX_IMAGE = "bugrepro-sandbox:latest"
SANDBOX_MEMORY = "512m"
SANDBOX_CPUS = "1"
SANDBOX_PIDS = "64"
INSTALL_TMPFS_SIZE = "512m"


def _restricted_run_prefix(
    network: str,
    cidfile: str | None = None,
    tmpfs_size: str = "64m",
) -> list[str]:
    command = ["docker", "run", "--rm"]
    if cidfile:
        command.extend(["--cidfile", str(Path(cidfile).resolve())])
    command.extend([
        "--network", network,
        "--memory", SANDBOX_MEMORY,
        "--cpus", SANDBOX_CPUS,
        "--pids-limit", SANDBOX_PIDS,
        "--read-only",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "65532:65532",
        "--tmpfs", f"/tmp:rw,nosuid,nodev,size={tmpfs_size}",
        "--env", "PYTHONDONTWRITEBYTECODE=1",
    ])
    return command


def build_sandbox_command(
    repository_path: str,
    generated_test_path: str,
    image: str = DEFAULT_SANDBOX_IMAGE,
    cidfile: str | None = None,
    dependency_volume: str | None = None,
) -> list[str]:
    """Return docker arguments that run one test with restricted host access."""
    repository = Path(repository_path).resolve()
    test_file = Path(generated_test_path).resolve()
    runner_file = Path(__file__).with_name("sandbox_runner.py").resolve()
    if not repository.is_dir():
        raise FileNotFoundError("Repository directory not found")
    if not test_file.is_file():
        raise FileNotFoundError("Generated test file not found")
    if not runner_file.is_file():
        raise FileNotFoundError("Sandbox pytest runner was not found")
    if not image or image.startswith("-"):
        raise ValueError("Invalid sandbox image")

    command = _restricted_run_prefix("none", cidfile)
    command.extend([
        "--mount", f"type=bind,source={repository},target=/repo,readonly",
        "--mount", f"type=bind,source={test_file},target=/tmp/test_generated.py,readonly",
        "--mount", f"type=bind,source={runner_file},target=/tmp/bugrepro-runner.py,readonly",
        "--env", "PYTHONPATH=/repo:/repo/src",
    ])
    if dependency_volume:
        command.extend([
            "--mount",
            f"type=volume,source={dependency_volume},target=/opt/bugrepro-deps,readonly",
            "--env", "PYTHONPATH=/opt/bugrepro-deps:/repo:/repo/src",
        ])
    command.extend([
        "--workdir", "/repo",
        "--entrypoint", "python",
        image,
        "/tmp/bugrepro-runner.py",
        "/tmp/test_generated.py",
    ])
    return command


def build_dependency_install_command(
    repository_path: str,
    requirements_path: str,
    dependency_volume: str,
    image: str = DEFAULT_SANDBOX_IMAGE,
    cidfile: str | None = None,
) -> list[str]:
    """Run pip against a generated manifest in a constrained networked container."""
    repository = Path(repository_path).resolve()
    requirements = Path(requirements_path).resolve()
    if not repository.is_dir():
        raise FileNotFoundError("Repository directory not found")
    if not requirements.is_file():
        raise FileNotFoundError("Generated dependency manifest not found")
    if not dependency_volume or not dependency_volume.replace("-", "").isalnum():
        raise ValueError("Invalid dependency volume")
    if not image or image.startswith("-"):
        raise ValueError("Invalid sandbox image")

    command = _restricted_run_prefix("bridge", cidfile, tmpfs_size=INSTALL_TMPFS_SIZE)
    command.extend([
        "--mount", f"type=bind,source={repository},target=/repo,readonly",
        "--mount", f"type=bind,source={requirements},target=/tmp/requirements.txt,readonly",
        "--mount", f"type=volume,source={dependency_volume},target=/opt/bugrepro-deps",
        "--env", "TMPDIR=/tmp",
        "--entrypoint", "python",
        image,
        "-m", "pip", "install",
        "--disable-pip-version-check",
        "--no-input",
        "--no-cache-dir",
        "--only-binary=:all:",
        "--target", "/opt/bugrepro-deps",
        "-r", "/tmp/requirements.txt",
    ])
    return command

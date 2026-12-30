"""Multi-language test runner auto-detection and validated custom test command profiles."""
from __future__ import annotations

import shlex
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

_SHELL_META = frozenset({";", "|", "&", "`", "$", ">", "<", "\n", "\r"})
_ALLOWED_BINARIES = frozenset(
    {
        "pytest",
        "python",
        "python3",
        "npm",
        "pnpm",
        "yarn",
        "npx",
        "vitest",
        "jest",
        "go",
        "cargo",
    }
)


@dataclass(frozen=True)
class TestProfile:
    language: str
    display_cmd: str
    local_cmd: list[str]
    docker_cmd: str


def validate_custom_test_command(raw_command: str) -> list[str]:
    """Parse and strictly whitelist a user-provided test command without shell interpolation."""
    cleaned = raw_command.strip()
    if not cleaned:
        raise ValueError("Custom test command is empty.")
    if any(ch in cleaned for ch in _SHELL_META):
        raise ValueError(f"Unsafe shell metacharacter in test_command: {cleaned}")

    tokens = shlex.split(cleaned, posix=(sys.platform != "win32"))
    if not tokens:
        raise ValueError("Custom test command has no executable.")
    binary = Path(tokens[0]).name.lower().removesuffix(".exe").removesuffix(".cmd")
    if binary not in _ALLOWED_BINARIES:
        raise ValueError(
            f"Unsupported test executable '{tokens[0]}'. Allowed: {sorted(_ALLOWED_BINARIES)}"
        )
    for arg in tokens[1:]:
        if arg == ".." or "../" in arg or "..\\" in arg:
            raise ValueError(f"Path traversal forbidden in test_command: {arg}")
    return tokens


def _resolve_local_executable(binary: str, *, work_dir: Path, frozen: bool, python_exe: str) -> list[str]:
    lower = binary.lower()
    if lower in {"python", "python3"}:
        return [python_exe]
    if lower == "pytest":
        if frozen:
            return [python_exe, "--run-pytest", str(work_dir)]
        return [python_exe, "-m", "pytest"]
    found = shutil.which(binary)
    if found:
        return [found]
    if sys.platform == "win32" and lower in {"npm", "pnpm", "yarn", "npx"}:
        cmd_found = shutil.which(f"{binary}.cmd")
        if cmd_found:
            return [cmd_found]
    return [binary]


def detect_test_profile(
    repo_dir: Path,
    *,
    custom_command: str = "",
    frozen: bool = False,
    python_exe: str = sys.executable,
) -> TestProfile:
    """Detect Python / Node / Go test runner or build a validated custom command profile."""
    if custom_command.strip():
        tokens = validate_custom_test_command(custom_command)
        binary = Path(tokens[0]).name.lower().removesuffix(".exe").removesuffix(".cmd")
        rest = tokens[1:]
        if binary == "pytest":
            local_cmd = _resolve_local_executable("pytest", work_dir=repo_dir, frozen=frozen, python_exe=python_exe) + rest
            docker_cmd = " ".join(["python", "-m", "pytest", *(shlex.quote(a) for a in rest)])
            lang = "python"
        elif binary in {"python", "python3"}:
            local_cmd = [python_exe, *rest]
            docker_cmd = " ".join(["python", *(shlex.quote(a) for a in rest)])
            lang = "python"
        else:
            local_cmd = _resolve_local_executable(binary, work_dir=repo_dir, frozen=frozen, python_exe=python_exe) + rest
            docker_cmd = " ".join([binary, *(shlex.quote(a) for a in rest)])
            lang = "node" if binary in {"npm", "pnpm", "yarn", "npx", "vitest", "jest"} else binary
        return TestProfile(
            language=lang,
            display_cmd=custom_command.strip(),
            local_cmd=local_cmd,
            docker_cmd=docker_cmd,
        )

    has_python = (
        any((repo_dir / marker).exists() for marker in ("pytest.ini", "pyproject.toml", "setup.py", "requirements.txt"))
        or any(repo_dir.rglob("test_*.py"))
        or any(repo_dir.rglob("*_test.py"))
    )
    if has_python:
        local_cmd = (
            [python_exe, "--run-pytest", str(repo_dir), "-q"]
            if frozen
            else [python_exe, "-m", "pytest", "-q"]
        )
        return TestProfile(
            language="python",
            display_cmd="pytest -q",
            local_cmd=local_cmd,
            docker_cmd="python -m pytest -q",
        )

    if (repo_dir / "package.json").exists():
        use_pnpm = (repo_dir / "pnpm-lock.yaml").exists()
        mgr = "pnpm" if use_pnpm else "npm"
        exe = _resolve_local_executable(mgr, work_dir=repo_dir, frozen=frozen, python_exe=python_exe)
        return TestProfile(
            language="node",
            display_cmd=f"{mgr} test",
            local_cmd=[*exe, "test"],
            docker_cmd=f"{mgr} test",
        )

    if (repo_dir / "go.mod").exists():
        exe = _resolve_local_executable("go", work_dir=repo_dir, frozen=frozen, python_exe=python_exe)
        return TestProfile(
            language="go",
            display_cmd="go test ./...",
            local_cmd=[*exe, "test", "./..."],
            docker_cmd="go test ./...",
        )

    # Default fallback to pytest.
    local_cmd = (
        [python_exe, "--run-pytest", str(repo_dir), "-q"]
        if frozen
        else [python_exe, "-m", "pytest", "-q"]
    )
    return TestProfile(
        language="python",
        display_cmd="pytest -q",
        local_cmd=local_cmd,
        docker_cmd="python -m pytest -q",
    )

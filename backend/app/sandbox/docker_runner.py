from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from app.sandbox.log_trimmer import trim_and_archive_log
from app.sandbox.patch_utils import PatchApplyError, PatchValidationError, apply_unified_patch_to_dir
from app.sandbox.test_profiles import detect_test_profile

LogCallback = Callable[[str, str], Awaitable[None]]
DockerClientFactory = Callable[[], Any]

_IGNORED_COPY_PATTERNS = (
    ".git",
    "__pycache__",
    ".venv",
    ".pylibs",
    ".pytest_cache",
    "node_modules",
    "dist",
    "target",
)

# Container-side Python helper: copies /src into /tmp/work while filtering heavy/unrelated directories.
_CONTAINER_COPY_HELPER = """
import pathlib, shutil

ignore = shutil.ignore_patterns(".git", "__pycache__", ".venv", ".pylibs", ".pytest_cache", "node_modules", "dist", "target")
shutil.copytree(pathlib.Path("/src"), pathlib.Path("/tmp/work"), dirs_exist_ok=True, ignore=ignore)
""".strip()

_CONTAINER_COPY_HELPER_B64 = base64.b64encode(_CONTAINER_COPY_HELPER.encode("utf-8")).decode("ascii")

# Container-side Python helper: decodes PATCH_B64, tries git apply, and falls back to drift-tolerant hunk patching.
_CONTAINER_PATCH_HELPER = """
import base64, os, pathlib, re, subprocess, sys

patch_text = base64.b64decode(os.environ["PATCH_B64"]).decode("utf-8").replace("\\r\\n", "\\n")
patch_file = pathlib.Path("/tmp/patch.diff")
patch_file.write_text(patch_text, encoding="utf-8")

proc = subprocess.run(["git", "apply", "--ignore-whitespace", str(patch_file)], capture_output=True, text=True)
if proc.returncode == 0:
    sys.exit(0)

hunk_re = re.compile(r"^@@\\s+-(\\d+)(?:,\\d+)?\\s+\\+(\\d+)(?:,\\d+)?\\s+@@")
file_patches = []
cur_file, cur_hunk = None, None
for line in patch_text.splitlines():
    if line.startswith(("diff --git ", "--- ")):
        cur_hunk = None
        continue
    if line.startswith("+++ "):
        rel = line[4:].strip().split("\\t", 1)[0].strip()
        if rel.startswith(("a/", "b/")):
            rel = rel[2:]
        cur_file = (rel, [])
        file_patches.append(cur_file)
        cur_hunk = None
        continue
    m = hunk_re.match(line)
    if m and cur_file is not None:
        cur_hunk = (int(m.group(1)), [])
        cur_file[1].append(cur_hunk)
        continue
    if cur_hunk is not None and line.startswith((" ", "+", "-")):
        cur_hunk[1].append(line)

root = pathlib.Path("/tmp/work").resolve()
for rel, hunks in file_patches:
    target = (root / rel).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        sys.stderr.write(f"Fallback patch target invalid: {rel}\\n")
        sys.exit(2)
    orig = target.read_text(encoding="utf-8")
    trailing = orig.endswith("\\n")
    lines = orig.splitlines()
    offset = 0
    for old_start, hlines in hunks:
        old_seq = [l[1:] for l in hlines if l.startswith((" ", "-"))]
        new_seq = [l[1:] for l in hlines if l.startswith((" ", "+"))]
        pref = max(0, old_start - 1 + offset)
        span = len(old_seq)
        idx = None
        if not old_seq:
            idx = min(pref, len(lines))
        elif pref + span <= len(lines) and lines[pref:pref + span] == old_seq:
            idx = pref
        else:
            for d in range(1, len(lines) + 1):
                for cand in (pref - d, pref + d):
                    if 0 <= cand and cand + span <= len(lines) and lines[cand:cand + span] == old_seq:
                        idx = cand
                        break
                if idx is not None:
                    break
        if idx is None:
            sys.stderr.write(f"Fallback patch hunk mismatch in {rel} at line {old_start}\\n")
            sys.exit(2)
        lines[idx:idx + span] = new_seq
        offset += len(new_seq) - span
    target.write_text("\\n".join(lines) + ("\\n" if trailing else ""), encoding="utf-8")
""".strip()

_CONTAINER_PATCH_HELPER_B64 = base64.b64encode(_CONTAINER_PATCH_HELPER.encode("utf-8")).decode("ascii")


def _classify_log_level(line: str) -> str:
    if "FAILED" in line or line.startswith("E ") or "timed out" in line or "Error:" in line:
        return "error"
    return "info"


@dataclass(frozen=True)
class SandboxRunResult:
    exec_id: str
    container_id: str
    exit_code: int
    raw_logs: str
    trimmed_logs: str
    archive_path: str | None
    duration_ms: int


class SandboxRunner(Protocol):
    async def run_pytest(
        self,
        *,
        repo_path: Path,
        proposed_patch: str,
        retry_count: int,
        on_log: LogCallback | None = None,
        test_command: str = "",
    ) -> SandboxRunResult: ...


class MockSandboxRunner:
    """Deterministic zero-dependency sandbox for fast dev runs and unit/integration tests."""

    def __init__(self, archive_dir: Path, step_delay_seconds: float = 0.15) -> None:
        self.archive_dir = archive_dir
        self.step_delay_seconds = step_delay_seconds

    async def run_pytest(
        self,
        *,
        repo_path: Path,
        proposed_patch: str,
        retry_count: int,
        on_log: LogCallback | None = None,
        test_command: str = "",
    ) -> SandboxRunResult:
        started = time.perf_counter()
        exec_id = f"exec_{uuid.uuid4().hex[:8]}"
        container_id = f"mock-sbx-{exec_id[-6:]}"
        has_fix = bool(proposed_patch.strip()) and (
            "current >=" in proposed_patch or "now >=" in proposed_patch
        )

        if not has_fix:
            lines = [
                ("info", f"[sandbox:{container_id}] network=disabled read_only=true mem=512m"),
                ("info", f"$ pytest -q {repo_path.name}"),
                ("info", ".FF"),
                ("error", "FAILURES:"),
                ("error", "______________ test_token_expired_at_exact_boundary ______________"),
                ("error", "    def test_token_expired_at_exact_boundary():"),
                ("error", ">       assert is_token_expired(exp=1700000000, now=1700000000) is True"),
                ("error", "E       assert False is True"),
                ("error", "2 failed, 1 passed in 0.14s"),
            ]
            exit_code = 1
        else:
            lines = [
                ("info", f"[sandbox:{container_id}] applying patch ({len(proposed_patch)} bytes)"),
                ("info", f"$ pytest -q {repo_path.name}"),
                ("info", "..."),
                ("info", "3 passed in 0.11s"),
            ]
            exit_code = 0

        for level, line in lines:
            if on_log is not None:
                await on_log(line, level)
            if self.step_delay_seconds > 0:
                await asyncio.sleep(self.step_delay_seconds / 3)

        raw_logs = "\n".join(line for _, line in lines)
        trim_result = trim_and_archive_log(raw_logs, archive_dir=self.archive_dir, exec_id=exec_id)
        duration_ms = max(1, int((time.perf_counter() - started) * 1000))

        return SandboxRunResult(
            exec_id=exec_id,
            container_id=container_id,
            exit_code=exit_code,
            raw_logs=raw_logs,
            trimmed_logs=trim_result.trimmed_text,
            archive_path=trim_result.archive_path,
            duration_ms=duration_ms,
        )


class LocalTempSandboxRunner:
    """Executes real pytest inside an ephemeral copied directory without touching source repo."""

    def __init__(
        self,
        *,
        archive_dir: Path,
        max_concurrency: int = 3,
        timeout_seconds: int = 30,
        forbid_test_modification: bool = True,
    ) -> None:
        self.archive_dir = archive_dir
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.timeout_seconds = timeout_seconds
        self.forbid_test_modification = forbid_test_modification

    async def run_pytest(
        self,
        *,
        repo_path: Path,
        proposed_patch: str,
        retry_count: int,
        on_log: LogCallback | None = None,
        test_command: str = "",
    ) -> SandboxRunResult:
        async with self.semaphore:
            return await self._run_isolated_copy(repo_path, proposed_patch, on_log, test_command=test_command)

    async def _run_isolated_copy(
        self,
        repo_path: Path,
        proposed_patch: str,
        on_log: LogCallback | None,
        *,
        test_command: str = "",
    ) -> SandboxRunResult:
        started = time.perf_counter()
        exec_id = f"exec_{uuid.uuid4().hex[:8]}"
        container_id = f"local-tmp-{exec_id[-6:]}"
        collected: list[str] = []

        async def _emit(line: str, level: str = "info") -> None:
            collected.append(line)
            if on_log is not None:
                await on_log(line, level)

        temp_dir = Path(tempfile.mkdtemp(prefix=f"prwb_{exec_id}_"))
        exit_code = 1
        proc: asyncio.subprocess.Process | None = None
        try:
            work_dir = temp_dir / "repo"
            shutil.copytree(
                repo_path,
                work_dir,
                ignore=shutil.ignore_patterns(*_IGNORED_COPY_PATTERNS),
            )
            await _emit(f"[sandbox:{container_id}] isolated temp copy ready ({repo_path.name})")

            if proposed_patch.strip():
                try:
                    touched = apply_unified_patch_to_dir(
                        work_dir,
                        proposed_patch,
                        forbid_test_modification=self.forbid_test_modification,
                    )
                    await _emit(f"[sandbox:{container_id}] applied patch to: {', '.join(touched)}")
                except (PatchValidationError, PatchApplyError) as exc:
                    await _emit(f"[sandbox:{container_id}] patch rejected/failed: {exc}", "error")
                    exit_code = 2
                    return self._finalize(exec_id, container_id, exit_code, collected, started)

            try:
                profile = detect_test_profile(
                    work_dir,
                    custom_command=test_command,
                    frozen=bool(getattr(sys, "frozen", False)),
                    python_exe=sys.executable,
                )
            except ValueError as exc:
                await _emit(f"[sandbox:{container_id}] invalid test_command: {exc}", "error")
                return self._finalize(exec_id, container_id, 2, collected, started)

            await _emit(f"$ {profile.display_cmd}  ({profile.language})")
            env = dict(os.environ)
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{work_dir}{os.pathsep}{existing_pp}" if existing_pp else str(work_dir)
            env["PYTHONDONTWRITEBYTECODE"] = "1"

            extra_kwargs: dict[str, Any] = {}
            if sys.platform == "win32":
                extra_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

            proc = await asyncio.create_subprocess_exec(
                *profile.local_cmd,
                cwd=str(work_dir),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                **extra_kwargs,
            )

            async def _drain_stdout() -> None:
                assert proc is not None and proc.stdout is not None
                while True:
                    raw = await proc.stdout.readline()
                    if not raw:
                        break
                    text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    await _emit(text, _classify_log_level(text))

            try:
                await asyncio.wait_for(_drain_stdout(), timeout=self.timeout_seconds)
                exit_code = await asyncio.wait_for(proc.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                exit_code = 124
                await _emit(
                    f"[sandbox:{container_id}] execution timed out after {self.timeout_seconds}s; process killed",
                    "error",
                )
            except asyncio.CancelledError:
                if proc.returncode is None:
                    proc.kill()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                    except Exception:
                        pass
                raise
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        return self._finalize(exec_id, container_id, exit_code, collected, started)

    def _finalize(
        self,
        exec_id: str,
        container_id: str,
        exit_code: int,
        lines: list[str],
        started: float,
    ) -> SandboxRunResult:
        raw_logs = "\n".join(lines)
        trim_result = trim_and_archive_log(raw_logs, archive_dir=self.archive_dir, exec_id=exec_id)
        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        return SandboxRunResult(
            exec_id=exec_id,
            container_id=container_id,
            exit_code=exit_code,
            raw_logs=raw_logs,
            trimmed_logs=trim_result.trimmed_text,
            archive_path=trim_result.archive_path,
            duration_ms=duration_ms,
        )


class DockerSandboxRunner:
    """Zero-trust isolated Docker container runner with live log streaming, drift-tolerant patching, and hard cleanup."""

    def __init__(
        self,
        *,
        image: str,
        archive_dir: Path,
        max_concurrency: int = 3,
        timeout_seconds: int = 30,
        mem_limit: str = "512m",
        nano_cpus: int = 1_000_000_000,
        pids_limit: int = 64,
        forbid_test_modification: bool = True,
        auto_build_deps_image: bool = False,
        client_factory: DockerClientFactory | None = None,
    ) -> None:
        self.image = image
        self.archive_dir = archive_dir
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.timeout_seconds = timeout_seconds
        self.mem_limit = mem_limit
        self.nano_cpus = nano_cpus
        self.pids_limit = pids_limit
        self.forbid_test_modification = forbid_test_modification
        self.auto_build_deps_image = auto_build_deps_image
        self._client_factory = client_factory

    def _create_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory()
        import docker  # Lazy import so unit tests never require a running Docker daemon.

        return docker.from_env()

    def _resolve_execution_image(self, client: Any, repo_path: Path) -> str:
        """Optionally build & cache a two-stage dependency image (prwb-deps:<sha>) while keeping runtime offline."""
        if not self.auto_build_deps_image:
            return self.image
        req_file = repo_path / "requirements.txt"
        pyproject = repo_path / "pyproject.toml"
        if not req_file.is_file() and not pyproject.is_file():
            return self.image

        hasher = hashlib.sha256()
        hasher.update(self.image.encode("utf-8"))
        if req_file.is_file():
            hasher.update(b"\nreq:")
            hasher.update(req_file.read_bytes())
        elif pyproject.is_file():
            hasher.update(b"\npyproject:")
            hasher.update(pyproject.read_bytes())
        deps_tag = f"prwb-deps:{hasher.hexdigest()[:12]}"

        images_api = getattr(client, "images", None)
        if images_api is None:
            return self.image
        try:
            images_api.get(deps_tag)
            return deps_tag
        except Exception:
            pass

        build_dir = Path(tempfile.mkdtemp(prefix="prwb_deps_build_"))
        try:
            if req_file.is_file():
                shutil.copy2(req_file, build_dir / "requirements.txt")
                dockerfile = (
                    f"FROM {self.image}\n"
                    "COPY requirements.txt /tmp/requirements.txt\n"
                    "RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm -f /tmp/requirements.txt\n"
                )
            else:
                shutil.copy2(pyproject, build_dir / "pyproject.toml")
                dockerfile = (
                    f"FROM {self.image}\n"
                    "COPY pyproject.toml /tmp/pyproject.toml\n"
                    "RUN pip install --no-cache-dir /tmp || true\n"
                )
            (build_dir / "Dockerfile").write_text(dockerfile, encoding="utf-8")
            images_api.build(path=str(build_dir), tag=deps_tag, rm=True)
            return deps_tag
        except Exception:
            return self.image
        finally:
            shutil.rmtree(build_dir, ignore_errors=True)

    async def run_pytest(
        self,
        *,
        repo_path: Path,
        proposed_patch: str,
        retry_count: int,
        on_log: LogCallback | None = None,
        test_command: str = "",
    ) -> SandboxRunResult:
        loop = asyncio.get_running_loop()
        cancel_event = threading.Event()
        active_container: list[Any] = [None]
        async with self.semaphore:
            try:
                result, streamed_live = await asyncio.to_thread(
                    self._run_container_sync,
                    repo_path,
                    proposed_patch,
                    loop,
                    on_log,
                    test_command,
                    cancel_event,
                    active_container,
                )
            except asyncio.CancelledError:
                cancel_event.set()
                container = active_container[0]
                if container is not None:
                    try:
                        container.kill()
                    except Exception:
                        pass
                    try:
                        container.remove(force=True)
                    except Exception:
                        pass
                raise

        if on_log is not None and not streamed_live:
            for line in result.trimmed_logs.splitlines():
                await on_log(line, _classify_log_level(line))
        return result

    @staticmethod
    def _supports_streaming_logs(container: Any) -> bool:
        try:
            sig = inspect.signature(container.logs)
            return "stream" in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
        except (TypeError, ValueError):
            return False

    def _run_container_sync(
        self,
        repo_path: Path,
        proposed_patch: str,
        loop: asyncio.AbstractEventLoop | None,
        on_log: LogCallback | None,
        test_command: str = "",
        cancel_event: threading.Event | None = None,
        active_container: list[Any] | None = None,
    ) -> tuple[SandboxRunResult, bool]:
        started = time.perf_counter()
        exec_id = f"exec_{uuid.uuid4().hex[:8]}"

        try:
            profile = detect_test_profile(repo_path, custom_command=test_command, frozen=False)
        except ValueError as exc:
            raw_logs = f"Invalid test_command rejected before container launch: {exc}"
            trim_result = trim_and_archive_log(raw_logs, archive_dir=self.archive_dir, exec_id=exec_id)
            duration_ms = max(1, int((time.perf_counter() - started) * 1000))
            return (
                SandboxRunResult(
                    exec_id=exec_id,
                    container_id="rejected-before-launch",
                    exit_code=2,
                    raw_logs=raw_logs,
                    trimmed_logs=trim_result.trimmed_text,
                    archive_path=trim_result.archive_path,
                    duration_ms=duration_ms,
                ),
                False,
            )

        env: dict[str, str] = {
            "PYTHONDONTWRITEBYTECODE": "1",
            "COPY_HELPER_B64": _CONTAINER_COPY_HELPER_B64,
        }
        copy_cmd = "python -c \"import base64,os; exec(base64.b64decode(os.environ['COPY_HELPER_B64']).decode('utf-8'))\""
        if proposed_patch.strip():
            from app.sandbox.patch_utils import validate_unified_patch

            try:
                validate_unified_patch(
                    proposed_patch,
                    forbid_test_modification=self.forbid_test_modification,
                )
            except PatchValidationError as exc:
                raw_logs = f"Patch rejected before container launch: {exc}"
                trim_result = trim_and_archive_log(raw_logs, archive_dir=self.archive_dir, exec_id=exec_id)
                duration_ms = max(1, int((time.perf_counter() - started) * 1000))
                return (
                    SandboxRunResult(
                        exec_id=exec_id,
                        container_id="rejected-before-launch",
                        exit_code=2,
                        raw_logs=raw_logs,
                        trimmed_logs=trim_result.trimmed_text,
                        archive_path=trim_result.archive_path,
                        duration_ms=duration_ms,
                    ),
                    False,
                )

            normalized_patch = proposed_patch.replace("\r\n", "\n")
            env["PATCH_B64"] = base64.b64encode(normalized_patch.encode("utf-8")).decode("ascii")
            env["PATCH_HELPER_B64"] = _CONTAINER_PATCH_HELPER_B64
            shell_cmd = (
                f"{copy_cmd} && cd /tmp/work && "
                "python -c \"import base64,os; exec(base64.b64decode(os.environ['PATCH_HELPER_B64']).decode('utf-8'))\" && "
                f"{profile.docker_cmd}"
            )
        else:
            shell_cmd = f"{copy_cmd} && cd /tmp/work && {profile.docker_cmd}"

        client = self._create_client()
        exec_image = self._resolve_execution_image(client, repo_path)
        container = None
        container_id = "unstarted"
        streamed_live = False
        streamed_lines: list[str] = []
        stream_thread: threading.Thread | None = None

        def _emit_from_thread(line: str) -> None:
            streamed_lines.append(line)
            if on_log is not None and loop is not None:
                fut = asyncio.run_coroutine_threadsafe(on_log(line, _classify_log_level(line)), loop)
                try:
                    fut.result(timeout=2.0)
                except Exception:
                    pass

        try:
            if cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("Execution cancelled before container start.")
            container = client.containers.run(
                image=exec_image,
                command=["sh", "-c", shell_cmd],
                detach=True,
                network_disabled=True,
                read_only=True,
                mem_limit=self.mem_limit,
                nano_cpus=self.nano_cpus,
                pids_limit=self.pids_limit,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                tmpfs={"/tmp": "rw,nosuid,nodev,size=128m"},
                volumes={str(repo_path.resolve()): {"bind": "/src", "mode": "ro"}},
                environment=env,
            )
            if active_container is not None:
                active_container[0] = container
            container_id = str(getattr(container, "short_id", "unknown"))

            if self._supports_streaming_logs(container):
                streamed_live = True

                def _stream_worker() -> None:
                    buffer = ""
                    try:
                        for chunk in container.logs(stdout=True, stderr=True, stream=True, follow=True):
                            text = (
                                chunk.decode("utf-8", errors="replace")
                                if isinstance(chunk, (bytes, bytearray))
                                else str(chunk)
                            )
                            buffer += text
                            while "\n" in buffer:
                                line, buffer = buffer.split("\n", 1)
                                _emit_from_thread(line.rstrip("\r"))
                        if buffer.strip():
                            _emit_from_thread(buffer.rstrip("\r\n"))
                    except Exception:
                        pass

                stream_thread = threading.Thread(target=_stream_worker, daemon=True)
                stream_thread.start()

            result = container.wait(timeout=self.timeout_seconds)
            exit_code = int(result.get("StatusCode", 1))
            if stream_thread is not None:
                stream_thread.join(timeout=3.0)
                raw_logs = "\n".join(streamed_lines)
            else:
                raw_bytes = container.logs(stdout=True, stderr=True)
                raw_logs = (
                    raw_bytes.decode("utf-8", errors="replace")
                    if isinstance(raw_bytes, (bytes, bytearray))
                    else str(raw_bytes)
                )
        except Exception as exc:
            exit_code = 124
            if container is not None:
                try:
                    container.kill()
                except Exception:
                    pass
            if stream_thread is not None:
                stream_thread.join(timeout=2.0)
            timeout_note = f"Sandbox execution failed or timed out ({self.timeout_seconds}s): {exc}"
            if streamed_live:
                _emit_from_thread(timeout_note)
                raw_logs = "\n".join(streamed_lines)
            else:
                raw_logs = timeout_note
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except Exception:
                    pass
            try:
                client.close()
            except Exception:
                pass

        trim_result = trim_and_archive_log(raw_logs, archive_dir=self.archive_dir, exec_id=exec_id)
        duration_ms = max(1, int((time.perf_counter() - started) * 1000))

        return (
            SandboxRunResult(
                exec_id=exec_id,
                container_id=container_id,
                exit_code=exit_code,
                raw_logs=raw_logs,
                trimmed_logs=trim_result.trimmed_text,
                archive_path=trim_result.archive_path,
                duration_ms=duration_ms,
            ),
            streamed_live,
        )

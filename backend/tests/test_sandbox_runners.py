from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from app.llm.client import DEMO_PATCH_DIFF
from app.sandbox.docker_runner import DockerSandboxRunner, LocalTempSandboxRunner


class _FakeContainer:
    def __init__(self, *, exit_code: int = 0, logs: bytes = b"3 passed\n", raise_on_wait: bool = False, delay: float = 0.0):
        self.short_id = "fake1234"
        self._exit_code = exit_code
        self._logs = logs
        self._raise_on_wait = raise_on_wait
        self._delay = delay
        self.killed = False
        self.removed = False

    def wait(self, timeout: int = 30) -> dict[str, int]:
        if self._delay > 0:
            time.sleep(self._delay)
        if self._raise_on_wait:
            raise TimeoutError("container timed out")
        return {"StatusCode": self._exit_code}

    def logs(self, stdout: bool = True, stderr: bool = True) -> bytes:
        return self._logs

    def kill(self) -> None:
        self.killed = True

    def remove(self, force: bool = False) -> None:
        self.removed = True


class _FakeContainersAPI:
    def __init__(self, container_factory):
        self._factory = container_factory
        self.calls: list[dict[str, Any]] = []
        self.active = 0
        self.max_active = 0

    def run(self, **kwargs) -> _FakeContainer:
        self.calls.append(kwargs)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        container = self._factory()
        orig_remove = container.remove

        def _wrapped_remove(force: bool = False) -> None:
            self.active -= 1
            orig_remove(force=force)

        container.remove = _wrapped_remove  # type: ignore[method-assign]
        return container


class _FakeDockerClient:
    def __init__(self, containers_api: _FakeContainersAPI):
        self.containers = containers_api
        self.closed = False

    def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_docker_sandbox_enforces_zero_trust_flags_and_cleanup(tmp_path: Path):
    created: list[_FakeContainer] = []

    def _make_container():
        c = _FakeContainer(exit_code=0, logs=b"3 passed in 0.10s\n")
        created.append(c)
        return c

    api = _FakeContainersAPI(_make_container)
    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "logs",
        max_concurrency=2,
        timeout_seconds=15,
        client_factory=lambda: _FakeDockerClient(api),
    )

    emitted: list[str] = []

    async def _on_log(line: str, level: str) -> None:
        emitted.append(line)

    result = await runner.run_pytest(
        repo_path=tmp_path,
        proposed_patch=DEMO_PATCH_DIFF,
        retry_count=1,
        on_log=_on_log,
    )

    assert result.exit_code == 0
    assert len(api.calls) == 1
    call = api.calls[0]
    assert call["network_disabled"] is True
    assert call["read_only"] is True
    assert call["cap_drop"] == ["ALL"]
    assert call["security_opt"] == ["no-new-privileges:true"]
    assert call["pids_limit"] == 64
    assert next(iter(call["volumes"].values()))["mode"] == "ro"
    assert "PATCH_B64" in call["environment"]
    assert created[0].removed is True
    assert any("3 passed" in line for line in emitted)


@pytest.mark.asyncio
async def test_docker_sandbox_kills_and_removes_on_timeout(tmp_path: Path):
    created: list[_FakeContainer] = []

    def _make_timeout_container():
        c = _FakeContainer(raise_on_wait=True)
        created.append(c)
        return c

    api = _FakeContainersAPI(_make_timeout_container)
    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "logs",
        timeout_seconds=5,
        client_factory=lambda: _FakeDockerClient(api),
    )

    result = await runner.run_pytest(repo_path=tmp_path, proposed_patch="", retry_count=0)
    assert result.exit_code == 124
    assert created[0].killed is True
    assert created[0].removed is True


@pytest.mark.asyncio
async def test_docker_sandbox_rejects_test_tampering_before_launch(tmp_path: Path):
    api = _FakeContainersAPI(lambda: _FakeContainer())
    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "logs",
        client_factory=lambda: _FakeDockerClient(api),
    )
    bad_patch = "--- a/test_auth.py\n+++ b/test_auth.py\n@@ -1 +1 @@\n-assert False\n+assert True\n"
    result = await runner.run_pytest(repo_path=tmp_path, proposed_patch=bad_patch, retry_count=1)
    assert result.exit_code == 2
    assert len(api.calls) == 0


@pytest.mark.asyncio
async def test_docker_sandbox_concurrency_semaphore(tmp_path: Path):
    api = _FakeContainersAPI(lambda: _FakeContainer(delay=0.08))
    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "logs",
        max_concurrency=2,
        client_factory=lambda: _FakeDockerClient(api),
    )

    await asyncio.gather(
        *[
            runner.run_pytest(repo_path=tmp_path, proposed_patch="", retry_count=0)
            for _ in range(4)
        ]
    )
    assert len(api.calls) == 4
    assert api.max_active <= 2


@pytest.mark.asyncio
async def test_local_temp_sandbox_runs_real_pytest_on_demo_repo(tmp_path: Path):
    demo_repo = Path(__file__).resolve().parents[2] / "evals" / "demo_repo"
    assert demo_repo.is_dir()
    original_auth = (demo_repo / "auth.py").read_text(encoding="utf-8")

    runner = LocalTempSandboxRunner(archive_dir=tmp_path / "logs", timeout_seconds=20)

    baseline = await runner.run_pytest(repo_path=demo_repo, proposed_patch="", retry_count=0)
    assert baseline.exit_code == 1
    assert "2 failed" in baseline.raw_logs

    repaired = await runner.run_pytest(
        repo_path=demo_repo,
        proposed_patch=DEMO_PATCH_DIFF,
        retry_count=1,
    )
    assert repaired.exit_code == 0
    assert "3 passed" in repaired.raw_logs
    # Source repository must remain completely untouched.
    assert (demo_repo / "auth.py").read_text(encoding="utf-8") == original_auth

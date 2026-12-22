from __future__ import annotations

import asyncio
import shutil
import socket
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.llm.client import DEMO_PATCH_DIFF
from app.main import create_app
from app.sandbox.docker_runner import DockerSandboxRunner, LocalTempSandboxRunner
from app.services.cache import RedisCache

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEMO_REPO_SRC = PROJECT_ROOT / "evals" / "demo_repo"


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


def _is_docker_sandbox_ready(image: str = "pr-workbench-sandbox:latest") -> bool:
    try:
        import docker

        client = docker.from_env()
        try:
            client.ping()
            client.images.get(image)
            return True
        finally:
            client.close()
    except Exception:
        return False


async def _wait_until_status(
    client: httpx.AsyncClient,
    thread_id: str,
    target_statuses: set[str],
    timeout: float = 30.0,
):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/api/v1/runs/{thread_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in target_statuses:
            return body
        await asyncio.sleep(0.1)
    raise AssertionError(f"Run {thread_id} did not reach {target_statuses} within {timeout}s")


@pytest.mark.asyncio
async def test_hitl_approve_auto_applies_patch_to_target_repo(tmp_path: Path):
    workspace = tmp_path / "ws"
    repo_copy = workspace / "target_repo"
    shutil.copytree(DEMO_REPO_SRC, repo_copy)

    settings = Settings(
        llm_provider="mock",
        sandbox_mode="local",
        auto_apply_on_approve=True,
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "logs",
        workspace_root=workspace,
        mock_step_delay_seconds=0.0,
    )
    app = create_app(settings=settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "target_repo", "pr_id": "PR-APPLY", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"})
            approval_id = paused["pending_approval"]["approval_id"]

            # Before approval, source file is still untouched.
            assert "return current > exp" in (repo_copy / "auth.py").read_text(encoding="utf-8")

            approve_resp = await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "approve", "feedback": "apply now"},
            )
            assert approve_resp.status_code == 200
            completed = await _wait_until_status(client, thread_id, {"completed"})

            assert completed["patch_applied"] is True
            assert completed["applied_files"] == ["auth.py"]
            assert "已落盘修改文件：auth.py" in completed["final_report"]

            updated_code = (repo_copy / "auth.py").read_text(encoding="utf-8")
            assert "return current >= exp" in updated_code
            assert "return all(scope in granted for scope in required)" in updated_code

            # Verify patched target_repo now passes real pytest directly without any extra patch.
            verifier = LocalTempSandboxRunner(archive_dir=tmp_path / "verify_logs")
            verify_res = await verifier.run_pytest(repo_path=repo_copy, proposed_patch="", retry_count=0)
            assert verify_res.exit_code == 0
            assert "3 passed" in verify_res.raw_logs


@pytest.mark.asyncio
async def test_hitl_approve_respects_explicit_apply_patch_false_override(tmp_path: Path):
    workspace = tmp_path / "ws"
    repo_copy = workspace / "target_repo"
    shutil.copytree(DEMO_REPO_SRC, repo_copy)

    settings = Settings(
        llm_provider="mock",
        sandbox_mode="mock",
        auto_apply_on_approve=True,
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "logs",
        workspace_root=workspace,
        mock_step_delay_seconds=0.0,
    )
    app = create_app(settings=settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "target_repo", "pr_id": "PR-NO-APPLY", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"})
            approval_id = paused["pending_approval"]["approval_id"]

            await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "approve", "apply_patch": False},
            )
            completed = await _wait_until_status(client, thread_id, {"completed"})
            assert completed["patch_applied"] is False
            assert completed["applied_files"] == []
            assert "return current > exp" in (repo_copy / "auth.py").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_real_redis_cache_and_pr_dedup(tmp_path: Path):
    if not _is_port_open("127.0.0.1", 6379):
        pytest.skip("Redis not listening on 127.0.0.1:6379")

    redis_url = "redis://127.0.0.1:6379/15"
    cache = RedisCache(redis_url)
    try:
        await cache._client.flushdb()
        await cache.set_json("prwb:smoke", {"hello": "redis"}, ttl_seconds=30)
        assert await cache.get_json("prwb:smoke") == {"hello": "redis"}
        await cache.delete("prwb:smoke")
        assert await cache.get_json("prwb:smoke") is None
    finally:
        await cache.close()

    settings = Settings(
        llm_provider="mock",
        sandbox_mode="mock",
        redis_url=redis_url,
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "logs",
        workspace_root=PROJECT_ROOT,
        mock_step_delay_seconds=0.0,
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r1 = await client.post(
                "/api/v1/runs",
                json={"repo_path": "evals/demo_repo", "pr_id": "PR-REDIS-1", "token_budget": 12000, "max_retries": 3},
            )
            d1 = await _wait_until_status(client, r1.json()["thread_id"], {"awaiting_approval"})
            assert d1["cache_hit"] is False

            r2 = await client.post(
                "/api/v1/runs",
                json={"repo_path": "evals/demo_repo", "pr_id": "PR-REDIS-2", "token_budget": 12000, "max_retries": 3},
            )
            d2 = await _wait_until_status(client, r2.json()["thread_id"], {"awaiting_approval"})
            assert d2["cache_hit"] is True
            assert d2["token_used"] < d1["token_used"]

    cleanup = RedisCache(redis_url)
    try:
        await cleanup._client.flushdb()
    finally:
        await cleanup.close()


@pytest.mark.asyncio
async def test_real_docker_sandbox_end_to_end_on_demo_repo(tmp_path: Path):
    if not _is_docker_sandbox_ready():
        pytest.skip("Docker daemon or pr-workbench-sandbox:latest image not available")

    original_auth = (DEMO_REPO_SRC / "auth.py").read_text(encoding="utf-8")

    # 1. Direct container smoke test: baseline fails (exit=1), patched passes (exit=0).
    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "docker_logs",
        max_concurrency=2,
        timeout_seconds=30,
    )
    baseline = await runner.run_pytest(repo_path=DEMO_REPO_SRC, proposed_patch="", retry_count=0)
    assert baseline.exit_code == 1
    assert "2 failed" in baseline.raw_logs

    repaired = await runner.run_pytest(
        repo_path=DEMO_REPO_SRC,
        proposed_patch=DEMO_PATCH_DIFF,
        retry_count=1,
    )
    assert repaired.exit_code == 0, f"Docker patched pytest failed:\n{repaired.raw_logs}"
    assert "3 passed" in repaired.raw_logs
    assert (DEMO_REPO_SRC / "auth.py").read_text(encoding="utf-8") == original_auth

    # 2. Full FastAPI + LangGraph workflow backed by real Docker sandbox (+ Redis if up).
    redis_url = "redis://127.0.0.1:6379/15" if _is_port_open("127.0.0.1", 6379) else ""
    settings = Settings(
        llm_provider="mock",
        sandbox_mode="docker",
        redis_url=redis_url,
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "logs",
        workspace_root=PROJECT_ROOT,
        mock_step_delay_seconds=0.0,
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "evals/demo_repo", "pr_id": "PR-DOCKER-E2E", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"}, timeout=45.0)
            assert paused["retry_count"] == 1
            assert len(paused["sandbox_executions"]) == 2
            assert paused["sandbox_executions"][0]["exit_code"] == 1
            assert paused["sandbox_executions"][1]["exit_code"] == 0

            approval_id = paused["pending_approval"]["approval_id"]
            await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "approve", "feedback": "Docker E2E verified"},
            )
            completed = await _wait_until_status(client, thread_id, {"completed"}, timeout=15.0)
            assert "Docker E2E verified" in completed["final_report"]

    if redis_url:
        cleanup = RedisCache(redis_url)
        try:
            await cleanup._client.flushdb()
        finally:
            await cleanup.close()

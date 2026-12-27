from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.deps import AppContainer
from app.llm.client import MockLLMClient, PatchProposalResult
from app.main import create_app


async def _wait_until_status(
    client: httpx.AsyncClient,
    thread_id: str,
    target_statuses: set[str],
    timeout: float = 8.0,
):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/api/v1/runs/{thread_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in target_statuses:
            return body
        await asyncio.sleep(0.05)
    raise AssertionError(f"Run {thread_id} did not reach {target_statuses} within {timeout}s")


class _StubbornBadLLM(MockLLMClient):
    """Always proposes a no-op patch so sandbox fails with the same error hash and trips the breaker."""

    async def generate_patch(
        self,
        *,
        pr_id: str,
        review_issues,
        trimmed_logs: str,
        retry_count: int,
        ast_contexts=None,
        previous_error=None,
        source_contexts=None,
    ) -> PatchProposalResult:
        return PatchProposalResult(
            patch_diff="--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-old\n+still_broken\n",
            summary="attempted fix that does not resolve boundary bug",
            tokens_used=500,
        )


@pytest.mark.asyncio
async def test_full_self_healing_hitl_approve_and_cache_dedup(test_app):
    async with test_app.router.lifespan_context(test_app):
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            create_resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "demo_repo", "pr_id": "PR-42", "token_budget": 12000, "max_retries": 3},
            )
            assert create_resp.status_code == 201
            thread_id = create_resp.json()["thread_id"]

            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"})
            assert paused["retry_count"] == 1
            assert paused["cache_hit"] is False
            assert paused["diff_hash"] != ""
            assert len(paused["ast_contexts"]) >= 1
            assert paused["pending_approval"] is not None
            assert len(paused["sandbox_executions"]) == 2
            assert paused["sandbox_executions"][0]["exit_code"] == 1
            assert paused["sandbox_executions"][1]["exit_code"] == 0

            ckpt_resp = await client.get(f"/api/v1/runs/{thread_id}/checkpoints")
            assert ckpt_resp.status_code == 200
            checkpoints = ckpt_resp.json()["checkpoints"]
            assert len(checkpoints) >= 4
            assert any(c["node"] == "self_healing_fixer" for c in checkpoints)

            approval_id = paused["pending_approval"]["approval_id"]
            approve_resp = await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "approve", "feedback": "LGTM"},
            )
            assert approve_resp.status_code == 200
            assert approve_resp.json()["status"] == "resumed"

            completed = await _wait_until_status(client, thread_id, {"completed"})
            assert completed["pending_approval"]["decision"] == "approve"
            assert "人工批准" in completed["final_report"]

            # Second identical PR hits Diff/AST cache and saves planner tokens.
            second_resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "demo_repo", "pr_id": "PR-42-DUP", "token_budget": 12000, "max_retries": 3},
            )
            second_thread = second_resp.json()["thread_id"]
            second_paused = await _wait_until_status(client, second_thread, {"awaiting_approval"})
            assert second_paused["cache_hit"] is True
            assert second_paused["token_used"] < paused["token_used"]

            # SSE stream replays full history including run_finished.
            async with client.stream("GET", f"/api/v1/runs/{thread_id}/stream") as stream_resp:
                assert stream_resp.status_code == 200
                text = (await stream_resp.aread()).decode("utf-8")
                assert "event: node_state" in text
                assert "event: sandbox_log" in text
                assert "event: hitl_interrupt" in text
                assert "event: run_finished" in text


@pytest.mark.asyncio
async def test_circuit_breaker_stagnant_error_escalates_to_hitl(test_settings: Settings):
    container = AppContainer(
        test_settings,
        llm=_StubbornBadLLM(step_delay_seconds=0.0),
    )
    app = create_app(settings=test_settings, container=container)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "demo_repo", "pr_id": "PR-STUCK", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"})

            # Stagnant failure hash triggers after retry 1 (2 identical failures) instead of looping 3 times.
            assert paused["retry_count"] == 1
            assert paused["circuit_breaker_reason"] is not None
            assert "Stagnant repair" in paused["circuit_breaker_reason"]

            approval_id = paused["pending_approval"]["approval_id"]
            await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "reject", "feedback": "Manual fix needed"},
            )
            final = await _wait_until_status(client, thread_id, {"circuit_broken"})
            assert "熔断转人工" in final["final_report"]


@pytest.mark.asyncio
async def test_crash_restart_resumes_from_sqlite_checkpointer(test_settings: Settings):
    # Phase 1: run until HITL interrupt, then completely shut down app instance #1.
    app1 = create_app(settings=test_settings)
    async with app1.router.lifespan_context(app1):
        transport1 = httpx.ASGITransport(app=app1)
        async with httpx.AsyncClient(transport=transport1, base_url="http://test") as client1:
            resp = await client1.post(
                "/api/v1/runs",
                json={"repo_path": "demo_repo", "pr_id": "PR-CRASH", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client1, thread_id, {"awaiting_approval"})
            approval_id = paused["pending_approval"]["approval_id"]

    # Phase 2: boot brand-new app instance #2 pointing to the same SQLite DB & Checkpointer.
    app2 = create_app(settings=test_settings)
    async with app2.router.lifespan_context(app2):
        transport2 = httpx.ASGITransport(app=app2)
        async with httpx.AsyncClient(transport=transport2, base_url="http://test") as client2:
            approve_resp = await client2.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "approve", "feedback": "Resumed after restart"},
            )
            assert approve_resp.status_code == 200
            completed = await _wait_until_status(client2, thread_id, {"completed"})
            assert completed["pending_approval"]["decision"] == "approve"
            assert "Resumed after restart" in completed["final_report"]


@pytest.mark.asyncio
async def test_time_travel_replay_branches_from_checkpoint(test_app):
    async with test_app.router.lifespan_context(test_app):
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            create_resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "demo_repo", "pr_id": "PR-REPLAY", "token_budget": 12000, "max_retries": 3},
            )
            source_thread = create_resp.json()["thread_id"]
            await _wait_until_status(client, source_thread, {"awaiting_approval"})

            ckpts = (await client.get(f"/api/v1/runs/{source_thread}/checkpoints")).json()["checkpoints"]
            reviewer_ckpt = next(c for c in ckpts if c["node"] == "code_reviewer")

            replay_resp = await client.post(
                f"/api/v1/runs/{source_thread}/replay",
                json={
                    "checkpoint_id": reviewer_ckpt["checkpoint_id"],
                    "max_retries": 2,
                    "instruction_override": "Keep signature backward compatible",
                },
            )
            assert replay_resp.status_code == 201
            new_thread = replay_resp.json()["new_thread_id"]
            assert new_thread != source_thread

            branched_paused = await _wait_until_status(client, new_thread, {"awaiting_approval"})
            assert branched_paused["max_retries"] == 2
            assert branched_paused["pr_id"] == "PR-REPLAY@replay"
            assert branched_paused["pending_approval"] is not None


@pytest.mark.asyncio
async def test_end_to_end_local_sandbox_repairs_real_demo_repo(tmp_path: Path):
    project_root = Path(__file__).resolve().parents[2]
    settings = Settings(
        llm_provider="mock",
        sandbox_mode="local",
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "logs",
        workspace_root=project_root,
        mock_step_delay_seconds=0.0,
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "evals/demo_repo", "pr_id": "PR-REAL-PYTEST", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"}, timeout=15.0)

            assert paused["retry_count"] == 1
            assert len(paused["sandbox_executions"]) == 2
            assert paused["sandbox_executions"][0]["exit_code"] == 1
            assert "2 failed" in paused["sandbox_executions"][0]["log_summary"]
            assert paused["sandbox_executions"][1]["exit_code"] == 0
            assert "3 passed" in paused["sandbox_executions"][1]["log_summary"]

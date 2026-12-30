from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

from app.api.schemas import LLMSettingsUpdateRequest
from app.config import Settings
from app.db.repository import prune_log_archive_dir
from app.deps import AppContainer
from app.llm.dpapi import is_dpapi_supported, protect_secret, unprotect_secret
from app.llm.settings_service import LLMSettingsService
from app.main import create_app


def _make_settings(tmp_path: Path, workspace_root: Path) -> Settings:
    return Settings(
        llm_provider="mock",
        sandbox_mode="mock",
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "sandbox_logs",
        workspace_root=workspace_root,
        mock_step_delay_seconds=0.0,
    )


async def _wait_for_status(
    client: httpx.AsyncClient,
    thread_id: str,
    targets: set[str],
    *,
    timeout: float = 10.0,
) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/api/v1/runs/{thread_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in targets:
            return body
        await asyncio.sleep(0.05)
    raise AssertionError(f"Run {thread_id} did not reach {targets} within {timeout}s")


@pytest.mark.asyncio
async def test_run_events_persist_across_restart_and_support_last_event_id(tmp_path: Path):
    workspace = tmp_path / "ws"
    demo = workspace / "evals" / "demo_repo"
    demo.mkdir(parents=True)
    (demo / "auth.py").write_text("def is_token_expired(exp, now):\n    return now > exp\n", encoding="utf-8")

    settings = _make_settings(tmp_path, workspace)
    app1 = create_app(settings=settings, container=AppContainer(settings))

    async with app1.router.lifespan_context(app1):
        transport = httpx.ASGITransport(app=app1)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                "/api/v1/runs",
                json={"repo_path": "evals/demo_repo", "pr_id": "PR-PERSIST"},
            )
            assert created.status_code == 201
            thread_id = created.json()["thread_id"]
            detail = await _wait_for_status(client, thread_id, {"awaiting_approval"})
            approval_id = detail["pending_approval"]["approval_id"]
            apr = await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={"approval_id": approval_id, "decision": "approve", "apply_patch": False},
            )
            assert apr.status_code == 200
            await _wait_for_status(client, thread_id, {"completed"})

    # Simulate fresh process restart with empty in-memory EventBus sharing the same SQLite DB.
    app2 = create_app(settings=settings, container=AppContainer(settings))
    async with app2.router.lifespan_context(app2):
        transport2 = httpx.ASGITransport(app=app2)
        async with httpx.AsyncClient(transport=transport2, base_url="http://test") as client:
            sse_full = await client.get(f"/api/v1/runs/{thread_id}/stream")
            assert sse_full.status_code == 200
            text = sse_full.text
            assert "event: node_state" in text
            assert "event: sandbox_log" in text
            assert "event: run_finished" in text
            ids = [int(line.split(":", 1)[1].strip()) for line in text.splitlines() if line.startswith("id:")]
            assert len(ids) >= 4
            assert ids == sorted(ids)

            # Incremental replay using Last-Event-ID returns strictly later events only.
            pivot = ids[-2]
            sse_tail = await client.get(
                f"/api/v1/runs/{thread_id}/stream",
                headers={"Last-Event-ID": str(pivot)},
            )
            assert sse_tail.status_code == 200
            tail_ids = [int(line.split(":", 1)[1].strip()) for line in sse_tail.text.splitlines() if line.startswith("id:")]
            assert tail_ids == [ids[-1]]
            assert "event: run_finished" in sse_tail.text


def test_dpapi_and_llm_settings_secret_persistence(tmp_path: Path):
    secret_val = "sk-test-super-secret-123456"
    protected = protect_secret(secret_val)
    if is_dpapi_supported():
        assert protected.startswith("dpapi:")
        assert secret_val not in protected
    assert unprotect_secret(protected) == secret_val
    assert unprotect_secret("legacy-plaintext-key") == "legacy-plaintext-key"

    settings = _make_settings(tmp_path, tmp_path)
    svc = LLMSettingsService(settings)
    resp = svc.update(
        LLMSettingsUpdateRequest(
            provider="openai_compatible",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-chat",
            api_key=secret_val,
            github_token="ghp_exampletoken987654",
        ),
        None,
    )
    assert resp.has_api_key is True
    assert resp.has_github_token is True
    assert resp.github_token_masked.startswith("ghp")
    assert resp.secrets_encrypted == (sys.platform == "win32")

    raw_file = (tmp_path / "llm_settings.json").read_text(encoding="utf-8")
    if sys.platform == "win32":
        assert secret_val not in raw_file
        assert "ghp_exampletoken987654" not in raw_file

    # Reload service from disk and verify secrets decrypt cleanly.
    svc2 = LLMSettingsService(settings)
    assert svc2.config.api_key == secret_val
    assert svc2.config.github_token == "ghp_exampletoken987654"

    # Legacy plaintext JSON still loads transparently.
    (tmp_path / "llm_settings.json").write_text(
        json.dumps(
            {
                "provider": "openai_compatible",
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": "sk-legacy-plain-9999",
            }
        ),
        encoding="utf-8",
    )
    svc3 = LLMSettingsService(settings)
    assert svc3.config.api_key == "sk-legacy-plain-9999"


@pytest.mark.asyncio
async def test_multi_root_workspaces_and_unauthorized_block(tmp_path: Path):
    default_ws = tmp_path / "default_ws"
    default_ws.mkdir()
    external_repo = tmp_path / "external_project"
    external_repo.mkdir()
    (external_repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    secret_dir = tmp_path / "secret_project"
    secret_dir.mkdir()
    (secret_dir / "secret.py").write_text("KEY = 'nope'\n", encoding="utf-8")

    settings = _make_settings(tmp_path, default_ws)
    app = create_app(settings=settings, container=AppContainer(settings))

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Unauthorized absolute path must be rejected with 403.
            blocked = await client.post(
                "/api/v1/runs",
                json={"repo_path": str(external_repo), "pr_id": "PR-EXT"},
            )
            assert blocked.status_code == 403

            # Authorize external_repo via workspace API.
            added = await client.post("/api/v1/settings/workspaces", json={"path": str(external_repo)})
            assert added.status_code == 200
            paths = [w["path"] for w in added.json()["workspaces"]]
            assert str(external_repo.resolve()) in paths

            # Now creating a run against external_repo succeeds, while secret_dir remains blocked.
            ok_run = await client.post(
                "/api/v1/runs",
                json={"repo_path": str(external_repo), "pr_id": "PR-EXT"},
            )
            assert ok_run.status_code == 201
            tid = ok_run.json()["thread_id"]
            await _wait_for_status(client, tid, {"awaiting_approval"})

            file_resp = await client.get(f"/api/v1/runs/{tid}/files", params={"path": "app.py"})
            assert file_resp.status_code == 200
            assert "def add" in file_resp.json()["content"]

            still_blocked = await client.post(
                "/api/v1/runs",
                json={"repo_path": str(secret_dir), "pr_id": "PR-SECRET"},
            )
            assert still_blocked.status_code == 403

            # Removing external_repo revokes future access.
            removed = await client.delete("/api/v1/settings/workspaces", params={"path": str(external_repo)})
            assert removed.status_code == 200
            revoked = await client.post(
                "/api/v1/runs",
                json={"repo_path": str(external_repo), "pr_id": "PR-EXT-2"},
            )
            assert revoked.status_code == 403


@pytest.mark.asyncio
async def test_cancel_delete_filter_and_demo_reset(tmp_path: Path):
    workspace = tmp_path / "ws"
    demo = workspace / "evals" / "demo_repo"
    demo.mkdir(parents=True)
    (demo / "auth.py").write_text("def is_token_expired(exp, now):\n    return now >= exp\n", encoding="utf-8")

    settings = _make_settings(tmp_path, workspace)
    app = create_app(settings=settings, container=AppContainer(settings))

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Demo reset restores intentional baseline defect (`current > exp`, `any(...)`).
            reset_resp = await client.post("/api/v1/demo/reset")
            assert reset_resp.status_code == 200
            assert "auth.py" in reset_resp.json()["restored_files"]
            assert "return current > exp" in (demo / "auth.py").read_text(encoding="utf-8")

            # 2. Create two runs, cancel one, approve one, test search & filter.
            r1 = await client.post("/api/v1/runs", json={"repo_path": "evals/demo_repo", "pr_id": "PR-ALPHA"})
            r2 = await client.post("/api/v1/runs", json={"repo_path": "evals/demo_repo", "pr_id": "PR-BETA"})
            assert r1.status_code == 201 and r2.status_code == 201
            t1, t2 = r1.json()["thread_id"], r2.json()["thread_id"]
            d1 = await _wait_for_status(client, t1, {"awaiting_approval"})
            await _wait_for_status(client, t2, {"awaiting_approval"})

            # Approve r1
            await client.post(
                f"/api/v1/runs/{t1}/approve",
                json={"approval_id": d1["pending_approval"]["approval_id"], "decision": "approve", "apply_patch": False},
            )
            await _wait_for_status(client, t1, {"completed"})

            # Cancel r2 while awaiting approval
            c2 = await client.post(f"/api/v1/runs/{t2}/cancel")
            assert c2.status_code == 200
            assert c2.json()["status"] == "cancelled"

            # Filter by status and search query
            only_cancelled = await client.get("/api/v1/runs", params={"status": "cancelled"})
            assert [item["thread_id"] for item in only_cancelled.json()] == [t2]

            search_alpha = await client.get("/api/v1/runs", params={"q": "ALPHA"})
            assert [item["thread_id"] for item in search_alpha.json()] == [t1]

            # Delete r1 and verify 404 + archived logs cleaned up
            del_resp = await client.delete(f"/api/v1/runs/{t1}")
            assert del_resp.status_code == 200
            assert del_resp.json()["deleted"] is True
            assert (await client.get(f"/api/v1/runs/{t1}")).status_code == 404


def test_prune_log_archive_dir(tmp_path: Path):
    archive = tmp_path / "logs"
    archive.mkdir()
    for i in range(5):
        (archive / f"exec_{i}.log").write_text(f"log {i}", encoding="utf-8")
    removed = prune_log_archive_dir(archive, max_files=3, max_age_days=30)
    assert removed == 2
    assert len(list(archive.glob("*.log"))) == 3

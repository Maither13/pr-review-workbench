from __future__ import annotations

import asyncio
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.deps import AppContainer
from app.llm.client import DEMO_PATCH_DIFF, MockLLMClient, OpenAICompatibleLLMClient, PatchProposalResult
from app.llm.settings_service import LLMSettingsService, validate_base_url
from app.main import create_app
from app.mcp_tools.git_server import CommandWhitelistError, SafeRepoToolBox
from app.sandbox.docker_runner import DockerSandboxRunner
from app.sandbox.patch_utils import PatchValidationError, validate_unified_patch
from app.services.event_bus import EventBus


async def _wait_until_status(
    client: httpx.AsyncClient,
    thread_id: str,
    target_statuses: set[str],
    timeout: float = 10.0,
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


def test_mcp_blocks_no_index_and_unsafe_paths(tmp_path: Path):
    repo = tmp_path / "git_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    toolbox = SafeRepoToolBox(tmp_path)

    for bad_args in (
        ["diff", "--no-index", "/etc/passwd", "/dev/null"],
        ["diff", "--no-index=1"],
        ["diff", "-C/tmp"],
        ["diff", "-ccore.pager=id"],
        ["diff", "C:/Windows/win.ini"],
        ["diff", "../secret.txt"],
        ["diff", "/etc/passwd"],
    ):
        with pytest.raises(CommandWhitelistError):
            toolbox.run_readonly_git("git_repo", bad_args)


def test_patch_validation_blocks_rename_and_test_configs():
    bypasses = [
        "--- a/test_auth.py\n+++ b/tmp_disabled.py\n@@ -1 +1 @@\n-assert True\n+assert False\n",
        (
            "diff --git a/test_auth.py b/disabled.py\n"
            "rename from test_auth.py\n"
            "rename to disabled.py\n"
            "--- a/test_auth.py\n+++ b/disabled.py\n@@ -1 +1 @@\n-a\n+b\n"
        ),
        "--- a/pyproject.toml\n+++ b/pyproject.toml\n@@ -1 +1 @@\n-a\n+addopts = '-k none'\n",
        "--- a/pytest.ini\n+++ b/pytest.ini\n@@ -1 +1 @@\n-a\n+b\n",
        "--- a/setup.cfg\n+++ b/setup.cfg\n@@ -1 +1 @@\n-a\n+b\n",
        "--- a/tox.ini\n+++ b/tox.ini\n@@ -1 +1 @@\n-a\n+b\n",
        "--- a/sitecustomize.py\n+++ b/sitecustomize.py\n@@ -1 +1 @@\n-a\n+b\n",
        "--- a/hook.pth\n+++ b/hook.pth\n@@ -1 +1 @@\n-a\n+b\n",
    ]
    for patch in bypasses:
        with pytest.raises(PatchValidationError, match="test tampering"):
            validate_unified_patch(patch, forbid_test_modification=True)


@pytest.mark.asyncio
async def test_llm_test_connection_blocks_cross_origin_key_exfil_and_ssrf(test_settings: Settings):
    from app.api.schemas import LLMSettingsUpdateRequest, LLMTestRequest

    seen_requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    svc = LLMSettingsService(test_settings, transport=httpx.MockTransport(_handler))
    svc.update(
        LLMSettingsUpdateRequest(
            provider="openai_compatible",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-chat",
            api_key="sk-secret-value-9999",
        ),
        None,
    )

    # Cross-origin test without explicit api_key MUST NOT reuse or leak saved key.
    with pytest.raises(ValueError, match="其他域名"):
        await svc.test_connection(
            LLMTestRequest(base_url="https://attacker.example/v1", model="deepseek-chat", api_key=None)
        )
    assert len(seen_requests) == 0

    # Same-origin test reuses saved key cleanly.
    ok_res = await svc.test_connection(
        LLMTestRequest(base_url="https://api.deepseek.com/v1", model="deepseek-chat", api_key=None)
    )
    assert ok_res.ok is True
    assert len(seen_requests) == 1
    assert seen_requests[0].headers["Authorization"] == "Bearer sk-secret-value-9999"

    # Cloud metadata & link-local SSRF addresses are rejected.
    for ssrf_url in (
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/v1",
        "http://0.0.0.0:8000/v1",
    ):
        with pytest.raises(ValueError):
            validate_base_url(ssrf_url)


@pytest.mark.asyncio
async def test_openai_compatible_client_allows_keyless_loopback():
    captured_headers: list[dict[str, str]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {"summary": "local ollama ok", "patch_diff": DEMO_PATCH_DIFF}
                        )
                    }
                }
            ],
            "usage": {"total_tokens": 42},
        }
        return httpx.Response(200, json=body)

    local_client = OpenAICompatibleLLMClient(
        base_url="http://127.0.0.1:11434/v1",
        api_key="",
        model="qwen2.5-coder:7b",
        transport=httpx.MockTransport(_handler),
    )
    res = await local_client.generate_patch(
        pr_id="PR-OLLAMA",
        review_issues=[],
        trimmed_logs="FAILED",
        retry_count=0,
    )
    assert res.summary == "local ollama ok"
    assert "authorization" not in {k.lower() for k in captured_headers[0]}

    remote_client = OpenAICompatibleLLMClient(
        base_url="https://api.deepseek.com/v1",
        api_key="",
        model="deepseek-chat",
        transport=httpx.MockTransport(_handler),
    )
    with pytest.raises(RuntimeError, match="LLM_API_KEY is required"):
        await remote_client.generate_patch(
            pr_id="PR-REMOTE",
            review_issues=[],
            trimmed_logs="FAILED",
            retry_count=0,
        )


@pytest.mark.asyncio
async def test_create_run_rejects_invalid_and_traversal_repo_path(test_app):
    async with test_app.router.lifespan_context(test_app):
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            traversal = await client.post(
                "/api/v1/runs",
                json={"repo_path": "../outside", "pr_id": "PR-BAD", "token_budget": 12000, "max_retries": 3},
            )
            assert traversal.status_code == 403

            missing = await client.post(
                "/api/v1/runs",
                json={"repo_path": "does_not_exist", "pr_id": "PR-404", "token_budget": 12000, "max_retries": 3},
            )
            assert missing.status_code == 404


class _RecordingLLM(MockLLMClient):
    def __init__(self) -> None:
        super().__init__(step_delay_seconds=0.0)
        self.received_errors: list[str | None] = []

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
        self.received_errors.append(previous_error)
        return await super().generate_patch(
            pr_id=pr_id,
            review_issues=review_issues,
            trimmed_logs=trimmed_logs,
            retry_count=retry_count,
            ast_contexts=ast_contexts,
            previous_error=previous_error,
            source_contexts=source_contexts,
        )


@pytest.mark.asyncio
async def test_hitl_revise_extends_budget_and_clears_instruction_override(test_settings: Settings):
    llm = _RecordingLLM()
    container = AppContainer(test_settings, llm=llm)
    app = create_app(settings=test_settings, container=container)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Start with a tight budget so token_used exceeds budget before revise.
            resp = await client.post(
                "/api/v1/runs",
                json={"repo_path": "demo_repo", "pr_id": "PR-REV", "token_budget": 1000, "max_retries": 3},
            )
            assert resp.status_code == 201
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"})
            first_approval_id = paused["pending_approval"]["approval_id"]
            assert paused["circuit_breaker_reason"] is not None

            revise_resp = await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={
                    "approval_id": first_approval_id,
                    "decision": "revise",
                    "feedback": "Add RFC 7519 boundary comment",
                },
            )
            assert revise_resp.status_code == 200

            # Wait until a brand new approval_id appears after fixer + sandbox rerun.
            deadline = asyncio.get_running_loop().time() + 10.0
            repaused = None
            while asyncio.get_running_loop().time() < deadline:
                detail = (await client.get(f"/api/v1/runs/{thread_id}")).json()
                pa = detail.get("pending_approval")
                if (
                    detail["status"] == "awaiting_approval"
                    and pa
                    and pa["approval_id"] != first_approval_id
                    and pa["resolved_at"] is None
                ):
                    repaused = detail
                    break
                await asyncio.sleep(0.05)

            assert repaused is not None
            assert repaused["token_budget"] > 1000
            assert any(err and "Add RFC 7519 boundary comment" in err for err in llm.received_errors)

            ckpts = (await client.get(f"/api/v1/runs/{thread_id}/checkpoints")).json()["checkpoints"]
            fixer_ckpt = [c for c in ckpts if c["node"] == "self_healing_fixer"][-1]
            assert fixer_ckpt["state"]["instruction_override"] == ""


@pytest.mark.asyncio
async def test_replay_resets_patch_applied_and_readonly_inspection_endpoints(tmp_path: Path):
    project_root = Path(__file__).resolve().parents[2]
    demo_src = project_root / "evals" / "demo_repo"
    workspace = tmp_path / "ws"
    repo_copy = workspace / "demo_repo"
    shutil.copytree(demo_src, repo_copy)

    settings = Settings(
        llm_provider="mock",
        sandbox_mode="mock",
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
                json={"repo_path": "demo_repo", "pr_id": "PR-INSPECT", "token_budget": 12000, "max_retries": 3},
            )
            thread_id = resp.json()["thread_id"]
            paused = await _wait_until_status(client, thread_id, {"awaiting_approval"})

            # 1. GET /diff
            diff_resp = await client.get(f"/api/v1/runs/{thread_id}/diff")
            assert diff_resp.status_code == 200
            assert "auth.py" in diff_resp.json()["raw_diff"]
            assert "current >= exp" in diff_resp.json()["proposed_patch"]

            # 2. GET /files (200 truncated, 403 traversal, 404 missing)
            file_resp = await client.get(f"/api/v1/runs/{thread_id}/files", params={"path": "auth.py", "max_lines": 3})
            assert file_resp.status_code == 200
            assert file_resp.json()["truncated"] is True
            assert len(file_resp.json()["content"].splitlines()) == 3

            bad_file = await client.get(f"/api/v1/runs/{thread_id}/files", params={"path": "../outside.py"})
            assert bad_file.status_code == 403

            missing_file = await client.get(f"/api/v1/runs/{thread_id}/files", params={"path": "nope.py"})
            assert missing_file.status_code == 404

            # 3. GET /executions/{exec_id}/log (archive & fallback)
            exec_record = paused["sandbox_executions"][0]
            log_resp = await client.get(f"/api/v1/runs/{thread_id}/executions/{exec_record['exec_id']}/log")
            assert log_resp.status_code == 200
            assert log_resp.json()["from_archive"] is True

            Path(exec_record["archive_path"]).unlink()
            fallback_resp = await client.get(f"/api/v1/runs/{thread_id}/executions/{exec_record['exec_id']}/log")
            assert fallback_resp.status_code == 200
            assert fallback_resp.json()["from_archive"] is False

            # 4. Approve with apply_patch=True, then replay and confirm patch_applied is reset.
            await client.post(
                f"/api/v1/runs/{thread_id}/approve",
                json={
                    "approval_id": paused["pending_approval"]["approval_id"],
                    "decision": "approve",
                    "apply_patch": True,
                },
            )
            completed = await _wait_until_status(client, thread_id, {"completed"})
            assert completed["patch_applied"] is True

            ckpts = (await client.get(f"/api/v1/runs/{thread_id}/checkpoints")).json()["checkpoints"]
            hitl_ckpt = ckpts[-1]
            replay = await client.post(
                f"/api/v1/runs/{thread_id}/replay",
                json={"checkpoint_id": hitl_ckpt["checkpoint_id"], "max_retries": 2},
            )
            assert replay.status_code == 201
            new_thread = replay.json()["new_thread_id"]
            replayed = await _wait_until_status(client, new_thread, {"awaiting_approval"})
            assert replayed["patch_applied"] is False
            assert replayed["applied_files"] == []


@pytest.mark.asyncio
async def test_docker_sandbox_copy_helper_filters_heavy_dirs(tmp_path: Path):
    calls: list[dict] = []

    class _C:
        short_id = "c12345"

        def wait(self, timeout=30):
            return {"StatusCode": 0}

        def logs(self, stdout=True, stderr=True):
            return b"1 passed\n"

        def remove(self, force=False):
            pass

    class _Client:
        class containers:
            @staticmethod
            def run(**kwargs):
                calls.append(kwargs)
                return _C()

        def close(self):
            pass

    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "logs",
        client_factory=_Client,
    )
    await runner.run_pytest(repo_path=tmp_path, proposed_patch="", retry_count=0)
    assert len(calls) == 1
    call = calls[0]
    assert "COPY_HELPER_B64" in call["environment"]
    helper_src = base64.b64decode(call["environment"]["COPY_HELPER_B64"]).decode("utf-8")
    assert ".git" in helper_src and ".venv" in helper_src and "node_modules" in helper_src
    assert "cp -r" not in call["command"][-1]
    assert "size=128m" in call["tmpfs"]["/tmp"]


@pytest.mark.asyncio
async def test_event_bus_bounds_history_and_sidecar_log_redirection(tmp_path: Path, monkeypatch):
    bus = EventBus(max_threads=2, max_events_per_thread=4)
    await bus.publish("t1", "node_state", {"node": "diff_planner"})
    for idx in range(5):
        await bus.publish("t1", "sandbox_log", {"line": f"line-{idx}"})
    hist = bus.get_history("t1")
    assert len(hist) == 4
    # node_state preserved while oldest sandbox_log evicted
    assert hist[0].event == "node_state"

    await bus.publish("t2", "node_state", {"node": "diff_planner"})
    await bus.publish("t3", "node_state", {"node": "diff_planner"})
    assert len(bus._history) == 2

    # Verify sidecar stdio redirection writes to sidecar.log instead of devnull.
    import sidecar_main

    log_file = tmp_path / "sidecar.log"
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    sidecar_main._ensure_stdio(log_file)
    try:
        print("sidecar-boot-ok", flush=True)
    finally:
        if sys.stdout is not None:
            sys.stdout.close()
    assert "sidecar-boot-ok" in log_file.read_text(encoding="utf-8")

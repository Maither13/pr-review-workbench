from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.analysis.diff_parser import classify_file_risk, parse_unified_diff
from app.llm.client import OpenAICompatibleLLMClient
from app.mcp_tools.git_server import CommandWhitelistError, SafeRepoToolBox
from app.sandbox.docker_runner import DockerSandboxRunner
from app.sandbox.patch_utils import (
    PatchApplyError,
    PatchValidationError,
    apply_unified_patch_to_dir,
    build_unified_diff_from_edits,
)
from app.sandbox.test_profiles import detect_test_profile, validate_custom_test_command
from app.services.github_pr import fetch_github_pr_diff, parse_github_pr_url, post_github_pr_review


def test_diff_parser_word_boundary_risk_and_hunk_aligned_chunks():
    benign_diff = """diff --git a/billing/quota.py b/billing/quota.py
--- a/billing/quota.py
+++ b/billing/quota.py
@@ -1,3 +1,4 @@
 def get_limit():
-    return eval("100")
+    token_budget = 12000
+    return token_budget
"""
    parsed = parse_unified_diff(benign_diff)
    assert len(parsed.files) == 1
    # Removed eval() line and benign `token_budget` must NOT trigger false-positive high risk.
    assert parsed.files[0].risk == "low"

    risky_diff = """diff --git a/utils/runner.py b/utils/runner.py
--- a/utils/runner.py
+++ b/utils/runner.py
@@ -1,2 +1,3 @@
 def run_cmd(cmd):
+    return subprocess.run(cmd, shell=True)
"""
    assert classify_file_risk("utils/runner.py", risky_diff) == "high"

    # Hunk-aligned chunking keeps each @@ hunk intact and preserves --- / +++ headers.
    hunk_a = "@@ -1,3 +1,3 @@\n context_a\n" + "\n".join(f"+line_a_{i} = {'x' * 20}" for i in range(10))
    hunk_b = "@@ -40,3 +40,3 @@\n context_b\n" + "\n".join(f"+line_b_{i} = {'y' * 20}" for i in range(10))
    multi_hunk_diff = f"diff --git a/big.py b/big.py\n--- a/big.py\n+++ b/big.py\n{hunk_a}\n{hunk_b}\n"
    parsed_multi = parse_unified_diff(multi_hunk_diff, max_chunk_chars=450)
    assert len(parsed_multi.chunks) == 2
    for chunk in parsed_multi.chunks:
        assert "--- a/big.py" in chunk
        assert "+++ b/big.py" in chunk
        assert chunk.count("@@ ") == 1


def test_build_unified_diff_from_edits_and_guardrails(tmp_path: Path):
    src = tmp_path / "calc.py"
    src.write_text("def divide(a, b):\n    return a / b\n", encoding="utf-8")
    (tmp_path / "test_calc.py").write_text("assert True\n", encoding="utf-8")

    diff = build_unified_diff_from_edits(
        tmp_path,
        [
            {
                "file_path": "calc.py",
                "search": "def divide(a, b):\n    return a / b",
                "replace": "def divide(a, b):\n    if b == 0:\n        raise ValueError('zero')\n    return a / b",
            }
        ],
    )
    assert "--- a/calc.py" in diff and "+++ b/calc.py" in diff
    touched = apply_unified_patch_to_dir(tmp_path, diff)
    assert touched == ["calc.py"]
    assert "if b == 0:" in src.read_text(encoding="utf-8")

    # Anti-test-tampering still enforced on structured edits.
    with pytest.raises(PatchValidationError, match="test tampering"):
        build_unified_diff_from_edits(
            tmp_path,
            [{"file_path": "test_calc.py", "search": "assert True", "replace": "assert False"}],
        )

    # Missing search block raises clear PatchApplyError.
    with pytest.raises(PatchApplyError, match="not found"):
        build_unified_diff_from_edits(
            tmp_path,
            [{"file_path": "calc.py", "search": "nonexistent_code()", "replace": "pass"}],
        )

    # Ambiguous search block raises PatchApplyError.
    dup = tmp_path / "dup.py"
    dup.write_text("x = 1\ny = 2\nx = 1\n", encoding="utf-8")
    with pytest.raises(PatchApplyError, match="matched 2"):
        build_unified_diff_from_edits(
            tmp_path,
            [{"file_path": "dup.py", "search": "x = 1", "replace": "x = 2"}],
        )


@pytest.mark.asyncio
async def test_llm_readonly_tool_calling_and_reflection_history():
    requests_seen: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        requests_seen.append(body)
        if len(requests_seen) == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "read_repo_file",
                                            "arguments": json.dumps({"rel_path": "helper.py"}),
                                        },
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"total_tokens": 90},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Fixed using helper contract",
                                    "edits": [
                                        {
                                            "file_path": "auth.py",
                                            "search": "return current > exp",
                                            "replace": "return current >= exp",
                                        }
                                    ],
                                }
                            )
                        }
                    }
                ],
                "usage": {"total_tokens": 110},
            },
        )

    client = OpenAICompatibleLLMClient(
        base_url="https://api.example.test/v1",
        api_key="sk-test",
        model="deepseek-chat",
        transport=httpx.MockTransport(_handler),
    )

    def _executor(name: str, args: dict[str, Any]) -> str:
        assert name == "read_repo_file"
        assert args["rel_path"] == "helper.py"
        return "   1| MAX_SKEW = 0"

    res = await client.generate_patch(
        pr_id="PR-99",
        review_issues=[],
        trimmed_logs="AssertionError: expected True",
        retry_count=1,
        repair_history=[
            {
                "attempt": 1,
                "summary": "Bad attempt",
                "patch": "--- a/auth.py\n+++ b/auth.py\n@@ -1 +1 @@\n-a\n+b",
                "error": "AssertionError: still failed",
            }
        ],
        tool_executor=_executor,
    )
    assert len(requests_seen) == 2
    assert "Repair History" in requests_seen[0]["messages"][1]["content"]
    assert "Bad attempt" in requests_seen[0]["messages"][1]["content"]
    assert res.tokens_used == 200
    assert len(res.edits) == 1
    assert res.edits[0]["replace"] == "return current >= exp"
    assert len(res.tool_observations) == 1
    assert "read_repo_file" in res.tool_observations[0]


@pytest.mark.asyncio
async def test_llm_tool_calling_graceful_fallback_on_400():
    calls = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        body = json.loads(request.content.decode("utf-8"))
        if "tools" in body:
            return httpx.Response(400, json={"error": "tools not supported"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"issues": []}'}}], "usage": {"total_tokens": 50}},
        )

    client = OpenAICompatibleLLMClient(
        base_url="https://api.example.test/v1",
        api_key="sk-test",
        model="legacy-model",
        transport=httpx.MockTransport(_handler),
    )
    res = await client.review_code(
        pr_id="PR-1",
        changed_files=[],
        diff_chunks=["diff"],
        tool_executor=lambda n, a: "ok",
    )
    assert calls == 2
    assert res.issues == []


@pytest.mark.asyncio
async def test_github_pr_parse_fetch_and_opt_in_review():
    ref = parse_github_pr_url("https://github.com/Maither13/pr-review-workbench/pull/12/files")
    assert (ref.owner, ref.repo, ref.number) == ("Maither13", "pr-review-workbench", 12)

    with pytest.raises(ValueError):
        parse_github_pr_url("https://example.com/not-a-pr")

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.headers.get("accept") == "application/vnd.github.v3.diff":
            return httpx.Response(200, text="diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x=1\n+x=2\n")
        if request.method == "GET":
            return httpx.Response(
                200,
                json={"title": "Fix bug", "base": {"ref": "main"}, "head": {"ref": "fix-bug"}},
            )
        if request.method == "POST" and request.url.path.endswith("/reviews"):
            assert request.headers.get("authorization") == "Bearer ghp_tok"
            return httpx.Response(200, json={"html_url": "https://github.com/Maither13/pr-review-workbench/pull/12#pullrequestreview-1"})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    data = await fetch_github_pr_diff(ref.canonical_url, token="ghp_tok", transport=transport)
    assert data.title == "Fix bug"
    assert "diff --git a/a.py b/a.py" in data.raw_diff

    review_url = await post_github_pr_review(ref.canonical_url, token="ghp_tok", body="LGTM", transport=transport)
    assert review_url.endswith("#pullrequestreview-1")

    with pytest.raises(ValueError, match="GitHub Token"):
        await post_github_pr_review(ref.canonical_url, token="", body="LGTM", transport=transport)


def test_multi_language_test_profiles_and_validation(tmp_path: Path):
    node_dir = tmp_path / "node_app"
    node_dir.mkdir()
    (node_dir / "package.json").write_text('{"name": "demo"}', encoding="utf-8")
    (node_dir / "pnpm-lock.yaml").write_text("", encoding="utf-8")
    assert detect_test_profile(node_dir).language == "node"
    assert detect_test_profile(node_dir).docker_cmd == "pnpm test"

    go_dir = tmp_path / "go_app"
    go_dir.mkdir()
    (go_dir / "go.mod").write_text("module example.com/demo\n", encoding="utf-8")
    assert detect_test_profile(go_dir).docker_cmd == "go test ./..."

    assert validate_custom_test_command("pytest -k auth -v") == ["pytest", "-k", "auth", "-v"]
    with pytest.raises(ValueError, match="Unsafe shell"):
        validate_custom_test_command("pytest; whoami")
    with pytest.raises(ValueError, match="Unsupported test executable"):
        validate_custom_test_command("rm -rf /")


@pytest.mark.asyncio
async def test_docker_deps_image_cache_and_git_diff_spec(tmp_path: Path):
    repo = tmp_path / "py_deps_repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("httpx==0.28.1\n", encoding="utf-8")
    (repo / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    built_tags: list[str] = []
    run_images: list[str] = []

    class _FakeContainer:
        short_id = "fake1234"
        def wait(self, timeout=30):
            return {"StatusCode": 0}
        def logs(self, stdout=True, stderr=True):
            return b"1 passed in 0.05s\n"
        def kill(self):
            pass
        def remove(self, force=True):
            pass

    class _FakeImages:
        def get(self, tag: str):
            if tag not in built_tags:
                raise KeyError(tag)
            return object()
        def build(self, path: str, tag: str, rm: bool = True):
            built_tags.append(tag)
            return object(), []

    class _FakeContainers:
        def run(self, **kwargs):
            run_images.append(kwargs["image"])
            assert kwargs["network_disabled"] is True
            assert kwargs["read_only"] is True
            return _FakeContainer()

    class _FakeClient:
        images = _FakeImages()
        containers = _FakeContainers()
        def close(self):
            pass

    runner = DockerSandboxRunner(
        image="pr-workbench-sandbox:latest",
        archive_dir=tmp_path / "logs",
        auto_build_deps_image=True,
        client_factory=_FakeClient,
    )
    res1 = await runner.run_pytest(repo_path=repo, proposed_patch="", retry_count=0)
    res2 = await runner.run_pytest(repo_path=repo, proposed_patch="", retry_count=1)
    assert res1.exit_code == 0 and res2.exit_code == 0
    assert len(built_tags) == 1
    assert built_tags[0].startswith("prwb-deps:")
    assert run_images == [built_tags[0], built_tags[0]]

    # Test SafeRepoToolBox.get_pr_diff with diff_spec on a real git repo
    git_repo = tmp_path / "git_spec_repo"
    git_repo.mkdir()
    subprocess.run(["git", "init"], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=git_repo, check=True, capture_output=True)
    (git_repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=git_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=git_repo, check=True, capture_output=True)
    (git_repo / "app.py").write_text("x = 2\n", encoding="utf-8")

    tb = SafeRepoToolBox(tmp_path)
    wt_diff = tb.get_pr_diff("git_spec_repo", diff_spec="working_tree")
    assert "-x = 1" in wt_diff and "+x = 2" in wt_diff

    with pytest.raises(CommandWhitelistError):
        tb.get_pr_diff("git_spec_repo", diff_spec="--ext-diff")

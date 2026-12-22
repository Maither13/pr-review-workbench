from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.analysis.ast_analyzer import analyze_python_source
from app.analysis.diff_parser import compute_diff_hash, parse_unified_diff
from app.llm.client import DEMO_PATCH_DIFF, OpenAICompatibleLLMClient, extract_json_object
from app.sandbox.patch_utils import PatchValidationError, apply_unified_patch_to_dir, validate_unified_patch
from app.services.cache import InMemoryTTLCache

SAMPLE_DIFF = """diff --git a/auth.py b/auth.py
--- a/auth.py
+++ b/auth.py
@@ -10,4 +10,4 @@ def is_token_expired(exp: int, now: int | None = None) -> bool:
     current = int(time.time()) if now is None else now
-    return current > exp
+    return current >= exp
diff --git a/tests/test_auth.py b/tests/test_auth.py
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -1,2 +1,3 @@
 def test_boundary():
+    assert True
"""


def test_parse_unified_diff_and_risk_classification():
    parsed = parse_unified_diff(SAMPLE_DIFF)
    assert len(parsed.files) == 2
    assert parsed.diff_hash == compute_diff_hash(SAMPLE_DIFF)

    auth_file = parsed.files[0]
    assert auth_file.path == "auth.py"
    assert auth_file.risk == "high"
    assert auth_file.additions == 1
    assert auth_file.deletions == 1
    assert 11 in auth_file.changed_lines

    test_file = parsed.files[1]
    assert test_file.path == "tests/test_auth.py"
    assert test_file.risk == "low"


def test_ast_analyzer_extracts_imports_and_touched_symbols():
    src = (
        "import time\n"
        "from typing import Optional\n\n"
        "def is_token_expired(exp: int, now: Optional[int] = None) -> bool:\n"
        "    current = int(time.time()) if now is None else now\n"
        "    return current > exp\n"
    )
    summary = analyze_python_source("auth.py", src, changed_lines=(6,))
    assert summary.syntax_error is None
    assert "time" in summary.imports
    assert "typing.Optional" in summary.imports
    assert summary.touched_symbols == ("is_token_expired",)
    assert "is_token_expired" in summary.to_prompt_context()

    broken = analyze_python_source("bad.py", "def broken(:\n    pass\n")
    assert broken.syntax_error is not None


@pytest.mark.asyncio
async def test_in_memory_ttl_cache_hit_and_expiry():
    cache = InMemoryTTLCache(max_entries=2)
    await cache.set_json("k1", {"v": 1}, ttl_seconds=60)
    assert await cache.get_json("k1") == {"v": 1}

    await cache.set_json("k_short", {"v": 2}, ttl_seconds=0)
    await asyncio.sleep(0.02)
    assert await cache.get_json("k_short") is None
    await cache.close()


def test_patch_validation_blocks_test_tampering_and_traversal():
    test_tamper_patch = """--- a/test_auth.py
+++ b/test_auth.py
@@ -1,2 +1,2 @@
-    assert is_token_expired(10, 10) is True
+    assert is_token_expired(10, 10) is False
"""
    with pytest.raises(PatchValidationError, match="test tampering"):
        validate_unified_patch(test_tamper_patch, forbid_test_modification=True)

    traversal_patch = """--- a/../secret.py
+++ b/../secret.py
@@ -1,1 +1,1 @@
-a = 1
+a = 2
"""
    with pytest.raises(PatchValidationError, match="Path traversal"):
        validate_unified_patch(traversal_patch)

    touched = validate_unified_patch(DEMO_PATCH_DIFF)
    assert touched == ["auth.py"]


def test_apply_unified_patch_handles_line_drift(tmp_path: Path):
    target = tmp_path / "auth.py"
    target.write_text(
        "# extra header line 1\n# extra header line 2\n"
        "def is_token_expired(exp: int, now: int) -> bool:\n"
        "    return now > exp\n",
        encoding="utf-8",
    )
    drifted_patch = """--- a/auth.py
+++ b/auth.py
@@ -1,2 +1,2 @@
 def is_token_expired(exp: int, now: int) -> bool:
-    return now > exp
+    return now >= exp
"""
    touched = apply_unified_patch_to_dir(tmp_path, drifted_patch)
    assert touched == ["auth.py"]
    assert "return now >= exp" in target.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_openai_compatible_client_retries_invalid_json_and_strips_fences():
    assert extract_json_object('```json\n{"ok": true}\n```') == {"ok": True}

    calls = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            content = "not valid json at all"
        else:
            content = '```json\n{"summary": "fixed", "patch_diff": "--- a/auth.py\\n+++ b/auth.py\\n@@ -1 +1 @@\\n-a\\n+b"}\n```'
        body = {
            "choices": [{"message": {"content": content}}],
            "usage": {"total_tokens": 120},
        }
        return httpx.Response(200, content=json.dumps(body), headers={"Content-Type": "application/json"})

    client = OpenAICompatibleLLMClient(
        base_url="https://api.example.test/v1",
        api_key="sk-test",
        model="test-model",
        max_parse_retries=2,
        transport=httpx.MockTransport(_handler),
    )
    res = await client.generate_patch(
        pr_id="PR-1",
        review_issues=[],
        trimmed_logs="FAILED",
        retry_count=0,
    )
    assert calls == 2
    assert res.summary == "fixed"
    assert res.tokens_used == 240

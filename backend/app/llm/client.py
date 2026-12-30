from __future__ import annotations

import asyncio
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

import httpx

from app.api.schemas import ChangedFile, ReviewIssue

_MEIPASS = getattr(sys, "_MEIPASS", None)
PROMPTS_DIR = (Path(_MEIPASS) / "prompts") if _MEIPASS else (Path(__file__).resolve().parent.parent.parent / "prompts")
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)

ToolExecutor = Callable[[str, dict[str, Any]], str]
MAX_TOOL_RESULT_CHARS = 4000

READONLY_REPO_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_repo_file",
            "description": "Read a file inside the current repository (read-only) to inspect cross-file definitions or callers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "rel_path": {"type": "string", "description": "Relative path inside the repository."},
                    "max_lines": {"type": "integer", "default": 160, "minimum": 1, "maximum": 300},
                },
                "required": ["rel_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_symbol",
            "description": "Search for a symbol name across repository source files (read-only).",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Symbol or identifier to search for."},
                    "rel_dir": {"type": "string", "default": ".", "description": "Subdirectory relative to repo root."},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_git_status",
            "description": "Check read-only git status --short for the repository.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


@dataclass(frozen=True)
class DiffPlanResult:
    changed_files: list[ChangedFile]
    diff_chunks: list[str]
    tokens_used: int


@dataclass(frozen=True)
class CodeReviewResult:
    issues: list[ReviewIssue]
    tokens_used: int
    tool_observations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PatchProposalResult:
    patch_diff: str
    summary: str
    tokens_used: int
    edits: list[dict[str, str]] = field(default_factory=list)
    tool_observations: list[str] = field(default_factory=list)


class LLMClient(Protocol):
    async def plan_diff(
        self,
        *,
        pr_id: str,
        raw_diff: str,
        ast_contexts: list[str] | None = None,
    ) -> DiffPlanResult: ...

    async def review_code(
        self,
        *,
        pr_id: str,
        changed_files: list[ChangedFile],
        diff_chunks: list[str],
        ast_contexts: list[str] | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> CodeReviewResult: ...

    async def generate_patch(
        self,
        *,
        pr_id: str,
        review_issues: list[ReviewIssue],
        trimmed_logs: str,
        retry_count: int,
        ast_contexts: list[str] | None = None,
        previous_error: str | None = None,
        source_contexts: dict[str, str] | None = None,
        repair_history: list[dict[str, Any]] | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> PatchProposalResult: ...


# Exact unified diff matching evals/demo_repo/auth.py (applies cleanly in both LocalTemp & Docker runners).
DEMO_PATCH_DIFF = """--- a/auth.py
+++ b/auth.py
@@ -10,11 +10,11 @@ def is_token_expired(exp: int, now: int | None = None) -> bool:
     \"\"\"
     current = int(time.time()) if now is None else now
-    return current > exp
+    return current >= exp
 
 
 def validate_scopes(required: list[str], granted: list[str]) -> bool:
     \"\"\"Return True if all required scopes are present in granted scopes.
 
     Intentional demo defect: uses `any()` instead of `all()`.
     \"\"\"
-    return any(scope in granted for scope in required)
+    return all(scope in granted for scope in required)
"""


def extract_json_object(raw_content: str) -> dict[str, Any]:
    """Extract a JSON object from plain text or Markdown fenced LLM output."""
    cleaned = raw_content.strip()
    if not cleaned:
        raise ValueError("LLM returned empty response content.")

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        parsed = json.loads(fence_match.group(1))
        if isinstance(parsed, dict):
            return parsed

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"Unable to parse JSON object from LLM response: {cleaned[:160]}")


def _estimate_tokens(text_a: str, text_b: str) -> int:
    return max(1, (len(text_a) + len(text_b)) // 4)


def _normalize_edits(raw_edits: Any) -> list[dict[str, str]]:
    if not isinstance(raw_edits, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw_edits:
        if not isinstance(item, dict):
            continue
        file_path = str(item.get("file_path") or item.get("path") or "").strip()
        search = item.get("search")
        replace = item.get("replace")
        if file_path and isinstance(search, str) and isinstance(replace, str) and search:
            result.append({"file_path": file_path, "search": search, "replace": replace})
    return result


class MockLLMClient:
    """Zero-cost deterministic LLM mock for local workbench runs and automated tests."""

    def __init__(self, step_delay_seconds: float = 0.2) -> None:
        self.step_delay_seconds = step_delay_seconds

    async def plan_diff(
        self,
        *,
        pr_id: str,
        raw_diff: str,
        ast_contexts: list[str] | None = None,
    ) -> DiffPlanResult:
        if self.step_delay_seconds > 0:
            await asyncio.sleep(self.step_delay_seconds)
        changed_files = [
            ChangedFile(
                path="auth.py",
                risk="high",
                additions=14,
                deletions=4,
                summary="JWT 过期边界判定与权限作用域校验逻辑",
            ),
            ChangedFile(
                path="test_auth.py",
                risk="low",
                additions=15,
                deletions=0,
                summary="过期时间戳边界与全量 Scope 断言",
            ),
        ]
        chunk = raw_diff[:1600] if raw_diff.strip() else "auth.py: is_token_expired & validate_scopes"
        return DiffPlanResult(changed_files=changed_files, diff_chunks=[chunk], tokens_used=420)

    async def review_code(
        self,
        *,
        pr_id: str,
        changed_files: list[ChangedFile],
        diff_chunks: list[str],
        ast_contexts: list[str] | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> CodeReviewResult:
        if self.step_delay_seconds > 0:
            await asyncio.sleep(self.step_delay_seconds)
        issues = [
            ReviewIssue(
                file_path="auth.py",
                line=12,
                severity="high",
                title="Token 过期边界使用严格大于导致临界秒未失效",
                suggestion="将 `current > exp` 修改为 `current >= exp`，遵循 RFC 7519 exp 语义。",
            ),
            ReviewIssue(
                file_path="auth.py",
                line=20,
                severity="medium",
                title="Scope 校验误用 any() 可能导致越权访问",
                suggestion="将 `any(...)` 改为 `all(...)` 以确保请求满足全部必需权限。",
            ),
        ]
        return CodeReviewResult(issues=issues, tokens_used=680)

    async def generate_patch(
        self,
        *,
        pr_id: str,
        review_issues: list[ReviewIssue],
        trimmed_logs: str,
        retry_count: int,
        ast_contexts: list[str] | None = None,
        previous_error: str | None = None,
        source_contexts: dict[str, str] | None = None,
        repair_history: list[dict[str, Any]] | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> PatchProposalResult:
        if self.step_delay_seconds > 0:
            await asyncio.sleep(self.step_delay_seconds)
        return PatchProposalResult(
            patch_diff=DEMO_PATCH_DIFF,
            summary=f"第 {retry_count + 1} 轮自愈：修复 JWT 过期边界 (`>=`) 与全量 Scope 校验 (`all`)。",
            tokens_used=950,
        )


def _is_loopback_base_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


class OpenAICompatibleLLMClient:
    """OpenAI-compatible async client with JSON extraction, bounded read-only tool loop, and reflection support."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 60.0,
        max_parse_retries: int = 2,
        max_tool_calls: int = 4,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_parse_retries = max_parse_retries
        self.max_tool_calls = max_tool_calls
        self._transport = transport

    def _load_prompt(self, name: str) -> str:
        prompt_path = PROMPTS_DIR / f"{name}.md"
        return prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else ""

    def _build_headers(self) -> dict[str, str]:
        if not self.api_key and not _is_loopback_base_url(self.base_url):
            raise RuntimeError("LLM_API_KEY is required when LLM_PROVIDER=openai_compatible.")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _chat_json_messages(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        messages: list[dict[str, Any]],
        user_prompt_len_ref: str,
        initial_tokens: int = 0,
    ) -> tuple[dict[str, Any], int]:
        total_tokens = initial_tokens
        last_error: Exception | None = None

        for attempt in range(self.max_parse_retries + 1):
            payload = {
                "model": self.model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": messages,
            }
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()

            content = str(body["choices"][0]["message"].get("content") or "")
            usage_tokens = int(body.get("usage", {}).get("total_tokens") or 0)
            total_tokens += usage_tokens or _estimate_tokens(user_prompt_len_ref, content)

            try:
                return extract_json_object(content), total_tokens
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt >= self.max_parse_retries:
                    break
                messages.append({"role": "assistant", "content": content})
                messages.append(
                    {
                        "role": "user",
                        "content": f"上一次输出无法解析为合法 JSON 对象（{exc}）。请仅返回严格合法的 JSON。",
                    }
                )

        raise ValueError(f"LLM failed to produce valid JSON after retries: {last_error}")

    async def _chat_json(self, system_prompt: str, user_prompt: str) -> tuple[dict[str, Any], int]:
        headers = self._build_headers()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
            return await self._chat_json_messages(client, headers, messages, user_prompt)

    async def _chat_with_readonly_tools(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        tool_executor: ToolExecutor | None,
    ) -> tuple[dict[str, Any], int, list[str]]:
        if tool_executor is None or self.max_tool_calls <= 0:
            data, tokens = await self._chat_json(system_prompt, user_prompt)
            return data, tokens, []

        headers = self._build_headers()
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        total_tokens = 0
        observations: list[str] = []
        calls_used = 0

        async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
            while calls_used < self.max_tool_calls:
                payload = {
                    "model": self.model,
                    "temperature": 0.1,
                    "messages": messages,
                    "tools": READONLY_REPO_TOOLS,
                    "tool_choice": "auto",
                }
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                if resp.status_code in {400, 422} and not observations:
                    # Graceful downgrade for providers/proxies without OpenAI tool-calling support.
                    data, tokens = await self._chat_json_messages(
                        client, headers, messages, user_prompt, initial_tokens=total_tokens
                    )
                    return data, tokens, []

                resp.raise_for_status()
                body = resp.json()
                message = body["choices"][0]["message"]
                content = str(message.get("content") or "")
                tool_calls = message.get("tool_calls") or []
                usage_tokens = int(body.get("usage", {}).get("total_tokens") or 0)
                total_tokens += usage_tokens or _estimate_tokens(user_prompt, content)

                if not tool_calls:
                    try:
                        return extract_json_object(content), total_tokens, observations
                    except (ValueError, json.JSONDecodeError) as exc:
                        messages.append({"role": "assistant", "content": content})
                        messages.append(
                            {
                                "role": "user",
                                "content": f"上一次输出无法解析为合法 JSON 对象（{exc}）。请仅返回严格合法的 JSON。",
                            }
                        )
                        data, tokens = await self._chat_json_messages(
                            client, headers, messages, user_prompt, initial_tokens=total_tokens
                        )
                        return data, tokens, observations

                messages.append(
                    {
                        "role": "assistant",
                        "content": message.get("content") or "",
                        "tool_calls": tool_calls,
                    }
                )
                for tc in tool_calls:
                    if calls_used >= self.max_tool_calls:
                        tool_output = "Tool call budget exhausted; output final JSON response now."
                    else:
                        calls_used += 1
                        fn = tc.get("function") or {}
                        fn_name = str(fn.get("name") or "")
                        raw_args = fn.get("arguments") or "{}"
                        try:
                            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                            if not isinstance(parsed_args, dict):
                                parsed_args = {}
                        except Exception:
                            parsed_args = {}
                        try:
                            tool_output = str(tool_executor(fn_name, parsed_args))
                        except Exception as exc:
                            tool_output = f"Tool error ({fn_name}): {exc}"
                        if len(tool_output) > MAX_TOOL_RESULT_CHARS:
                            tool_output = tool_output[:MAX_TOOL_RESULT_CHARS] + "\n...[truncated]"
                        observations.append(f"{fn_name}({json.dumps(parsed_args, ensure_ascii=False)[:120]})")

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tc.get("id") or f"call_{calls_used}"),
                            "content": tool_output,
                        }
                    )

            messages.append(
                {
                    "role": "user",
                    "content": "工具查询已完成，请立即输出最终严格合法的 JSON 对象，不要再调用工具。",
                }
            )
            data, tokens = await self._chat_json_messages(
                client, headers, messages, user_prompt, initial_tokens=total_tokens
            )
            return data, tokens, observations

    async def plan_diff(
        self,
        *,
        pr_id: str,
        raw_diff: str,
        ast_contexts: list[str] | None = None,
    ) -> DiffPlanResult:
        ast_block = "\n".join(ast_contexts or []) or "none"
        data, tokens = await self._chat_json(
            self._load_prompt("planner"),
            (
                f"PR: {pr_id}\nAST Context:\n{ast_block}\nDiff:\n{raw_diff[:6000]}\n"
                'Return strict JSON: {"changed_files": [{"path": "", "risk": "high|medium|low", '
                '"additions": 0, "deletions": 0, "summary": ""}], "diff_chunks": ["..."]}'
            ),
        )
        files = [ChangedFile.model_validate(item) for item in data.get("changed_files", [])]
        chunks = [str(item) for item in data.get("diff_chunks", [])] or [raw_diff[:2000]]
        return DiffPlanResult(changed_files=files, diff_chunks=chunks, tokens_used=tokens)

    async def review_code(
        self,
        *,
        pr_id: str,
        changed_files: list[ChangedFile],
        diff_chunks: list[str],
        ast_contexts: list[str] | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> CodeReviewResult:
        ast_block = "\n".join(ast_contexts or []) or "none"
        data, tokens, observations = await self._chat_with_readonly_tools(
            self._load_prompt("reviewer"),
            (
                f"PR: {pr_id}\nAST Context:\n{ast_block}\n"
                f"Files: {[f.model_dump() for f in changed_files]}\n"
                f"Chunks:\n{diff_chunks}\n"
                "Rules: report each distinct defect ONCE on its exact offending line (not the function signature). "
                "Do not report issues in files/lines outside Chunks. Double-check parameter order against the function definition before flagging tests.\n"
                'Return strict JSON: {"issues": [{"file_path": "", "line": 1, "severity": "high|medium|low", '
                '"title": "", "suggestion": ""}]}'
            ),
            tool_executor=tool_executor,
        )
        issues = [ReviewIssue.model_validate(item) for item in data.get("issues", [])]
        return CodeReviewResult(issues=issues, tokens_used=tokens, tool_observations=observations)

    async def generate_patch(
        self,
        *,
        pr_id: str,
        review_issues: list[ReviewIssue],
        trimmed_logs: str,
        retry_count: int,
        ast_contexts: list[str] | None = None,
        previous_error: str | None = None,
        source_contexts: dict[str, str] | None = None,
        repair_history: list[dict[str, Any]] | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> PatchProposalResult:
        ast_block = "\n".join(ast_contexts or []) or "none"
        source_block = (
            "\n\n".join(f"### {path}\n{text}" for path, text in source_contexts.items())
            if source_contexts
            else "none"
        )
        history_block = ""
        if repair_history:
            entries: list[str] = []
            for item in repair_history[-2:]:
                entries.append(
                    f"--- Prior Attempt #{item.get('attempt', '?')} ---\n"
                    f"Summary: {item.get('summary', '')}\n"
                    f"Patch tried:\n{str(item.get('patch', ''))[:1600]}\n"
                    f"Observed Failure:\n{str(item.get('error', ''))[:1200]}"
                )
            history_block = (
                "\nRepair History (DO NOT repeat these failed approaches; analyze why they failed):\n"
                + "\n\n".join(entries)
                + "\n"
            )
        feedback_block = f"\nPrevious Patch Rejection / Human Feedback:\n{previous_error}\n" if previous_error else ""

        data, tokens, observations = await self._chat_with_readonly_tools(
            self._load_prompt("fixer"),
            (
                f"PR: {pr_id}\nRetry: {retry_count}\nAST Context:\n{ast_block}\n"
                f"Target Source Files (1-based line numbers; strip the 'NNN| ' prefix when writing search/replace blocks):\n"
                f"{source_block}\n"
                f"Issues: {[i.model_dump() for i in review_issues]}\n"
                f"Test Logs:\n{trimmed_logs}{history_block}{feedback_block}\n"
                'Return strict JSON with structured search/replace edits (preferred): '
                '{"summary": "...", "edits": [{"file_path": "auth.py", "search": "exact verbatim original lines", '
                '"replace": "fixed replacement lines"}], "patch_diff": ""}'
            ),
            tool_executor=tool_executor,
        )
        return PatchProposalResult(
            patch_diff=str(data.get("patch_diff", "")),
            summary=str(data.get("summary", "Auto-generated fix")),
            tokens_used=tokens,
            edits=_normalize_edits(data.get("edits")),
            tool_observations=observations,
        )

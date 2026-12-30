from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from langgraph.types import interrupt

from app.analysis.ast_analyzer import analyze_repo_files
from app.analysis.diff_parser import parse_unified_diff
from app.api.schemas import ChangedFile, ReviewIssue
from app.db.repository import WorkbenchRepository
from app.graph.edges import compute_error_hash, evaluate_circuit_breaker
from app.graph.state import PRGraphState
from app.llm.client import LLMClient, ToolExecutor
from app.mcp_tools.git_server import PathTraversalError, SafeRepoToolBox
from app.sandbox.docker_runner import SandboxRunner
from app.sandbox.patch_utils import (
    PatchApplyError,
    PatchValidationError,
    apply_unified_patch_to_dir,
    build_unified_diff_from_edits,
    validate_unified_patch,
)
from app.services.cache import CacheBackend
from app.services.event_bus import EventBus
from app.services.github_pr import fetch_github_pr_diff, post_github_pr_review

if TYPE_CHECKING:
    from app.llm.settings_service import LLMSettingsService

MAX_STORED_RAW_DIFF_CHARS = 200_000


@dataclass(frozen=True)
class GraphNodeDeps:
    llm: LLMClient
    sandbox: SandboxRunner
    repo: WorkbenchRepository
    event_bus: EventBus
    toolbox: SafeRepoToolBox
    cache: CacheBackend
    llm_settings: LLMSettingsService | None = None
    cache_ttl_seconds: int = 300
    forbid_test_modification: bool = True
    auto_apply_on_approve: bool = False
    reviewer_max_concurrency: int = 3


_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}


async def _invoke_compat(fn: Any, **kwargs: Any) -> Any:
    """Invoke an async dependency method forwarding only kwargs accepted by custom/test subclasses."""
    try:
        params = inspect.signature(fn).parameters
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        filtered = kwargs if has_var_kw else {k: v for k, v in kwargs.items() if k in params}
    except (TypeError, ValueError):
        filtered = kwargs
    return await fn(**filtered)


def _dedupe_issues(issues: list[ReviewIssue]) -> list[ReviewIssue]:
    by_loc: dict[tuple[str, int], ReviewIssue] = {}
    order: list[tuple[str, int]] = []
    for issue in issues:
        key = (issue.file_path, issue.line)
        existing = by_loc.get(key)
        if existing is None:
            by_loc[key] = issue
            order.append(key)
        else:
            cur_score = (_SEVERITY_RANK.get(issue.severity, 0), len(issue.suggestion))
            old_score = (_SEVERITY_RANK.get(existing.severity, 0), len(existing.suggestion))
            if cur_score > old_score:
                by_loc[key] = issue
    return [by_loc[k] for k in order]


def _is_test_path(rel_path: str) -> bool:
    name = rel_path.replace("\\", "/").rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py") or "/tests/" in f"/{rel_path.replace(chr(92), '/')}/"


def _build_repo_tool_executor(repo_dir: Path) -> ToolExecutor:
    """Create a strictly repo-scoped read-only tool executor backed by SafeRepoToolBox."""
    scoped = SafeRepoToolBox(repo_dir)

    def _execute(tool_name: str, args: dict[str, Any]) -> str:
        if tool_name == "read_repo_file":
            rel_path = str(args.get("rel_path") or "").strip()
            max_lines = max(1, min(300, int(args.get("max_lines") or 160)))
            target = scoped.resolve_safe_path(rel_path, allow_authorized_absolute=False)
            if not target.is_file():
                return f"File not found: {rel_path}"
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(f"{idx:>4}| {ln}" for idx, ln in enumerate(lines[:max_lines], start=1))

        if tool_name == "search_symbol":
            symbol = str(args.get("symbol") or "").strip()
            rel_dir = str(args.get("rel_dir") or ".").strip() or "."
            scoped.resolve_safe_path(rel_dir, allow_authorized_absolute=False)
            hits = scoped.search_symbol(symbol=symbol, rel_dir=rel_dir, max_hits=25)
            return json.dumps(hits, ensure_ascii=False)

        if tool_name == "get_git_status":
            return scoped.get_git_status(".")

        return f"Unsupported read-only tool: {tool_name}"

    return _execute


def _collect_target_sources(
    toolbox: SafeRepoToolBox,
    repo_rel_path: str,
    changed_files: list[ChangedFile],
    review_issues: list[ReviewIssue],
    *,
    max_files: int = 4,
    max_lines: int = 300,
) -> dict[str, str]:
    """Read exact numbered lines of non-test target files so the fixer can emit exact edits or hunks."""
    candidates: list[str] = []
    for rel in [f.path for f in changed_files] + [i.file_path for i in review_issues]:
        norm = rel.replace("\\", "/").lstrip("./")
        if norm and norm not in candidates and not _is_test_path(norm):
            candidates.append(norm)

    sources: dict[str, str] = {}
    try:
        repo_dir = toolbox.resolve_safe_path(repo_rel_path)
    except PathTraversalError:
        return sources
    if not repo_dir.is_dir():
        return sources
    scoped = SafeRepoToolBox(repo_dir)
    for rel in candidates[:max_files]:
        try:
            target = scoped.resolve_safe_path(rel, allow_authorized_absolute=False)
            if not target.is_file():
                continue
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()[:max_lines]
        except (PathTraversalError, FileNotFoundError, OSError):
            continue
        numbered = "\n".join(f"{idx:>4}| {line}" for idx, line in enumerate(lines, start=1))
        sources[rel] = numbered
    return sources


def _format_github_review_body(state: PRGraphState, feedback: str) -> str:
    lines = [
        "### PR Review Workbench Automated Review",
        "",
        f"- **PR**: `{state.pr_id}`",
        f"- **检出问题**: `{len(state.review_issues)}` 条",
    ]
    if state.patch_summary:
        lines.append(f"- **建议修复**: {state.patch_summary}")
    if feedback.strip():
        lines.append(f"- **审批备注**: {feedback.strip()}")
    if state.review_issues:
        lines.append("")
        lines.append("#### Findings")
        for issue in state.review_issues[:10]:
            lines.append(
                f"- `[{issue.severity.upper()}]` `{issue.file_path}:{issue.line}` — **{issue.title}**: {issue.suggestion}"
            )
    if state.proposed_patch.strip():
        lines.extend(["", "#### Proposed Patch", "```diff", state.proposed_patch.strip()[:6000], "```"])
    return "\n".join(lines)


def build_nodes(deps: GraphNodeDeps) -> dict[str, Any]:
    def _github_token() -> str:
        if deps.llm_settings is not None:
            return deps.llm_settings.config.github_token
        return ""

    def _resolve_local_repo_if_available(state: PRGraphState) -> Path | None:
        if state.github_pr_url and state.repo_path == "remote":
            return None
        target = deps.toolbox.resolve_safe_path(state.repo_path)
        if not target.is_dir():
            if state.github_pr_url:
                return None
            raise FileNotFoundError(f"Repository directory not found: {state.repo_path}")
        return target

    async def diff_planner(state: PRGraphState) -> dict[str, Any]:
        source_label = state.github_pr_url or f"{state.repo_path} ({state.pr_id})"
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "diff_planner",
                "status": "running",
                "retry": state.retry_count,
                "summary": f"正在解析 {source_label} 变更与 Python AST 依赖",
            },
        )

        target_repo = _resolve_local_repo_if_available(state)
        if state.github_pr_url:
            pr_data = await fetch_github_pr_diff(state.github_pr_url, token=_github_token())
            raw_diff = pr_data.raw_diff
        else:
            assert target_repo is not None
            raw_diff = deps.toolbox.get_pr_diff(
                repo_rel_path=state.repo_path,
                pr_id=state.pr_id,
                diff_spec=state.diff_spec,
            )

        stored_raw_diff = raw_diff[:MAX_STORED_RAW_DIFF_CHARS]
        parsed = parse_unified_diff(raw_diff)
        cache_scope = state.github_pr_url or f"{state.repo_path}:{state.diff_spec}"
        cache_key = f"pr_plan:{cache_scope}:{parsed.diff_hash}"
        cached = await deps.cache.get_json(cache_key) if raw_diff.strip() else None

        if cached is not None:
            changed_files = [ChangedFile.model_validate(item) for item in cached["changed_files"]]
            diff_chunks = list(cached["diff_chunks"])
            ast_contexts = list(cached["ast_contexts"])
            await deps.event_bus.publish(
                state.thread_id,
                "node_state",
                {
                    "node": "diff_planner",
                    "status": "completed",
                    "retry": state.retry_count,
                    "cache_hit": True,
                    "summary": (
                        f"命中 PR Diff/AST 缓存（{parsed.diff_hash[:8]}），跳过重复规划，消耗 0 Token"
                    ),
                    "token_used": state.token_used,
                },
            )
            return {
                "diff_hash": parsed.diff_hash,
                "raw_diff": stored_raw_diff,
                "cache_hit": True,
                "ast_contexts": ast_contexts,
                "changed_files": changed_files,
                "diff_chunks": diff_chunks,
            }

        ast_contexts: list[str] = []
        if target_repo is not None and target_repo.is_dir():
            file_line_map = {item.path: item.changed_lines for item in parsed.files}
            ast_map = analyze_repo_files(target_repo, file_line_map)
            ast_contexts = [summary.to_prompt_context() for summary in ast_map.values()]

        plan = await deps.llm.plan_diff(
            pr_id=state.pr_id,
            raw_diff=raw_diff,
            ast_contexts=ast_contexts,
        )
        changed_files = plan.changed_files or parsed.to_changed_files()
        diff_chunks = parsed.chunks or plan.diff_chunks
        token_used = state.token_used + plan.tokens_used

        if raw_diff.strip():
            await deps.cache.set_json(
                cache_key,
                {
                    "changed_files": [f.model_dump(mode="json") for f in changed_files],
                    "diff_chunks": diff_chunks,
                    "ast_contexts": ast_contexts,
                },
                ttl_seconds=deps.cache_ttl_seconds,
            )

        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "diff_planner",
                "status": "completed",
                "retry": state.retry_count,
                "cache_hit": False,
                "summary": (
                    f"拆分为 {len(changed_files)} 个变更文件、{len(diff_chunks)} 个审查块，"
                    f"提取 {len(ast_contexts)} 份 AST 摘要"
                ),
                "token_used": token_used,
            },
        )
        return {
            "diff_hash": parsed.diff_hash,
            "raw_diff": stored_raw_diff,
            "cache_hit": False,
            "ast_contexts": ast_contexts,
            "changed_files": changed_files,
            "diff_chunks": diff_chunks,
            "token_used": token_used,
        }

    async def code_reviewer(state: PRGraphState) -> dict[str, Any]:
        chunks = state.diff_chunks or [""]
        fanout_count = len(chunks)
        target_repo = _resolve_local_repo_if_available(state)
        tool_executor = _build_repo_tool_executor(target_repo) if target_repo is not None else None

        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "code_reviewer",
                "status": "running",
                "retry": state.retry_count,
                "summary": (
                    f"正在并发审查 {fanout_count} 个 Diff 切片（最大并发 {deps.reviewer_max_concurrency}）"
                    if fanout_count > 1
                    else "正在结合 AST 上下文与只读仓库工具进行静态逻辑与安全边界审查"
                ),
            },
        )

        observations = list(state.tool_observations)
        if fanout_count <= 1:
            review = await _invoke_compat(
                deps.llm.review_code,
                pr_id=state.pr_id,
                changed_files=state.changed_files,
                diff_chunks=chunks,
                ast_contexts=state.ast_contexts,
                tool_executor=tool_executor,
            )
            all_issues = _dedupe_issues(review.issues)
            added_tokens = review.tokens_used
            observations.extend(getattr(review, "tool_observations", ()))
        else:
            semaphore = asyncio.Semaphore(deps.reviewer_max_concurrency)

            async def _review_chunk(chunk_text: str):
                async with semaphore:
                    matched_files = [
                        f for f in state.changed_files if f.path in chunk_text
                    ] or state.changed_files
                    matched_ast = [
                        ctx for ctx in state.ast_contexts if any(f.path in ctx for f in matched_files)
                    ] or state.ast_contexts
                    return await _invoke_compat(
                        deps.llm.review_code,
                        pr_id=state.pr_id,
                        changed_files=matched_files,
                        diff_chunks=[chunk_text],
                        ast_contexts=matched_ast,
                        tool_executor=tool_executor,
                    )

            batch_results = await asyncio.gather(*(_review_chunk(c) for c in chunks))
            merged: list[ReviewIssue] = []
            added_tokens = 0
            for item in batch_results:
                merged.extend(item.issues)
                added_tokens += item.tokens_used
                observations.extend(getattr(item, "tool_observations", ()))
            all_issues = _dedupe_issues(merged)

        token_used = state.token_used + added_tokens

        high_files = {issue.file_path for issue in all_issues if issue.severity == "high"}
        updated_files = [
            f.model_copy(update={"risk": "high"}) if f.path in high_files else f
            for f in state.changed_files
        ]

        tool_note = f"（自主查阅 {len(observations) - len(state.tool_observations)} 次只读工具）" if len(observations) > len(state.tool_observations) else ""
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "code_reviewer",
                "status": "completed",
                "retry": state.retry_count,
                "chunks_reviewed": fanout_count,
                "summary": f"并发审查 {fanout_count} 块完成，去重后检出 {len(all_issues)} 条审查问题{tool_note}",
                "token_used": token_used,
            },
        )
        return {
            "changed_files": updated_files,
            "review_issues": all_issues,
            "tool_observations": observations[-20:],
            "token_used": token_used,
        }

    async def sandbox_runner(state: PRGraphState) -> dict[str, Any]:
        target_repo = _resolve_local_repo_if_available(state)
        if target_repo is None and state.github_pr_url:
            await deps.event_bus.publish(
                state.thread_id,
                "node_state",
                {
                    "node": "sandbox_runner",
                    "status": "completed",
                    "retry": state.retry_count,
                    "exit_code": 0,
                    "summary": "远程 GitHub PR 模式无本地代码副本，已跳过本地单测并直接进入人工审批",
                },
            )
            return {
                "test_exit_code": 0,
                "trimmed_logs": "Remote GitHub PR review (local sandbox skipped).",
                "circuit_breaker_reason": None,
            }

        assert target_repo is not None
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "sandbox_runner",
                "status": "running",
                "retry": state.retry_count,
                "summary": (
                    "隔离沙箱首次执行基线测试验证"
                    if state.retry_count == 0
                    else f"第 {state.retry_count} 次应用补丁并回归执行测试"
                ),
            },
        )

        async def _emit_log(line: str, level: str) -> None:
            await deps.event_bus.publish(
                state.thread_id,
                "sandbox_log",
                {"line": line, "level": level, "retry": state.retry_count},
            )

        result = await _invoke_compat(
            deps.sandbox.run_pytest,
            repo_path=target_repo,
            proposed_patch=state.proposed_patch,
            retry_count=state.retry_count,
            on_log=_emit_log,
            test_command=state.test_command,
        )

        await deps.repo.record_sandbox_execution(
            exec_id=result.exec_id,
            run_id=state.run_id,
            container_id=result.container_id,
            exit_code=result.exit_code,
            log_summary=result.trimmed_logs,
            archive_path=result.archive_path,
            duration_ms=result.duration_ms,
        )

        next_hashes = list(state.error_hashes)
        next_history = list(state.repair_history)
        if result.exit_code != 0:
            next_hashes.append(compute_error_hash(result.trimmed_logs))
            if state.retry_count > 0 and state.proposed_patch.strip():
                next_history.append(
                    {
                        "attempt": state.retry_count,
                        "summary": state.patch_summary,
                        "patch": state.proposed_patch[:2000],
                        "error": result.trimmed_logs[:1500],
                    }
                )

        provisional_state = state.model_copy(
            update={
                "test_exit_code": result.exit_code,
                "trimmed_logs": result.trimmed_logs,
                "error_hashes": next_hashes,
            }
        )
        breaker_reason = None if result.exit_code == 0 else evaluate_circuit_breaker(provisional_state)

        status_label = "completed" if result.exit_code == 0 else "failed"
        summary = (
            f"单测全部通过（exit=0, {result.duration_ms}ms）"
            if result.exit_code == 0
            else f"单测失败（exit={result.exit_code}, {result.duration_ms}ms）"
        )
        if breaker_reason:
            summary = f"{summary} — 触发熔断：{breaker_reason}"

        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "sandbox_runner",
                "status": status_label,
                "retry": state.retry_count,
                "exit_code": result.exit_code,
                "summary": summary,
            },
        )
        return {
            "test_exit_code": result.exit_code,
            "trimmed_logs": result.trimmed_logs,
            "error_hashes": next_hashes,
            "repair_history": next_history[-4:],
            "circuit_breaker_reason": breaker_reason,
        }

    async def self_healing_fixer(state: PRGraphState) -> dict[str, Any]:
        next_retry = state.retry_count + 1
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "self_healing_fixer",
                "status": "running",
                "retry": next_retry,
                "summary": (
                    f"第 {next_retry}/{state.max_retries} 轮自愈（含人工补充指令）：生成最小补丁"
                    if state.instruction_override
                    else f"第 {next_retry}/{state.max_retries} 轮自愈：结合历史反思与报错堆栈生成最小补丁"
                ),
            },
        )

        feedback_parts = [p for p in (state.patch_validation_error, state.instruction_override) if p]
        previous_error = " | ".join(feedback_parts) if feedback_parts else None

        target_repo = _resolve_local_repo_if_available(state)
        tool_executor = _build_repo_tool_executor(target_repo) if target_repo is not None else None
        source_contexts = _collect_target_sources(
            deps.toolbox,
            state.repo_path,
            state.changed_files,
            state.review_issues,
        )
        proposal = await _invoke_compat(
            deps.llm.generate_patch,
            pr_id=state.pr_id,
            review_issues=state.review_issues,
            trimmed_logs=state.trimmed_logs,
            retry_count=state.retry_count,
            ast_contexts=state.ast_contexts,
            previous_error=previous_error,
            source_contexts=source_contexts or None,
            repair_history=state.repair_history[-2:] or None,
            tool_executor=tool_executor,
        )
        token_used = state.token_used + proposal.tokens_used
        observations = list(state.tool_observations) + list(getattr(proposal, "tool_observations", ()))

        patch_diff = proposal.patch_diff
        patch_validation_error: str | None = None
        summary = proposal.summary
        node_status = "completed"
        next_history = list(state.repair_history)

        proposal_edits = list(getattr(proposal, "edits", ()))
        if proposal_edits and target_repo is not None:
            try:
                patch_diff = build_unified_diff_from_edits(
                    target_repo,
                    proposal_edits,
                    forbid_test_modification=deps.forbid_test_modification,
                )
            except (PatchValidationError, PatchApplyError) as exc:
                if proposal.patch_diff.strip():
                    patch_diff = proposal.patch_diff
                else:
                    patch_validation_error = str(exc)
                    patch_diff = ""
                    node_status = "failed"
                    summary = f"结构化补丁编译失败：{exc}"

        if patch_validation_error is None:
            try:
                validate_unified_patch(
                    patch_diff,
                    forbid_test_modification=deps.forbid_test_modification,
                )
            except PatchValidationError as exc:
                patch_validation_error = str(exc)
                patch_diff = ""
                node_status = "failed"
                summary = f"安全校验拦截非法补丁：{exc}"

        if patch_validation_error is not None:
            next_history.append(
                {
                    "attempt": next_retry,
                    "summary": proposal.summary,
                    "patch": (proposal.patch_diff or json.dumps(proposal.edits, ensure_ascii=False))[:1600],
                    "error": patch_validation_error,
                }
            )

        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "self_healing_fixer",
                "status": node_status,
                "retry": next_retry,
                "summary": summary,
                "token_used": token_used,
            },
        )
        return {
            "proposed_patch": patch_diff,
            "patch_summary": summary,
            "patch_validation_error": patch_validation_error,
            "instruction_override": "",
            "repair_history": next_history[-4:],
            "tool_observations": observations[-20:],
            "retry_count": next_retry,
            "token_used": token_used,
        }

    async def hitl_gate(state: PRGraphState) -> dict[str, Any]:
        approval_id = state.approval_id or f"apr_{state.thread_id[-6:]}_{state.retry_count}_{state.revise_count}"
        summary = state.patch_summary or (
            f"熔断人工接管：{state.circuit_breaker_reason}"
            if state.circuit_breaker_reason
            else "单测基线已通过，等待人工确认归档。"
        )
        patch_diff = state.proposed_patch or "# No code patch generated."

        existing = await deps.repo.get_approval(state.thread_id, approval_id)
        if existing is None:
            await deps.repo.create_hitl_approval(
                approval_id=approval_id,
                run_id=state.run_id,
                thread_id=state.thread_id,
                patch_diff=patch_diff,
                summary=summary,
                issues_count=len(state.review_issues),
            )
            await deps.event_bus.publish(
                state.thread_id,
                "node_state",
                {
                    "node": "hitl_gate",
                    "status": "waiting",
                    "retry": state.retry_count,
                    "summary": "已触发 LangGraph interrupt() 挂起，等待人工审批决策",
                },
            )
            await deps.event_bus.publish(
                state.thread_id,
                "hitl_interrupt",
                {
                    "approval_id": approval_id,
                    "patch_diff": patch_diff,
                    "summary": summary,
                    "issues_count": len(state.review_issues),
                    "circuit_breaker_reason": state.circuit_breaker_reason,
                },
            )

        human_response = interrupt(
            {
                "approval_id": approval_id,
                "patch_diff": patch_diff,
                "summary": summary,
                "issues_count": len(state.review_issues),
                "circuit_breaker_reason": state.circuit_breaker_reason,
            }
        )

        decision = str(human_response.get("decision", "reject"))
        feedback = str(human_response.get("feedback", ""))
        apply_override = human_response.get("apply_patch")
        post_github_review = bool(human_response.get("post_github_review", False))
        should_apply = (
            bool(apply_override)
            if apply_override is not None
            else deps.auto_apply_on_approve
        )
        await deps.repo.resolve_hitl_approval(
            approval_id=approval_id,
            decision=decision,
            feedback=feedback,
        )

        if decision == "revise":
            next_revise = state.revise_count + 1
            next_max_retries = max(state.max_retries, state.retry_count + 1)
            next_token_budget = (
                max(state.token_budget, state.token_used + 4000)
                if state.token_used >= state.token_budget
                else state.token_budget
            )
            await deps.event_bus.publish(
                state.thread_id,
                "node_state",
                {
                    "node": "hitl_gate",
                    "status": "completed",
                    "retry": state.retry_count,
                    "summary": f"人工要求补充指令重修（第 {next_revise} 次）：{feedback or '无附加说明'}",
                },
            )
            return {
                "approval_id": None,
                "approval_decision": "revise",
                "approval_feedback": feedback,
                "instruction_override": feedback,
                "revise_count": next_revise,
                "max_retries": next_max_retries,
                "token_budget": next_token_budget,
                "circuit_breaker_reason": None,
                "error_hashes": [],
            }

        patch_applied = False
        applied_files: list[str] = []
        apply_error: str | None = None
        github_review_posted = False
        github_review_url: str | None = None
        github_error: str | None = None

        if state.circuit_breaker_reason and decision != "approve":
            final_status = "circuit_broken"
            final_report = f"任务因熔断转人工后未合入：{state.circuit_breaker_reason}（备注：{feedback or '无'}）"
        elif decision == "approve":
            if should_apply and state.proposed_patch.strip():
                try:
                    target_repo = deps.toolbox.resolve_safe_path(state.repo_path)
                    applied_files = apply_unified_patch_to_dir(
                        target_repo,
                        state.proposed_patch,
                        forbid_test_modification=deps.forbid_test_modification,
                    )
                    patch_applied = True
                except (PathTraversalError, PatchValidationError, PatchApplyError) as exc:
                    apply_error = str(exc)

            if post_github_review and state.github_pr_url and apply_error is None:
                try:
                    body = _format_github_review_body(state, feedback)
                    github_review_url = await post_github_pr_review(
                        state.github_pr_url,
                        token=_github_token(),
                        body=body,
                    )
                    github_review_posted = True
                except Exception as exc:
                    github_error = str(exc)

            if apply_error is not None:
                final_status = "failed"
                final_report = f"审批已通过（{approval_id}），但补丁落盘失败：{apply_error}"
            elif github_error is not None:
                final_status = "failed"
                final_report = f"审批已通过（{approval_id}），但回写 GitHub PR 评论失败：{github_error}"
            else:
                final_status = "completed"
                apply_note = f" 已落盘修改文件：{', '.join(applied_files)}。" if patch_applied else ""
                gh_note = f" 已回写 GitHub PR 审查评论（{github_review_url}）。" if github_review_posted else ""
                final_report = (
                    f"补丁已获人工批准（{approval_id}），重试 {state.retry_count} 轮，Token 消耗 {state.token_used}。"
                    f"{apply_note}{gh_note}"
                    + (f" 备注：{feedback}" if feedback else "")
                )
        else:
            final_status = "rejected"
            final_report = f"补丁已被人工驳回（{approval_id}）。" + (f" 意见：{feedback}" if feedback else "")

        failure_err = apply_error or github_error
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "hitl_gate",
                "status": "failed" if failure_err else "completed",
                "retry": state.retry_count,
                "patch_applied": patch_applied,
                "applied_files": applied_files,
                "github_review_posted": github_review_posted,
                "summary": (
                    f"审批通过但后置操作失败：{failure_err}"
                    if failure_err
                    else (
                        f"人工审批已完成：{decision}（已落盘 {len(applied_files)} 个文件）"
                        if patch_applied
                        else f"人工审批已完成：{decision}"
                    )
                ),
            },
        )
        return {
            "approval_id": approval_id,
            "approval_decision": decision,
            "approval_feedback": feedback,
            "patch_applied": patch_applied,
            "applied_files": applied_files,
            "github_review_posted": github_review_posted,
            "github_review_url": github_review_url,
            "final_status": final_status,
            "final_report": final_report,
        }

    return {
        "diff_planner": diff_planner,
        "code_reviewer": code_reviewer,
        "sandbox_runner": sandbox_runner,
        "self_healing_fixer": self_healing_fixer,
        "hitl_gate": hitl_gate,
    }

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from langgraph.types import interrupt

from app.analysis.ast_analyzer import analyze_repo_files
from app.analysis.diff_parser import parse_unified_diff
from app.api.schemas import ChangedFile, ReviewIssue
from app.db.repository import WorkbenchRepository
from app.graph.edges import compute_error_hash, evaluate_circuit_breaker
from app.graph.state import PRGraphState
from app.llm.client import LLMClient
from app.mcp_tools.git_server import PathTraversalError, SafeRepoToolBox
from app.sandbox.docker_runner import SandboxRunner
from app.sandbox.patch_utils import (
    PatchApplyError,
    PatchValidationError,
    apply_unified_patch_to_dir,
    validate_unified_patch,
)
from app.services.cache import CacheBackend
from app.services.event_bus import EventBus

MAX_STORED_RAW_DIFF_CHARS = 200_000


@dataclass(frozen=True)
class GraphNodeDeps:
    llm: LLMClient
    sandbox: SandboxRunner
    repo: WorkbenchRepository
    event_bus: EventBus
    toolbox: SafeRepoToolBox
    cache: CacheBackend
    cache_ttl_seconds: int = 300
    forbid_test_modification: bool = True
    auto_apply_on_approve: bool = False
    reviewer_max_concurrency: int = 3


_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}


def _dedupe_issues(issues: list[ReviewIssue]) -> list[ReviewIssue]:
    # Keep at most one issue per (file_path, line), favoring higher severity then more detailed suggestion.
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


def _collect_target_sources(
    toolbox: SafeRepoToolBox,
    repo_rel_path: str,
    changed_files: list[ChangedFile],
    review_issues: list[ReviewIssue],
    *,
    max_files: int = 4,
    max_lines: int = 300,
) -> dict[str, str]:
    """Read exact numbered lines of non-test target files so the fixer can emit valid Unified Diff hunks."""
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


def build_nodes(deps: GraphNodeDeps) -> dict[str, Any]:
    async def diff_planner(state: PRGraphState) -> dict[str, Any]:
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "diff_planner",
                "status": "running",
                "retry": state.retry_count,
                "summary": f"正在解析 {state.repo_path} ({state.pr_id}) 变更与 Python AST 依赖",
            },
        )
        target_repo = deps.toolbox.resolve_safe_path(state.repo_path)
        if not target_repo.is_dir():
            raise FileNotFoundError(f"Repository directory not found: {state.repo_path}")
        raw_diff = deps.toolbox.get_pr_diff(repo_rel_path=state.repo_path, pr_id=state.pr_id)

        stored_raw_diff = raw_diff[:MAX_STORED_RAW_DIFF_CHARS]
        parsed = parse_unified_diff(raw_diff)
        cache_key = f"pr_plan:{state.repo_path}:{parsed.diff_hash}"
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
                    else "正在结合 AST 上下文进行静态逻辑与安全边界审查"
                ),
            },
        )

        if fanout_count <= 1:
            review = await deps.llm.review_code(
                pr_id=state.pr_id,
                changed_files=state.changed_files,
                diff_chunks=chunks,
                ast_contexts=state.ast_contexts,
            )
            all_issues = _dedupe_issues(review.issues)
            added_tokens = review.tokens_used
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
                    return await deps.llm.review_code(
                        pr_id=state.pr_id,
                        changed_files=matched_files,
                        diff_chunks=[chunk_text],
                        ast_contexts=matched_ast,
                    )

            batch_results = await asyncio.gather(*(_review_chunk(c) for c in chunks))
            merged: list[ReviewIssue] = []
            added_tokens = 0
            for item in batch_results:
                merged.extend(item.issues)
                added_tokens += item.tokens_used
            all_issues = _dedupe_issues(merged)

        token_used = state.token_used + added_tokens

        # Escalate file risk badge if static reviewer identifies a high-severity issue.
        high_files = {issue.file_path for issue in all_issues if issue.severity == "high"}
        updated_files = [
            f.model_copy(update={"risk": "high"}) if f.path in high_files else f
            for f in state.changed_files
        ]

        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "code_reviewer",
                "status": "completed",
                "retry": state.retry_count,
                "chunks_reviewed": fanout_count,
                "summary": f"并发审查 {fanout_count} 块完成，去重后检出 {len(all_issues)} 条审查问题",
                "token_used": token_used,
            },
        )
        return {
            "changed_files": updated_files,
            "review_issues": all_issues,
            "token_used": token_used,
        }

    async def sandbox_runner(state: PRGraphState) -> dict[str, Any]:
        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "sandbox_runner",
                "status": "running",
                "retry": state.retry_count,
                "summary": (
                    "隔离沙箱首次执行 pytest 基线验证"
                    if state.retry_count == 0
                    else f"第 {state.retry_count} 次应用补丁并回归执行 pytest"
                ),
            },
        )

        target_repo = deps.toolbox.resolve_safe_path(state.repo_path)
        if not target_repo.is_dir():
            raise FileNotFoundError(f"Repository directory not found: {state.repo_path}")

        async def _emit_log(line: str, level: str) -> None:
            await deps.event_bus.publish(
                state.thread_id,
                "sandbox_log",
                {"line": line, "level": level, "retry": state.retry_count},
            )

        result = await deps.sandbox.run_pytest(
            repo_path=target_repo,
            proposed_patch=state.proposed_patch,
            retry_count=state.retry_count,
            on_log=_emit_log,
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
        if result.exit_code != 0:
            next_hashes.append(compute_error_hash(result.trimmed_logs))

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
                    else f"第 {next_retry}/{state.max_retries} 轮自愈：注入报错堆栈生成最小补丁"
                ),
            },
        )

        feedback_parts = [p for p in (state.patch_validation_error, state.instruction_override) if p]
        previous_error = " | ".join(feedback_parts) if feedback_parts else None

        source_contexts = _collect_target_sources(
            deps.toolbox,
            state.repo_path,
            state.changed_files,
            state.review_issues,
        )
        proposal = await deps.llm.generate_patch(
            pr_id=state.pr_id,
            review_issues=state.review_issues,
            trimmed_logs=state.trimmed_logs,
            retry_count=state.retry_count,
            ast_contexts=state.ast_contexts,
            previous_error=previous_error,
            source_contexts=source_contexts or None,
        )
        token_used = state.token_used + proposal.tokens_used

        patch_diff = proposal.patch_diff
        patch_validation_error: str | None = None
        summary = proposal.summary
        node_status = "completed"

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
            "retry_count": next_retry,
            "token_used": token_used,
        }

    async def hitl_gate(state: PRGraphState) -> dict[str, Any]:
        # Deterministic approval_id keeps pre-interrupt side effects idempotent across resume & revise rounds.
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

        # Revise decision injects human feedback and loops back into self_healing_fixer.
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

            if apply_error is not None:
                final_status = "failed"
                final_report = f"审批已通过（{approval_id}），但补丁落盘失败：{apply_error}"
            else:
                final_status = "completed"
                apply_note = (
                    f" 已落盘修改文件：{', '.join(applied_files)}。"
                    if patch_applied
                    else ""
                )
                final_report = (
                    f"补丁已获人工批准（{approval_id}），重试 {state.retry_count} 轮，Token 消耗 {state.token_used}。"
                    f"{apply_note}"
                    + (f" 备注：{feedback}" if feedback else "")
                )
        else:
            final_status = "rejected"
            final_report = f"补丁已被人工驳回（{approval_id}）。" + (f" 意见：{feedback}" if feedback else "")

        await deps.event_bus.publish(
            state.thread_id,
            "node_state",
            {
                "node": "hitl_gate",
                "status": "failed" if apply_error else "completed",
                "retry": state.retry_count,
                "patch_applied": patch_applied,
                "applied_files": applied_files,
                "summary": (
                    f"审批通过但补丁落盘失败：{apply_error}"
                    if apply_error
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

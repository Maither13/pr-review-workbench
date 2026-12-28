from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.api.schemas import (
    CheckpointItem,
    PendingApproval,
    RunDetail,
    RunStatus,
    RunSummary,
    SandboxExecutionRecord,
)
from app.db.database import SQLiteDatabase


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class WorkbenchRepository:
    """Data access layer covering the 4 core workbench tables."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    def create_run(
        self,
        *,
        run_id: str,
        thread_id: str,
        repo_path: str,
        pr_id: str,
        token_budget: int,
        max_retries: int,
    ) -> RunSummary:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    run_id, thread_id, repo_url, pr_id, status,
                    token_used, token_budget, retry_count, max_retries,
                    state_json, final_report, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, 0, ?, '{}', '', ?, ?)
                """,
                (run_id, thread_id, repo_path, pr_id, "queued", token_budget, max_retries, now, now),
            )
        return RunSummary(
            run_id=run_id,
            thread_id=thread_id,
            repo_path=repo_path,
            pr_id=pr_id,
            status="queued",
            token_used=0,
            token_budget=token_budget,
            retry_count=0,
            max_retries=max_retries,
            created_at=now,
            updated_at=now,
        )

    def update_run_state(
        self,
        *,
        thread_id: str,
        status: RunStatus,
        token_used: int | None = None,
        token_budget: int | None = None,
        retry_count: int | None = None,
        max_retries: int | None = None,
        state_payload: dict[str, Any] | None = None,
        final_report: str | None = None,
    ) -> None:
        now = utc_now_iso()
        updates = ["status = ?", "updated_at = ?"]
        params: list[Any] = [status, now]

        if token_used is not None:
            updates.append("token_used = ?")
            params.append(token_used)
        if token_budget is not None:
            updates.append("token_budget = ?")
            params.append(token_budget)
        if retry_count is not None:
            updates.append("retry_count = ?")
            params.append(retry_count)
        if max_retries is not None:
            updates.append("max_retries = ?")
            params.append(max_retries)
        if state_payload is not None:
            updates.append("state_json = ?")
            params.append(json.dumps(state_payload, ensure_ascii=False))
        if final_report is not None:
            updates.append("final_report = ?")
            params.append(final_report)

        params.append(thread_id)
        with self.db.connect() as conn:
            conn.execute(
                f"UPDATE workflow_runs SET {', '.join(updates)} WHERE thread_id = ?",
                params,
            )

    def list_runs(self, limit: int = 50) -> list[RunSummary]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM workflow_runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            RunSummary(
                run_id=row["run_id"],
                thread_id=row["thread_id"],
                repo_path=row["repo_url"],
                pr_id=row["pr_id"],
                status=row["status"],
                token_used=row["token_used"],
                token_budget=row["token_budget"],
                retry_count=row["retry_count"],
                max_retries=row["max_retries"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def get_run_detail(self, thread_id: str) -> RunDetail | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM workflow_runs WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if row is None:
                return None

            exec_rows = conn.execute(
                "SELECT * FROM sandbox_executions WHERE run_id = ? ORDER BY created_at ASC",
                (row["run_id"],),
            ).fetchall()
            approval_row = conn.execute(
                "SELECT * FROM hitl_approvals WHERE thread_id = ? ORDER BY created_at DESC LIMIT 1",
                (thread_id,),
            ).fetchone()

        state_data: dict[str, Any] = json.loads(row["state_json"] or "{}")
        pending_approval = (
            PendingApproval(
                approval_id=approval_row["approval_id"],
                patch_diff=approval_row["patch_diff"],
                summary=approval_row["summary"],
                issues_count=approval_row["issues_count"],
                decision=approval_row["decision"],
                feedback=approval_row["feedback"],
                created_at=approval_row["created_at"],
                resolved_at=approval_row["resolved_at"],
            )
            if approval_row is not None
            else None
        )

        executions = [
            SandboxExecutionRecord(
                exec_id=item["exec_id"],
                run_id=item["run_id"],
                container_id=item["container_id"],
                exit_code=item["exit_code"],
                log_summary=item["log_summary"],
                archive_path=item["archive_path"],
                duration_ms=item["duration_ms"],
                created_at=item["created_at"],
            )
            for item in exec_rows
        ]

        return RunDetail(
            run_id=row["run_id"],
            thread_id=row["thread_id"],
            repo_path=row["repo_url"],
            pr_id=row["pr_id"],
            status=row["status"],
            token_used=row["token_used"],
            token_budget=row["token_budget"],
            retry_count=row["retry_count"],
            max_retries=row["max_retries"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            diff_hash=state_data.get("diff_hash", ""),
            cache_hit=bool(state_data.get("cache_hit", False)),
            ast_contexts=state_data.get("ast_contexts", []),
            changed_files=state_data.get("changed_files", []),
            review_issues=state_data.get("review_issues", []),
            proposed_patch=state_data.get("proposed_patch", ""),
            patch_summary=state_data.get("patch_summary", ""),
            patch_validation_error=state_data.get("patch_validation_error"),
            patch_applied=bool(state_data.get("patch_applied", False)),
            applied_files=list(state_data.get("applied_files", [])),
            final_report=row["final_report"] or state_data.get("final_report", ""),
            circuit_breaker_reason=state_data.get("circuit_breaker_reason"),
            pending_approval=pending_approval,
            sandbox_executions=executions,
        )

    def record_checkpoint(
        self,
        *,
        checkpoint_id: str,
        thread_id: str,
        parent_id: str | None,
        node: str,
        next_node: str | None,
        state_payload: dict[str, Any],
    ) -> CheckpointItem:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO checkpoints (
                    checkpoint_id, thread_id, parent_id, node, next_node, state_blob, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint_id,
                    thread_id,
                    parent_id,
                    node,
                    next_node,
                    json.dumps(state_payload, ensure_ascii=False),
                    now,
                ),
            )
        return CheckpointItem(
            checkpoint_id=checkpoint_id,
            parent_id=parent_id,
            node=node,
            next_node=next_node,
            created_at=now,
            state=state_payload,
        )

    def list_checkpoints(self, thread_id: str) -> list[CheckpointItem]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM checkpoints WHERE thread_id = ? ORDER BY created_at ASC",
                (thread_id,),
            ).fetchall()
        return [
            CheckpointItem(
                checkpoint_id=row["checkpoint_id"],
                parent_id=row["parent_id"],
                node=row["node"],
                next_node=row["next_node"],
                created_at=row["created_at"],
                state=json.loads(row["state_blob"] or "{}"),
            )
            for row in rows
        ]

    def get_checkpoint(self, thread_id: str, checkpoint_id: str) -> CheckpointItem | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM checkpoints WHERE thread_id = ? AND checkpoint_id = ?",
                (thread_id, checkpoint_id),
            ).fetchone()
        if row is None:
            return None
        return CheckpointItem(
            checkpoint_id=row["checkpoint_id"],
            parent_id=row["parent_id"],
            node=row["node"],
            next_node=row["next_node"],
            created_at=row["created_at"],
            state=json.loads(row["state_blob"] or "{}"),
        )

    def get_latest_checkpoint_id(self, thread_id: str) -> str | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT checkpoint_id FROM checkpoints WHERE thread_id = ? ORDER BY created_at DESC LIMIT 1",
                (thread_id,),
            ).fetchone()
        return row["checkpoint_id"] if row is not None else None

    def get_run_state_json(self, thread_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM workflow_runs WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["state_json"] or "{}")

    def get_sandbox_execution(self, run_id: str, exec_id: str) -> SandboxExecutionRecord | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM sandbox_executions WHERE run_id = ? AND exec_id = ?",
                (run_id, exec_id),
            ).fetchone()
        if row is None:
            return None
        return SandboxExecutionRecord(
            exec_id=row["exec_id"],
            run_id=row["run_id"],
            container_id=row["container_id"],
            exit_code=row["exit_code"],
            log_summary=row["log_summary"],
            archive_path=row["archive_path"],
            duration_ms=row["duration_ms"],
            created_at=row["created_at"],
        )

    def record_sandbox_execution(
        self,
        *,
        exec_id: str,
        run_id: str,
        container_id: str,
        exit_code: int,
        log_summary: str,
        archive_path: str | None,
        duration_ms: int,
    ) -> SandboxExecutionRecord:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO sandbox_executions (
                    exec_id, run_id, container_id, exit_code, log_summary, archive_path, duration_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (exec_id, run_id, container_id, exit_code, log_summary, archive_path, duration_ms, now),
            )
        return SandboxExecutionRecord(
            exec_id=exec_id,
            run_id=run_id,
            container_id=container_id,
            exit_code=exit_code,
            log_summary=log_summary,
            archive_path=archive_path,
            duration_ms=duration_ms,
            created_at=now,
        )

    def create_hitl_approval(
        self,
        *,
        approval_id: str,
        run_id: str,
        thread_id: str,
        patch_diff: str,
        summary: str,
        issues_count: int,
    ) -> PendingApproval:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO hitl_approvals (
                    approval_id, run_id, thread_id, patch_diff, summary, issues_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (approval_id, run_id, thread_id, patch_diff, summary, issues_count, now),
            )
        return PendingApproval(
            approval_id=approval_id,
            patch_diff=patch_diff,
            summary=summary,
            issues_count=issues_count,
            created_at=now,
        )

    def get_approval(self, thread_id: str, approval_id: str) -> PendingApproval | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM hitl_approvals WHERE thread_id = ? AND approval_id = ?",
                (thread_id, approval_id),
            ).fetchone()
        if row is None:
            return None
        return PendingApproval(
            approval_id=row["approval_id"],
            patch_diff=row["patch_diff"],
            summary=row["summary"],
            issues_count=row["issues_count"],
            decision=row["decision"],
            feedback=row["feedback"],
            created_at=row["created_at"],
            resolved_at=row["resolved_at"],
        )

    def resolve_hitl_approval(
        self,
        *,
        approval_id: str,
        decision: str,
        feedback: str,
    ) -> None:
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE hitl_approvals
                SET decision = ?, feedback = ?, resolved_at = ?
                WHERE approval_id = ?
                """,
                (decision, feedback, now, approval_id),
            )

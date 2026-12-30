from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.api.schemas import (
    CheckpointItem,
    PendingApproval,
    RunDetail,
    RunStatus,
    RunSummary,
    SandboxExecutionRecord,
    SSEEventEnvelope,
    SSEEventType,
)
from app.db.database import SQLiteDatabase


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class WorkbenchRepository:
    """Async data access layer covering the 5 workbench tables (including persistent run_events)."""

    def __init__(self, db: SQLiteDatabase) -> None:
        self.db = db

    async def create_run(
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
        async with self.db.write() as conn:
            await conn.execute(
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

    async def update_run_state(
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
        async with self.db.write() as conn:
            await conn.execute(
                f"UPDATE workflow_runs SET {', '.join(updates)} WHERE thread_id = ?",
                params,
            )

    async def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        q: str | None = None,
    ) -> list[RunSummary]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status.strip():
            clauses.append("status = ?")
            params.append(status.strip())
        if q and q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(pr_id LIKE ? OR repo_url LIKE ? OR thread_id LIKE ?)")
            params.extend([like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([limit, offset])

        async with self.db.read() as conn:
            cursor = await conn.execute(
                f"SELECT * FROM workflow_runs {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                params,
            )
            rows = await cursor.fetchall()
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

    async def delete_run(self, thread_id: str) -> tuple[bool, list[str]]:
        """Delete a run and all dependent records; returns (existed, archive_paths_to_remove)."""
        async with self.db.write() as conn:
            cur = await conn.execute(
                "SELECT run_id FROM workflow_runs WHERE thread_id = ?",
                (thread_id,),
            )
            row = await cur.fetchone()
            if row is None:
                return False, []
            run_id = row["run_id"]

            arch_cur = await conn.execute(
                "SELECT archive_path FROM sandbox_executions WHERE run_id = ? AND archive_path IS NOT NULL",
                (run_id,),
            )
            archive_paths = [str(r["archive_path"]) for r in await arch_cur.fetchall() if r["archive_path"]]

            await conn.execute("DELETE FROM run_events WHERE thread_id = ?", (thread_id,))
            await conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,))
            await conn.execute("DELETE FROM hitl_approvals WHERE thread_id = ? OR run_id = ?", (thread_id, run_id))
            await conn.execute("DELETE FROM sandbox_executions WHERE run_id = ?", (run_id,))
            await conn.execute("DELETE FROM workflow_runs WHERE thread_id = ?", (thread_id,))
            return True, archive_paths

    async def get_run_detail(self, thread_id: str) -> RunDetail | None:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT * FROM workflow_runs WHERE thread_id = ?",
                (thread_id,),
            )
            row = await cur.fetchone()
            if row is None:
                return None

            exec_cur = await conn.execute(
                "SELECT * FROM sandbox_executions WHERE run_id = ? ORDER BY created_at ASC",
                (row["run_id"],),
            )
            exec_rows = await exec_cur.fetchall()

            apr_cur = await conn.execute(
                "SELECT * FROM hitl_approvals WHERE thread_id = ? ORDER BY created_at DESC LIMIT 1",
                (thread_id,),
            )
            approval_row = await apr_cur.fetchone()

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
            diff_spec=str(state_data.get("diff_spec", "")),
            github_pr_url=str(state_data.get("github_pr_url", "")),
            test_command=str(state_data.get("test_command", "")),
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
            github_review_posted=bool(state_data.get("github_review_posted", False)),
            github_review_url=state_data.get("github_review_url"),
            final_report=row["final_report"] or state_data.get("final_report", ""),
            circuit_breaker_reason=state_data.get("circuit_breaker_reason"),
            pending_approval=pending_approval,
            sandbox_executions=executions,
        )

    async def record_checkpoint(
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
        async with self.db.write() as conn:
            await conn.execute(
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

    async def list_checkpoints(self, thread_id: str) -> list[CheckpointItem]:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT * FROM checkpoints WHERE thread_id = ? ORDER BY created_at ASC",
                (thread_id,),
            )
            rows = await cur.fetchall()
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

    async def get_checkpoint(self, thread_id: str, checkpoint_id: str) -> CheckpointItem | None:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT * FROM checkpoints WHERE thread_id = ? AND checkpoint_id = ?",
                (thread_id, checkpoint_id),
            )
            row = await cur.fetchone()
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

    async def get_latest_checkpoint_id(self, thread_id: str) -> str | None:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT checkpoint_id FROM checkpoints WHERE thread_id = ? ORDER BY created_at DESC LIMIT 1",
                (thread_id,),
            )
            row = await cur.fetchone()
        return row["checkpoint_id"] if row is not None else None

    async def get_run_state_json(self, thread_id: str) -> dict[str, Any] | None:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT state_json FROM workflow_runs WHERE thread_id = ?",
                (thread_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return json.loads(row["state_json"] or "{}")

    async def get_sandbox_execution(self, run_id: str, exec_id: str) -> SandboxExecutionRecord | None:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT * FROM sandbox_executions WHERE run_id = ? AND exec_id = ?",
                (run_id, exec_id),
            )
            row = await cur.fetchone()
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

    async def record_sandbox_execution(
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
        async with self.db.write() as conn:
            await conn.execute(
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

    async def create_hitl_approval(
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
        async with self.db.write() as conn:
            await conn.execute(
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

    async def get_approval(self, thread_id: str, approval_id: str) -> PendingApproval | None:
        async with self.db.read() as conn:
            cur = await conn.execute(
                "SELECT * FROM hitl_approvals WHERE thread_id = ? AND approval_id = ?",
                (thread_id, approval_id),
            )
            row = await cur.fetchone()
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

    async def resolve_hitl_approval(
        self,
        *,
        approval_id: str,
        decision: str,
        feedback: str,
    ) -> None:
        now = utc_now_iso()
        async with self.db.write() as conn:
            await conn.execute(
                """
                UPDATE hitl_approvals
                SET decision = ?, feedback = ?, resolved_at = ?
                WHERE approval_id = ?
                """,
                (decision, feedback, now, approval_id),
            )

    async def append_event(
        self,
        *,
        thread_id: str,
        event: SSEEventType,
        data: dict[str, Any],
        created_at: str | None = None,
    ) -> tuple[int, str]:
        now = created_at or utc_now_iso()
        payload_json = json.dumps(data, ensure_ascii=False)
        async with self.db.write() as conn:
            cur = await conn.execute(
                """
                INSERT INTO run_events (thread_id, event, data_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (thread_id, event, payload_json, now),
            )
            seq = int(cur.lastrowid or 0)
        return seq, now

    async def list_events(
        self,
        thread_id: str,
        *,
        after_seq: int = 0,
        limit: int = 2000,
    ) -> list[tuple[int, SSEEventEnvelope]]:
        async with self.db.read() as conn:
            cur = await conn.execute(
                """
                SELECT seq, event, data_json, created_at
                FROM run_events
                WHERE thread_id = ? AND seq > ?
                ORDER BY seq ASC
                LIMIT ?
                """,
                (thread_id, after_seq, limit),
            )
            rows = await cur.fetchall()
        result: list[tuple[int, SSEEventEnvelope]] = []
        for row in rows:
            result.append(
                (
                    int(row["seq"]),
                    SSEEventEnvelope(
                        event=row["event"],
                        data=json.loads(row["data_json"] or "{}"),
                        timestamp=row["created_at"],
                    ),
                )
            )
        return result


def prune_log_archive_dir(archive_dir: Path, *, max_files: int = 200, max_age_days: int = 14) -> int:
    """Remove stale sandbox log files exceeding retention age or count cap."""
    if not archive_dir.is_dir():
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    files = sorted(
        (p for p in archive_dir.glob("*.log") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = 0
    for idx, path in enumerate(files):
        try:
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            if idx >= max_files or mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed

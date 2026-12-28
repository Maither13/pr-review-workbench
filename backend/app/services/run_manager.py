from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

from langgraph.types import Command

from app.api.schemas import (
    ApprovalRequest,
    ApprovalResponse,
    CheckpointListResponse,
    CreateRunRequest,
    ExecutionLogResponse,
    ReplayRunRequest,
    ReplayRunResponse,
    RepoFileResponse,
    RunDetail,
    RunDiffResponse,
    RunStatus,
    RunSummary,
)
from app.db.repository import WorkbenchRepository
from app.graph.state import PRGraphState
from app.mcp_tools.git_server import SafeRepoToolBox
from app.services.event_bus import EventBus

_FORKABLE_NODES = frozenset({"diff_planner", "code_reviewer", "sandbox_runner", "self_healing_fixer"})


class RunManager:
    """Orchestrates LangGraph lifecycle, concurrency limiting, checkpointing, HITL resumption, and read-only inspection."""

    def __init__(
        self,
        *,
        graph: Any,
        repo: WorkbenchRepository,
        event_bus: EventBus,
        toolbox: SafeRepoToolBox | None = None,
        log_archive_dir: Path | None = None,
        max_concurrent_runs: int = 4,
    ) -> None:
        self.graph = graph
        self.repo = repo
        self.event_bus = event_bus
        self.toolbox = toolbox
        self.log_archive_dir = log_archive_dir.resolve() if log_archive_dir is not None else None
        self._run_semaphore = asyncio.Semaphore(max_concurrent_runs)
        self._tasks: set[asyncio.Task[Any]] = set()

    def create_and_start_run(self, req: CreateRunRequest) -> RunSummary:
        if self.toolbox is not None:
            target_repo = self.toolbox.resolve_safe_path(req.repo_path)
            if not target_repo.is_dir():
                raise FileNotFoundError(f"Repository directory not found: {req.repo_path}")

        run_id = f"run_{uuid.uuid4().hex[:8]}"
        thread_id = f"thr_{uuid.uuid4().hex[:8]}"
        summary = self.repo.create_run(
            run_id=run_id,
            thread_id=thread_id,
            repo_path=req.repo_path,
            pr_id=req.pr_id,
            token_budget=req.token_budget,
            max_retries=req.max_retries,
        )

        initial_state = PRGraphState(
            run_id=run_id,
            thread_id=thread_id,
            repo_path=req.repo_path,
            pr_id=req.pr_id,
            token_budget=req.token_budget,
            max_retries=req.max_retries,
        )
        self._spawn(self._execute_graph(thread_id, initial_state))
        return summary

    def resume_approval(self, thread_id: str, req: ApprovalRequest) -> ApprovalResponse:
        detail = self.repo.get_run_detail(thread_id)
        if detail is None:
            raise KeyError(f"Run not found for thread_id={thread_id}")

        approval = self.repo.get_approval(thread_id, req.approval_id)
        if approval is None:
            raise LookupError(f"Approval not found: {req.approval_id}")
        if approval.resolved_at is not None:
            raise ValueError(f"Approval already resolved: {req.approval_id}")

        self.repo.update_run_state(thread_id=thread_id, status="running")
        command = Command(
            resume={
                "decision": req.decision,
                "feedback": req.feedback,
                "apply_patch": req.apply_patch,
            }
        )
        self._spawn(self._execute_graph(thread_id, command))

        return ApprovalResponse(
            thread_id=thread_id,
            approval_id=req.approval_id,
            decision=req.decision,
            status="resumed",
        )

    def replay_from_checkpoint(self, source_thread_id: str, req: ReplayRunRequest) -> ReplayRunResponse:
        """Branch a new run from a historical checkpoint snapshot and resume from that point."""
        source_detail = self.repo.get_run_detail(source_thread_id)
        if source_detail is None:
            raise KeyError(f"Source run not found for thread_id={source_thread_id}")

        checkpoint = self.repo.get_checkpoint(source_thread_id, req.checkpoint_id)
        if checkpoint is None:
            raise LookupError(f"Checkpoint not found: {req.checkpoint_id}")

        new_run_id = f"run_{uuid.uuid4().hex[:8]}"
        new_thread_id = f"thr_{uuid.uuid4().hex[:8]}"
        restored = PRGraphState.model_validate(checkpoint.state)
        token_budget = req.token_budget if req.token_budget is not None else restored.token_budget
        max_retries = req.max_retries if req.max_retries is not None else restored.max_retries

        forked_state = restored.model_copy(
            update={
                "run_id": new_run_id,
                "thread_id": new_thread_id,
                "token_budget": token_budget,
                "max_retries": max_retries,
                "instruction_override": req.instruction_override or restored.instruction_override,
                "circuit_breaker_reason": None,
                "error_hashes": [],
                "patch_validation_error": None,
                "patch_applied": False,
                "applied_files": [],
                "revise_count": 0,
                "approval_id": None,
                "approval_decision": None,
                "approval_feedback": "",
                "final_status": None,
                "final_report": "",
            }
        )

        self.repo.create_run(
            run_id=new_run_id,
            thread_id=new_thread_id,
            repo_path=forked_state.repo_path,
            pr_id=f"{forked_state.pr_id}@replay",
            token_budget=token_budget,
            max_retries=max_retries,
        )

        as_node = checkpoint.node if checkpoint.node in _FORKABLE_NODES else "code_reviewer"
        self._spawn(self._fork_and_execute(new_thread_id, forked_state, as_node=as_node))

        return ReplayRunResponse(
            source_thread_id=source_thread_id,
            source_checkpoint_id=req.checkpoint_id,
            new_run_id=new_run_id,
            new_thread_id=new_thread_id,
            status="queued",
        )

    def list_runs(self) -> list[RunSummary]:
        return self.repo.list_runs()

    def get_run_detail(self, thread_id: str) -> RunDetail | None:
        return self.repo.get_run_detail(thread_id)

    def get_run_diff(self, thread_id: str) -> RunDiffResponse | None:
        detail = self.repo.get_run_detail(thread_id)
        if detail is None:
            return None
        state_json = self.repo.get_run_state_json(thread_id) or {}
        raw_diff = str(state_json.get("raw_diff", ""))
        return RunDiffResponse(
            thread_id=thread_id,
            pr_id=detail.pr_id,
            diff_hash=detail.diff_hash,
            raw_diff=raw_diff,
            proposed_patch=detail.proposed_patch,
        )

    def read_run_file(self, thread_id: str, rel_path: str, max_lines: int = 400) -> RepoFileResponse:
        detail = self.repo.get_run_detail(thread_id)
        if detail is None:
            raise KeyError(f"Run not found for thread_id={thread_id}")
        if self.toolbox is None:
            raise RuntimeError("Repository toolbox is not configured.")

        repo_dir = self.toolbox.resolve_safe_path(detail.repo_path)
        scoped_toolbox = SafeRepoToolBox(repo_dir)
        target = scoped_toolbox.resolve_safe_path(rel_path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {rel_path}")

        all_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        truncated = len(all_lines) > max_lines
        return RepoFileResponse(
            thread_id=thread_id,
            path=rel_path,
            content="\n".join(all_lines[:max_lines]),
            truncated=truncated,
        )

    def get_execution_full_log(self, thread_id: str, exec_id: str) -> ExecutionLogResponse | None:
        detail = self.repo.get_run_detail(thread_id)
        if detail is None:
            raise KeyError(f"Run not found for thread_id={thread_id}")

        record = self.repo.get_sandbox_execution(detail.run_id, exec_id)
        if record is None:
            return None

        full_log = record.log_summary
        from_archive = False
        if record.archive_path:
            archive_file = Path(record.archive_path).resolve()
            allowed = (
                self.log_archive_dir is None
                or archive_file.is_relative_to(self.log_archive_dir)
            )
            if allowed and archive_file.is_file():
                full_log = archive_file.read_text(encoding="utf-8", errors="replace")
                from_archive = True

        return ExecutionLogResponse(
            thread_id=thread_id,
            exec_id=record.exec_id,
            exit_code=record.exit_code,
            container_id=record.container_id,
            duration_ms=record.duration_ms,
            full_log=full_log,
            from_archive=from_archive,
        )

    def get_checkpoints(self, thread_id: str) -> CheckpointListResponse | None:
        if self.repo.get_run_detail(thread_id) is None:
            return None
        return CheckpointListResponse(
            thread_id=thread_id,
            checkpoints=self.repo.list_checkpoints(thread_id),
        )

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _fork_and_execute(self, thread_id: str, forked_state: PRGraphState, *, as_node: str) -> None:
        config = {"configurable": {"thread_id": thread_id}}
        await self.graph.aupdate_state(config, forked_state.model_dump(), as_node=as_node)
        self.repo.record_checkpoint(
            checkpoint_id=f"ckpt_fork_{uuid.uuid4().hex[:8]}",
            thread_id=thread_id,
            parent_id=None,
            node=as_node,
            next_node="resumed_branch",
            state_payload=forked_state.model_dump(mode="json"),
        )
        await self._execute_graph(thread_id, None)

    async def _execute_graph(self, thread_id: str, graph_input: Any) -> None:
        async with self._run_semaphore:
            await self._run_graph_inner(thread_id, graph_input)

    async def _run_graph_inner(self, thread_id: str, graph_input: Any) -> None:
        config = {"configurable": {"thread_id": thread_id}}
        self.repo.update_run_state(thread_id=thread_id, status="running")
        interrupted = False

        try:
            async for chunk in self.graph.astream(graph_input, config=config, stream_mode="updates"):
                if "__interrupt__" in chunk:
                    interrupted = True
                    continue

                snapshot = await self.graph.aget_state(config)
                state_dict = self._serialize_state(snapshot.values)
                next_node = snapshot.next[0] if snapshot.next else None
                parent_id = self.repo.get_latest_checkpoint_id(thread_id)
                checkpoint_id = (
                    snapshot.config.get("configurable", {}).get("checkpoint_id")
                    or f"ckpt_{uuid.uuid4().hex[:8]}"
                )

                for node_name in chunk.keys():
                    self.repo.record_checkpoint(
                        checkpoint_id=f"{checkpoint_id}_{node_name}",
                        thread_id=thread_id,
                        parent_id=parent_id,
                        node=str(node_name),
                        next_node=next_node,
                        state_payload=state_dict,
                    )
                    parent_id = f"{checkpoint_id}_{node_name}"

                self.repo.update_run_state(
                    thread_id=thread_id,
                    status="running",
                    token_used=int(state_dict.get("token_used", 0)),
                    token_budget=int(state_dict["token_budget"]) if "token_budget" in state_dict else None,
                    retry_count=int(state_dict.get("retry_count", 0)),
                    max_retries=int(state_dict["max_retries"]) if "max_retries" in state_dict else None,
                    state_payload=state_dict,
                )

            final_snapshot = await self.graph.aget_state(config)
            final_state = self._serialize_state(final_snapshot.values)

            if interrupted or final_snapshot.next:
                parent_id = self.repo.get_latest_checkpoint_id(thread_id)
                ckpt_id = (
                    final_snapshot.config.get("configurable", {}).get("checkpoint_id")
                    or f"ckpt_{uuid.uuid4().hex[:8]}"
                )
                self.repo.record_checkpoint(
                    checkpoint_id=f"{ckpt_id}_hitl_interrupt",
                    thread_id=thread_id,
                    parent_id=parent_id,
                    node="hitl_gate",
                    next_node="hitl_gate",
                    state_payload=final_state,
                )
                self.repo.update_run_state(
                    thread_id=thread_id,
                    status="awaiting_approval",
                    token_used=int(final_state.get("token_used", 0)),
                    token_budget=int(final_state["token_budget"]) if "token_budget" in final_state else None,
                    retry_count=int(final_state.get("retry_count", 0)),
                    max_retries=int(final_state["max_retries"]) if "max_retries" in final_state else None,
                    state_payload=final_state,
                )
                return

            final_status: RunStatus = final_state.get("final_status") or "completed"
            final_report = str(final_state.get("final_report", "执行完成"))
            self.repo.update_run_state(
                thread_id=thread_id,
                status=final_status,
                token_used=int(final_state.get("token_used", 0)),
                token_budget=int(final_state["token_budget"]) if "token_budget" in final_state else None,
                retry_count=int(final_state.get("retry_count", 0)),
                max_retries=int(final_state["max_retries"]) if "max_retries" in final_state else None,
                state_payload=final_state,
                final_report=final_report,
            )
            await self.event_bus.publish(
                thread_id,
                "run_finished",
                {
                    "status": final_status,
                    "final_report": final_report,
                    "token_used": int(final_state.get("token_used", 0)),
                    "retry_count": int(final_state.get("retry_count", 0)),
                },
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error_report = f"状态机执行异常：{exc}"
            self.repo.update_run_state(
                thread_id=thread_id,
                status="failed",
                final_report=error_report,
            )
            await self.event_bus.publish(
                thread_id,
                "run_finished",
                {"status": "failed", "final_report": error_report},
            )

    @staticmethod
    def _serialize_state(values: Any) -> dict[str, Any]:
        if values is None:
            return {}
        if isinstance(values, PRGraphState):
            return values.model_dump(mode="json")
        if isinstance(values, dict):
            return PRGraphState.model_validate(values).model_dump(mode="json")
        return {}

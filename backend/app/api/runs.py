from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from app.api.schemas import (
    ApprovalRequest,
    ApprovalResponse,
    CancelRunResponse,
    CheckpointListResponse,
    CreateRunRequest,
    DeleteRunResponse,
    ExecutionLogResponse,
    ReplayRunRequest,
    ReplayRunResponse,
    RepoFileResponse,
    RunDetail,
    RunDiffResponse,
    RunSummary,
)
from app.mcp_tools.git_server import PathTraversalError
from app.services.event_bus import EventBus
from app.services.run_manager import RunManager

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


def _get_manager(request: Request) -> RunManager:
    manager: RunManager | None = getattr(request.app.state.container, "run_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Workflow engine is not initialized.")
    return manager


def _get_bus(request: Request) -> EventBus:
    return request.app.state.container.event_bus


@router.post("", response_model=RunSummary, status_code=status.HTTP_201_CREATED)
async def create_run(payload: CreateRunRequest, request: Request) -> RunSummary:
    manager = _get_manager(request)
    try:
        return await manager.create_and_start_run(payload)
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=list[RunSummary])
async def list_runs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    run_status: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=200),
) -> list[RunSummary]:
    manager = _get_manager(request)
    return await manager.list_runs(limit=limit, offset=offset, status=run_status, q=q)


@router.get("/{thread_id}", response_model=RunDetail)
async def get_run_detail(thread_id: str, request: Request) -> RunDetail:
    manager = _get_manager(request)
    detail = await manager.get_run_detail(thread_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {thread_id}")
    return detail


@router.post("/{thread_id}/cancel", response_model=CancelRunResponse)
async def cancel_run(thread_id: str, request: Request) -> CancelRunResponse:
    manager = _get_manager(request)
    try:
        return await manager.cancel_run(thread_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{thread_id}", response_model=DeleteRunResponse)
async def delete_run(thread_id: str, request: Request) -> DeleteRunResponse:
    manager = _get_manager(request)
    result = await manager.delete_run(thread_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {thread_id}")
    return result


@router.get("/{thread_id}/stream")
async def stream_run_events(
    thread_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
) -> StreamingResponse:
    manager = _get_manager(request)
    if await manager.get_run_detail(thread_id) is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {thread_id}")

    last_event_id = after_seq
    header_val = request.headers.get("last-event-id", "").strip()
    if header_val.isdigit():
        last_event_id = max(last_event_id, int(header_val))

    bus = _get_bus(request)
    return StreamingResponse(
        bus.subscribe(thread_id, last_event_id=last_event_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{thread_id}/approve", response_model=ApprovalResponse)
async def approve_run(thread_id: str, payload: ApprovalRequest, request: Request) -> ApprovalResponse:
    manager = _get_manager(request)
    try:
        return await manager.resume_approval(thread_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{thread_id}/checkpoints", response_model=CheckpointListResponse)
async def list_checkpoints(thread_id: str, request: Request) -> CheckpointListResponse:
    manager = _get_manager(request)
    result = await manager.get_checkpoints(thread_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {thread_id}")
    return result


@router.post("/{thread_id}/replay", response_model=ReplayRunResponse, status_code=status.HTTP_201_CREATED)
async def replay_run(thread_id: str, payload: ReplayRunRequest, request: Request) -> ReplayRunResponse:
    manager = _get_manager(request)
    try:
        return await manager.replay_from_checkpoint(thread_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{thread_id}/diff", response_model=RunDiffResponse)
async def get_run_diff(thread_id: str, request: Request) -> RunDiffResponse:
    manager = _get_manager(request)
    diff_resp = await manager.get_run_diff(thread_id)
    if diff_resp is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {thread_id}")
    return diff_resp


@router.get("/{thread_id}/files", response_model=RepoFileResponse)
async def read_repo_file(
    thread_id: str,
    request: Request,
    path: str = Query(..., min_length=1, description="Relative path inside the run repository"),
    max_lines: int = Query(default=2000, ge=1, le=5000),
) -> RepoFileResponse:
    manager = _get_manager(request)
    try:
        return await manager.read_run_file(thread_id, rel_path=path, max_lines=max_lines)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{thread_id}/executions/{exec_id}/log", response_model=ExecutionLogResponse)
async def get_execution_log(thread_id: str, exec_id: str, request: Request) -> ExecutionLogResponse:
    manager = _get_manager(request)
    try:
        log_resp = await manager.get_execution_full_log(thread_id, exec_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if log_resp is None:
        raise HTTPException(status_code=404, detail=f"Execution not found: {exec_id}")
    return log_resp

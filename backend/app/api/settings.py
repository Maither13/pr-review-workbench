from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.schemas import (
    DemoResetResponse,
    LLMSettingsResponse,
    LLMSettingsUpdateRequest,
    LLMTestRequest,
    LLMTestResponse,
    SandboxSettingsResponse,
    SandboxSettingsUpdateRequest,
    WorkspaceListResponse,
    WorkspacePathRequest,
)
from app.services.workspace_service import reset_demo_repo

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])
demo_router = APIRouter(prefix="/api/v1/demo", tags=["demo"])


@router.get("/llm", response_model=LLMSettingsResponse)
async def get_llm_settings(request: Request) -> LLMSettingsResponse:
    return request.app.state.container.llm_settings.to_response()


@router.put("/llm", response_model=LLMSettingsResponse)
async def update_llm_settings(
    payload: LLMSettingsUpdateRequest,
    request: Request,
) -> LLMSettingsResponse:
    container = request.app.state.container
    try:
        return container.llm_settings.update(payload, container.dynamic_llm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/llm/test", response_model=LLMTestResponse)
async def test_llm_settings(
    payload: LLMTestRequest,
    request: Request,
) -> LLMTestResponse:
    container = request.app.state.container
    try:
        return await container.llm_settings.test_connection(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sandbox", response_model=SandboxSettingsResponse)
async def get_sandbox_settings(request: Request) -> SandboxSettingsResponse:
    return await request.app.state.container.sandbox_settings.get_response()


@router.put("/sandbox", response_model=SandboxSettingsResponse)
async def update_sandbox_settings(
    payload: SandboxSettingsUpdateRequest,
    request: Request,
) -> SandboxSettingsResponse:
    container = request.app.state.container
    try:
        return await container.sandbox_settings.update(payload, container.dynamic_sandbox)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/workspaces", response_model=WorkspaceListResponse)
async def list_workspaces(request: Request) -> WorkspaceListResponse:
    return request.app.state.container.workspace_settings.list_workspaces()


@router.post("/workspaces", response_model=WorkspaceListResponse)
async def add_workspace(payload: WorkspacePathRequest, request: Request) -> WorkspaceListResponse:
    container = request.app.state.container
    try:
        return container.workspace_settings.add_workspace(payload.path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/workspaces", response_model=WorkspaceListResponse)
async def remove_workspace(
    request: Request,
    path: str = Query(..., min_length=1, max_length=500),
) -> WorkspaceListResponse:
    container = request.app.state.container
    try:
        return container.workspace_settings.remove_workspace(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@demo_router.post("/reset", response_model=DemoResetResponse)
async def reset_demo_repository(request: Request) -> DemoResetResponse:
    container = request.app.state.container
    return reset_demo_repo(container.settings.workspace_root)

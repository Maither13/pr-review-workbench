from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.schemas import (
    LLMSettingsResponse,
    LLMSettingsUpdateRequest,
    LLMTestRequest,
    LLMTestResponse,
    SandboxSettingsResponse,
    SandboxSettingsUpdateRequest,
)

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])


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

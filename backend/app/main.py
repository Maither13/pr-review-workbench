from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.runs import router as runs_router
from app.api.settings import demo_router, router as settings_router
from app.config import Settings
from app.deps import AppContainer


def create_app(
    settings: Settings | None = None,
    container: AppContainer | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings()
    resolved_container = container or AppContainer(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await resolved_container.startup()
        app.state.container = resolved_container
        try:
            yield
        finally:
            await resolved_container.shutdown()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        cfg = resolved_container.llm_settings.config
        sb = resolved_container.sandbox_settings.config
        return {
            "status": "ok",
            "version": resolved_settings.app_version,
            "llm_provider": cfg.provider,
            "llm_model": cfg.model,
            "sandbox_mode": sb.mode,
            "sandbox_image": sb.image,
        }

    app.include_router(runs_router)
    app.include_router(settings_router)
    app.include_router(demo_router)
    return app


app = create_app()

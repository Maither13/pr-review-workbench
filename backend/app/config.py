from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PR Review Workbench API"
    app_version: str = "0.3.0"

    # LLM & GitHub configuration
    llm_provider: Literal["mock", "openai_compatible"] = "mock"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_timeout_seconds: float = 60.0
    llm_max_parse_retries: int = Field(default=2, ge=0, le=5)
    github_token: str = ""

    # Sandbox configuration: mock | local (temp copy + real pytest) | docker (isolated container)
    sandbox_mode: Literal["mock", "local", "docker"] = "mock"
    sandbox_image: str = "pr-workbench-sandbox:latest"
    sandbox_auto_build_deps_image: bool = False
    sandbox_max_concurrency: int = Field(default=3, ge=1, le=16)
    sandbox_timeout_seconds: int = Field(default=30, ge=5, le=300)
    sandbox_mem_limit: str = "512m"
    sandbox_nano_cpus: int = 1_000_000_000
    sandbox_pids_limit: int = Field(default=64, ge=16, le=512)
    forbid_test_modification: bool = True
    auto_apply_on_approve: bool = False

    # Storage, cache & workspace
    database_path: Path = BACKEND_DIR / "data" / "workbench.db"
    checkpoint_db_path: Path = BACKEND_DIR / "data" / "checkpoints.db"
    log_archive_dir: Path = BACKEND_DIR / "data" / "sandbox_logs"
    workspace_root: Path = PROJECT_ROOT
    redis_url: str = ""
    cache_ttl_seconds: int = Field(default=300, ge=10, le=86400)

    # Circuit breaker & concurrency defaults
    default_token_budget: int = Field(default=12000, ge=500)
    default_max_retries: int = Field(default=3, ge=0, le=10)
    reviewer_max_concurrency: int = Field(default=3, ge=1, le=16)
    max_concurrent_runs: int = Field(default=4, ge=1, le=64)

    # Mock UX pacing (set to 0 in tests)
    mock_step_delay_seconds: float = 0.25

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://tauri.localhost,https://tauri.localhost,tauri://localhost"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def ensure_directories(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_db_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_archive_dir.mkdir(parents=True, exist_ok=True)

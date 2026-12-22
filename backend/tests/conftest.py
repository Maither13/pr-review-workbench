from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    demo_repo = tmp_path / "demo_repo"
    demo_repo.mkdir()
    (demo_repo / "auth.py").write_text(
        "def is_token_expired(exp: int, now: int) -> bool:\n    return now > exp\n",
        encoding="utf-8",
    )
    return Settings(
        llm_provider="mock",
        sandbox_mode="mock",
        database_path=tmp_path / "workbench.db",
        checkpoint_db_path=tmp_path / "checkpoints.db",
        log_archive_dir=tmp_path / "logs",
        workspace_root=tmp_path,
        mock_step_delay_seconds=0.0,
    )


@pytest.fixture()
def test_app(test_settings: Settings):
    return create_app(settings=test_settings)

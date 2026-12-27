"""Frozen-friendly entrypoint for the PR Review Workbench FastAPI sidecar."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def _ensure_stdio() -> None:
    # Under console=False (Windows GUI subsystem), stdout/stderr can be None, which breaks uvicorn logging.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _configure_runtime_env() -> None:
    frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return

    local_app_data = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    app_root = Path(os.environ.get("PRWB_DATA_DIR") or (local_app_data / "PRReviewWorkbench"))
    data_dir = app_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("DATABASE_PATH", str(data_dir / "workbench.db"))
    os.environ.setdefault("CHECKPOINT_DB_PATH", str(data_dir / "checkpoints.db"))
    os.environ.setdefault("LOG_ARCHIVE_DIR", str(data_dir / "sandbox_logs"))
    os.environ.setdefault("WORKSPACE_ROOT", str(os.environ.get("PRWB_WORKSPACE_ROOT") or app_root))
    os.environ.setdefault("SANDBOX_MODE", "local")

    # Seed the bundled demo repo once so double-clicking the desktop app works immediately.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled_demo = Path(meipass) / "evals" / "demo_repo"
        target_demo = app_root / "evals" / "demo_repo"
        if bundled_demo.is_dir() and not target_demo.exists():
            target_demo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(bundled_demo, target_demo)


def _maybe_run_pytest_subprocess() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--run-pytest":
        work_dir = Path(sys.argv[2]).resolve()
        extra_args = sys.argv[3:] or ["-q"]
        os.chdir(work_dir)
        if str(work_dir) not in sys.path:
            sys.path.insert(0, str(work_dir))
        import pytest

        raise SystemExit(pytest.main(extra_args))


def main() -> None:
    _ensure_stdio()
    _maybe_run_pytest_subprocess()
    _configure_runtime_env()

    import uvicorn
    from app.main import app

    host = os.environ.get("PRWB_HOST", "127.0.0.1")
    port = int(os.environ.get("PRWB_PORT", "8000"))
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()

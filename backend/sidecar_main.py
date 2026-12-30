"""Frozen-friendly entrypoint for the PR Review Workbench FastAPI sidecar."""
from __future__ import annotations

import datetime
import os
import shutil
import sys
import traceback
from pathlib import Path

MAX_SIDECAR_LOG_BYTES = 2 * 1024 * 1024


def resolve_app_root() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return Path(os.environ.get("PRWB_DATA_DIR") or (local_app_data / "PRReviewWorkbench"))


def _open_sidecar_log(log_path: Path):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.exists():
        try:
            if log_path.stat().st_size > MAX_SIDECAR_LOG_BYTES:
                rotated = log_path.with_suffix(".log.old")
                log_path.replace(rotated)
        except OSError:
            pass
    return open(log_path, "a", encoding="utf-8", buffering=1)


def _ensure_stdio(log_path: Path | None = None) -> None:
    # Under console=False (Windows GUI subsystem), stdout/stderr can be None, which breaks uvicorn logging.
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = None
    if log_path is not None:
        try:
            stream = _open_sidecar_log(log_path)
        except OSError:
            stream = None
    if stream is None:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _configure_runtime_env() -> Path | None:
    frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        return None

    app_root = resolve_app_root()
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
        if bundled_demo.is_dir():
            os.environ.setdefault("PRWB_DEMO_TEMPLATE_DIR", str(bundled_demo))
            if not target_demo.exists():
                target_demo.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(bundled_demo, target_demo)

    return data_dir / "sidecar.log"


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
    # Keep subprocess pytest stdout/stderr attached to caller pipes before any log redirection.
    _maybe_run_pytest_subprocess()
    log_path = _configure_runtime_env()
    _ensure_stdio(log_path)

    host = os.environ.get("PRWB_HOST", "127.0.0.1")
    port = int(os.environ.get("PRWB_PORT", "8000"))
    ts = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    print(f"[{ts}] [sidecar] starting FastAPI on {host}:{port} (frozen={getattr(sys, 'frozen', False)})", flush=True)

    try:
        import uvicorn
        from app.main import app

        uvicorn.run(app, host=host, port=port, log_level="warning")
    except Exception:
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()

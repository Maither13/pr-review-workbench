from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    thread_id TEXT UNIQUE NOT NULL,
    repo_url TEXT NOT NULL,
    pr_id TEXT NOT NULL,
    status TEXT NOT NULL,
    token_used INTEGER NOT NULL DEFAULT 0,
    token_budget INTEGER NOT NULL,
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 3,
    state_json TEXT NOT NULL DEFAULT '{}',
    final_report TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    parent_id TEXT,
    node TEXT NOT NULL,
    next_node TEXT,
    state_blob TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_checkpoints_thread_time
    ON checkpoints (thread_id, created_at);

CREATE TABLE IF NOT EXISTS sandbox_executions (
    exec_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    container_id TEXT NOT NULL,
    exit_code INTEGER NOT NULL,
    log_summary TEXT NOT NULL,
    archive_path TEXT,
    duration_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_sandbox_exec_run_time
    ON sandbox_executions (run_id, created_at);

CREATE TABLE IF NOT EXISTS hitl_approvals (
    approval_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    patch_diff TEXT NOT NULL,
    summary TEXT NOT NULL,
    issues_count INTEGER NOT NULL DEFAULT 0,
    decision TEXT,
    feedback TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_hitl_thread_time
    ON hitl_approvals (thread_id, created_at);
"""


class SQLiteDatabase:
    """SQLite connection manager with WAL mode enabled (PostgreSQL swap-ready)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

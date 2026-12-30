from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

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

CREATE TABLE IF NOT EXISTS run_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id TEXT NOT NULL,
    event TEXT NOT NULL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_run_events_thread_seq
    ON run_events (thread_id, seq);
"""


class SQLiteDatabase:
    """Persistent async SQLite connection manager (WAL mode + write serialization)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    async def startup(self) -> None:
        async with self._lock:
            if self._conn is not None:
                return
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = await aiosqlite.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA foreign_keys=ON;")
            await conn.execute("PRAGMA busy_timeout=30000;")
            await conn.executescript(SCHEMA_SQL)
            await conn.commit()
            self._conn = conn

    async def close(self) -> None:
        async with self._lock:
            if self._conn is not None:
                await self._conn.close()
                self._conn = None

    async def _ensure_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            await self.startup()
        assert self._conn is not None
        return self._conn

    @asynccontextmanager
    async def read(self) -> AsyncIterator[aiosqlite.Connection]:
        conn = await self._ensure_conn()
        yield conn

    @asynccontextmanager
    async def write(self) -> AsyncIterator[aiosqlite.Connection]:
        await self._ensure_conn()
        async with self._lock:
            assert self._conn is not None
            try:
                yield self._conn
                await self._conn.commit()
            except Exception:
                await self._conn.rollback()
                raise

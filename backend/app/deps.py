from __future__ import annotations

from contextlib import AsyncExitStack

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.config import Settings
from app.db.database import SQLiteDatabase
from app.db.repository import WorkbenchRepository, prune_log_archive_dir
from app.graph.nodes import GraphNodeDeps
from app.graph.workflow import build_pr_workflow
from app.llm.client import LLMClient
from app.llm.settings_service import DynamicLLMClient, LLMSettingsService
from app.mcp_tools.git_server import SafeRepoToolBox
from app.sandbox.docker_runner import SandboxRunner
from app.sandbox.settings_service import DynamicSandboxRunner, SandboxSettingsService
from app.services.cache import CacheBackend, InMemoryTTLCache, RedisCache
from app.services.event_bus import EventBus
from app.services.run_manager import RunManager
from app.services.workspace_service import WorkspaceSettingsService


class AppContainer:
    """Dependency injection container enabling clean Fake/Mock overrides in tests."""

    def __init__(
        self,
        settings: Settings,
        *,
        llm: LLMClient | None = None,
        sandbox: SandboxRunner | None = None,
        repo: WorkbenchRepository | None = None,
        event_bus: EventBus | None = None,
        toolbox: SafeRepoToolBox | None = None,
        cache: CacheBackend | None = None,
    ) -> None:
        self.settings = settings
        self.settings.ensure_directories()

        self.db = SQLiteDatabase(self.settings.database_path)
        self.repo = repo or WorkbenchRepository(self.db)
        self.event_bus = event_bus or EventBus(repo=self.repo)
        if event_bus is not None:
            self.event_bus.bind_repository(self.repo)
        self.toolbox = toolbox or SafeRepoToolBox(self.settings.workspace_root)
        self.workspace_settings = WorkspaceSettingsService(self.settings, self.toolbox)
        self.cache = cache or self._create_cache()
        self.llm_settings = LLMSettingsService(self.settings)
        if llm is not None:
            self.dynamic_llm: DynamicLLMClient | None = None
            self.llm: LLMClient = llm
        else:
            self.dynamic_llm = DynamicLLMClient(self.llm_settings.build_client())
            self.llm = self.dynamic_llm
        self.sandbox_settings = SandboxSettingsService(self.settings)
        if sandbox is not None:
            self.dynamic_sandbox: DynamicSandboxRunner | None = None
            self.sandbox: SandboxRunner = sandbox
        else:
            self.dynamic_sandbox = DynamicSandboxRunner(self.sandbox_settings.build_runner())
            self.sandbox = self.dynamic_sandbox

        self._exit_stack = AsyncExitStack()
        self._checkpoint_conn: aiosqlite.Connection | None = None
        self.checkpointer = None
        self.graph = None
        self.run_manager: RunManager | None = None

    def _create_cache(self) -> CacheBackend:
        if self.settings.redis_url.strip():
            return RedisCache(self.settings.redis_url.strip())
        return InMemoryTTLCache()

    async def startup(self) -> None:
        await self.db.startup()
        prune_log_archive_dir(self.settings.log_archive_dir)
        conn = await self._exit_stack.enter_async_context(
            aiosqlite.connect(str(self.settings.checkpoint_db_path))
        )
        self._checkpoint_conn = conn
        serde = JsonPlusSerializer(
            allowed_msgpack_modules=[
                ("app.graph.state", "PRGraphState"),
                ("app.api.schemas", "ChangedFile"),
                ("app.api.schemas", "ReviewIssue"),
            ]
        )
        self.checkpointer = AsyncSqliteSaver(conn, serde=serde)
        await self.checkpointer.setup()
        deps = GraphNodeDeps(
            llm=self.llm,
            sandbox=self.sandbox,
            repo=self.repo,
            event_bus=self.event_bus,
            toolbox=self.toolbox,
            cache=self.cache,
            llm_settings=self.llm_settings,
            cache_ttl_seconds=self.settings.cache_ttl_seconds,
            forbid_test_modification=self.settings.forbid_test_modification,
            auto_apply_on_approve=self.settings.auto_apply_on_approve,
            reviewer_max_concurrency=self.settings.reviewer_max_concurrency,
        )
        self.graph = build_pr_workflow(deps, checkpointer=self.checkpointer)
        self.run_manager = RunManager(
            graph=self.graph,
            repo=self.repo,
            event_bus=self.event_bus,
            toolbox=self.toolbox,
            log_archive_dir=self.settings.log_archive_dir,
            checkpoint_conn=self._checkpoint_conn,
            max_concurrent_runs=self.settings.max_concurrent_runs,
        )

    async def shutdown(self) -> None:
        if self.run_manager is not None:
            await self.run_manager.shutdown()
        await self.cache.close()
        await self._exit_stack.aclose()
        self._checkpoint_conn = None
        await self.db.close()

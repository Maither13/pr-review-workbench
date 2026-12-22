from __future__ import annotations

from contextlib import AsyncExitStack

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.config import Settings
from app.db.database import SQLiteDatabase
from app.db.repository import WorkbenchRepository
from app.graph.nodes import GraphNodeDeps
from app.graph.workflow import build_pr_workflow
from app.llm.client import LLMClient
from app.llm.settings_service import DynamicLLMClient, LLMSettingsService
from app.mcp_tools.git_server import SafeRepoToolBox
from app.sandbox.docker_runner import (
    DockerSandboxRunner,
    LocalTempSandboxRunner,
    MockSandboxRunner,
    SandboxRunner,
)
from app.services.cache import CacheBackend, InMemoryTTLCache, RedisCache
from app.services.event_bus import EventBus
from app.services.run_manager import RunManager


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
        self.event_bus = event_bus or EventBus()
        self.toolbox = toolbox or SafeRepoToolBox(self.settings.workspace_root)
        self.cache = cache or self._create_cache()
        self.llm_settings = LLMSettingsService(self.settings)
        if llm is not None:
            self.dynamic_llm: DynamicLLMClient | None = None
            self.llm: LLMClient = llm
        else:
            self.dynamic_llm = DynamicLLMClient(self.llm_settings.build_client())
            self.llm = self.dynamic_llm
        self.sandbox = sandbox or self._create_sandbox()

        self._exit_stack = AsyncExitStack()
        self.checkpointer = None
        self.graph = None
        self.run_manager: RunManager | None = None

    def _create_cache(self) -> CacheBackend:
        if self.settings.redis_url.strip():
            return RedisCache(self.settings.redis_url.strip())
        return InMemoryTTLCache()

    def _create_sandbox(self) -> SandboxRunner:
        if self.settings.sandbox_mode == "docker":
            return DockerSandboxRunner(
                image=self.settings.sandbox_image,
                archive_dir=self.settings.log_archive_dir,
                max_concurrency=self.settings.sandbox_max_concurrency,
                timeout_seconds=self.settings.sandbox_timeout_seconds,
                mem_limit=self.settings.sandbox_mem_limit,
                nano_cpus=self.settings.sandbox_nano_cpus,
                pids_limit=self.settings.sandbox_pids_limit,
                forbid_test_modification=self.settings.forbid_test_modification,
            )
        if self.settings.sandbox_mode == "local":
            return LocalTempSandboxRunner(
                archive_dir=self.settings.log_archive_dir,
                max_concurrency=self.settings.sandbox_max_concurrency,
                timeout_seconds=self.settings.sandbox_timeout_seconds,
                forbid_test_modification=self.settings.forbid_test_modification,
            )
        return MockSandboxRunner(
            archive_dir=self.settings.log_archive_dir,
            step_delay_seconds=self.settings.mock_step_delay_seconds,
        )

    async def startup(self) -> None:
        conn = await self._exit_stack.enter_async_context(
            aiosqlite.connect(str(self.settings.checkpoint_db_path))
        )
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
            max_concurrent_runs=self.settings.max_concurrent_runs,
        )

    async def shutdown(self) -> None:
        if self.run_manager is not None:
            await self.run_manager.shutdown()
        await self.cache.close()
        await self._exit_stack.aclose()

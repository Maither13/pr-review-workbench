from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from app.api.schemas import (
    SandboxModeType,
    SandboxPresetId,
    SandboxPresetInfo,
    SandboxSettingsResponse,
    SandboxSettingsUpdateRequest,
)
from app.config import Settings
from app.sandbox.docker_runner import (
    DockerSandboxRunner,
    LocalTempSandboxRunner,
    LogCallback,
    MockSandboxRunner,
    SandboxRunResult,
    SandboxRunner,
)

_IMAGE_REF_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,199}$")


@dataclass(frozen=True)
class _PresetDef:
    id: Literal["debian", "alpine", "ubuntu"]
    label: str
    base_image: str
    image_tag: str
    dockerfile: str
    description: str

    @property
    def build_cmd(self) -> str:
        return f"docker build -f {self.dockerfile} -t {self.image_tag} backend"


SANDBOX_PRESETS: tuple[_PresetDef, ...] = (
    _PresetDef(
        id="debian",
        label="Debian Slim",
        base_image="python:3.13-slim",
        image_tag="pr-workbench-sandbox:latest",
        dockerfile="backend/Dockerfile.sandbox",
        description="默认选项，兼容性最佳",
    ),
    _PresetDef(
        id="alpine",
        label="Alpine Linux",
        base_image="python:3.13-alpine",
        image_tag="pr-workbench-sandbox:alpine",
        dockerfile="backend/Dockerfile.sandbox.alpine",
        description="体积最小，启动最快",
    ),
    _PresetDef(
        id="ubuntu",
        label="Ubuntu 24.04",
        base_image="ubuntu:24.04",
        image_tag="pr-workbench-sandbox:ubuntu",
        dockerfile="backend/Dockerfile.sandbox.ubuntu",
        description="常见服务端发行版",
    ),
)

_PRESET_BY_ID = {p.id: p for p in SANDBOX_PRESETS}
_PRESET_BY_TAG = {p.image_tag: p for p in SANDBOX_PRESETS}


def validate_image_ref(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned or not _IMAGE_REF_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("镜像名称不合法，请使用标准 Docker 镜像标签（如 repo/name:tag）")
    return cleaned


@dataclass
class SandboxRuntimeConfig:
    mode: SandboxModeType
    preset: SandboxPresetId
    image: str
    custom_image: str
    auto_build_deps_image: bool = False
    source: Literal["env", "saved"] = "env"


@dataclass(frozen=True)
class DockerProbeResult:
    available: bool
    version: str | None
    error: str | None
    local_tags: frozenset[str]


class DynamicSandboxRunner:
    """Delegating SandboxRunner allowing atomic hot-swaps of mode and Linux image."""

    def __init__(self, initial: SandboxRunner) -> None:
        self._inner: SandboxRunner = initial

    def swap(self, runner: SandboxRunner) -> None:
        self._inner = runner

    async def run_pytest(
        self,
        *,
        repo_path: Path,
        proposed_patch: str,
        retry_count: int,
        on_log: LogCallback | None = None,
        test_command: str = "",
    ) -> SandboxRunResult:
        return await self._inner.run_pytest(
            repo_path=repo_path,
            proposed_patch=proposed_patch,
            retry_count=retry_count,
            on_log=on_log,
            test_command=test_command,
        )


def _default_docker_probe() -> DockerProbeResult:
    try:
        import docker  # type: ignore[import-untyped]
    except Exception:
        return DockerProbeResult(available=False, version=None, error="未安装 docker Python SDK", local_tags=frozenset())

    client = None
    try:
        client = docker.from_env(timeout=3)
        info = client.version()
        version = str(info.get("Version") or "") or None
        tags: set[str] = set()
        for img in client.images.list():
            for tag in img.tags or []:
                tags.add(tag)
        return DockerProbeResult(available=True, version=version, error=None, local_tags=frozenset(tags))
    except Exception as exc:
        msg = str(exc).lower()
        not_running = any(
            kw in msg
            for kw in (
                "pipe",
                "connection",
                "fetching server api version",
                "cannot find the file",
                "filenotfound",
                "refused",
            )
        )
        return DockerProbeResult(
            available=False,
            version=None,
            error=(
                "Docker 引擎未启动，平时用「本地副本」即可"
                if not_running
                else f"无法连接 Docker：{exc.__class__.__name__}"
            ),
            local_tags=frozenset(),
        )
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


class SandboxSettingsService:
    """Manages runtime sandbox mode and Docker Linux distro presets with persistence."""

    def __init__(
        self,
        settings: Settings,
        *,
        docker_probe: Callable[[], DockerProbeResult] | None = None,
    ) -> None:
        self._settings = settings
        self._docker_probe = docker_probe or _default_docker_probe
        self._file_path: Path = settings.database_path.parent / "sandbox_settings.json"
        self.config: SandboxRuntimeConfig = self._load_initial()

    def _infer_preset(self, image: str) -> tuple[SandboxPresetId, str]:
        if image in _PRESET_BY_TAG:
            return _PRESET_BY_TAG[image].id, ""
        return "custom", image

    def _load_initial(self) -> SandboxRuntimeConfig:
        preset, custom_image = self._infer_preset(self._settings.sandbox_image)
        base = SandboxRuntimeConfig(
            mode=self._settings.sandbox_mode,
            preset=preset,
            image=self._settings.sandbox_image,
            custom_image=custom_image,
            auto_build_deps_image=self._settings.sandbox_auto_build_deps_image,
            source="env",
        )
        if not self._file_path.exists():
            return base
        try:
            raw = json.loads(self._file_path.read_text(encoding="utf-8"))
            mode = raw.get("mode", base.mode)
            if mode not in {"mock", "local", "docker"}:
                return base
            preset_id = raw.get("preset", base.preset)
            custom = str(raw.get("custom_image", "")).strip()
            if preset_id in _PRESET_BY_ID:
                image = _PRESET_BY_ID[preset_id].image_tag
            elif preset_id == "custom" and custom:
                image = validate_image_ref(custom)
            else:
                return base
            return SandboxRuntimeConfig(
                mode=mode,
                preset=preset_id,
                image=image,
                custom_image=custom if preset_id == "custom" else "",
                auto_build_deps_image=bool(raw.get("auto_build_deps_image", base.auto_build_deps_image)),
                source="saved",
            )
        except Exception:
            return base

    def _persist(self, cfg: SandboxRuntimeConfig) -> None:
        self._file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "mode": cfg.mode,
                "preset": cfg.preset,
                "custom_image": cfg.custom_image,
                "image": cfg.image,
                "auto_build_deps_image": cfg.auto_build_deps_image,
            },
            ensure_ascii=False,
            indent=2,
        )
        fd, tmp_name = tempfile.mkstemp(prefix=".sandbox_settings_", suffix=".tmp", dir=str(self._file_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, self._file_path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def build_runner(self, cfg: SandboxRuntimeConfig | None = None) -> SandboxRunner:
        resolved = cfg or self.config
        if resolved.mode == "docker":
            return DockerSandboxRunner(
                image=resolved.image,
                archive_dir=self._settings.log_archive_dir,
                max_concurrency=self._settings.sandbox_max_concurrency,
                timeout_seconds=self._settings.sandbox_timeout_seconds,
                mem_limit=self._settings.sandbox_mem_limit,
                nano_cpus=self._settings.sandbox_nano_cpus,
                pids_limit=self._settings.sandbox_pids_limit,
                forbid_test_modification=self._settings.forbid_test_modification,
                auto_build_deps_image=resolved.auto_build_deps_image,
            )
        if resolved.mode == "local":
            return LocalTempSandboxRunner(
                archive_dir=self._settings.log_archive_dir,
                max_concurrency=self._settings.sandbox_max_concurrency,
                timeout_seconds=self._settings.sandbox_timeout_seconds,
                forbid_test_modification=self._settings.forbid_test_modification,
            )
        return MockSandboxRunner(
            archive_dir=self._settings.log_archive_dir,
            step_delay_seconds=self._settings.mock_step_delay_seconds,
        )

    def _build_response(self, probe: DockerProbeResult) -> SandboxSettingsResponse:
        presets = [
            SandboxPresetInfo(
                id=p.id,
                label=p.label,
                base_image=p.base_image,
                image_tag=p.image_tag,
                dockerfile=p.dockerfile,
                build_cmd=p.build_cmd,
                description=p.description,
                installed=p.image_tag in probe.local_tags,
            )
            for p in SANDBOX_PRESETS
        ]
        return SandboxSettingsResponse(
            mode=self.config.mode,
            preset=self.config.preset,
            image=self.config.image,
            custom_image=self.config.custom_image,
            auto_build_deps_image=self.config.auto_build_deps_image,
            docker_available=probe.available,
            docker_version=probe.version,
            docker_error=probe.error,
            presets=presets,
            source=self.config.source,
        )

    async def get_response(self) -> SandboxSettingsResponse:
        probe = await asyncio.to_thread(self._docker_probe)
        return self._build_response(probe)

    async def update(
        self,
        payload: SandboxSettingsUpdateRequest,
        runner_holder: DynamicSandboxRunner | None,
    ) -> SandboxSettingsResponse:
        if payload.preset in _PRESET_BY_ID:
            preset_def = _PRESET_BY_ID[payload.preset]
            target_image = preset_def.image_tag
            custom_image = ""
        else:
            custom_image = validate_image_ref(payload.custom_image)
            target_image = custom_image
            preset_def = None

        probe = await asyncio.to_thread(self._docker_probe)
        if payload.mode == "docker":
            if not probe.available:
                raise ValueError(probe.error or "Docker 引擎未启动，请先启动 Docker Desktop")
            if target_image not in probe.local_tags:
                hint = f"请先构建：{preset_def.build_cmd}" if preset_def else f"未在本地找到镜像 {target_image}"
                raise ValueError(f"本地尚未构建镜像 {target_image}。{hint}")

        new_cfg = SandboxRuntimeConfig(
            mode=payload.mode,
            preset=payload.preset,
            image=target_image,
            custom_image=custom_image,
            auto_build_deps_image=payload.auto_build_deps_image,
            source="saved",
        )
        self._persist(new_cfg)
        self.config = new_cfg
        if runner_holder is not None:
            runner_holder.swap(self.build_runner(new_cfg))
        return self._build_response(probe)

from __future__ import annotations

import ipaddress
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import httpx

from app.api.schemas import (
    LLMProviderType,
    LLMSettingsResponse,
    LLMSettingsUpdateRequest,
    LLMTestRequest,
    LLMTestResponse,
)
from app.config import Settings
from app.llm.dpapi import is_dpapi_supported, protect_secret, unprotect_secret
from app.llm.client import (
    CodeReviewResult,
    DiffPlanResult,
    LLMClient,
    MockLLMClient,
    OpenAICompatibleLLMClient,
    PatchProposalResult,
)


def mask_api_key(key: str) -> str:
    """Return a non-reversible masked preview of an API key."""
    cleaned = key.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:3]}****{cleaned[-4:]}"


_BLOCKED_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata.goog", "metadata"})


def validate_base_url(raw_url: str) -> str:
    """Allow only http/https endpoints with a non-empty host, blocking cloud metadata/link-local SSRF targets."""
    url = raw_url.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Base URL 必须是以 http:// 或 https:// 开头的合法地址")
    if any(ch.isspace() for ch in url):
        raise ValueError("Base URL 不能包含空格")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("Base URL 缺少合法主机名")
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValueError("禁止使用云元数据地址作为 Base URL")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_link_local or ip.is_unspecified or ip.is_multicast):
        raise ValueError("禁止使用链路本地或保留地址作为 Base URL")
    return url


def _origin_tuple(url: str) -> tuple[str, str, int]:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return (scheme, host, port)


def _same_origin(url_a: str, url_b: str) -> bool:
    return _origin_tuple(url_a) == _origin_tuple(url_b)


def _is_loopback_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


@dataclass
class LLMRuntimeConfig:
    provider: LLMProviderType
    base_url: str
    model: str
    api_key: str
    github_token: str = ""
    source: Literal["env", "saved"] = "env"


class DynamicLLMClient:
    """Delegating LLMClient enabling atomic runtime config hot-swaps without restarting the graph."""

    def __init__(self, initial: LLMClient) -> None:
        self._inner: LLMClient = initial

    def swap(self, client: LLMClient) -> None:
        self._inner = client

    async def plan_diff(
        self,
        *,
        pr_id: str,
        raw_diff: str,
        ast_contexts: list[str] | None = None,
    ) -> DiffPlanResult:
        return await self._inner.plan_diff(pr_id=pr_id, raw_diff=raw_diff, ast_contexts=ast_contexts)

    async def review_code(
        self,
        *,
        pr_id: str,
        changed_files,
        diff_chunks: list[str],
        ast_contexts: list[str] | None = None,
        tool_executor=None,
    ) -> CodeReviewResult:
        return await self._inner.review_code(
            pr_id=pr_id,
            changed_files=changed_files,
            diff_chunks=diff_chunks,
            ast_contexts=ast_contexts,
            tool_executor=tool_executor,
        )

    async def generate_patch(
        self,
        *,
        pr_id: str,
        review_issues,
        trimmed_logs: str,
        retry_count: int,
        ast_contexts: list[str] | None = None,
        previous_error: str | None = None,
        source_contexts: dict[str, str] | None = None,
        repair_history=None,
        tool_executor=None,
    ) -> PatchProposalResult:
        return await self._inner.generate_patch(
            pr_id=pr_id,
            review_issues=review_issues,
            trimmed_logs=trimmed_logs,
            retry_count=retry_count,
            ast_contexts=ast_contexts,
            previous_error=previous_error,
            source_contexts=source_contexts,
            repair_history=repair_history,
            tool_executor=tool_executor,
        )


class LLMSettingsService:
    """Manages runtime LLM provider configuration and atomic persistence under the data directory."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport
        # Store alongside workbench.db so pytest tmp_path fixtures remain completely isolated.
        self._file_path: Path = settings.database_path.parent / "llm_settings.json"
        self.config: LLMRuntimeConfig = self._load_initial()

    def _load_initial(self) -> LLMRuntimeConfig:
        base = LLMRuntimeConfig(
            provider=self._settings.llm_provider,
            base_url=self._settings.llm_base_url.rstrip("/"),
            model=self._settings.llm_model,
            api_key=self._settings.llm_api_key.strip(),
            github_token=self._settings.github_token.strip(),
            source="env",
        )
        if not self._file_path.exists():
            return base
        try:
            raw = json.loads(self._file_path.read_text(encoding="utf-8"))
            provider = raw.get("provider", base.provider)
            if provider not in {"mock", "openai_compatible"}:
                return base
            base_url = validate_base_url(str(raw.get("base_url") or base.base_url))
            model = str(raw.get("model") or base.model).strip() or base.model
            if "api_key_dpapi" in raw:
                api_key = unprotect_secret(str(raw.get("api_key_dpapi") or "")).strip()
            else:
                api_key = unprotect_secret(str(raw.get("api_key", base.api_key) or "")).strip()
            if "github_token_dpapi" in raw:
                github_token = unprotect_secret(str(raw.get("github_token_dpapi") or "")).strip()
            else:
                github_token = unprotect_secret(str(raw.get("github_token", base.github_token) or "")).strip()
            return LLMRuntimeConfig(
                provider=provider,
                base_url=base_url,
                model=model,
                api_key=api_key,
                github_token=github_token,
                source="saved",
            )
        except Exception:
            return base

    def _persist(self, cfg: LLMRuntimeConfig) -> None:
        self._file_path.parent.mkdir(parents=True, exist_ok=True)
        record: dict[str, str] = {
            "provider": cfg.provider,
            "base_url": cfg.base_url,
            "model": cfg.model,
        }
        if is_dpapi_supported():
            record["api_key_dpapi"] = protect_secret(cfg.api_key) if cfg.api_key else ""
            record["github_token_dpapi"] = protect_secret(cfg.github_token) if cfg.github_token else ""
        else:
            record["api_key"] = cfg.api_key
            record["github_token"] = cfg.github_token

        payload = json.dumps(record, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix=".llm_settings_", suffix=".tmp", dir=str(self._file_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            if os.name != "nt":
                os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self._file_path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def build_client(self, cfg: LLMRuntimeConfig | None = None) -> LLMClient:
        resolved = cfg or self.config
        if resolved.provider == "openai_compatible":
            return OpenAICompatibleLLMClient(
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                model=resolved.model,
                timeout_seconds=self._settings.llm_timeout_seconds,
                max_parse_retries=self._settings.llm_max_parse_retries,
                transport=self._transport,
            )
        return MockLLMClient(step_delay_seconds=self._settings.mock_step_delay_seconds)

    def to_response(self) -> LLMSettingsResponse:
        return LLMSettingsResponse(
            provider=self.config.provider,
            base_url=self.config.base_url,
            model=self.config.model,
            has_api_key=bool(self.config.api_key),
            api_key_masked=mask_api_key(self.config.api_key),
            has_github_token=bool(self.config.github_token),
            github_token_masked=mask_api_key(self.config.github_token),
            secrets_encrypted=is_dpapi_supported(),
            source=self.config.source,
        )

    def update(self, payload: LLMSettingsUpdateRequest, client_holder: DynamicLLMClient | None) -> LLMSettingsResponse:
        base_url = validate_base_url(payload.base_url)
        model = payload.model.strip()
        if not model:
            raise ValueError("请填写模型名称")

        if payload.clear_api_key:
            api_key = ""
        elif payload.api_key is not None and payload.api_key.strip():
            api_key = payload.api_key.strip()
        else:
            api_key = self.config.api_key

        if payload.clear_github_token:
            github_token = ""
        elif payload.github_token is not None and payload.github_token.strip():
            github_token = payload.github_token.strip()
        else:
            github_token = self.config.github_token

        if payload.provider == "openai_compatible" and not api_key and not _is_loopback_host(base_url):
            raise ValueError("使用真实模型时请填写 API Key（本地 Ollama/vLLM 等回环地址可留空）")

        new_cfg = LLMRuntimeConfig(
            provider=payload.provider,
            base_url=base_url,
            model=model,
            api_key=api_key,
            github_token=github_token,
            source="saved",
        )
        self._persist(new_cfg)
        self.config = new_cfg
        if client_holder is not None:
            client_holder.swap(self.build_client(new_cfg))
        return self.to_response()

    async def test_connection(self, payload: LLMTestRequest) -> LLMTestResponse:
        base_url = validate_base_url(payload.base_url)
        model = payload.model.strip()
        if not model:
            raise ValueError("请填写模型名称")

        provided_key = payload.api_key.strip() if payload.api_key is not None else ""
        if provided_key:
            api_key = provided_key
        elif self.config.api_key and _same_origin(base_url, self.config.base_url):
            api_key = self.config.api_key
        else:
            api_key = ""

        if not api_key and not _is_loopback_host(base_url):
            if self.config.api_key and not _same_origin(base_url, self.config.base_url):
                raise ValueError("更换 Base URL 测试连接时请填写新服务的 API Key（不会将已保存密钥发送到其他域名）")
            raise ValueError("请先填写 API Key")

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=12.0, transport=self._transport) as client:
                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": "ping"}],
                        "max_tokens": 1,
                        "temperature": 0,
                    },
                )
        except httpx.TimeoutException:
            return LLMTestResponse(ok=False, latency_ms=_elapsed_ms(started), model=model, message="连接超时，请检查网络或 Base URL")
        except httpx.RequestError as exc:
            return LLMTestResponse(ok=False, latency_ms=_elapsed_ms(started), model=model, message=f"无法连接到服务：{exc.__class__.__name__}")

        latency = _elapsed_ms(started)
        if resp.status_code == 200:
            return LLMTestResponse(ok=True, latency_ms=latency, model=model, message=f"连接成功（{latency} ms）")
        if resp.status_code in {401, 403}:
            return LLMTestResponse(ok=False, latency_ms=latency, model=model, message=f"鉴权失败（HTTP {resp.status_code}），请检查 API Key")
        if resp.status_code == 404:
            return LLMTestResponse(ok=False, latency_ms=latency, model=model, message="接口不存在（HTTP 404），请确认 Base URL 包含 /v1")
        return LLMTestResponse(ok=False, latency_ms=latency, model=model, message=f"请求失败（HTTP {resp.status_code}），请检查模型名与端点配置")


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)

from __future__ import annotations

import json
import time
from typing import Any, Protocol


class CacheBackend(Protocol):
    async def get_json(self, key: str) -> Any | None: ...

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def close(self) -> None: ...


class InMemoryTTLCache:
    """Zero-dependency async TTL cache for AST slices and PR diff hash deduplication."""

    def __init__(self, max_entries: int = 512) -> None:
        self._max_entries = max_entries
        self._store: dict[str, tuple[float, str]] = {}

    async def get_json(self, key: str) -> Any | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, payload = entry
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return json.loads(payload)

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        if len(self._store) >= self._max_entries:
            self._evict_expired_or_oldest()
        payload = json.dumps(value, ensure_ascii=False)
        self._store[key] = (time.monotonic() + ttl_seconds, payload)

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)

    async def close(self) -> None:
        self._store.clear()

    def _evict_expired_or_oldest(self) -> None:
        now = time.monotonic()
        expired = [k for k, (exp, _) in self._store.items() if exp <= now]
        for key in expired:
            self._store.pop(key, None)
        if len(self._store) >= self._max_entries and self._store:
            oldest_key = min(self._store.items(), key=lambda item: item[1][0])[0]
            self._store.pop(oldest_key, None)


class RedisCache:
    """Optional Redis-backed cache (activated when REDIS_URL is configured and redis package installed)."""

    def __init__(self, redis_url: str) -> None:
        import redis.asyncio as redis  # Lazy import so local dev never requires redis installed.

        self._client = redis.from_url(redis_url, decode_responses=True)

    async def get_json(self, key: str) -> Any | None:
        raw = await self._client.get(key)
        return json.loads(raw) if raw is not None else None

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        await self._client.set(key, json.dumps(value, ensure_ascii=False), ex=ttl_seconds)

    async def delete(self, key: str) -> None:
        await self._client.delete(key)

    async def close(self) -> None:
        await self._client.aclose()

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any, AsyncIterator

from app.api.schemas import SSEEventEnvelope, SSEEventType
from app.db.repository import utc_now_iso


class EventBus:
    """In-memory per-thread async pub/sub with history replay for SSE clients."""

    def __init__(self) -> None:
        self._history: dict[str, list[SSEEventEnvelope]] = defaultdict(list)
        self._subscribers: dict[str, set[asyncio.Queue[SSEEventEnvelope]]] = defaultdict(set)

    async def publish(self, thread_id: str, event: SSEEventType, data: dict[str, Any]) -> SSEEventEnvelope:
        envelope = SSEEventEnvelope(event=event, data=data, timestamp=utc_now_iso())
        self._history[thread_id].append(envelope)
        for queue in list(self._subscribers.get(thread_id, ())):
            await queue.put(envelope)
        return envelope

    def get_history(self, thread_id: str) -> list[SSEEventEnvelope]:
        return list(self._history.get(thread_id, ()))

    async def subscribe(self, thread_id: str, heartbeat_seconds: float = 15.0) -> AsyncIterator[str]:
        queue: asyncio.Queue[SSEEventEnvelope] = asyncio.Queue()
        self._subscribers[thread_id].add(queue)
        try:
            # Replay history first so newly connected clients reconstruct full UI state.
            history = list(self._history.get(thread_id, ()))
            already_finished = False
            for item in history:
                yield self._format_sse(item)
                if item.event == "run_finished":
                    already_finished = True

            if already_finished:
                return

            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield self._format_sse(item)
                if item.event == "run_finished":
                    return
        finally:
            self._subscribers[thread_id].discard(queue)

    @staticmethod
    def _format_sse(envelope: SSEEventEnvelope) -> str:
        payload = json.dumps(envelope.data, ensure_ascii=False)
        return f"event: {envelope.event}\ndata: {payload}\n\n"

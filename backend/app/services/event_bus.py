from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any, AsyncIterator

from app.api.schemas import SSEEventEnvelope, SSEEventType
from app.db.repository import utc_now_iso


class EventBus:
    """In-memory per-thread async pub/sub with bounded history replay for SSE clients."""

    def __init__(self, *, max_threads: int = 128, max_events_per_thread: int = 2000) -> None:
        self._max_threads = max_threads
        self._max_events_per_thread = max_events_per_thread
        self._history: dict[str, list[SSEEventEnvelope]] = defaultdict(list)
        self._subscribers: dict[str, set[asyncio.Queue[SSEEventEnvelope]]] = defaultdict(set)

    async def publish(self, thread_id: str, event: SSEEventType, data: dict[str, Any]) -> SSEEventEnvelope:
        envelope = SSEEventEnvelope(event=event, data=data, timestamp=utc_now_iso())
        if thread_id not in self._history and len(self._history) >= self._max_threads:
            self._evict_oldest_thread()
        events = self._history[thread_id]
        if len(events) >= self._max_events_per_thread:
            # Drop the oldest sandbox_log entry first so node_state/hitl events stay intact.
            drop_idx = next((idx for idx, item in enumerate(events) if item.event == "sandbox_log"), 0)
            events.pop(drop_idx)
        events.append(envelope)
        for queue in list(self._subscribers.get(thread_id, ())):
            await queue.put(envelope)
        return envelope

    def _evict_oldest_thread(self) -> None:
        for candidate in list(self._history.keys()):
            if not self._subscribers.get(candidate):
                self._history.pop(candidate, None)
                return
        oldest = next(iter(self._history), None)
        if oldest is not None:
            self._history.pop(oldest, None)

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

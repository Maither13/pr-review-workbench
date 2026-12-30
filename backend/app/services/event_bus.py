from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any, AsyncIterator

from app.api.schemas import SSEEventEnvelope, SSEEventType
from app.db.repository import WorkbenchRepository, utc_now_iso


class EventBus:
    """Per-thread async pub/sub with SQLite event persistence and Last-Event-ID replay."""

    def __init__(
        self,
        *,
        repo: WorkbenchRepository | None = None,
        max_threads: int = 128,
        max_events_per_thread: int = 2000,
    ) -> None:
        self._repo = repo
        self._max_threads = max_threads
        self._max_events_per_thread = max_events_per_thread
        self._seq_counter = 0
        self._history: dict[str, list[tuple[int, SSEEventEnvelope]]] = defaultdict(list)
        self._subscribers: dict[str, set[asyncio.Queue[tuple[int, SSEEventEnvelope]]]] = defaultdict(set)

    def bind_repository(self, repo: WorkbenchRepository) -> None:
        self._repo = repo

    async def publish(self, thread_id: str, event: SSEEventType, data: dict[str, Any]) -> SSEEventEnvelope:
        now = utc_now_iso()
        if self._repo is not None:
            seq, now = await self._repo.append_event(
                thread_id=thread_id,
                event=event,
                data=data,
                created_at=now,
            )
        else:
            self._seq_counter += 1
            seq = self._seq_counter

        envelope = SSEEventEnvelope(event=event, data=data, timestamp=now)
        if thread_id not in self._history and len(self._history) >= self._max_threads:
            self._evict_oldest_thread()
        events = self._history[thread_id]
        if len(events) >= self._max_events_per_thread:
            drop_idx = next((idx for idx, (_, item) in enumerate(events) if item.event == "sandbox_log"), 0)
            events.pop(drop_idx)
        events.append((seq, envelope))
        for queue in list(self._subscribers.get(thread_id, ())):
            await queue.put((seq, envelope))
        return envelope

    def _evict_oldest_thread(self) -> None:
        for candidate in list(self._history.keys()):
            if not self._subscribers.get(candidate):
                self._history.pop(candidate, None)
                return
        oldest = next(iter(self._history), None)
        if oldest is not None:
            self._history.pop(oldest, None)

    def clear_thread(self, thread_id: str) -> None:
        self._history.pop(thread_id, None)

    def get_history(self, thread_id: str) -> list[SSEEventEnvelope]:
        return [item for _, item in self._history.get(thread_id, ())]

    async def subscribe(
        self,
        thread_id: str,
        *,
        heartbeat_seconds: float = 15.0,
        last_event_id: int = 0,
    ) -> AsyncIterator[str]:
        queue: asyncio.Queue[tuple[int, SSEEventEnvelope]] = asyncio.Queue()
        self._subscribers[thread_id].add(queue)
        try:
            # Prefer persisted SQLite events so restarting the backend/desktop app preserves timelines & logs.
            if self._repo is not None:
                history = await self._repo.list_events(
                    thread_id,
                    after_seq=last_event_id,
                    limit=self._max_events_per_thread,
                )
            else:
                history = [
                    pair for pair in self._history.get(thread_id, ()) if pair[0] > last_event_id
                ]

            last_sent_seq = last_event_id
            already_finished = False
            for seq, item in history:
                yield self._format_sse(seq, item)
                last_sent_seq = max(last_sent_seq, seq)
                if item.event == "run_finished":
                    already_finished = True

            if already_finished:
                return

            while True:
                try:
                    seq, item = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if seq <= last_sent_seq:
                    continue
                last_sent_seq = seq
                yield self._format_sse(seq, item)
                if item.event == "run_finished":
                    return
        finally:
            self._subscribers[thread_id].discard(queue)

    @staticmethod
    def _format_sse(seq: int, envelope: SSEEventEnvelope) -> str:
        payload = json.dumps(envelope.data, ensure_ascii=False)
        return f"id: {seq}\nevent: {envelope.event}\ndata: {payload}\n\n"

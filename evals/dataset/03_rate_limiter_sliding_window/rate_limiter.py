from __future__ import annotations

from collections import defaultdict, deque


class SlidingWindowLimiter:
    """Allow at most max_requests within any window_seconds interval [now - window, now]."""

    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, client_id: str, now: float) -> bool:
        bucket = self._hits[client_id]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) > self.max_requests:
            return False
        bucket.append(now)
        return True

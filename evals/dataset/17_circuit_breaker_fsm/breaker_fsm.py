from __future__ import annotations


class CircuitBreaker:
    """Three-state circuit breaker: closed -> open -> half_open -> closed/open."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.state = "closed"
        self.failure_count = 0
        self.opened_at: float | None = None

    def allow_request(self, now: float) -> bool:
        if self.state == "open":
            if self.opened_at is not None and now - self.opened_at >= self.recovery_timeout:
                self.state = "half_open"
                return True
            return False
        return True

    def record_success(self) -> None:
        if self.state == "half_open":
            self.state = "closed"

    def record_failure(self, now: float) -> None:
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self.state = "open"
            self.opened_at = now

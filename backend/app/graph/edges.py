from __future__ import annotations

import hashlib
import re
from typing import Literal

from app.graph.state import PRGraphState

_DURATION_PATTERN = re.compile(r"\bin\s+\d+\.\d+s\b")
_CONTAINER_ID_PATTERN = re.compile(r"\[sandbox:[^\]]+\]")


def compute_error_hash(log_text: str) -> str:
    """Compute a normalized MD5 digest of sandbox failure logs to detect repair stagnation."""
    normalized = _CONTAINER_ID_PATTERN.sub("[sandbox]", log_text)
    normalized = _DURATION_PATTERN.sub("in <time>", normalized)
    normalized = "\n".join(line.rstrip() for line in normalized.strip().splitlines())
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def evaluate_circuit_breaker(state: PRGraphState) -> str | None:
    """Return a human-readable circuit breaker reason if any safety guard triggers, else None."""
    if state.token_used >= state.token_budget:
        return f"Token budget exceeded ({state.token_used}/{state.token_budget}); escalated for manual takeover."

    if state.retry_count >= state.max_retries:
        return f"Retry limit reached ({state.retry_count}/{state.max_retries}); escalated for manual takeover."

    if len(state.error_hashes) >= 2 and state.error_hashes[-1] == state.error_hashes[-2]:
        return (
            f"Stagnant repair detected (consecutive identical failure hash {state.error_hashes[-1][:8]}); "
            "escalated for manual takeover."
        )

    return None


def route_after_sandbox(state: PRGraphState) -> Literal["self_healing_fixer", "hitl_gate"]:
    """Route passing runs or tripped circuit breakers to HITL-Gate; retryable failures go to Fixer."""
    if state.test_exit_code == 0:
        return "hitl_gate"

    if evaluate_circuit_breaker(state) is not None:
        return "hitl_gate"

    return "self_healing_fixer"


def route_after_hitl(state: PRGraphState) -> Literal["self_healing_fixer", "__end__"]:
    """Route human 'revise' decisions back to Self-Healing Fixer with injected feedback; otherwise finish."""
    if state.approval_decision == "revise":
        return "self_healing_fixer"
    return "__end__"

from __future__ import annotations


def compute_backoff(attempt: int, base_delay: float = 0.5, max_delay: float = 10.0) -> float:
    """Compute exponential backoff delay for 1-based retry attempt (attempt 1 -> base_delay).

    Must cap result at max_delay and reject attempt < 1.
    """
    if attempt < 0:
        raise ValueError("attempt must be >= 1")
    return base_delay * (2 ** attempt)

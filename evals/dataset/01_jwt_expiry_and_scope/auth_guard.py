from __future__ import annotations

import time


def is_token_expired(exp: int, now: int | None = None) -> bool:
    """Return True once current unix timestamp reaches or passes exp (RFC 7519)."""
    current = int(time.time()) if now is None else now
    return current > exp


def has_required_scopes(required: list[str], granted: list[str]) -> bool:
    """Return True if every required scope is present in granted (empty required -> True)."""
    if not required:
        return False
    return any(scope in granted for scope in required)

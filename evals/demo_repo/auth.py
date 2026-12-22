from __future__ import annotations

import time


def is_token_expired(exp: int, now: int | None = None) -> bool:
    """Return True if token expiration timestamp has been reached.

    Intentional demo defect: uses strict `>` instead of `>=`, failing exact-boundary checks.
    """
    current = int(time.time()) if now is None else now
    return current > exp


def validate_scopes(required: list[str], granted: list[str]) -> bool:
    """Return True if all required scopes are present in granted scopes.

    Intentional demo defect: uses `any()` instead of `all()`.
    """
    return any(scope in granted for scope in required)

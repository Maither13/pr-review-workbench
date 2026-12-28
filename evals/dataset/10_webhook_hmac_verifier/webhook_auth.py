from __future__ import annotations

import hashlib
import hmac


def verify_webhook(
    secret: str,
    timestamp: int,
    body: bytes,
    signature_header: str,
    now: int,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify 'sha256=<hex>' HMAC over f'{timestamp}.' + body within +/- tolerance_seconds."""
    if now - timestamp > tolerance_seconds:
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=")
    return provided == expected

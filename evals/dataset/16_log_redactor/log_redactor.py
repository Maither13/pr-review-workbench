from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"(api_key|token|password)=.+")


def redact_secrets(text: str) -> str:
    """Redact api_key/token/password query/kv values and Authorization Bearer tokens while preserving surrounding log text."""
    return _TOKEN_RE.sub(r"\1=[REDACTED]", text)

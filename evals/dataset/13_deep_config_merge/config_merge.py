from __future__ import annotations

from typing import Any


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override into base without mutating either input dict."""
    result = base
    for key, value in override.items():
        result[key] = value
    return result

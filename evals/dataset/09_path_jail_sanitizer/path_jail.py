from __future__ import annotations

from pathlib import Path


def safe_resolve(base_dir: Path, rel_path: str) -> Path:
    """Resolve rel_path strictly inside base_dir; raise ValueError on escape or absolute paths."""
    base = base_dir.resolve()
    candidate = (base / rel_path).resolve()
    if not str(candidate).startswith(str(base)):
        raise ValueError(f"Path escapes base_dir: {rel_path}")
    return candidate

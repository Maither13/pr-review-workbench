from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LogTrimResult:
    trimmed_text: str
    original_length: int
    was_trimmed: bool
    archive_path: str | None


def trim_and_archive_log(
    raw_log: str,
    *,
    archive_dir: Path,
    exec_id: str,
    max_chars: int = 4000,
    head_chars: int = 1000,
    tail_chars: int = 3000,
) -> LogTrimResult:
    """Keep head + tail slices when logs exceed max_chars and archive the full log to disk."""
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_file = archive_dir / f"{exec_id}.log"
    archive_file.write_text(raw_log, encoding="utf-8")

    total = len(raw_log)
    if total <= max_chars:
        return LogTrimResult(
            trimmed_text=raw_log,
            original_length=total,
            was_trimmed=False,
            archive_path=str(archive_file),
        )

    omitted = total - head_chars - tail_chars
    marker = f"\n... [TRUNCATED {omitted} chars; full log archived at {archive_file.name}] ...\n"
    trimmed = f"{raw_log[:head_chars]}{marker}{raw_log[-tail_chars:]}"
    return LogTrimResult(
        trimmed_text=trimmed,
        original_length=total,
        was_trimmed=True,
        archive_path=str(archive_file),
    )

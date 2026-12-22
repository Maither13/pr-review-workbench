from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.api.schemas import ChangedFile, RiskLevel

_FILE_HEADER_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$")
_HUNK_HEADER_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")

HIGH_RISK_PATTERNS = (
    "auth",
    "jwt",
    "token",
    "perm",
    "security",
    "secret",
    "crypto",
    "sql",
    "exec",
    "subprocess",
    "sandbox",
    "middleware",
)
MEDIUM_RISK_PATTERNS = (
    "api",
    "router",
    "service",
    "db",
    "repo",
    "cache",
    "workflow",
    "state",
)


@dataclass(frozen=True)
class ParsedFileDiff:
    path: str
    additions: int
    deletions: int
    changed_lines: tuple[int, ...] = field(default_factory=tuple)
    hunks_text: str = ""
    risk: RiskLevel = "low"


@dataclass(frozen=True)
class ParsedPRDiff:
    diff_hash: str
    files: list[ParsedFileDiff]
    chunks: list[str]

    def to_changed_files(self, summaries: dict[str, str] | None = None) -> list[ChangedFile]:
        summary_map = summaries or {}
        return [
            ChangedFile(
                path=item.path,
                risk=item.risk,
                additions=item.additions,
                deletions=item.deletions,
                summary=summary_map.get(
                    item.path,
                    f"变更行 {len(item.changed_lines)} 处（+{item.additions} / -{item.deletions}）",
                ),
            )
            for item in self.files
        ]


def compute_diff_hash(raw_diff: str) -> str:
    """Stable SHA-256 hash of PR diff content for deduplication and caching."""
    normalized = "\n".join(line.rstrip() for line in raw_diff.strip().splitlines())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def classify_file_risk(file_path: str, content_sample: str = "") -> RiskLevel:
    lower_path = file_path.lower()
    lower_sample = content_sample.lower()

    if Path(lower_path).name.startswith("test_") or "/tests/" in f"/{lower_path}":
        return "low"

    if any(k in lower_path for k in HIGH_RISK_PATTERNS) or any(
        token in lower_sample for token in ("subprocess.", "eval(", "exec(", "token", "password", "is_token_expired")
    ):
        return "high"

    if any(k in lower_path for k in MEDIUM_RISK_PATTERNS):
        return "medium"

    return "low"


def parse_unified_diff(raw_diff: str, max_chunk_chars: int = 2400) -> ParsedPRDiff:
    """Parse git unified diff (or snapshot fallback) into structured per-file hunks and chunks."""
    diff_hash = compute_diff_hash(raw_diff)
    if not raw_diff.strip():
        return ParsedPRDiff(diff_hash=diff_hash, files=[], chunks=[])

    current_path: str | None = None
    current_lines: list[str] = []
    additions = 0
    deletions = 0
    changed_line_nums: list[int] = []
    new_line_cursor = 0
    parsed_files: list[ParsedFileDiff] = []

    def _flush() -> None:
        nonlocal current_path, current_lines, additions, deletions, changed_line_nums
        if current_path is None:
            return
        body = "\n".join(current_lines)
        parsed_files.append(
            ParsedFileDiff(
                path=current_path,
                additions=additions,
                deletions=deletions,
                changed_lines=tuple(changed_line_nums),
                hunks_text=body,
                risk=classify_file_risk(current_path, body),
            )
        )
        current_path = None
        current_lines = []
        additions = 0
        deletions = 0
        changed_line_nums = []

    for line in raw_diff.splitlines():
        if line.startswith("diff --git "):
            _flush()
            continue

        if line.startswith("--- "):
            if current_path is not None and current_lines:
                _flush()
            current_lines.append(line)
            continue

        header_match = _FILE_HEADER_RE.match(line)
        if header_match:
            candidate = header_match.group(1).strip()
            if candidate != "/dev/null":
                current_path = candidate.replace("\\", "/")
            current_lines.append(line)
            continue

        hunk_match = _HUNK_HEADER_RE.match(line)
        if hunk_match:
            new_line_cursor = int(hunk_match.group(1))
            current_lines.append(line)
            continue

        if current_path is None:
            continue

        current_lines.append(line)
        if line.startswith("+") and not line.startswith("+++"):
            additions += 1
            if new_line_cursor > 0:
                changed_line_nums.append(new_line_cursor)
                new_line_cursor += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1
        else:
            if new_line_cursor > 0:
                new_line_cursor += 1

    _flush()

    chunks: list[str] = []
    for item in parsed_files:
        text = item.hunks_text or f"File: {item.path}"
        if len(text) <= max_chunk_chars:
            chunks.append(text)
        else:
            for idx in range(0, len(text), max_chunk_chars):
                chunks.append(text[idx : idx + max_chunk_chars])

    return ParsedPRDiff(diff_hash=diff_hash, files=parsed_files, chunks=chunks)

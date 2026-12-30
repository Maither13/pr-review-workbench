from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.api.schemas import ChangedFile, RiskLevel

_FILE_HEADER_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$")
_HUNK_HEADER_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")

_HIGH_RISK_PATH_RE = re.compile(
    r"(?:^|[/._-])(auth|jwt|perm|permission|security|secret|crypto|sql|sandbox|middleware)(?:$|[/._-])",
    re.IGNORECASE,
)
_MEDIUM_RISK_PATH_RE = re.compile(
    r"(?:^|[/._-])(api|router|service|db|repo|cache|workflow|state)(?:$|[/._-])",
    re.IGNORECASE,
)
_HIGH_RISK_CONTENT_RE = re.compile(
    r"\b("
    r"eval|exec|subprocess\.\w+|os\.system|pickle\.loads|yaml\.load|"
    r"jwt\.\w+|hmac\.\w+|is_token_expired|password_hash|verify_password|"
    r"check_password|verify\s*=\s*False|shell\s*=\s*True"
    r")\b",
    re.IGNORECASE,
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


def _extract_added_lines(content_sample: str) -> str:
    lines = content_sample.splitlines()
    added = [line[1:] for line in lines if line.startswith("+") and not line.startswith("+++")]
    if added:
        return "\n".join(added)
    # Support direct callers passing raw code snippets without unified diff `+` prefixes.
    has_diff_markers = any(line.startswith(("@@ ", "--- ", "+++ ")) for line in lines)
    return "" if has_diff_markers else content_sample


def classify_file_risk(file_path: str, content_sample: str = "") -> RiskLevel:
    lower_path = file_path.replace("\\", "/").lower()

    if Path(lower_path).name.startswith("test_") or "/tests/" in f"/{lower_path}" or lower_path.endswith("_test.py"):
        return "low"

    added_code = _extract_added_lines(content_sample)
    if _HIGH_RISK_PATH_RE.search(lower_path) or (added_code and _HIGH_RISK_CONTENT_RE.search(added_code)):
        return "high"

    if _MEDIUM_RISK_PATH_RE.search(lower_path):
        return "medium"

    return "low"


def _split_file_diff_by_hunks(hunks_text: str, max_chunk_chars: int) -> list[str]:
    """Chunk a single file diff along @@ hunk boundaries without splitting mid-hunk whenever possible."""
    if len(hunks_text) <= max_chunk_chars:
        return [hunks_text]

    lines = hunks_text.splitlines()
    header_lines: list[str] = []
    hunks: list[list[str]] = []
    current_hunk: list[str] | None = None

    for line in lines:
        if _HUNK_HEADER_RE.match(line):
            current_hunk = [line]
            hunks.append(current_hunk)
        elif current_hunk is None:
            header_lines.append(line)
        else:
            current_hunk.append(line)

    if not hunks:
        return _split_by_lines(hunks_text, "", max_chunk_chars)

    header_prefix = ("\n".join(header_lines) + "\n") if header_lines else ""
    chunks: list[str] = []
    acc_hunks: list[str] = []
    acc_len = len(header_prefix)

    for hunk_lines in hunks:
        hunk_str = "\n".join(hunk_lines)
        if len(header_prefix) + len(hunk_str) > max_chunk_chars:
            if acc_hunks:
                chunks.append(header_prefix + "\n".join(acc_hunks))
                acc_hunks = []
                acc_len = len(header_prefix)
            chunks.extend(_split_by_lines(hunk_str, header_prefix, max_chunk_chars))
            continue

        added_len = len(hunk_str) + (1 if acc_hunks else 0)
        if acc_hunks and acc_len + added_len > max_chunk_chars:
            chunks.append(header_prefix + "\n".join(acc_hunks))
            acc_hunks = [hunk_str]
            acc_len = len(header_prefix) + len(hunk_str)
        else:
            acc_hunks.append(hunk_str)
            acc_len += added_len

    if acc_hunks:
        chunks.append(header_prefix + "\n".join(acc_hunks))

    return chunks


def _split_by_lines(body: str, prefix: str, max_chunk_chars: int) -> list[str]:
    budget = max(200, max_chunk_chars - len(prefix))
    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0
    for line in body.splitlines():
        line_len = len(line) + 1
        if buf and buf_len + line_len > budget:
            chunks.append(prefix + "\n".join(buf))
            buf = [line]
            buf_len = line_len
        else:
            buf.append(line)
            buf_len += line_len
    if buf:
        chunks.append(prefix + "\n".join(buf))
    return chunks


def parse_unified_diff(raw_diff: str, max_chunk_chars: int = 2400) -> ParsedPRDiff:
    """Parse git unified diff (or snapshot fallback) into structured per-file hunks and hunk-aligned chunks."""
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
        chunks.extend(_split_file_diff_by_hunks(text, max_chunk_chars))

    return ParsedPRDiff(diff_hash=diff_hash, files=parsed_files, chunks=chunks)

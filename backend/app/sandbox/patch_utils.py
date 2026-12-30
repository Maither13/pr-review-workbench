from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

_HUNK_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")


class PatchValidationError(ValueError):
    """Raised when a proposed unified diff violates security or policy guardrails."""


class PatchApplyError(RuntimeError):
    """Raised when a valid unified diff cannot be cleanly applied to target files."""


@dataclass
class _Hunk:
    old_start: int
    lines: list[str]


@dataclass
class _FilePatch:
    rel_path: str
    hunks: list[_Hunk]


def _normalize_diff_path(raw: str) -> str:
    cleaned = raw.strip().split("\t", 1)[0].strip()
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return cleaned.replace("\\", "/")


_TEST_CONFIG_FILES = frozenset(
    {
        "pyproject.toml",
        "pytest.ini",
        "setup.cfg",
        "tox.ini",
        "sitecustomize.py",
        "usercustomize.py",
        ".coveragerc",
        "setup.py",
    }
)


def _is_test_file(rel_path: str) -> bool:
    p = Path(rel_path)
    parts = {part.lower() for part in p.parts}
    name = p.name.lower()
    return (
        "tests" in parts
        or "test" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
        or name in _TEST_CONFIG_FILES
        or name.endswith(".pth")
    )


def _validate_rel_path(rel_path: str, *, forbid_test_modification: bool) -> None:
    if not rel_path or rel_path == "/dev/null":
        raise PatchValidationError("Patch references an empty or /dev/null target path.")
    if rel_path.startswith("/") or re.match(r"^[A-Za-z]:", rel_path):
        raise PatchValidationError(f"Absolute path forbidden in patch: {rel_path}")
    parts = Path(rel_path).parts
    if ".." in parts:
        raise PatchValidationError(f"Path traversal forbidden in patch: {rel_path}")
    if forbid_test_modification and _is_test_file(rel_path):
        raise PatchValidationError(
            f"Modifying test file is forbidden to prevent test tampering: {rel_path}"
        )


def _parse_file_patches(patch_diff: str) -> tuple[list[_FilePatch], list[str]]:
    file_patches: list[_FilePatch] = []
    referenced_paths: list[str] = []
    current_file: _FilePatch | None = None
    current_hunk: _Hunk | None = None

    for line in patch_diff.splitlines():
        if line.startswith("diff --git "):
            current_hunk = None
            parts = line.split()
            if len(parts) >= 4:
                referenced_paths.append(_normalize_diff_path(parts[2]))
                referenced_paths.append(_normalize_diff_path(parts[3]))
            continue
        if line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            current_hunk = None
            raw_path = line.split(" ", 2)[2]
            referenced_paths.append(_normalize_diff_path(raw_path))
            continue
        if line.startswith("--- "):
            current_hunk = None
            src_path = _normalize_diff_path(line[4:])
            if src_path and src_path != "/dev/null":
                referenced_paths.append(src_path)
            continue
        if line.startswith("+++ "):
            rel_path = _normalize_diff_path(line[4:])
            referenced_paths.append(rel_path)
            current_file = _FilePatch(rel_path=rel_path, hunks=[])
            file_patches.append(current_file)
            current_hunk = None
            continue

        hunk_match = _HUNK_RE.match(line)
        if hunk_match:
            if current_file is None:
                raise PatchValidationError("Encountered diff hunk before file header (+++).")
            current_hunk = _Hunk(old_start=int(hunk_match.group(1)), lines=[])
            current_file.hunks.append(current_hunk)
            continue

        if current_hunk is not None:
            if line.startswith((" ", "+", "-")):
                current_hunk.lines.append(line)
            elif line.startswith("\\ No newline"):
                continue

    return file_patches, referenced_paths


def validate_unified_patch(
    patch_diff: str,
    *,
    forbid_test_modification: bool = True,
    max_patch_bytes: int = 65536,
) -> list[str]:
    """Validate unified diff syntax, path safety, and anti-test-tampering guardrails."""
    if not patch_diff or not patch_diff.strip():
        raise PatchValidationError("Proposed patch is empty.")
    if len(patch_diff.encode("utf-8")) > max_patch_bytes:
        raise PatchValidationError(f"Proposed patch exceeds size limit ({max_patch_bytes} bytes).")

    patches, referenced_paths = _parse_file_patches(patch_diff)
    for ref_path in referenced_paths:
        _validate_rel_path(ref_path, forbid_test_modification=forbid_test_modification)

    if not patches:
        raise PatchValidationError("Patch contains no valid +++ file headers.")

    touched_files: list[str] = []
    for file_patch in patches:
        _validate_rel_path(file_patch.rel_path, forbid_test_modification=forbid_test_modification)
        if not file_patch.hunks:
            raise PatchValidationError(f"Patch for {file_patch.rel_path} contains no hunks.")
        has_change = any(
            any(line.startswith(("+", "-")) for line in hunk.lines) for hunk in file_patch.hunks
        )
        if not has_change:
            raise PatchValidationError(f"Patch for {file_patch.rel_path} has no +/- edits.")
        touched_files.append(file_patch.rel_path)

    return touched_files


def _apply_hunks_to_lines(original_lines: list[str], hunks: list[_Hunk], rel_path: str) -> list[str]:
    result = list(original_lines)
    line_offset = 0

    for hunk in hunks:
        expected_old = [line[1:] for line in hunk.lines if line.startswith((" ", "-"))]
        replacement_new = [line[1:] for line in hunk.lines if line.startswith((" ", "+"))]

        preferred_idx = max(0, hunk.old_start - 1 + line_offset)
        match_idx = _find_subsequence(result, expected_old, preferred_idx)
        if match_idx is None:
            raise PatchApplyError(
                f"Hunk mismatch while applying patch to {rel_path} around line {hunk.old_start}."
            )

        result[match_idx : match_idx + len(expected_old)] = replacement_new
        line_offset += len(replacement_new) - len(expected_old)

    return result


def _find_subsequence(lines: list[str], pattern: list[str], preferred_idx: int) -> int | None:
    if not pattern:
        return min(preferred_idx, len(lines))

    span = len(pattern)
    if preferred_idx + span <= len(lines) and lines[preferred_idx : preferred_idx + span] == pattern:
        return preferred_idx

    # Search nearby offsets first to tolerate slight LLM line-number drift.
    max_radius = len(lines)
    for delta in range(1, max_radius + 1):
        for candidate in (preferred_idx - delta, preferred_idx + delta):
            if 0 <= candidate and candidate + span <= len(lines):
                if lines[candidate : candidate + span] == pattern:
                    return candidate
    return None


def apply_unified_patch_to_dir(
    repo_dir: Path,
    patch_diff: str,
    *,
    forbid_test_modification: bool = True,
) -> list[str]:
    """Validate and apply a unified diff directly onto files inside repo_dir."""
    touched = validate_unified_patch(
        patch_diff,
        forbid_test_modification=forbid_test_modification,
    )
    resolved_root = repo_dir.resolve()
    patches, _ = _parse_file_patches(patch_diff)

    for file_patch in patches:
        target = (resolved_root / file_patch.rel_path).resolve()
        if not target.is_relative_to(resolved_root):
            raise PatchValidationError(f"Resolved patch target escapes root: {file_patch.rel_path}")
        if not target.is_file():
            raise PatchApplyError(f"Patch target file does not exist: {file_patch.rel_path}")

        original_text = target.read_text(encoding="utf-8")
        trailing_newline = original_text.endswith("\n")
        original_lines = original_text.splitlines()
        updated_lines = _apply_hunks_to_lines(original_lines, file_patch.hunks, file_patch.rel_path)
        updated_text = "\n".join(updated_lines) + ("\n" if trailing_newline else "")
        target.write_text(updated_text, encoding="utf-8")

    return touched


def _replace_block(content: str, search: str, replace: str, rel_path: str) -> str:
    """Replace an exact (or trailing-whitespace-normalized) search block unambiguously."""
    norm_search = search.replace("\r\n", "\n")
    norm_replace = replace.replace("\r\n", "\n")
    if not norm_search.strip():
        raise PatchApplyError(f"Empty search block for {rel_path}.")
    if norm_search == norm_replace:
        raise PatchApplyError(f"Search and replace blocks are identical for {rel_path}.")

    count = content.count(norm_search)
    if count == 1:
        return content.replace(norm_search, norm_replace, 1)
    if count > 1:
        raise PatchApplyError(
            f"Search block matched {count} locations in {rel_path}; provide more surrounding context lines."
        )

    # Line-based fallback tolerating trailing whitespace drift.
    orig_lines = content.splitlines()
    search_lines = norm_search.splitlines()
    replace_lines = norm_replace.splitlines()
    span = len(search_lines)
    if span == 0:
        raise PatchApplyError(f"Empty search block for {rel_path}.")

    trimmed_search = [ln.rstrip() for ln in search_lines]
    matches: list[int] = []
    for idx in range(0, len(orig_lines) - span + 1):
        window = [ln.rstrip() for ln in orig_lines[idx : idx + span]]
        if window == trimmed_search:
            matches.append(idx)

    if len(matches) == 1:
        pos = matches[0]
        next_lines = orig_lines[:pos] + replace_lines + orig_lines[pos + span :]
        trailing = "\n" if content.endswith("\n") else ""
        return "\n".join(next_lines) + trailing
    if len(matches) > 1:
        raise PatchApplyError(
            f"Search block matched {len(matches)} locations in {rel_path}; provide more surrounding context lines."
        )

    preview = norm_search.splitlines()[0][:80] if norm_search.splitlines() else ""
    raise PatchApplyError(f"Search block not found in {rel_path} (starts with: {preview!r}).")


def build_unified_diff_from_edits(
    repo_dir: Path,
    edits: list[Mapping[str, str]],
    *,
    forbid_test_modification: bool = True,
) -> str:
    """Compile structured search/replace edit blocks into a validated standard unified diff."""
    if not edits:
        raise PatchValidationError("Structured edits list is empty.")

    resolved_root = repo_dir.resolve()
    file_states: dict[str, tuple[str, str]] = {}
    file_order: list[str] = []

    for edit in edits:
        rel_path = _normalize_diff_path(str(edit.get("file_path") or edit.get("path") or ""))
        _validate_rel_path(rel_path, forbid_test_modification=forbid_test_modification)

        target = (resolved_root / rel_path).resolve()
        if not target.is_relative_to(resolved_root):
            raise PatchValidationError(f"Resolved edit target escapes root: {rel_path}")
        if not target.is_file():
            raise PatchApplyError(f"Edit target file does not exist: {rel_path}")

        if rel_path not in file_states:
            original = target.read_text(encoding="utf-8").replace("\r\n", "\n")
            file_states[rel_path] = (original, original)
            file_order.append(rel_path)

        orig_text, cur_text = file_states[rel_path]
        updated = _replace_block(
            cur_text,
            str(edit.get("search", "")),
            str(edit.get("replace", "")),
            rel_path,
        )
        file_states[rel_path] = (orig_text, updated)

    diff_sections: list[str] = []
    for rel_path in file_order:
        orig_text, updated_text = file_states[rel_path]
        if orig_text == updated_text:
            continue
        diff_lines = list(
            difflib.unified_diff(
                orig_text.splitlines(),
                updated_text.splitlines(),
                fromfile=f"a/{rel_path}",
                tofile=f"b/{rel_path}",
                lineterm="",
                n=3,
            )
        )
        if diff_lines:
            diff_sections.append("\n".join(diff_lines))

    unified = "\n".join(diff_sections) + ("\n" if diff_sections else "")
    validate_unified_patch(unified, forbid_test_modification=forbid_test_modification)
    return unified

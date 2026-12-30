"""Persistent multi-root authorized workspace manager for desktop & web modes."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from app.api.schemas import DemoResetResponse, WorkspaceEntry, WorkspaceListResponse
from app.config import Settings
from app.mcp_tools.git_server import SafeRepoToolBox

_CANONICAL_DEMO_FILES: dict[str, str] = {
    "auth.py": '''from __future__ import annotations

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
''',
    "test_auth.py": '''from auth import is_token_expired, validate_scopes


def test_token_valid_before_expiry():
    assert is_token_expired(exp=1700000100, now=1700000000) is False


def test_token_expired_at_exact_boundary():
    assert is_token_expired(exp=1700000000, now=1700000000) is True


def test_validate_scopes_requires_all():
    assert validate_scopes(["read", "write"], ["read"]) is False
    assert validate_scopes(["read", "write"], ["read", "write", "admin"]) is True
''',
}


def reset_demo_repo(workspace_root: Path) -> DemoResetResponse:
    """Restore evals/demo_repo to its clean defective baseline so demos can be replayed cleanly."""
    target_dir = (workspace_root.resolve() / "evals" / "demo_repo").resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    template_candidates: list[Path] = []
    env_tpl = os.environ.get("PRWB_DEMO_TEMPLATE_DIR", "").strip()
    if env_tpl:
        template_candidates.append(Path(env_tpl).resolve())
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        template_candidates.append((Path(meipass) / "evals" / "demo_repo").resolve())

    restored: list[str] = []
    copied_from_template = False
    for tpl in template_candidates:
        if tpl.is_dir() and tpl != target_dir:
            for item in sorted(tpl.rglob("*")):
                if item.is_file() and not ({"__pycache__", ".pytest_cache"} & set(item.parts)):
                    rel = item.relative_to(tpl)
                    dest = target_dir / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dest)
                    restored.append(rel.as_posix())
            copied_from_template = True
            break

    if not copied_from_template:
        for rel_name, content in _CANONICAL_DEMO_FILES.items():
            dest = target_dir / rel_name
            dest.write_text(content, encoding="utf-8")
            restored.append(rel_name)

    return DemoResetResponse(
        repo_path="evals/demo_repo",
        restored_files=restored,
        message=f"已将演示仓库 evals/demo_repo 还原为初始基线（{len(restored)} 个文件）",
    )


class WorkspaceSettingsService:
    """Manages authorized local repository roots beyond the default workspace_root."""

    def __init__(self, settings: Settings, toolbox: SafeRepoToolBox) -> None:
        self._settings = settings
        self._toolbox = toolbox
        self._file_path: Path = settings.database_path.parent / "workspaces.json"
        self._extra_roots: list[Path] = self._load_initial()
        self._sync_toolbox()

    def _load_initial(self) -> list[Path]:
        if not self._file_path.exists():
            return []
        try:
            raw = json.loads(self._file_path.read_text(encoding="utf-8"))
            paths: list[Path] = []
            default_root = self._settings.workspace_root.resolve()
            for item in raw.get("roots", []):
                p = Path(str(item)).expanduser().resolve()
                if p.is_dir() and p != default_root and p not in paths:
                    paths.append(p)
            return paths
        except Exception:
            return []

    def _persist(self) -> None:
        self._file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"roots": [str(p) for p in self._extra_roots]}, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix=".workspaces_", suffix=".tmp", dir=str(self._file_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, self._file_path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def _sync_toolbox(self) -> None:
        self._toolbox.set_extra_allowed_roots(self._extra_roots)

    def list_workspaces(self) -> WorkspaceListResponse:
        default_root = self._settings.workspace_root.resolve()
        entries: list[WorkspaceEntry] = [
            WorkspaceEntry(
                path=str(default_root),
                label=default_root.name or str(default_root),
                is_default=True,
                is_git=(default_root / ".git").exists(),
                exists=default_root.is_dir(),
            )
        ]
        for root in self._extra_roots:
            entries.append(
                WorkspaceEntry(
                    path=str(root),
                    label=root.name or str(root),
                    is_default=False,
                    is_git=(root / ".git").exists(),
                    exists=root.is_dir(),
                )
            )
        return WorkspaceListResponse(default_root=str(default_root), workspaces=entries)

    def add_workspace(self, raw_path: str) -> WorkspaceListResponse:
        cleaned = raw_path.strip()
        if not cleaned:
            raise ValueError("工作区路径不能为空")
        candidate = Path(cleaned).expanduser().resolve()
        if not candidate.exists() or not candidate.is_dir():
            raise FileNotFoundError(f"目录不存在：{cleaned}")

        default_root = self._settings.workspace_root.resolve()
        if candidate != default_root and candidate not in self._extra_roots:
            self._extra_roots.append(candidate)
            self._persist()
            self._sync_toolbox()
        return self.list_workspaces()

    def remove_workspace(self, raw_path: str) -> WorkspaceListResponse:
        cleaned = raw_path.strip()
        if not cleaned:
            raise ValueError("工作区路径不能为空")
        target = Path(cleaned).expanduser().resolve()
        if target == self._settings.workspace_root.resolve():
            raise ValueError("默认工作区根目录不能移除")

        next_roots = [p for p in self._extra_roots if p != target]
        if len(next_roots) != len(self._extra_roots):
            self._extra_roots = next_roots
            self._persist()
            self._sync_toolbox()
        return self.list_workspaces()

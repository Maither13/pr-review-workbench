from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path
from typing import Any

ALLOWED_GIT_SUBCOMMANDS = frozenset({"diff", "status", "log", "show"})
FORBIDDEN_GIT_ARG_PREFIXES = (
    "-c",
    "-C",
    "--config",
    "--bare",
    "--no-index",
    "--upload-pack",
    "--receive-pack",
    "--exec",
    "--ext-diff",
    "--textconv",
    "--output",
    "--git-dir",
    "--work-tree",
    "--git-common-dir",
    "--namespace",
    "--super-prefix",
)
SHELL_META_CHARS = frozenset({";", "|", "&", "`", "$", ">", "<", "\n", "\r"})
_ABS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


class PathTraversalError(ValueError):
    """Raised when a requested path escapes the configured repository whitelist."""


class CommandWhitelistError(ValueError):
    """Raised when a Git command or argument violates the read-only command whitelist."""


class SafeRepoToolBox:
    """Zero-trust read-only repository toolkit enforcing multi-root path and Git command whitelists."""

    def __init__(self, base_dir: Path, extra_allowed_roots: list[Path] | None = None) -> None:
        self.base_dir = base_dir.resolve()
        self._extra_roots: list[Path] = []
        if extra_allowed_roots:
            self.set_extra_allowed_roots(extra_allowed_roots)

    @property
    def allowed_roots(self) -> list[Path]:
        return [self.base_dir, *self._extra_roots]

    def set_extra_allowed_roots(self, roots: list[Path]) -> None:
        normalized: list[Path] = []
        for root in roots:
            resolved = root.resolve()
            if resolved != self.base_dir and resolved not in normalized:
                normalized.append(resolved)
        self._extra_roots = normalized

    def resolve_safe_path(self, rel_path: str, *, allow_authorized_absolute: bool = True) -> Path:
        if not rel_path or not rel_path.strip():
            raise PathTraversalError("Empty path is not allowed.")

        raw = Path(rel_path)
        if raw.is_absolute():
            if allow_authorized_absolute:
                candidate = raw.resolve()
                if any(candidate.is_relative_to(root) for root in self.allowed_roots):
                    return candidate
            raise PathTraversalError(f"Absolute path rejected: {rel_path}")

        candidate = (self.base_dir / raw).resolve()
        if not candidate.is_relative_to(self.base_dir):
            raise PathTraversalError(f"Path traversal blocked: {rel_path}")
        return candidate

    def run_readonly_git(self, repo_rel_path: str, git_args: list[str], timeout: int = 10) -> str:
        """Execute strictly whitelisted read-only git subcommands with shell=False."""
        if not git_args:
            raise CommandWhitelistError("Git subcommand is required.")

        subcmd = git_args[0].strip()
        if subcmd not in ALLOWED_GIT_SUBCOMMANDS:
            raise CommandWhitelistError(
                f"Git subcommand '{subcmd}' is forbidden. Allowed: {sorted(ALLOWED_GIT_SUBCOMMANDS)}"
            )

        for arg in git_args[1:]:
            if any(ch in arg for ch in SHELL_META_CHARS):
                raise CommandWhitelistError(f"Unsafe shell metacharacter in git arg: {arg}")
            for prefix in FORBIDDEN_GIT_ARG_PREFIXES:
                if arg == prefix or arg.startswith(f"{prefix}="):
                    raise CommandWhitelistError(f"Forbidden git option rejected: {arg}")
            if (len(arg) > 2 and (arg.startswith("-c") or arg.startswith("-C"))):
                raise CommandWhitelistError(f"Forbidden git option rejected: {arg}")
            if (
                arg.startswith(("/", "\\", "~/"))
                or _ABS_DRIVE_RE.match(arg)
                or arg == ".."
                or "../" in arg
                or "..\\" in arg
            ):
                raise CommandWhitelistError(f"Unsafe path argument rejected: {arg}")

        repo_dir = self.resolve_safe_path(repo_rel_path)
        if not repo_dir.exists():
            raise FileNotFoundError(f"Repository path not found: {repo_rel_path}")

        proc = subprocess.run(
            ["git", *git_args],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"git {subcmd} exited with code {proc.returncode}")
        return proc.stdout

    def read_repo_file(self, rel_path: str, max_lines: int = 200) -> str:
        target = self.resolve_safe_path(rel_path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {rel_path}")

        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[:max_lines])

    def search_symbol(self, symbol: str, rel_dir: str = ".", max_hits: int = 30) -> list[dict[str, Any]]:
        if not symbol.strip():
            return []

        search_root = self.resolve_safe_path(rel_dir)
        if not search_root.exists():
            return []

        display_root = self.base_dir if search_root.is_relative_to(self.base_dir) else search_root
        hits: list[dict[str, Any]] = []
        files = [search_root] if search_root.is_file() else search_root.rglob("*.py")
        for file_path in files:
            resolved_file = file_path.resolve()
            if not any(resolved_file.is_relative_to(r) for r in self.allowed_roots) or not resolved_file.is_file():
                continue
            try:
                content = resolved_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line_no, line in enumerate(content.splitlines(), start=1):
                if symbol in line:
                    try:
                        rel_display = resolved_file.relative_to(display_root).as_posix()
                    except ValueError:
                        rel_display = resolved_file.name
                    hits.append(
                        {
                            "file": rel_display,
                            "line": line_no,
                            "text": line.strip(),
                        }
                    )
                    if len(hits) >= max_hits:
                        return hits
        return hits

    def get_git_status(self, repo_rel_path: str = ".") -> str:
        repo_dir = self.resolve_safe_path(repo_rel_path)
        if not (repo_dir / ".git").exists():
            return "non-git snapshot directory"
        return self.run_readonly_git(repo_rel_path, ["status", "--short"])

    def get_pr_diff(self, repo_rel_path: str = ".", pr_id: str = "HEAD", diff_spec: str = "") -> str:
        repo_dir = self.resolve_safe_path(repo_rel_path)
        if not repo_dir.exists():
            raise FileNotFoundError(f"Repository path not found: {repo_rel_path}")

        spec = diff_spec.strip()
        if (repo_dir / ".git").exists():
            candidates: list[list[str]] = []
            if spec == "working_tree":
                candidates = [["diff", "HEAD"], ["diff"]]
            elif spec == "staged":
                candidates = [["diff", "--cached"]]
            elif spec:
                if spec.startswith("-") or any(ch.isspace() for ch in spec):
                    raise CommandWhitelistError(f"Unsafe diff_spec rejected: {spec}")
                candidates = [["diff", spec]]
            else:
                candidates = [["diff", "HEAD~1..HEAD"], ["diff"]]

            for args in candidates:
                try:
                    output = self.run_readonly_git(repo_rel_path, args)
                    if output.strip() or spec:
                        return output
                except RuntimeError:
                    if spec and spec not in {"working_tree", "staged"}:
                        raise
                    continue

        # Fallback for non-git demo snapshots: format files as synthetic unified diff for AST & diff parser.
        py_files = sorted(p for p in repo_dir.rglob("*.py") if p.is_file())
        sections: list[str] = []
        for file_path in py_files[:10]:
            rel = file_path.relative_to(repo_dir).as_posix()
            lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
            added_body = "\n".join(f"+{line}" for line in lines)
            sections.append(
                f"diff --git a/{rel} b/{rel}\n"
                f"--- a/{rel}\n"
                f"+++ b/{rel}\n"
                f"@@ -0,0 +1,{len(lines)} @@ snapshot\n"
                f"{added_body}"
            )
        return "\n".join(sections)


def create_mcp_server(base_dir: Path):
    """Build an MCP server exposing strictly whitelisted read-only Git/File tools (mcp v1 & v2)."""
    try:
        from mcp.server.mcpserver import MCPServer as ServerFactory
    except ImportError:
        from mcp.server.fastmcp import FastMCP as ServerFactory

    toolbox = SafeRepoToolBox(base_dir)
    mcp = ServerFactory("pr-workbench-git-tools")

    @mcp.tool()
    def get_pr_diff(repo_rel_path: str = ".", pr_id: str = "HEAD") -> str:
        """Read PR unified diff under the whitelisted workspace root."""
        return toolbox.get_pr_diff(repo_rel_path=repo_rel_path, pr_id=pr_id)

    @mcp.tool()
    def read_repo_file(rel_path: str, max_lines: int = 200) -> str:
        """Read a repository file safely within the whitelisted workspace root."""
        return toolbox.read_repo_file(rel_path=rel_path, max_lines=max_lines)

    @mcp.tool()
    def search_symbol(symbol: str, rel_dir: str = ".") -> list[dict[str, Any]]:
        """Search a symbol across Python files within the whitelisted workspace root."""
        return toolbox.search_symbol(symbol=symbol, rel_dir=rel_dir)

    @mcp.tool()
    def get_git_status(repo_rel_path: str = ".") -> str:
        """Return read-only git status --short for a whitelisted repository path."""
        return toolbox.get_git_status(repo_rel_path=repo_rel_path)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PR Review Workbench read-only MCP Git server.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Whitelisted repository root directory.")
    args = parser.parse_args()
    server = create_mcp_server(args.root)
    server.run()


if __name__ == "__main__":
    main()

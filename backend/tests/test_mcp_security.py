from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.mcp_tools.git_server import (
    CommandWhitelistError,
    PathTraversalError,
    SafeRepoToolBox,
    create_mcp_server,
)


def test_mcp_toolbox_blocks_path_traversal(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET", encoding="utf-8")
    (repo / "auth.py").write_text("def check_jwt():\n    return True\n", encoding="utf-8")

    toolbox = SafeRepoToolBox(repo)

    assert "check_jwt" in toolbox.read_repo_file("auth.py")
    hits = toolbox.search_symbol("check_jwt")
    assert len(hits) == 1
    assert hits[0]["file"] == "auth.py"

    with pytest.raises(PathTraversalError):
        toolbox.read_repo_file("../secret.txt")

    with pytest.raises(PathTraversalError):
        toolbox.read_repo_file("../../etc/passwd")

    with pytest.raises(PathTraversalError):
        toolbox.read_repo_file(str(secret.resolve()))


def test_mcp_toolbox_enforces_readonly_git_command_whitelist(tmp_path: Path):
    repo = tmp_path / "git_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    toolbox = SafeRepoToolBox(tmp_path)

    status_out = toolbox.get_git_status("git_repo")
    assert "app.py" in status_out

    with pytest.raises(CommandWhitelistError, match="forbidden"):
        toolbox.run_readonly_git("git_repo", ["push", "origin", "main"])

    with pytest.raises(CommandWhitelistError, match="forbidden"):
        toolbox.run_readonly_git("git_repo", ["reset", "--hard"])

    with pytest.raises(CommandWhitelistError, match="Forbidden git option"):
        toolbox.run_readonly_git("git_repo", ["diff", "--ext-diff"])

    with pytest.raises(CommandWhitelistError, match="Forbidden git option"):
        toolbox.run_readonly_git("git_repo", ["diff", "-c", "core.pager=calc"])

    with pytest.raises(CommandWhitelistError, match="Unsafe shell metacharacter"):
        toolbox.run_readonly_git("git_repo", ["diff", "HEAD;whoami"])


def test_create_mcp_server_registers_readonly_tools(tmp_path: Path):
    server = create_mcp_server(tmp_path)
    assert server is not None
    assert server.name == "pr-workbench-git-tools"

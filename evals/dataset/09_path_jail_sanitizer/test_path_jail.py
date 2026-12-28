from pathlib import Path
import pytest
from path_jail import safe_resolve


def test_allows_nested_file(tmp_path: Path):
    base = tmp_path / "repo"
    base.mkdir()
    assert safe_resolve(base, "sub/file.py") == (base / "sub" / "file.py").resolve()


def test_blocks_sibling_prefix_collision_and_absolute(tmp_path: Path):
    base = tmp_path / "repo"
    sibling = tmp_path / "repo_secret"
    base.mkdir()
    sibling.mkdir()
    with pytest.raises(ValueError):
        safe_resolve(base, "../repo_secret/key.txt")
    with pytest.raises(ValueError):
        safe_resolve(base, str((base / "a.py").resolve()))

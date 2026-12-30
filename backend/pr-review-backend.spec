# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir spec for bundling the PR Review Workbench FastAPI sidecar without %TEMP% unpacking."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

BACKEND_DIR = Path(SPECPATH).resolve()
PROJECT_ROOT = BACKEND_DIR.parent
PYLIBS_DIR = BACKEND_DIR / ".pylibs"

extra_pathex = [
    str(p)
    for p in (
        BACKEND_DIR,
        PYLIBS_DIR,
        PYLIBS_DIR / "win32",
        PYLIBS_DIR / "win32" / "lib",
        PYLIBS_DIR / "Pythonwin",
    )
    if p.is_dir()
]

hiddenimports = (
    collect_submodules("app")
    + collect_submodules("uvicorn")
    + collect_submodules("fastapi")
    + collect_submodules("langgraph")
    + collect_submodules("aiosqlite")
    + collect_submodules("pydantic_settings")
    + ["sqlite3", "pytest", "_pytest", "httpx", "docker", "mcp"]
)

datas = [
    (str(BACKEND_DIR / "prompts"), "prompts"),
    (str(PROJECT_ROOT / "evals" / "demo_repo"), "evals/demo_repo"),
]

a = Analysis(
    [str(BACKEND_DIR / "sidecar_main.py")],
    pathex=extra_pathex,
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "scipy"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pr-review-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="pr-review-backend",
)

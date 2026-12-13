# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-file Windows build.

Run from the repository root:
    python -m PyInstaller --clean --noconfirm packaging/HandwriteNotes.spec

Review all bundled font redistribution licenses before publishing binaries.
"""
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent.parent
hidden = ["hw_engine", "hw_formula", "render_notes", "writer_profile"]
hidden += collect_submodules("matplotlib.backends")
datas = [
    (str(ROOT / "fonts"), "fonts"),
    (str(ROOT / "profiles"), "profiles"),
    (str(ROOT / "examples"), "examples"),
]

a = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT), str(ROOT / "scripts")],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="HandwriteNotes",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

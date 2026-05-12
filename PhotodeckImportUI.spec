# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

PROJECT_ROOT = Path(globals().get("SPECPATH", ".")).resolve()
SRC_DIR = PROJECT_ROOT / "src"
ENTRY_SCRIPT = PROJECT_ROOT / "run_photodeck_ui.py"

a = Analysis(
    [str(ENTRY_SCRIPT)],
    pathex=[str(SRC_DIR), str(PROJECT_ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[
        'photodeck_import',
        'photodeck_import.ui_app',
        'PyQt6.QtPdf',
        'PyQt6.QtPdfWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PhotodeckImportUI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

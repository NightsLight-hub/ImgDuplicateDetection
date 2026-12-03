# -*- mode: python ; coding: utf-8 -*-
"""Windows x64 directory build. Run this spec on Windows, not on macOS."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).resolve().parent
datas = [
    (str(root / "src" / "img_copy_detector" / "static"), "img_copy_detector/static"),
    (str(root / "assets" / "fonts"), "assets/fonts"),
]
binaries = []
hiddenimports = []
for name in ("uvicorn", "fastapi", "starlette", "cv2", "scipy", "numpy", "PIL"):
    package_datas, package_binaries, package_hidden = collect_all(name)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

block_cipher = None

a = Analysis(
    [str(root / "src" / "img_copy_detector" / "main.py")],
    pathex=[str(root / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "httpx"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ImgCopyDetector",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ImgCopyDetector",
)

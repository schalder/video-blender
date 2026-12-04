# -*- mode: python ; coding: utf-8 -*-
# One-file Windows EXE for admin download / GitHub Releases

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
BIN = ROOT / "packaging" / "bin"
FRONTEND = ROOT / "frontend"

datas = [(str(FRONTEND), "frontend")]
binaries = []
for name in ("ffmpeg.exe", "ffprobe.exe"):
    p = BIN / name
    if p.is_file():
        binaries.append((str(p), "bin"))

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "email.mime.text",
    "certifi",
    "webview",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
]

a = Analysis(
    [str(ROOT / "desktop" / "run_app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Video-Blender-1.0.1-windows-x64",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Video Blender (macOS / Windows)

import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

# Single source of truth for the version: backend/blender.py → APP_VERSION
APP_VERSION = re.search(
    r'^APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "backend" / "blender.py").read_text(), re.M
).group(1)
BIN = ROOT / "packaging" / "bin"
FRONTEND = ROOT / "frontend"
ICON_ICNS = ROOT / "packaging" / "icons" / "VideoBlender.icns"
ICON_ICO = ROOT / "packaging" / "icons" / "VideoBlender.ico"

datas = [
    (str(FRONTEND), "frontend"),
]

binaries = []
for name in ("ffmpeg", "ffprobe", "ffmpeg.exe", "ffprobe.exe"):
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
    "webview.platforms.cocoa",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    # App modules (some are imported lazily inside handlers)
    "backend",
    "backend.main",
    "backend.blender",
    "backend.paths",
    "backend.license",
    "backend.sync",
    "backend.overlays",
    "backend.tuner",
    "backend.audiotrim",
    "backend.fortune_engine",
    "backend.freq_validate",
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

exe_kwargs = dict(
    name="Video Blender",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
if ICON_ICO.is_file():
    exe_kwargs["icon"] = str(ICON_ICO)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    **exe_kwargs,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Video Blender",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Video Blender.app",
        icon=str(ICON_ICNS) if ICON_ICNS.is_file() else None,
        bundle_identifier="net.powerkits.videoblender",
        info_plist={
            "CFBundleName": "Video Blender",
            "CFBundleDisplayName": "Video Blender",
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
            "NSAppleEventsUsageDescription": "Video Blender needs AppleEvents to open the file picker.",
        },
    )

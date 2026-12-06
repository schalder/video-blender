#!/usr/bin/env bash
# Build a Windows x64 EXE on macOS (portable Python + Go SFX launcher).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# Default to the app's own version (backend/blender.py → APP_VERSION)
VERSION="${VERSION:-$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' backend/blender.py)}"

# Keep the Windows extractor marker in step with the version so installs re-extract
python3 - "$ROOT/packaging/winlauncher/main.go" "$VERSION" <<'PY'
import re, sys
path, version = sys.argv[1:3]
text = open(path).read()
open(path, "w").write(re.sub(r'\.vb-payload-[0-9.]+', '.vb-payload-' + version, text))
PY
STAGE="${TMPDIR:-/tmp}/video-blender-win-build"
DIST="$ROOT/dist"
EXE="$DIST/Video-Blender-${VERSION}-windows-x64.exe"
ZIP="$DIST/Video-Blender-${VERSION}-windows-x64.zip"

command -v go >/dev/null || { echo "Install Go first (brew install go)"; exit 1; }
command -v zip >/dev/null

bash packaging/fetch_binaries.sh win32-x64

rm -rf "$STAGE"
mkdir -p "$STAGE/app/python" "$STAGE/wheels" "$STAGE/download" "$DIST"

PY_VER=3.12.8
curl -fsSL "https://www.python.org/ftp/python/${PY_VER}/python-${PY_VER}-embed-amd64.zip" \
  -o "$STAGE/download/pyembed.zip"
unzip -q "$STAGE/download/pyembed.zip" -d "$STAGE/app/python"
cat > "$STAGE/app/python/python312._pth" <<'EOF'
Lib\site-packages
python312.zip
.
import site
EOF

mkdir -p "$STAGE/app/python/Lib/site-packages"
# Prefer project venv pip (plain `pip` is often missing on PATH).
# Quote paths — project folder may contain spaces ("video blender").
if [[ -x "$ROOT/.venv/bin/pip" ]]; then
  pip_dl() { "$ROOT/.venv/bin/pip" download "$@"; }
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  pip_dl() { "$ROOT/.venv/bin/python" -m pip download "$@"; }
else
  pip_dl() { python3 -m pip download "$@"; }
fi
pip_dl -d "$STAGE/wheels" \
  fastapi==0.115.6 uvicorn==0.34.0 python-multipart==0.0.20 aiofiles==24.1.0 \
  "certifi>=2024.8.30" "pywebview>=5.3.2" bottle proxy_tools typing_extensions \
  starlette==0.41.3 pydantic anyio idna sniffio h11 click python-dotenv \
  annotated-types typing_inspection clr_loader pycparser pythonnet
pip_dl -d "$STAGE/wheels" \
  httptools watchfiles pyyaml pydantic-core websockets cffi \
  --platform win_amd64 --python-version 312 --only-binary=:all:
rm -f "$STAGE/wheels/"*macosx* "$STAGE/wheels/"*cp313*

SITE="$STAGE/app/python/Lib/site-packages"
for w in "$STAGE/wheels"/*.whl; do unzip -qo "$w" -d "$SITE"; done
if [[ -f "$STAGE/wheels/proxy_tools-0.1.0.tar.gz" ]]; then
  tar -xzf "$STAGE/wheels/proxy_tools-0.1.0.tar.gz" -C "$STAGE/download"
  cp -R "$STAGE/download"/proxy_tools-*/proxy_tools "$SITE/"
fi
rm -rf "$SITE"/UniformTypeIdentifiers "$SITE"/pyobjc* 2>/dev/null || true

mkdir -p "$STAGE/app/backend" "$STAGE/app/desktop" "$STAGE/app/frontend" "$STAGE/app/bin"
cp "$ROOT"/backend/*.py "$STAGE/app/backend/"
cp "$ROOT"/desktop/*.py "$STAGE/app/desktop/"
cp -R "$ROOT"/frontend/* "$STAGE/app/frontend/"
cp packaging/bin/ffmpeg.exe packaging/bin/ffprobe.exe "$STAGE/app/bin/"

cat > "$STAGE/app/Video Blender.bat" <<'EOF'
@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0bin;%~dp0python;%~dp0python\Scripts;%PATH%"
set "PYTHONPATH=%~dp0"
"%~dp0python\pythonw.exe" "%~dp0desktop\run_app.py"
if errorlevel 1 (
  echo Video Blender failed to start.
  pause
)
EOF

cat > "$STAGE/app/Read Me.txt" <<EOF
Video Blender ${VERSION} (Windows)
Run Video Blender.exe, or unzip and run "Video Blender.bat".
Activate: https://flagbattle.powerkits.net/dashboard.html#/video-blender
EOF

rm -f "$STAGE/payload.zip"
(cd "$STAGE/app" && zip -r -q "$STAGE/payload.zip" .)
mkdir -p packaging/winlauncher
cp "$STAGE/payload.zip" packaging/winlauncher/payload.zip
(
  cd packaging/winlauncher
  [[ -f go.mod ]] || go mod init github.com/schalder/video-blender/winlauncher
  # stamp version marker in launcher if present
  GOOS=windows GOARCH=amd64 CGO_ENABLED=0 \
    go build -ldflags "-s -w -H windowsgui" -o "$EXE" .
)

rm -f "$ZIP"
mkdir -p "$STAGE/ziproot"
rm -rf "$STAGE/ziproot/Video Blender"
cp -R "$STAGE/app" "$STAGE/ziproot/Video Blender"
(cd "$STAGE/ziproot" && zip -r -q "$ZIP" "Video Blender")

echo "Built: $EXE"
echo "Built: $ZIP"
ls -lh "$EXE" "$ZIP"

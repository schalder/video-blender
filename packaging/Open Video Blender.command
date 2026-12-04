#!/bin/bash
# Clears Gatekeeper quarantine and opens Video Blender (unsigned / ad-hoc builds).
set -euo pipefail

APP="/Applications/Video Blender.app"
HERE="$(cd "$(dirname "$0")" && pwd)"
if [[ ! -d "$APP" && -d "$HERE/Video Blender.app" ]]; then
  APP="$HERE/Video Blender.app"
fi

if [[ ! -d "$APP" ]]; then
  osascript -e 'display alert "Video Blender" message "Drag Video Blender into Applications first, then run this helper again." as critical'
  exit 1
fi

xattr -cr "$APP" 2>/dev/null || true
open "$APP"

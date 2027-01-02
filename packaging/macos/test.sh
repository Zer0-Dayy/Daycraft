#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mount=$(mktemp -d)
hdiutil attach -nobrowse -readonly -mountpoint "$mount" dist/Daycraft-4.0.0-macOS-arm64.dmg
trap 'hdiutil detach "$mount"' EXIT
test "$(readlink "$mount/Applications")" = /Applications
codesign --verify --deep --strict "$mount/Daycraft.app"
python packaging/macos/metrics.py "$mount/Daycraft.app/Contents/MacOS/Daycraft"

#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mount=$(mktemp -d)
hdiutil attach -nobrowse -readonly -mountpoint "$mount" dist/Daycraft-4.0.0-macOS-arm64.dmg
trap 'hdiutil detach "$mount"' EXIT
test "$(readlink "$mount/Applications")" = /Applications
codesign --verify --deep --strict "$mount/Daycraft.app"
python - "$mount/Daycraft.app/Contents/MacOS/Daycraft" <<'PY'
import subprocess, sys
result = subprocess.run([sys.argv[1], "--smoke-test"], timeout=90, stdout=subprocess.PIPE, text=True)
print(result.stdout)
result.check_returncode()
assert 'WKWebView, PDF and encrypted ZIP verified' in result.stdout
PY

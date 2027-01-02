#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(uname -m)" = arm64
export MACOSX_DEPLOYMENT_TARGET=14.0
mkdir -p build/Daycraft.iconset
for size in 16 32 128 256 512; do
  for factor in 1 2; do
    suffix=''
    if [[ $factor = 2 ]]; then suffix=@2x; fi
    pixels=$((size * factor))
    sips -z "$pixels" "$pixels" daycraft/static/icon.png --out "build/Daycraft.iconset/icon_${size}x${size}${suffix}.png" >/dev/null
  done
done
iconutil -c icns build/Daycraft.iconset -o build/Daycraft.icns
python -m PyInstaller -y --clean --log-level WARN --name Daycraft --windowed --onedir \
  --target-arch arm64 --osx-bundle-identifier io.github.Zer0Dayy.Daycraft \
  --icon build/Daycraft.icns --paths . --add-data 'daycraft/static:daycraft/static' \
  --add-data 'daycraft/templates:daycraft/templates' --collect-all Cryptodome \
  --exclude-module gi --exclude-module tkinter packaging/macos/launch.py
app=dist/Daycraft.app
plist="$app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string 4.0.0 "$plist"
plutil -replace CFBundleVersion -string 400 "$plist"
plutil -replace LSMinimumSystemVersion -string 14.0 "$plist"
plutil -replace LSApplicationCategoryType -string public.app-category.productivity "$plist"
plutil -replace NSLocalNetworkUsageDescription -string "Pair and manually sync Daycraft with your home server." "$plist"
plutil -replace NSAppTransportSecurity -json '{"NSAllowsLocalNetworking":true}' "$plist"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --deep --strict --verbose=2 "$app"
test "$(lipo -archs "$app/Contents/MacOS/Daycraft")" = arm64
python packaging/macos/verify.py "$app"
image=Daycraft-4.0.0-macOS-arm64.dmg
folder=$(mktemp -d)
ditto "$app" "$folder/Daycraft.app"
ln -s /Applications "$folder/Applications"
hdiutil create -ov -format UDZO -volname Daycraft -srcfolder "$folder" "dist/$image"
hdiutil verify "dist/$image"
(cd dist && shasum -a 256 "$image" > "$image.sha256")

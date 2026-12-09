#!/usr/bin/env bash
# 生成未签名 NFStudio.app + DMG；不公证、不签名。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT/app/macos"
swift build -c release --product NFStudioApp
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$ROOT/app/macos/build"
APP="$OUT/NFStudio-$STAMP.app"
DMG="$OUT/NFStudio-$STAMP.dmg"
mkdir -p "$APP/Contents/MacOS" "$OUT"
cp "$ROOT/app/macos/.build/release/NFStudioApp" "$APP/Contents/MacOS/NFStudioApp"
CORE="${1:-}"
if [[ -n "$CORE" && -f "$CORE" ]]; then
  cp "$CORE" "$APP/Contents/MacOS/nf_app_core.dylib"
fi
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>NFStudioApp</string>
  <key>CFBundleIdentifier</key><string>dev.ninfenz.studio</string>
  <key>CFBundleName</key><string>NF Studio</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.4.0</string>
  <key>CFBundleVersion</key><string>13</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
</dict></plist>
PLIST
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"
hdiutil create -volname "NF Studio" -srcfolder "$APP" -ov -format UDZO "$DMG"
echo "$DMG"

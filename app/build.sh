#!/bin/bash
# 构建 CEVTUO F4D.app（WKWebView 外壳），输出到 ~/Applications/CEVTUO F4D.app
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
APP="$HOME/Applications/CEVTUO F4D.app"
LOGO="$ROOT/site/assets/icon-1024.png"
rm -rf "$HERE/build" "$APP"
mkdir -p "$HERE/build" "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O "$HERE/main.swift" -o "$HERE/build/CEVTUO-F4D" -framework Cocoa -framework WebKit

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>CEVTUO F4D</string>
<key>CFBundleDisplayName</key><string>CEVTUO F4D</string>
<key>CFBundleExecutable</key><string>CEVTUO-F4D</string>
<key>CFBundleIdentifier</key><string>com.cevtuo.f4d</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0.0</string>
<key>CFBundleVersion</key><string>100</string>
<key>LSMinimumSystemVersion</key><string>12.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>CFBundleURLTypes</key><array><dict><key>CFBundleURLName</key><string>com.cevtuo.f4d</string><key>CFBundleURLSchemes</key><array><string>f4d</string></array></dict></array>
</dict></plist>
PLIST

# 图标
ICONSET="$HERE/build/AppIcon.iconset"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$LOGO" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s*2)); sips -z $d $d "$LOGO" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

# 把后端与界面一起打进 App（自包含；优先用包内的 gui）
mkdir -p "$APP/Contents/Resources/gui"
cp "$ROOT/gui/server.py" "$ROOT/gui/ui.html" "$ROOT/gui/logo.svg" "$APP/Contents/Resources/gui/"
cp "$HOME/Library/Scripts/downie-movie.py" "$APP/Contents/Resources/gui/downie-movie.py" 2>/dev/null || true
cp "$HERE/build/CEVTUO-F4D" "$APP/Contents/MacOS/CEVTUO-F4D"
chmod +x "$APP/Contents/MacOS/CEVTUO-F4D"
# ad-hoc 签名，避免首次启动被系统直接拒
codesign --force --deep -s - "$APP" >/dev/null 2>&1 || true
echo "built: $APP"
ls -la "$APP/Contents/MacOS" "$APP/Contents/Resources"

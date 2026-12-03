#!/bin/bash
# Creates ~/Applications/HumanLayer Local.app (a launcher for selfhost/run-app.sh). Re-run after moving the repo.
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"; APP="$HOME/Applications/HumanLayer Local.app"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/HumanLayerLocal" <<SH
#!/bin/bash
exec "$REPO/selfhost/run-app.sh"
SH
chmod +x "$APP/Contents/MacOS/HumanLayerLocal"
cat > "$APP/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>HumanLayer Local</string><key>CFBundleDisplayName</key><string>HumanLayer Local</string>
<key>CFBundleIdentifier</key><string>local.humanlayer.selfhost</string><key>CFBundleExecutable</key><string>HumanLayerLocal</string>
<key>CFBundleIconFile</key><string>icon</string><key>CFBundlePackageType</key><string>APPL</string><key>CFBundleVersion</key><string>1</string>
<key>LSUIElement</key><true/>
</dict></plist>
PL
[ -f /Applications/HumanLayer.app/Contents/Resources/icon.icns ] && cp /Applications/HumanLayer.app/Contents/Resources/icon.icns "$APP/Contents/Resources/icon.icns"
echo "Created $APP"

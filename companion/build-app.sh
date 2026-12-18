#!/bin/zsh
# Build DonnaCompanion.app (ad-hoc signed) into companion/build/
# A stable .app identity matters: macOS Accessibility grants are tied
# to the app bundle, not to a .build/ binary path that changes per build.
set -euo pipefail
cd "$(dirname "$0")"

swift build -c release

APP="build/DonnaCompanion.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp .build/release/DonnaCompanion "$APP/Contents/MacOS/DonnaCompanion"
chmod +x "$APP/Contents/MacOS/DonnaCompanion"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>DonnaCompanion</string>
    <key>CFBundleDisplayName</key>
    <string>DONNA Companion</string>
    <key>CFBundleIdentifier</key>
    <string>com.donna.companion</string>
    <key>CFBundleVersion</key>
    <string>1.0</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>LSUIElement</key>
    <true/>
    <key>NSMicrophoneUsageDescription</key>
    <string>DONNA Companion mic sirf tab use karta hai jab tum ⌥ dabate ho (dictation / baat karne ke liye).</string>
    <key>LSMinimumSystemVersion</key>
    <string>13.0</string>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP"
codesign --verify --verbose "$APP" 2>&1 | tail -2
echo "Built: $APP"
echo "Run:    open \"$APP\""
echo "Then grant: System Settings → Privacy & Security → Accessibility → DONNA Companion ON"

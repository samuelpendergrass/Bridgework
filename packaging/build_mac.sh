#!/bin/bash
# Build "Bridgework.app" and zip it as dist/Bridgework-<version>-<arch>.zip.
# Run on a Mac (GitHub Actions does this on a version tag). Needs: pip install pyinstaller
#   packaging/build_mac.sh           # version comes from bridgework/__init__.py
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import bridgework; print(bridgework.__version__)")
ARCH=$(uname -m)
rm -rf build dist
# App icon: packaging/icon.png (1024 px) -> an .icns (sips and iconutil come with macOS)
ICONSET="build/Bridgework.iconset"
mkdir -p "$ICONSET"
for SZ in 16 32 128 256 512; do
  sips -z $SZ $SZ packaging/icon.png --out "$ICONSET/icon_${SZ}x${SZ}.png" >/dev/null
  sips -z $((SZ*2)) $((SZ*2)) packaging/icon.png --out "$ICONSET/icon_${SZ}x${SZ}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o build/Bridgework.icns
python3 -m PyInstaller packaging/launcher.py \
  --noconfirm --windowed --name "Bridgework" --icon build/Bridgework.icns \
  --osx-bundle-identifier com.samuelpendergrass.bridgework \
  --paths . \
  --add-data "bridgework/skeletons:bridgework/skeletons" \
  --add-data "bridgework/app_page.html:bridgework" \
  --add-data "bridgework/find.js:bridgework" \
  --add-data "bridgework/controllers.js:bridgework" \
  --add-data "bridgework/chat_page.js:bridgework" \
  --add-data "bridgework/ui.css:bridgework" \
  --add-data "bridgework/ui.js:bridgework" \
  --add-data "bridgework/mix-faders.js:bridgework" \
  --add-data "bridgework/editor_page:bridgework/editor_page" \
  --hidden-import bridgework.cli --hidden-import bridgework.app
APP="dist/Bridgework.app"
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"   # creates the key if it is missing
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
# Re-sign after editing the plist (ad hoc: needed on Apple silicon; no Apple developer account).
codesign --force --deep --sign - "$APP"
ditto -c -k --keepParent "$APP" "dist/Bridgework-$VERSION-$ARCH.zip"
# The updater checks the download against this SHA-256 before installing it.
(cd dist && shasum -a 256 "Bridgework-$VERSION-$ARCH.zip" > "Bridgework-$VERSION-$ARCH.zip.sha256")
echo "Built dist/Bridgework-$VERSION-$ARCH.zip and its .sha256"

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
  --hidden-import bridgework.cli --hidden-import bridgework.app
APP="dist/Bridgework.app"
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"   # creates the key if it is missing
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
# Re-sign after editing the plist (ad hoc: needed on Apple silicon; no Apple developer account).
codesign --force --deep --sign - "$APP"
ditto -c -k --keepParent "$APP" "dist/Bridgework-$VERSION-$ARCH.zip"
echo "Built dist/Bridgework-$VERSION-$ARCH.zip"
# For copies installed before the renames: the same app under the old names, in the zips their
# updaters look for. Once updated, the app installs itself as Bridgework.app on its next update.
# Drop these when every Mac is on Bridgework.
mkdir -p dist/legacy
LEGACY="dist/legacy/StemBridge.app"          # StemBridge-<version>-<arch>.zip holding "StemBridge.app"
ditto "$APP" "$LEGACY"
ditto -c -k --keepParent "$LEGACY" "dist/StemBridge-$VERSION-$ARCH.zip"
echo "Built dist/StemBridge-$VERSION-$ARCH.zip (for copies from before the rename)"
LEGACY="dist/legacy/Tracks Builder.app"      # Tracks-Builder-<version>-<arch>.zip holding "Tracks Builder.app"
ditto "$APP" "$LEGACY"
ditto -c -k --keepParent "$LEGACY" "dist/Tracks-Builder-$VERSION-$ARCH.zip"
echo "Built dist/Tracks-Builder-$VERSION-$ARCH.zip (for copies from before the first rename)"

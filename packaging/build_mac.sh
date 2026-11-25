#!/bin/bash
# Build "Bridgeworks.app" and zip it as dist/Bridgeworks-<version>-<arch>.zip.
# Run on a Mac (GitHub Actions does this on a version tag). Needs: pip install pyinstaller
#   packaging/build_mac.sh           # version comes from bridgeworks/__init__.py
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import bridgeworks; print(bridgeworks.__version__)")
ARCH=$(uname -m)
rm -rf build dist
# App icon: packaging/icon.png (1024 px) -> an .icns (sips and iconutil come with macOS)
ICONSET="build/Bridgeworks.iconset"
mkdir -p "$ICONSET"
for SZ in 16 32 128 256 512; do
  sips -z $SZ $SZ packaging/icon.png --out "$ICONSET/icon_${SZ}x${SZ}.png" >/dev/null
  sips -z $((SZ*2)) $((SZ*2)) packaging/icon.png --out "$ICONSET/icon_${SZ}x${SZ}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o build/Bridgeworks.icns
python3 -m PyInstaller packaging/launcher.py \
  --noconfirm --windowed --name "Bridgeworks" --icon build/Bridgeworks.icns \
  --osx-bundle-identifier com.samuelpendergrass.bridgeworks \
  --paths . \
  --add-data "bridgeworks/skeletons:bridgeworks/skeletons" \
  --add-data "bridgeworks/app_page.html:bridgeworks" \
  --hidden-import bridgeworks.cli --hidden-import bridgeworks.app
APP="dist/Bridgeworks.app"
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"   # creates the key if it is missing
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
# Re-sign after editing the plist (ad hoc: needed on Apple silicon; no Apple developer account).
codesign --force --deep --sign - "$APP"
ditto -c -k --keepParent "$APP" "dist/Bridgeworks-$VERSION-$ARCH.zip"
echo "Built dist/Bridgeworks-$VERSION-$ARCH.zip"
# For copies installed before the renames: the same app under the old names, in the zips their
# updaters look for. Once updated, the app installs itself as Bridgeworks.app on its next update.
# Drop these when every Mac is on Bridgeworks.
mkdir -p dist/legacy
LEGACY="dist/legacy/StemBridge.app"          # StemBridge-<version>-<arch>.zip holding "StemBridge.app"
ditto "$APP" "$LEGACY"
ditto -c -k --keepParent "$LEGACY" "dist/StemBridge-$VERSION-$ARCH.zip"
echo "Built dist/StemBridge-$VERSION-$ARCH.zip (for copies from before the rename)"
LEGACY="dist/legacy/Tracks Builder.app"      # Tracks-Builder-<version>-<arch>.zip holding "Tracks Builder.app"
ditto "$APP" "$LEGACY"
ditto -c -k --keepParent "$LEGACY" "dist/Tracks-Builder-$VERSION-$ARCH.zip"
echo "Built dist/Tracks-Builder-$VERSION-$ARCH.zip (for copies from before the first rename)"

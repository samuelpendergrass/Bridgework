#!/bin/bash
# Build "StemBridge.app" and zip it as dist/StemBridge-<version>-<arch>.zip.
# Run on a Mac (GitHub Actions does this on a version tag). Needs: pip install pyinstaller
#   packaging/build_mac.sh           # version comes from stembridge/__init__.py
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import stembridge; print(stembridge.__version__)")
ARCH=$(uname -m)
rm -rf build dist
python3 -m PyInstaller packaging/launcher.py \
  --noconfirm --windowed --name "StemBridge" \
  --osx-bundle-identifier com.samuelpendergrass.stembridge \
  --paths . \
  --add-data "stembridge/skeletons:stembridge/skeletons" \
  --add-data "stembridge/app_page.html:stembridge" \
  --hidden-import stembridge.cli --hidden-import stembridge.app
APP="dist/StemBridge.app"
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"   # creates the key if it is missing
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
# Re-sign after editing the plist (ad hoc: needed on Apple silicon; no Apple developer account).
codesign --force --deep --sign - "$APP"
ditto -c -k --keepParent "$APP" "dist/StemBridge-$VERSION-$ARCH.zip"
echo "Built dist/StemBridge-$VERSION-$ARCH.zip"
# For copies installed before the rename (they look for Tracks-Builder-<version>-<arch>.zip holding
# "Tracks Builder.app"): the same app under the old names. Once updated, the app installs itself
# as StemBridge.app on its next update. Drop this when every Mac is on StemBridge.
LEGACY="dist/legacy/Tracks Builder.app"
mkdir -p dist/legacy && ditto "$APP" "$LEGACY"
ditto -c -k --keepParent "$LEGACY" "dist/Tracks-Builder-$VERSION-$ARCH.zip"
echo "Built dist/Tracks-Builder-$VERSION-$ARCH.zip (for copies from before the rename)"

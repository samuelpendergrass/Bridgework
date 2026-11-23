#!/bin/bash
# Build "Tracks Builder.app" and zip it as dist/Tracks-Builder-<version>-<arch>.zip.
# Run on a Mac (GitHub Actions does this on a version tag). Needs: pip install pyinstaller
#   packaging/build_mac.sh           # version comes from tracksbuilder/__init__.py
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import tracksbuilder; print(tracksbuilder.__version__)")
ARCH=$(uname -m)
rm -rf build dist
python3 -m PyInstaller packaging/launcher.py \
  --noconfirm --windowed --name "Tracks Builder" \
  --osx-bundle-identifier com.samuelpendergrass.tracksbuilder \
  --paths . \
  --add-data "tracksbuilder/skeletons:tracksbuilder/skeletons" \
  --add-data "tracksbuilder/app_page.html:tracksbuilder" \
  --hidden-import tracksbuilder.cli --hidden-import tracksbuilder.app
APP="dist/Tracks Builder.app"
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"   # creates the key if it is missing
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
# Re-sign after editing the plist (ad hoc: needed on Apple silicon; no Apple developer account).
codesign --force --deep --sign - "$APP"
ditto -c -k --keepParent "$APP" "dist/Tracks-Builder-$VERSION-$ARCH.zip"
echo "Built dist/Tracks-Builder-$VERSION-$ARCH.zip"

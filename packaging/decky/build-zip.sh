#!/bin/sh
# Build the Decky Loader plugin zip (Steam Deck / SteamOS): the plugin and a bundled eyepiece-pc.
#
#   packaging/linux/build-appimage-docker.sh      # eyepiece-pc for Linux x86_64 with its libraries
#   packaging/decky/build-zip.sh [APPDIR]
#
# APPDIR (default target/appimage-docker/target/appimage/AppDir) is the AppDir that the AppImage
# build leaves behind, or a released AppImage unpacked (--appimage-extract, or unsquashfs).
# BINARY=path replaces the AppDir's eyepiece-pc (a build-binary-cross.sh build); the libraries
# still come from the AppDir, so both must be built against the same FFmpeg version. Needs npm and zip. Result: packaging/decky/out/Eyepiece-<version>.zip, for
# Decky's Developer > Install Plugin from ZIP File.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
APPDIR="${1:-$ROOT/target/appimage-docker/target/appimage/AppDir}"
VERSION="${VERSION:-$(git -C "$ROOT" describe --tags --always 2>/dev/null || echo dev)}"
VERSION="${VERSION#v}"

[ ! -d "$APPDIR" ] || APPDIR="$(cd "$APPDIR" && pwd)"

if [ ! -x "$APPDIR/usr/bin/eyepiece-pc" ] || [ ! -d "$APPDIR/usr/lib" ]; then
    echo "No eyepiece-pc AppDir at $APPDIR: run packaging/linux/build-appimage-docker.sh first" >&2
    exit 1
fi

cd "$HERE"
[ -d node_modules ] || npm install --no-audit --no-fund
npm run build

STAGE="$HERE/out/Eyepiece"
rm -rf "$HERE/out"
mkdir -p "$STAGE/dist" "$STAGE/bin/usr/bin"
cp plugin.json main.py "$ROOT/LICENSE" "$STAGE/"
cp dist/index.js "$STAGE/dist/"
# Decky shows the version of package.json
sed "s/\"version\": \"[^\"]*\"/\"version\": \"$VERSION\"/" package.json > "$STAGE/package.json"
# the binary and its libraries; the web UI is not used (--no-web)
cp "${BINARY:-$APPDIR/usr/bin/eyepiece-pc}" "$STAGE/bin/usr/bin/eyepiece-pc"
chmod 755 "$STAGE/bin/usr/bin/eyepiece-pc"
cp -R "$APPDIR/usr/lib" "$STAGE/bin/usr/lib"

cd "$HERE/out"
zip -qry "Eyepiece-$VERSION.zip" Eyepiece
ls -l "$HERE/out/Eyepiece-$VERSION.zip"

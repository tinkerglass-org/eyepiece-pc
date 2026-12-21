#!/bin/sh
# Cross-compile eyepiece-pc for Linux x86_64 in an arm64 container (an Apple Silicon Mac, where
# the emulated x86_64 rustc of build-appimage-docker.sh crashes under QEMU).
#
#   packaging/linux/build-appimage-docker.sh   # once; it may fail at the Rust step, FFmpeg is what counts
#   packaging/decky/build-binary-cross.sh [WORKDIR]
#
# WORKDIR (default target/appimage-docker) must hold the x86_64 FFmpeg of build-ffmpeg.sh in
# WORKDIR/ffmpeg. KMS capture only (no PipeWire, X11 or tray): what the Decky plugin uses.
# Result: WORKDIR/cross-target/x86_64-unknown-linux-gnu/release/eyepiece-pc
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="${1:-$ROOT/target/appimage-docker}"
WORK="$(cd "$WORK" && pwd)"
[ -f "$WORK/ffmpeg/lib/libavcodec.so" ] || { echo "no x86_64 FFmpeg in $WORK/ffmpeg" >&2; exit 1; }
DOCKER="${DOCKER:-$(command -v docker || command -v podman)}"

"$DOCKER" run --rm --platform linux/arm64 -v "$ROOT:/src:ro" -v "$WORK:/work" \
    -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" ubuntu:24.04 sh -euc '
export DEBIAN_FRONTEND=noninteractive
# amd64 packages come from the main archive, arm64 ones from ports
sed -i "s/^Types: deb$/Types: deb\nArchitectures: arm64/" /etc/apt/sources.list.d/ubuntu.sources
cat > /etc/apt/sources.list.d/amd64.sources <<END
Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: noble noble-updates noble-security
Components: main universe
Architectures: amd64
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
END
dpkg --add-architecture amd64
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl build-essential pkg-config \
    clang libclang-dev gcc-x86-64-linux-gnu libc6-dev-amd64-cross \
    libdrm-dev:amd64 libva-dev:amd64 libx264-dev:amd64 >/dev/null
export CARGO_HOME=/work/cross-rust RUSTUP_HOME=/work/cross-rustup PATH=/work/cross-rust/bin:$PATH
[ -x /work/cross-rust/bin/cargo ] || curl -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal
rustup -q target add x86_64-unknown-linux-gnu
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=x86_64-linux-gnu-gcc
export FFMPEG_INCLUDE_DIR=/work/ffmpeg/include FFMPEG_LIB_DIR=/work/ffmpeg/lib
export BINDGEN_EXTRA_CLANG_ARGS="--target=x86_64-linux-gnu -I/usr/x86_64-linux-gnu/include"
export RUSTFLAGS="-C link-arg=-Wl,-rpath-link,/work/ffmpeg/lib -C link-arg=-Wl,-rpath-link,/usr/lib/x86_64-linux-gnu"
export CARGO_TARGET_DIR=/work/cross-target
cd /src
cargo build --release --locked -p eyepiece-pc --no-default-features --target x86_64-unknown-linux-gnu
x86_64-linux-gnu-strip -o /work/cross-target/eyepiece-pc /work/cross-target/x86_64-unknown-linux-gnu/release/eyepiece-pc
chown -R "$HOST_UID:$HOST_GID" /work/cross-target /work/cross-rust /work/cross-rustup
'
ls -l "$WORK/cross-target/eyepiece-pc"

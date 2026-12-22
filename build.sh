#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

sources="$PWD/3rdparty"
export NEMESIS_SRC="$sources/hmg_nemesis/NEMESIS Source"
builder="$sources/projection-tools/ci/build.sh"
if [[ ! -f "$builder" || ! -f "$NEMESIS_SRC/tools/make_nemesis_package.py" ]]; then
    echo "Missing packaging tools. Run git submodule update --init --recursive" >&2
    exit 1
fi

if [[ -L build || -L build/release ]]; then
    echo "Refusing to publish through a symlink in build/release" >&2
    exit 1
fi
mkdir -p build
tmp=$(mktemp -d "$PWD/build/usb.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
export PKG="$tmp/package" OUT="$tmp/release"
python3 build.py --out "$PKG"
bash "$builder"

mkdir -p build/release
for artifact in "$OUT"/*; do
    target="build/release/${artifact##*/}"
    if [[ -L "$target" || -d "$target" ]]; then
        echo "Refusing to replace $target" >&2
        exit 1
    fi
done
mv "$OUT"/* build/release/
echo "USB release in $PWD/build/release"

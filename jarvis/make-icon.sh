#!/bin/sh
# Regenerates jarvis/Jarvis.icns from make-icon.swift. Only needed after changing the drawing;
# build.sh uses the saved Jarvis.icns.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
SET="$WORK/Jarvis.iconset"
mkdir "$SET"
swift "$HERE/make-icon.swift" "$WORK/icon.png"
for s in 16 32 128 256 512; do
  sips -z "$s" "$s" "$WORK/icon.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z "$d" "$d" "$WORK/icon.png" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$SET" -o "$HERE/Jarvis.icns"
echo "$HERE/Jarvis.icns"

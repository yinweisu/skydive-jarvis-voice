#!/bin/sh
# Builds build/pcm-play, the small player the voice engine uses to play Higgs TTS speech
# as it streams in. build.sh runs this too; run it alone to leave Jarvis.app untouched.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$HERE/build"
swiftc -O -swift-version 5 -target arm64-apple-macos14.2 \
  "$HERE/pcm-play.swift" -o "$HERE/build/pcm-play"
echo "$HERE/build/pcm-play"

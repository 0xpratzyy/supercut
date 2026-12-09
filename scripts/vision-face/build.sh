#!/bin/sh
# Build the Apple Vision face/eye landmark helper into ~/.cache/supercut/vision-face
set -e
mkdir -p "$HOME/.cache/supercut"
swiftc -O "$(dirname "$0")/main.swift" -o "$HOME/.cache/supercut/vision-face"
echo "built $HOME/.cache/supercut/vision-face"

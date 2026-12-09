#!/bin/bash
# Build the Apple Vision OCR helper into ~/.cache/supercut/vision-ocr
set -e
mkdir -p "$HOME/.cache/supercut"
swiftc -O "$(dirname "$0")/main.swift" -o "$HOME/.cache/supercut/vision-ocr"

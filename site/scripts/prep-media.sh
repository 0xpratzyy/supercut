#!/usr/bin/env bash
# LOCAL ONLY. Copies the Sam Altman demo (third-party clips) into public/demo for local review.
# `npm run build` never includes it (public/demo is git-ignored and `build` does not run this). Never deploy dist-local.
set -e
cd "$(dirname "$0")/.."
SRC="${DEMO_DIR:-../launch/demo-local}"
mkdir -p public/demo
for f in demo.mp4 poster.jpg; do [ -f "$SRC/$f" ] && cp "$SRC/$f" public/demo/ || true; done
echo "prep: demo media $(ls public/demo 2>/dev/null | tr '\n' ' ')"

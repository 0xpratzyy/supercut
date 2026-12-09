#!/usr/bin/env bash
# Checks what Supercut needs.
# Usage: bash scripts/doctor.sh [--mode all|video|text]  (default: all)
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"; bad=0
MODE="all"
if [ "${1:-}" = "--mode" ] && [ -n "${2:-}" ]; then MODE="$2"; fi
ok(){ printf "  ok       %-10s %s\n" "$1" "$2"; }
no(){ printf "  MISSING  %-10s %s\n" "$1" "$2"; bad=1; }
opt(){ printf "  optional %-10s %s\n" "$1" "$2"; }

echo "Core (all modes):"
for c in ffmpeg ffprobe; do command -v $c >/dev/null && ok $c "$($c -version 2>/dev/null | head -1 | cut -d' ' -f1-3)" || no $c "brew install ffmpeg"; done
command -v python3 >/dev/null && ok python3 "$(python3 --version)" || no python3 "install Python 3.9+"
command -v uv >/dev/null && ok uv "$(uv --version)" || no uv "brew install uv (runs Python scripts with their dependencies)"

if [ "$MODE" = "all" ] || [ "$MODE" = "video" ]; then
  echo "Video clips mode:"
  command -v yt-dlp >/dev/null && ok yt-dlp "$(yt-dlp --version)" || { [ "$MODE" = "video" ] && no yt-dlp "brew install yt-dlp" || opt yt-dlp "needed for video clips (brew install yt-dlp)"; }
  command -v node >/dev/null && ok node "$(node --version)" || { [ "$MODE" = "video" ] && no node "brew install node (18+)" || opt node "needed for Remotion overlays in video clips (brew install node)"; }
  found=""
  for d in "${SUBTLE_DIR:-}" "$ROOT/../subtle" "$HOME/.claude/skills/subtle" "$HOME/.agents/skills/subtle"; do
    [ -n "$d" ] && [ -f "$d/scripts/subtle.py" ] && { ok subtle "$d"; found=1; break; }
  done
  [ -z "$found" ] && opt subtle "optional captions engine: git clone https://github.com/0xpratzyy/subtle ~/.claude/skills/subtle (or --captions off)"
  [ -d "$ROOT/template/node_modules/remotion" ] && ok remotion "template/node_modules" || echo "  later    remotion   first video-clip render runs npm install in template/"
fi

if [ "$MODE" = "all" ] || [ "$MODE" = "text" ]; then
  echo "Pages & images mode:"
  if [ -n "${SUPERCUT_CHROMIUM:-${MATCHCUT_CHROMIUM:-}}" ]; then
    ok chromium "${SUPERCUT_CHROMIUM:-$MATCHCUT_CHROMIUM}"
  else
    echo "  later    chromium   uv fetches Playwright Chromium on first capture (or set SUPERCUT_CHROMIUM)"
  fi
  if [ "$(uname)" = "Darwin" ] && { [ -x "$HOME/.cache/supercut/vision-ocr" ] || command -v swiftc >/dev/null; }; then
    ok ocr "Apple Vision (built into macOS — primary for real-world signs)"
  elif command -v tesseract >/dev/null; then
    ok ocr "tesseract ($(tesseract --version 2>/dev/null | head -1))"
  else
    opt ocr "install tesseract for image/scan OCR (brew install tesseract)"
  fi
fi

free=$(df -g /System/Volumes/Data 2>/dev/null | awk 'NR==2{print $4}')
[ -n "$free" ] && { [ "$free" -ge 8 ] && ok disk "${free} GB free" || no disk "only ${free} GB free (need 8+)"; }
exit $bad

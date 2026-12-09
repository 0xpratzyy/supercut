# Third-party software, models and fonts

Supercut's own code is MIT (see `LICENSE`). It uses or calls the tools below. Nothing here needs an API key, an account, or a login.

## Bundled in this repository

| Item | Licence | Where |
|---|---|---|
| `scripts/beats.py` (beat tracker, numpy + ffmpeg) | MIT, copied from Subtle (Refs) | `scripts/beats.py` |
| Figtree (variable weight & SemiBold) | SIL Open Font License 1.1 | `fonts/Figtree[wght].ttf`, `fonts/Figtree-SemiBold.ttf`, `fonts/OFL-Figtree.txt` |
| DM Mono (Regular, Medium) | SIL Open Font License 1.1 | `fonts/DMMono-*.ttf`, `fonts/OFL-DMMono.txt` |

## Called at run time (installed by you, not bundled)

| Tool | Licence | Used for |
|---|---|---|
| FFmpeg | LGPL/GPL (your build) | cutting, loudness levelling, scaling, compositing, waveforms, audio assembly |
| uv | MIT / Apache-2.0 | runs Python scripts with their dependencies |
| Playwright (Python) & Chromium | Apache-2.0 / BSD-3-Clause | headless browser for web-page capture & ink measurement |
| Pillow | HPND | compositing, styling, and contact sheets |
| NumPy | BSD-3-Clause | beat tracking, pixel measurement, synthesised cut audio |
| Tesseract (optional) | Apache-2.0 | OCR fallback for words inside images/scans (macOS also supports Apple Vision) |
| yt-dlp (video clips mode) | Unlicense | search and download from YouTube, X and other public pages (no cookies, no login) |
| mlx-whisper / faster-whisper (video clips mode) | MIT | local word-timed speech transcription |
| OpenAI Whisper `large-v3-turbo` weights | MIT | local speech model, downloaded once (~1.6 GB) |
| Remotion 4.0.534 (video clips mode) | Remotion License (free for individuals and small companies, see remotion.pro/license) | title card, source labels, end card |
| Subtle (optional, video clips mode) | MIT | caption styles and renderer (https://refs.video?from=supercut, separate repo) |
| OpenTimelineIO + OpenTimelineIO-Plugins (video clips mode) | Apache-2.0 | `.otio` and Premiere/Resolve XML export |

## Data sources & sound

- Public RSS/Atom feeds in `feeds.txt`, the Hacker News search API (`hn.algolia.com`), and the Wikipedia search API are free and keyless; Supercut reads only headlines and links from them.
- Whoosh, impact, and beat sounds in `scripts/mc_audio.py` are synthesised locally with NumPy; no third-party audio samples are bundled.
- Any web pages, images, or video excerpts captured or downloaded remain the property of their respective owners. You are responsible for the rights to what you publish.

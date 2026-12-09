# Supercut

**One free, open-source Claude Code skill to cut the web into a short film — from real video clips, real web pages & headlines, or images & scans.**

<p align="center"><img src="demo/demo.gif" width="300" alt="Supercut demo: every word from a different real web page locked to one spot, cut on the beat"></p>

No API key, no account, no login, no cookies. Everything runs locally on your machine, every source is credited on screen and in `sources.md`, and Claude inspects contact sheets before delivering the final cut.

[Playground: supercut.refs.video](https://supercut.refs.video) · [Demo 9:16](demo/demo-9x16.mp4) · [16:9](demo/demo-16x9.mp4) · Made by [Refs](https://refs.video?from=supercut)

---

## Four ways to cut

1. **Video clips** — Say *"Sam Altman on AGI"* or *"MKBHD on foldables"*. Claude searches YouTube, X, and the open web, transcribes audio locally with Whisper, pins complete sentences on silence boundaries, levels loudness to -16 LUFS, adds captions + source labels, and exports MP4 + Premiere/Resolve `.xml`/`.otio` timelines.
2. **Web pages & headlines (text match cut)** — Type a sentence like *"Every launch film taken apart cut by cut"*. Claude finds each word in a real headline on a different corner of the web, measures its exact ink and cap height in headless Chromium, locks every word to the same spot (within 2 px), and cuts on the beat with whooshes and impacts.
3. **Circle, Sign OCR & Eye-lock photos (`images`)** — Say *"match cut of round things"*: Supercut finds real clips of cups, tyres, records, eyes and moons (`images find-circles`, YouTube Creative Commons + Mixkit, no keys), locks each round thing to identical center and diameter, tracked frame by frame (`--anchor circle`), and cuts faster and faster on the beat (`--ramp`). It can also find real physical signs (`supercut.py images make-sign "CINEMA"`) locked via Apple Vision OCR (**zero fake text overlays**), or level portraits eye-to-eye at `0.0°` (`--anchor face`), exporting MP4 + Premiere/Resolve `.xml` with timeline beat markers. For a MrBeast-style face supercut of one person across years, `--anchor face --rush` tracks the eyes through ~35 video clips, pins them in place, cuts every 2–6 frames and ends on a shrinking thumbnail.

4. **Motion match cuts (`motion`)** — Say *"match the movement across these clips"*. Supercut finds the moving subject in every clip (a small local object detector for people, animals and vehicles, plus optical flow with the camera's motion taken out), drops clips with nothing clearly moving, then picks the best chain of clips and the in-point of each so the movement carries across every cut: the next subject lands exactly where the last one was, at the same size, moving the same way at the same speed (each cut is reframed with keyframed zoom; `--match-speed` retimes shots). A cheetah running left becomes a surfer running left becomes a skater. Each cut is scored (`motion.check.json`) and shown as out | in | blend with the subject boxes (`motion_cuts.jpg`), and it exports MP4 + Premiere/Resolve `.xml`.

> **Hard rule: Supercut never puts words in anyone's mouth.**
> Video clips use only complete statements, exactly as said — never spliced from separate moments and never trimmed so meaning flips. Word-match collages credit every page on screen and in `sources.md` and never attribute a sentence to a single outlet.

---

## Install in Claude Code

```bash
git clone https://github.com/0xpratzyy/supercut ~/.claude/skills/supercut
```

Check your machine's tools:

```bash
bash ~/.claude/skills/supercut/scripts/doctor.sh
```

- **Pages & images mode** only needs `ffmpeg` and [`uv`](https://docs.astral.sh/uv/) (`brew install ffmpeg uv`). Playwright fetches Chromium on first capture.
- **Video clips mode** also uses `yt-dlp`, `node` (18+), and optionally [Subtle](https://github.com/0xpratzyy/subtle) for styled captions (`git clone https://github.com/0xpratzyy/subtle ~/.claude/skills/subtle`; or pass `--captions off`).

---

## Prompts to try

**Video clips**
```text
Make a supercut of Sam Altman on AGI, about 45 seconds, 16:9 and 9:16, glass captions.
```
```text
Every time a founder says "we're cooked", from talks and podcasts. Under a minute.
```

**Web pages & headlines**
```text
Make a text match cut of "Every launch film taken apart cut by cut" in 9:16 at 124 bpm.
```
```text
Find my brand name "Refs" on 8 different websites and cut it on the beat with a box highlight.
```

**Images & mixed media**
```text
Cut a 30-second video of "AI is moving fast": open with a 4-second headline match cut, then 4 real founder clips from podcasts with source labels.
```

---

## Use without Claude

**Circle lock, Sign OCR & Visual Match Cut CLI (`scripts/supercut.py images`):**
```bash
# find the footage: one search phrase per shot, across many worlds (YouTube Creative Commons + Mixkit, no keys)
python3 scripts/supercut.py images find-circles --work work/find "coffee cup top view" "car tire" "vinyl record spinning" "eye close up" "washing machine" "full moon"
# cut it: two slow shots, then every beat, then half beats into a held last shot
python3 scripts/supercut.py images --manifest work/find/manifest.json --anchor circle --work work/circles --out circles.mp4 --aspect 9:16 --bpm 120 --ramp --no-labels
# or your own photos/clips
python3 scripts/supercut.py images ./circles/ --work work/circles --out circles.mp4 --anchor circle --aspect 16:9 --bpm 150 --flash
python3 scripts/supercut.py images make-sign "CINEMA" --work work/cinema --out cinema.mp4 --aspect 16:9 --bpm 165 --flash
python3 scripts/supercut.py images ./pioneers/ --work work/eyes --out eyes.mp4 --anchor face --aspect 16:9 --bpm 136 --flash
```

**Motion match cut CLI (`scripts/supercut.py motion`):**
```bash
# give it a pool (30-50 action clips); it picks the best-matching chain of --shots and reframes every cut
python3 scripts/supercut.py motion ./clips/ --work work/motion --out motion.mp4 --aspect 16:9 --bpm 120 --match-speed --shots 16
python3 scripts/supercut.py motion --manifest clips.json --work work/motion --out motion.mp4 --music song.mp3 --keep-order
```

**Pages & images CLI (`scripts/matchcut.py`):**
```bash
uv run scripts/matchcut.py make "Every launch film taken apart cut by cut" --work work/demo --out demo.mp4 --aspect 9:16 --bpm 124
uv run scripts/matchcut.py find    "your sentence" --work work/x --candidates my-urls.json
uv run scripts/matchcut.py capture --work work/x --aspect 16:9
uv run scripts/matchcut.py pick    --work work/x launch=2 cut#2=0
uv run scripts/matchcut.py image   --work work/x --image scan.png --word film --url https://example.com
uv run scripts/matchcut.py check   --work work/x
uv run scripts/matchcut.py render  --work work/x --music song.mp3 --out x.mp4 --highlight outline
```

**Video clips CLI (`scripts/`):**
```bash
python3 scripts/search.py --work work/agi --subject "Sam Altman" -n 8 "Sam Altman AGI interview" "Sam Altman AGI keynote"
python3 scripts/fetch-audio.py --work work/agi <id1> <id2>
uv run scripts/transcribe.py work/agi/audio/<id1>.m4a --out work/agi/transcripts/<id1>.json
python3 scripts/find-moments.py --work work/agi --terms "agi,superintelligence"
python3 scripts/fetch-segments.py --work work/agi
python3 scripts/assemble.py --work work/agi --aspect 16:9
python3 scripts/check.py clips --work work/agi && python3 scripts/check.py frames --work work/agi
python3 scripts/render.py --work work/agi --aspect 16:9 --out sam-altman-agi --style glass
uv run scripts/export-timeline.py --work work/agi && python3 scripts/sources.py --work work/agi
```

---

## Layout

```text
SKILL.md            Claude's rules and workflows for all five modes
scripts/
  supercut.py       Unified CLI dispatcher (`pages`, `images`, `clips`, `motion`, `mix`, `doctor`)
  search.py, fetch-audio.py, transcribe.py, find-moments.py, fetch-segments.py,
  assemble.py, render.py, export-timeline.py, sources.py, check.py, supercut_lib.py
  matchcut.py, mc_capture.py, mc_render.py, mc_check.py, mc_search.py,
  mc_audio.py, mc_ocr.py, mc_visual.py, mc_img_search.py, mc_mix.py, mc_motion.py, mc_xml.py,
  mc_safety.py, beats.py, vision-face/, vision-ocr/, doctor.sh
template/           Remotion overlay: title card, source labels, end card
feeds.txt           Free RSS feeds for the keyless page finder
demo/               Measured page-matchcut demo films, contact sheets, sources.md
site/               Landing page & prompt builder (Vite + React + Cloudflare Worker)
tests/              Unit & offline integration tests for both engines
```

## Tests

```bash
uv run --with pytest --with pillow --with numpy --with opencv-python-headless pytest tests/ -v
```

## Rights: you're responsible for what you publish

Supercut captures public web pages and downloads short excerpts of videos to your machine for commentary, news, education, or art. The pages, images, and clips belong to their owners, and **you are responsible for the rights to what you publish.** Supercut always writes `sources.md` and renders visible source labels, respects `robots.txt`, avoids sensitive topics on page captures by default, and never uses logins, cookies, captcha bypasses, or fake user agents.

MIT licensed — see [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md). Made by [Refs](https://refs.video?from=supercut).

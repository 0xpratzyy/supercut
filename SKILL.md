---
name: supercut
description: Cut the web into a short film from real video clips, real web pages & headlines, or local images & scans — all free, local, and attributed. Use for video-clip supercuts ("Sam Altman on AGI", "every time a founder says we're cooked"), shape match cuts of real footage ("match cut of round things", "circle transition reel: cup → tyre → record → moon", "end on our coffee cup"), eye-locked face reels, the same word on real signs ("OPEN" on 10 shopfronts), word-locked headline cuts ("AI is coming for your job"), motion match cuts where movement carries across clips ("a runner's stride becomes a car becomes a bird, all moving left to right"), or mixed-media edits. Finds the footage itself. No API keys, no logins. Never splices words into a fake quote.
---

# Supercut: video clips, web pages, and images cut on the beat

One free, open-source skill with four modes — pick the mode that fits the prompt, or combine them into a mixed-media cut. Everything runs on the user's machine with no API keys, no logins, and no cookies. Run commands from this folder.

| Mode | When to use | Tools needed | Engine |
|---|---|---|---|
| **Video clips** | `"Sam Altman on AGI"` (statements), `"every time someone says 'we're cooked'"` (rapid hits), or your own `--local` footage | `ffmpeg`, `yt-dlp` (online only), `uv`, `node` (+ optional `subtle`) | `python3 scripts/supercut.py clips ...` |
| **Pages & headlines** | Single-word text match cuts (`"AI is coming for your job"`) OR multi-word **phrase / quote-card highlight cuts** (`--phrases`) | `ffmpeg`, `uv`, Playwright Chromium (lightweight — no `yt-dlp`, Whisper, or Node) | `python3 scripts/supercut.py pages ...` |
| **Images & photos** | **Visual match cuts**: circle/shape lock (`--anchor circle`), real-world sign/poster OCR word lock (`--anchor text --word "CINEMA"`), face/eye-locked photo timelapses (`--anchor face`), or object/logo box lock (`--anchor box`) | `ffmpeg`, `uv` (+ macOS Vision for eyes/OCR or Tesseract) | `python3 scripts/supercut.py images ...` |
| **Motion** | **Motion match cuts**: the moving subject of each shot lands where the last one was, same size, same direction and speed, across unrelated clips | `ffmpeg`, `uv` (OpenCV + a 4 MB detector, fetched once, no key) | `python3 scripts/supercut.py motion ...` |
| **Mixed media** | Documentary / essay / launch edits combining headline match cuts + image flashes + spoken clips + ducked music bed | Both engines above | `python3 scripts/supercut.py mix ...` |

Every mode outputs a rendered MP4, `sources.md`, contact sheets for visual review, **and an editable Premiere Pro / DaVinci Resolve XML timeline (`.xml`)** so editors can drop the cut straight into their NLE.

## What people ask for, and what to run

| They type | Mode | First command |
|---|---|---|
| "match cut of round things", "circle transition reel", "cup → tyre → vinyl → moon" | circle lock on found clips | `images find-circles <20–30 subjects>` then `images --manifest … --anchor circle --ramp` |
| "…for my coffee brand, end on our cup" | circle lock, their shot last | same, add their clip as the last manifest item |
| "here are my clips, find the round things" | circle lock on their footage | `images ./clips/ --anchor circle --ramp` (unlocked shots drop out) |
| "eyes aligned across these faces" | eye lock | `images ./photos/ --anchor face` |
| "face-locked supercut of one person across years" (MrBeast-style, ~35 talking-head clips, eyes pinned, 2–6 frame cuts) | eye lock on video, rush timing | `images --manifest m.json --anchor face --rush --no-labels --aspect 16:9` (see below) |
| "the word OPEN on real signs" | sign lock | `images make-sign OPEN` |
| "AI is coming for your job" as headlines | pages | `pages find "<sentence>"` |
| "Sam Altman on AGI", "every time someone says X" | video clips | `clips search` |
| "match the movement across clips", "the swing carries into the next shot", "everything moving left to right" | motion | `motion ./clips/ --match-speed` (see Mode 5) |

Don't ask which mode; say which one you picked and start.

### Face-locked supercut of one person across years

1. Gather 30–45 talking-to-camera video clips of the person, oldest first (one per year or video), plus one old webcam clip for the opening setup shot.
2. Write `m.json`: a list of `{"image": "clip.mp4", "start": 12.5, "label": "..."}` (`start` = seconds into the clip where they face the camera and talk). Put the setup shot first and give it a subtitle: `"caption": "if I don't have a million subscribers"`.
3. Run `python3 scripts/supercut.py images --manifest m.json --anchor face --rush --no-labels --aspect 16:9 --work work/face --out face.mp4` (add `--music track.mp3` to snap cuts to quarter beats, `--rush-open 2` to hold the opener longer, `--no-shrink` to skip the closing shrink, `--end-card "TEXT"` for a card after it).
4. Eyes are tracked on every frame and held at the same spot and size. A clip whose face isn't held through its first second (b-roll, other people) is dropped; read `dropped` in the output and `work/visual.check.json`, replace those clips and re-run. Check `contact_guides.jpg`.
5. `--rush` cuts in frames: a held opener, 6-5-4 then 2-3 frame cuts, a two-shot breath about 65% in, a held last face that shrinks into a thumbnail. Push-in is off on shots under 6 frames.

## Hard rules (never break these)

1. **Never put words in anyone's mouth.**
   - In **video clips**, use only COMPLETE statements, exactly as said, in one piece. Never join words or fragments from different moments into a new sentence, and never trim a sentence so its meaning flips (do not cut `"not"` out of `"I'm not worried"`).
   - In **pages & images**, the film is clearly a collage of different sources — never make one outlet look like it said something it did not.
2. **Keep it safe to share.** For page/image captures, never use a page whose visible context is about death, violence, war, crime, disasters, disease, or politics, even when the word is perfect. Prefer tech, design, film, culture, science, and business pages. `capture` flags sensitive pages (`FLAGGED`) and never auto-picks them; still read every page with your own eyes (`--allow-sensitive` only when the sentence itself is about such a subject, and say so).
3. **Attribution is always visible:** on-screen source labels (`channel · date` on clips, hostname on pages) AND `sources.md` with every URL (plus in/out timestamps on clips). Never hide both.
4. **Short excerpts only & rights reminder.** Aim for 5–20 s per clip (30–60 s total). Always remind the user once when handing over that they are responsible for the rights to what they publish.
5. **Free tools only.** No paid APIs, no browser cookies, no logins, no captcha bypass, no user-agent spoofing. Respect `robots.txt` and skip blocked/login-walled pages (Instagram usually needs a login — skip and say so).
6. **Clean up raw downloads safely.** Keep work in a work folder and move raw downloads to `~/.Trash` (`mv`, never `rm -rf`) when done.

Check tools first: `bash scripts/doctor.sh --mode video` (or `--mode text` for pages/images only). Ask nothing else up front — state the mode, aspect, and rhythm, then start.

### Quick-start workflow checklist
```text
[ ] 1. Check local tools (`bash scripts/doctor.sh --mode text|video`)
[ ] 2. Pick engine (`pages`, `images`, `clips`, or `mix`) + target aspect & BPM
[ ] 3. Gather real media (live Chromium pages, real sign photos via `images find`, or video clips) — NEVER paste fake text overlays onto photos
[ ] 4. Open & visually inspect `contact.jpg` / `contact_guides.jpg` / contact frames before final export
[ ] 5. Export MP4 + `sources.md` + editable Premiere/Resolve `.xml` (with beat/cut markers) and remind user of media rights
```

---

## Mode 1: Video clips (`"<person> on <topic>"`)

| Input | Default | Notes |
|---|---|---|
| subject + topic | required | `"Sam Altman"` + `"AGI"` |
| length | `45 s` | total of the clips; title and end cards add ~5 s |
| aspect | `16:9` | also `9:16` (blurred sides) or both |
| style | `glass` | Subtle caption style: `glass`, `chip`, `hype`, `quiet`, `karaoke`, `newsroom` |
| sources | youtube, x, web | `instagram` only if public without login |
| work folder | `./supercut-work/<slug>` | every script takes `--work W` |

1. **Search (or ingest local footage).**
   - Online: `python3 scripts/supercut.py clips search --work W --subject "Sam Altman" -n 8 "<q1>" "<q2>" ...` (plus `--url <link>` for X/web video posts).
   - **Your own footage (`--local`):** `python3 scripts/supercut.py clips search --work W --local ./raw-footage/ --channel "Podcast"` (works completely offline — `fetch-audio` and `fetch-segments` use `ffmpeg` directly, no `yt-dlp`).
2. **Shortlist (your judgement).** Keep 6–10 primary-source videos across 5+ different channels/venues; drop `dupe_of`, clip channels, reactions, AI voices, and videos over ~2 hours.
3. **Download audio & transcribe:**
   `python3 scripts/supercut.py clips fetch-audio --work W <id> <id> ...`
   `python3 scripts/supercut.py clips transcribe W/audio/<id>.m4a --out W/transcripts/<id>.json --vocab "Sam Altman, OpenAI, AGI"`
   (run sequentially; first run downloads local Whisper weights once, ~1.6 GB).
4. **Find moments (`--mode statement` or `--mode rapid`):**
   - Full statements (5–24 s, default): `python3 scripts/supercut.py clips find-moments --work W --terms "agi,artificial general intelligence,superintelligence"`
   - Rapid-fire phrase repetition (0.7–4.5 s punchy hits like *"every time someone says 'we're cooked'"*): `python3 scripts/supercut.py clips find-moments --work W --mode rapid --terms "we're cooked,cooked"`
   Read candidates with `before`/`after` in `W/moments.json`. Watch flags: `DEPENDENT`, `NEG`, `OPEN`.
5. **Pick moments (5–8 clips for statements, 8–20 for rapid)** in story order (*setup → escalation → closing line*), alternating venues/sources. Write `W/plan.json`:
   ```json
   {"title": "Sam Altman on AGI", "subject": "Sam Altman",
    "clips": [{"id": "5MWT_doo68k", "first_word": 3624, "last_word": 3659, "role": "setup", "why": "defines the term plainly"}]}
   ```
6. **Cut segments (720p + padding):**
   `python3 scripts/supercut.py clips fetch-segments --work W`
7. **Assemble & verify before rendering:**
   - `python3 scripts/supercut.py clips assemble --work W --aspect 16:9` (or `--aspect 9:16 --crop fill` for full-bleed face-centered Reels/Shorts, or `--crop blur` for 4:5 over blurred pillarbox)
   - `python3 scripts/supercut.py clips check clips --work W`
   - `python3 scripts/supercut.py clips check frames --work W` — **open every contact sheet and confirm the subject is speaking on screen** (not host/b-roll/slide).
   - `python3 scripts/supercut.py clips check waves --work W`
   - `python3 scripts/supercut.py clips check verify --work W` (transcribes finished clips and checks edge words against `plan.json`).
   Fix `plan.json` and loop until every check passes.
8. **Render:**
   `python3 scripts/supercut.py clips render --work W --aspect 16:9 --out <name> --style glass`
   (adds title card, per-clip source label, end card, and word-exact Subtle captions; pass `--captions off` if Subtle isn't installed). Verify with `python3 scripts/supercut.py clips check final W/out/<name>.16x9.mp4` and inspect frames.
9. **Timeline & sources:**
   `python3 scripts/supercut.py clips export-timeline --work W` (`.otio` + Premiere/Resolve `.xml`)
   `python3 scripts/supercut.py clips sources --work W` (`sources.md`).
10. **Clean up raw downloads:** `mv W/audio W/segments W/clips ~/.Trash/` (keep `W/out` and `sources.md`).

---

## Mode 2: Web pages & headlines (word-locked text match cut)

Every word of a sentence appears on a different real webpage/headline, locked to the exact same centre, baseline, and cap height (within 2 px), cut on the beat.

| Input | Default | Notes |
|---|---|---|
| sentence | required | 4–12 words work best |
| aspect | `9:16` | `9:16`, `16:9`, `1:1`, `4:5` |
| rhythm | `124 bpm` | pass `--music song.mp3` to lock cuts to a track's beats, or `--bpm <n>` |
| style | `outline` | `--highlight outline|marker|box|none` (never an underline), `--vignette none|dark|blur|both`, `--push`, `--paper`, `--grain`, `--color` |

1. **Ensure Chromium:** if `capture` reports no Chromium, run `uv run --with playwright python -m playwright install chromium-headless-shell` (or set `SUPERCUT_CHROMIUM`).
2. **Find 3–5 candidate pages per word (your craft).** Use web search first for big headlines (H1/H2) across varied type (serif newspaper, bold sans, all caps, monospace, light & dark sites; never two from the same host in a row). Save JSON `{"word": ["https://...", ...]}` and fill gaps with the free keyless finder (RSS feeds, HN, Wikipedia):
   `python3 scripts/supercut.py pages find "<sentence>" --work W --candidates mine.json`
   For **quote-card / multi-word headline highlight cuts** (Vox / documentary receipts), pass `--phrases` instead of splitting single words:
   `python3 scripts/supercut.py pages find --phrases "AI is eating software" "cut by cut" --work W --candidates mine.json`
3. **Capture & measure:**
   `python3 scripts/supercut.py pages capture --work W --aspect 9:16`
   Hides cookie banners via CSS, locates whole words or phrases in DOM (headlines first), measures ink + probe letter `"H"` for true baseline/cap height, re-renders at exact target scale as crisp vector text, skips blocked/captcha/robots-disallowed pages, and auto-picks varied light/dark candidates.
4. **Review candidates with your eyes (never skip):** open `W/candidates.jpg`. Re-pick any cookie wall, blank page, sensitive topic, wrong word, low-contrast, or visually repetitive shot:
   `python3 scripts/supercut.py pages pick --work W launch=2 cut#2=0`
5. **Check alignment & contrast:**
   `python3 scripts/supercut.py pages check --work W`
   Passes at ≤ 2 px drift and ≥ 0.30 contrast. Open `W/contact.jpg` and `W/contact_guides.jpg` and inspect every tile.
6. **Render (+ Premiere/Resolve XML):**
   `python3 scripts/supercut.py pages render --work W --out W/out/<name>.mp4 --bpm 124` (or `--music song.mp3`, `--step 2` for quote-card reading time).
   Writes MP4, `sources.md`, **and `<name>.xml`** (every aligned still on V1 at exact beat frames + audio on A1).

---

## Mode 3: Images & photos (Visual Match Cut + Real-Sign OCR)

1. **Real-world sign match cut in one command (`images make-sign` / `images find`)** — searches Wikimedia Commons, filters with Apple Vision OCR (preferred on macOS) or Tesseract for photos where the **physical sign** already contains the word, verifies full-bleed framing, and locks it dead-center:
   ```bash
   python3 scripts/supercut.py images find "CINEMA" --work W/cinema --count 9 --aspect 16:9
   python3 scripts/supercut.py images make-sign "CINEMA" --work W/cinema --out W/out/cinema.mp4 --aspect 16:9 --bpm 165 --flash
   ```
   **Never paste fake text stickers on top of unrelated photographs** — find real photographs containing the word in the world (`--anchor text --word "CINEMA"`).
2. **Visual Match Cut (`scripts/mc_visual.py`)** — lock faces/eyes, logos, products, or any object across a folder of photos or stills and cut on the beat:
   ```bash
   python3 scripts/supercut.py images ./photos/ --work W --out W/out/photos.mp4 --anchor auto --aspect 9:16 --bpm 124
   ```
   - `--anchor circle`: gradient-voted Hough circle detector locks round objects (cups, lenses, records, clocks, the Moon, the Sun, planets, wheels) to the same centre and diameter. Pick shots where the whole round rim is visible, not cut fruit or textured close-ups.
     - **Circle reels from found footage (the usual ask).** The fun of a circle match cut is the jump between unrelated worlds, so variety beats polish:
       1. **Brainstorm 20–30 subjects across at least five worlds**, never mostly one: kitchen (coffee cup from above, plate, pizza, donut, fried egg, soup bowl, orange or lemon slice, cake), street and machines (car tyre, manhole cover, steering wheel, bicycle wheel, washing machine door, ceiling fan, speaker cone, camera lens, roundabout from a drone), body (an eye close-up), music and play (vinyl record, drum, cymbal, basketball, dartboard, coin), sky and nature (full moon, sun, globe, sunflower, a tunnel). If they name a brand or product, lean the list toward its world and end on their shot.
       2. **Find the clips:** `python3 scripts/supercut.py images find-circles --work W "coffee cup top view" "car tire" "vinyl record spinning" "eye close up" ...`. It searches YouTube (Creative Commons only, no key) and Mixkit (free licence, no account), scans each clip for the moment where a clean circle holds (the same fit test that drops shots), and writes `W/manifest.json` with the source, licence and start time of each pick, plus `W/picks.jpg`. Some networks get YouTube's "sign in to confirm you're not a bot"; we never pass cookies, so it then searches Mixkit only and says so. Expect about two-thirds of subjects to find a clean circle; add more subjects rather than forcing misses.
       3. **Look at `picks.jpg`.** Drop repeats (two similar moons), burned-in text and logos. Order the rest for contrast: alternate worlds, colours, and light and dark; put the best shot last.
       4. **Render fast:** `python3 scripts/supercut.py images --manifest W/manifest.json --anchor circle --work W/cut --out W/out/circles.mp4 --aspect 9:16 --bpm 120 --ramp --no-labels --end-card "CIRCLES"`. `--ramp` opens on two slow shots so the eye learns the lock, then cuts on every beat and every half beat into a held last shot; with `--music song.mp3` the half beats snap to the track. 20+ shots is the sweet spot. Credits stay in `sources.md` (labels on screen are optional, `sources.md` never is).
     - **Video clips work too, and are the better choice for moving reels**: pass `.mp4/.mov/.webm/.ogv` files (or a folder) like images, with optional `start` (source seconds), `speed` (playback rate, for time-lapse) and `min_circle` (the circle is at least this share of the short side, e.g. `0.6` to lock a fan's rim instead of its hub) in the manifest: `[{"video": "moon.webm", "start": 2.0, "speed": 4, "label": "Moon · NASA LRO", "url": "…"}]`. Each clip's circle is tracked frame by frame (searched near the last frame's circle), smoothed so the lock doesn't jitter, and every frame is aligned to the ring. Each locked shot is also written to `work/aligned/NN.mp4`, and the Premiere/Resolve XML points at those moving clips. A clip is dropped if the circle isn't clean across its first second.
     - The ring size adapts: just big enough that every shot with real surroundings fills the frame (up to 95% of the short side). A shot on plain black or white may leave edges, since filled-in plain edges can't be seen; a shot that would need smeared, filled-in detail is dropped.
     - Other free sources if you hunt by hand: Wikimedia Commons video (check each licence; credit CC BY / BY-SA in sources.md) and NASA (public domain, but space only). Look at a frame of each clip first and skip burned-in captions or timestamps.
   - `--anchor text --word "WORD"`: finds the **actual physical word** inside real street signs, marquees, posters, or printed artifacts via Apple Vision OCR (preferred on macOS) or Tesseract and locks it dead-center across every photograph.
   - `--anchor face`: detects both pupils via macOS Vision (`scripts/vision-face/main.swift`), rotates eyes level with automatic corner-gap crop + border-pixel replication (zero black corner wedges), matches inter-pupillary distance, and locks the eye midpoint across every photo.
   - `--anchor box`: pass `--manifest items.json` with explicit `box: [x, y, w, h]` (normalized `0..1` or pixels) or `eyes: [[lx, ly], [rx, ry]]` so Claude can lock ANY object (coffee cup, phone, sneaker, doorway, logo).
   - `--anchor saliency` / `auto`: contrast + edge saliency lock when no face/box is given.
   - **A shot the lock can't find is dropped, never shown off-centre.** With `--anchor circle`, a shot whose detected ring doesn't sit on a real round edge (fit under 0.65: e.g. a patch of orange flesh, a dim brass compass) is left out; with `--anchor text`, a photo where OCR can't find the word; with `--anchor face`, a photo with no face. The run prints `dropped: <label> (why)` and lists them under `dropped` in `visual.check.json`. Replace them with better photos rather than forcing them in. `--keep-unlocked` keeps them (rarely what you want); a position given in the manifest (`circle`, `box`, `eyes`) is always trusted.
   - Outputs aligned frames, `contact.jpg` + `contact_guides.jpg` (cyan crosshairs), beat-synced MP4 (with optional `--flash` 1-frame cut flash, `--push`, `--grain`), `sources.md`, and **Premiere/Resolve `<out>.xml` with timeline cut markers**.
3. **OCR word lock inside a page/scan workflow:**
   ```bash
   python3 scripts/supercut.py pages image --work W --image page.png --word film --url "https://source.example"
   ```
   Uses Apple Vision on macOS (`scripts/vision-ocr/build.sh`), else Tesseract.

---

## Mode 4: Mixed-media cuts (`scripts/mc_mix.py`)

Combine headline match cuts, image flashes, spoken video clips, local B-roll, and title/chapter cards into one seamless `-16 LUFS` MP4 with **auto-ducked music** + merged `sources.md` + unified **Premiere/Resolve `.xml`**:

```bash
python3 scripts/supercut.py mix W/mix.json --work W/mix --out W/out/film.mp4 --music bed.mp3
```

`mix.json` lists `segments` of `type`: `"card"`, `"pages"`, `"images"`, `"clips"`, or `"video"` (with optional `start`/`end`, `sources`, and `has_speech: true|false` so the music bed automatically ducks `-12 dB` under speech and lifts during visual cuts).

---

## Mode 5: Motion match cuts (`scripts/mc_motion.py`)

Shape match cuts lock *what is in the frame*; motion match cuts carry *what is moving*. At every cut the moving subject of the next shot sits exactly where the last one was, at the same size, moving the same way at about the same speed, and the cut lands mid-action: a cheetah running left becomes a surfer running left becomes a skater, and the eye never has to look for where the movement went.

```bash
python3 scripts/supercut.py motion ./clips/ --work W/motion --out W/out/motion.mp4 --aspect 16:9 --bpm 120 --match-speed
python3 scripts/supercut.py motion --manifest W/clips.json --work W/motion --out W/out/motion.mp4 --music song.mp3 --match-speed --shots 12
```

- **Subjects, not pixels.** A small object detector (YOLOX-nano, Apache-2.0, ~4 MB, fetched once to `~/.cache/supercut`, no key) finds the people, animals and vehicles in every clip; optical flow, with the camera's own motion taken out, says how each one moves against its background. The subject is the one that moves most, followed frame to frame. A tracking shot of a runner reads as "runner moving right". Offline, it falls back to motion blobs (weaker: moving water and grass can win) and says so.
- **Clips without a clear moving subject are dropped** (a POV drive, a landscape, someone standing still, a close-up that fills the frame) and listed under `dropped`. Give it more clips than you need: from a pool it picks the best-matching chain of `--shots` (default 16) and the in-point of each, so 30–50 clips give it room.
- **Each cut is reframed.** Both sides of a cut get a zoom (1x to `--max-zoom`, default 1.6) and a centre so the two subjects meet on the same spot at the same size; within a shot the framing eases from its head keyframe to its tail keyframe. `--allow-flip` may mirror a clip to turn its direction (not with text, logos or faces you'd notice mirrored).
- `--match-speed` retimes shots (0.6x–1.8x) so the on-screen speed carries across the cut; the windows are re-picked at the retimed length, so the frames at the cut are the matched ones. `--keep-order` keeps your order and only picks in-points.
- **Footage that works:** one clear subject moving across the frame (side-on runners, animals, cyclists, skaters, cars passing a still camera, a camera tracking a subject). Search free sources with a dozen action phrases ("man running side view", "horse galloping", "dog running", "cyclist passing", "skateboarder", "cheetah running", …); Mixkit and YouTube Creative Commons need no key.
- **Check before handing over:** `motion.check.json` gives per cut the angle difference, on-screen speed and speed ratio, position gap, size ratio and `match`/`close`/`weak`. `motion_cuts.jpg` shows each cut as outgoing last frame | incoming first frame | the two blended, with the subject boxes and arrows; in the blend the two boxes should sit on top of each other. Replace the clips behind `weak` cuts.
- Outputs: MP4, `motion.check.json`, `motion_cuts.jpg`, `sources.md`, and a Premiere/Resolve `<out>.xml` (shots in `work/shots/`, already retimed, reframed and keyframed, with a marker per shot).

---

## Handover checklist

Always return:
- Paths to the rendered MP4(s), `sources.md`, contact sheet(s), and (for video clips) `.otio`/`.xml` timelines.
- What was cut (count of clips/pages/images and unique sources), anything re-picked or skipped (login walls, Instagram, blocked pages), and a one-line reminder that the user is responsible for the rights to what they publish.

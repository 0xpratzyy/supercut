"""Find real video moments where a round thing holds a clean circle, for the circle lock.

For each subject ("coffee cup top view", "car tyre", "vinyl record spinning"), search YouTube for Creative Commons
videos (no key, no login), scan a low-res copy for windows where a clean circle holds (the same fit test the
renderer uses to drop shots), and keep the best window per subject. The pick is fetched in HD and written to a
manifest that `supercut.py images --manifest` renders directly. Every pick keeps its channel, URL and licence.
"""
import json
import math
import re
import subprocess
import sys
import urllib.parse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mc_visual as V  # noqa: E402
from supercut_lib import ytdlp_base  # noqa: E402

CC_FILTER = "EgIwAQ%3D%3D"  # YouTube search filter: Creative Commons only
SCAN_FPS = 3
SCAN_SECONDS = 75
MIN_FIT = 0.72
MIN_FRAC, MAX_FRAC = 0.32, 0.97
MIN_WINDOW = 1.0  # seconds


def search(query, n=6, max_dur=900, cc=True):
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query}) + (f"&sp={CC_FILTER}" if cc else "")
    r = subprocess.run(ytdlp_base() + ["--flat-playlist", "--playlist-end", str(n * 2), "--print",
                                       "%(id)s\t%(duration)s\t%(channel)s\t%(title)s", url],
                       capture_output=True, text=True)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not re.fullmatch(r"[\w-]{11}", parts[0]):
            continue
        try:
            dur = float(parts[1])
        except ValueError:
            continue  # live streams and shorts without a duration
        if 3 <= dur <= max_dur:
            out.append({"id": parts[0], "dur": dur, "channel": parts[2], "title": parts[3]})
        if len(out) >= n:
            break
    return out


STOP = {"a", "an", "the", "of", "on", "in", "top", "view", "close", "up", "closeup", "shot", "spinning", "macro", "aerial", "drone", "4k", "hd", "slow", "motion"}
MIXKIT_UA = {"User-Agent": "supercut/1.0 (+https://github.com/0xpratzyy/supercut)"}


def mixkit_search(query, n=6):
    """Mixkit (free licence: commercial use, no attribution, no account): its tag pages are the search. Try the whole
    phrase as a tag, then each content word, and keep clips whose title shares a word with the query."""
    import urllib.request
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower())]
    content = [w for w in words if w not in STOP] or words
    tags = ["-".join(words), "-".join(content)] + content
    seen, out = set(), []
    for tag in dict.fromkeys(tags):
        try:
            req = urllib.request.Request(f"https://mixkit.co/free-stock-video/{tag}/", headers=MIXKIT_UA)
            page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
        except Exception:
            continue
        for slug, vid in re.findall(r'href="/free-stock-video/([a-z0-9-]+)-(\d+)/"', page):
            if vid in seen:
                continue
            seen.add(vid)
            title_words = set(slug.split("-"))
            rel = sum(1 for w in content if w in title_words or w.rstrip("s") in title_words)
            if rel:
                out.append({"id": f"mixkit-{vid}", "mixkit": vid, "dur": 0.0, "channel": "Mixkit", "title": slug.replace("-", " "), "rel": rel})
        if len(out) >= n * 2:
            break
    out.sort(key=lambda c: -c["rel"])
    return out[:n]


def mixkit_fetch(vid, dest, height):
    import urllib.request
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    for h in ([360] if height <= 360 else [1080, 720] if height >= 1080 else [720]):
        try:
            req = urllib.request.Request(f"https://assets.mixkit.co/videos/{vid}/{vid}-{h}.mp4", headers=MIXKIT_UA)
            data = urllib.request.urlopen(req, timeout=120).read()
        except Exception:
            continue
        if len(data) > 10000:
            dest.write_bytes(data)
            return dest
    return None


def youtube_ok():
    """YouTube asks some networks to sign in ("confirm you're not a bot"); we never pass cookies, so skip it there."""
    r = subprocess.run(ytdlp_base() + ["--simulate", "-q", "-f", "worst", "https://www.youtube.com/watch?v=jNQXAC9IVRw"], capture_output=True, text=True)
    return r.returncode == 0


def fetch(vid, dest, height, end):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    fmt = f"bv*[height<={height}][ext=mp4]/bv*[height<={height}]/b[height<={height}]"
    tmpl = str(dest.with_suffix("")) + ".%(ext)s"
    subprocess.run(ytdlp_base() + ["-q", "-f", fmt, "--download-sections", f"*0-{int(math.ceil(end))}",
                                   "-o", tmpl, f"https://www.youtube.com/watch?v={vid}"], capture_output=True)
    hits = sorted(dest.parent.glob(dest.stem + ".*"))
    hits = [h for h in hits if h.suffix in (".mp4", ".webm", ".mkv")]
    if not hits:
        return None
    if hits[0] != dest:
        hits[0].rename(dest)
    return dest


def scan(path, seconds=SCAN_SECONDS):
    """Windows [start, end) where a clean circle holds: fit >= MIN_FIT, fully inside, a usable size."""
    _, _, dur = V.probe_video(path)
    dur = min(dur or 0.0, seconds)
    if dur < MIN_WINDOW:
        return []
    frames = V.read_frames(path, 0, dur, SCAN_FPS, max_side=480)
    rows = []
    for im in frames:
        W, H = im.size
        cx, cy, d = V.detect_circle(im)
        f = V.circle_fit(im, cx, cy, d)
        r = d / 2.0
        inside = cx - r >= 0 and cy - r >= 0 and cx + r <= W and cy + r <= H
        frac = d / min(W, H)
        rows.append((f, frac, f >= MIN_FIT and inside and MIN_FRAC <= frac <= MAX_FRAC, (cx / W, cy / H, frac)))
    wins, s = [], None
    for i, row in enumerate(rows + [(0, 0, False, None)]):
        if row[2] and s is None:
            s = i
        elif not row[2] and s is not None:
            if (i - s) / SCAN_FPS >= MIN_WINDOW:
                fits = sorted(rows[k][0] for k in range(s, i))
                wins.append({"start": round(s / SCAN_FPS, 2), "end": round(i / SCAN_FPS, 2), "fit": round(fits[len(fits) // 2], 3),
                             "frac": round(rows[s][1], 2), "frame": s})
            s = None
    return wins


def score(w):
    # clean ring first, then a window long enough to hold a beat, then a big circle (more pixels after the lock)
    return w["fit"] + 0.04 * min(w["end"] - w["start"], 3.0) + 0.15 * min(w["frac"], 0.8)


def find_subject(subject, work, label=None, candidates=4, hd=1080, cc=True, sources=("youtube", "mixkit")):
    work = Path(work)
    tried = []
    best = None
    pool = []
    for src in sources:
        if src == "youtube":
            pool += [{**c, "src": "youtube"} for c in search(subject, n=candidates, cc=cc)]
        elif src == "mixkit":
            pool += [{**c, "src": "mixkit"} for c in mixkit_search(subject, n=candidates)]
    for c in pool:
        if best and best[1]["fit"] >= 0.9 and best[1]["end"] - best[1]["start"] >= 1.5:
            break  # good enough, save the downloads
        if c["src"] == "mixkit":
            scan_path = mixkit_fetch(c["mixkit"], work / "scan" / f"{c['id']}.mp4", 360)
        else:
            scan_path = fetch(c["id"], work / "scan" / f"{c['id']}.mp4", 360, min(c["dur"], SCAN_SECONDS))
        if not scan_path:
            tried.append({**c, "why": "download failed"})
            continue
        try:
            wins = scan(scan_path)
        except Exception as e:  # unreadable stream
            tried.append({**c, "why": f"scan failed: {e}"})
            continue
        if not wins:
            tried.append({**c, "why": "no clean circle"})
            continue
        w = max(wins, key=score)
        tried.append({**c, "why": f"window {w['start']}-{w['end']}s fit {w['fit']}"})
        if best is None or score(w) > score(best[1]):
            best = (c, w)
    if not best:
        return {"subject": subject, "pick": None, "tried": tried}
    c, w = best
    start = w["start"] + min(0.3, (w["end"] - w["start"]) * 0.15)
    if c["src"] == "mixkit":
        hd_path = mixkit_fetch(c["mixkit"], work / "clips" / f"{c['id']}.mp4", hd)
        url, lic = f"https://mixkit.co/free-stock-video/{c['title'].replace(' ', '-')}-{c['mixkit']}/", "Mixkit Free License"
    else:
        hd_path = fetch(c["id"], work / "clips" / f"{c['id']}.mp4", hd, min(c["dur"], w["end"] + 1.0))
        url, lic = f"https://www.youtube.com/watch?v={c['id']}&t={int(start)}s", ("CC BY (YouTube)" if cc else "check rights")
    if not hd_path:
        return {"subject": subject, "pick": None, "tried": tried + [{**c, "why": "HD download failed"}]}
    # the scan copy and the HD copy can differ in frame timing; the renderer re-finds the circle at `start` anyway
    item = {"video": str(hd_path), "start": round(start, 2), "label": label or subject.title(), "url": url, "channel": c["channel"],
            "title": c["title"], "license": lic, "window": [w["start"], w["end"]], "fit": w["fit"]}
    return {"subject": subject, "pick": item, "tried": tried}


def strip(picks, out):
    """One frame per pick, for a quick look before rendering."""
    tiles = []
    for p in picks:
        try:
            im = V.read_frames(p["video"], p["start"] + 0.4, 0.1, 10, max_side=360)[0]
        except Exception:
            continue
        im.thumbnail((320, 320))
        t = Image.new("RGB", (320, 200), (12, 12, 13))
        t.paste(im, ((320 - im.width) // 2, (180 - im.height) // 2))
        ImageDraw.Draw(t).text((6, 184), f"{p['label'][:30]}  fit {p['fit']}", fill=(242, 243, 244))
        tiles.append(t)
    if not tiles:
        return None
    cols = 5
    rows = math.ceil(len(tiles) / cols)
    sheet = Image.new("RGB", (cols * 320, rows * 200), (12, 12, 13))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * 320, (i // cols) * 200))
    sheet.save(out, quality=85)
    return out


def _job(args):
    return find_subject(*args)


def find_circle_clips(subjects, work, candidates=4, hd=1080, cc=True, jobs=4, sources=("youtube", "mixkit")):
    """subjects: list of search phrases or (phrase, label) pairs. Returns manifest items, one per subject found."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    sources = tuple(sources)
    if "youtube" in sources and not youtube_ok():
        print("youtube: this network is asked to sign in, and supercut never uses cookies; searching the other sources", file=sys.stderr)
        sources = tuple(x for x in sources if x != "youtube")
    pairs = [(s, None) if isinstance(s, str) else tuple(s) for s in subjects]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        results = list(ex.map(_job, [(q, str(work), lab, candidates, hd, cc, sources) for q, lab in pairs]))
    picks = [r["pick"] for r in results if r["pick"]]
    (work / "manifest.json").write_text(json.dumps(picks, indent=1))
    (work / "find-report.json").write_text(json.dumps(results, indent=1))
    strip(picks, work / "picks.jpg")
    for r in results:
        print(("found  " if r["pick"] else "missed ") + r["subject"] + (f"  ({r['pick']['channel']}, fit {r['pick']['fit']})" if r["pick"] else ""), file=sys.stderr)
    return {"manifest": str(work / "manifest.json"), "found": len(picks), "subjects": len(pairs), "strip": str(work / "picks.jpg"), "sources": list(sources)}

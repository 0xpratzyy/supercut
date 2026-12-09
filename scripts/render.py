#!/usr/bin/env python3
"""Final render: title card + source labels + end card (Remotion), then captions (Subtle engine).

    python3 scripts/render.py --work W --aspect 16:9|9:16 --out NAME [--style glass] [--captions on|off]

Steps: render the overlay layer from timeline.json -> composite it over [title card | base video | end card] with ffmpeg ->
caption the result with Subtle (words come from the planned transcript, never from a new guess) -> W/out/NAME.<aspect>.mp4.
Subtle is found at $SUBTLE_DIR, ../subtle, or ~/.claude/skills/subtle.
"""
import argparse
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import *  # noqa

HERE = Path(__file__).resolve().parent


def caption_words(t):
    """Words for Subtle: exactly the planned source words, retimed onto the final timeline (title card offset added)."""
    off = round(t["title_s"] * 1000)
    words = []
    for c in t["clips"]:
        for w in c["words"]:
            words.append({"text": w["text"], "startMs": w["startMs"] + off, "endMs": w["endMs"] + off, "prob": w.get("prob", 0.9)})
    total = round((t["title_s"] + t["duration"] + t["end_s"]) * 1000)
    return {"version": 1, "source": {"sha256": hashlib.sha256(json.dumps(words).encode()).hexdigest(), "durationMs": total, "fps": t["fps"],
                                     "width": t["width"], "height": t["height"]}, "language": "en", "model": "supercut-plan", "words": words}


def split_pages(cap, boundaries_ms):
    """No caption page may straddle the cut between two clips: split any page that holds words from both sides."""
    out = []
    for page in cap["pages"]:
        words = page["words"]
        cuts = [b for b in boundaries_ms if words[0]["startMs"] < b <= words[-1]["startMs"]]
        if not cuts:
            out.append(page)
            continue
        groups, cur = [], [words[0]]
        for w in words[1:]:
            if any(cur[-1]["startMs"] < b <= w["startMs"] for b in cuts):
                groups.append(cur)
                cur = []
            cur.append(w)
        groups.append(cur)
        for i, g in enumerate(groups):
            end = page["endMs"] if i == len(groups) - 1 else min(page["endMs"], next(b for b in cuts if g[-1]["startMs"] < b))
            start = page["startMs"] if i == 0 else g[0]["startMs"]
            out.append({**page, "startMs": start, "endMs": end, "words": [{**w, "line": 0} for w in g] if i else g})
    cap["pages"] = out
    return cap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--aspect", default="16:9", choices=sorted(CANVAS))
    ap.add_argument("--out", default="supercut")
    ap.add_argument("--style", default="glass", help="a Subtle caption style (glass, chip, hype, quiet, karaoke, ...)")
    ap.add_argument("--captions", default="on", choices=["on", "off"])
    ap.add_argument("--emphasis", default="auto", choices=["auto", "numbers", "off"])
    a = ap.parse_args()
    work = workdir(a.work)
    tag = a.aspect.replace(":", "x")
    tpath = work / "out" / f"timeline.{tag}.json"
    t = read_json(tpath)
    overlay = work / "out" / f"overlay.{tag}.mov"
    print("rendering overlay (title card, labels, end card)...")
    run(["node", ROOT / "template" / "render.mjs", "--timeline", tpath, "--out", overlay])
    cw, ch = t["width"], t["height"]
    base = t["base"]
    labelled = work / "out" / f"labelled.{tag}.mp4"
    ts, es = t["title_s"], t["end_s"]
    fc = (f"color=c=0x0C0C0D:s={cw}x{ch}:r={FPS}:d={ts}[t];color=c=0x0C0C0D:s={cw}x{ch}:r={FPS}:d={es}[e];"
          f"[t][0:v][e]concat=n=3:v=1:a=0[bg];[bg][1:v]overlay=format=auto,format=yuv420p[v];"
          f"anullsrc=r=48000:cl=stereo:d={ts}[ta];anullsrc=r=48000:cl=stereo:d={es}[ea];[ta][0:a][ea]concat=n=3:v=0:a=1[a]")
    run(["ffmpeg", "-v", "error", "-y", "-i", base, "-i", overlay, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
         "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", labelled])
    final = work / "out" / f"{a.out}.{tag}.mp4"
    if a.captions == "off":
        shutil.copyfile(labelled, final)
    else:
        sub = find_subtle()
        if not sub:
            die("Subtle (the captions engine) was not found. Install it next to this folder (git clone the subtle repo) or set SUBTLE_DIR, or pass --captions off")
        wjson = work / "out" / f"words.{tag}.json"
        write_json(wjson, caption_words(t))
        print("captioning with Subtle...")
        common = ["--words", wjson, "--style", a.style, "--emphasis", a.emphasis, "--work", work / "out" / f"subtle.{tag}"]
        # 1. group the words into pages, 2. split any page that straddles a clip boundary, 3. render from the fixed pages
        run([sys.executable, sub / "scripts" / "subtle.py", labelled, *common, "--stop-after", "group"], check=False)
        capf = work / "out" / f"subtle.{tag}" / "captions.json"
        if capf.exists():
            cap = read_json(capf)
            bounds = [round((c["tl_in"] + t["title_s"]) * 1000) for c in t["clips"][1:]]
            write_json(capf, split_pages(cap, bounds))
            common = ["--captions", capf, "--style", a.style, "--work", work / "out" / f"subtle.{tag}"]
        r = run([sys.executable, sub / "scripts" / "subtle.py", labelled, *common, "--out", final], check=False)
        print(r.stdout[-1500:])
        if not final.exists():
            die("Subtle did not produce a video:\n" + (r.stderr or "")[-1500:])
    print("final:", final)


if __name__ == "__main__":
    main()

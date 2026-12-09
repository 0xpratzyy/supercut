#!/usr/bin/env python3
"""Download ONLY the needed segments (<=720p) listed in plan.json, with padding either side.

    python3 scripts/fetch-segments.py --work W [--plan W/plan.json] [--pad 2.5] [--height 720]

plan.json: {"title","subject","clips":[{"id","first_word","last_word","role","why"}]}
Writes W/segments/NN_<id>.mp4 and W/segments/NN.json (the segment's start offset in the source). Nothing else is downloaded.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import load_transcript, read_json, run, write_json, workdir, ytdlp_base, die, probe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--plan")
    ap.add_argument("--pad", type=float, default=2.5)
    ap.add_argument("--height", type=int, default=720)
    a = ap.parse_args()
    work = workdir(a.work)
    plan = read_json(a.plan or work / "plan.json")
    cands = {c["id"]: c for c in read_json(work / "candidates.json")["candidates"]}
    for n, clip in enumerate(plan["clips"]):
        tr = load_transcript(work, clip["id"])
        W = tr["words"]
        s = max(0.0, W[clip["first_word"]]["start"] - a.pad)
        e = min(tr["duration"], W[clip["last_word"]]["end"] + a.pad)
        out = work / "segments" / f"{n:02d}_{clip['id']}.mp4"
        meta_p = work / "segments" / f"{n:02d}.json"
        if out.exists() and meta_p.exists() and read_json(meta_p).get("src_start") == round(s, 3) and read_json(meta_p).get("src_end") == round(e, 3):
            print("have", out.name)
            continue
        for stale in (out, meta_p, work / "segments" / f"{n:02d}.words.json", work / "segments" / f"{n:02d}.m4a"):
            if stale.exists():
                stale.unlink()
        c = cands.get(clip["id"])
        local_p = c.get("local_path") if c else None
        if local_p and Path(local_p).exists():
            r = run(["ffmpeg", "-v", "error", "-y", "-ss", f"{s:.3f}", "-t", f"{max(0.1, e - s):.3f}", "-i", str(local_p),
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=False)
        else:
            url = c["url"] if c else clip["id"]
            fmt = f"bv*[height<={a.height}]+ba[language^=en]/bv*[height<={a.height}]+ba/b[height<={a.height}]/b"
            r = run(ytdlp_base() + ["-f", fmt, "--download-sections", f"*{s:.2f}-{e:.2f}", "--force-keyframes-at-cuts",
                                    "--merge-output-format", "mp4", "--no-playlist", "-o", str(out), url], check=False)
        if not out.exists():
            die(f"segment {n} ({clip['id']}) failed: {(r.stderr or '')[-300:]}")
        write_json(meta_p, {"id": clip["id"], "offset": round(s, 3), "src_start": round(s, 3), "src_end": round(e, 3), **probe(out)})
        print(f"ok {out.name} {s:.1f}-{e:.1f}s of source, {probe(out)['width']}x{probe(out)['height']}")


if __name__ == "__main__":
    main()

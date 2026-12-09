#!/usr/bin/env python3
"""Download low-bitrate audio only (small and fast) for shortlisted videos.

    python3 scripts/fetch-audio.py --work W ID_OR_URL [ID_OR_URL ...]
IDs are looked up in W/candidates.json to get the URL. Writes W/audio/<id>.m4a.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import read_json, run, workdir, ytdlp_base, die


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    work = workdir(a.work)
    cands = {c["id"]: c for c in read_json(work / "candidates.json")["candidates"]} if (work / "candidates.json").exists() else {}
    for item in a.ids:
        c = cands.get(item)
        url, vid = (c["url"], item) if c else (item, item)
        out = work / "audio" / f"{vid}.m4a"
        if out.exists():
            print("have", vid)
            continue
        local_p = c.get("local_path") if c else (item if Path(item).exists() else None)
        if local_p:
            r = run(["ffmpeg", "-v", "error", "-y", "-i", str(local_p), "-vn", "-c:a", "aac", "-b:a", "64k", str(out)], check=False)
        else:
            r = run(ytdlp_base() + ["-f", "worstaudio[language^=en][abr>=40]/worstaudio[language^=en]/worstaudio[abr>=40]/worstaudio/worst", "-x", "--audio-format", "m4a", "--audio-quality", "5",
                                    "--no-playlist", "-o", str(work / "audio" / f"{vid}.%(ext)s"), url], check=False)
        print(("ok   " if out.exists() else "FAIL ") + vid, "" if out.exists() else (r.stderr or "")[-200:])


if __name__ == "__main__":
    main()

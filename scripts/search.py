#!/usr/bin/env python3
"""Find candidate videos for a subject + topic. Free, no login, no cookies.

    python3 scripts/search.py --work W "Sam Altman AGI interview" "Sam Altman superintelligence talk" --subject "Sam Altman" -n 12
    python3 scripts/search.py --work W --url https://x.com/user/status/123 --url https://www.youtube.com/watch?v=...

Writes W/candidates.json (ranked, re-uploads marked dupe_of) and prints a table. Claude shortlists from it.
Instagram and anything else that needs a login is recorded under "skipped" with the reason, never forced.
"""
import argparse
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import die, norm_word, probe, read_json, run, write_json, workdir, ytdlp_base
import datetime
import hashlib
import json

BAD = re.compile(r"\b(reaction|reacts?|compilation|clips?|shorts?|explained|ai voice|parody|top \d+|highlights|#shorts|analysis|breakdown|vs\.?|debate over|leaked|commentary|lyrics|edit)\b", re.I)
GOOD = re.compile(r"\b(interview|talk|podcast|keynote|conversation|testimony|fireside|summit|live|ted|episode|ep\.?|hearing|q&a|full)\b", re.I)


def tokens(s):
    return {t for t in (norm_word(w) for w in s.split()) if len(t) > 2}


def primary_score(c, subject):
    """Heuristic: is this likely the person's own talk or a long-form interview with them?"""
    s = 0.0
    title, chan = c.get("title", ""), c.get("channel", "") or ""
    subj = tokens(subject) if subject else set()
    if subj and subj & tokens(title):
        s += 1.0
    if subj and subj & tokens(chan):
        s += 1.5  # the person's own channel
    if GOOD.search(title):
        s += 1.0
    if BAD.search(title):
        s -= 2.5
    d = c.get("duration") or 0
    s += 1.0 if 480 <= d <= 7200 else (-1.5 if d and d < 120 else 0)
    v = c.get("views") or 0
    s += min(1.0, v / 1_000_000)
    return round(s, 2)


def mark_dupes(cands):
    """Re-uploads: same duration (+-4 s) and similar title. Keep the higher primary score."""
    cands.sort(key=lambda c: -c["primary_score"])
    kept = []
    for c in cands:
        for k in kept:
            if abs((k.get("duration") or 0) - (c.get("duration") or 0)) <= 4 and k.get("duration"):
                a, b = tokens(k["title"]), tokens(c["title"])
                if a and b and len(a & b) / len(a | b) >= 0.5:
                    c["dupe_of"] = k["id"]
                    break
        else:
            kept.append(c)
    return cands


def meta(url):
    r = run(ytdlp_base() + ["--skip-download", "--dump-single-json", "--no-playlist", url], check=False)
    if r.returncode != 0:
        err = (r.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
        return None, err[0][:200]
    d = json.loads(r.stdout)
    date = d.get("upload_date") or ""
    return {
        "id": d["id"], "extractor": d.get("extractor_key"), "url": d.get("webpage_url") or url,
        "title": d.get("title", ""), "channel": d.get("channel") or d.get("uploader") or "",
        "date": f"{date[:4]}-{date[4:6]}-{date[6:]}" if len(date) == 8 else "",
        "duration": d.get("duration"), "views": d.get("view_count"),
        "description": (d.get("description") or "")[:500].replace("\n", " "),
        "chapters": [{"title": c["title"], "start": c["start_time"]} for c in (d.get("chapters") or [])][:40],
    }, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("queries", nargs="*")
    ap.add_argument("--work", required=True)
    ap.add_argument("--subject", default="", help="the person's name, used to rank primary sources")
    ap.add_argument("-n", type=int, default=10, help="results per query")
    ap.add_argument("--url", action="append", default=[], help="a specific video or post URL (X, web page with video, Instagram...)")
    ap.add_argument("--local", action="append", default=[], help="local video/audio file or folder of raw footage (no YouTube needed)")
    ap.add_argument("--channel", default="", help="optional source label/channel name for --local files")
    ap.add_argument("--max-duration", type=int, default=7500, help="skip anything longer than this many seconds")
    a = ap.parse_args()
    work = workdir(a.work)
    urls, skipped = list(a.url), []
    for q in a.queries:
        r = run(ytdlp_base() + ["--flat-playlist", "--print", "%(url)s", f"ytsearch{a.n}:{q}"], check=False)
        urls += [u for u in r.stdout.split() if u.startswith("http")]
        if r.returncode != 0 and not r.stdout.strip():
            skipped.append({"query": q, "reason": (r.stderr or "search failed").strip()[-200:]})
    urls = list(dict.fromkeys(urls))
    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(meta, urls)) if urls else []
    cands = []
    for u, (m, err) in zip(urls, results):
        if m is None:
            reason = "needs a login (skipped, never forced)" if re.search(r"login|cookies|private|sign in", err, re.I) else err
            skipped.append({"url": u, "reason": reason})
        elif (m["duration"] or 0) > a.max_duration:
            skipped.append({"url": u, "reason": f"longer than {a.max_duration}s"})
        else:
            m["primary_score"] = primary_score(m, a.subject)
            cands.append(m)
    # Ingest local footage files/folders (editors' own camera roll, podcasts, interviews)
    media_exts = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".m4a", ".mp3", ".wav"}
    local_paths = []
    for raw in a.local:
        p = Path(raw).expanduser().resolve()
        if p.is_dir():
            local_paths += [c for c in sorted(p.iterdir()) if c.suffix.lower() in media_exts]
        elif p.exists():
            local_paths.append(p)
        else:
            skipped.append({"local": raw, "reason": "file not found"})
    for p in local_paths:
        try:
            info = probe(p)
        except Exception as e:
            skipped.append({"local": str(p), "reason": str(e)[:120]})
            continue
        vid = "loc-" + hashlib.sha1(str(p).encode()).hexdigest()[:8]
        dt = datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()
        chan = a.channel or p.parent.name or "Local"
        cands.append({
            "id": vid, "extractor": "local", "url": p.as_uri(), "local_path": str(p),
            "title": p.stem.replace("-", " ").replace("_", " "), "channel": chan,
            "date": dt, "duration": info["duration"], "views": None, "description": str(p),
            "chapters": [], "primary_score": 5.0,
        })
    cands = mark_dupes(cands)
    write_json(work / "candidates.json", {"subject": a.subject, "queries": a.queries, "candidates": cands, "skipped": skipped})
    print(f"{'id':12} {'score':>5} {'min':>4} {'date':10} {'channel':24} title")
    for c in cands:
        flag = f"  [dupe of {c['dupe_of']}]" if c.get("dupe_of") else ""
        print(f"{c['id']:12} {c['primary_score']:5} {int((c['duration'] or 0)/60):4} {c['date']:10} {c['channel'][:24]:24} {c['title'][:70]}{flag}")
    for s in skipped:
        print("skipped:", s)


if __name__ == "__main__":
    main()

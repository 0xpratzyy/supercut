#!/usr/bin/env python3
"""Search transcripts for the topic and rank COMPLETE statements. Claude reads the output and picks.

    python3 scripts/find-moments.py --work W --terms "AGI,artificial general intelligence" [--ids a,b] [--top 8] [--min 5 --max 24]

A moment is 1-3 whole sentences (never a fragment). Output W/moments.json and a readable list:
each moment has video id, first/last word index (what plan.json uses), start/end seconds, text, and flags:
  dependent_start  starts with a conjunction or a bare pronoun ("and", "but", "that", "it"): may lack its setup
  has_negation     contains not / never / no / n't: read the whole thing, make sure the cut keeps its context
  open_end         does not end in terminal punctuation
  likely_interviewer  has a question mark or addresses 'you/your': check who is speaking (transcripts have no speaker labels)
This script only finds and ranks. It cannot judge meaning, speaker or story: that is Claude's job (SKILL.md).
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import load_transcript, norm_word, read_json, write_json, fmt_ts, workdir

DEPENDENT = {"and", "but", "so", "because", "which", "that", "it", "this", "they", "he", "she", "or", "then", "also", "yeah", "well", "like", "right", "um", "uh", "its", "those", "these"}
NEG = re.compile(r"\b(not|never|no|none|nothing|nobody|cannot|can't|don't|doesn't|won't|isn't|aren't|wasn't|didn't|wouldn't|couldn't|shouldn't)\b|n't\b", re.I)
STRONG = re.compile(r"\b(i think|i believe|we will|will be|going to|i'm (very )?(excited|worried|confident)|i don't think|the most|never|everything|a lot|biggest|real|actually|important|different|surprising|define|means|by \d{4}|years)\b", re.I)
FIRST = re.compile(r"\b(i think|i believe|i don't think|i'm|i am|i've|i would|i'd|we're|we are|we will|we've|my |our )\b", re.I)
ASKING = re.compile(r"\?|\b(your|you've|you are|you're|do you|are you|can you|would you|thank you|welcome|tell us|tell me)\b", re.I)
FILLER = re.compile(r"\b(um|uh|you know|kind of|sort of|i mean)\b", re.I)


def score(text, terms, dur, lo, hi):
    tl = text.lower()
    hits = sum(tl.count(t) for t in terms)
    if not hits:
        return 0.0
    s = 2.0 * min(hits, 3)
    s += 0.7 * min(len(STRONG.findall(text)), 3)
    s -= 0.8 * len(FILLER.findall(text))
    s += 0.8 * min(len(FIRST.findall(text)), 2)  # first person: the subject speaking about their own view
    s -= 1.2 * min(len(ASKING.findall(text)), 3)  # questions and "your/you" address: probably the interviewer
    mid = (lo + hi) / 2
    s -= abs(dur - mid) / (hi - lo) * 2.0  # prefer the middle of the allowed length
    return round(s, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--terms", required=True, help="comma-separated words or phrases that mark the topic")
    ap.add_argument("--ids", help="comma-separated video ids (default: every transcript in the work folder)")
    ap.add_argument("--top", type=int, default=8, help="moments to keep per video")
    ap.add_argument("--mode", choices=["statement", "rapid"], default="statement",
                    help="statement: 5-24s complete thoughts; rapid: 0.8-4.5s punchy phrase/catchphrase hits")
    ap.add_argument("--min", type=float, default=None, dest="lo")
    ap.add_argument("--max", type=float, default=None, dest="hi")
    a = ap.parse_args()
    lo = a.lo if a.lo is not None else (0.7 if a.mode == "rapid" else 5.0)
    hi = a.hi if a.hi is not None else (4.5 if a.mode == "rapid" else 24.0)
    work = workdir(a.work)
    terms = [t.strip().lower() for t in a.terms.split(",") if t.strip()]
    ids = a.ids.split(",") if a.ids else sorted(p.stem for p in (work / "transcripts").glob("*.json"))
    meta = {}
    if (work / "candidates.json").exists():
        meta = {c["id"]: c for c in read_json(work / "candidates.json")["candidates"]}
    out = []
    for vid in ids:
        tr = load_transcript(work, vid)
        S, W = tr["sentences"], tr["words"]
        found = []
        if a.mode == "rapid":
            # Rapid-fire phrase hits: tight natural clause around each matching phrase (0.7-4.5s)
            norm_words = [norm_word(w["text"]) for w in W]
            term_tokens = [[norm_word(x) for x in t.split() if norm_word(x)] for t in terms]
            term_tokens = [tt for tt in term_tokens if tt]
            for k in range(len(W)):
                for tt in term_tokens:
                    if k + len(tt) <= len(W) and norm_words[k:k + len(tt)] == tt:
                        # Expand to nearest clause punctuation or brief pause, keeping the phrase natural & complete
                        i0, i1 = k, k + len(tt) - 1
                        while i0 > 0 and (W[k]["start"] - W[i0 - 1]["start"]) < 1.2:
                            prev = W[i0 - 1]["text"]
                            if prev.rstrip("\"'”’)").endswith((".", "?", "!", ",", ";", "—")) or (W[i0]["start"] - W[i0 - 1]["end"]) > 0.35:
                                break
                            i0 -= 1
                        while i1 + 1 < len(W) and (W[i1 + 1]["end"] - W[k + len(tt) - 1]["end"]) < 1.2:
                            cur_t = W[i1]["text"]
                            if cur_t.rstrip("\"'”’)").endswith((".", "?", "!", ",", ";", "—")) or (W[i1 + 1]["start"] - W[i1]["end"]) > 0.35:
                                break
                            i1 += 1
                        start, end = W[i0]["start"], W[i1]["end"]
                        dur = end - start
                        if dur < lo or dur > hi:
                            continue
                        text = " ".join(w["text"] for w in W[i0:i1 + 1])
                        sc = score(text, terms, dur, lo, hi) + 1.5
                        first = norm_word(W[i0]["text"])
                        found.append({
                            "id": vid, "first_word": i0, "last_word": i1, "start": round(start, 2), "end": round(end, 2),
                            "dur": round(dur, 1), "score": round(sc, 2), "text": text, "mode": "rapid",
                            "before": " ".join(w["text"] for w in W[max(0, i0 - 8):i0]),
                            "after": " ".join(w["text"] for w in W[i1 + 1:min(len(W), i1 + 9)]),
                            "dependent_start": first in DEPENDENT, "has_negation": bool(NEG.search(text)),
                            "open_end": not W[i1]["text"].rstrip("\"'”’)").endswith((".", "?", "!", "…")),
                            "likely_interviewer": bool(ASKING.search(text)), "min_prob": min(w["prob"] for w in W[i0:i1 + 1]),
                        })
        else:
            for i in range(len(S)):
                for j in range(i, min(i + 3, len(S))):
                    i0, i1 = S[i]["i0"], S[j]["i1"]
                    start, end = W[i0]["start"], W[i1]["end"]
                    dur = end - start
                    if dur < lo or dur > hi:
                        continue
                    if any(W[k + 1]["start"] - W[k]["end"] > 2.5 for k in range(i0, i1)):
                        continue  # a long silence inside: probably two separate moments
                    text = " ".join(w["text"] for w in W[i0:i1 + 1])
                    sc = score(text, terms, dur, lo, hi)
                    if sc <= 0:
                        continue
                    first = norm_word(W[i0]["text"])
                    found.append({
                        "id": vid, "first_word": i0, "last_word": i1, "start": round(start, 2), "end": round(end, 2),
                        "dur": round(dur, 1), "score": sc, "text": text, "mode": "statement",
                        "before": S[i - 1]["text"] if i > 0 else "", "after": S[j + 1]["text"] if j + 1 < len(S) else "",
                        "dependent_start": first in DEPENDENT, "has_negation": bool(NEG.search(text)),
                        "open_end": not W[i1]["text"].rstrip("\"'”’)").endswith((".", "?", "!", "…")),
                        "likely_interviewer": bool(ASKING.search(text)), "min_prob": min(w["prob"] for w in W[i0:i1 + 1]),
                    })
        found.sort(key=lambda m: -m["score"])
        kept = []
        for m in found:  # drop overlaps, best first
            if all(m["end"] <= k["start"] or m["start"] >= k["end"] for k in kept):
                kept.append(m)
            if len(kept) >= a.top:
                break
        out += kept
    out.sort(key=lambda m: -m["score"])
    write_json(work / "moments.json", {"terms": terms, "moments": out})
    for n, m in enumerate(out):
        c = meta.get(m["id"], {})
        flags = " ".join(f for f, on in (("DEPENDENT", m["dependent_start"]), ("NEG", m["has_negation"]), ("OPEN", m["open_end"]), ("ASKS/YOU", m["likely_interviewer"])) if on)
        print(f"#{n:02d} {m['id']} [{c.get('channel', '?')}, {c.get('date', '?')}] words {m['first_word']}-{m['last_word']} {fmt_ts(m['start'])}-{fmt_ts(m['end'])} ({m['dur']}s) score {m['score']} {flags}")
        print(f"    {m['text']}\n")


if __name__ == "__main__":
    main()

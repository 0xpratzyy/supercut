#!/usr/bin/env python3
"""Checks. Claude runs these and LOOKS at what they write.

    python3 scripts/check.py clips   --work W [--aspect 16:9]   numbers: loudness, cut energy, sentence boundaries, captions == transcript
    python3 scripts/check.py frames  --work W [--aspect 16:9]   one contact sheet per clip (speaker check) -> W/out/check/frames-NN.jpg
    python3 scripts/check.py waves   --work W [--aspect 16:9]   waveform picture per clip with word edges -> W/out/check/wave-NN.png
    python3 scripts/check.py verify  --work W [--aspect 16:9]   re-transcribe each finished clip and compare with the plan (clipped / leaked words)
    python3 scripts/check.py final   VIDEO                      duration, resolution, loudness of the finished file
Exit code 1 when a hard check fails.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import *  # noqa


def cmd_clips(a):
    work = workdir(a.work)
    tag = a.aspect.replace(":", "x")
    t = read_json(work / "out" / f"timeline.{tag}.json")
    bad, warn = [], []
    lufs = []
    chans = set()
    for c in t["clips"]:
        tr = load_transcript(work, c["id"])
        W, S = tr["words"], tr["sentences"]
        n = c["n"]
        chans.add(c["channel"])
        # complete statement: starts where a sentence starts, ends where a sentence ends
        starts = {s["i0"] for s in S}
        ends = {s["i1"] for s in S}
        if c["words"][0]["text"][:1].islower() and c["words"][0]["text"] not in ("i", "iPhone"):
            warn.append(f"clip {n}: starts with a lowercase word ('{c['words'][0]['text']}'): make sure it is not the tail of the previous sentence")
        if c["first_word"] not in starts:
            bad.append(f"clip {n}: does not start at a sentence start")
        if c["last_word"] not in ends:
            bad.append(f"clip {n}: does not end at a sentence end")
        # captions == source transcript, word for word
        src = [w["text"] for w in W[c["first_word"]:c["last_word"] + 1]]
        cap = [w["text"] for w in c["words"]]
        if src != cap:
            bad.append(f"clip {n}: caption words differ from the source transcript")
        if c["text"] != " ".join(src):
            bad.append(f"clip {n}: stored text differs from the transcript")
        if c["lufs_out"] is not None:
            lufs.append(c["lufs_out"])
        for k, name in (("cut_in_db", "in"), ("cut_out_db", "out")):
            if c[k] > -34:
                warn.append(f"clip {n}: cut {name} point sits in sound ({c[k]} dB); listen for a clipped or leaking word")
        # sound under every caption word: catches a clipped tail, a wrong offset, or audio that stops early
        env = envelope_db(pcm(c["clip_file"]))
        floor = noise_floor(env)
        t0 = c["tl_in"]
        silent = [w["text"] for w in c["words"]
                  if max(env[max(0, int((w["startMs"] / 1000 - t0) * 100)):max(1, int((w["endMs"] / 1000 - t0) * 100))] or [-90]) < max(floor + 6, -55)]
        if silent:
            bad.append(f"clip {n}: no sound under caption words {silent[:6]} (clipped audio or wrong offset)")
        if c["match"] < 0.9:
            warn.append(f"clip {n}: segment matched only {c['match']:.0%} of the planned words")
        if not c["url"] or not c["label"]:
            bad.append(f"clip {n}: missing source URL or label")
        print(f"clip {n}: {c['dur']:5.1f}s  {c['lufs_out']} LUFS  in {c['cut_in_db']} dB out {c['cut_out_db']} dB  [{c['label']}]  {c['text'][:70]}...")
    if lufs and max(lufs) - min(lufs) > 1.5:
        bad.append(f"loudness spread {max(lufs) - min(lufs):.1f} LU (> 1.5)")
    print(f"clips: {len(t['clips'])}, distinct channels: {len(chans)}, content {t['duration']:.1f}s, total {t['title_s'] + t['duration'] + t['end_s']:.1f}s")
    for w in warn:
        print("WARN", w)
    for b in bad:
        print("FAIL", b)
    sys.exit(1 if bad else 0)


def cmd_frames(a):
    work = workdir(a.work)
    tag = a.aspect.replace(":", "x")
    t = read_json(work / "out" / f"timeline.{tag}.json")
    out = work / "out" / "check"
    out.mkdir(exist_ok=True)
    for c in t["clips"]:
        f = c["clip_file"]
        d = c["dur"]
        # 6 frames spread over the clip, tiled 3x2
        vf = f"fps=6/{d:.3f},scale=640:-2,tile=3x2:padding=4:color=black"
        run(["ffmpeg", "-v", "error", "-y", "-i", f, "-vf", vf, "-frames:v", "1", "-update", "1", out / f"frames-{c['n']:02d}.jpg"])
        print(out / f"frames-{c['n']:02d}.jpg", c["label"])


def cmd_waves(a):
    work = workdir(a.work)
    tag = a.aspect.replace(":", "x")
    t = read_json(work / "out" / f"timeline.{tag}.json")
    out = work / "out" / "check"
    out.mkdir(exist_ok=True)
    for c in t["clips"]:
        run(["ffmpeg", "-v", "error", "-y", "-i", c["clip_file"], "-filter_complex",
             "showwavespic=s=1600x260:colors=0x86E4F0|0x86E4F0:scale=sqrt", "-frames:v", "1", out / f"wave-{c['n']:02d}.png"])
        print(out / f"wave-{c['n']:02d}.png", f"{c['dur']:.1f}s", "first word:", c["words"][0]["text"], "last:", c["words"][-1]["text"])


def cmd_verify(a):
    """Transcribe each FINISHED clip again and compare with the planned words: catches a clipped first word or a leaked extra one."""
    import difflib
    work = workdir(a.work)
    tag = a.aspect.replace(":", "x")
    t = read_json(work / "out" / f"timeline.{tag}.json")
    uv = shutil.which("uv")
    bad = 0
    for c in t["clips"]:
        out = work / "out" / "check" / f"verify-{c['n']:02d}.json"
        out.parent.mkdir(exist_ok=True)
        if out.exists():
            out.unlink()
        wav = out.with_suffix(".m4a")
        run(["ffmpeg", "-v", "error", "-y", "-i", c["clip_file"], "-vn", "-c:a", "aac", "-b:a", "64k", wav])
        run(([uv, "run", "-q", Path(__file__).resolve().parent / "transcribe.py"] if uv else [sys.executable, Path(__file__).resolve().parent / "transcribe.py"]) + [wav, "--out", out])
        heard = [norm_word(w["text"]) for w in read_json(out)["words"] if norm_word(w["text"])]
        plan = [norm_word(w["text"]) for w in c["words"] if norm_word(w["text"])]
        ratio = difflib.SequenceMatcher(None, plan, heard, autojunk=False).ratio()
        extra_start = heard[:1] if heard and plan and heard[0] != plan[0] and len(heard) > len(plan) else []
        extra_end = heard[-1:] if heard and plan and heard[-1] != plan[-1] and len(heard) > len(plan) else []
        flag = "ok " if ratio >= 0.9 and heard[:2] == plan[:2] and heard[-2:] == plan[-2:] else "CHECK"
        bad += flag != "ok "
        print(f"{flag} clip {c['n']}: heard-vs-plan {ratio:.0%}; first {heard[:2]} vs {plan[:2]}; last {heard[-2:]} vs {plan[-2:]}")
    sys.exit(1 if bad else 0)


def cmd_final(a):
    p = probe(a.video)
    l = measure_lufs(a.video)
    print(f"{a.video}: {p['duration']:.1f}s {p['width']}x{p['height']} audio={p['has_audio']} loudness={l} LUFS")
    sys.exit(0 if p["has_audio"] and l is not None and -19 < l < -13 else 1)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("clips", cmd_clips), ("frames", cmd_frames), ("waves", cmd_waves), ("verify", cmd_verify)):
        s = sp.add_parser(name)
        s.add_argument("--work", required=True)
        s.add_argument("--aspect", default="16:9")
        s.set_defaults(fn=fn)
    s = sp.add_parser("final")
    s.add_argument("video")
    s.set_defaults(fn=cmd_final)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

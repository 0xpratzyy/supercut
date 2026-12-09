#!/usr/bin/env python3
"""Cut, level and join the clips. Produces the base video (no title, labels or captions) and the timeline.

    python3 scripts/assemble.py --work W --aspect 16:9|9:16

For every clip in plan.json it
  1. re-transcribes the downloaded segment and aligns it with the source transcript (this catches a wrong offset and proves the
     segment really contains the planned words; it needs >= --min-match of them);
  2. trims on the sentence boundary with a little padding, snapping each cut to the quietest moment of the waveform near the word edge,
     so no word is clipped and no neighbouring word leaks in;
  3. sets integrated loudness to -16 LUFS, with 20 ms fades at the cut so nothing clicks;
  4. fits the frame to 16:9 or 9:16 (a blurred copy fills the 9:16 sides).
Writes W/out/base.<aspect>.mp4 and W/out/timeline.<aspect>.json (clip in/out, words, URLs: the one source of truth).
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import *  # noqa

HERE = Path(__file__).resolve().parent
PAD_IN, PAD_OUT = 0.10, 0.22  # seconds before the first word and after the last, before waveform snapping
TITLE_S, END_S = 2.4, 2.4


def seg_file(work, n):
    f = sorted((work / "segments").glob(f"{n:02d}_*.mp4"))
    if not f:
        die(f"no segment {n}; run fetch-segments")
    return f[0]


def seg_words(work, seg, n):
    out = work / "segments" / f"{n:02d}.words.json"
    if not out.exists():
        wav = work / "segments" / f"{n:02d}.m4a"
        run(["ffmpeg", "-v", "error", "-y", "-i", seg, "-vn", "-c:a", "aac", "-b:a", "64k", wav])
        uv = shutil.which("uv")
        cmd = ([uv, "run", "-q", HERE / "transcribe.py"] if uv else [sys.executable, HERE / "transcribe.py"]) + [wav, "--out", out]
        run(cmd)
    return read_json(out)["words"]


def vfilter(aspect, w, h, cx=None, full=False, crop="blur"):
    """16:9: fit with graphite bars.
    9:16 blur: speaker in a 4:5 window over a blurred copy (room for label + captions).
    9:16 fill: full-bleed 9:16 vertical crop centered on the detected speaker face (TikTok/Reels/Shorts)."""
    cw, ch = CANVAS[aspect]
    if aspect == "16:9":
        return f"scale={cw}:{ch}:force_original_aspect_ratio=decrease:flags=lanczos,pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=0x0C0C0D,setsar=1,fps={FPS},format=yuv420p"
    sw, sh = (w or 1280), (h or 720)
    if crop == "fill":
        target_ar = cw / ch
        cropw = min(sw, int(sh * target_ar) // 2 * 2)
        croph = min(sh, int(cropw / target_ar) // 2 * 2)
        x = int(max(0, min(sw - cropw, (cx if cx is not None else 0.5) * sw - cropw / 2)))
        y = int(max(0, (sh - croph) // 2))
        return f"crop={cropw}:{croph}:{x}:{y},scale={cw}:{ch}:flags=lanczos,setsar=1,fps={FPS},format=yuv420p"
    cropw = sw if full else min(sw, int(sh * 0.8) // 2 * 2)
    x = int(max(0, min(sw - cropw, (cx if cx is not None else 0.5) * sw - cropw / 2)))
    return (f"split[a][b];[a]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},boxblur=40:4,eq=brightness=-0.18:saturation=0.9[bg];"
            f"[b]crop={cropw}:{sh}:{x}:0,scale={cw}:-2:flags=lanczos[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={FPS},format=yuv420p")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--aspect", default="16:9", choices=sorted(CANVAS))
    ap.add_argument("--crop", default="blur", choices=["blur", "fill"], help="9:16 framing: blur (4:5 window over blurred sides) or fill (full-bleed face-centered 9:16)")
    ap.add_argument("--plan")
    ap.add_argument("--min-match", type=float, default=0.85)
    a = ap.parse_args()
    work = workdir(a.work)
    plan = read_json(a.plan or work / "plan.json")
    cands = {c["id"]: c for c in read_json(work / "candidates.json")["candidates"]}
    tag = a.aspect.replace(":", "x")
    clips_out, timeline, t_cursor = [], [], 0.0
    for n, clip in enumerate(plan["clips"]):
        tr = load_transcript(work, clip["id"])
        W = tr["words"]
        f, l = clip["first_word"], clip["last_word"]
        src_words = W[f:l + 1]
        seg = seg_file(work, n)
        sm = read_json(work / "segments" / f"{n:02d}.json")
        sw = seg_words(work, seg, n)
        shift, ratio = align_shift(src_words, sw)
        if shift is None or ratio < a.min_match:
            die(f"clip {n} ({clip['id']}): the downloaded segment matches only {ratio:.0%} of the planned words; refusing to use it")
        # segment-domain word times = source time + shift
        sh = lambda t: t + shift  # noqa: E731
        env = envelope_db(pcm(seg))
        ws, we = sh(src_words[0]["start"]), sh(src_words[-1]["end"])
        pe = sh(W[f - 1]["end"]) if f > 0 else ws - 1.0
        ns = sh(W[l + 1]["start"]) if l + 1 < len(W) else we + 1.0
        t_in, t_out, onset, offset_ = refine_edges(env, ws, we, pe, ns, pad_in=PAD_IN, pad_out=PAD_OUT)
        t_in, t_out = max(0.0, t_in), min(probe(seg)["duration"], t_out)
        dur = t_out - t_in
        lufs = measure_lufs(seg, t_in, dur)
        gain = max(-18.0, min(18.0, LUFS_TARGET - (lufs if lufs is not None else LUFS_TARGET)))
        clip_path = work / "clips" / f"{n:02d}.{tag}.mp4"
        e_in = max(env[int(t_in * 100):int(t_in * 100) + 3] or [-90])
        e_out = max(env[max(0, int(t_out * 100) - 3):int(t_out * 100)] or [-90])
        f_in, f_out = (0.05 if e_in > -40 else 0.02), (0.06 if e_out > -40 else 0.02)  # a cut inside continuous speech gets a slightly longer fade
        afil = f"volume={gain:.2f}dB,alimiter=limit=0.89:level=false,afade=t=in:d={f_in},afade=t=out:st={dur - f_out:.3f}:d={f_out},aresample=48000"
        fc_ = face_center_x(seg, [t_in + dur * f for f in (0.1, 0.3, 0.5, 0.7, 0.9)]) if a.aspect == "9:16" else None
        # a small face means a wide shot (two people, a stage): cropping would cut someone off, so keep the whole frame instead
        wide = fc_ is not None and (fc_[1] < 0.085 or fc_[2] > 1)
        vf = vfilter(a.aspect, sm.get("width"), sm.get("height"), fc_[0] if fc_ else None, full=wide, crop=a.crop)
        fc = (f"[0:v]{vf}[v]" if a.aspect == "9:16" else f"[0:v]{vf}[v]")
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t_in:.3f}", "-t", f"{dur:.3f}", "-i", seg, "-filter_complex", fc, "-af", afil,
             "-map", "[v]", "-map", "0:a:0", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
             "-ar", "48000", "-ac", "2", "-movflags", "+faststart", clip_path])
        out_lufs = measure_lufs(clip_path)
        c = cands.get(clip["id"], {})
        words = clip_words(src_words, shift, t_in, t_cursor, onset, offset_)
        timeline.append({
            "n": n, "id": clip["id"], "url": c.get("url", ""), "channel": c.get("channel", ""), "date": c.get("date", ""), "title": c.get("title", ""),
            "label": label_for(c), "role": clip.get("role", ""), "why": clip.get("why", ""),
            "first_word": f, "last_word": l, "text": " ".join(w["text"] for w in src_words),
            "src_in": round(sm["offset"] + t_in, 3), "src_out": round(sm["offset"] + t_out, 3),
            "tl_in": round(t_cursor, 3), "tl_out": round(t_cursor + dur, 3), "dur": round(dur, 3),
            "words": words, "clip_file": str(clip_path), "lufs_in": lufs, "lufs_out": out_lufs, "gain_db": round(gain, 2),
            "cut_in_db": round(max(env[int(t_in * 100):int(t_in * 100) + 3] or [-90]), 1), "cut_out_db": round(max(env[max(0, int(t_out * 100) - 3):int(t_out * 100)] or [-90]), 1), "match": round(ratio, 3), "shift": round(shift, 3),
        })
        t_cursor += dur
        clips_out.append(clip_path)
        print(f"clip {n} {clip['id']}: {dur:.1f}s  {lufs:.1f}->{out_lufs:.1f} LUFS  cut energy in {timeline[-1]['cut_in_db']} / out {timeline[-1]['cut_out_db']} dB  match {ratio:.0%}")
    lst = work / "out" / f"concat.{tag}.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in clips_out), encoding="utf-8")
    base = work / "out" / f"base.{tag}.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base])
    cw, ch = CANVAS[a.aspect]
    write_json(work / "out" / f"timeline.{tag}.json", {
        "title": plan.get("title", ""), "subject": plan.get("subject", ""), "aspect": a.aspect, "width": cw, "height": ch, "fps": FPS,
        "title_s": TITLE_S, "end_s": END_S, "base": str(base), "duration": round(t_cursor, 3), "clips": timeline})
    print(f"base: {base} ({t_cursor:.1f}s)")


if __name__ == "__main__":
    main()

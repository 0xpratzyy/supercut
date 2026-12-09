#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow", "numpy"]
# ///
"""Mixed-Media Timeline Assembler: combine headline match cuts, visual image match cuts, spoken video clips,
local B-roll, and title/chapter cards into one normalized (-16 LUFS) MP4 + unified Premiere/Resolve XML + merged sources.md.

    uv run scripts/mc_mix.py mix.json --work work/mix --out out.mp4 [--music bed.mp3]

mix.json format:
{
  "title": "AI is moving fast",
  "aspect": "9:16",
  "fps": 30,
  "music": "optional/bed.mp3",
  "music_db": -16,
  "duck_db": -12,
  "segments": [
    {"type": "card",   "text": "AI is moving fast", "sub": "4 sources · 2026", "dur": 2.0},
    {"type": "pages",  "path": "work/intro/intro.mp4", "sources": "work/intro/sources.md", "has_speech": false},
    {"type": "clips",  "path": "work/speech/out/base.9x16.mp4", "sources": "work/speech/sources.md", "has_speech": true},
    {"type": "images", "path": "work/photos/out.mp4", "sources": "work/photos/sources.md", "has_speech": false},
    {"type": "video",  "path": "broll.mp4", "start": 1.0, "end": 4.2, "label": "Studio · Dec 2026", "has_speech": false}
  ]
}
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mc_render as R  # noqa: E402
import mc_xml  # noqa: E402
from supercut_lib import LUFS_TARGET, measure_lufs, probe, run  # noqa: E402

FONTS = HERE.parent / "fonts"


def render_card_video(text, sub, dur, size, fps, out_mp4):
    """Render a clean graphite title/chapter/end card MP4 with silent stereo 48k audio."""
    W, H = size
    im = Image.new("RGB", (W, H), (12, 12, 13))
    d = ImageDraw.Draw(im)
    px = max(28, round(min(W, H) * 0.068))
    fp = FONTS / "Figtree-SemiBold.ttf"
    if not fp.exists():
        fp = FONTS / "Figtree[wght].ttf"
    font = ImageFont.truetype(str(fp), px)
    # Word wrap
    words, lines = text.split(), []
    for w in words:
        if lines and d.textlength(lines[-1] + " " + w, font=font) < W * 0.82:
            lines[-1] += " " + w
        else:
            lines.append(w)
    lh = px * 1.15
    y = H / 2 - lh * len(lines) / 2 - (px * 0.3 if sub else 0)
    for line in lines:
        d.text((W / 2, y), line, font=font, fill=(242, 243, 244), anchor="mt")
        y += lh
    if sub:
        m = ImageFont.truetype(str(FONTS / "DMMono-Medium.ttf"), max(16, round(min(W, H) * 0.026)))
        d.text((W / 2, y + px * 0.45), sub, font=m, fill=(134, 228, 240), anchor="mt")
    png = Path(out_mp4).with_suffix(".png")
    im.save(png)
    run([
        "ffmpeg", "-y", "-v", "error",
        "-loop", "1", "-t", f"{dur:.3f}", "-i", png,
        "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-r", str(fps), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart",
        out_mp4,
    ])
    return out_mp4


def has_audio_stream(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    return bool(r.stdout.strip())


def normalize_segment(src_path, out_mp4, size, fps, start=None, end=None, lufs_target=LUFS_TARGET, mute=False):
    """Normalize any video segment to exact (W, H), fps, yuv420p, 48kHz stereo, and -16 LUFS."""
    W, H = size
    vf = (
        f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x0C0C0D,setsar=1,fps={fps},format=yuv420p"
    )
    info = probe(src_path)
    s = float(start) if start is not None else 0.0
    e = float(end) if end is not None else float(info["duration"])
    dur = max(0.05, e - s)

    cmd = ["ffmpeg", "-y", "-v", "error"]
    if s > 0:
        cmd += ["-ss", f"{s:.3f}"]
    cmd += ["-t", f"{dur:.3f}", "-i", str(src_path)]

    audio_ok = (not mute) and has_audio_stream(src_path)
    if audio_ok:
        lufs = measure_lufs(src_path, s, dur)
        gain = max(-18.0, min(18.0, lufs_target - lufs)) if lufs is not None else 0.0
        f_edge = min(0.03, dur / 4)
        af = f"volume={gain:.2f}dB,alimiter=limit=0.92:level=false,afade=t=in:d={f_edge:.3f},afade=t=out:st={max(0.0, dur - f_edge):.3f}:d={f_edge:.3f},aresample=48000"
        cmd += ["-vf", vf, "-af", af, "-map", "0:v:0", "-map", "0:a:0"]
    else:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
                "-vf", vf, "-map", "0:v:0", "-map", "1:a:0", "-shortest"]

    cmd += [
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-r", str(fps), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart",
        str(out_mp4),
    ]
    run(cmd)
    return probe(out_mp4)["duration"]


def build_duck_expr(speech_windows, music_db, duck_db):
    """Build an ffmpeg volume expression that smoothly ramps music down -12 dB over 0.25 s around speech windows."""
    base_gain = 10 ** (music_db / 20.0)
    duck_gain = 10 ** ((music_db + duck_db) / 20.0)
    if not speech_windows:
        return f"{base_gain:.5f}"
    ramps = [
        f"min(1,max(0,(t-{max(0.0, a - 0.25):.3f})/0.25))*min(1,max(0,({b + 0.25:.3f}-t)/0.25))"
        for a, b in speech_windows
    ]
    duck = f"min(1,{'+'.join(ramps)})"
    return f"{base_gain:.5f}+({duck_gain - base_gain:.5f})*{duck}"


def mix_timeline(spec_path, work, out_path, music_override=None, xml_out=None):
    spec_path = Path(spec_path).resolve()
    spec = json.loads(spec_path.read_text())
    base_dir = spec_path.parent
    work = Path(work).resolve()
    (work / "norm").mkdir(parents=True, exist_ok=True)

    aspect = spec.get("aspect", "9:16")
    W, H = R.ASPECTS[aspect]
    fps = int(spec.get("fps", 30))
    title = spec.get("title") or Path(out_path).stem
    music = music_override or spec.get("music")
    if music and not Path(music).is_absolute():
        music = str((base_dir / music).resolve())
    music_db = float(spec.get("music_db", -16.0))
    duck_db = float(spec.get("duck_db", -12.0))

    norm_files, xml_v, xml_a, speech_windows, markers = [], [], [], [], []
    merged_sources = [f"# Sources — {title}", ""]
    cursor = 0.0

    for i, seg in enumerate(spec.get("segments", [])):
        stype = seg.get("type", "video")
        norm_p = work / "norm" / f"{i:02d}_{stype}.mp4"
        if stype == "card":
            dur = float(seg.get("dur", 2.0))
            render_card_video(seg.get("text", title), seg.get("sub", ""), dur, (W, H), fps, norm_p)
            src_name = f"card: {seg.get('text', title)[:24]}"
        else:
            p = Path(seg["path"])
            if not p.is_absolute():
                p = (base_dir / p).resolve()
            if not p.exists():
                raise SystemExit(f"segment {i} missing file: {p}")
            dur = normalize_segment(p, norm_p, (W, H), fps, start=seg.get("start"), end=seg.get("end"), mute=bool(seg.get("mute", False)))
            src_name = seg.get("label") or f"{stype}:{p.stem}"
            # Collect sources.md if provided or sibling
            sp = seg.get("sources")
            sp_path = (base_dir / sp).resolve() if sp and not Path(sp).is_absolute() else (Path(sp) if sp else p.parent / "sources.md")
            if sp_path and sp_path.exists():
                merged_sources.append(f"## Segment {i + 1}: {src_name} ({cursor:.1f}s–{cursor + dur:.1f}s)")
                merged_sources.append(sp_path.read_text().strip())
                merged_sources.append("")
            elif seg.get("url") or seg.get("label"):
                merged_sources.append(f"- **Segment {i + 1} ({src_name})**: {seg.get('url') or p.name}")

        if seg.get("has_speech", stype == "clips"):
            speech_windows.append((cursor, cursor + dur))

        norm_files.append(norm_p)
        xml_v.append({"path": str(norm_p), "name": src_name, "start_s": cursor, "end_s": cursor + dur, "duration_s": dur, "is_still": False})
        xml_a.append({"path": str(norm_p), "name": src_name, "start_s": cursor, "end_s": cursor + dur, "duration_s": dur})
        markers.append({"time_s": cursor, "name": src_name, "comment": seg.get("url") or f"{stype} ({cursor:.2f}s)"})
        cursor += dur

    if not norm_files:
        raise SystemExit("mix.json has no segments")

    lst = work / "concat.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in norm_files), encoding="utf-8")
    joined = work / "joined.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])

    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    xml_music = []
    if music:
        vol_expr = build_duck_expr(speech_windows, music_db, duck_db)
        af = (
            f"[1:a]aloop=loop=-1:size=2e+09,atrim=0:{cursor:.3f},asetpts=PTS-STARTPTS,"
            f"volume='{vol_expr}':eval=frame,afade=t=out:st={max(0.0, cursor - 0.8):.3f}:d=0.8[m];"
            f"[0:a][m]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]"
        )
        run([
            "ffmpeg", "-y", "-v", "error", "-i", joined, "-i", music,
            "-filter_complex", af, "-map", "0:v:0", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart",
            out,
        ])
        xml_music.append({"path": str(Path(music).resolve()), "name": Path(music).stem, "start_s": 0.0, "end_s": cursor, "duration_s": cursor})
    else:
        out.write_bytes(joined.read_bytes())

    merged_sources += ["", "Assembled with Supercut (https://refs.video?from=supercut). You are responsible for the rights to what you publish."]
    src_out = work / "sources.md"
    src_out.write_text("\n".join(merged_sources) + "\n")

    xml_path = Path(xml_out) if xml_out else out.with_suffix(".xml")
    mc_xml.write_fcp7_xml(xml_path, title, W, H, fps, xml_v, audio_items=xml_a, music_items=xml_music, markers=markers)
    return {"video": str(out), "xml": str(xml_path), "sources": str(src_out), "segments": len(norm_files), "duration": round(cursor, 3)}


def main():
    ap = argparse.ArgumentParser(description="Supercut Mixed-Media Assembler: join pages, images, video clips, and cards with ducked music + NLE XML.")
    ap.add_argument("spec", help="path to mix.json")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--music", help="optional music bed (overrides mix.json music)")
    ap.add_argument("--xml", help="optional Premiere/Resolve XML output path (default: <out>.xml)")
    a = ap.parse_args()
    info = mix_timeline(a.spec, a.work, a.out, music_override=a.music, xml_out=a.xml)
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()

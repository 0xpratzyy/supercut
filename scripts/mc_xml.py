#!/usr/bin/env python3
"""Pure-Python FCP7 XML (xmeml v4) exporter for Premiere Pro and DaVinci Resolve.

Works for every Supercut mode (pages, images, clips, and mixed-media timelines) with zero external packages.
Video items may be still images (is_still=True) or video clips (with optional src_in_s). Audio tracks are optional.
"""
from pathlib import Path
from urllib.parse import quote
import xml.etree.ElementTree as ET


def file_url(path):
    p = Path(path).resolve()
    return "file://localhost" + quote(str(p))


def _el(parent, tag, text=None, **attrib):
    e = ET.SubElement(parent, tag, {k: str(v) for k, v in attrib.items()})
    if text is not None:
        e.text = str(text)
    return e


def _rate(parent, fps=30):
    r = _el(parent, "rate")
    _el(r, "timebase", int(round(fps)))
    _el(r, "ntsc", "FALSE")
    return r


def write_fcp7_xml(
    out_path,
    name,
    width,
    height,
    fps,
    video_items,
    audio_items=None,
    music_items=None,
    markers=None,
):
    """Write a Premiere Pro / DaVinci Resolve compatible FCP7 xmeml v4 timeline.

    Each video item dict:
      path: str | Path      source media file (image or video)
      name: str             clip label on timeline
      start_s: float        timeline start in seconds
      end_s: float          timeline end in seconds
      src_in_s: float       optional source in-point (default 0.0)
      is_still: bool        True for PNG/JPG stills (default False)
      duration_s: float     optional source file total duration (default clip duration)

    Each audio item dict (for A1 speech/sfx or A2 music):
      path, name, start_s, end_s, src_in_s (default 0.0)
    """
    fps_i = int(round(fps))
    f = lambda s: int(round(float(s) * fps_i))  # noqa: E731
    total_frames = max([f(it["end_s"]) for it in video_items] + [1])

    root = ET.Element("xmeml", version="4")
    seq = _el(root, "sequence", id="supercut-seq-1")
    _el(seq, "name", name)
    _el(seq, "duration", total_frames)
    _rate(seq, fps_i)

    tc = _el(seq, "timecode")
    _rate(tc, fps_i)
    _el(tc, "string", "00:00:00:00")
    _el(tc, "frame", 0)
    _el(tc, "displayformat", "NDF")

    for mk in markers or []:
        m = _el(seq, "marker")
        _el(m, "name", mk.get("name") or "Cut")
        if mk.get("comment"):
            _el(m, "comment", mk["comment"])
        _el(m, "in", f(mk.get("time_s", 0.0)))
        _el(m, "out", -1)

    media = _el(seq, "media")
    video = _el(media, "video")
    fmt = _el(video, "format")
    sc = _el(fmt, "samplecharacteristics")
    _rate(sc, fps_i)
    _el(sc, "width", int(width))
    _el(sc, "height", int(height))
    _el(sc, "anamorphic", "FALSE")
    _el(sc, "pixelaspectratio", "square")
    _el(sc, "fielddominance", "none")

    vtrack = _el(video, "track")
    seen_files = {}

    def file_id_for(path):
        key = str(Path(path).resolve())
        if key not in seen_files:
            seen_files[key] = f"file-{len(seen_files) + 1}"
            return seen_files[key], True
        return seen_files[key], False

    for idx, it in enumerate(video_items, 1):
        ci = _el(vtrack, "clipitem", id=f"vclip-{idx}")
        _el(ci, "name", it.get("name") or Path(it["path"]).stem)
        _el(ci, "enabled", "TRUE")
        st, en = f(it["start_s"]), max(f(it["start_s"]) + 1, f(it["end_s"]))
        dur = en - st
        in_f = f(it.get("src_in_s", 0.0))
        _el(ci, "duration", dur)
        _rate(ci, fps_i)
        _el(ci, "start", st)
        _el(ci, "end", en)
        _el(ci, "in", in_f)
        _el(ci, "out", in_f + dur)

        fid, is_new = file_id_for(it["path"])
        fe = _el(ci, "file", id=fid)
        if is_new:
            _el(fe, "name", Path(it["path"]).name)
            _el(fe, "pathurl", file_url(it["path"]))
            _rate(fe, fps_i)
            src_dur = f(it.get("duration_s", max(dur / fps_i, 10.0))) if not it.get("is_still") else max(dur, fps_i * 60)
            _el(fe, "duration", src_dur)
            fm = _el(fe, "media")
            fv = _el(fm, "video")
            fsc = _el(fv, "samplecharacteristics")
            _rate(fsc, fps_i)
            _el(fsc, "width", int(width))
            _el(fsc, "height", int(height))
            if not it.get("is_still"):
                fa = _el(fm, "audio")
                fch = _el(fa, "samplecharacteristics")
                _el(fch, "depth", 16)
                _el(fch, "samplerate", 48000)
                _el(fa, "channelcount", 2)

    audio_tracks = [t for t in (audio_items or [], music_items or []) if t]
    if audio_tracks:
        audio = _el(media, "audio")
        _el(audio, "numOutputChannels", 2)
        afmt = _el(audio, "format")
        asc = _el(afmt, "samplecharacteristics")
        _el(asc, "depth", 16)
        _el(asc, "samplerate", 48000)

        a_idx = 0
        for track_items in audio_tracks:
            atrack = _el(audio, "track")
            for it in track_items:
                a_idx += 1
                ci = _el(atrack, "clipitem", id=f"aclip-{a_idx}")
                _el(ci, "name", it.get("name") or Path(it["path"]).stem)
                _el(ci, "enabled", "TRUE")
                st, en = f(it["start_s"]), max(f(it["start_s"]) + 1, f(it["end_s"]))
                dur = en - st
                in_f = f(it.get("src_in_s", 0.0))
                _el(ci, "duration", dur)
                _rate(ci, fps_i)
                _el(ci, "start", st)
                _el(ci, "end", en)
                _el(ci, "in", in_f)
                _el(ci, "out", in_f + dur)
                fid, is_new = file_id_for(it["path"])
                fe = _el(ci, "file", id=fid)
                if is_new:
                    _el(fe, "name", Path(it["path"]).name)
                    _el(fe, "pathurl", file_url(it["path"]))
                    _rate(fe, fps_i)
                    _el(fe, "duration", f(it.get("duration_s", dur / fps_i)))
                    fm = _el(fe, "media")
                    fa = _el(fm, "audio")
                    fch = _el(fa, "samplecharacteristics")
                    _el(fch, "depth", 16)
                    _el(fch, "samplerate", 48000)
                    _el(fa, "channelcount", 2)

    ET.indent(root, space="  ")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="utf-8") + b"\n"
    out.write_bytes(xml_bytes)
    return out

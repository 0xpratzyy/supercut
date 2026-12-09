#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["opentimelineio>=0.17", "OpenTimelineIO-Plugins>=0.17"]
# ///
"""Export the edit as an editable timeline: OpenTimelineIO (.otio) and Premiere/Resolve XML (FCP 7 XML, .xml).

    uv run scripts/export-timeline.py --work W [--aspect 16:9]

Each clip is its own trimmed file (W/clips/NN.*.mp4) with the source URL and in/out in its metadata, so the editor can re-cut it.
FCPXML (Final Cut Pro X) has no working adapter in the free toolchain: import the FCP 7 XML, or the .otio, into Resolve.
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mc_xml
from supercut_lib import read_json, workdir, die

import opentimelineio as otio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--name")
    a = ap.parse_args()
    work = workdir(a.work)
    tag = a.aspect.replace(":", "x")
    t = read_json(work / "out" / f"timeline.{tag}.json")
    fps = t["fps"]
    rt = lambda sec: otio.opentime.RationalTime(round(sec * fps), fps)  # noqa: E731
    tl = otio.schema.Timeline(name=t["title"] or "Supercut")
    tl.global_start_time = rt(0)
    v = otio.schema.Track(name="Video", kind=otio.schema.TrackKind.Video)
    au = otio.schema.Track(name="Audio", kind=otio.schema.TrackKind.Audio)
    tl.tracks.extend([v, au])
    gap = lambda s: otio.schema.Gap(source_range=otio.opentime.TimeRange(rt(0), rt(s)))  # noqa: E731
    v.append(gap(t["title_s"]))
    au.append(gap(t["title_s"]))
    media = work / "out" / "media"
    media.mkdir(exist_ok=True)
    for c in t["clips"]:
        # the trimmed excerpt is copied next to the timeline so it survives the clean-up of the raw downloads
        path = (media / f"{c['n'] + 1:02d}-{tag}.mp4").resolve()
        shutil.copyfile(c["clip_file"], path)
        ref = otio.schema.ExternalReference(target_url=path.as_uri(), available_range=otio.opentime.TimeRange(rt(0), rt(c["dur"])))
        meta = {"supercut": {"source_url": c["url"], "source_in": c["src_in"], "source_out": c["src_out"], "channel": c["channel"],
                             "date": c["date"], "title": c["title"], "text": c["text"]}}
        for track in (v, au):
            clip = otio.schema.Clip(name=f"{c['n'] + 1:02d} {c['label']}", media_reference=ref,
                                    source_range=otio.opentime.TimeRange(rt(0), rt(c["dur"])), metadata=meta)
            clip.markers.append(otio.schema.Marker(name=c["url"], marked_range=otio.opentime.TimeRange(rt(0), rt(0)),
                                                   color=otio.schema.MarkerColor.CYAN, comment=f"source {c['src_in']}s-{c['src_out']}s"))
            track.append(clip)
    v.append(gap(t["end_s"]))
    au.append(gap(t["end_s"]))
    out = work / "out" / (a.name or f"timeline.{tag}")
    otio.adapters.write_to_file(tl, str(out) + ".otio")
    print("wrote", str(out) + ".otio")
    try:
        otio.adapters.write_to_file(tl, str(out) + ".xml", adapter_name="fcp_xml")
        print("wrote", str(out) + ".xml  (Premiere / Resolve: File > Import)")
    except Exception:  # noqa: BLE001
        v_items, a_items, markers = [], [], []
        for c in t["clips"]:
            path = (media / f"{c['n'] + 1:02d}-{tag}.mp4").resolve()
            st = float(t["title_s"]) + float(c["tl_in"])
            en = st + float(c["dur"])
            nm = f"{c['n'] + 1:02d} {c['label']}"
            item = {"path": str(path), "name": nm, "start_s": st, "end_s": en, "duration_s": float(c["dur"]), "is_still": False}
            v_items.append(item)
            a_items.append(dict(item))
            markers.append({"time_s": st, "name": nm, "comment": f"{c.get('url', '')} ({c['src_in']:.1f}s-{c['src_out']:.1f}s)".strip()})
        mc_xml.write_fcp7_xml(str(out) + ".xml", t["title"] or "Supercut", t["width"], t["height"], fps, v_items, audio_items=a_items, markers=markers)
        print("wrote", str(out) + ".xml  (Premiere / Resolve: File > Import)")


if __name__ == "__main__":
    main()

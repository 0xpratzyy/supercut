#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["playwright", "pillow", "numpy"]
# ///
"""Matchcut: one sentence, every word from a different real web page, locked to the same spot, cut on the beat.

    uv run scripts/matchcut.py find    "Every launch film taken apart cut by cut" --work work/demo
    uv run scripts/matchcut.py capture --work work/demo --aspect 9:16
    uv run scripts/matchcut.py pick    --work work/demo launch=2 cut=1      (optional: override the automatic pick)
    uv run scripts/matchcut.py check   --work work/demo
    uv run scripts/matchcut.py render  --work work/demo --bpm 124 --out demo.mp4
    uv run scripts/matchcut.py make    "Every launch film taken apart cut by cut" --work work/demo --aspect 9:16 --bpm 124

Work folder layout: plan.json, shots/NN-word/cK.{jpg,json,mask.png,probe.png}, candidates.jpg, contact.jpg,
check.json, sources.md. Raw captures stay in the work folder; move it to the Trash when you are done.
"""
import argparse
import concurrent.futures as cf
import json
import multiprocessing as mp
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
import mc_render as R  # noqa: E402


def load_plan(work):
    return json.loads((Path(work) / "plan.json").read_text())


def save_plan(work, plan):
    (Path(work) / "plan.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False))


def split_words(sentence):
    return re.findall(r"[\w'’]+(?:-[\w]+)*", sentence)


def host_of(url):
    h = urllib.parse.urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


# --- find ------------------------------------------------------------------------------------------------------

def cmd_find(a):
    import mc_search
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    if getattr(a, "phrases", None):
        words = [p.strip() for p in a.phrases if p.strip()]
        sentence = " · ".join(words)
    else:
        sentence = a.sentence
        words = split_words(sentence)
    res = mc_search.find([w.lower() for w in words], a.per_word, a.feeds, a.refresh)
    if a.candidates:
        mine = mc_search.read_candidates_file(a.candidates)
        for w, lst in mine.items():
            res[w] = lst + [c for c in res.get(w, []) if c["url"] not in {x["url"] for x in lst}]
    plan = {"sentence": sentence, "mode": "phrases" if getattr(a, "phrases", None) else "words",
            "words": [{"word": w, "candidates": res.get(w.lower(), []), "shots": [], "pick": None} for w in words]}
    save_plan(work, plan)
    for w in plan["words"]:
        print(f"{w['word']:>10}: " + (", ".join(c["host"] for c in w["candidates"]) or "NO CANDIDATES (add some with --candidates, or web search)"))
    print(f"plan: {work / 'plan.json'}")


# --- capture ---------------------------------------------------------------------------------------------------

def cmd_capture(a):
    import mc_capture, mc_check
    from PIL import Image
    work = Path(a.work).resolve()
    global SAFE
    SAFE = not a.allow_sensitive
    plan = load_plan(work)
    plan["aspect"] = a.aspect
    W, H = R.ASPECTS[a.aspect]
    cap = a.cap_height or R.CAP_DEFAULT[a.aspect]
    plan["canvas"], plan["cap"] = [W, H], cap
    jobs = []
    for i, w in enumerate(plan["words"]):
        if w.get("manual"):
            pass
        for k, c in enumerate(w["candidates"][: a.tries]):
            out = work / "shots" / f"{i + 1:02d}-{re.sub(r'[^a-z0-9]+', '', w['word'].lower())}" / f"c{k}"
            if (out.with_suffix(".json")).exists() and not a.force:
                continue
            jobs.append({"i": i, "k": k, "url": c["url"], "word": w["word"], "out": str(out), "canvas": [W, H], "cap": cap,
                         "viewport": [int(v) for v in a.viewport.lower().split("x")]})
    print(f"{len(jobs)} captures, {a.jobs} at a time")
    results = {}
    with cf.ProcessPoolExecutor(a.jobs, mp_context=mp.get_context("spawn")) as ex:
        futs = {ex.submit(mc_capture.capture_job, j): j for j in jobs}
        for f in cf.as_completed(futs):
            j = futs[f]
            try:
                r = f.result()
            except Exception as e:
                r = {"ok": False, "why": f"worker error: {e}"}
            results[(j["i"], j["k"])] = r
            tag = "ok  " if r.get("ok") else "skip"
            print(f"  {tag} {j['word']:>8} {host_of(j['url']):<28} {'' if r.get('ok') else r.get('why', '')}")
    # gather every shot on disk (this run and earlier ones), score them
    for i, w in enumerate(plan["words"]):
        w["shots"] = []
        for k, c in enumerate(w["candidates"][: a.tries]):
            out = work / "shots" / f"{i + 1:02d}-{re.sub(r'[^a-z0-9]+', '', w['word'].lower())}" / f"c{k}"
            jf = out.with_suffix(".json")
            r = results.get((i, k))
            if r is None and jf.exists():
                r = json.loads(jf.read_text())
            if r and r.get("ok"):
                img = Image.open(r["image"]).convert("RGB")
                mask = Image.open(r["mask"]).convert("L")
                r["contrast"] = round(mc_check.contrast_of(img, mask), 3)
                lum = R.ring_luminance(img, mask)
                r["lum"] = round(lum if lum is not None else 0.5, 3)
                hsv = np.asarray(img.resize((54, 96)).convert("HSV"), dtype=np.float32)
                r["sat"] = round(float(hsv[..., 1].mean()) / 255, 3)
                r["host"] = host_of(r.get("final_url") or c["url"])
                r["cand"] = k
                w["shots"].append(r)
                jf.write_text(json.dumps(r, indent=1))
            elif r:
                w["shots"].append({"ok": False, "cand": k, "url": c["url"], "why": r.get("why", "?")})
    auto_pick(plan)
    save_plan(work, plan)
    candidates_sheet(plan, work, a.aspect)
    for w in plan["words"]:
        oks = [s for s in w["shots"] if s.get("ok")]
        pk = next((s for s in oks if s['cand'] == w['pick']), None)
        note = ""
        if pk and pk.get("sensitive"):
            note = "  FLAGGED sensitive: " + ", ".join(pk["sensitive"])
        elif pk and pk.get("dom", {}).get("fs", 99) < 26:
            note = "  (small body text: no headline found)"
        print(f"{w['word']:>10}: {len(oks)} usable of {len(w['shots'])}  pick -> " + (pk['host'] if pk else 'NONE') + note)


SAFE = True


def shot_score(s, used_hosts, prev=None):
    dom = s.get("dom", {})
    sc = s.get("contrast", 0) * 2.0
    sc += 1.0 if dom.get("head") in ("H1", "H2") else 0.4 if dom.get("head") else 0
    sc += min(dom.get("fs", 0) / 60.0, 1.6)            # bigger rendered type wins
    sc -= 1.0 if dom.get("fs", 0) < 26 else 0           # body text is a last resort
    sc -= 6.0 if s.get("sensitive") else 0              # never auto-pick a page about tragedy, war, crime, politics
    sc -= 0.9 * used_hosts.get(s["host"], 0)
    sc -= 0.4 if s.get("scale_clamped") else 0
    sc += min(s.get("sat", 0), 0.6) * 0.8            # a coloured page beats another white one
    # Prefer clean headlines where the target word isn't immediately touching colon/exclamation punctuation
    ctx = dom.get("ctx", "")
    word_s = s.get("word", "")
    if ctx and word_s and not re.search(rf"\b{re.escape(word_s)}\s*[:!]", ctx, re.I):
        sc += 0.3
    if prev is not None:                               # alternate light and dark; change the look from shot to shot
        sc += abs(s.get("lum", 0.5) - prev.get("lum", 0.5)) * 0.9
        sc -= 0.5 if s.get("host") == prev.get("host") else 0
    return sc


def auto_pick(plan):
    used, prev = {}, None
    for w in plan["words"]:
        if w.get("pick") is not None and w.get("manual"):
            s = next((x for x in w["shots"] if x.get("ok") and x["cand"] == w["pick"]), None)
            if s:
                used[s["host"]] = used.get(s["host"], 0) + 1
                prev = s
                continue
        oks = [s for s in w["shots"] if s.get("ok")]
        if not oks:
            w["pick"] = None
            continue
        if SAFE:
            safe = [s for s in oks if not s.get("sensitive")]
            oks = safe or oks
        best = max(oks, key=lambda s: shot_score(s, used, prev))
        w["pick"] = best["cand"]
        used[best["host"]] = used.get(best["host"], 0) + 1
        prev = best


def candidates_sheet(plan, work, aspect):
    from PIL import Image, ImageDraw, ImageFont
    W, H = R.ASPECTS[aspect]
    tw = 180 if H > W else 320
    th = round(tw * H / W)
    f = ImageFont.truetype(str(R.FONTS / "DMMono-Medium.ttf"), 13)
    rows = len(plan["words"])
    cols = max(1, max(len([s for s in w["shots"] if s.get("ok")]) for w in plan["words"]))
    sheet = Image.new("RGB", (cols * (tw + 6) + 6 + 90, rows * (th + 24) + 6), (12, 12, 13))
    d = ImageDraw.Draw(sheet)
    for r, w in enumerate(plan["words"]):
        y = 6 + r * (th + 24)
        d.text((8, y + th // 2), w["word"], font=f, fill=(242, 243, 244))
        for c, s in enumerate([s for s in w["shots"] if s.get("ok")]):
            x = 96 + c * (tw + 6)
            im = Image.open(s["image"]).convert("RGB")
            cw, ch = im.size
            ox, oy = (cw - W) // 2, (ch - H) // 2
            im = im.crop((ox, oy, ox + W, oy + H)).resize((tw, th), Image.LANCZOS)
            sheet.paste(im, (x, y))
            mark = "PICK " if s["cand"] == w["pick"] else ""
            d.text((x, y + th + 4), f"{mark}c{s['cand']} {s['host'][:18]}", font=f, fill=(134, 228, 240) if mark else (160, 162, 165))
    sheet.save(Path(work) / "candidates.jpg", quality=88)


def cmd_image(a):
    """Use a picture of a page (newspaper scan, screenshot) for a word: OCR finds the word. Approximate alignment."""
    import mc_ocr
    from PIL import Image, ImageDraw
    work = Path(a.work).resolve()
    plan = load_plan(work)
    aspect = a.aspect or plan.get("aspect", "9:16")
    W, H = R.ASPECTS[aspect]
    hit = [w for w in plan["words"] if w["word"].lower() == a.word.lower()]
    if not hit:
        sys.exit(f"no word '{a.word}' in the sentence")
    w = hit[min(a.nth, len(hit) - 1)]
    engine, boxes = mc_ocr.find_word(a.image, a.word)
    if not boxes:
        sys.exit(f"OCR ({engine}) did not find '{a.word}' in {a.image}")
    x0, y0, x1, y1 = boxes[0]
    img = Image.open(a.image).convert("RGB")
    cap_t = a.cap_height or R.CAP_DEFAULT[aspect]
    bh = y1 - y0
    cap = bh * 0.82                      # OCR boxes hug the ascenders; cap height is a little less
    k = cap_t / cap
    img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    x0, y0, x1, y1, cap = x0 * k, y0 * k, x1 * k, y1 * k, cap * k
    ww, hh = round(W * 1.16), round(H * 1.16)
    bg = tuple(int(v) for v in img.resize((1, 1), Image.BOX).getpixel((0, 0)))
    canvas = Image.new("RGB", (ww, hh), bg)
    ox, oy = round(ww / 2 - (x0 + x1) / 2), round(hh / 2 - (y0 + y1) / 2)
    canvas.paste(img, (ox, oy))
    x0, x1, y0, y1 = x0 + ox, x1 + ox, y0 + oy, y1 + oy
    base = y1 - 0.12 * (y1 - y0)
    mask = Image.new("L", (ww, hh), 255)
    ImageDraw.Draw(mask).rectangle((x0, y0, x1, y1), fill=0)
    probe = mask.copy()
    ImageDraw.Draw(probe).rectangle((x1 + 4, base - cap, x1 + 4 + cap * 0.7, base), fill=0)
    n = len(w["shots"])
    out = work / "shots" / f"ocr-{re.sub(r'[^a-z0-9]+', '', a.word.lower())}-{n}"
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out) + ".jpg", quality=93)
    mask.save(str(out) + ".mask.png")
    probe.save(str(out) + ".probe.png")
    meta = {"ok": True, "url": a.url or Path(a.image).as_uri(), "final_url": a.url or Path(a.image).as_uri(), "word": a.word,
            "title": a.title or Path(a.image).name, "image": str(out) + ".jpg", "mask": str(out) + ".mask.png",
            "probe": str(out) + ".probe.png", "size": [ww, hh], "ink": [x0, y0, x1, y1], "baseline": base, "cap_h": cap,
            "bg": list(bg), "method": f"ocr:{engine} (approximate)", "host": a.host or "image", "cand": 100 + n,
            "dom": {"ctx": f"found by OCR ({engine})"}, "contrast": 0.9, "lum": 0.5, "sat": 0.0}
    w["shots"].append(meta)
    w["pick"], w["manual"] = meta["cand"], True
    save_plan(work, plan)
    print(f"ok: '{a.word}' at {x0:.0f},{y0:.0f} via {engine}; picked as candidate {meta['cand']}")


def cmd_pick(a):
    work = Path(a.work)
    plan = load_plan(work)
    for spec in a.picks:
        word, _, k = spec.partition("=")
        nth = 0
        if "#" in word:                      # cut#2=1: the second "cut" in the sentence
            word, _, n = word.partition("#")
            nth = int(n) - 1
        hit = [w for w in plan["words"] if w["word"].lower() == word.lower()]
        if nth:
            hit = hit[nth:nth + 1]
        if not hit:
            sys.exit(f"no word '{word}' in the sentence")
        for w in hit[:1] if not a.all else hit:
            w["pick"], w["manual"] = int(k), True
    save_plan(work, plan)
    print("ok")


# --- shared: load picked shots ---------------------------------------------------------------------------------

def picked_shots(work, plan):
    shots, words, hosts, urls = [], [], [], []
    for w in plan["words"]:
        s = next((x for x in w["shots"] if x.get("ok") and x["cand"] == w["pick"]), None)
        if s is None:
            sys.exit(f"no usable page for '{w['word']}'. Add candidates and run capture again.")
        sh = R.Shot(s)
        sh.host = s["host"]
        shots.append(sh)
        words.append(w["word"])
        hosts.append(s["host"])
        urls.append(s)
    return shots, words, hosts, urls


def opts_from(a):
    return {"highlight": a.highlight, "vignette": a.vignette, "push": a.push, "punch": a.punch, "paper": a.paper,
            "grain": a.grain, "color": a.color, "y": a.y}


def write_sources(work, plan, extra=None):
    lines = ["# Sources", "", f"Sentence: {plan['sentence']}", "",
             "Every page below is a real web page, captured by a local headless browser. Each word of the sentence comes "
             "from a different page. The collage is not a statement by any of these sites. Credits go to the publishers.", ""]
    for i, w in enumerate(plan["words"]):
        s = next((x for x in w["shots"] if x.get("ok") and x["cand"] == w["pick"]), None)
        if not s:
            continue
        dom = s.get("dom", {})
        lines.append(f"{i + 1}. **{w['word']}**: {s.get('title') or s['host']}  ")
        lines.append(f"   {s['url']}  ")
        lines.append(f"   context: \"{dom.get('ctx', '').strip()}\" ({dom.get('tag', '')}, {s['host']})")
    lines += ["", "Captured with Supercut (https://refs.video?from=supercut). You are responsible for the rights to what you publish."]
    p = Path(work) / "sources.md"
    p.write_text("\n".join(lines) + "\n")
    return p


# --- check / render --------------------------------------------------------------------------------------------

def cmd_check(a):
    import mc_check
    work = Path(a.work).resolve()
    plan = load_plan(work)
    aspect = a.aspect or plan.get("aspect", "9:16")
    shots, words, hosts, _ = picked_shots(work, plan)
    opts = opts_from(a)
    T = R.target_cap(shots, aspect, a.cap_height)
    for s in shots:
        R.prescale(s, T)
    rep = mc_check.run_check(shots, words, hosts, aspect, T, opts, work, tol=a.tol)
    bad = 0
    print(f"cap height {T:.1f}px, tolerance {a.tol}px")
    for r in rep:
        flag = "ok " if r["pass"] else "FIX"
        bad += 0 if r["pass"] else 1
        print(f" {flag} {r['word']:>8} {r['host']:<26} dx {r['dx']:+.2f}  base {r['dbase']:+.2f}  cap {r['dcap']:+.2f}  contrast {r['contrast']:.2f}" + ("  (host repeats)" if r["host_repeats"] else ""))
    print(f"contact sheet: {work / 'contact.jpg'}  (with guides: contact_guides.jpg)")
    sys.exit(1 if bad else 0)


def cmd_render(a):
    import mc_xml
    work = Path(a.work).resolve()
    plan = load_plan(work)
    aspect = a.aspect or plan.get("aspect", "9:16")
    shots, words, hosts, _ = picked_shots(work, plan)
    beats_json = None
    if a.music:
        beats_json = work / "beats.json"
        subprocess.run(["uv", "run", str(HERE / "beats.py"), a.music, "--out", str(beats_json)], check=True)
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    info = R.render_video(shots, words, aspect, out, opts_from(a), music=a.music, bpm=a.bpm, beats_json=beats_json, fps=a.fps,
                          cap=a.cap_height, hold_beats=a.hold, step=a.step, labels=not a.no_labels,
                          audio_mode="none" if a.mute else "auto", end_card=None if a.no_end_card else plan["sentence"])
    src = write_sources(work, plan)
    # Also export editable Premiere Pro / DaVinci Resolve FCP7 XML timeline with aligned stills
    W, H = R.ASPECTS[aspect]
    stills_dir = work / "stills"
    stills_dir.mkdir(parents=True, exist_ok=True)
    T, styled = R.prepare(shots, aspect, opts_from(a), a.cap_height)
    starts = info["starts"]
    v_items, markers = [], []
    for i, s in enumerate(shots):
        en = starts[i + 1] if i + 1 < len(shots) else info["end"]
        st_path = stills_dir / f"{i:02d}-{re.sub(r'[^a-z0-9]+', '', words[i].lower()) or 'shot'}.jpg"
        ov = R.label_overlay(s.host, (W, H), round(min(W, H) * 0.03)) if (not a.no_labels and s.host) else None
        R.frame(s, styled[i], T, (W, H), 0.0, max(0.01, en - starts[i]), opts_from(a), ov, None, None).save(st_path, quality=94)
        v_items.append({"path": str(st_path), "name": f"{words[i]} ({s.host})", "start_s": starts[i], "end_s": en, "is_still": True})
        markers.append({"time_s": starts[i], "name": words[i], "comment": s.meta.get("url") or s.host})
    wav_path = out.with_suffix(".audio.wav")
    a_items = [{"path": str(wav_path), "name": "supercut-audio", "start_s": 0.0, "end_s": info["end"], "duration_s": info["end"]}] if (not a.mute and wav_path.exists()) else []
    m_items = [{"path": str(Path(a.music).resolve()), "name": Path(a.music).stem, "start_s": 0.0, "end_s": info["end"], "duration_s": info["end"]}] if (not a.mute and a.music) else []
    xml_path = Path(a.xml) if getattr(a, "xml", None) else out.with_suffix(".xml")
    mc_xml.write_fcp7_xml(xml_path, out.stem, W, H, a.fps, v_items, audio_items=a_items, music_items=m_items, markers=markers)
    info["xml"] = str(xml_path)
    print(f"video: {out}\nxml: {xml_path}\nsources: {src}\n{json.dumps(info)}")


def cmd_make(a):
    work = Path(a.work)
    if not (work / "plan.json").exists() or a.refind:
        cmd_find(a)
    cmd_capture(a)
    try:
        cmd_check(a)
    except SystemExit as e:
        if e.code not in (0, 1):
            raise
        if e.code == 1:
            print("some shots fail the check: look at contact.jpg, re-pick with `pick`, then render.", file=sys.stderr)
    cmd_render(a)


def add_style(p):
    p.add_argument("--highlight", choices=["none", "marker", "box", "outline"], default="outline", help="one style for the whole film; outline is a thin ice-cyan stroke, no fill")
    p.add_argument("--vignette", choices=["none", "dark", "blur", "both"], default="both")
    p.add_argument("--push", type=float, default=0.07, help="slow push-in over each shot (0 = off)")
    p.add_argument("--punch", type=float, default=0.035, help="quick settle on the cut")
    p.add_argument("--paper", type=float, default=0.0, help="paper texture 0..1")
    p.add_argument("--grain", type=float, default=4.0, help="film grain amount (0 = off)")
    p.add_argument("--color", default="#86E4F0", help="highlight colour")
    p.add_argument("--y", type=float, default=0.5, help="vertical position of the word, 0..1")


def main():
    ap = argparse.ArgumentParser(description="Matchcut: every word of a sentence from a different real web page.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, sentence=False):
        if sentence:
            p.add_argument("sentence", nargs="?", default="")
        p.add_argument("--work", required=True, help="work folder")

    p = sub.add_parser("find", help="find candidate pages per word or phrase (RSS, HN, Wikipedia; or your own list)")
    common(p, True)
    p.add_argument("--phrases", nargs="+", help="capture multi-word phrases / quote cards instead of splitting single words")
    p.add_argument("--per-word", type=int, default=6)
    p.add_argument("--feeds")
    p.add_argument("--candidates", help="your own pages: .json {word: [urls]} or text 'word url' lines")
    p.add_argument("--refresh", action="store_true")
    p.set_defaults(fn=cmd_find)

    p = sub.add_parser("capture", help="capture every candidate page with the word measured")
    common(p)
    p.add_argument("--aspect", default="9:16", choices=list(R.ASPECTS))
    p.add_argument("--cap-height", type=float)
    p.add_argument("--tries", type=int, default=6)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--viewport", default="1280x900")
    p.add_argument("--force", action="store_true")
    p.add_argument("--allow-sensitive", action="store_true", help="do not avoid pages about death, war, crime, disasters or politics")
    p.set_defaults(fn=cmd_capture)

    p = sub.add_parser("image", help="use a picture of a page for a word (OCR finds it; approximate alignment)")
    common(p)
    p.add_argument("--image", required=True)
    p.add_argument("--word", required=True)
    p.add_argument("--url", help="where the picture comes from (credited in sources.md)")
    p.add_argument("--title")
    p.add_argument("--host", help="label shown on the label pill")
    p.add_argument("--nth", type=int, default=0, help="which repeat of the word in the sentence")
    p.add_argument("--aspect", choices=list(R.ASPECTS))
    p.add_argument("--cap-height", type=float)
    p.set_defaults(fn=cmd_image)

    p = sub.add_parser("pick", help="choose which captured page each word uses: word=candidate")
    common(p)
    p.add_argument("picks", nargs="+")
    p.add_argument("--all", action="store_true", help="apply to every repeat of the word")
    p.set_defaults(fn=cmd_pick)

    p = sub.add_parser("check", help="contact sheet and measured alignment error per shot")
    common(p)
    p.add_argument("--aspect", choices=list(R.ASPECTS))
    p.add_argument("--cap-height", type=float)
    p.add_argument("--tol", type=float, default=2.0)
    add_style(p)
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("render", help="render the MP4 and sources.md")
    common(p)
    p.add_argument("--out", required=True)
    p.add_argument("--aspect", choices=list(R.ASPECTS))
    p.add_argument("--music", help="music file: cuts land on its beats")
    p.add_argument("--bpm", type=float, default=124.0, help="cuts on a fixed grid (and a generated beat) when there is no music")
    p.add_argument("--step", type=int, default=1, help="cut every Nth beat")
    p.add_argument("--hold", type=int, default=4, help="beats to hold the last word")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--cap-height", type=float)
    p.add_argument("--no-labels", action="store_true", help="hide the small source label (sources.md still credits every page)")
    p.add_argument("--mute", action="store_true", help="no generated sound")
    p.add_argument("--no-end-card", action="store_true", help="no closing card with the whole sentence")
    p.add_argument("--xml", help="optional Premiere/Resolve XML output path (default: <out>.xml)")
    add_style(p)
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("make", help="find, capture, check and render in one go")
    common(p, True)
    p.add_argument("--phrases", nargs="+", help="capture multi-word phrases / quote cards instead of splitting single words")
    p.add_argument("--out", required=True)
    p.add_argument("--xml", help="optional Premiere/Resolve XML output path (default: <out>.xml)")
    p.add_argument("--aspect", default="9:16", choices=list(R.ASPECTS))
    p.add_argument("--per-word", type=int, default=6)
    p.add_argument("--feeds")
    p.add_argument("--candidates")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--refind", action="store_true")
    p.add_argument("--cap-height", type=float)
    p.add_argument("--tries", type=int, default=6)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--viewport", default="1280x900")
    p.add_argument("--force", action="store_true")
    p.add_argument("--allow-sensitive", action="store_true")
    p.add_argument("--tol", type=float, default=2.0)
    p.add_argument("--music")
    p.add_argument("--bpm", type=float, default=124.0)
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--hold", type=int, default=4)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--no-labels", action="store_true")
    p.add_argument("--mute", action="store_true")
    p.add_argument("--no-end-card", action="store_true")
    add_style(p)
    p.set_defaults(fn=cmd_make)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

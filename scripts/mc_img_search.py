#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow", "numpy"]
# ///
"""Keyless Wikimedia Commons real-sign / poster photo finder + Apple Vision OCR filter.

Finds real photographs containing a target word in the physical scene (neon signs, marquees, street signs,
storefronts, posters), verifies EXIF orientation, filters with mc_ocr.find_word, ranks full-bleed framing
highest, and writes a ready-to-render manifest.json with full source attribution.

    uv run scripts/mc_img_search.py "CINEMA" --out ./work/cinema --count 9 --aspect 16:9
"""
import argparse
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mc_ocr  # noqa: E402
import mc_render as R  # noqa: E402

UA = "Supercut/1.0 (+https://refs.video)"


def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _clean_title(title):
    s = re.sub(r"^File:", "", title)
    s = re.sub(r"\.[^.]+$", "", s)
    s = re.sub(r"\s*\([^)]*\)$", "", s).strip()
    return s[:48] or "Sign"


def _strip_tags(raw):
    return re.sub(r"<[^>]+>", "", html.unescape(raw or "")).strip()


def search_commons_images(word, limit_per_query=15):
    queries = [
        f'"{word}" neon sign',
        f'"{word}" marquee OR facade',
        f'"{word}" street sign',
        f'"{word}" sign vintage OR night',
    ]
    seen, titles = set(), []
    for q in queries:
        url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query",
            "list": "search",
            "srnamespace": "6",
            "srsearch": f"{q} filetype:bitmap",
            "srlimit": str(limit_per_query),
            "format": "json",
        })
        try:
            data = _get_json(url)
        except Exception:
            continue
        for item in data.get("query", {}).get("search", []):
            t = item.get("title", "")
            if t not in seen and t.lower().endswith((".jpg", ".jpeg", ".png")):
                seen.add(t)
                titles.append(t)
    return titles


def fetch_image_infos(titles, max_titles=45):
    infos = []
    for i in range(0, min(len(titles), max_titles), 20):
        batch = titles[i:i + 20]
        url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query",
            "titles": "|".join(batch),
            "prop": "imageinfo",
            "iiprop": "url|size|extmetadata",
            "iiurlwidth": "1800",
            "format": "json",
        })
        try:
            pages = _get_json(url).get("query", {}).get("pages", {}).values()
        except Exception:
            continue
        for p in pages:
            ii = (p.get("imageinfo") or [None])[0]
            if not ii or ii.get("width", 0) < 900 or ii.get("height", 0) < 600:
                continue
            ext = ii.get("extmetadata") or {}
            lic = _strip_tags((ext.get("LicenseShortName") or {}).get("value"))
            desc_url = ii.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(p['title'])}"
            infos.append({
                "title": p["title"],
                "img_url": ii.get("thumburl") or ii.get("url"),
                "url": desc_url,
                "license": lic or "Wikimedia Commons",
                "w": ii.get("width", 0),
                "h": ii.get("height", 0),
            })
    return infos


def find_sign_photos(word, out_dir, count=9, aspect="16:9", min_word_px=140):
    """Download, OCR-filter, and edge-verify real photographs containing `word` in the physical scene."""
    out = Path(out_dir).resolve()
    cand_dir = out / "candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)
    W, H = R.ASPECTS[aspect]
    target_w = W * 0.46

    titles = search_commons_images(word)
    infos = fetch_image_infos(titles)

    scored = []
    for idx, info in enumerate(infos):
        dst = cand_dir / f"{idx:03d}.jpg"
        try:
            if not dst.exists():
                req = urllib.request.Request(info["img_url"], headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    dst.write_bytes(resp.read())
            im = ImageOps.exif_transpose(Image.open(dst)).convert("RGB")
            im.save(dst, quality=94)
            _engine, hits = mc_ocr.find_word(dst, word)
            if not hits:
                continue
            x0, y0, x1, y1 = hits[0]
            bw, bh = x1 - x0, y1 - y0
            if bw < min_word_px or bh < 24:
                continue
            scale = target_w / bw
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            full_bleed = (
                cx >= (W / 2.0) / scale
                and (im.width - cx) >= (W / 2.0) / scale
                and cy >= (H / 2.0) / scale
                and (im.height - cy) >= (H / 2.0) / scale
            )
            scored.append((
                1 if full_bleed else 0,
                bw,
                {
                    "image": str(dst),
                    "label": _clean_title(info["title"]),
                    "url": info["url"],
                    "license": info["license"],
                    "word_px": round(bw, 1),
                    "full_bleed": full_bleed,
                },
            ))
        except Exception:
            continue

    scored.sort(key=lambda x: (-x[0], -x[1]))
    picks = [item for _, _, item in scored[:count]]
    manifest = out / "manifest.json"
    manifest.write_text(json.dumps(picks, indent=2, ensure_ascii=False))
    return {"manifest": str(manifest), "found": len(picks), "scanned": len(infos), "items": picks}


def main():
    ap = argparse.ArgumentParser(description="Find real-world sign/marquee photos matching a word via Apple Vision OCR / Tesseract.")
    ap.add_argument("word", help="target word present inside real photos (e.g. CINEMA)")
    ap.add_argument("--out", required=True, help="output work directory for candidates + manifest.json")
    ap.add_argument("--count", type=int, default=9)
    ap.add_argument("--aspect", default="16:9", choices=list(R.ASPECTS))
    ap.add_argument("--min-word-px", type=int, default=140)
    a = ap.parse_args()
    res = find_sign_photos(a.word, a.out, count=a.count, aspect=a.aspect, min_word_px=a.min_word_px)
    print(json.dumps({"manifest": res["manifest"], "found": res["found"], "scanned": res["scanned"]}, indent=2))


if __name__ == "__main__":
    main()

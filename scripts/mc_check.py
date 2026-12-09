#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow", "numpy"]
# ///
"""Self-check: a contact sheet, plus a measured alignment error per shot.

For every chosen page the same transform the renderer uses is applied to the ink mask of the word and to the mask
with the probe letter H beside it. From the pixels of the result we measure:
  dx      word ink centre minus the frame centre line (px)
  dbase   baseline minus the target baseline (px)
  dcap    cap height minus the target cap height (px)
and, from the real page pixels, the word's contrast against the page around it (0..1; under 0.30 is hard to read).
A shot passes when |dx|, |dbase| and |dcap| are all within --tol (default 2 px) and contrast is at least 0.30.
Claude then looks at the contact sheet: right word, readable, real page, no cookie wall, no blank page.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

import mc_render as R

TOL = 2.0
MIN_CONTRAST = 0.30


def ink_box(gray, thr=170):
    m = gray < thr
    if m.sum() < 6:
        return None
    ys = np.where(m.any(axis=1))[0]
    xs = np.where(m.any(axis=0))[0]
    cov = 1.0 - gray.astype(np.float32) / 255.0
    rows, cols = cov.max(axis=1), cov.max(axis=0)
    x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]
    lo = lambda a, i: i + (1.0 - float(a[i])) if a[i] < 0.999 else float(i)
    hi = lambda a, i: (i + float(a[i])) if a[i] < 0.999 else float(i + 1)
    return lo(cols, x0), lo(rows, y0), hi(cols, x1), hi(rows, y1)


def contrast_of(img, mask):
    """How much the word stands out from the page right around it, from real pixels. 0..1."""
    m, ring = R.ring_masks(mask)
    if m is None or ring.sum() < 8:
        return 0.0
    lum = np.asarray(img.convert("L").resize(m.shape[::-1], Image.BOX), dtype=np.float32)
    # ink colour: the pixels at the core of the strokes (a high-resolution median would be the same)
    ink_l = float(np.median(lum[m]))
    return abs(ink_l - float(np.median(lum[ring]))) / 255.0


def measure(shot, T, size, y=0.5):
    """Apply the render transform to the masks (zoom 1) and measure the word in the frame."""
    W, H = size
    target = (W / 2, H * y)
    data = R.affine_for(shot, T, target, 1.0)
    mw = np.asarray(R.warp(shot.mask, data, size, 255, Image.BILINEAR), dtype=np.uint8)
    out = {"dx": None, "dbase": None, "dcap": None}
    bw = ink_box(mw)
    if bw is None:
        return out
    out["cx"] = (bw[0] + bw[2]) / 2
    out["dx"] = out["cx"] - W / 2
    if shot.probe is not None:
        mp = np.asarray(R.warp(shot.probe, data, size, 255, Image.BILINEAR), dtype=np.uint8)
        diff = np.minimum(mp.astype(np.int16) - mw.astype(np.int16), 0)
        bp = ink_box((255 + diff).astype(np.uint8))
        if bp:
            out["base"] = bp[3]
            out["cap"] = bp[3] - bp[1]
            out["dbase"] = bp[3] - (H * y + T / 2)
            out["dcap"] = (bp[3] - bp[1]) - T
    return out


def run_check(shots, words, hosts, aspect, T, opts, out_dir, tol=TOL, cap=None, log=print):
    """Returns the per-shot report and writes contact.jpg and contact_guides.jpg into out_dir."""
    W, H = R.ASPECTS[aspect]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    styled = [R.style_source(s, opts) for s in shots]
    report = []
    seen_hosts = {}
    tiles, tiles_g = [], []
    tile_w = 270 if H > W else 480
    tile_h = round(tile_w * H / W)
    f_cap = ImageFont.truetype(str(R.FONTS / "DMMono-Medium.ttf"), 15)
    for k, (s, st) in enumerate(zip(shots, styled)):
        m = measure(s, T, (W, H), opts.get("y", 0.5))
        fr = R.frame(s, st, T, (W, H), 0.12, 0.45, opts)
        # contrast on the real page pixels at the same transform
        data = R.affine_for(s, T, (W / 2, H * opts.get("y", 0.5)), 1.0)
        page = R.warp(s.img, data, (W, H), s.bg)
        mask = R.warp(s.mask, data, (W, H), 255, Image.BILINEAR)
        con = contrast_of(page, mask)
        errs = [abs(v) for v in (m.get("dx"), m.get("dbase"), m.get("dcap")) if v is not None]
        worst = max(errs) if errs else None
        ok = worst is not None and worst <= tol and con >= MIN_CONTRAST and len(errs) == 3
        seen_hosts[hosts[k]] = seen_hosts.get(hosts[k], 0) + 1
        rep = {"word": words[k], "host": hosts[k], "dx": m.get("dx"), "dbase": m.get("dbase"), "dcap": m.get("dcap"),
               "worst_px": worst, "contrast": round(con, 3), "pass": bool(ok)}
        report.append(rep)
        for lst, guides in ((tiles, False), (tiles_g, True)):
            im = fr.copy()
            if guides:
                d = ImageDraw.Draw(im)
                ty = H * opts.get("y", 0.5)
                d.rectangle((0, ty - T / 2, W, ty + T / 2), outline=(134, 228, 240), width=2)
                d.line((W / 2, 0, W / 2, H), fill=(134, 228, 240), width=2)
            im = im.resize((tile_w, tile_h), Image.LANCZOS)
            lst.append(im)
    for r in report:
        r["host_repeats"] = seen_hosts[r["host"]] > 1
    cols = 4 if H > W else 3
    rows = (len(tiles) + cols - 1) // cols
    cap_h = 44
    for name, tl in (("contact.jpg", tiles), ("contact_guides.jpg", tiles_g)):
        sheet = Image.new("RGB", (cols * tile_w + (cols + 1) * 8, rows * (tile_h + cap_h) + (rows + 1) * 8), (12, 12, 13))
        d = ImageDraw.Draw(sheet)
        for i, im in enumerate(tl):
            cx, cy = 8 + (i % cols) * (tile_w + 8), 8 + (i // cols) * (tile_h + cap_h + 8)
            sheet.paste(im, (cx, cy))
            r = report[i]
            col = (134, 228, 240) if r["pass"] else (255, 120, 120)
            w = r["worst_px"]
            d.text((cx + 2, cy + tile_h + 4), f"{i + 1}. {r['word']}  {'ok' if r['pass'] else 'FIX'}", font=f_cap, fill=col)
            d.text((cx + 2, cy + tile_h + 22), f"{r['host'][:14]} {w:.1f}px c{r['contrast']:.2f}" if w is not None else r["host"], font=f_cap, fill=(160, 162, 165))
        sheet.save(out_dir / name, quality=90)
    (out_dir / "check.json").write_text(json.dumps({"tol_px": tol, "min_contrast": MIN_CONTRAST, "cap": T, "shots": report}, indent=1))
    return report

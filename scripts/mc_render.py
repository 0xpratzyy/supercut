#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow", "numpy"]
# ///
"""Align, style and render. Pure Pillow + numpy + ffmpeg: no browser, no network.

Align: every captured page carries the measured ink box, baseline and cap height of its word. One affine transform per
shot (scale so the cap height equals the target, translate so the cap-box centre sits at the target point) puts the
word at the same place, at the same size, on every page. The page behind it is whatever the page looked like.

Style (all optional): highlight (none|marker|box|outline), vignette (none|dark|blur|both), a slight push-in, paper
and grain texture, and a small source label per page.

Cuts are placed on beats from a music file (beats.py) or a fixed bpm, snapped to frames.
"""
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = HERE.parent / "fonts"

ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}
CAP_DEFAULT = {"9:16": 170, "16:9": 190, "1:1": 160, "4:5": 165}
MAX_WORD_W = 0.84  # widest word may use this share of the frame width


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# --- alignment -------------------------------------------------------------------------------------------------

class Shot:
    """A captured page and where its word is."""

    def __init__(self, meta):
        self.meta = meta
        self.img = Image.open(meta["image"]).convert("RGB")
        self.mask = Image.open(meta["mask"]).convert("L")
        self.probe = Image.open(meta["probe"]).convert("L") if meta.get("probe") else None
        x0, y0, x1, y1 = meta["ink"]
        self.cx = (x0 + x1) / 2
        self.baseline = meta["baseline"]
        self.cap = meta["cap_h"]
        self.cy = self.baseline - self.cap / 2
        self.ink_w = x1 - x0
        self.bg = tuple(int(v) for v in meta.get("bg", (255, 255, 255)))
        self.host = meta.get("host") or ""
        self.lum = self._ring_luminance()

    def _ring_luminance(self):
        """Brightness of the page right around the word (0..1), from real pixels: decides marker vs outline styling."""
        v = ring_luminance(self.img, self.mask)
        return luminance(self.bg) if v is None else v


def ring_masks(mask, down=4):
    """(ink, ring) boolean masks at 1/down resolution: ring = a band around the ink, for contrast measurements."""
    small = mask.resize((max(1, mask.width // down), max(1, mask.height // down)), Image.BOX)
    m = np.asarray(small, dtype=np.uint8) < 200
    if m.sum() < 4:
        return None, None
    im = Image.fromarray((m * 255).astype(np.uint8))
    r_far, r_near = 41 // down | 1, 9 // down | 1
    grown = np.asarray(im.filter(ImageFilter.MaxFilter(max(r_far, 3)))) > 0
    near = np.asarray(im.filter(ImageFilter.MaxFilter(max(r_near, 3)))) > 0
    return m, grown & ~near


def ring_luminance(img, mask, down=4):
    m, ring = ring_masks(mask, down)
    if m is None or ring.sum() < 8:
        return None
    small = img.convert("L").resize(m.shape[::-1], Image.BOX)
    return float(np.median(np.asarray(small, dtype=np.float32)[ring])) / 255.0


def target_cap(shots, aspect, cap=None):
    """One cap height for the whole film: the default for the aspect, shrunk until the widest word fits."""
    W, H = ASPECTS[aspect]
    t = cap or CAP_DEFAULT[aspect]
    for s in shots:
        wmax = MAX_WORD_W * W
        t = min(t, wmax * s.cap / max(s.ink_w, 1))
    return t


def affine_for(shot, cap_t, target, k_zoom=1.0):
    """Return (a, c_x, c_y) so that out = (src - centre) * k + target, as PIL's inverse affine data."""
    k = cap_t / shot.cap * k_zoom
    tx, ty = target
    inv = 1.0 / k
    return (inv, 0, shot.cx - tx * inv, 0, inv, shot.cy - ty * inv)


def prescale(shot, cap_t):
    """When the page has to shrink, shrink it once with Lanczos so the per-frame transform stays a clean resample."""
    k = cap_t / shot.cap
    if k >= 0.95:
        return
    w, h = shot.img.size
    nw, nh = max(1, round(w * k)), max(1, round(h * k))
    shot.img = shot.img.resize((nw, nh), Image.LANCZOS)
    shot.mask = shot.mask.resize((nw, nh), Image.LANCZOS)
    if shot.probe:
        shot.probe = shot.probe.resize((nw, nh), Image.LANCZOS)
    shot.cx, shot.cy, shot.baseline, shot.cap, shot.ink_w = (shot.cx * k, shot.cy * k, shot.baseline * k, shot.cap * k, shot.ink_w * k)


def warp(img, data, size, fill, resample=Image.BICUBIC):
    return img.transform(size, Image.AFFINE, data, resample=resample, fillcolor=fill)


# --- style -----------------------------------------------------------------------------------------------------

def luminance(rgb):
    r, g, b = rgb
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def style_source(shot, opts):
    """Bake the per-page look into the source image (once per shot): highlight, vignette. Same pixels as the mask."""
    img = shot.img
    W, H = img.size
    x0, y0, x1, y1 = shot.meta["ink"]
    k = shot.cap / shot.meta["cap_h"]  # 1.0 unless prescaled
    x0, y0, x1, y1 = x0 * k, y0 * k, x1 * k, y1 * k
    cap = shot.cap
    padx, pady = cap * (0.14 if opts.get("highlight", "marker") == "box" else 0.22), cap * 0.20
    bx = (x0 - padx, shot.baseline - cap - pady, x1 + padx, shot.baseline + pady + (y1 - shot.baseline if y1 > shot.baseline else 0))
    vig = opts.get("vignette", "both")
    if vig != "none":
        base = img
        if vig in ("blur", "both"):
            base = base.filter(ImageFilter.GaussianBlur(cap * 0.045))
        if vig in ("dark", "both"):
            amount = 0.20 if vig == "both" else 0.34
            dark = Image.new("RGB", img.size, (0, 0, 0))
            base = Image.blend(base, dark, amount * (1.0 if shot.lum > 0.5 else 0.5))
            if shot.lum > 0.5:
                img = Image.blend(img, dark, 0.07)   # the word's own page dips a little too, so white pages do not glow
        m = Image.new("L", img.size, 0)
        d = ImageDraw.Draw(m)
        d.rounded_rectangle((bx[0] - cap * 0.5, bx[1] - cap * 0.75, bx[2] + cap * 0.5, bx[3] + cap * 0.75), radius=cap * 0.5, fill=255)
        m = m.filter(ImageFilter.GaussianBlur(cap * 0.55))
        img = Image.composite(img, base, m)
    hl = opts.get("highlight", "marker")
    col = hex_rgb(opts.get("color", "#86E4F0"))
    if hl == "marker":
        layer = Image.new("RGB", img.size, (255, 255, 255))
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle((bx[0] + padx * 0.4, shot.baseline - cap * 1.12, bx[2] - padx * 0.4, shot.baseline + cap * 0.28),
                            radius=cap * 0.12, fill=col)
        if shot.lum > 0.5:
            img = ImageChops.multiply(img, layer)
        else:
            # dark page: a filled marker would swallow light type, so draw the box outline instead
            d2 = ImageDraw.Draw(img)
            d2.rounded_rectangle((bx[0] + padx * 0.4, shot.baseline - cap * 1.12, bx[2] - padx * 0.4, shot.baseline + cap * 0.28),
                                 radius=cap * 0.12, outline=col, width=max(3, round(cap * 0.04)))
    elif hl == "box":
        d = ImageDraw.Draw(img)
        w = max(3, round(cap * 0.045))
        d.rounded_rectangle((bx[0], shot.baseline - cap * 1.18, bx[2], shot.baseline + cap * 0.34), radius=cap * 0.16, outline=col, width=w)
    elif hl == "outline":
        # a thin ice-cyan stroke hugging the letters, no fill and no underline. A hairline of graphite outside it keeps it
        # readable on white pages, where a cyan line alone would vanish.
        ink = ImageChops.invert(shot.mask).filter(ImageFilter.MaxFilter(3))
        r1 = max(3, round(cap * 0.030))
        r2 = r1 + max(2, round(cap * 0.014))
        g1 = ink.filter(ImageFilter.MaxFilter(r1 * 2 + 1))
        g2 = ink.filter(ImageFilter.MaxFilter(r2 * 2 + 1))
        dark_ring = ImageChops.subtract(g2, g1).point(lambda v: 255 if v > 40 else 0)
        cyan_ring = ImageChops.subtract(g1, ink).point(lambda v: 255 if v > 40 else 0)
        img = Image.composite(Image.new("RGB", img.size, (12, 12, 13)), img, dark_ring.filter(ImageFilter.GaussianBlur(0.8)))
        img = Image.composite(Image.new("RGB", img.size, col), img, cyan_ring.filter(ImageFilter.GaussianBlur(0.5)))
    return img


def paper_texture(size, seed=7, strength=0.10):
    rng = np.random.default_rng(seed)
    w, h = size
    coarse = rng.standard_normal((h // 6 + 1, w // 6 + 1)).astype(np.float32)
    fine = rng.standard_normal((h, w)).astype(np.float32)
    big = np.asarray(Image.fromarray(coarse).resize((w, h), Image.BICUBIC))
    t = 1.0 + strength * (0.55 * big + 0.45 * fine) * 0.35
    return np.clip(t, 0.8, 1.2)


def label_overlay(text, size, font_px):
    """Small source label, bottom centre, on a translucent pill."""
    W, H = size
    f = ImageFont.truetype(str(FONTS / "DMMono-Medium.ttf"), font_px)
    tw = f.getlength(text)
    padx, pady = font_px * 0.9, font_px * 0.5
    pw, ph = tw + 2 * padx, font_px + 2 * pady
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    x = (W - pw) / 2
    y = H - ph - H * 0.045
    d.rounded_rectangle((x, y, x + pw, y + ph), radius=ph / 2, fill=(12, 12, 13, 190))
    d.text((x + padx, y + pady - font_px * 0.08), text, font=f, fill=(242, 243, 244, 235))
    return ov


# --- timing ----------------------------------------------------------------------------------------------------

def cut_times(n_words, bpm=None, beats=None, step=1, hold_beats=4, fps=30, min_gap=0.3, start_beat=0):
    """Seconds where each word's page starts, plus the end time. Snapped to frames.
    beats: list of beat times in seconds (from a music file) or None for a fixed bpm."""
    if beats:
        bt = list(beats)
        period = float(np.median(np.diff(bt))) if len(bt) > 1 else 0.5
        while period * step < min_gap:
            step += 1
        first = bt[start_beat]
        idx = [start_beat + i * step for i in range(n_words)]
        if idx[-1] + 1 >= len(bt):
            raise SystemExit("the music is too short for this sentence")
        starts = [bt[i] - first for i in idx]
        end = bt[min(len(bt) - 1, idx[-1] + max(1, int(round(hold_beats / step)) * step))] - first
        offset = first
    else:
        period = 60.0 / bpm
        while period * step < min_gap:
            step += 1
        starts = [i * step * period for i in range(n_words)]
        end = starts[-1] + hold_beats * period
        offset = 0.0
    starts = [round(t * fps) / fps for t in starts]
    end = round(end * fps) / fps
    return starts, end, offset, period * step


# --- render ----------------------------------------------------------------------------------------------------

def ease_out(x):
    return 1 - (1 - x) ** 3


def zoom_at(t, dur, push, punch):
    p = min(max(t / max(dur, 1e-3), 0.0), 1.0)
    return 1.0 + push * p + punch * math.exp(-t * 26.0)


def prepare(shots, aspect, opts, cap=None):
    W, H = ASPECTS[aspect]
    T = target_cap(shots, aspect, cap)
    prepared = []
    for s in shots:
        prescale(s, T)
        prepared.append(style_source(s, opts))
    return T, prepared


def frame(shot, styled, T, size, t, dur, opts, label=None, paper=None, grain=None):
    W, H = size
    z = zoom_at(t, dur, opts.get("push", 0.07), opts.get("punch", 0.035))
    target = (W / 2, H * opts.get("y", 0.5))
    data = affine_for(shot, T, target, z)
    # zoom about the word: the cap-box centre stays at the target, so the word stays locked at the same place
    img = warp(styled, data, size, shot.bg)
    arr = np.asarray(img, dtype=np.float32)
    if paper is not None:
        arr = arr * paper[..., None]
    if grain is not None:
        arr = arr + grain[..., None]
    # brightness punch on the cut frame
    flash = 22.0 * math.exp(-t * 40.0)
    arr = arr + flash
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if label is not None:
        out = Image.alpha_composite(out.convert("RGBA"), label).convert("RGB")
    return out


def end_card_image(sentence, size, n_pages, footer="made with supercut", subtitle=None):
    """A closing card on graphite: the whole sentence in one piece, so the viewer can read what the cuts spelled."""
    W, H = size
    img = Image.new("RGB", size, (12, 12, 13))
    d = ImageDraw.Draw(img)
    path = FONTS / "Figtree[wght].ttf"
    px = int(min(W, H) * (0.115 if H > W else 0.105))
    for _ in range(30):
        f = ImageFont.truetype(str(path), px)
        try:
            f.set_variation_by_axes([600])
        except Exception:
            pass
        words, lines, cur = sentence.split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if f.getlength(t) <= W * (0.7 if H > W else 0.8):
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) <= (5 if H > W else 3) and all(f.getlength(l) <= W * 0.84 for l in lines):
            break
        px = int(px * 0.92)
    lh = px * 1.12
    y = H / 2 - lh * len(lines) / 2 - px * 0.25
    for l in lines:
        d.text((W / 2, y), l, font=f, fill=(242, 243, 244), anchor="mt")
        y += lh
    m = ImageFont.truetype(str(FONTS / "DMMono-Medium.ttf"), round(min(W, H) * 0.026))
    sub_text = subtitle if subtitle is not None else f"{n_pages} words, {n_pages} real pages"
    d.text((W / 2, y + px * 0.5), sub_text, font=m, fill=(134, 228, 240), anchor="mt")
    d.text((W / 2, H - H * 0.07), footer, font=m, fill=(120, 122, 126), anchor="mt")
    return img


def render_video(shots, words, aspect, out_path, opts, music=None, bpm=None, beats_json=None, fps=30, cap=None,
                 hold_beats=4, step=1, labels=True, audio_mode="auto", end_card=None, log=print, tmp=None):
    card_beats = 3
    import mc_audio
    W, H = ASPECTS[aspect]
    n = len(shots)
    beats = None
    if beats_json:
        bj = json.loads(Path(beats_json).read_text())
        beats = [t / 1000.0 for t in bj["times"]]
        bpm = bj.get("bpm", bpm)
        if opts.get("downbeat_start", True) and bj.get("downbeats"):
            first_down = bj["downbeats"][0] / 1000.0
            start_beat = int(np.argmin([abs(b - first_down) for b in beats]))
        else:
            start_beat = 0
    else:
        start_beat = 0
        bpm = bpm or 120.0
    starts, end, offset, gap = cut_times(n, bpm=None if beats else bpm, beats=beats, step=step, hold_beats=hold_beats,
                                         fps=fps, start_beat=start_beat)
    card_start = None
    if end_card:
        card_start = end
        end = round((end + card_beats * gap) * fps) / fps
    T, styled = prepare(shots, aspect, opts, cap)
    log(f"cap height {T:.1f}px, cuts every {gap:.3f}s ({60.0 / gap:.0f} cuts/min), {n} words, {end:.2f}s")
    total_frames = int(round(end * fps))
    rng = np.random.default_rng(11)
    grain_amt = opts.get("grain", 4.0)
    grain_pool = [rng.standard_normal((H, W)).astype(np.float32) * grain_amt for _ in range(12)] if grain_amt > 0 else [None]
    paper = paper_texture((W, H), strength=opts.get("paper", 0.0)) if opts.get("paper", 0.0) > 0 else None
    overlays = []
    for s in shots:
        overlays.append(label_overlay(s.host, (W, H), round(min(W, H) * 0.03)) if labels and s.host else None)
    tmp = Path(tmp or out_path).with_suffix(".audio.wav")
    dur, cut_s = end, starts + ([card_start] if card_start is not None else [])
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    amap = []
    if audio_mode != "none":
        if music:
            sfx = mc_audio.synth(dur, cut_s, bed=False, sfx=True)
            mc_audio.write_wav(tmp, sfx)
            cmd += ["-ss", f"{offset:.4f}", "-i", str(music), "-i", str(tmp)]
            filt = (f"[1:a]atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={max(0, dur - 0.5):.3f}:d=0.5,volume=0.8[m];"
                    f"[m][2:a]amix=inputs=2:normalize=0,alimiter=limit=0.95[a]")
            cmd += ["-filter_complex", filt]
            amap = ["-map", "[a]"]
        else:
            mc_audio.write_wav(tmp, mc_audio.synth(dur, cut_s, bpm=bpm, bed=True, sfx=True))
            cmd += ["-i", str(tmp)]
            amap = ["-map", "1:a"]
    cmd += ["-map", "0:v"] + amap
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    if amap:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.3f}"]
    cmd += [str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    sizes = (W, H)
    card_img = end_card_image(end_card, sizes, n) if end_card else None
    try:
        for f in range(total_frames):
            t_abs = f / fps
            if card_start is not None and t_abs >= card_start - 1e-6:
                tc = t_abs - card_start
                a = min(1.0, tc / 0.18)
                im = card_img if tc >= 0.18 else Image.blend(Image.new("RGB", sizes, (12, 12, 13)), card_img, ease_out(a))
                proc.stdin.write(im.tobytes())
                continue
            i = max(k for k in range(n) if starts[k] <= t_abs + 1e-6)
            nxt = starts[i + 1] if i + 1 < n else (card_start if card_start is not None else end)
            t = t_abs - starts[i]
            fr = frame(shots[i], styled[i], T, sizes, t, nxt - starts[i], opts, overlays[i], paper, grain_pool[f % len(grain_pool)])
            proc.stdin.write(fr.tobytes())
        proc.stdin.close()
        rc = proc.wait()
    except BrokenPipeError:
        rc = proc.wait()
    if rc != 0:
        raise SystemExit(f"ffmpeg failed ({rc})")
    return {"cap": T, "starts": starts, "end": end, "bpm": bpm, "gap": gap, "frames": total_frames}

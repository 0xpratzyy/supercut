#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow", "numpy"]
# ///
"""Visual Match Cut: lock faces/eyes, objects, logos, or salient subjects across a folder of photos/stills and cut on the beat.

    uv run scripts/mc_visual.py make ./photos/*.jpg --work work/faces --out faces.mp4 --anchor auto --aspect 9:16 --bpm 124
    uv run scripts/mc_visual.py make --manifest items.json --work work/objs --out objs.mp4 --anchor box --aspect 16:9

Anchor modes:
  auto      uses explicit box/eyes if given in manifest -> macOS Vision face/eye lock if faces found -> saliency lock
  face      locks both eyes horizontally & matches inter-pupillary distance (classic photo-every-day / character match cut)
  saliency  estimates subject center & scale from contrast + edge density (logos, products, objects)
  box       uses explicit [x, y, w, h] boxes from manifest (normalized 0..1 or pixels)
  center    clean center-fill framing on the beat

Outputs: aligned frames, visual.check.json, contact.jpg + contact_guides.jpg (with cyan crosshairs),
beat-synced MP4, sources.md, and an editable Premiere Pro / DaVinci Resolve FCP7 XML timeline.
"""
import argparse
import hashlib
import json
import math
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mc_audio  # noqa: E402
import mc_ocr  # noqa: E402
import mc_render as R  # noqa: E402
import mc_xml  # noqa: E402

VISION_FACE = Path.home() / ".cache" / "supercut" / "vision-face"
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}


_VISION_FACE_FAILED = False


def vision_face_path():
    """The helper binary for this copy of main.swift: named by a hash of its source, so a changed helper is rebuilt and
    two installed copies of Supercut never run each other's build."""
    src = HERE / "vision-face" / "main.swift"
    h = hashlib.sha1(src.read_bytes()).hexdigest()[:10] if src.exists() else "none"
    return VISION_FACE.parent / f"vision-face-{h}"


def ensure_vision_face():
    """The Apple Vision face helper, built on first use (macOS only). A failed build is remembered for the rest of the
    run and said once, instead of retried on every frame."""
    global _VISION_FACE_FAILED
    if platform.system() != "Darwin":
        return None
    p = vision_face_path()
    if p.exists():
        return p
    src = HERE / "vision-face" / "main.swift"
    if _VISION_FACE_FAILED or not src.exists():
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(["swiftc", "-O", str(src), "-o", str(p)], capture_output=True, text=True)
        ok = r.returncode == 0 and p.exists()
        why = (r.stderr.strip().splitlines() or ["unknown error"])[-1]
    except FileNotFoundError:
        ok, why = False, "swiftc not found (install the Xcode command line tools)"
    if not ok:
        _VISION_FACE_FAILED = True
        print(f"supercut: could not build the Apple Vision face helper: {why}", file=sys.stderr)
        return None
    return p


def detect_face(image_path):
    """Return {'eyes': [(lx, ly), (rx, ry)], 'box': [x, y, w, h]} in pixel coords or None."""
    bin_p = ensure_vision_face()
    if not bin_p:
        return None
    r = subprocess.run([str(bin_p), str(image_path)], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    try:
        d = json.loads(r.stdout.strip())
    except Exception:
        return None
    if not d.get("ok"):
        return None
    return d


def detect_faces(paths, chunk=200):
    """detect_face for many images: one vision-face process per batch of `chunk` paths. Returns one entry per path, in
    order: the face dict, or None where no face (or no Vision at all, off macOS)."""
    paths = [str(p) for p in paths]
    out = [None] * len(paths)
    bin_p = ensure_vision_face()
    if not bin_p:
        return out
    for lo in range(0, len(paths), chunk):
        part = paths[lo:lo + chunk]
        r = subprocess.run([str(bin_p), *part], capture_output=True, text=True)
        lines = r.stdout.splitlines() if r.returncode == 0 else []
        if len(lines) != len(part):
            # not a batch-capable helper (or it crashed part-way): one call per image, slower but right
            for k, pth in enumerate(part):
                out[lo + k] = detect_face(pth)
            continue
        for k, line in enumerate(lines):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("ok"):
                out[lo + k] = d
    return out


def detect_circle(im, near=None, min_frac=None):
    """Detect the dominant circle [cx, cy, diameter] in image pixels using gradient-voted Hough voting (pure NumPy).
    `near` = (cx, cy, diameter) from the previous video frame: only nearby sizes and positions are searched, so a
    clip's lock follows its object instead of jumping to another round thing. `min_frac`: the circle is at least this
    share of the picture's short side (the manifest's `min_circle`), to pick a fan's rim over its hub."""
    W, H = im.size
    scale = min(1.0, 240.0 / max(W, H))
    sw, sh = max(32, int(round(W * scale))), max(32, int(round(H * scale)))
    small = im.resize((sw, sh), Image.Resampling.BILINEAR).convert("L").filter(ImageFilter.GaussianBlur(radius=1.1))
    arr = np.asarray(small, dtype=np.float32)

    gx = arr[1:-1, 2:] - arr[1:-1, :-2]
    gy = arr[2:, 1:-1] - arr[:-2, 1:-1]
    mag = np.hypot(gx, gy)
    thr = max(6.0, float(np.percentile(mag, 84)))
    ys, xs = np.where(mag >= thr)
    if len(xs) < 16:
        d = min(W, H) * 0.5
        return W / 2.0, H / 2.0, d

    if len(xs) > 2600:
        idx = np.argpartition(mag[ys, xs], -2600)[-2600:]
        ys, xs = ys[idx], xs[idx]

    ex = (xs + 1).astype(np.float32)
    ey = (ys + 1).astype(np.float32)
    m = mag[ys, xs]
    ux = gx[ys, xs] / m
    uy = gy[ys, xs] / m

    min_dim = min(sw, sh)
    r_min = max(8, int(round(min_dim * 0.14)))
    r_max = max(r_min + 4, int(round(min_dim * 0.48)))
    if min_frac:
        r_min = max(r_min, min(r_max - 2, int(round(min_dim * float(min_frac) / 2.0))))
    radii = np.arange(r_min, r_max + 1, 1, dtype=np.float32)

    yy, xx = np.mgrid[0:sh, 0:sw]
    center_prior = 0.55 + 0.45 * np.exp(-(((xx / sw - 0.5) / 0.55) ** 2 + ((yy / sh - 0.5) / 0.55) ** 2))
    if near is not None:
        pcx, pcy, pd = near[0] * scale, near[1] * scale, near[2] * scale / 2.0
        lo, hi = max(4, int(math.floor(pd * 0.88))), max(5, int(math.ceil(pd * 1.12)))
        radii = np.arange(lo, hi + 1, 1, dtype=np.float32)
        sig = max(3.0, 0.12 * min_dim)
        center_prior = 0.25 + 0.75 * np.exp(-(((xx - pcx) ** 2 + (yy - pcy) ** 2) / (2.0 * sig * sig)))

    best_score = -1.0
    best_cx, best_cy, best_r = sw / 2.0, sh / 2.0, min_dim * 0.25

    for r in radii:
        acc = np.zeros((sh, sw), dtype=np.float32)
        for sign in (1.0, -1.0):
            cx_v = np.rint(ex + sign * r * ux).astype(np.int32)
            cy_v = np.rint(ey + sign * r * uy).astype(np.int32)
            valid = (cx_v >= 1) & (cx_v < sw - 1) & (cy_v >= 1) & (cy_v < sh - 1)
            np.add.at(acc, (cy_v[valid], cx_v[valid]), 1.0)
        # 3x3 neighborhood smooth tolerates slight lens / overhead ovalness
        sm = np.zeros_like(acc)
        sm[1:-1, 1:-1] = (
            acc[1:-1, 1:-1]
            + acc[:-2, 1:-1] + acc[2:, 1:-1] + acc[1:-1, :-2] + acc[1:-1, 2:]
            + 0.7 * (acc[:-2, :-2] + acc[:-2, 2:] + acc[2:, :-2] + acc[2:, 2:])
        )
        score_map = (sm / (float(r) ** 0.72)) * center_prior
        y_i, x_i = np.unravel_index(int(np.argmax(score_map)), score_map.shape)
        sc = float(score_map[y_i, x_i])
        if sc > best_score:
            best_score = sc
            best_cx, best_cy, best_r = float(x_i), float(y_i), float(r)

    return best_cx / scale, best_cy / scale, (2.0 * best_r) / scale


VID_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".ogv", ".mkv"}


def is_video(it):
    return Path(it["image"]).suffix.lower() in VID_EXTS


def probe_video(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    d = json.loads(out)
    st = d["streams"][0]
    return int(st["width"]), int(st["height"]), float(d.get("format", {}).get("duration") or 0.0)


def read_frames(path, start, dur, fps, speed=1.0, max_side=2160):
    """Decode `dur` seconds of a clip from `start` (source time), played at `speed`, as RGB frames at `fps`."""
    w, h, _ = probe_video(path)
    k = min(1.0, max_side / float(max(w, h)))
    ow, oh = max(2, int(round(w * k / 2)) * 2), max(2, int(round(h * k / 2)) * 2)
    speed = max(0.05, float(speed or 1.0))
    vf = f"setpts=(PTS-STARTPTS)/{speed:.6f},fps={fps},scale={ow}:{oh}:flags=lanczos"
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, float(start)):.3f}", "-t", f"{dur * speed + 0.5:.3f}", "-i", str(path),
           "-vf", vf, "-frames:v", str(max(1, int(math.ceil(dur * fps)))), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (ow * oh * 3)
    return [Image.frombuffer("RGB", (ow, oh), raw[i * ow * oh * 3:(i + 1) * ow * oh * 3], "raw", "RGB", 0, 1).copy() for i in range(n)]


def track_circle(frames, first, min_fit=0.5, band=0.035):
    """The circle through a clip, one (cx, cy, diameter) per frame: each frame is searched near the last good one,
    frames where it isn't found are filled in from their neighbours, and the path is smoothed so the lock is steady.
    Returns the per-frame circles and the median fit."""
    rows, prev = [], first
    for fr in frames:
        cx, cy, d = detect_circle(fr, near=prev)
        fit = circle_fit(fr, cx, cy, d, band_frac=band)
        rows.append((cx, cy, d, fit))
        if fit >= min_fit:
            prev = (cx, cy, d)
    arr = np.array(rows, dtype=np.float64)
    good = arr[:, 3] >= min_fit
    idx = np.arange(len(arr))
    if not good.any():
        arr[:, :3] = first
    else:
        for c in range(3):
            arr[:, c] = np.interp(idx, idx[good], arr[good, c])
    for c in range(3):
        col = arr[:, c]
        pad = np.pad(col, 2, mode="edge")
        med = np.array([np.median(pad[i:i + 5]) for i in range(len(col))])
        pad = np.pad(med, 3, mode="edge")
        arr[:, c] = np.convolve(pad, np.ones(7) / 7.0, mode="valid")
    return [tuple(r[:3]) for r in arr], float(np.median(arr[:, 3]))


FACE_MIN_HIT = 0.6  # share of a clip's frames that must hold the face, or the shot is dropped
FACE_JUMP = 0.12  # eye midpoint moving more than this share of the frame width between frames = a different shot or person
FACE_IPD_CHANGE = 0.30  # inter-pupil distance changing more than this = not the same face at the same distance
FACE_REACQUIRE = 0.2  # seconds without the face after which it is picked up again wherever it is (a reframe in the source)
EYE_METHODS = ("vision_eyes", "eyes_manifest")


def is_eye_lock(anchor):
    return anchor.get("method") in EYE_METHODS


def _smooth(col):
    pad = np.pad(col, 2, mode="edge")
    med = np.array([np.median(pad[i:i + 5]) for i in range(len(col))])
    pad = np.pad(med, 3, mode="edge")
    return np.convolve(pad, np.ones(7) / 7.0, mode="valid")


def track_face(frames, first_anchor, detect_max=960, fps=30.0):
    """The eye lock through a clip, one anchor per frame (same dict shape resolve_anchor gives for an eye lock, plus
    "hit": whether the eyes were really found on that frame). Eyes are detected on every frame in one batch. A frame is
    a miss if no eyes are found, the eye midpoint jumps more than FACE_JUMP of the frame width per 1/30 s from the last
    good frame, or the inter-pupil distance changes more than FACE_IPD_CHANGE (b-roll, someone else's face). After
    FACE_REACQUIRE seconds of misses the face is picked up again wherever it is (the source cut to a new framing), as
    long as its size matches. Misses are filled from their neighbours and the path is smoothed (median 5, box 7), each
    stretch between reacquisitions on its own. Returns (anchors, hit_rate)."""
    n = len(frames)
    if n == 0:
        return [], 0.0
    method = first_anchor.get("method", "vision_eyes")
    with tempfile.TemporaryDirectory() as td:
        paths, ks = [], []
        for i, fr in enumerate(frames):
            k = min(1.0, detect_max / float(max(fr.size)))
            im = fr if k >= 1.0 else fr.resize((max(2, int(round(fr.width * k))), max(2, int(round(fr.height * k)))), Image.Resampling.BILINEAR)
            pth = Path(td) / f"{i:05d}.jpg"
            im.convert("RGB").save(pth, quality=88)
            paths.append(pth)
            ks.append(k)
        dets = detect_faces(paths)
    # rows of (cx, cy, ipd, angle) per frame, None on a miss
    rows = [None] * n
    seg_starts = [0]
    last = (float(first_anchor["cx"]), float(first_anchor["cy"]), max(1.0, float(first_anchor["size"])))
    last_i = 0
    for i, (d, k) in enumerate(zip(dets, ks)):
        if not d or not d.get("eyes") or len(d["eyes"]) != 2:
            continue
        (lx, ly), (rx, ry) = d["eyes"]
        lx, ly, rx, ry = lx / k, ly / k, rx / k, ry / k
        if lx > rx:
            lx, ly, rx, ry = rx, ry, lx, ly
        ipd = max(1.0, math.hypot(rx - lx, ry - ly))
        cx, cy = (lx + rx) / 2.0, (ly + ry) / 2.0
        if abs(ipd - last[2]) / last[2] > FACE_IPD_CHANGE:
            continue
        gap = (i - last_i) / float(fps)
        lim = FACE_JUMP * frames[i].width * min(4.0, max(1.0, gap * 30.0))
        dist = math.hypot(cx - last[0], cy - last[1])
        if dist > lim and gap < FACE_REACQUIRE:
            continue
        if dist > FACE_JUMP * frames[i].width and gap >= FACE_REACQUIRE:
            seg_starts.append(i)  # a new framing: smoothed apart from what came before
        rows[i] = (cx, cy, ipd, math.degrees(math.atan2(ry - ly, rx - lx)))
        last, last_i = (cx, cy, ipd), i
    good = np.array([r is not None for r in rows])
    hit = float(good.mean())
    if not good.any():
        a = {k: first_anchor[k] for k in ("cx", "cy", "size", "angle_deg") if k in first_anchor}
        a.setdefault("angle_deg", 0.0)
        return [{**a, "method": method, "hit": False} for _ in range(n)], 0.0
    arr = np.array([r if r is not None else (0, 0, 0, 0) for r in rows], dtype=np.float64)
    idx = np.arange(n)
    bounds = seg_starts + [n]
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        g = good[lo:hi]
        if not g.any():
            continue
        sub = idx[lo:hi]
        for c in range(4):
            col = np.interp(sub, sub[g], arr[lo:hi][g, c])
            arr[lo:hi, c] = _smooth(col)
    # frames before the first stretch with a face take its first values
    first_good = int(np.argmax(good))
    arr[:first_good] = arr[first_good]
    return [{"cx": float(r[0]), "cy": float(r[1]), "size": float(r[2]), "angle_deg": float(r[3]), "method": method, "hit": bool(h)} for r, h in zip(arr, good)], hit


CIRCLE_MIN_FIT = 0.65  # below this the ring isn't on a real circle: the shot is dropped, not shown off-centre
CIRCLE_BAND = 0.035  # how far off the ring (share of the radius) an edge may sit and still count
CIRCLE_BAND_HINTED = 0.07  # for a ring marked by eye in the manifest (`near`)


def circle_fit(im, cx, cy, diam, samples=180, band_frac=0.035):
    """How much of the circle (cx, cy, diam) is a real edge in the image, 0 to 1: the share of points around it that
    sit on a strong edge running along the circle (the gradient points across the ring, toward or away from the
    centre), checked in a thin band around the ring. A cup, a moon or a record traces most of it; a patch of texture,
    or a curve that only touches the ring for a moment, does not. This is what decides whether a shot is truly locked."""
    W, H = im.size
    scale = min(1.0, 480.0 / max(W, H))
    sw, sh = max(32, int(round(W * scale))), max(32, int(round(H * scale)))
    arr = np.asarray(im.resize((sw, sh), Image.Resampling.BILINEAR).convert("L").filter(ImageFilter.GaussianBlur(radius=1.0)), dtype=np.float32)
    gx = np.zeros_like(arr); gy = np.zeros_like(arr)
    gx[:, 1:-1] = arr[:, 2:] - arr[:, :-2]
    gy[1:-1, :] = arr[2:, :] - arr[:-2, :]
    mag = np.hypot(gx, gy)
    strong = max(8.0, float(np.percentile(mag, 80)))
    c_x, c_y, r = cx * scale, cy * scale, diam * scale / 2.0
    if r < 6:
        return 0.0
    hits = 0
    inside = 0
    band = max(2, int(round(r * band_frac)))
    for t in np.linspace(0.0, 2.0 * math.pi, samples, endpoint=False):
        ux, uy = math.cos(t), math.sin(t)
        best = 0.0
        seen = False
        for d in range(-band, band + 1):
            x, y = int(round(c_x + (r + d) * ux)), int(round(c_y + (r + d) * uy))
            if not (1 <= x < sw - 1 and 1 <= y < sh - 1):
                continue
            seen = True
            m = mag[y, x]
            if m < strong:
                continue
            radial = abs(gx[y, x] * ux + gy[y, x] * uy) / (m + 1e-6)
            best = max(best, radial)
        if seen:
            inside += 1
            if best >= 0.75:
                hits += 1
    # points off the picture count as misses, so a circle half outside the frame can't pass
    return hits / float(samples)


def detect_saliency_box(im):
    """Estimate main subject bounding box [x, y, w, h] in pixel coords using multi-scale gradient + contrast saliency."""
    W, H = im.size
    sw = min(256, W)
    sh = max(32, int(round(H * sw / W)))
    small = np.asarray(im.resize((sw, sh), Image.Resampling.BILINEAR).convert("RGB"), dtype=np.float32)
    gray = 0.299 * small[:, :, 0] + 0.587 * small[:, :, 1] + 0.114 * small[:, :, 2]

    # Border background estimate
    border = np.concatenate([small[0, :], small[-1, :], small[:, 0], small[:, -1]], axis=0)
    bg_rgb = np.median(border, axis=0)
    color_diff = np.linalg.norm(small - bg_rgb, axis=2)

    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    grad = np.hypot(gx, gy)

    # Mild center prior so corners/watermarks don't pull the anchor
    yy, xx = np.mgrid[0:sh, 0:sw]
    prior = np.exp(-(((xx / sw - 0.5) / 0.45) ** 2 + ((yy / sh - 0.5) / 0.45) ** 2))
    sal = (color_diff / (color_diff.max() + 1e-5) + 0.8 * grad / (grad.max() + 1e-5)) * (0.35 + 0.65 * prior)

    thr = np.percentile(sal, 82)
    mask = sal >= max(thr, 0.15 * sal.max())
    ys, xs = np.where(mask)
    if len(xs) < 12:
        return [W * 0.25, H * 0.25, W * 0.5, H * 0.5]
    # Weighted centroid + IQR-robust extent
    w_s = sal[ys, xs]
    cx = float(np.sum(xs * w_s) / np.sum(w_s)) * (W / sw)
    cy = float(np.sum(ys * w_s) / np.sum(w_s)) * (H / sh)
    x0, x1 = np.percentile(xs, [10, 90]) * (W / sw)
    y0, y1 = np.percentile(ys, [10, 90]) * (H / sh)
    bw = max(W * 0.12, float(x1 - x0))
    bh = max(H * 0.12, float(y1 - y0))
    return [cx - bw / 2, cy - bh / 2, bw, bh]


def resolve_anchor(item, im, mode, word=None):
    """Compute anchor dict: {'cx', 'cy', 'size', 'angle_deg', 'method'} in image pixel coordinates."""
    W, H = im.size
    # Explicit eyes from manifest
    if item.get("eyes") and len(item["eyes"]) == 2:
        (lx, ly), (rx, ry) = item["eyes"]
        if max(lx, ly, rx, ry) <= 1.05:
            lx, ly, rx, ry = lx * W, ly * H, rx * W, ry * H
        if lx > rx:
            lx, ly, rx, ry = rx, ry, lx, ly
        ipd = max(12.0, math.hypot(rx - lx, ry - ly))
        ang = math.degrees(math.atan2(ry - ly, rx - lx))
        return {"cx": (lx + rx) / 2, "cy": (ly + ry) / 2, "size": ipd, "angle_deg": ang, "method": "eyes_manifest"}

    # Explicit circle [cx, cy, r] from manifest
    if item.get("circle") and len(item["circle"]) == 3:
        cx, cy, r = [float(v) for v in item["circle"]]
        if max(cx, cy, r) <= 1.05:
            cx, cy, r = cx * W, cy * H, r * min(W, H)
        return {"cx": cx, "cy": cy, "size": max(16.0, 2.0 * r), "angle_deg": 0.0, "method": "circle_manifest"}

    # Explicit box from manifest
    if item.get("box") and len(item["box"]) == 4:
        bx, by, bw, bh = [float(v) for v in item["box"]]
        if max(bx, by, bw, bh) <= 1.05:
            bx, by, bw, bh = bx * W, by * H, bw * W, bh * H
        return {"cx": bx + bw / 2, "cy": by + bh / 2, "size": max(bw, bh), "bw": bw, "bh": bh, "angle_deg": float(item.get("angle", 0.0)), "method": "box_manifest"}

    if mode == "circle":
        near = None
        band = CIRCLE_BAND
        if item.get("near") and len(item["near"]) == 3:
            # a rough ring marked by eye [cx, cy, r]: snapped to the real edge nearby. Someone looked at this shot, so a
            # slightly oval rim (a plate or a door filmed a little off-axis) is allowed a looser band.
            ncx, ncy, nr = [float(v) for v in item["near"]]
            if max(ncx, ncy, nr) <= 1.05:
                ncx, ncy, nr = ncx * W, ncy * H, nr * min(W, H)
            near, band = (ncx, ncy, 2.0 * nr), CIRCLE_BAND_HINTED
        cx, cy, diam = detect_circle(im, near=near, min_frac=None if near else item.get("min_circle"))
        return {"cx": cx, "cy": cy, "size": diam, "angle_deg": 0.0, "method": "circle_hough", "band": band,
                "fit": round(circle_fit(im, cx, cy, diam, band_frac=band), 3)}

    # Real-world OCR word lock (finds the actual physical word inside photographs/signs/marquees)
    target_word = item.get("word") or word
    if mode == "text" and target_word:
        engine, hits = mc_ocr.find_word(item["image"], target_word)
        if hits:
            x0, y0, x1, y1 = hits[0]
            bw, bh = max(8.0, x1 - x0), max(8.0, y1 - y0)
            return {"cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2, "size": bw, "bw": bw, "bh": bh, "angle_deg": 0.0, "method": f"ocr_{engine}"}

    if mode in ("face", "auto"):
        if is_video(item):
            # a clip: the face is looked for on its first frame, not in the video file
            with tempfile.TemporaryDirectory() as td:
                fp = Path(td) / "frame.jpg"
                im.convert("RGB").save(fp, quality=92)
                f = detect_face(fp)
        else:
            f = detect_face(item["image"])
        if f and f.get("eyes"):
            (lx, ly), (rx, ry) = f["eyes"]
            if lx > rx:
                lx, ly, rx, ry = rx, ry, lx, ly
            ipd = max(12.0, math.hypot(rx - lx, ry - ly))
            ang = math.degrees(math.atan2(ry - ly, rx - lx))
            return {"cx": (lx + rx) / 2, "cy": (ly + ry) / 2, "size": ipd, "angle_deg": ang, "method": "vision_eyes"}
        if f and f.get("box"):
            bx, by, bw, bh = f["box"]
            return {"cx": bx + bw / 2, "cy": by + bh * 0.42, "size": bw * 0.42, "angle_deg": 0.0, "method": "vision_face"}

    if mode in ("saliency", "auto"):
        bx, by, bw, bh = detect_saliency_box(im)
        return {"cx": bx + bw / 2, "cy": by + bh / 2, "size": max(bw, bh), "angle_deg": 0.0, "method": "saliency"}

    return {"cx": W / 2, "cy": H / 2, "size": min(W, H) * 0.5, "angle_deg": 0.0, "method": "center"}


def fill_need(im, anchor, canvas_size, target_xy):
    """The smallest anchor size on screen at which this picture fills the frame wherever filled-in edges would show.
    Each side is checked on its own: a side whose edge is plain (night sky, studio black, a white wall) may be filled,
    since that can't be seen; a side with real detail may not, beyond 1% of the frame."""
    W, H = canvas_size
    tx, ty = target_xy
    cx, cy, d = float(anchor["cx"]), float(anchor["cy"]), max(8.0, float(anchor["size"]))
    # filling copies the outermost pixels outward, so only a thin outer strip matters
    a = np.asarray(im.convert("L").resize((max(16, im.width // 2), max(16, im.height // 2))), dtype=np.float32)
    b = 2
    strips = {"left": a[:, :b], "right": a[:, -b:], "top": a[:b], "bottom": a[-b:]}
    sides = {"left": (cx, tx, W), "right": (im.width - cx, W - tx, W), "top": (cy, ty, H), "bottom": (im.height - cy, H - ty, H)}
    need = 0.0
    for k, (src, dst, dim) in sides.items():
        if float(strips[k].std()) < 9.0:
            continue
        # the side shows real detail: the picture must reach to within 1% of the frame edge
        need = max(need, d * max(0.0, dst - 0.01 * dim) / max(1.0, src))
    return need, need == 0.0


def lock_miss(anchor_mode, anchor):
    """Why a shot is not truly locked in a lock mode, or None when it is. A match cut only works if every shot lands on
    the same point, so a shot that only got a fallback guess is dropped instead of shown off-centre. Positions given in
    the manifest (circle, box, eyes) are trusted."""
    m = anchor["method"]
    if m.endswith("_manifest"):
        return None
    if anchor_mode == "face" and anchor.get("face_hit", 1.0) < FACE_MIN_HIT:
        return "face not held through the shot"
    if anchor_mode == "circle":
        if m != "circle_hough":
            return "no circle found"
        if anchor.get("fit", 0.0) < CIRCLE_MIN_FIT:
            return f"no clean circle (fit {anchor.get('fit', 0.0):.2f} < {CIRCLE_MIN_FIT})"
    elif anchor_mode == "text":
        if not m.startswith("ocr_"):
            return "word not found in the photo"
    elif anchor_mode == "face":
        if m not in ("vision_eyes", "vision_face"):
            return "no face found"
    return None


def align_image(im, anchor, canvas_size, target_size, target_xy, max_rot=25.0, exact_scale=False):
    """Rotate (if eye-locked), scale, and translate image so anchor lands cleanly on target_xy with target_size.
    Automatically clears tiny rotated corner gaps when possible and fills remaining edges by border-pixel replication."""
    W, H = canvas_size
    tx, ty = target_xy
    ang = max(-max_rot, min(max_rot, float(anchor.get("angle_deg", 0.0))))
    scale = target_size / max(8.0, float(anchor["size"]))
    cover = max(W / im.width, H / im.height)
    if exact_scale:
        scale = max(cover * 0.34, min(cover * 6.5, scale))
    else:
        scale = max(cover * 0.85, min(cover * 3.8, scale))

    rad = math.radians(ang)
    cx, cy = float(anchor["cx"]), float(anchor["cy"])

    # If slight rotation exposes triangular corner gaps while anchor stays centered, nudge scale minimally (<= +22%)
    if not exact_scale and abs(ang) > 0.25:
        need = 1.0
        ca, sa = math.cos(rad), math.sin(rad)
        for ox, oy in ((0, 0), (W, 0), (0, H), (W, H)):
            dx, dy = ox - tx, oy - ty
            ux = ca * dx - sa * dy
            uy = sa * dx + ca * dy
            if ux < 0 and cx > 1:
                need = max(need, (-ux / scale) / cx)
            elif ux > 0 and (im.width - cx) > 1:
                need = max(need, (ux / scale) / (im.width - cx))
            if uy < 0 and cy > 1:
                need = max(need, (-uy / scale) / cy)
            elif uy > 0 and (im.height - cy) > 1:
                need = max(need, (uy / scale) / (im.height - cy))
        if 1.0 < need <= 1.22:
            scale *= need

    # Build inverse affine transform mapping output (x, y) -> source (sx, sy)
    c, s = math.cos(rad) / scale, math.sin(rad) / scale
    a, b = c, -s
    d, e = s, c
    c_t = cx - a * tx - b * ty
    f_t = cy - d * tx - e * ty

    rgba = im.convert("RGBA")
    warped = rgba.transform((W, H), Image.Transform.AFFINE, (a, b, c_t, d, e, f_t), resample=Image.Resampling.BICUBIC)
    arr = np.asarray(warped, dtype=np.uint8)
    alpha = arr[:, :, 3] > 128
    rgb = arr[:, :, :3]
    if alpha.all() or not alpha.any():
        out_img = Image.fromarray(rgb)
    else:
        fill = rgb.copy()
        ix = np.broadcast_to(np.arange(W), (H, W))
        fx = np.maximum.accumulate(np.where(alpha, ix, -1), axis=1)
        bx = np.minimum.accumulate(np.where(alpha[:, ::-1], ix[:, ::-1], W), axis=1)[:, ::-1]
        d_f = np.where(fx >= 0, ix - fx, W * 2)
        d_b = np.where(bx < W, bx - ix, W * 2)
        nx = np.clip(np.where(d_f <= d_b, fx, bx), 0, W - 1)
        has_x = alpha.any(axis=1)
        rows_fill = np.broadcast_to(has_x[:, None], (H, W)) & ~alpha
        ry, rx = np.where(rows_fill)
        fill[ry, rx] = rgb[ry, nx[ry, rx]]
        valid = alpha | rows_fill
        if not valid.all():
            iy = np.broadcast_to(np.arange(H)[:, None], (H, W))
            fy = np.maximum.accumulate(np.where(valid, iy, -1), axis=0)
            by = np.minimum.accumulate(np.where(valid[::-1, :], iy[::-1, :], H), axis=0)[::-1, :]
            d_fy = np.where(fy >= 0, iy - fy, H * 2)
            d_by = np.where(by < H, by - iy, H * 2)
            ny = np.clip(np.where(d_fy <= d_by, fy, by), 0, H - 1)
            ey, ex = np.where(~valid)
            fill[ey, ex] = fill[ny[ey, ex], ex]
        blurred_fill = np.asarray(Image.fromarray(fill).filter(ImageFilter.GaussianBlur(radius=18)), dtype=np.float32)
        soft_alpha = np.asarray(warped.split()[3], dtype=np.float32)[:, :, None] / 255.0
        blended = np.asarray(rgb, dtype=np.float32) * soft_alpha + blurred_fill * (1.0 - soft_alpha)
        out_img = Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8))
    return out_img, {"scale": round(scale, 4), "angle_deg": round(ang, 2)}


def make_contact_sheet(aligned_paths, labels, out_path, guides=False, target_xy=None, target_size=None, target_box=None, guide_shape="rect", canvas_size=(1080, 1920)):
    n = len(aligned_paths)
    cols = min(5, max(1, math.ceil(math.sqrt(n))))
    rows = math.ceil(n / cols)
    tw = 320
    th = int(round(tw * canvas_size[1] / canvas_size[0]))
    pad = 12
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (12, 12, 13))
    draw = ImageDraw.Draw(sheet)
    sx, sy = tw / canvas_size[0], th / canvas_size[1]
    font_path = HERE.parent / "fonts" / "DMMono-Regular.ttf"
    lbl_font = ImageFont.truetype(str(font_path), 11) if font_path.exists() else ImageFont.load_default()
    for i, p in enumerate(aligned_paths):
        r, c = divmod(i, cols)
        x0, y0 = pad + c * (tw + pad), pad + r * (th + pad)
        im = Image.open(p).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(im, (x0, y0))
        if guides and target_xy:
            gx, gy = x0 + target_xy[0] * sx, y0 + target_xy[1] * sy
            draw.line([(x0, gy), (x0 + tw, gy)], fill=(134, 228, 240), width=1)
            draw.line([(gx, y0), (gx, y0 + th)], fill=(134, 228, 240), width=1)
            if target_box:
                rw, rh = (target_box[0] * sx) / 2, (target_box[1] * sy) / 2
                draw.rectangle([gx - rw, gy - rh, gx + rw, gy + rh], outline=(134, 228, 240), width=2)
            elif guide_shape == "circle" and target_size:
                rx = (target_size * sx) / 2
                ry = (target_size * sy) / 2
                draw.ellipse([gx - rx, gy - ry, gx + rx, gy + ry], outline=(134, 228, 240), width=2)
            elif target_size:
                rbox = (target_size * sx) / 2
                draw.rectangle([gx - rbox, gy - rbox, gx + rbox, gy + rbox], outline=(134, 228, 240), width=1)
        lbl = f"{i + 1:02d} {labels[i]}"[:28]
        draw.rectangle([x0 + 6, y0 + th - 26, x0 + tw - 6, y0 + th - 6], fill=(12, 12, 13))
        draw.text((x0 + 12, y0 + th - 22), lbl, fill=(242, 243, 244), font=lbl_font)
    sheet.save(out_path, quality=90)


def load_items(images, manifest):
    items = []
    if manifest:
        raw = json.loads(Path(manifest).read_text())
        lst = raw["items"] if isinstance(raw, dict) and "items" in raw else raw
        base = Path(manifest).resolve().parent
        for it in lst:
            it = {k: v for k, v in it.items() if k != "video"} | {"image": it.get("image") or it["video"]}
            p = Path(it["image"])
            if not p.is_absolute():
                p = (base / p).resolve()
            items.append({**it, "image": str(p), "label": it.get("label") or p.stem})
    for raw_p in images or []:
        p = Path(raw_p).resolve()
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.suffix.lower() in IMG_EXTS | VID_EXTS:
                    items.append({"image": str(child), "label": child.stem})
        elif p.exists() and p.suffix.lower() in IMG_EXTS | VID_EXTS:
            items.append({"image": str(p), "label": p.stem})
    if not items:
        raise SystemExit("no images found: pass image paths, a folder, or --manifest items.json")
    return items


def ramp_beats(n):
    """Beats each shot holds in a cut that speeds up: two slow shots to set the lock, one per beat, then half beats
    into the end, landing on a held final shot. Short reels skip the slow opening."""
    if n <= 2:
        return [2.0] * n
    lens = []
    slow = 2 if n >= 8 else 0
    fast_from = max(slow, int(round(n * 0.55)))
    for i in range(n - 1):
        lens.append(2.0 if i < slow else (1.0 if i < fast_from else 0.5))
    lens.append(2.0)
    return lens


def ramp_times(n, bpm=124.0, beats=None, start_beat=0, fps=30):
    """Shot start times (seconds) and the end time for ramp_beats, on a fixed BPM or snapped to a track's beats
    (half beats fall halfway between two detected beats)."""
    pos = [0.0]
    for b in ramp_beats(n):
        pos.append(pos[-1] + b)
    if beats:
        bt = np.asarray(beats[start_beat:], dtype=np.float64)
        if len(bt) < 2 or pos[-1] > len(bt) - 1:
            raise SystemExit("the music is too short for this many shots")
        t = np.interp(pos, np.arange(len(bt)), bt) - bt[0]
    else:
        t = np.asarray(pos) * 60.0 / bpm
    t = [round(x * fps) / fps for x in t]
    return t[:-1], t[-1]


RUSH_ACCEL = [6, 5, 5, 4, 4]  # frames at 30 fps, right after the opening hold
RUSH_FAST = [3, 2, 3, 2, 2, 3]  # then 3/2-frame cuts, repeating
RUSH_BREATH = [11, 10]  # a two-shot breath about 65% in
RUSH_TAIL = [3, 4, 3, 3, 4]  # then 3/4-frame cuts into the end
RUSH_END = 1.2  # seconds the last shot holds before the shrink
RUSH_MID_PROBE = 0.4  # seconds of a middle rush shot checked for the face (shots there last 2–11 frames)
RUSH_SHRINK = 0.5  # seconds the last frame takes to shrink to a thumbnail
RUSH_THUMB_HOLD = 0.4


def rush_frames(n, fps=30, open_s=1.6, end_s=RUSH_END):
    """Frames each shot holds in a rush cut (MrBeast-style face supercut): shot 0 holds `open_s` seconds, then the cuts
    accelerate (6,5,5,4,4 frames, then 3/2-frame cuts), a two-shot breath of 11 and 10 frames about 65% of the way in,
    3/4-frame cuts, and the last shot holds `end_s` seconds. Counts are written for 30 fps and scaled to `fps`."""
    def sc(f):
        return max(1, int(round(f * fps / 30.0)))
    first, last = max(1, int(round(open_s * fps))), max(1, int(round(end_s * fps)))
    if n <= 1:
        return [first + last][:n]
    if n == 2:
        return [first, last]
    m = n - 2
    if n < 8:
        base = RUSH_ACCEL + RUSH_FAST
        mid = [base[int(round(x))] for x in np.linspace(0, len(base) - 1, m)]
    else:
        b = min(max(len(RUSH_ACCEL) + 1, int(round(0.65 * n)) - 1), m - 3)  # where in the middle run the breath starts
        mid = []
        for j in range(m):
            if b <= j < b + len(RUSH_BREATH):
                mid.append(RUSH_BREATH[j - b])
            elif j < len(RUSH_ACCEL):
                mid.append(RUSH_ACCEL[j])
            elif j < b:
                mid.append(RUSH_FAST[(j - len(RUSH_ACCEL)) % len(RUSH_FAST)])
            else:
                mid.append(RUSH_TAIL[(j - b - len(RUSH_BREATH)) % len(RUSH_TAIL)])
    return [first] + [sc(f) for f in mid] + [last]


def rush_times(n, fps=30, open_s=1.6, end_s=RUSH_END, bpm=None, beats=None, start_beat=0):
    """Shot start times (seconds, on frames) and the end of the last hold for rush_frames. With a music track (`beats`
    from beats.py) or a `bpm`, each cut moves onto the nearest quarter beat when that is within one frame."""
    fr = rush_frames(n, fps, open_s, end_s)
    cum = [0]
    for f in fr:
        cum.append(cum[-1] + f)
    grid = None
    if beats is not None and len(beats) - start_beat >= 2:
        bt = np.asarray(beats[start_beat:], dtype=np.float64)
        grid = np.interp(np.arange(0, len(bt) - 1 + 1e-9, 0.25), np.arange(len(bt)), bt) - bt[0]
    elif bpm:
        grid = np.arange(0, cum[-1] / fps + 1.0, 60.0 / bpm / 4.0)
    if grid is not None and len(grid):
        gf = np.round(grid * fps).astype(int)
        for i in range(1, n):
            j = int(np.argmin(np.abs(gf - cum[i])))
            if abs(int(gf[j]) - cum[i]) <= 1 and cum[i - 1] < int(gf[j]) < cum[i + 1]:
                cum[i] = int(gf[j])
    return [c / float(fps) for c in cum[:-1]], cum[-1] / float(fps)


def caption_overlay(text, size):
    """A small subtitle: white Figtree at ~3.2% of the frame's short side, its bottom edge 12% up from the bottom, with
    a soft shadow (on a vertical frame it sits higher, clear of the platform's buttons). Wraps at 86% of the frame width,
    at most two lines (a longer line ends in an ellipsis); a word too long for a line is broken."""
    W, H = size
    px = max(10, int(round(min(W, H) * 0.032)))
    font = ImageFont.truetype(str(R.FONTS / "Figtree-SemiBold.ttf"), px)
    maxw = W * 0.86
    words, lines, cur = [], [], ""
    for w in str(text).split():
        while font.getlength(w) > maxw and len(w) > 1:
            k = len(w)
            while k > 1 and font.getlength(w[:k]) > maxw:
                k -= 1
            words.append(w[:k])
            w = w[k:]
        words.append(w)
    for w in words:
        t = (cur + " " + w).strip()
        if cur and font.getlength(t) > W * 0.86:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    if len(lines) > 2:
        last = lines[1]
        while last and font.getlength(last + "…") > maxw:
            last = last[:-1].rstrip()
        lines = [lines[0], last + "…"]
    lh = int(px * 1.25)
    y0 = int(H * (0.80 if H > W else 0.88)) - lh * len(lines)
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    td_ = ImageDraw.Draw(ov)
    for k, ln in enumerate(lines):
        x = (W - font.getlength(ln)) / 2
        y = y0 + k * lh
        sd.text((x + px * 0.05, y + px * 0.08), ln, font=font, fill=(0, 0, 0, 230))
        td_.text((x, y), ln, font=font, fill=(255, 255, 255, 255))
    shadow = shadow.filter(ImageFilter.GaussianBlur(px * 0.12))
    return Image.alpha_composite(shadow, ov)


def shrink_to_thumb(im, p, size, thumb=0.4, radius=0.03, bg=(12, 12, 13)):
    """The frame `im` shrunk by progress p (0..1, eased in-out) toward a centred thumbnail `thumb` of the frame width wide,
    corners rounded to `radius` of the width, on graphite."""
    W, H = size
    e = p * p * (3.0 - 2.0 * p)
    s = 1.0 - e * (1.0 - thumb)
    w, h = max(2, int(round(W * s))), max(2, int(round(H * s)))
    small = im.resize((w, h), Image.Resampling.LANCZOS)
    ss = 3
    mask = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius=radius * W * e * ss, fill=255)
    mask = mask.resize((w, h), Image.Resampling.LANCZOS)
    out = Image.new("RGB", (W, H), bg)
    out.paste(small, ((W - w) // 2, (H - h) // 2), mask)
    return out


def render_visual(
    items,
    work,
    out_path,
    aspect="9:16",
    anchor_mode="auto",
    word=None,
    bpm=124.0,
    music=None,
    step=1,
    hold=3,
    fps=30,
    push=0.06,
    grain=2.0,
    flash=False,
    labels=True,
    mute=False,
    end_card=None,
    xml_out=None,
    keep_unlocked=False,
    ramp=False,
    rush=False,
    rush_open=1.6,
    shrink=True,
):
    work = Path(work).resolve()
    (work / "aligned").mkdir(parents=True, exist_ok=True)
    W, H = R.ASPECTS[aspect]
    n = len(items)

    pfps = float(fps) if rush else 8.0
    rush_end_s = RUSH_END + ((RUSH_SHRINK + RUSH_THUMB_HOLD) if shrink else 0.0)

    def probe_face(it, anc, dur):
        probe = read_frames(it["image"], it.get("start", 0.0), dur, pfps, it.get("speed", 1.0))
        return track_face(probe, anc, fps=pfps)[1] if probe else 0.0

    # 1. Measure anchors across all images
    ims, anchors = [], []
    for it in items:
        if is_video(it):
            # a clip: its first frame (at `start`) is what the lock is measured on
            frs = read_frames(it["image"], it.get("start", 0.0), 1.0 / fps, fps, it.get("speed", 1.0))
            if not frs:
                raise SystemExit(f"could not read {it['image']} at {it.get('start', 0.0)} s")
            im = frs[0]
        else:
            im = ImageOps.exif_transpose(Image.open(it["image"])).convert("RGB")
        ims.append(im)
        anc = resolve_anchor(it, im, anchor_mode, word=word)
        if is_video(it) and anc["method"] == "circle_hough":
            # the whole first second must hold the circle, not just one lucky frame
            probe = read_frames(it["image"], it.get("start", 0.0), 1.0, 8, it.get("speed", 1.0))
            _, med = track_circle(probe, (anc["cx"], anc["cy"], anc["size"]), band=anc.get("band", CIRCLE_BAND))
            anc["fit"] = round(min(anc.get("fit", 1.0), med), 3)
        if is_video(it) and anc["method"] == "vision_eyes":
            # the face must hold for as long as the shot is on screen, not just one lucky frame (b-roll and other people
            # are misses). Rush: the opener and the last shot hold long, the shots between last a few frames.
            k = len(anchors)
            dur = (rush_open if k == 0 else (rush_end_s if k == len(items) - 1 else RUSH_MID_PROBE)) if rush else 1.0
            anc["face_hit"], anc["probe_s"] = probe_face(it, anc, dur), dur
            if anc["face_hit"] < FACE_MIN_HIT and anchor_mode != "face":
                anc = resolve_anchor(it, im, "saliency")  # auto: a face that doesn't stay isn't the lock
        anchors.append(anc)

    # 1b. A shot the lock didn't find is left out (keep_unlocked keeps it, at its fallback position)
    dropped = []
    if not keep_unlocked:
        kept = []
        for it, im, anc in zip(items, ims, anchors):
            why = lock_miss(anchor_mode, anc)
            if why:
                dropped.append({"image": it["image"], "label": it.get("label", ""), "why": why})
                print(f"dropped: {it.get('label') or Path(it['image']).name} ({why})", file=sys.stderr)
            else:
                kept.append((it, im, anc))
        if len(kept) < 2:
            raise SystemExit(f"only {len(kept)} of {len(items)} shots locked; a match cut needs at least 2. Dropped: " + "; ".join(f"{d['label'] or Path(d['image']).name}: {d['why']}" for d in dropped))
        items, ims, anchors = [k[0] for k in kept], [k[1] for k in kept], [k[2] for k in kept]
        # rush: a shot that moved to the start or the end now holds longer than it was checked for
        while rush and anchor_mode == "face" and len(items) > 2:
            moved = None
            for pos, need in ((0, rush_open), (len(items) - 1, rush_end_s)):
                anc = anchors[pos]
                if is_video(items[pos]) and anc["method"] == "vision_eyes" and anc.get("probe_s", 0.0) < need - 1e-6:
                    anc["face_hit"], anc["probe_s"] = probe_face(items[pos], anc, need), need
                    if anc["face_hit"] < FACE_MIN_HIT:
                        moved = pos
                        break
            if moved is None:
                break
            it = items[moved]
            dropped.append({"image": it["image"], "label": it.get("label", ""), "why": "face not held through the shot"})
            print(f"dropped: {it.get('label') or Path(it['image']).name} (face not held through the shot)", file=sys.stderr)
            del items[moved], ims[moved], anchors[moved]
    n = len(items)

    methods = [a["method"] for a in anchors]
    face_like = sum(1 for m in methods if "eye" in m or "face" in m) >= max(1, n // 2)
    text_like = anchor_mode == "text" or sum(1 for m in methods if m.startswith("ocr_")) >= max(1, n // 2)
    circle_like = anchor_mode == "circle" or sum(1 for m in methods if "circle" in m) >= max(1, n // 2)
    target_xy = (W * 0.5, H * (0.42 if face_like else 0.50))
    target_size = W * 0.46 if text_like else min(W, H) * (0.26 if face_like else (0.56 if circle_like else 0.44))
    target_box = (target_size, target_size * 0.28) if text_like else None

    # Circle mode: the ring is made just big enough that every shot with real surroundings fills the frame (a shot on
    # plain black or white may leave edges, which can't be seen), up to 95% of the frame's short side. A shot that still
    # couldn't fill the frame is dropped, never shown with smeared edges.
    if circle_like and not text_like:
        needs = [fill_need(im, anc, (W, H), target_xy) for im, anc in zip(ims, anchors)]
        cap = min(W, H) * 0.95
        busy = [nd for nd, plain in needs if not plain]
        if busy:
            target_size = max(target_size, min(cap, max(busy)))
        if not keep_unlocked:
            kept = []
            for it, im, anc, (nd, plain) in zip(items, ims, anchors, needs):
                if not plain and nd > target_size * 1.02:
                    why = f"would need filled-in edges (fills the frame only at a {nd / min(W, H):.2f}× ring)"
                    dropped.append({"image": it["image"], "label": it.get("label", ""), "why": why})
                    print(f"dropped: {it.get('label') or Path(it['image']).name} ({why})", file=sys.stderr)
                else:
                    kept.append((it, im, anc))
            if len(kept) < 2:
                raise SystemExit("fewer than 2 shots fill the frame at the circle lock size; dropped: " + "; ".join(f"{d['label']}: {d['why']}" for d in dropped))
            items, ims, anchors = [k[0] for k in kept], [k[1] for k in kept], [k[2] for k in kept]
            n = len(items)

    # Face-locked clips are shown at one exact eye size (no breathing), so that size must be big enough for every clip to
    # fill the frame: the smallest that works for the clips (tilt and tracking get a little slack), never upscaling a
    # wide shot more than needed. A tight close-up that would force every other clip much bigger is dropped instead.
    face_clips = [k for k in range(n) if is_video(items[k]) and is_eye_lock(anchors[k])]
    if face_like and face_clips and not text_like and not circle_like:
        # the eyes sit where the footage has them (talking heads are framed with the eyes high), between 32% and 42% down:
        # a lock lower than the footage would need a big zoom to fill the top of the frame
        ey = float(np.median([anchors[k]["cy"] / ims[k].height for k in face_clips]))
        target_xy = (target_xy[0], H * min(0.42, max(0.32, ey)))

        def slack(anc):
            return 1.04 + 0.6 * abs(math.sin(math.radians(float(anc.get("angle_deg", 0.0)))))
        need = {k: fill_need(ims[k], anchors[k], (W, H), target_xy)[0] * slack(anchors[k]) for k in face_clips}
        med = float(np.median(list(need.values())))
        cap = min(min(W, H) * 0.40, max(min(W, H) * 0.12, med * 1.35))
        too_big = [k for k in face_clips if need[k] > cap and not anchors[k]["method"].endswith("_manifest")] if not keep_unlocked else []
        fits = [need[k] for k in face_clips if k not in too_big]
        target_size = max(min(W, H) * 0.10, min(cap, max(fits))) if fits else target_size
        if too_big:
            for k in too_big:
                why = f"too tight a close-up (fills the frame only at a {need[k] / min(W, H):.2f}× eye spacing)"
                dropped.append({"image": items[k]["image"], "label": items[k].get("label", ""), "why": why})
                print(f"dropped: {items[k].get('label') or Path(items[k]['image']).name} ({why})", file=sys.stderr)
            keep = [k for k in range(n) if k not in too_big]
            if len(keep) < 2:
                raise SystemExit("fewer than 2 clips fill the frame at a shared eye size")
            items, ims, anchors = [items[k] for k in keep], [ims[k] for k in keep], [anchors[k] for k in keep]
            n = len(items)

    # 2. Align and save each frame
    aligned_paths, report = [], []
    for i, (it, im, anc) in enumerate(zip(items, ims, anchors)):
        al, xf = align_image(im, anc, (W, H), target_size, target_xy, exact_scale=(text_like or circle_like or (is_video(it) and is_eye_lock(anc))))
        ap = work / "aligned" / f"{i:02d}.jpg"
        al.save(ap, quality=94)
        aligned_paths.append(ap)
        report.append({
            "index": i,
            "image": it["image"],
            "label": it.get("label", ""),
            "url": it.get("url", ""),
            "method": anc["method"],
            "anchor": {"cx": round(anc["cx"], 1), "cy": round(anc["cy"], 1), "size": round(anc["size"], 1)},
            **({"fit": anc["fit"]} if "fit" in anc else {}),
            **({"face_hit": round(anc["face_hit"], 3)} if "face_hit" in anc else {}),
            **xf,
        })

    (work / "visual.check.json").write_text(json.dumps({"aspect": aspect, "target_xy": list(target_xy), "target_size": round(target_size, 1), "shots": report, "dropped": dropped}, indent=2))
    make_contact_sheet(aligned_paths, [r["label"] for r in report], work / "contact.jpg", guides=False, canvas_size=(W, H))
    make_contact_sheet(aligned_paths, [r["label"] for r in report], work / "contact_guides.jpg", guides=True, target_xy=target_xy, target_size=target_size, target_box=target_box, guide_shape=("circle" if circle_like else "rect"), canvas_size=(W, H))

    # 3. Cut timing (beats from music or fixed BPM)
    beats = None
    start_beat = 0
    if music:
        bj_path = work / "beats.json"
        subprocess.run(["uv", "run", str(HERE / "beats.py"), str(music), "--out", str(bj_path)], check=True)
        bj = json.loads(bj_path.read_text())
        beats = [t / 1000.0 for t in bj["times"]]
        bpm = bj.get("bpm", bpm)
        if bj.get("downbeats"):
            first_down = bj["downbeats"][0] / 1000.0
            start_beat = int(np.argmin([abs(b - first_down) for b in beats]))

    if ramp or rush:
        offset = beats[start_beat] if beats else 0.0
    else:
        starts, end, offset, gap = R.cut_times(n, bpm=None if beats else bpm, beats=beats, step=step, hold_beats=hold, fps=fps, start_beat=start_beat)
    if ramp:
        starts, end = ramp_times(n, bpm=bpm, beats=beats, start_beat=start_beat, fps=fps)
        gap = 60.0 / bpm
    if rush:
        starts, end = rush_times(n, fps=fps, open_s=rush_open, beats=beats, start_beat=start_beat)
        gap = 60.0 / bpm
    hold_end = end  # where the last shot's hold ends (the rush shrink starts here)
    if rush and shrink:
        end = round((end + RUSH_SHRINK + RUSH_THUMB_HOLD) * fps) / fps
    card_start = None
    if end_card:
        card_start = end
        end = round((end + (2.5 if (ramp or rush) else 3) * gap) * fps) / fps
    total_frames = int(round(end * fps))

    # 4. Audio track
    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    wav_path = work / "visual.audio.wav"
    cut_s = starts + ([card_start] if card_start is not None else [])
    if rush:
        # 2–3 frame cuts would stack their whooshes into one roar: sound marks the moments (the first cut, the breath, the
        # last shot, the shrink and the card)
        held = [starts[k] for k in range(1, n - 1) if starts[k + 1] - starts[k] >= 0.3]
        cut_s = sorted(set([0.0] + starts[1:2] + held + starts[-1:] + ([hold_end] if shrink else []) + ([card_start] if card_start is not None else [])))
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    amap = []
    if not mute:
        if music:
            mc_audio.write_wav(wav_path, mc_audio.synth(end, cut_s, bed=False, sfx=True))
            cmd += ["-ss", f"{offset:.4f}", "-i", str(music), "-i", str(wav_path)]
            filt = (f"[1:a]atrim=0:{end:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={max(0, end - 0.5):.3f}:d=0.5,volume=0.8[m];"
                    f"[m][2:a]amix=inputs=2:normalize=0,alimiter=limit=0.95[a]")
            cmd += ["-filter_complex", filt]
            amap = ["-map", "[a]"]
        else:
            mc_audio.write_wav(wav_path, mc_audio.synth(end, cut_s, bpm=bpm, bed=True, sfx=True))
            cmd += ["-i", str(wav_path)]
            amap = ["-map", "1:a"]
    cmd += ["-map", "0:v"] + amap
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "6M", "-bufsize", "12M", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    if amap:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-t", f"{end:.3f}"]
    cmd += [str(out)]

    # Preload aligned images & label overlays
    base_imgs = [Image.open(p).convert("RGB") for p in aligned_paths]
    overlays = [R.label_overlay(it.get("label", ""), (W, H), round(min(W, H) * 0.03)) if labels and it.get("label") else None for it in items]
    captions = [caption_overlay(it["caption"], (W, H)) if it.get("caption") else None for it in items]
    rng = np.random.default_rng(17)
    grain_pool = [rng.standard_normal((H, W)).astype(np.float32) * grain for _ in range(12)] if grain > 0 else [None]
    end_sub = f"{n} real signs · OCR lock" if text_like else ((f"{n} clips · eye lock" if any(is_video(it) for it in items) else f"{n} portraits · 0° eye lock") if face_like else (f"{n} {'clips' if any(is_video(it) for it in items) else 'objects'} · circle lock" if circle_like else f"{n} photos · {anchor_mode} lock"))
    card_img = R.end_card_image(end_card, (W, H), n, footer="made with supercut", subtitle=end_sub) if end_card else None

    # A clip shot: decoded, tracked (circle) and aligned frame by frame when its turn comes, and written as its own
    # locked MP4 for the NLE timeline (work/aligned/NN.mp4)
    clip_cache = {"i": None, "frames": []}
    clip_paths = {}

    def clip_frames(i, d):
        if clip_cache["i"] == i:
            return clip_cache["frames"]
        it, anc = items[i], anchors[i]
        frs = read_frames(it["image"], it.get("start", 0.0), d + 1.0 / fps, fps, it.get("speed", 1.0))
        if anc["method"] == "circle_hough":
            path, _ = track_circle(frs, (anc["cx"], anc["cy"], anc["size"]), band=anc.get("band", CIRCLE_BAND))
            per = [{**anc, "cx": cx, "cy": cy, "size": dd} for cx, cy, dd in path]
        elif is_eye_lock(anc):
            per, _ = track_face(frs, anc, fps=fps)
            if any(a["hit"] for a in per):
                first = next(j for j, a in enumerate(per) if a["hit"])
                src = list(range(len(frs)))
                for j in range(len(frs)):
                    if j < first:
                        src[j] = first
                    elif not per[j]["hit"]:
                        src[j] = src[j - 1]
                frs, per = [frs[k] for k in src], [per[k] for k in src]
        else:
            per = [anc] * len(frs)
        out_frames = [align_image(fr, a, (W, H), target_size, target_xy, exact_scale=(text_like or circle_like or is_eye_lock(a)))[0] for fr, a in zip(frs, per)]
        mp = work / "aligned" / f"{i:02d}.mp4"
        enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                                "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(mp)], stdin=subprocess.PIPE)
        for fr in out_frames:
            enc.stdin.write(fr.tobytes())
        enc.stdin.close()
        enc.wait()
        clip_paths[i] = (mp, len(out_frames) / float(fps))
        clip_cache.update(i=i, frames=out_frames)
        return out_frames

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    last_shown = None
    try:
        for f in range(total_frames):
            t_abs = f / fps
            if card_start is not None and t_abs >= card_start - 1e-6:
                tc = t_abs - card_start
                a = min(1.0, tc / 0.18)
                frm = last_shown if (rush and shrink and last_shown is not None) else Image.new("RGB", (W, H), (12, 12, 13))
                im = card_img if tc >= 0.18 else Image.blend(frm, card_img, R.ease_out(a))
                proc.stdin.write(im.tobytes())
                continue
            i = max(k for k in range(n) if starts[k] <= t_abs + 1e-6)
            nxt = starts[i + 1] if i + 1 < n else (card_start if card_start is not None else end)
            if i + 1 == n and rush and shrink:
                nxt = hold_end
            t = t_abs - starts[i]
            d = max(0.01, nxt - starts[i])
            if is_video(items[i]):
                frs = clip_frames(i, d + (RUSH_SHRINK + RUSH_THUMB_HOLD if (rush and shrink and i + 1 == n) else 0.0))
                im = frs[min(len(frs) - 1, int(round(t * fps)))] if frs else base_imgs[i]
            else:
                im = base_imgs[i]
            if push > 0 and not (rush and round(d * fps) < 6) and not (rush and shrink and i + 1 == n):
                z = 1.0 + push * (t / d)
                nw, nh = int(round(W * z)), int(round(H * z))
                if nw > W and nh > H:
                    im = im.resize((nw, nh), Image.Resampling.BILINEAR)
                    # Zoom around target_xy so the locked subject stays rock-solid
                    ox = int(round(target_xy[0] * (z - 1.0)))
                    oy = int(round(target_xy[1] * (z - 1.0)))
                    ox = max(0, min(nw - W, ox))
                    oy = max(0, min(nh - H, oy))
                    im = im.crop((ox, oy, ox + W, oy + H))
            if overlays[i] is not None:
                im = im.convert("RGBA")
                im.alpha_composite(overlays[i])
                im = im.convert("RGB")
            if captions[i] is not None:
                im = im.convert("RGBA")
                im.alpha_composite(captions[i])
                im = im.convert("RGB")
            if rush and shrink and i + 1 == n and t_abs >= hold_end - 1e-6:
                im = shrink_to_thumb(im, min(1.0, (t_abs - hold_end) / RUSH_SHRINK), (W, H))
            arr = np.asarray(im, dtype=np.float32)
            if flash and i > 0 and t < 1.5 / fps:
                arr = arr + 55.0 * (1.0 - t / (1.5 / fps))
            g = grain_pool[f % len(grain_pool)]
            if g is not None:
                arr = arr + g[:, :, None]
            im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
            last_shown = im
            proc.stdin.write(im.tobytes())
        proc.stdin.close()
        rc = proc.wait()
    except BrokenPipeError:
        rc = proc.wait()
    if rc != 0:
        raise SystemExit(f"ffmpeg failed ({rc})")

    # 5. Sources & Premiere/Resolve XML
    src_lines = ["# Sources (Visual Match Cut)", "", f"Shots: {n} · Anchor mode: {anchor_mode}", ""]
    for i, r in enumerate(report, 1):
        u = f" — {r['url']}" if r.get("url") else ""
        at = f" @ {items[i - 1].get('start', 0.0):g} s" if is_video(items[i - 1]) else ""
        src_lines.append(f"{i}. **{r['label']}** (`{Path(r['image']).name}`{at}, {r['method']}){u}")
    src_lines += ["", "Made with Supercut (https://refs.video?from=supercut). You are responsible for the rights to what you publish."]
    src_path = work / "sources.md"
    src_path.write_text("\n".join(src_lines) + "\n")

    xml_path = Path(xml_out) if xml_out else out.with_suffix(".xml")
    v_items, markers = [], []
    for i, ap in enumerate(aligned_paths):
        en = starts[i + 1] if i + 1 < n else (card_start if card_start is not None else end)
        lbl = report[i]["label"] or f"shot-{i + 1:02d}"
        if i in clip_paths:
            v_items.append({"path": str(clip_paths[i][0]), "name": lbl, "start_s": starts[i], "end_s": en, "is_still": False, "src_in_s": 0.0, "duration_s": clip_paths[i][1]})
        else:
            v_items.append({"path": str(ap), "name": lbl, "start_s": starts[i], "end_s": en, "is_still": True})
        markers.append({"time_s": starts[i], "name": lbl, "comment": report[i].get("url") or report[i]["method"]})
    a_items = [{"path": str(wav_path), "name": "supercut-sfx", "start_s": 0.0, "end_s": end, "duration_s": end}] if (not mute and wav_path.exists()) else []
    m_items = [{"path": str(Path(music).resolve()), "name": Path(music).stem, "start_s": 0.0, "end_s": end, "src_in_s": offset, "duration_s": end + offset}] if (not mute and music) else []
    mc_xml.write_fcp7_xml(xml_path, out.stem, W, H, fps, v_items, audio_items=a_items, music_items=m_items, markers=markers)

    return {"video": str(out), "xml": str(xml_path), "sources": str(src_path), "contact": str(work / "contact.jpg"), "shots": n, "dropped": dropped, "duration": round(end, 3), "bpm": bpm}


def main():
    sub = sys.argv[1] if len(sys.argv) > 1 else ""
    if sub == "find":
        import mc_img_search
        ap = argparse.ArgumentParser(prog="supercut.py images find", description="Find real-world sign/poster photos containing a target word via Apple Vision OCR / Tesseract.")
        ap.add_argument("word", help="word that appears inside real physical signs (e.g. CINEMA)")
        ap.add_argument("--work", required=True)
        ap.add_argument("--count", type=int, default=9)
        ap.add_argument("--aspect", default="16:9", choices=list(R.ASPECTS))
        ap.add_argument("--min-word-px", type=int, default=140)
        a = ap.parse_args(sys.argv[2:])
        res = mc_img_search.find_sign_photos(a.word, a.work, count=a.count, aspect=a.aspect, min_word_px=a.min_word_px)
        print(json.dumps({"manifest": res["manifest"], "found": res["found"], "scanned": res["scanned"]}, indent=2))
        return

    if sub == "find-circles":
        import mc_find_circles
        ap = argparse.ArgumentParser(prog="supercut.py images find-circles", description="Search YouTube (Creative Commons, no key) for clips of round things, keep the moment where a clean circle holds, and write a manifest for --anchor circle.")
        ap.add_argument("subjects", nargs="+", help='search phrases, one per shot, e.g. "coffee cup top view" "car tyre close up" "vinyl record spinning"')
        ap.add_argument("--work", required=True)
        ap.add_argument("--candidates", type=int, default=4, help="videos tried per subject")
        ap.add_argument("--hd", type=int, default=1080, help="max height of the fetched clip")
        ap.add_argument("--any-license", action="store_true", help="search all of YouTube, not only Creative Commons (you then own the rights check)")
        ap.add_argument("--jobs", type=int, default=4)
        ap.add_argument("--sources", default="youtube,mixkit", help="comma list, tried in order: youtube (Creative Commons), mixkit (free licence)")
        a = ap.parse_args(sys.argv[2:])
        res = mc_find_circles.find_circle_clips(a.subjects, a.work, candidates=a.candidates, hd=a.hd, cc=not a.any_license, jobs=a.jobs, sources=a.sources.split(","))
        print(json.dumps(res, indent=2))
        return

    if sub == "make-sign":
        import mc_img_search
        ap = argparse.ArgumentParser(prog="supercut.py images make-sign", description="Search real signage photos for a word, OCR-lock them dead-center, and render a beat-synced MP4 + NLE XML.")
        ap.add_argument("word", help="word that appears inside real physical signs (e.g. CINEMA)")
        ap.add_argument("--work", required=True)
        ap.add_argument("--out", required=True)
        ap.add_argument("--count", type=int, default=9)
        ap.add_argument("--aspect", default="16:9", choices=list(R.ASPECTS))
        ap.add_argument("--bpm", type=float, default=165.0)
        ap.add_argument("--music")
        ap.add_argument("--push", type=float, default=0.08)
        ap.add_argument("--grain", type=float, default=2.0)
        ap.add_argument("--flash", action="store_true")
        ap.add_argument("--labels", action="store_true", help="show bottom photo label pills")
        ap.add_argument("--mute", action="store_true")
        ap.add_argument("--end-card")
        ap.add_argument("--xml")
        a = ap.parse_args(sys.argv[2:])
        res = mc_img_search.find_sign_photos(a.word, a.work, count=a.count, aspect=a.aspect)
        if res["found"] < 2:
            raise SystemExit(f"only found {res['found']} real-sign photos for '{a.word}'; pass a local folder to images instead")
        items = load_items([], res["manifest"])
        info = render_visual(
            items, a.work, a.out, aspect=a.aspect, anchor_mode="text", word=a.word, bpm=a.bpm, music=a.music,
            push=a.push, grain=a.grain, flash=a.flash, labels=a.labels, mute=a.mute,
            end_card=a.end_card or f"{a.word.upper()} — {res['found']} REAL SIGNS LOCKED BY OCR", xml_out=a.xml,
        )
        print(json.dumps(info, indent=2))
        return

    ap = argparse.ArgumentParser(description="Supercut Visual Match Cut: lock faces, real signs (OCR), objects, or logos across images on the beat.")
    ap.add_argument("images", nargs="*", help="image paths or a folder of images")
    ap.add_argument("--manifest", help="JSON manifest [{image, box?, eyes?, label?, url?}]")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--aspect", default="9:16", choices=list(R.ASPECTS))
    ap.add_argument("--anchor", default="auto", choices=["auto", "face", "text", "circle", "saliency", "box", "center"])
    ap.add_argument("--word", help="word to detect & lock inside photographs when --anchor text")
    ap.add_argument("--bpm", type=float, default=124.0)
    ap.add_argument("--music", help="optional music track; cuts snap to its beats")
    ap.add_argument("--step", type=int, default=1)
    ap.add_argument("--hold", type=int, default=3)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--push", type=float, default=0.06)
    ap.add_argument("--grain", type=float, default=2.0)
    ap.add_argument("--flash", action="store_true", help="1-frame soft white flash on cuts")
    ap.add_argument("--no-labels", action="store_true")
    ap.add_argument("--mute", action="store_true")
    ap.add_argument("--end-card", help="optional closing title text")
    ap.add_argument("--xml", help="optional Premiere/Resolve XML output path (default: <out>.xml)")
    ap.add_argument("--ramp", action="store_true", help="cuts speed up: two slow shots, one per beat, then half beats into a held last shot")
    ap.add_argument("--rush", action="store_true", help="face-supercut timing in frames: a held opener, 6-5-4 then 2-3 frame cuts, a two-shot breath, a held last face that shrinks to a thumbnail")
    ap.add_argument("--rush-open", type=float, default=1.6, help="seconds the first (setup) shot holds with --rush")
    ap.add_argument("--no-shrink", action="store_true", help="with --rush: skip the closing shrink to a thumbnail")
    ap.add_argument("--keep-unlocked", action="store_true", help="keep shots the lock couldn't find (default: drop them, since an off-centre shot breaks the cut)")
    a = ap.parse_args()
    items = load_items(a.images, a.manifest)
    info = render_visual(
        items, a.work, a.out, aspect=a.aspect, anchor_mode=a.anchor, word=a.word, bpm=a.bpm, music=a.music,
        step=a.step, hold=a.hold, fps=a.fps, push=a.push, grain=a.grain, flash=a.flash,
        labels=not a.no_labels, mute=a.mute, end_card=a.end_card, xml_out=a.xml, keep_unlocked=a.keep_unlocked, ramp=a.ramp,
        rush=a.rush, rush_open=a.rush_open, shrink=not a.no_shrink,
    )
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()

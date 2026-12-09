#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["numpy", "pillow", "opencv-python-headless"]
# ///
"""Motion match cut: the moving thing carries across the cut. At every cut the subject of the outgoing shot and the
subject of the incoming shot sit in the same spot on screen, at the same size, moving the same way at about the same
speed, and the cut lands mid-action. A runner's stride becomes a horse's gallop becomes a cyclist, and the eye never
has to look for where the movement went.

    uv run scripts/mc_motion.py clips/ --work work/motion --out motion.mp4 --aspect 16:9 --bpm 120 --match-speed
    uv run scripts/mc_motion.py --manifest clips.json --work work/motion --out motion.mp4 --music song.mp3 --match-speed

How it works:
  1. Subjects: an object detector (YOLOX-nano, Apache-2.0, ~4 MB ONNX run by OpenCV, fetched once to
     ~/.cache/supercut with no key) finds the people, animals and vehicles in every analysis frame. Dense optical
     flow (Farneback) gives the motion: the camera's own motion is fitted per frame (RANSAC similarity on the
     background flow) and taken out. The subject is the detection that moves most against its background, followed
     from frame to frame. Per frame it keeps the subject's box, position, size and its motion relative to the
     background (a tracking shot of a runner reads as "runner moving right", not "background moving left").
     Without the model (offline, or SUPERCUT_DETECTOR=off) it falls back to the biggest blob moving against the
     background, which is weaker: moving water, grass or parallax can win.
  2. Clips with no clear moving subject most of the time (a POV drive, a landscape pan) are dropped and listed.
  3. Candidate windows in every clip (one per 0.2 s); head = the subject in its first 0.2 s, tail = in its last 0.2 s.
  4. The order of the clips (unless --keep-order) and the in-point of every clip are chosen so each incoming head
     continues the outgoing tail: direction first, then speed, then whether the subject can be put in the same spot
     at the same size.
  5. Reframe: every incoming shot is zoomed (1x to --max-zoom) and shifted so its subject lands exactly where the
     last shot's subject was, at the same size. --allow-flip may mirror a clip to turn its direction.
  6. --match-speed retimes shots (0.6x to 1.8x) so the on-screen speed carries across the cut too.
  7. Render: frame, cut on the beat (fixed --bpm, or the beats of --music), mux the music.

Outputs: MP4, a Premiere Pro / DaVinci Resolve XML timeline (the shots in work/shots/), motion.check.json (per cut:
angle difference, speed ratio, position gap, size ratio, verdict), motion_cuts.jpg (each cut as outgoing last frame |
incoming first frame | the two blended, with the subject boxes and motion arrows), and sources.md.

Manifest: [{"video": "clip.mp4", "start": 0, "end": 12, "label": "Runner · Mixkit", "url": "https://…"}]
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".ogv", ".mkv", ".m4v"}
AN_W = 256          # analysis width (px)
AN_FPS = 15.0       # analysis frame rate
EDGE = 0.2          # seconds of head / tail used to read the subject at a cut
STEP = 0.2          # candidate window spacing (s)
MIN_SUBJECT = 0.25  # a clip needs a clear moving subject in at least this share of its frames
MAX_ZOOM = 1.6
MIN_SPEED = 0.06    # on-screen frame widths per second: slower than this, the subject is standing still at the cut
MAX_BOX = 0.35      # a "subject" filling more of the frame than this is a close-up, not something to lock
DET_W = 416         # detection frame width (px)
MODEL_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx"
MODEL_SHA256 = "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d"
# COCO classes that move on their own: person, bicycle, car, motorcycle, airplane, bus, train, truck, boat, bird, cat,
# dog, horse, sheep, cow, elephant, bear, zebra, giraffe, sports ball
MOVERS = {0, 1, 2, 3, 4, 5, 6, 7, 8, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 32}
ICE = (134, 228, 240)

# state vector columns (per analysis frame and per head / tail)
VX, VY, OK, CX, CY, SIZE, BX, BY, BW, BH, ACT = range(11)
NCOL = 11


def state(vx=0.0, vy=0.0, cx=0.5, cy=0.5, size=0.2, ok=1.0, box=None):
    """A subject state by hand (tests, manifests): velocity in frame widths / s, centre and size in 0..1."""
    bw = bh = size
    bx, by, bw, bh = box if box else (cx - bw / 2, cy - bh / 2, bw, bh)
    return np.array([vx, vy, ok, cx, cy, size, bx, by, bw, bh, math.hypot(vx, vy)], np.float32)


# ---------------------------------------------------------------- analysis

def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    st = j["streams"][0]
    return int(st["width"]), int(st["height"]), float(j["format"].get("duration") or 0.0)


def read_frames(path, start, dur, width=DET_W, fps=AN_FPS):
    """BGR frames at detection size, (N, h, w, 3) uint8."""
    w0, h0, _ = probe(path)
    h = max(16, int(round(width * h0 / w0 / 2)) * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(path),
           "-vf", f"fps={fps},scale={width}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (width * h * 3)
    return np.frombuffer(raw[: n * width * h * 3], np.uint8).reshape(n, h, width, 3)


def read_gray(path, start, dur, width=AN_W, fps=AN_FPS):
    """Grayscale frames at analysis size, (N, h, w) uint8."""
    w0, h0, _ = probe(path)
    h = max(16, int(round(width * h0 / w0 / 2)) * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(path),
           "-vf", f"fps={fps},scale={width}:{h}", "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (width * h)
    return np.frombuffer(raw[: n * width * h], np.uint8).reshape(n, h, width)


_NET = None


def detector():
    """The YOLOX-nano net, fetched once to ~/.cache/supercut (checked by SHA-256). None when unavailable."""
    global _NET
    if _NET is not None:
        return _NET or None
    import os
    import hashlib
    import cv2
    if os.environ.get("SUPERCUT_DETECTOR", "").lower() in ("off", "0", "no"):
        _NET = False
        return None
    path = Path(os.environ.get("SUPERCUT_DETECTOR_PATH", Path.home() / ".cache" / "supercut" / "yolox_nano.onnx"))
    ok = path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == MODEL_SHA256
    if not ok:
        try:
            import urllib.request
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            urllib.request.urlretrieve(MODEL_URL, tmp)
            if hashlib.sha256(tmp.read_bytes()).hexdigest() != MODEL_SHA256:
                tmp.unlink()
                raise ValueError("checksum mismatch")
            tmp.replace(path)
            ok = True
        except Exception as e:  # offline: fall back to motion blobs
            print(f"motion: subject detector unavailable ({e}); using motion blobs instead", file=sys.stderr)
    _NET = cv2.dnn.readNetFromONNX(str(path)) if ok else False
    return _NET or None


def detect(net, img, conf_min=0.3):
    """YOLOX on one BGR frame: [(class, confidence, (x, y, w, h) in pixels)] after NMS."""
    import cv2
    S = 416
    h, w = img.shape[:2]
    r = min(S / h, S / w)
    pad = np.full((S, S, 3), 114, np.uint8)
    pad[: int(h * r), : int(w * r)] = cv2.resize(img, (int(w * r), int(h * r)))
    net.setInput(pad.astype(np.float32).transpose(2, 0, 1)[None])
    out = net.forward()[0]
    grids, strides = [], []
    for st in (8, 16, 32):
        g = S // st
        yv, xv = np.meshgrid(np.arange(g), np.arange(g), indexing="ij")
        grids.append(np.stack([xv, yv], -1).reshape(-1, 2))
        strides.append(np.full((g * g, 1), st))
    grids, strides = np.concatenate(grids), np.concatenate(strides)
    xy = (out[:, :2] + grids) * strides / r
    wh = np.exp(out[:, 2:4]) * strides / r
    sc = out[:, 4:5] * out[:, 5:]
    cls, conf = sc.argmax(1), sc.max(1)
    keep = np.nonzero(conf > conf_min)[0]
    boxes = [[float(xy[i, 0] - wh[i, 0] / 2), float(xy[i, 1] - wh[i, 1] / 2), float(wh[i, 0]), float(wh[i, 1])] for i in keep]
    if not boxes:
        return []
    idx = np.array(cv2.dnn.NMSBoxes(boxes, conf[keep].tolist(), conf_min, 0.45)).reshape(-1)
    return [(int(cls[keep[i]]), float(conf[keep[i]]), tuple(boxes[i])) for i in idx]


def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix, iy = max(0.0, min(ax + aw, bx + bw) - max(ax, bx)), max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / max(1e-9, aw * ah + bw * bh - inter)


def camera_flow(f, X, Y, pts, gx, gy, skip=None):
    """The camera's motion as a flow field: RANSAC similarity fitted to the flow at grid points (outside `skip`)."""
    import cv2
    fl = f[gy, gx].reshape(-1, 2)
    sel = np.ones(len(pts), bool) if skip is None else ~skip[gy, gx].reshape(-1)
    if sel.sum() < 12:
        sel[:] = True
    Mx, _ = cv2.estimateAffinePartial2D(pts[sel], pts[sel] + fl[sel], method=cv2.RANSAC, ransacReprojThreshold=0.7, maxIters=400)
    if Mx is None:
        return np.full_like(X, float(np.median(fl[sel, 0]))), np.full_like(Y, float(np.median(fl[sel, 1])))
    return Mx[0, 0] * X + Mx[0, 1] * Y + Mx[0, 2] - X, Mx[1, 0] * X + Mx[1, 1] * Y + Mx[1, 2] - Y


def subject_series(gray, color=None):
    """Per analysis frame: the moving subject once the camera's motion is taken out (see the state columns).
    With colour frames and the detector, the subject is a detected person / animal / vehicle; otherwise a motion blob."""
    import cv2
    n, h, w = gray.shape
    out = np.zeros((max(0, n - 1), NCOL), np.float32)
    Y, X = np.mgrid[0:h, 0:w].astype(np.float32)
    gy, gx = np.mgrid[2:h:4, 2:w:4]
    pts = np.stack([gx.ravel(), gy.ravel()], 1).astype(np.float32)
    net = detector() if color is not None else None
    prev_box = None
    for i in range(n - 1):
        f = cv2.calcOpticalFlowFarneback(gray[i], gray[i + 1], None, 0.5, 3, 15, 3, 5, 1.2, 0)
        if net is not None:
            sx = w / color.shape[2]
            dets = [(c, p, tuple(v * sx for v in b)) for c, p, b in detect(net, color[min(i, len(color) - 1)]) if c in MOVERS]
            dets = [d for d in dets if 0.003 <= d[2][2] * d[2][3] / (w * h) <= MAX_BOX]
            skip = np.zeros((h, w), bool)
            for _, _, (bx, by, bw, bh) in dets:
                skip[max(0, int(by)):int(by + bh) + 1, max(0, int(bx)):int(bx + bw) + 1] = True
            camx, camy = camera_flow(f, X, Y, pts, gx, gy, skip)
            rx, ry = f[..., 0] - camx, f[..., 1] - camy
            best, bscore = None, 0.0
            for c, p, (bx, by, bw, bh) in dets:
                # the middle of the box: mostly subject, little background
                x0, x1 = int(max(0, bx + bw * 0.2)), int(min(w, bx + bw * 0.8)) + 1
                y0, y1 = int(max(0, by + bh * 0.2)), int(min(h, by + bh * 0.8)) + 1
                vx, vy = float(np.median(rx[y0:y1, x0:x1])), float(np.median(ry[y0:y1, x0:x1]))
                sp = math.hypot(vx, vy) * AN_FPS / w
                score = p * (0.25 + min(1.0, sp / 0.15)) * (2.0 if prev_box and iou(prev_box, (bx, by, bw, bh)) > 0.3 else 1.0)
                if score > bscore:
                    best, bscore = (vx, vy, bx, by, bw, bh), score
            if best is None:
                prev_box = None
                continue
            vx, vy, bx, by, bw, bh = best
            prev_box = (bx, by, bw, bh)
            vx, vy = vx * AN_FPS / w, vy * AN_FPS / w
            out[i] = (vx, vy, 1.0, (bx + bw / 2) / w, (by + bh / 2) / h, math.sqrt(bw * bh / (w * h)),
                      bx / w, by / h, bw / w, bh / h, math.hypot(vx, vy))
            continue
        camx, camy = camera_flow(f, X, Y, pts, gx, gy)
        rx, ry = f[..., 0] - camx, f[..., 1] - camy
        mag = np.hypot(rx, ry)
        thr = max(0.6, 2.5 * float(np.median(mag)))
        mask = cv2.morphologyEx((mag > thr).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        nl, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if nl < 2:
            continue
        score = np.bincount(lab.ravel(), weights=mag.ravel(), minlength=nl)
        score[0] = 0
        k = int(np.argmax(score))
        area = stats[k, cv2.CC_STAT_AREA] / float(w * h)
        if not (0.002 <= area <= 0.45):
            continue
        comp = lab == k
        wt = mag[comp]
        cx = float((X[comp] * wt).sum() / wt.sum() / w)
        cy = float((Y[comp] * wt).sum() / wt.sum() / h)
        vx = float(rx[comp].mean()) * AN_FPS / w
        vy = float(ry[comp].mean()) * AN_FPS / w
        bx, by = stats[k, cv2.CC_STAT_LEFT] / w, stats[k, cv2.CC_STAT_TOP] / h
        bw, bh = stats[k, cv2.CC_STAT_WIDTH] / w, stats[k, cv2.CC_STAT_HEIGHT] / h
        out[i] = (vx, vy, 1.0, cx, cy, math.sqrt(area), bx, by, bw, bh, math.hypot(vx, vy))
    return out


def summarise(series, a, b):
    """The subject over analysis frames [a, b): medians over the frames where it was found; OK = share found."""
    a, b = max(0, a), max(a + 1, min(len(series), b))
    s = series[a:b]
    if len(s) == 0:
        return state(ok=0.0)
    good = s[s[:, OK] > 0]
    if len(good) == 0:
        return state(ok=0.0)
    v = np.median(good, axis=0).astype(np.float32)
    v[OK] = len(good) / len(s)
    return v


def analyse_clip(it, work, max_len=30.0):
    path = Path(it["video"])
    w0, h0, dur = probe(path)
    start = float(it.get("start", 0.0))
    end = min(dur, float(it.get("end", dur)), start + max_len)
    mode = "det" if detector() is not None else "blob"
    key = f"{path.stem}-{start:.2f}-{end:.2f}-{mode}4"
    cache = work / "flow" / f"{key}.npy"
    if cache.exists():
        series = np.load(cache)
    else:
        color = read_frames(path, start, end - start) if mode == "det" else None
        series = subject_series(read_gray(path, start, end - start), color)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.save(cache, series)
    found = float(series[:, OK].mean()) if len(series) else 0.0
    return {"start": start, "end": end, "series": series, "src": (w0, h0), "found": found}


def to_frame(v, src, aspect, flip=False):
    """Source-normalised state -> the output frame (centre crop to the aspect), optionally mirrored."""
    v = v.copy()
    if flip:
        v[VX], v[CX], v[BX] = -v[VX], 1 - v[CX], 1 - v[BX] - v[BW]
    W, H = ASPECTS[aspect]
    As, Ao = src[0] / src[1], W / H
    fw, fh = (Ao / As, 1.0) if As > Ao else (1.0, As / Ao)
    v[CX], v[BX] = (v[CX] - (1 - fw) / 2) / fw, (v[BX] - (1 - fw) / 2) / fw
    v[CY], v[BY] = (v[CY] - (1 - fh) / 2) / fh, (v[BY] - (1 - fh) / 2) / fh
    v[BW], v[BH] = v[BW] / fw, v[BH] / fh
    v[SIZE] = v[SIZE] / math.sqrt(fw * fh)
    v[VX], v[VY], v[ACT] = v[VX] / fw, v[VY] / fw, v[ACT] / fw
    return v


def windows(clip, length, aspect="16:9", flip=False):
    """Candidate windows of `length` source seconds: dicts with t0, head, tail (subject states), activity."""
    s, out = clip["series"], []
    span = clip["end"] - clip["start"]
    e = max(2, int(round(EDGE * AN_FPS)))
    t = 0.0
    starts = []
    while t + length <= span + 1e-6:
        starts.append(t)
        t += STEP
    if not starts:
        starts, length = [0.0], span
    for t in starts:
        a, b = int(round(t * AN_FPS)), max(int(round(t * AN_FPS)) + 2, int(round((t + length) * AN_FPS)))
        head, tail, body = summarise(s, a, a + e), summarise(s, b - e - 1, b - 1), summarise(s, a, b - 1)
        for fl in ([False, True] if flip else [False]):
            out.append({"t0": clip["start"] + t, "length": length, "head": to_frame(head, clip["src"], aspect, fl),
                        "tail": to_frame(tail, clip["src"], aspect, fl), "activity": float(body[ACT] * body[OK]), "flip": fl})
    return out


# ---------------------------------------------------------------- matching

def shown(v, z=1.0, u=(0.5, 0.5)):
    """A subject state as it appears on screen after zoom z centred on u (output-frame coords)."""
    d = v.copy()
    d[CX], d[CY] = (v[CX] - u[0]) * z + 0.5, (v[CY] - u[1]) * z + 0.5
    d[BX], d[BY] = (v[BX] - u[0]) * z + 0.5, (v[BY] - u[1]) * z + 0.5
    d[BW], d[BH], d[SIZE] = v[BW] * z, v[BH] * z, v[SIZE] * z
    d[VX], d[VY], d[ACT] = v[VX] * z, v[VY] * z, v[ACT] * z
    return d


def align(target, head, max_zoom=MAX_ZOOM, z_range=None):
    """Zoom and centre for the incoming shot so its head subject lands on `target` (an on-screen state) at the same
    size (z searched in z_range, default from the size match up to max_zoom). Returns (z, (ux, uy), pos err, size err)."""
    want = target[SIZE] / max(1e-4, head[SIZE])
    best = None
    lo, hi = z_range if z_range else (min(max(1.0, want), max_zoom), max_zoom)
    for z in np.unique(np.clip(np.r_[lo, np.linspace(lo, hi, 7)], 1.0, max_zoom)):
        half = 0.5 / z
        ux = float(np.clip(head[CX] - (target[CX] - 0.5) / z, half, 1 - half))
        uy = float(np.clip(head[CY] - (target[CY] - 0.5) / z, half, 1 - half))
        d = shown(head, z, (ux, uy))
        pos = float(math.hypot(d[CX] - target[CX], d[CY] - target[CY]))
        size = abs(math.log(max(1e-4, d[SIZE]) / max(1e-4, target[SIZE])))
        cost = 3.0 * pos + size + 0.25 * math.log(z)
        if best is None or cost < best[0]:
            best = (cost, float(z), (ux, uy), pos, size)
    return best[1:]


def cut_solve(T, Hd, max_zoom=MAX_ZOOM):
    """For every outgoing tail in T (n, NCOL) against every incoming head in Hd (m, NCOL): the reframe of both sides of
    the cut (zoom 1..max_zoom and centre for the outgoing tail and for the incoming head) that puts the two subjects
    on the same spot at the same size, and what that cut costs. Arrays of shape (n, m)."""
    T = np.atleast_2d(T)[:, None, :].astype(np.float64)
    Hd = np.atleast_2d(Hd)[None, :, :].astype(np.float64)
    sa, sb = np.hypot(T[..., VX], T[..., VY]), np.hypot(Hd[..., VX], Hd[..., VY])
    cos = (T[..., VX] * Hd[..., VX] + T[..., VY] * Hd[..., VY]) / np.maximum(sa * sb, 1e-9)
    ts, hs = np.maximum(T[..., SIZE], 1e-4), np.maximum(Hd[..., SIZE], 1e-4)
    ratio = ts / hs
    shape = np.broadcast(T[..., 0], Hd[..., 0]).shape

    def meet(pt, ph, zt, zh):
        """Per axis: where the two subjects can meet on screen, and the gap left if they can't."""
        at, ah = 0.5 / zt, 0.5 / zh
        lo_t, hi_t = (pt - (1 - at)) * zt + 0.5, (pt - at) * zt + 0.5
        lo_h, hi_h = (ph - (1 - ah)) * zh + 0.5, (ph - ah) * zh + 0.5
        lo, hi = np.maximum(lo_t, lo_h), np.minimum(hi_t, hi_h)
        pref = ((pt - 0.5) * zt + (ph - 0.5) * zh) / 2 + 0.5      # least shift from the shots' own framing
        P = np.where(lo <= hi, np.clip(pref, lo, hi), (lo + hi) / 2)
        Pt, Ph = np.clip(P, lo_t, hi_t), np.clip(P, lo_h, hi_h)
        return pt - (Pt - 0.5) / zt, ph - (Ph - 0.5) / zh, np.abs(Pt - Ph)

    best = None
    for zt in list(np.linspace(1.0, max_zoom, 7)) + [np.clip(1.0 / ratio, 1.0, max_zoom)]:
        zt = np.broadcast_to(zt, shape)
        zh = np.clip(zt * ratio, 1.0, max_zoom)
        utx, uhx, gx = meet(T[..., CX], Hd[..., CX], zt, zh)
        uty, uhy, gy = meet(T[..., CY], Hd[..., CY], zt, zh)
        pos = np.hypot(gx, gy)
        size = np.abs(np.log(zh * hs / (zt * ts)))
        c = 3.0 * pos + size + 0.25 * (np.log(zt) + np.log(zh))
        cand = {"c": c, "zt": zt, "zh": zh, "utx": utx, "uty": uty, "uhx": uhx, "uhy": uhy, "pos": pos, "size": size}
        if best is None:
            best = cand
        else:
            m = c < best["c"]
            best = {k: np.where(m, cand[k], best[k]) for k in best}
    speed = np.abs(np.log(np.maximum(sa * best["zt"], 1e-6) / np.maximum(sb * best["zh"], 1e-6)))
    cost = (1 - cos) * 2.0 + 0.6 * speed + 2.5 * best["pos"] + 0.8 * best["size"] + 0.2 * (np.log(best["zt"]) + np.log(best["zh"]))
    cost = np.where((sa * best["zt"] < MIN_SPEED) | (sb * best["zh"] < MIN_SPEED), 3.0, cost)   # standing still at the cut
    cost = np.where((T[..., OK] < 0.5) | (Hd[..., OK] < 0.5), 4.0, cost)   # no subject at the cut
    best["cost"] = cost
    return best


def cost_matrix(T, Hd, max_zoom=MAX_ZOOM):
    return cut_solve(T, Hd, max_zoom)["cost"]


def cut_cost(tail, head, max_zoom=MAX_ZOOM):
    """How badly the incoming head continues the outgoing (on-screen) tail once reframed. 0 = perfect."""
    return float(cost_matrix(tail, head, max_zoom)[0, 0])


def cut_report(tail, head):
    """Both states on screen (after reframing)."""
    va, vb = tail[[VX, VY]], head[[VX, VY]]
    sa, sb = float(np.hypot(*va)), float(np.hypot(*vb))
    ok = tail[OK] >= 0.5 and head[OK] >= 0.5 and sa >= MIN_SPEED and sb >= MIN_SPEED
    ang = math.degrees(math.acos(max(-1, min(1, float(np.dot(va, vb) / (sa * sb)))))) if ok else 180.0
    ratio = (sb / sa) if sa > 1e-6 else 0.0
    gap = float(np.hypot(tail[CX] - head[CX], tail[CY] - head[CY]))
    sz = float(head[SIZE] / max(1e-4, tail[SIZE]))
    good = ok and ang <= 30 and 0.6 <= ratio <= 1.65 and gap <= 0.08 and 0.74 <= sz <= 1.35
    near = ok and ang <= 60 and gap <= 0.18
    return {"angle_deg": round(ang, 1), "speed_ratio": round(ratio, 2), "speed": round(sa, 3), "position_gap": round(gap, 3), "size_ratio": round(sz, 2),
            "verdict": "match" if good else ("close" if near else "weak"),
            "out_dir_deg": round(math.degrees(math.atan2(va[1], va[0])), 1), "in_dir_deg": round(math.degrees(math.atan2(vb[1], vb[0])), 1)}


def pair_matrix(cands, max_zoom=MAX_ZOOM):
    """C[a][b] = best cut cost from clip a's tail into clip b's head over all their windows."""
    n = len(cands)
    tails = [np.stack([w["tail"] for w in c]) for c in cands]
    heads = [np.stack([w["head"] for w in c]) for c in cands]
    C = np.full((n, n), np.inf)
    for a in range(n):
        for b in range(n):
            if a != b:
                C[a, b] = float(cost_matrix(tails[a], heads[b], max_zoom).min())
    return C


def best_path(C, motion, shots):
    """Best open path through `shots` of the clips: greedy from every start, then swap in unused clips and 2-opt
    until nothing improves."""
    n = len(C)
    shots = min(shots, n)
    if shots >= n:
        return best_order(C, motion)
    cost = lambda p: sum(C[p[i], p[i + 1]] for i in range(len(p) - 1))
    best, bc = None, math.inf
    for first in range(n):
        p, left = [first], set(range(n)) - {first}
        while len(p) < shots:
            nxt = min(left, key=lambda k: C[p[-1], k])
            p.append(nxt)
            left.remove(nxt)
        c = cost(p)
        if c < bc:
            best, bc = p, c
    improved = True
    while improved:
        improved = False
        unused = set(range(n)) - set(best)
        for i in range(shots):
            for k in list(unused):
                cand = best[:i] + [k] + best[i + 1:]
                c = cost(cand)
                if c + 1e-9 < bc:
                    unused.add(best[i])
                    unused.discard(k)
                    best, bc, improved = cand, c, True
        for i in range(0, shots - 1):
            for j in range(i + 1, shots):
                cand = best[:i] + best[i:j + 1][::-1] + best[j + 1:]
                c = cost(cand)
                if c + 1e-9 < bc:
                    best, bc, improved = cand, c, True
    return best


def best_order(C, motion):
    """Greedy path from each of the most moving clips, then 2-opt on the open path."""
    n = len(C)
    if n <= 2:
        return list(range(n)) if n < 2 or C[0, 1] <= C[1, 0] else [1, 0]
    best, best_cost_ = None, math.inf
    for first in sorted(range(n), key=lambda k: -motion[k])[: min(n, 6)]:
        order, left = [first], set(range(n)) - {first}
        while left:
            nxt = min(left, key=lambda k: C[order[-1], k])
            order.append(nxt)
            left.remove(nxt)
        cost = sum(C[order[i], order[i + 1]] for i in range(n - 1))
        if cost < best_cost_:
            best, best_cost_ = order, cost
    improved = True
    while improved:
        improved = False
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                cand = best[:i] + best[i:j + 1][::-1] + best[j + 1:]
                cost = sum(C[cand[k], cand[k + 1]] for k in range(n - 1))
                if cost + 1e-9 < best_cost_:
                    best, best_cost_, improved = cand, cost, True
    return best


def pick_windows(order, cands, max_zoom=MAX_ZOOM):
    """Viterbi over the chosen order: one window per clip, minimum total cut cost (subject-less windows penalised)."""
    idle = lambda w: (0.0 if w["activity"] > MIN_SPEED else 0.6) + (0.05 if w["flip"] else 0.0)   # mirror only when it helps
    prev = [idle(w) for w in cands[order[0]]]
    back = []
    for k in range(1, len(order)):
        A, B = cands[order[k - 1]], cands[order[k]]
        tot = np.asarray(prev)[:, None] + cost_matrix(np.stack([w["tail"] for w in A]), np.stack([w["head"] for w in B]), max_zoom)
        bk = tot.argmin(0)
        cur = tot[bk, np.arange(len(B))] + np.array([idle(w) for w in B])
        prev, back = cur, back + [bk]
    j = int(np.argmin(prev))
    picks = [j]
    for bk in reversed(back):
        j = int(bk[j])
        picks.append(j)
    picks.reverse()
    return [dict(cands[order[k]][picks[k]]) for k in range(len(order))]


def reframe(chosen, max_zoom=MAX_ZOOM):
    """Keyframed reframe per shot: a zoom and centre at its head (set by the cut into it) and at its tail (set by the cut
    out of it), eased in between. Each cut is solved on its own, so zooms never pile up along the film."""
    for w in chosen:
        w["zoom_head"], w["center_head"], w["zoom_tail"], w["center_tail"] = 1.0, (0.5, 0.5), 1.0, (0.5, 0.5)
    for k in range(1, len(chosen)):
        a, b = chosen[k - 1], chosen[k]
        if a["tail"][OK] < 0.5 or b["head"][OK] < 0.5:
            continue
        r = {key: float(np.asarray(v).reshape(-1)[0]) for key, v in cut_solve(a["tail"], b["head"], max_zoom).items()}
        a["zoom_tail"], a["center_tail"] = r["zt"], (r["utx"], r["uty"])
        b["zoom_head"], b["center_head"] = r["zh"], (r["uhx"], r["uhy"])
    first, last = chosen[0], chosen[-1]
    first["zoom_head"], first["center_head"] = first["zoom_tail"], first["center_tail"]   # nothing to meet before it
    last["zoom_tail"], last["center_tail"] = last["zoom_head"], last["center_head"]
    return chosen


def at_cut(w, side):
    """The window's subject state as it shows on screen at its head or tail."""
    return shown(w[side], w[f"zoom_{side}"], w[f"center_{side}"])


def speed_plan(chosen, lo=0.6, hi=1.8, keep=0.35):
    """Playback speed per shot so each head moves as fast on screen as the shot before ends, without the whole film
    drifting slow or fast: least squares on log speeds (each cut's mismatch, plus `keep` pulling every shot toward 1x)."""
    n = len(chosen)
    if n < 2:
        return [1.0] * n
    A, rhs = [], []
    for k in range(1, n):
        za, zb = chosen[k - 1].get("zoom_tail", 1.0), chosen[k].get("zoom_head", 1.0)
        sa = float(np.hypot(*chosen[k - 1]["tail"][[VX, VY]])) * za
        sb = float(np.hypot(*chosen[k]["head"][[VX, VY]])) * zb
        if sa < 0.01 or sb < 0.01:
            continue
        row = np.zeros(n)
        row[k], row[k - 1] = 1.0, -1.0
        A.append(row)
        rhs.append(math.log(sa / sb))
    for k in range(n):
        row = np.zeros(n)
        row[k] = keep
        A.append(row)
        rhs.append(0.0)
    x = np.linalg.lstsq(np.array(A), np.array(rhs), rcond=None)[0]
    return [float(max(lo, min(hi, math.exp(v)))) for v in x]


# ---------------------------------------------------------------- render

def shot_lengths(n, bpm, beats_per_shot, music, work):
    if music:
        bj = work / "beats.json"
        subprocess.run(["uv", "run", str(HERE / "beats.py"), str(music), "--out", str(bj)], check=True, capture_output=True)
        j = json.loads(bj.read_text())
        if j.get("bpm"):
            bpm = float(j["bpm"])
    return [beats_per_shot * 60.0 / bpm] * n, bpm


def render(items, chosen, speeds, lengths, aspect, out, music, work, fps=30):
    """Each shot is written to work/shots/NN.mp4 (retimed, flipped, framed): the XML timeline points at these."""
    W, H = ASPECTS[aspect]
    tmp = work / "shots"
    tmp.mkdir(parents=True, exist_ok=True)
    parts = []
    for k, (it, w, sp, L) in enumerate(zip(items, chosen, speeds, lengths)):
        src_len = L * sp
        _, _, dur = probe(it["video"])
        t0 = min(w["t0"], max(0.0, dur - src_len - 0.05))
        vf = f"setpts=(PTS-STARTPTS)/{sp:.4f},fps={fps}," + framing(w, W, H, frames=int(round(L * fps)))
        p = tmp / f"{k:02d}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t0:.3f}", "-t", f"{src_len + 0.2:.3f}", "-i", str(it["video"]),
                        "-vf", vf, "-frames:v", str(int(round(L * fps))), "-an", "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                        "-pix_fmt", "yuv420p", str(p)], check=True)
        parts.append(p)
    lst = work / "shots.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    total = sum(int(round(L * fps)) for L in lengths) / fps
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst)]
    if music:
        cmd += ["-i", str(music), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k",
                "-af", f"afade=t=out:st={max(0, total - 0.6):.3f}:d=0.6", "-t", f"{total:.3f}"]
    cmd += ["-c:v", "copy", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return total, parts


def framing(w, W, H, side=None, frames=1, fps=30):
    """ffmpeg filters: mirror, centre-crop to the aspect, then the shot's reframe. side='head'/'tail' gives that still
    framing; otherwise the zoom and centre ease from the head keyframe to the tail keyframe over `frames` frames
    (zoompan: one output frame per input frame, constant size, so every frame is placed exactly)."""
    vf = ("hflip," if w["flip"] else "") + f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    zh, (hx, hy) = w.get("zoom_head", 1.0), w.get("center_head", (0.5, 0.5))
    zt, (tx, ty) = w.get("zoom_tail", 1.0), w.get("center_tail", (0.5, 0.5))
    if side:
        zh, hx, hy = (zh, hx, hy) if side == "head" else (zt, tx, ty)
        zt, tx, ty = zh, hx, hy
    if max(zh, zt) <= 1.001 and abs(hx - 0.5) + abs(hy - 0.5) + abs(tx - 0.5) + abs(ty - 0.5) < 1e-3:
        return vf + ",setsar=1"
    if side or (abs(zt - zh) < 1e-4 and abs(tx - hx) + abs(ty - hy) < 1e-4):     # one still framing: exact crop
        cw, ch = W / zh, H / zh
        x = min(max(0.0, hx * W - cw / 2), W - cw)
        y = min(max(0.0, hy * H - ch / 2), H - ch)
        return vf + f",crop={cw:.3f}:{ch:.3f}:{x:.3f}:{y:.3f},scale={W}:{H}:flags=lanczos,setsar=1"
    e = f"((1-cos(PI*min(1,on/{max(1, frames - 1)})))/2)"              # ease in-out, 0 at the head, 1 at the tail
    z = f"({zh:.5f}+({zt - zh:.5f})*{e})"
    ux, uy = f"({hx:.5f}+({tx - hx:.5f})*{e})", f"({hy:.5f}+({ty - hy:.5f})*{e})"
    # work at 2x so zoompan's whole-pixel window steps don't show as jitter
    return (vf + f",scale={2 * W}:{2 * H}:flags=lanczos"
            f",zoompan=z='{z}':x='max(0,min(iw-iw/zoom,{ux}*iw-iw/zoom/2))':y='max(0,min(ih-ih/zoom,{uy}*ih-ih/zoom/2))'"
            f":d=1:s={W}x{H}:fps={fps},setsar=1")


def frame_at(path, t, w, size, side):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", str(path), "-frames:v", "1",
                          "-vf", framing(w, size[0], size[1], side), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    if len(raw) < size[0] * size[1] * 3:
        return Image.new("RGB", size, (12, 12, 13))
    return Image.frombytes("RGB", size, raw[: size[0] * size[1] * 3])


def mark(d, v, size, color=ICE):
    """Subject box, centre and motion arrow of an on-screen state."""
    w, h = size
    if v[OK] < 0.5:
        return
    d.rectangle([v[BX] * w, v[BY] * h, (v[BX] + v[BW]) * w, (v[BY] + v[BH]) * h], outline=color, width=3)
    x0, y0 = v[CX] * w, v[CY] * h
    sp = float(np.hypot(v[VX], v[VY]))
    if sp > 0.01:
        k = 90.0 / (sp * w)
        x1, y1 = x0 + v[VX] * w * k, y0 + v[VY] * w * k
        d.line([(x0, y0), (x1, y1)], fill=color, width=5)
        ang = math.atan2(y1 - y0, x1 - x0)
        for da in (2.6, -2.6):
            d.line([(x1, y1), (x1 + 16 * math.cos(ang + da), y1 + 16 * math.sin(ang + da))], fill=color, width=5)
    d.ellipse([x0 - 6, y0 - 6, x0 + 6, y0 + 6], outline=color, width=3)


def cuts_sheet(items, chosen, speeds, lengths, aspect, out, fps=30):
    """One row per cut: outgoing last frame | incoming first frame | the two blended (the lock shows as one subject)."""
    W, H = ASPECTS[aspect]
    th = 300
    tile = (int(round(th * W / H / 2)) * 2, th)
    rows = []
    for k in range(len(chosen) - 1):
        a, b = chosen[k], chosen[k + 1]
        ta = a["t0"] + (round(lengths[k] * fps) - 1) / fps * speeds[k]
        A, B = frame_at(items[k]["video"], ta, a, tile, "tail"), frame_at(items[k + 1]["video"], b["t0"], b, tile, "head")
        mix = Image.blend(A, B, 0.5)
        va, vb = at_cut(a, "tail"), at_cut(b, "head")
        mark(ImageDraw.Draw(A), va, tile)
        mark(ImageDraw.Draw(B), vb, tile)
        dm = ImageDraw.Draw(mix)
        mark(dm, va, tile, (242, 243, 244))
        mark(dm, vb, tile)
        row = Image.new("RGB", (tile[0] * 3 + 24, tile[1]), (12, 12, 13))
        for i, im in enumerate((A, B, mix)):
            row.paste(im, (i * (tile[0] + 12), 0))
        rows.append(row)
    if not rows:
        return
    sheet = Image.new("RGB", (rows[0].width, len(rows) * (tile[1] + 12) - 12), (12, 12, 13))
    for i, r in enumerate(rows):
        sheet.paste(r, (0, i * (tile[1] + 12)))
    sheet.save(out, quality=88)


# ---------------------------------------------------------------- main

def load_items(paths, manifest):
    items = []
    if manifest:
        for it in json.loads(Path(manifest).read_text()):
            base = Path(manifest).parent
            p = Path(it["video"])
            it["video"] = str(p if p.is_absolute() else (base / p))
            items.append(it)
    for p in paths:
        p = Path(p)
        if p.is_dir():
            items += [{"video": str(q)} for q in sorted(p.iterdir()) if q.suffix.lower() in VIDEO_EXTS]
        else:
            items.append({"video": str(p)})
    return items


def plan(items, work, length, keep_order=False, allow_flip=False, aspect="16:9", max_zoom=MAX_ZOOM, keep_all=False, shots=0,
         match_speed=False):
    """Returns (order, chosen windows with keyframed zoom/centre and playback "speed", dropped [(index, why)]).
    With match_speed, each clip's window is picked again at its real source length (shot length x speed), so the
    frames at the cut are the ones that were matched."""
    clips = [analyse_clip(it, work) for it in items]
    dropped = [] if keep_all else [(k, f"no clear moving subject ({c['found']:.0%} of frames)")
                                   for k, c in enumerate(clips) if c["found"] < MIN_SUBJECT]
    keep = [k for k in range(len(items)) if k not in {d[0] for d in dropped}]
    if len(keep) < 2:
        return keep, [], dropped
    cands = [windows(clips[k], length, aspect, flip=allow_flip) for k in keep]
    motion = [float(np.mean(clips[k]["series"][:, ACT])) for k in keep]
    shots = shots or len(keep)
    if keep_order:
        sub = list(range(min(shots, len(keep))))
    else:
        sub = best_path(pair_matrix(cands, max_zoom), motion, shots)
    chosen = reframe(pick_windows(sub, cands, max_zoom), max_zoom)
    if match_speed and len(chosen) > 1:
        speeds = speed_plan(chosen)
        clips_in = [clips[keep[i]] for i in sub]
        again = []
        for c, sp in zip(clips_in, speeds):
            ws = windows(c, length * sp, aspect, flip=allow_flip)
            for w in ws:   # motion as it plays on screen at this speed (a clip shorter than the shot plays slower)
                w["speed"] = w["length"] / length
                for key in ("head", "tail"):
                    w[key] = w[key].copy()
                    w[key][[VX, VY, ACT]] *= w["speed"]
                w["activity"] *= w["speed"]
            again.append(ws)
        chosen = reframe(pick_windows(list(range(len(again))), again, max_zoom), max_zoom)
    for w in chosen:
        w.setdefault("speed", 1.0)
    return [keep[i] for i in sub], chosen, dropped


def main():
    ap = argparse.ArgumentParser(prog="supercut.py motion", description="Motion match cut: movement carries across the cuts.")
    ap.add_argument("clips", nargs="*", help="video files or a folder of them")
    ap.add_argument("--manifest", help='JSON [{"video", "start"?, "end"?, "label"?, "url"?}]')
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--aspect", default="16:9", choices=list(ASPECTS))
    ap.add_argument("--bpm", type=float, default=120.0)
    ap.add_argument("--beats-per-shot", type=float, default=2.0, help="shot length in beats (2 at 120 BPM = 1 s)")
    ap.add_argument("--music", help="music track: the tempo comes from it and it is muxed under the cut")
    ap.add_argument("--keep-order", action="store_true", help="keep the given clip order; only pick in-points")
    ap.add_argument("--allow-flip", action="store_true", help="may mirror a clip so its direction continues (avoid with text or faces)")
    ap.add_argument("--match-speed", action="store_true", help="retime shots (0.6x-1.8x) so speeds carry across cuts")
    ap.add_argument("--shots", type=int, default=16, help="pick the best-matching chain of this many clips (0 = all)")
    ap.add_argument("--max-zoom", type=float, default=MAX_ZOOM, help="most a shot may be zoomed to lock its subject")
    ap.add_argument("--keep-all", action="store_true", help="keep clips without a clear moving subject")
    ap.add_argument("--xml", help="Premiere Pro / DaVinci Resolve timeline path (default: next to --out)")
    a = ap.parse_args()

    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    items = load_items(a.clips, a.manifest)
    if len(items) < 2:
        sys.exit("motion: give at least two clips")
    lengths, bpm = shot_lengths(len(items), a.bpm, a.beats_per_shot, a.music, work)
    order, chosen, dropped = plan(items, work, lengths[0], a.keep_order, a.allow_flip, a.aspect, a.max_zoom, a.keep_all, a.shots,
                                  a.match_speed)
    for k, why in dropped:
        print(f"dropped: {items[k].get('label', Path(items[k]['video']).name)} ({why})", file=sys.stderr)
    if len(chosen) < 2:
        sys.exit("motion: fewer than two clips with a clear moving subject")
    dropped = [{"video": items[k]["video"], "label": items[k].get("label", Path(items[k]["video"]).stem), "why": why} for k, why in dropped]
    items = [items[k] for k in order]
    lengths = lengths[: len(items)]
    speeds = [w["speed"] for w in chosen]

    total, parts = render(items, chosen, speeds, lengths, a.aspect, a.out, a.music, work)
    cuts = []
    for k in range(len(chosen) - 1):
        a_, b_ = chosen[k], chosen[k + 1]
        tail, head = at_cut(a_, "tail"), at_cut(b_, "head")   # window motion is already at playback speed
        cuts.append({"cut": k + 1, "at_s": round(sum(lengths[: k + 1]), 3), **cut_report(tail, head)})
    shots = [{"shot": k + 1, "video": it["video"], "label": it.get("label", Path(it["video"]).stem),
              "in_s": round(w["t0"], 2), "speed": round(sp, 2), "flipped": w["flip"],
              "zoom": [round(w["zoom_head"], 2), round(w["zoom_tail"], 2)],
              "center": [[round(v, 3) for v in w["center_head"]], [round(v, 3) for v in w["center_tail"]]]}
             for k, (it, w, sp) in enumerate(zip(items, chosen, speeds))]
    check = {"out": a.out, "duration_s": round(total, 3), "bpm": round(bpm, 2), "shots": shots, "cuts": cuts,
             "matched": sum(c["verdict"] == "match" for c in cuts), "weak": [c["cut"] for c in cuts if c["verdict"] == "weak"], "dropped": dropped}
    (work / "motion.check.json").write_text(json.dumps(check, indent=2))
    cuts_sheet(items, chosen, speeds, lengths, a.aspect, work / "motion_cuts.jpg")
    src = ["# Sources (Motion Match Cut)", "", f"Shots: {len(shots)} · cuts matched on motion: {check['matched']} of {len(cuts)}", ""]
    for s, it in zip(shots, items):
        src.append(f"{s['shot']}. **{s['label']}** (`{Path(it['video']).name}` @ {s['in_s']:g} s, {s['speed']:g}x"
                   + (", mirrored" if s["flipped"] else "") + (f", zoom {s['zoom'][0]:g}x→{s['zoom'][1]:g}x" if max(s["zoom"]) > 1.001 else "") + ")" + (f" — {it['url']}" if it.get("url") else "")
                   + (f" ({it['license']})" if it.get("license") else ""))
    src += ["", "Made with Supercut (https://refs.video?from=supercut). You are responsible for the rights to what you publish."]
    (work / "sources.md").write_text("\n".join(src) + "\n")

    import mc_xml
    W, H = ASPECTS[a.aspect]
    t, v_items, markers = 0.0, [], []
    for s, p, L in zip(shots, parts, lengths):
        v_items.append({"path": str(p.resolve()), "name": s["label"], "start_s": t, "end_s": t + L, "is_still": False, "src_in_s": 0.0, "duration_s": L})
        markers.append({"time_s": t, "name": s["label"], "comment": f"in {s['in_s']:g} s · {s['speed']:g}x"})
        t += L
    m_items = [{"path": str(Path(a.music).resolve()), "name": Path(a.music).stem, "start_s": 0.0, "end_s": t, "duration_s": t}] if a.music else []
    xml_path = Path(a.xml) if a.xml else Path(a.out).with_suffix(".xml")
    mc_xml.write_fcp7_xml(xml_path, Path(a.out).stem, W, H, 30, v_items, music_items=m_items, markers=markers)
    print(json.dumps({"out": a.out, "shots": len(shots), "cuts": len(cuts), "matched": check["matched"], "weak": check["weak"], "dropped": len(dropped),
                      "check": str(work / "motion.check.json"), "sheet": str(work / "motion_cuts.jpg"), "xml": str(xml_path)}))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["numpy"]
# ///
"""Generated sound for Matchcut: a whoosh into every cut, a soft impact on it, and (without a music file) a minimal
beat bed. Everything is synthesised here with numpy: no samples, nothing downloaded, nothing to license.
"""
import wave

import numpy as np

SR = 44100


def _env(n, a, d):
    t = np.arange(n) / SR
    return np.minimum(t / max(a, 1e-4), 1.0) * np.exp(-t / max(d, 1e-4))


def whoosh(dur=0.32, seed=0):
    """Filtered noise that swells up to its end: it lands on the cut."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    noise = rng.standard_normal(n).astype(np.float64)
    t = np.linspace(0, 1, n)
    cutoff = 400 + 7000 * t ** 2           # the filter opens as it rises
    a = 1 - np.exp(-2 * np.pi * cutoff / SR)
    y = np.zeros(n)
    lp = 0.0
    for i in range(n):
        lp += a[i] * (noise[i] - lp)
        y[i] = lp
    env = t ** 2.2 * (1 - t) ** 0.35
    y = y * env
    return (y / (np.abs(y).max() + 1e-9)).astype(np.float32)


def impact(dur=0.28):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 46 + 90 * np.exp(-t * 38)
    ph = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(ph) * np.exp(-t * 15)
    click = np.random.default_rng(3).standard_normal(n) * np.exp(-t * 260) * 0.35
    return (body + click).astype(np.float32)


def kick(dur=0.26):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 42 + 120 * np.exp(-t * 28)
    ph = 2 * np.pi * np.cumsum(f) / SR
    return (np.sin(ph) * np.exp(-t * 11) + np.random.default_rng(1).standard_normal(n) * np.exp(-t * 400) * 0.2).astype(np.float32)


def hat(dur=0.06, seed=2):
    n = int(dur * SR)
    x = np.random.default_rng(seed).standard_normal(n)
    x = np.diff(x, prepend=0)  # crude high-pass
    return (x * np.exp(-np.arange(n) / SR / 0.012) * 0.5).astype(np.float32)


def pad_note(freq, dur, amp):
    n = int(dur * SR)
    t = np.arange(n) / SR
    y = sum(np.sin(2 * np.pi * freq * m * t + m) / m for m in (1, 2, 3)) * 0.4
    return (y * np.minimum(t / 0.4, 1) * np.minimum((dur - t) / 0.6, 1).clip(0, 1) * amp).astype(np.float32)


def place(buf, clip, at_s, gain=1.0):
    i = int(round(at_s * SR))
    if i < 0:
        clip, i = clip[-i:], 0
    j = min(len(buf), i + len(clip))
    if j > i:
        buf[i:j] += clip[: j - i] * gain


def synth(duration, cut_times, bpm=None, beat_times=None, bed=True, sfx=True, seed=0):
    """Return a mono float32 array. cut_times: seconds where the picture cuts. beat_times: bed beats (else from bpm)."""
    buf = np.zeros(int((duration + 0.5) * SR), dtype=np.float32)
    if sfx:
        # Pre-compute alternating whooshes & impact once instead of running the filter loop per cut
        w_pair = (whoosh(0.30, seed), whoosh(0.30, seed + 1))
        im = impact()
        for k, c in enumerate(cut_times):
            if k == 0:
                place(buf, im, c, 0.55)
                continue
            place(buf, w_pair[k & 1], c - 0.30, 0.55)
            place(buf, im, c, 0.5)
    if bed:
        if beat_times is None:
            period = 60.0 / bpm
            beat_times = [i * period for i in range(int(duration / period) + 2)]
        kk, hh = kick(), hat()
        for i, b in enumerate(beat_times):
            if b > duration:
                break
            place(buf, kk, b, 0.5 if i % 4 else 0.62)
            if len(beat_times) > i + 1:
                place(buf, hh, (b + beat_times[i + 1]) / 2, 0.22)
        # a slow minor pad: A2 C3 E3 under the whole film
        for f, a in ((110.0, 0.05), (130.81, 0.04), (164.81, 0.035)):
            place(buf, pad_note(f, duration + 0.4, a), 0.0, 1.0)
    # soft limiter + fade out
    fade = int(0.35 * SR)
    end = int(duration * SR)
    buf[max(0, end - fade):end] *= np.linspace(1, 0, min(fade, end))
    buf[end:] = 0
    peak = np.abs(buf).max() + 1e-9
    buf = np.tanh(buf / peak * 1.4) / np.tanh(1.4) * 0.82
    return buf[:end]


def write_wav(path, mono):
    pcm = (np.clip(mono, -1, 1) * 32767).astype("<i2")
    stereo = np.repeat(pcm[:, None], 2, axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())


if __name__ == "__main__":
    import sys
    write_wav(sys.argv[1], synth(4.0, [0.0, 0.5, 1.0, 1.5, 2.0], bpm=120))

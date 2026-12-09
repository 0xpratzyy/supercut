"""Shared helpers for the Supercut scripts. Standard library only."""
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANVAS = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
FPS = 30
LUFS_TARGET = -16.0


def die(msg):
    sys.stderr.write(f"supercut: {msg}\n")
    sys.exit(1)


def run(cmd, check=True, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if check and r.returncode != 0:
        sys.stderr.write((r.stdout or "")[-1500:] + (r.stderr or "")[-3000:])
        die(f"command failed: {' '.join(str(c) for c in cmd[:4])} ...")
    return r


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def workdir(path):
    w = Path(path).expanduser().resolve()
    for sub in ("audio", "transcripts", "segments", "clips", "out"):
        (w / sub).mkdir(parents=True, exist_ok=True)
    return w


def ytdlp_base():
    """yt-dlp with the options every call shares: no cookies, no login, no spoofing."""
    exe = shutil.which("yt-dlp")
    if not exe:
        die("yt-dlp is not installed (brew install yt-dlp)")
    return [exe, "--no-update", "--no-warnings", "--ignore-config", "--no-cookies-from-browser"]


def norm_word(w):
    """Lowercase letters and digits only, so 'AGI,' and 'agi' compare equal."""
    w = unicodedata.normalize("NFKD", w).lower()
    return re.sub(r"[^a-z0-9]+", "", w)


def norm_text(t):
    return " ".join(x for x in (norm_word(w) for w in t.split()) if x)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48] or "supercut"


def fmt_ts(sec):
    sec = max(0.0, float(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:06.3f}" if h else f"{int(m)}:{s:06.3f}"


def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
               "-of", "json", path]).stdout
    d = json.loads(out)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    return {"duration": float(d["format"]["duration"]), "width": v and v["width"], "height": v and v["height"],
            "has_audio": any(s["codec_type"] == "audio" for s in d["streams"])}


# ---- transcripts: {"id","duration","words":[{"text","start","end","prob"}],"sentences":[{"i0","i1","start","end","text"}]} ----
TERMINAL = (".", "?", "!", "…")


def build_sentences(words, gap=0.9):
    """Split a word list into sentences at terminal punctuation, or at a long pause after a word with a comma-free end."""
    sents, i0 = [], 0
    for i, w in enumerate(words):
        t = w["text"].rstrip("\"'”’)]")
        last = i == len(words) - 1
        pause = (not last) and words[i + 1]["start"] - w["end"] >= gap
        if t.endswith(TERMINAL) or last or (pause and not t.endswith(",")):
            sents.append({"i0": i0, "i1": i, "start": words[i0]["start"], "end": w["end"],
                          "text": " ".join(x["text"] for x in words[i0:i + 1]).strip()})
            i0 = i + 1
    return sents


def load_transcript(work, vid):
    p = Path(work) / "transcripts" / f"{vid}.json"
    if not p.exists():
        die(f"no transcript for {vid} ({p}); run transcribe first")
    return read_json(p)


# ---- audio helpers ----
def pcm(path, start=None, dur=None, rate=16000):
    """Decode audio to a list of signed 16-bit samples (mono)."""
    import array
    cmd = ["ffmpeg", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
    r = subprocess.run([str(c) for c in cmd], capture_output=True)
    a = array.array("h")
    a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return a


def envelope_db(samples, rate=16000, frame=0.01):
    """Per-10ms RMS in dBFS."""
    import math
    n = int(rate * frame)
    out = []
    for i in range(0, len(samples) - n + 1, n):
        seg = samples[i:i + n]
        ms = sum(x * x for x in seg) / n
        out.append(20 * math.log10(max(math.sqrt(ms), 1.0) / 32768))
    return out


def quiet_point(env, lo, hi, prefer, frame=0.01, weight=25.0):
    """Time in [lo, hi] (seconds) with the lowest energy, pulled toward `prefer` (weight = dB per second of distance)."""
    a, b = max(0, int(lo / frame)), min(len(env) - 1, int(hi / frame))
    if b <= a:
        return (lo + hi) / 2
    best = min(range(a, b + 1), key=lambda k: env[k] + weight * abs(k * frame - prefer))
    return best * frame + frame / 2


def db_at(env, t, frame=0.01, span=0.05):
    a, b = max(0, int((t - span) / frame)), min(len(env), int((t + span) / frame) + 1)
    return max(env[a:b]) if b > a else -90.0


def align_shift(src_words, seg_words):
    """Match two word lists by normalised text; return (median start difference seg-src, match ratio over src)."""
    import difflib
    import statistics
    a = [norm_word(w["text"]) for w in src_words]
    b = [norm_word(w["text"]) for w in seg_words]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    diffs, matched = [], 0
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            diffs.append(seg_words[blk.b + k]["start"] - src_words[blk.a + k]["start"])
            matched += 1
    return (statistics.median(diffs) if diffs else None), (matched / max(1, len(a)))


def measure_lufs(path, start=None, dur=None):
    import re
    cmd = ["ffmpeg", "-hide_banner", "-nostats"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-vn", "-af", "ebur128=peak=true", "-f", "null", "-"]
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else None


def label_for(c):
    """'TED · Apr 2025' from candidate metadata."""
    import datetime
    d = c.get("date") or ""
    try:
        d = datetime.date.fromisoformat(d).strftime("%b %Y")
    except ValueError:
        pass
    return " · ".join(x for x in (c.get("channel"), d) if x)


def noise_floor(env):
    s = sorted(env)
    return s[len(s) // 10] if s else -80.0


def refine_edges(env, ws, we, pe, ns, frame=0.01, pad_in=0.10, pad_out=0.22):
    """Whisper's word times are loose at the ends of a phrase (the last word's end can stretch across the pause).
    Find where the sound really starts and stops near them, then cut in the quietest spot just outside.
    ws/we: first word start / last word end; pe/ns: previous word end / next word start (segment seconds)."""
    thr = max(noise_floor(env) + 9.0, -44.0)
    act = [e > thr for e in env]
    n = len(env)
    k = lambda t: min(n - 1, max(0, int(t / frame)))  # noqa: E731
    def runs(i0, i1, gap=3, minlen=8):
        """Runs of active frames in [i0, i1], merging gaps under 30 ms; runs under 80 ms are tails or clicks, not words."""
        out, cur = [], None
        for i in range(i0, i1 + 1):
            if act[i]:
                if cur and i - cur[1] <= gap + 1:
                    cur[1] = i
                else:
                    cur = [i, i]
                    out.append(cur)
        return [r for r in out if r[1] - r[0] + 1 >= minlen]

    # start: the first real run of sound in [ws-0.35, ws+1.0], limited by the previous word
    lo_lim = max(pe + 0.015, 0.0)
    a0 = k(max(lo_lim, ws - 0.35))
    rs = runs(a0, k(ws + 1.0))
    rs = [r for r in rs if not (r[0] == a0 and r[1] < k(ws))] or rs  # a run touching the window edge was already sounding: it is the previous word's tail
    # the run that holds or starts nearest the whisper start; an earlier short run is the previous word's tail
    start = min(rs, key=lambda r: 0 if r[0] <= k(ws) <= r[1] else abs(r[0] - k(ws)))[0] if rs else k(ws)
    while start > k(lo_lim) and act[start - 1]:  # speech began before the window: walk back to its true onset
        start -= 1
    onset = start * frame
    lo, hi = max(lo_lim, onset - 0.4), onset - 0.02
    t_in = quiet_point(env, lo, hi, onset - pad_in) if lo < hi else max(lo_lim, onset - 0.04)
    # end: the last real run of sound in [we-1.5, we+0.35], limited by the next word
    hi_lim = ns - 0.015
    b1 = k(min(hi_lim, we + 0.35))
    re_ = runs(k(max(0.0, we - 1.5)), b1)
    re_ = [r for r in re_ if not (r[1] == b1 and r[0] > k(we))] or re_  # a run touching the window edge belongs to the next word
    end = min(re_, key=lambda r: 0 if r[0] <= k(we) <= r[1] else abs(r[1] - k(we)))[1] if re_ else k(we)
    while end < k(hi_lim) and act[end + 1]:
        end += 1
    off = (end + 1) * frame
    lo, hi = off + 0.04, min(hi_lim, off + 0.5)
    t_out = quiet_point(env, lo, hi, off + pad_out) if lo < hi else min(hi_lim, off + 0.06)
    return t_in, t_out, onset, off


def clip_words(src_words, shift, t_in, t_cursor, onset=None, offset=None):
    """Caption words for one clip: the source transcript's words, verbatim, retimed onto the timeline.
    Whisper's first word often starts early and its last word ends late; when the measured sound onset/offset
    (segment seconds) are given, the words are clamped to them so no caption starts before anyone speaks."""
    out = []
    for w in src_words:
        s_, e_ = w["start"] + shift, w["end"] + shift
        if onset is not None:
            s_ = max(s_, onset)
            e_ = max(e_, s_ + 0.08)
        if offset is not None:
            e_ = min(e_, max(offset, s_ + 0.08))
        out.append({"text": w["text"], "startMs": round((s_ - t_in + t_cursor) * 1000), "endMs": round((e_ - t_in + t_cursor) * 1000), "prob": w["prob"]})
    return out


def find_subtle():
    for p in (os.environ.get("SUBTLE_DIR"), ROOT.parent / "subtle", Path.home() / ".claude/skills/subtle", Path.home() / ".agents/skills/subtle"):
        if p and (Path(p) / "scripts" / "subtle.py").exists():
            return Path(p)
    return None


def face_center_x(video, times):
    """(median horizontal centre, smallest width, most faces in a frame): centre and width are 0-1, of the largest face over
    `times` (seconds), using Subtle's Apple Vision tool. None if unavailable."""
    import statistics
    sub = find_subtle()
    tool = sub / "scripts" / "vision-subject" / ".build" / "vision-subject" if sub else None
    if sys.platform != "darwin" or not tool or not tool.exists():
        return None
    r = subprocess.run([str(tool), "sample", str(video), "--times", ",".join(f"{t:.3f}" for t in times), "--bands", "4"], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    xs, ws, nf = [], [], 0
    for f in json.loads(r.stdout).get("frames", []):
        if f.get("faces"):
            x, y, w, h = max(f["faces"], key=lambda b: b[2] * b[3])
            xs.append(x + w / 2)
            ws.append(w)
            nf = max(nf, len(f["faces"]))
    return (statistics.median(xs), min(ws), nf) if xs else None

#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["mlx-whisper>=0.4; sys_platform == 'darwin' and platform_machine == 'arm64'", "faster-whisper>=1.1; sys_platform != 'darwin' or platform_machine != 'arm64'"]
# ///
"""Word-timed transcription, local. Apple Silicon: mlx-whisper. Elsewhere: faster-whisper.

    uv run scripts/transcribe.py AUDIO --out W/transcripts/ID.json [--vocab "Sam Altman, OpenAI"] [--model large-v3-turbo] [--lang en]

Output: {"id","duration","model","words":[{text,start,end,prob}],"sentences":[{i0,i1,start,end,text}]} (seconds).
"""
import argparse
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import build_sentences, write_json, probe

MLX = {"large-v3-turbo": "mlx-community/whisper-large-v3-turbo", "small": "mlx-community/whisper-small-mlx", "base": "mlx-community/whisper-base-mlx"}


def transcribe(audio, model="large-v3-turbo", lang="en", vocab=""):
    tmp = tempfile.mkdtemp(prefix="supercut-wav-")
    wav = os.path.join(tmp, "a.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(audio), "-ac", "1", "-ar", "16000", wav], check=True)
    words = []
    if sys.platform == "darwin" and platform.machine() == "arm64":
        import mlx_whisper
        r = mlx_whisper.transcribe(wav, path_or_hf_repo=MLX.get(model, model), word_timestamps=True, language=lang,
                                   initial_prompt=(vocab or None), condition_on_previous_text=False, verbose=None)
        for seg in r["segments"]:
            for w in seg.get("words", []):
                words.append({"text": w["word"].strip(), "start": float(w["start"]), "end": float(w["end"]), "prob": round(float(w.get("probability", 0.9)), 3)})
    else:
        from faster_whisper import WhisperModel
        m = WhisperModel(model, compute_type="int8")
        segs, _ = m.transcribe(wav, language=lang, word_timestamps=True, initial_prompt=(vocab or None), condition_on_previous_text=False)
        for seg in segs:
            for w in seg.words:
                words.append({"text": w.word.strip(), "start": float(w.start), "end": float(w.end), "prob": round(float(w.probability), 3)})
    words = [w for w in words if w["text"]]
    for i in range(len(words) - 1):  # whisper sometimes overlaps neighbours by a few ms
        if words[i]["end"] > words[i + 1]["start"]:
            words[i]["end"] = words[i + 1]["start"]
    return words


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--vocab", default="")
    a = ap.parse_args()
    if Path(a.out).exists():
        print("cached", a.out)
        return
    words = transcribe(a.audio, a.model, a.lang, a.vocab)
    latin = sum(1 for w in words if all(ord(ch) < 0x250 for ch in w["text"]))
    if a.lang == "en" and words and latin / len(words) < 0.9:
        sys.exit(f"transcribe: {Path(a.audio).name} is not English speech (a dubbed audio track?). Re-download the original track or pass --lang")
    write_json(a.out, {"id": Path(a.out).stem, "duration": probe(a.audio)["duration"], "model": a.model,
                       "words": words, "sentences": build_sentences(words)})
    print(f"wrote {a.out}: {len(words)} words")


if __name__ == "__main__":
    main()

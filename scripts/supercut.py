#!/usr/bin/env python3
"""Supercut unified CLI: one entry point for every editor workflow.

  supercut.py doctor [--mode all|video|text]
  supercut.py pages  <find|capture|pick|image|check|render|make> ...
  supercut.py images [find|make-sign|<images...>] --work W [--out out.mp4] [--anchor auto|face|text|saliency|box|center] [--word WORD] ...
  supercut.py clips  <search|fetch-audio|transcribe|find-moments|fetch-segments|assemble|check|render|export-timeline|sources> ...
  supercut.py motion <clips...> --work W --out out.mp4 [--music song.mp3] [--match-speed] [--allow-flip]
  supercut.py mix    <mix.json> --work W --out out.mp4 [--music bed.mp3]
"""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

CLIP_CMDS = {
    "search": "search.py",
    "fetch-audio": "fetch-audio.py",
    "transcribe": "transcribe.py",
    "find-moments": "find-moments.py",
    "fetch-segments": "fetch-segments.py",
    "assemble": "assemble.py",
    "check": "check.py",
    "render": "render.py",
    "export-timeline": "export-timeline.py",
    "sources": "sources.py",
}

UV_SCRIPTS = {"matchcut.py", "mc_visual.py", "mc_motion.py", "mc_mix.py", "transcribe.py", "export-timeline.py"}


def exec_script(script_name, rest):
    path = HERE / script_name
    uv = shutil.which("uv")
    if script_name in UV_SCRIPTS and uv:
        cmd = [uv, "run", str(path), *rest]
    elif script_name.endswith(".sh"):
        cmd = ["bash", str(path), *rest]
    else:
        cmd = [sys.executable, str(path), *rest]
    raise SystemExit(subprocess.call(cmd))


def usage():
    print(__doc__.strip())
    raise SystemExit(2)


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        usage()
    mode, rest = args[0], args[1:]
    if mode == "doctor":
        exec_script("doctor.sh", rest)
    elif mode == "pages":
        exec_script("matchcut.py", rest)
    elif mode == "images":
        exec_script("mc_visual.py", rest)
    elif mode == "motion":
        exec_script("mc_motion.py", rest)
    elif mode == "mix":
        exec_script("mc_mix.py", rest)
    elif mode == "clips":
        if not rest or rest[0] not in CLIP_CMDS:
            print("clips subcommands:", ", ".join(sorted(CLIP_CMDS)), file=sys.stderr)
            raise SystemExit(2)
        exec_script(CLIP_CMDS[rest[0]], rest[1:])
    else:
        print(f"unknown mode: {mode}", file=sys.stderr)
        usage()


if __name__ == "__main__":
    main()

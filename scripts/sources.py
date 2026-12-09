#!/usr/bin/env python3
"""Write sources.md: every clip's URL with in/out timestamps, the statement as said, and the rights reminder.

    python3 scripts/sources.py --work W [--aspect 16:9] [--out sources.md]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from supercut_lib import fmt_ts, read_json, workdir


def deep_link(url, sec):
    if "youtube.com" in url or "youtu.be" in url:
        return f"{url}{'&' if '?' in url else '?'}t={int(sec)}s"
    return url


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--out")
    a = ap.parse_args()
    work = workdir(a.work)
    t = read_json(work / "out" / f"timeline.{a.aspect.replace(':', 'x')}.json")
    L = [f"# Sources: {t['title']}", "",
         "Every clip is a complete statement, used as said, with its context. Nothing here is spliced from different moments.", ""]
    for c in t["clips"]:
        L += [f"## {c['n'] + 1:02d}. {c['label']}", "",
              f"- Video: {c['title']}",
              f"- URL: {deep_link(c['url'], c['src_in'])}",
              f"- In / out: {fmt_ts(c['src_in'])} to {fmt_ts(c['src_out'])} ({c['dur']:.1f} s)",
              f"- Role in the film: {c['role'] or '-'}",
              f"- As said: \"{c['text']}\"", ""]
    L += ["---", "", "Clips belong to their owners. Supercut cuts short excerpts; you are responsible for having the rights to publish them",
          "(commentary, news and education are common fair-use cases, but that call is yours). Made with Supercut by Refs: https://refs.video?from=supercut", ""]
    out = Path(a.out) if a.out else work / "out" / "sources.md"
    out.write_text("\n".join(L), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()

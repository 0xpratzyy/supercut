#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Scripted page finder: the fallback for when Claude's own web search is not available.

Free methods, no key, no login, nothing scraped from a search engine:
  1. public RSS and Atom feeds of news sites (feeds.txt): headlines that contain the word, linked to the article page;
  2. the Hacker News search API (hn.algolia.com, no key): story titles with the word, linked to the article page;
  3. the Wikipedia search API: an article whose title is the word.
  4. your own list: --candidates file.json  ({"film": ["https://..."]}) or a text file with "word<space>url" lines.

It prints candidates as JSON: {"film": [{"url", "title", "host", "via"}, ...]}, at most one per site, headlines first.

    uv run scripts/mc_search.py "Every launch film taken apart" --per-word 5 --out candidates.json
"""
import argparse
import concurrent.futures as cf
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

UA = "supercut/0.1 (open-source skill; reads public RSS feeds)"
HERE = Path(__file__).resolve().parent
CACHE = Path.home() / ".cache" / "supercut" / "feeds.json"
CACHE_TTL = 3600


def get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def host_of(url):
    h = urllib.parse.urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def parse_feed(raw):
    items = []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return items
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        title = link = None
        for ch in it:
            t = ch.tag.split("}")[-1]
            if t == "title":
                title = (ch.text or "").strip()
            elif t == "link":
                link = (ch.attrib.get("href") or ch.text or "").strip() if (ch.attrib.get("href") or ch.text) else link
        if title and link and link.startswith("http"):
            items.append({"title": re.sub(r"\s+", " ", title), "url": link})
    return items


def load_feeds(feeds_file, refresh=False):
    if CACHE.exists() and not refresh and time.time() - CACHE.stat().st_mtime < CACHE_TTL:
        try:
            return json.loads(CACHE.read_text())
        except Exception:
            pass
    urls = [l.strip() for l in Path(feeds_file).read_text().splitlines() if l.strip() and not l.startswith("#")]
    out = []

    def one(u):
        try:
            return [dict(i, feed=u) for i in parse_feed(get(u))]
        except Exception:
            return []
    with cf.ThreadPoolExecutor(12) as ex:
        for res in ex.map(one, urls):
            out.extend(res)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(out))
    return out


def has_word(text, word):
    return re.search(r"(?<![\w])" + re.escape(word) + r"(?![\w])", text, re.I) is not None


def hn(word, n=40):
    try:
        q = urllib.parse.urlencode({"query": word, "tags": "story", "hitsPerPage": n})
        data = json.loads(get("https://hn.algolia.com/api/v1/search?" + q))
        return [{"title": h["title"], "url": h["url"]} for h in data.get("hits", []) if h.get("url") and h.get("title")]
    except Exception:
        return []


def wikipedia(word):
    try:
        q = urllib.parse.urlencode({"action": "opensearch", "search": word, "limit": 5, "format": "json"})
        d = json.loads(get("https://en.wikipedia.org/w/api.php?" + q))
        return [{"title": t, "url": u} for t, u in zip(d[1], d[3]) if t.lower() == word.lower()]
    except Exception:
        return []


def read_candidates_file(path):
    p = Path(path)
    txt = p.read_text()
    if p.suffix == ".json":
        d = json.loads(txt)
        return {w.lower(): [{"url": u, "title": "", "host": host_of(u), "via": "file"} if isinstance(u, str) else u for u in us]
                for w, us in d.items()}
    out = {}
    for line in txt.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        w, _, u = line.partition(" ")
        out.setdefault(w.lower(), []).append({"url": u.strip(), "title": "", "host": host_of(u.strip()), "via": "file"})
    return out


def find(words, per_word=5, feeds_file=None, refresh=False, avoid=()):
    feeds = load_feeds(feeds_file or HERE.parent / "feeds.txt", refresh)
    used_hosts_global = {}
    result = {}
    for w in words:
        pool = []
        for it in feeds:
            if has_word(it["title"], w):
                pool.append({"url": it["url"], "title": it["title"], "host": host_of(it["url"]), "via": "rss"})
        pool += [dict(x, host=host_of(x["url"]), via="hn") for x in hn(w) if has_word(x["title"], w)]
        pool += [dict(x, host=host_of(x["url"]), via="wikipedia") for x in wikipedia(w)]
        # one per host; prefer hosts not used for earlier words (variety across the whole film), shorter headlines first
        pool.sort(key=lambda c: (used_hosts_global.get(c["host"], 0), c["via"] == "hn", len(c["title"])))
        seen, picked = set(), []
        for c in pool:
            if c["host"] in seen or c["url"] in avoid or c["host"] in avoid:
                continue
            seen.add(c["host"])
            picked.append(c)
            if len(picked) >= per_word:
                break
        for c in picked:
            used_hosts_global[c["host"]] = used_hosts_global.get(c["host"], 0) + 1
        result[w] = picked
    return result


def main():
    ap = argparse.ArgumentParser(description="Find candidate pages per word with free methods (RSS, HN API, Wikipedia).")
    ap.add_argument("sentence")
    ap.add_argument("--per-word", type=int, default=5)
    ap.add_argument("--feeds", help="feeds file (default: feeds.txt next to scripts/)")
    ap.add_argument("--candidates", help="merge your own list: .json {word: [urls]} or text 'word url' lines")
    ap.add_argument("--refresh", action="store_true", help="ignore the 1 hour feed cache")
    ap.add_argument("--out", help="write JSON here")
    a = ap.parse_args()
    words = [w for w in re.findall(r"[\w'’-]+", a.sentence)]
    res = find([w.lower() for w in words], a.per_word, a.feeds, a.refresh)
    if a.candidates:
        mine = read_candidates_file(a.candidates)
        for w, lst in mine.items():
            res[w] = lst + [c for c in res.get(w, []) if c["url"] not in {x["url"] for x in lst}]
    txt = json.dumps(res, indent=1, ensure_ascii=False)
    if a.out:
        Path(a.out).write_text(txt)
    print(txt)
    missing = [w for w, l in res.items() if not l]
    if missing:
        print("no candidates for: " + ", ".join(missing), file=sys.stderr)


if __name__ == "__main__":
    main()

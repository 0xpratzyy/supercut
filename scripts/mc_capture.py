#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["playwright", "pillow", "numpy"]
# ///
"""Capture: open a real web page, find one word in it, and screenshot the page so the word sits at a known place.

Free and local: headless Chromium through Playwright. No login, no key, no captcha bypass, no user-agent change.
Cookie banners are hidden with CSS (never clicked). Pages that block automation are skipped, not worked around.

How the word is found. The DOM tells us where the word is (a TreeWalker over the text nodes, whole word, case
insensitive, headline elements first). The DOM box is only a hint: the exact ink is measured from pixels. The word is
wrapped in a span and the page is drawn again with everything else hidden (black word on white), and once more with a
probe letter "H" next to it. From those two masks we get the true ink box of the word, its baseline and the cap height
of that very font, so the alignment never depends on font metrics we would have to guess.

The page is then re-drawn at the scale that makes the cap height equal to the target, so the word is crisp vector
text, never an upscaled bitmap.

Outputs next to --out:  <out>.jpg       the window (frame-sized plus a margin)
                        <out>.json      the measurements (ink box, baseline, cap height, url, title, font)
                        <out>.mask.png  the ink mask of the word, same pixels as the jpg
                        <out>.probe.png the same with the probe letter H beside it (cap height and baseline)
"""
import argparse
import base64
import glob
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.robotparser
from pathlib import Path

import numpy as np
from PIL import Image

JS_FIND = r"""
(word) => {
  const esc = word.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+');
  const re = new RegExp('(?<![\\p{L}\\p{N}_])' + esc + '(?![\\p{L}\\p{N}_])', 'giu');
  const skip = new Set(['SCRIPT','STYLE','NOSCRIPT','TEXTAREA','TITLE','OPTION','SELECT','SVG','HEAD','TEMPLATE']);
  window.__mcR = [];
  const out = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const sx = window.scrollX, sy = window.scrollY;
  let n;
  while ((n = w.nextNode())) {
    const el = n.parentElement;
    if (!el || skip.has(el.tagName.toUpperCase())) continue;
    const txt = n.nodeValue;
    if (!txt || txt.length > 4000) continue;
    re.lastIndex = 0;
    let m;
    while ((m = re.exec(txt))) {
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) < 0.5) continue;
      const r = document.createRange();
      r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
      const rs = r.getClientRects();
      if (rs.length !== 1) continue;
      const b = rs[0];
      if (b.width < 6 || b.height < 6) continue;
      const fs = parseFloat(cs.fontSize);
      if (!(fs >= 8)) continue;
      const head = el.closest('h1,h2,h3,h4');
      const cls = ((el.className && el.className.toString) ? el.className.toString() : '') + ' ' +
        ((el.parentElement && el.parentElement.className && el.parentElement.className.toString) ? el.parentElement.className.toString() : '');
      let score = fs;
      if (head) score *= (head.tagName === 'H1' ? 1.7 : head.tagName === 'H2' ? 1.5 : 1.3);
      if (/headline|title|hed\b|story|card__/i.test(cls) || el.closest('[itemprop=headline]')) score *= 1.25;
      if (el.closest('nav,footer,[class*=cookie i],[class*=consent i],[role=navigation],[class*=menu i]')) score *= 0.3;
      if (+cs.fontWeight >= 600) score *= 1.08;
      if (b.top + sy > 6000) score *= 0.5;
      if (b.top + sy < 0 || b.left + sx < 0) continue;
      window.__mcR.push(r);
      out.push({i: window.__mcR.length - 1, score, fs, tag: el.tagName, head: head ? head.tagName : null,
                ctx: txt.slice(Math.max(0, m.index - 40), m.index + m[0].length + 40).replace(/\s+/g, ' '),
                x: b.left + sx, y: b.top + sy, w: b.width, h: b.height,
                family: cs.fontFamily.split(',')[0].replace(/["']/g, '').trim(), weight: cs.fontWeight});
    }
  }
  out.sort((a, b) => b.score - a.score);
  return out.slice(0, 8);
}
"""

JS_WRAP = r"""
(i) => {
  const r = window.__mcR[i];
  const span = document.createElement('span');
  span.setAttribute('data-mc', 'w');
  r.surroundContents(span);
  span.scrollIntoView({block: 'center', inline: 'center'});
  return true;
}
"""

JS_GEOM = r"""
() => {
  const s = document.querySelector('[data-mc=w]');
  const b = s.getBoundingClientRect();
  const cx = b.left + b.width / 2, cy = b.top + b.height / 2;
  const hit = document.elementFromPoint(Math.min(Math.max(cx, 1), innerWidth - 1), Math.min(Math.max(cy, 1), innerHeight - 1));
  let covered = null;
  if (hit && !(s.contains(hit) || hit.contains(s))) {
    let e = hit;
    while (e && e !== document.body) {
      const p = getComputedStyle(e).position;
      if (p === 'fixed' || p === 'sticky') { covered = e; break; }
      e = e.parentElement;
    }
    if (covered) { covered.setAttribute('data-mc-hide', '1'); covered = true; }
    else covered = 'other';
  }
  const de = document.documentElement;
  const bg = (() => {
    for (const el of [document.body, de]) {
      const c = getComputedStyle(el).backgroundColor;
      const m = c.match(/rgba?\(([^)]+)\)/);
      if (m) { const p = m[1].split(',').map(Number); if (p.length < 4 || p[3] > 0.5) return p.slice(0, 3); }
    }
    return [255, 255, 255];
  })();
  return {x: b.left + scrollX, y: b.top + scrollY, w: b.width, h: b.height,
          docW: Math.max(de.scrollWidth, document.body.scrollWidth), docH: Math.max(de.scrollHeight, document.body.scrollHeight),
          covered, bg, vw: innerWidth, vh: innerHeight};
}
"""

JS_PROBE = r"""
(on) => {
  document.querySelectorAll('[data-mc=p]').forEach(e => e.remove());
  if (!on) return true;
  const s = document.querySelector('[data-mc=w]');
  const p = document.createElement('span');
  p.setAttribute('data-mc', 'p');
  p.textContent = 'H';
  p.style.cssText = 'display:inline-block;width:0;overflow:visible;white-space:nowrap;text-transform:none;letter-spacing:0;';
  s.after(p);
  return true;
}
"""

COOKIE_CSS = """
#onetrust-consent-sdk,#onetrust-banner-sdk,.onetrust-pc-dark-filter,#CybotCookiebotDialog,#CybotCookiebotDialogBodyUnderlay,
#didomi-host,.didomi-popup-backdrop,.fc-consent-root,.fc-dialog-overlay,.qc-cmp2-container,#qc-cmp2-container,
.truste_overlay,.truste_box_overlay,#truste-consent-track,#usercentrics-root,#usercentrics-cmp-ui,.cmp-container,
.osano-cm-window,.cc-window,.cc-banner,#cookie-law-info-bar,#cookieNotice,#cookie-banner,#cookie-notice,#cookiebanner,
#gdpr-cookie-message,.gdpr-banner,[id^=sp_message_container],iframe[id^=sp_message_iframe],
[class*="cookie-banner" i],[class*="cookie-consent" i],[class*="cookie-notice" i],[class*="cookiebanner" i],
[class*="consent-banner" i],[class*="consent-modal" i],[id*="cookie-banner" i],[id*="consent-banner" i],
[aria-label*="cookie" i][role=dialog],[aria-label*="consent" i][role=dialog],[aria-label*="privacy" i][role=dialog],
.js-consent-banner,.sp_veil,#gdpr-consent,.consent-overlay,.privacy-prompt,[data-testid*="cookie" i],
[class*="newsletter-popup" i],[class*="modal-backdrop" i],[data-mc-hide]
{display:none!important;visibility:hidden!important;}
html,body{overflow:visible!important;}
"""

JS_OVERLAYS = r"""
() => {
  const vw = innerWidth, vh = innerHeight; let n = 0;
  for (const e of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(e);
    if (cs.position !== 'fixed') continue;
    const r = e.getBoundingClientRect();
    const t = (e.innerText || '').toLowerCase();
    const words = /cookie|consent|privacy|gdpr|accept all|subscribe|sign up|newsletter|we use|log in|sign in/;
    if (r.width * r.height < 0.12 * vw * vh && r.height < 220 && !words.test(t)) continue;
    if (r.width >= vw * 0.5 || r.height >= vh * 0.25) {
      if (r.width * r.height > 0.35 * vw * vh || words.test(t)) { e.setAttribute('data-mc-hide', '1'); n++; }
    }
  }
  return n;
}
"""

MASK_CSS = """
html,body{background:#fff!important;background-image:none!important;}
body *:not([data-mc]){visibility:hidden!important;background:transparent!important;background-image:none!important;
 box-shadow:none!important;border-color:transparent!important;text-shadow:none!important;outline:none!important;
 opacity:1!important;filter:none!important;mix-blend-mode:normal!important;backdrop-filter:none!important;}
body *::before,body *::after{content:none!important;background:none!important;box-shadow:none!important;border:0!important;}
[data-mc]{visibility:visible!important;color:#000!important;-webkit-text-fill-color:#000!important;
 text-shadow:none!important;background:none!important;background-image:none!important;-webkit-text-stroke:0!important;
 opacity:1!important;filter:none!important;mix-blend-mode:normal!important;text-decoration:none!important;
 -webkit-background-clip:border-box!important;}
"""

BLOCK_PHRASES = re.compile(
    r"verify (that )?you are (a )?human|captcha|access denied|just a moment|unusual traffic|are you a robot|"
    r"enable javascript and cookies|attention required|request blocked|bot detection|pardon our interruption|"
    r"you have been blocked", re.I)


def cached_chromium():
    home = os.path.expanduser("~")
    pats = [
        f"{home}/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell",
        f"{home}/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-x64/chrome-headless-shell",
        f"{home}/.cache/ms-playwright/chromium_headless_shell-*/chrome-linux/headless_shell",
        f"{home}/.cache/ms-playwright/chromium-*/chrome-linux/chrome",
        f"{home}/AppData/Local/ms-playwright/chromium-*/chrome-win/chrome.exe",
    ]
    for p in pats:
        hits = sorted(glob.glob(p))
        if hits:
            return hits[-1]
    return None


def launch(pw):
    env = os.environ.get("SUPERCUT_CHROMIUM") or os.environ.get("MATCHCUT_CHROMIUM")
    if env and os.path.exists(env):
        return pw.chromium.launch(executable_path=env, headless=True)
    try:
        return pw.chromium.launch(headless=True)
    except Exception as first:
        exe = cached_chromium()
        if exe:
            return pw.chromium.launch(executable_path=exe, headless=True)
        raise RuntimeError(
            "No Chromium for Playwright. Run: uv run --with playwright python -m playwright install chromium-headless-shell\n"
            f"({first})")


_robots = {}


def robots_allows(url, timeout=4):
    """True unless robots.txt disallows this path for every bot (User-agent: *). Unreachable robots.txt = allowed."""
    try:
        import urllib.request
        u = urllib.parse.urlparse(url)
        origin = f"{u.scheme}://{u.netloc}"
        if origin not in _robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(origin + "/robots.txt", headers={"User-Agent": "supercut"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except Exception:
                rp = None
            _robots[origin] = rp
        rp = _robots[origin]
        return True if rp is None else rp.can_fetch("*", url)
    except Exception:
        return True


def png_to_gray(b):
    return np.asarray(Image.open(io.BytesIO(b)).convert("L"), dtype=np.uint8)


def ink_bbox(gray, thr=170, min_px=6):
    m = gray < thr
    if m.sum() < min_px:
        return None
    ys = np.where(m.any(axis=1))[0]
    xs = np.where(m.any(axis=0))[0]
    return int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1


def sub_ink_bbox(gray, thr=170):
    """Ink box (x0, y0, x1, y1) with sub-pixel edges from anti-aliasing coverage."""
    bb = ink_bbox(gray, thr)
    if not bb:
        return None
    x0, y0, x1, y1 = bb
    cov = 1.0 - gray.astype(np.float32) / 255.0
    rows = cov.max(axis=1)
    cols = cov.max(axis=0)

    def lo(a, i):
        return i + (1.0 - float(a[i])) if a[i] < 0.999 else float(i)

    def hi(a, i):
        return (i + float(a[i])) if a[i] < 0.999 else float(i + 1)
    return lo(cols, x0), lo(rows, y0), hi(cols, x1 - 1), hi(rows, y1 - 1)


class Capture:
    def __init__(self, pw, viewport=(1280, 900), timeout=25000):
        self.browser = launch(pw)
        self.viewport = viewport
        self.timeout = timeout

    def close(self):
        self.browser.close()

    @staticmethod
    def shot(cdp, x, y, w, h, scale, fmt="png"):
        p = {"format": fmt, "clip": {"x": float(x), "y": float(y), "width": float(w), "height": float(h), "scale": float(scale)},
             "captureBeyondViewport": True, "fromSurface": True}
        return base64.b64decode(cdp.send("Page.captureScreenshot", p)["data"])

    def capture(self, url, word, out, canvas=(1080, 1920), cap_target=190, margin=0.08, max_scale=14.0, pick=0):
        """Capture one page. Returns a dict; ok False means skipped, with the reason in 'why'."""
        res = {"url": url, "word": word, "ok": False}
        if not robots_allows(url):
            res["why"] = "robots.txt disallows this path"
            return res
        ctx = self.browser.new_context(viewport={"width": self.viewport[0], "height": self.viewport[1]},
                                       device_scale_factor=1, locale="en-US", service_workers="block")
        page = ctx.new_page()
        try:
            page.route("**/*", lambda route: route.abort() if route.request.resource_type in ("media", "websocket") else route.continue_())
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=self.timeout)
            except Exception as e:
                res["why"] = f"load failed: {str(e).splitlines()[0][:120]}"
                return res
            if resp is None or resp.status in (401, 402, 403, 407, 429, 451) or resp.status >= 500:
                res["why"] = f"blocked or error (HTTP {resp.status if resp else '?'})"
                return res
            try:
                page.wait_for_load_state("networkidle", timeout=7000)
            except Exception:
                pass
            page.wait_for_timeout(500)
            try:
                page.evaluate("document.fonts && document.fonts.ready")
            except Exception:
                pass
            res["final_url"] = page.url
            res["title"] = (page.title() or "")[:140]
            body_text = page.evaluate("(document.body && document.body.innerText || '').slice(0, 1500)")
            if BLOCK_PHRASES.search(res["title"] + " " + body_text[:600]) and len(body_text) < 900:
                res["why"] = "block page or captcha: skipped"
                return res
            try:
                import mc_safety
                heads = page.evaluate("Array.from(document.querySelectorAll('h1,h2,h3')).slice(0,12).map(e=>e.innerText).join(' | ')")
                txt = page.evaluate("(document.body && document.body.innerText || '').slice(0, 2500)")
                res["sensitive"] = mc_safety.flags(res["title"] + " " + heads + " " + txt)
            except Exception:
                res["sensitive"] = []
            page.add_style_tag(content=COOKIE_CSS)
            page.evaluate(JS_OVERLAYS)
            page.wait_for_timeout(150)
            cands = page.evaluate(JS_FIND, word)
            if not cands:
                res["why"] = f"word '{word}' not found as a visible whole word"
                return res
            res["candidates"] = len(cands)
            c = cands[min(pick, len(cands) - 1)]
            res["dom"] = {k: c[k] for k in ("tag", "head", "fs", "ctx", "family", "weight", "score")}
            page.evaluate(JS_WRAP, c["i"])
            page.wait_for_timeout(350)
            geom = None
            for _ in range(3):
                geom = page.evaluate(JS_GEOM)
                if geom["covered"] is True:
                    page.add_style_tag(content="[data-mc-hide]{display:none!important}")
                    page.wait_for_timeout(120)
                    continue
                break
            if geom["covered"] == "other":
                res["why"] = "word is covered by something that is not a banner"
                return res
            if geom["covered"] is True:
                res["why"] = "word stays covered by a fixed element"
                return res
            cdp = ctx.new_cdp_session(page)
            W, H = canvas
            bg = geom["bg"]
            res["bg"] = bg

            def mask(scale, region, probe):
                page.evaluate(JS_PROBE, bool(probe))
                st = page.add_style_tag(content=MASK_CSS)
                page.wait_for_timeout(60)
                b = self.shot(cdp, *region, scale, "png")
                page.evaluate("(el) => el.remove()", st)
                page.evaluate(JS_PROBE, False)
                return png_to_gray(b)

            def around():
                px = max(geom["w"] * 1.2, 40)
                py = max(geom["h"] * 1.2, 40)
                x0, y0 = max(0.0, geom["x"] - px), max(0.0, geom["y"] - py)
                x1 = min(geom["docW"] + 1.0, geom["x"] + geom["w"] + px)
                y1 = min(geom["docH"] + 1.0, geom["y"] + geom["h"] + py)
                return (x0, y0, x1 - x0, y1 - y0)

            def split(gp, gw):
                bw = sub_ink_bbox(gw)
                diff = np.minimum(gp.astype(np.int16) - gw.astype(np.int16), 0)
                bpr = sub_ink_bbox((255 + diff).astype(np.uint8))
                return bw, bpr

            s = max(0.5, min(max_scale, cap_target / (0.7 * max(c["fs"], 6))))
            reg = around()
            for _ in range(3):
                gp = mask(s, reg, True)
                gw = mask(s, reg, False)
                bw, bpr = split(gp, gw)
                if not bw:
                    res["why"] = "could not isolate the word ink (gradient text or clipped)"
                    return res
                if not bpr or (bpr[3] - bpr[1]) < 3:
                    res["why"] = "probe letter did not render"
                    return res
                s_new = max(0.4, min(max_scale, s * cap_target / (bpr[3] - bpr[1])))
                done = abs(s_new - s) / s < 0.01
                s = s_new
                if done:
                    break
            res["scale"] = round(s, 4)
            res["scale_clamped"] = bool(s >= max_scale - 1e-6)

            # re-measure at the final scale on the same region so numbers match what we save
            gp = mask(s, reg, True)
            gw = mask(s, reg, False)
            bw, bpr = split(gp, gw)
            if not bw or not bpr:
                res["why"] = "ink lost at final scale"
                return res
            ww, hh = int(round(W * (1 + 2 * margin))), int(round(H * (1 + 2 * margin)))
            gx = reg[0] + (bw[0] + bw[2]) / 2 / s
            cap_css = (bpr[3] - bpr[1]) / s
            gy = reg[1] + bpr[3] / s - cap_css / 2
            win_x, win_y = gx - ww / 2 / s, gy - hh / 2 / s
            win_w, win_h = ww / s, hh / s
            cx0, cy0 = max(0.0, win_x), max(0.0, win_y)
            cx1, cy1 = min(geom["docW"] + 1.0, win_x + win_w), min(geom["docH"] + 1.0, win_y + win_h)
            if cx1 - cx0 < 4 or cy1 - cy0 < 4:
                res["why"] = "word is outside the capturable page"
                return res
            sub = (cx0, cy0, cx1 - cx0, cy1 - cy0)
            img = Image.open(io.BytesIO(self.shot(cdp, *sub, s, "png"))).convert("RGB")
            pm_w = mask(s, sub, False)
            pm_p = mask(s, sub, True)
            ox, oy = int(round((cx0 - win_x) * s)), int(round((cy0 - win_y) * s))
            canvas_img = Image.new("RGB", (ww, hh), tuple(int(v) for v in bg))
            canvas_img.paste(img, (ox, oy))
            mw = Image.new("L", (ww, hh), 255)
            mw.paste(Image.fromarray(pm_w), (ox, oy))
            mp = Image.new("L", (ww, hh), 255)
            mp.paste(Image.fromarray(pm_p), (ox, oy))
            bw2, bpr2 = split(np.asarray(mp, dtype=np.uint8), np.asarray(mw, dtype=np.uint8))
            if not bw2 or not bpr2:
                res["why"] = "ink lost in the saved window"
                return res
            cap_h = bpr2[3] - bpr2[1]
            baseline = bpr2[3]
            if abs(baseline - bw2[3]) > 0.55 * cap_h or not (bw2[1] - 0.5 * cap_h < bpr2[1] < bw2[3]):
                res["why"] = "probe landed on another line (wrapped); skipped"
                return res
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            canvas_img.save(str(out) + ".jpg", quality=93, subsampling=0)
            mw.save(str(out) + ".mask.png", optimize=True)
            mp.save(str(out) + ".probe.png", optimize=True)
            res.update({
                "ok": True, "image": str(out) + ".jpg", "mask": str(out) + ".mask.png", "probe": str(out) + ".probe.png",
                "size": [ww, hh], "canvas": [W, H], "margin": margin,
                "ink": [round(v, 2) for v in bw2],
                "baseline": round(baseline, 2), "cap_h": round(cap_h, 2),
                "viewport": list(self.viewport), "method": "dom+mask",
            })
            Path(str(out) + ".json").write_text(json.dumps(res, indent=1))
            return res
        except Exception as e:
            res["why"] = f"error: {type(e).__name__}: {str(e).splitlines()[0][:140]}"
            return res
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser(description="Capture one page with one word measured.")
    ap.add_argument("--url", required=True)
    ap.add_argument("--word", required=True)
    ap.add_argument("--out", required=True, help="output prefix, e.g. work/shots/film-1")
    ap.add_argument("--canvas", default="1080x1920")
    ap.add_argument("--cap-height", type=float, default=190)
    ap.add_argument("--viewport", default="1280x900")
    ap.add_argument("--pick", type=int, default=0, help="which occurrence on the page (0 = best headline)")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    W, H = map(int, a.canvas.lower().split("x"))
    vw, vh = map(int, a.viewport.lower().split("x"))
    with sync_playwright() as pw:
        cap = Capture(pw, (vw, vh))
        try:
            r = cap.capture(a.url, a.word, a.out, (W, H), a.cap_height, pick=a.pick)
        finally:
            cap.close()
    print(json.dumps(r, indent=1))
    sys.exit(0 if r.get("ok") else 2)



def capture_job(job):
    """One capture in its own browser (used by the process pool). job: dict of Capture.capture arguments."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        cap = Capture(pw, tuple(job.get("viewport", (1280, 900))))
        try:
            return cap.capture(job["url"], job["word"], job["out"], tuple(job["canvas"]), job["cap"], pick=job.get("pick", 0))
        finally:
            cap.close()


if __name__ == "__main__":
    main()

"""Tests: alignment math, timing, audio, the finder's parsing, and an offline end-to-end capture on local fixtures.
Run:  uv run --with pillow --with numpy --with playwright python -m unittest discover -s tests -v
(set MATCHCUT_CHROMIUM to a Chromium or headless-shell binary if Playwright's own browser is not installed)
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import mc_audio  # noqa: E402
import mc_render as R  # noqa: E402
import mc_search  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


class Timing(unittest.TestCase):
    def test_bpm_grid_is_frame_snapped(self):
        starts, end, off, gap = R.cut_times(8, bpm=124, fps=30)
        self.assertEqual(len(starts), 8)
        for t in starts + [end]:
            self.assertAlmostEqual(t * 30, round(t * 30), places=6)
        self.assertAlmostEqual(gap, 60 / 124, places=6)
        self.assertGreater(end, starts[-1])

    def test_fast_tempo_skips_beats(self):
        _, _, _, gap = R.cut_times(4, bpm=200, fps=30, min_gap=0.3)
        self.assertGreaterEqual(gap, 0.3)

    def test_music_beats(self):
        beats = [i * 0.5 + 1.0 for i in range(40)]
        starts, end, off, gap = R.cut_times(5, beats=beats, fps=30)
        self.assertAlmostEqual(off, 1.0)
        self.assertEqual(starts[0], 0.0)
        self.assertAlmostEqual(starts[1], 0.5, places=2)


class Audio(unittest.TestCase):
    def test_synth_has_sound_and_no_clipping(self):
        a = mc_audio.synth(3.0, [0.0, 0.5, 1.0], bpm=120)
        self.assertGreater(float(np.abs(a).max()), 0.3)
        self.assertLessEqual(float(np.abs(a).max()), 1.0)
        self.assertEqual(len(a), int(3.0 * mc_audio.SR))


class Finder(unittest.TestCase):
    def test_parse_rss_and_atom(self):
        rss = b"<rss><channel><item><title>A film about cut</title><link>https://a.test/x</link></item></channel></rss>"
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Cut it</title><link href="https://b.test/y"/></entry></feed>'
        self.assertEqual(mc_search.parse_feed(rss)[0]["url"], "https://a.test/x")
        self.assertEqual(mc_search.parse_feed(atom)[0]["url"], "https://b.test/y")

    def test_whole_word(self):
        self.assertTrue(mc_search.has_word("Short film wins", "film"))
        self.assertFalse(mc_search.has_word("Filmmakers win", "film"))
        self.assertTrue(mc_search.has_word("A CUT above", "cut"))

    def test_candidates_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.txt"
            p.write_text("film https://x.test/a\n# c\ncut https://y.test/b\n")
            r = mc_search.read_candidates_file(p)
            self.assertEqual(r["film"][0]["host"], "x.test")


class Transform(unittest.TestCase):
    def test_affine_centres_word(self):
        # a fake shot: image 400x300, word cap box centred at (150, 120), cap height 40
        class S:
            cx, cy, cap = 150.0, 120.0, 40.0
        data = R.affine_for(S, 80.0, (540, 960), 1.0)   # cap doubles
        # output (540,960) must map back to the source cap-box centre
        a, b, c, d, e, f = data
        self.assertAlmostEqual(a * 540 + b * 960 + c, 150.0)
        self.assertAlmostEqual(d * 540 + e * 960 + f, 120.0)
        self.assertAlmostEqual(a, 0.5)


def have_browser():
    try:
        import mc_capture
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = mc_capture.launch(pw)
            b.close()
        return True
    except Exception:
        return False


@unittest.skipUnless(have_browser(), "no Chromium available")
class EndToEnd(unittest.TestCase):
    def test_alignment_on_local_pages_within_2px(self):
        import mc_capture, mc_check
        from playwright.sync_api import sync_playwright
        cases = [("serif.html", "film"), ("sans_banner.html", "film"), ("paragraph.html", "cut")]
        canvas = (1080, 1920)
        shots = []
        with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
            cap = mc_capture.Capture(pw, (1000, 800))
            try:
                for i, (f, w) in enumerate(cases):
                    r = cap.capture((FIX / f).as_uri(), w, str(Path(d) / f"s{i}"), canvas, 170)
                    self.assertTrue(r["ok"], f"{f}: {r.get('why')}")
                    r["host"] = f
                    shots.append(R.Shot(r))
            finally:
                cap.close()
            T = R.target_cap(shots, "9:16")
            for s in shots:
                R.prescale(s, T)
            for s, (f, w) in zip(shots, cases):
                m = mc_check.measure(s, T, canvas)
                for key in ("dx", "dbase", "dcap"):
                    self.assertIsNotNone(m[key], f"{f} {key}")
                    self.assertLessEqual(abs(m[key]), 2.0, f"{f} {key}={m[key]}")
            rep = mc_check.run_check(shots, [c[1] for c in cases], [c[0] for c in cases], "9:16", T, {}, d)
            self.assertTrue((Path(d) / "contact.jpg").exists())
            self.assertTrue(all(r["worst_px"] <= 2.0 for r in rep))

    def test_cookie_banner_is_hidden(self):
        import mc_capture
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
            cap = mc_capture.Capture(pw, (1000, 800))
            try:
                r = cap.capture((FIX / "sans_banner.html").as_uri(), "film", str(Path(d) / "b"), (1080, 1920), 170)
            finally:
                cap.close()
            self.assertTrue(r["ok"])
            img = np.asarray(Image.open(r["image"]).convert("RGB"), dtype=np.float32)
            # the banner is white; the page is near-black: no big white block should be in the image
            white = (img.min(axis=2) > 240).mean()
            self.assertLess(white, 0.05)

    def test_missing_word_is_skipped(self):
        import mc_capture
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
            cap = mc_capture.Capture(pw, (1000, 800))
            try:
                r = cap.capture((FIX / "serif.html").as_uri(), "zebra", str(Path(d) / "z"), (1080, 1920), 170)
            finally:
                cap.close()
            self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()

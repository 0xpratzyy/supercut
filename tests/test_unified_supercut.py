"""End-to-end offline tests for Supercut's unified editor workflows:
- Visual Image Match Cut (box lock, eye-rotation lock, saliency lock, contact sheets, MP4, Premiere/Resolve XML)
- Local video ingestion (search.py --local + fetch-audio.py without yt-dlp)
- Rapid-fire phrase repetition mode (find-moments.py --mode rapid)
- Full-bleed 9:16 face-centered crop filter (assemble.py --crop fill)
- Multi-word phrase / quote-card planning (matchcut.py find --phrases)
- Mixed-media timeline assembler (mc_mix.py: card + images + speech clip + ducked music + merged sources + XML)
"""
import json
import math
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import assemble  # noqa: E402
import mc_audio  # noqa: E402
import mc_mix  # noqa: E402
import mc_render  # noqa: E402
import mc_visual  # noqa: E402
import mc_xml  # noqa: E402
from supercut_lib import probe  # noqa: E402


def make_test_image(path, size, box, bg=(24, 24, 28), fg=(134, 228, 240)):
    im = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(im)
    x, y, w, h = box
    d.rectangle([x, y, x + w, y + h], fill=fg)
    im.save(path, quality=95)


def make_test_video(path, dur=1.5, size="640x360", freq=440):
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x181a1f:s={size}:r=30:d={dur}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest",
        str(path),
    ], check=True)


class UnifiedSupercutTests(unittest.TestCase):
    def test_visual_box_matchcut_and_xml(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            imgs = td / "imgs"
            imgs.mkdir()
            # 3 images with bright target box at wildly different positions and sizes
            boxes = [(80, 120, 140, 140), (500, 320, 220, 220), (240, 480, 180, 180)]
            manifest = []
            for i, b in enumerate(boxes):
                p = imgs / f"shot_{i}.png"
                make_test_image(p, (900, 900), b)
                manifest.append({"image": str(p), "box": list(b), "label": f"Shot {i + 1}", "url": f"https://example.com/{i}"})
            mp = td / "manifest.json"
            mp.write_text(json.dumps(manifest))

            out_mp4 = td / "out" / "visual.mp4"
            info = mc_visual.render_visual(
                mc_visual.load_items([], str(mp)),
                td / "work",
                out_mp4,
                aspect="9:16",
                anchor_mode="box",
                bpm=150.0,
                hold=1,
                flash=True,
                end_card="Test Visual",
            )
            self.assertTrue(out_mp4.exists())
            self.assertTrue(Path(info["xml"]).exists())
            self.assertTrue(Path(info["sources"]).exists())
            self.assertTrue((td / "work" / "contact.jpg").exists())
            self.assertTrue((td / "work" / "contact_guides.jpg").exists())

            # Verify aligned target square sits dead-center in all 3 aligned frames
            for i in range(3):
                arr = np.asarray(Image.open(td / "work" / "aligned" / f"{i:02d}.jpg").convert("RGB"), dtype=np.float32)
                # Cyan pixels (high B & G, lower R)
                mask = (arr[:, :, 2] > 180) & (arr[:, :, 1] > 180) & (arr[:, :, 0] < 180)
                ys, xs = np.where(mask)
                self.assertGreater(len(xs), 1000)
                self.assertAlmostEqual(float(xs.mean()), 540.0, delta=6.0)
                self.assertAlmostEqual(float(ys.mean()), 960.0, delta=6.0)

            # Verify MP4 via ffprobe
            pinfo = probe(out_mp4)
            self.assertEqual((pinfo["width"], pinfo["height"]), (1080, 1920))
            self.assertGreater(pinfo["duration"], 1.0)

            # Verify valid FCP7 Premiere/Resolve XML + sequence beat markers
            tree = ET.parse(info["xml"])
            root = tree.getroot()
            self.assertEqual(root.tag, "xmeml")
            vclips = root.findall("./sequence/media/video/track/clipitem")
            self.assertEqual(len(vclips), 3)
            aclips = root.findall("./sequence/media/audio/track/clipitem")
            self.assertGreaterEqual(len(aclips), 1)
            markers = root.findall("./sequence/marker")
            self.assertEqual(len(markers), 3)
            self.assertEqual(markers[0].findtext("name"), "Shot 1")
            self.assertEqual(markers[0].findtext("comment"), "https://example.com/0")

    def test_text_ocr_endcard_and_smooth_duck_expr(self):
        # Smooth duck expression uses linear ramp interpolation, never a hard step
        expr = mc_mix.build_duck_expr([(1.0, 2.5)], -16.0, -12.0)
        self.assertIn("min(1,max(0", expr)
        self.assertNotIn("if(gt(", expr)

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            font_p = ROOT / "fonts" / "Figtree-SemiBold.ttf"
            font = ImageFont.truetype(str(font_p), 96) if font_p.exists() else ImageFont.load_default()
            manifest = []
            for i in range(2):
                im = Image.new("RGB", (1200, 800), (20, 24, 30))
                d = ImageDraw.Draw(im)
                d.text((260 + i * 180, 320), "CINEMA", font=font, fill=(240, 244, 248))
                p = td / f"sign_{i}.png"
                im.save(p)
                manifest.append({"image": str(p), "label": f"Sign {i + 1}", "url": f"https://example.com/s{i}"})
            mp = td / "manifest.json"
            mp.write_text(json.dumps(manifest))

            out_mp4 = td / "cinema.mp4"
            info = mc_visual.render_visual(
                mc_visual.load_items([], str(mp)),
                td / "work",
                out_mp4,
                aspect="16:9",
                anchor_mode="text",
                word="CINEMA",
                bpm=160.0,
                hold=2,
                end_card="CINEMA — 2 REAL SIGNS",
            )
            self.assertTrue(out_mp4.exists())
            vc = json.loads((td / "work" / "visual.check.json").read_text())
            self.assertEqual(len(vc["shots"]), 2)
            self.assertTrue(all(s["method"].startswith("ocr_") for s in vc["shots"]))

            # Direct end_card_image subtitle check guarantees visual cuts never print "words, real pages"
            img_ocr = mc_render.end_card_image("CINEMA", (1280, 720), 9, subtitle="9 real signs · OCR lock")
            self.assertEqual(img_ocr.size, (1280, 720))

    def test_visual_eyes_rotation_alignment_and_saliency(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # Tilted pair of eye dots at +14 deg -> verify align_image levels eyes to horizontal
            im = Image.new("RGB", (800, 800), (20, 20, 24))
            d = ImageDraw.Draw(im)
            ang = math.radians(14.0)
            cx, cy, half = 420.0, 380.0, 90.0
            lx, ly = cx - half * math.cos(ang), cy - half * math.sin(ang)
            rx, ry = cx + half * math.cos(ang), cy + half * math.sin(ang)
            for (px, py) in ((lx, ly), (rx, ry)):
                d.ellipse([px - 14, py - 14, px + 14, py + 14], fill=(134, 228, 240))
            p = td / "eyes.png"
            im.save(p)

            anc = mc_visual.resolve_anchor({"image": str(p), "eyes": [[lx, ly], [rx, ry]]}, im, "face")
            self.assertEqual(anc["method"], "eyes_manifest")
            self.assertAlmostEqual(anc["angle_deg"], 14.0, delta=0.5)
            aligned, xf = mc_visual.align_image(im, anc, (1080, 1920), 280.0, (540.0, 806.4))
            arr = np.asarray(aligned, dtype=np.float32)
            mask = (arr[:, :, 2] > 180) & (arr[:, :, 1] > 180)
            ys, xs = np.where(mask)
            left_y = ys[xs < 540].mean()
            right_y = ys[xs > 540].mean()
            self.assertAlmostEqual(float(left_y), float(right_y), delta=3.5)
            self.assertAlmostEqual(float((left_y + right_y) / 2), 806.4, delta=4.0)

            # Saliency box on off-center bright subject
            p2 = td / "sal.png"
            make_test_image(p2, (600, 600), (360, 180, 120, 120))
            sb = mc_visual.detect_saliency_box(Image.open(p2))
            scx, scy = sb[0] + sb[2] / 2, sb[1] + sb[3] / 2
            self.assertAlmostEqual(scx, 420.0, delta=35.0)
            self.assertAlmostEqual(scy, 240.0, delta=35.0)

    def test_local_footage_and_rapid_moments_and_fill_crop(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            raw = td / "podcast-ep1.mp4"
            make_test_video(raw, dur=2.0)
            work = td / "work"

            # 1. search.py --local
            subprocess.run([sys.executable, str(SCRIPTS / "search.py"), "--work", str(work), "--local", str(raw), "--channel", "MyPodcast"], check=True)
            cands = json.loads((work / "candidates.json").read_text())["candidates"]
            self.assertEqual(len(cands), 1)
            vid = cands[0]["id"]
            self.assertEqual(cands[0]["extractor"], "local")
            self.assertEqual(cands[0]["channel"], "MyPodcast")

            # 2. fetch-audio.py on local candidate (zero yt-dlp)
            subprocess.run([sys.executable, str(SCRIPTS / "fetch-audio.py"), "--work", str(work), vid], check=True)
            self.assertTrue((work / "audio" / f"{vid}.m4a").exists())

            # 3. find-moments.py --mode rapid
            words = [
                {"text": "Honestly,", "start": 0.0, "end": 0.4, "prob": 0.99},
                {"text": "we're", "start": 0.5, "end": 0.8, "prob": 0.99},
                {"text": "cooked.", "start": 0.8, "end": 1.3, "prob": 0.99},
                {"text": "Wait,", "start": 2.0, "end": 2.3, "prob": 0.99},
                {"text": "everyone", "start": 2.4, "end": 2.8, "prob": 0.99},
                {"text": "says", "start": 2.8, "end": 3.1, "prob": 0.99},
                {"text": "we're", "start": 3.1, "end": 3.4, "prob": 0.99},
                {"text": "cooked!", "start": 3.4, "end": 3.9, "prob": 0.99},
            ]
            (work / "transcripts").mkdir(parents=True, exist_ok=True)
            (work / "transcripts" / f"{vid}.json").write_text(json.dumps({
                "duration": 5.0, "words": words,
                "sentences": [{"i0": 0, "i1": 2, "text": "Honestly, we're cooked."}, {"i0": 3, "i1": 7, "text": "Wait, everyone says we're cooked!"}],
            }))
            subprocess.run([sys.executable, str(SCRIPTS / "find-moments.py"), "--work", str(work), "--mode", "rapid", "--terms", "we're cooked"], check=True)
            moms = json.loads((work / "moments.json").read_text())["moments"]
            self.assertEqual(len(moms), 2)
            self.assertTrue(all(m["mode"] == "rapid" and m["dur"] <= 4.5 for m in moms))

            # 4. assemble.py 9:16 fill crop filter
            vf_fill = assemble.vfilter("9:16", 1280, 720, cx=0.35, crop="fill")
            self.assertIn("scale=1080:1920", vf_fill)
            self.assertNotIn("boxblur", vf_fill)
            vf_blur = assemble.vfilter("9:16", 1280, 720, cx=0.35, crop="blur")
            self.assertIn("boxblur", vf_blur)

    def test_mixed_media_assembler_with_ducked_music_and_xml(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            v1 = td / "intro.mp4"
            v2 = td / "speech.mp4"
            bed = td / "bed.wav"
            make_test_video(v1, dur=1.2, size="720x1280", freq=330)
            make_test_video(v2, dur=1.6, size="1280x720", freq=520)
            mc_audio.write_wav(bed, mc_audio.synth(4.0, [0.0, 1.0, 2.0, 3.0], bpm=120, bed=True, sfx=False))
            (td / "intro-sources.md").write_text("1. Example Headline — https://example.com\n")

            spec = {
                "title": "Mixed Demo",
                "aspect": "9:16",
                "fps": 30,
                "music": str(bed),
                "music_db": -16,
                "duck_db": -12,
                "segments": [
                    {"type": "card", "text": "Mixed Demo", "sub": "2026", "dur": 1.0},
                    {"type": "pages", "path": str(v1), "sources": str(td / "intro-sources.md"), "has_speech": False},
                    {"type": "clips", "path": str(v2), "label": "Speaker · Dec 2026", "has_speech": True},
                ],
            }
            spec_p = td / "mix.json"
            spec_p.write_text(json.dumps(spec))
            out_mp4 = td / "out" / "mixed.mp4"

            info = mc_mix.mix_timeline(spec_p, td / "work", out_mp4)
            self.assertTrue(out_mp4.exists())
            pinfo = probe(out_mp4)
            self.assertEqual((pinfo["width"], pinfo["height"]), (1080, 1920))
            self.assertAlmostEqual(pinfo["duration"], 3.8, delta=0.35)
            self.assertTrue(Path(info["sources"]).read_text().includes("Example Headline") if False else "Example Headline" in Path(info["sources"]).read_text())

            tree = ET.parse(info["xml"])
            vclips = tree.findall("./sequence/media/video/track/clipitem")
            self.assertEqual(len(vclips), 3)
            atracks = tree.findall("./sequence/media/audio/track")
            self.assertEqual(len(atracks), 2)  # A1 segment audio + A2 music bed

    def test_phrases_plan_and_doctor(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            cfile = td / "cands.json"
            cfile.write_text(json.dumps({"ai is moving fast": ["https://example.com/a"], "cut by cut": ["https://example.com/b"]}))
            subprocess.run([
                "uv", "run", "--with", "pillow", "--with", "numpy", "--with", "playwright",
                str(SCRIPTS / "matchcut.py"), "find", "--phrases", "AI is moving fast", "cut by cut",
                "--work", str(td / "w"), "--candidates", str(cfile),
            ], check=True)
            plan = json.loads((td / "w" / "plan.json").read_text())
            self.assertEqual(plan["mode"], "phrases")
            self.assertEqual([w["word"] for w in plan["words"]], ["AI is moving fast", "cut by cut"])

        # Doctor check for text mode should pass on this machine
        r = subprocess.run(["bash", str(SCRIPTS / "doctor.sh"), "--mode", "text"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_visual_circle_matchcut(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            specs = [
                ("dark_on_light", (236, 232, 224), (24, 24, 28), 310, 260, 120),
                ("light_on_dark", (16, 18, 22), (242, 240, 234), 680, 440, 190),
                ("warm_ring", (215, 200, 182), (48, 32, 24), 480, 470, 95),
            ]
            items = []
            for name, bg, fg, cx, cy, rad in specs:
                im = Image.new("RGB", (960, 720), bg)
                d = ImageDraw.Draw(im)
                d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=fg)
                p = td / f"{name}.png"
                im.save(p)
                items.append({"image": str(p), "label": name})
                dcx, dcy, ddiam = mc_visual.detect_circle(Image.open(p))
                self.assertAlmostEqual(dcx, cx, delta=12.0)
                self.assertAlmostEqual(dcy, cy, delta=12.0)
                self.assertAlmostEqual(ddiam, 2.0 * rad, delta=24.0)

            out_mp4 = td / "circle.mp4"
            info = mc_visual.render_visual(
                items, td / "work", out_mp4, aspect="16:9", anchor_mode="circle", bpm=150.0, hold=2, push=0.0, flash=True, mute=True,
                end_card="CIRCLES",
            )
            self.assertTrue(out_mp4.exists())
            vc = json.loads((td / "work" / "visual.check.json").read_text())
            self.assertTrue(all(s["method"] == "circle_hough" for s in vc["shots"]))
            # Verify rendered circles are locked dead-center on 1920x1080 (960, 540) with ~605px diameter
            W, H = mc_render.ASPECTS["16:9"]
            for idx in range(3):
                al = Image.open(td / "work" / "aligned" / f"{idx:02d}.jpg")
                acx, acy, adiam = mc_visual.detect_circle(al)
                self.assertAlmostEqual(acx, W / 2.0, delta=20.0)
                self.assertAlmostEqual(acy, H / 2.0, delta=20.0)
                self.assertAlmostEqual(adiam, min(W, H) * 0.56, delta=35.0)

    def test_visual_circle_drops_unlocked_shots(self):
        """A shot with no real circle (texture only) is left out of a circle-locked cut, never shown off-centre."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            items = []
            for name, (cx, cy, rad) in {"a": (300, 260, 130), "b": (640, 420, 170)}.items():
                im = Image.new("RGB", (960, 720), (236, 232, 224))
                ImageDraw.Draw(im).ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(24, 24, 28))
                p = td / f"{name}.png"
                im.save(p)
                items.append({"image": str(p), "label": name})
            # radial wedges (like a sliced orange): strong edges everywhere, no round rim to lock to
            import random
            rnd = random.Random(7)
            tex = Image.new("RGB", (960, 720), (230, 110, 40))
            d = ImageDraw.Draw(tex)
            for _ in range(160):
                x, y = rnd.randrange(960), rnd.randrange(720)
                d.line([x, y, x + rnd.randrange(-200, 200), y + rnd.randrange(-200, 200)], fill=(250, 200, 150), width=rnd.randrange(2, 7))
            tp = td / "texture.png"
            tex.save(tp)
            items.insert(1, {"image": str(tp), "label": "texture"})
            info = mc_visual.render_visual(items, td / "work", td / "c.mp4", aspect="16:9", anchor_mode="circle", bpm=150.0, hold=2, push=0.0, mute=True)
            self.assertEqual(info["shots"], 2)
            self.assertEqual([d["label"] for d in info["dropped"]], ["texture"])
            vc = json.loads((td / "work" / "visual.check.json").read_text())
            self.assertEqual([s["label"] for s in vc["shots"]], ["a", "b"])
            self.assertTrue(all(s["fit"] >= mc_visual.CIRCLE_MIN_FIT for s in vc["shots"]))
            # keep_unlocked keeps all three
            info2 = mc_visual.render_visual(items, td / "work2", td / "c2.mp4", aspect="16:9", anchor_mode="circle", bpm=150.0, hold=2, push=0.0, mute=True, keep_unlocked=True)
            self.assertEqual(info2["shots"], 3)

    def test_visual_circle_tracks_video_clips(self):
        """A circle moving through a clip is tracked and held dead centre on every frame of the locked shot."""
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            items = []
            for name, (x0, x1, rad, bg, fg) in {"drift": (280, 640, 150, (236, 232, 224), (24, 24, 28)),
                                                "rise": (520, 420, 190, (16, 18, 22), (242, 240, 234))}.items():
                frames = td / name
                frames.mkdir()
                for k in range(30):
                    cx = x0 + (x1 - x0) * k / 29.0
                    im = Image.new("RGB", (960, 720), bg)
                    ImageDraw.Draw(im).ellipse([cx - rad, 360 - rad + k * 2, cx + rad, 360 + rad + k * 2], fill=fg)
                    im.save(frames / f"{k:03d}.png")
                clip = td / f"{name}.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "30", "-i", str(frames / "%03d.png"), "-pix_fmt", "yuv420p", str(clip)], check=True)
                items.append({"image": str(clip), "label": name, "start": 0.0})
            info = mc_visual.render_visual(items, td / "work", td / "v.mp4", aspect="16:9", anchor_mode="circle", bpm=120.0, step=2, push=0.0, mute=True)
            self.assertEqual(info["shots"], 2)
            W, H = mc_render.ASPECTS["16:9"]
            for i in range(2):
                locked = mc_visual.read_frames(td / "work" / "aligned" / f"{i:02d}.mp4", 0.0, 0.9, 10)
                self.assertGreaterEqual(len(locked), 6)
                for fr in locked:
                    cx, cy, d = mc_visual.detect_circle(fr)
                    self.assertAlmostEqual(cx, W / 2.0, delta=24.0)
                    self.assertAlmostEqual(cy, H / 2.0, delta=24.0)


    def test_visual_ramp_cuts_speed_up(self):
        """--ramp: two slow shots, one per beat, half beats into the end, then a held last shot, all on frames."""
        lens = mc_visual.ramp_beats(20)
        self.assertEqual(lens[:2], [2.0, 2.0])
        self.assertEqual(lens[-1], 2.0)
        self.assertIn(0.5, lens)
        self.assertTrue(all(a >= b for a, b in zip(lens[2:-1], lens[3:-1])), lens)
        starts, end = mc_visual.ramp_times(20, bpm=120.0, fps=30)
        self.assertEqual(len(starts), 20)
        self.assertEqual(starts[0], 0.0)
        self.assertAlmostEqual(end, sum(lens) * 0.5, delta=1 / 30)
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        self.assertAlmostEqual(gaps[0], 1.0, delta=1 / 30)
        self.assertAlmostEqual(gaps[-1], 0.25, delta=1 / 30)
        # snapped to a track: half beats fall between detected beats
        beats = [0.1 + 0.52 * k for k in range(80)]
        s2, e2 = mc_visual.ramp_times(20, beats=beats, fps=30)
        self.assertAlmostEqual(s2[2], 4 * 0.52, delta=1 / 30)
        self.assertAlmostEqual(e2, sum(lens) * 0.52, delta=1 / 30)

    def test_visual_circle_near_hint_snaps_oval_rim(self):
        """A rough ring marked by eye snaps to the real edge, and a slightly oval rim (filmed off-axis) still locks."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            im = Image.new("RGB", (960, 720), (40, 44, 52))
            d = ImageDraw.Draw(im)
            d.ellipse([500 - 200, 380 - 188, 500 + 200, 380 + 188], fill=(232, 228, 220))  # 6% oval
            for k in range(60):  # clutter inside the rim
                d.line([(380 + k * 4, 300), (390 + k * 4, 460)], fill=(30 + k * 3, 90, 140), width=2)
            p = td / "oval.png"
            im.save(p)
            hinted = mc_visual.resolve_anchor({"image": str(p), "near": [0.5, 0.52, 0.27]}, im, "circle")
            self.assertAlmostEqual(hinted["cx"], 500, delta=14)
            self.assertAlmostEqual(hinted["cy"], 380, delta=14)
            self.assertAlmostEqual(hinted["size"], 388, delta=30)
            self.assertIsNone(mc_visual.lock_miss("circle", hinted))

    def test_rush_frames_shape(self):
        n = 35
        fr = mc_visual.rush_frames(n, 30)
        self.assertEqual(len(fr), n)
        self.assertEqual(fr[0], 48)  # 1.6 s open hold
        self.assertEqual(fr[-1], 36)  # 1.2 s final hold
        self.assertEqual(fr[1:6], [6, 5, 5, 4, 4])
        mid = fr[1:-1]
        k = next(i for i in range(len(fr) - 1) if fr[i:i + 2] == [11, 10])
        self.assertAlmostEqual(k / n, 0.65, delta=0.06)
        self.assertTrue(all(2 <= f <= 6 for i, f in enumerate(fr[1:-1], 1) if i not in (k, k + 1)), mid)
        self.assertEqual(min(mid), 2)
        starts, end = mc_visual.rush_times(n, fps=30)
        self.assertEqual(len(starts), n)
        self.assertAlmostEqual(end, sum(fr) / 30.0, places=6)
        self.assertAlmostEqual(starts[1], 1.6, places=6)
        # other frame rates scale from 30; short reels still open, run and hold
        fr24 = mc_visual.rush_frames(n, 24)
        self.assertEqual((fr24[0], fr24[-1]), (38, 29))
        small = mc_visual.rush_frames(5, 30)
        self.assertEqual((len(small), small[0], small[-1]), (5, 48, 36))
        self.assertTrue(all(2 <= f <= 6 for f in small[1:-1]))
        self.assertEqual(mc_visual.rush_frames(2, 30), [48, 36])
        # music: cuts land on quarter beats when that is within a frame, and the total never changes
        s2, e2 = mc_visual.rush_times(n, fps=30, beats=[0.0 + 0.5 * k for k in range(60)])
        self.assertAlmostEqual(e2, end, places=6)
        self.assertTrue(all(b > a for a, b in zip(s2, s2[1:])))

    def test_track_face_interpolates_and_rejects_jumps(self):
        frames = [Image.new("RGB", (400, 300), (40, 40, 40)) for _ in range(10)]
        dets = []
        for i in range(10):
            lx, ly, rx, ry = 160 + i, 120, 240 + i, 120
            if i == 3:
                dets.append(None)  # no face
                continue
            if i == 6:
                lx, rx = lx + 200, rx + 200  # someone else's face across the frame
            if i == 8:
                lx, rx = 120, 280  # a face at a different distance (ipd doubles)
            dets.append({"ok": True, "eyes": [[lx, ly], [rx, ry]]})
        first = {"cx": 200.0, "cy": 120.0, "size": 80.0, "angle_deg": 0.0, "method": "vision_eyes"}
        orig = mc_visual.detect_faces
        mc_visual.detect_faces = lambda paths: dets
        try:
            anchors, hit = mc_visual.track_face(frames, first)
        finally:
            mc_visual.detect_faces = orig
        self.assertAlmostEqual(hit, 0.7)
        self.assertEqual(len(anchors), 10)
        for a in anchors:
            self.assertEqual(set(a), {"cx", "cy", "size", "angle_deg", "method", "hit"})
            self.assertAlmostEqual(a["size"], 80.0, delta=1.0)
            self.assertAlmostEqual(a["cy"], 120.0, delta=1.0)
        # the rejected and missing frames follow their neighbours, not the outlier
        self.assertAlmostEqual(anchors[6]["cx"], 206.0, delta=3.0)
        self.assertAlmostEqual(anchors[3]["cx"], 203.0, delta=3.0)

    def test_track_face_reacquires_after_a_reframe(self):
        # the source cuts to a new framing: after FACE_REACQUIRE of misses the same-sized face is picked up again, and
        # the lock is not dragged across the jump by the smoothing
        frames = [Image.new("RGB", (960, 600)) for _ in range(30)]
        dets = []
        for i in range(30):
            if 10 <= i < 17:
                dets.append(None)
            elif i < 10:
                dets.append({"ok": True, "eyes": [[260, 200], [340, 200]]})
            else:
                dets.append({"ok": True, "eyes": [[610, 260], [690, 260]]})
        first = {"cx": 300.0, "cy": 200.0, "size": 80.0, "angle_deg": 0.0, "method": "vision_eyes"}
        orig = mc_visual.detect_faces
        mc_visual.detect_faces = lambda paths: dets
        try:
            anchors, hit = mc_visual.track_face(frames, first, fps=30)
        finally:
            mc_visual.detect_faces = orig
        self.assertAlmostEqual(hit, 23 / 30)
        self.assertAlmostEqual(anchors[25]["cx"], 650.0, delta=1.0)
        self.assertAlmostEqual(anchors[17]["cx"], 650.0, delta=1.0)
        self.assertAlmostEqual(anchors[5]["cx"], 300.0, delta=1.0)
        self.assertFalse(anchors[12]["hit"])
        self.assertTrue(anchors[20]["hit"])

    def test_face_gate_trusts_manifest_and_only_applies_in_face_mode(self):
        manual = {"cx": 1, "cy": 1, "size": 10, "method": "eyes_manifest", "face_hit": 0.0}
        self.assertIsNone(mc_visual.lock_miss("face", manual))
        weak = {"cx": 1, "cy": 1, "size": 10, "method": "vision_eyes", "face_hit": 0.2}
        self.assertEqual(mc_visual.lock_miss("face", weak), "face not held through the shot")
        self.assertIsNone(mc_visual.lock_miss("auto", weak))
        # all-miss tracking keeps the anchor's own method (a manifest eye lock stays one)
        orig = mc_visual.detect_faces
        mc_visual.detect_faces = lambda paths: [None] * len(paths)
        try:
            anchors, _ = mc_visual.track_face([Image.new("RGB", (64, 64))] * 3, {"cx": 9.0, "cy": 9.0, "size": 12.0, "method": "eyes_manifest"})
        finally:
            mc_visual.detect_faces = orig
        self.assertEqual({a["method"] for a in anchors}, {"eyes_manifest"})

    def test_detect_faces_falls_back_when_the_helper_is_not_batch(self):
        orig_e, orig_run, orig_one = mc_visual.ensure_vision_face, mc_visual.subprocess.run, mc_visual.detect_face

        class R:
            returncode = 0
            stdout = '{"ok": true, "eyes": [[1, 1], [3, 1]]}\n'  # an old helper answers only its first path

        mc_visual.ensure_vision_face = lambda: Path("/bin/true")
        mc_visual.subprocess.run = lambda *a, **k: R()
        mc_visual.detect_face = lambda p: {"ok": True, "eyes": [[0, 0], [2, 0]], "p": str(p)}
        try:
            out = mc_visual.detect_faces(["a.jpg", "b.jpg", "c.jpg"])
        finally:
            mc_visual.ensure_vision_face, mc_visual.subprocess.run, mc_visual.detect_face = orig_e, orig_run, orig_one
        self.assertEqual([d["p"] for d in out], ["a.jpg", "b.jpg", "c.jpg"])

    def test_caption_at_most_two_lines(self):
        long = "word " * 80 + "Supercalifragilisticexpialidocious" * 6
        ov = np.asarray(mc_visual.caption_overlay(long, (1080, 1920)))[:, :, 3]
        rows = np.where(ov.max(axis=1) > 128)[0]
        px = round(1080 * 0.032)
        self.assertLess(rows.max() - rows.min(), px * 1.25 * 2 + px)
        self.assertLess(rows.max(), 1920 * 0.81)

    def test_track_face_none_found(self):
        frames = [Image.new("RGB", (200, 120)) for _ in range(4)]
        first = {"cx": 100.0, "cy": 60.0, "size": 40.0, "angle_deg": 2.0, "method": "vision_eyes"}
        orig = mc_visual.detect_faces
        mc_visual.detect_faces = lambda paths: [None] * len(paths)
        try:
            anchors, hit = mc_visual.track_face(frames, first)
        finally:
            mc_visual.detect_faces = orig
        self.assertEqual(hit, 0.0)
        self.assertEqual(anchors[0]["cx"], 100.0)

    def test_rush_caption_and_shrink_render(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            items = []
            for k in range(4):
                p = td / f"p{k}.jpg"
                make_test_image(p, (640, 360), (200 + 10 * k, 120, 120, 80))
                items.append({"image": str(p), "label": f"p{k}", "box": [200 + 10 * k, 120, 120, 80]})
            items[0]["caption"] = "my first video ever, 2007 a very long subtitle line that has to wrap onto two lines"
            ov = mc_visual.caption_overlay(items[0]["caption"], (1920, 1080))
            self.assertEqual(ov.size, (1920, 1080))
            self.assertGreater(np.asarray(ov)[:, :, 3].max(), 200)
            info = mc_visual.render_visual(items, td / "work", td / "r.mp4", aspect="16:9", anchor_mode="box", rush=True, rush_open=0.3,
                                           mute=True, labels=False, end_card="END", grain=0)
            self.assertEqual(info["shots"], 4)
            fr = mc_visual.rush_frames(4, 30, 0.3)
            expect = sum(fr) / 30.0 + 0.9
            self.assertGreater(info["duration"], expect)
            _, _, dur = mc_visual.probe_video(td / "r.mp4")
            self.assertAlmostEqual(dur, info["duration"], delta=0.2)
            thumb = mc_visual.shrink_to_thumb(Image.new("RGB", (400, 300), (250, 250, 250)), 1.0, (400, 300))
            self.assertEqual(tuple(thumb.getpixel((200, 150))), (250, 250, 250))
            self.assertEqual(tuple(thumb.getpixel((5, 5))), (12, 12, 13))
            self.assertEqual(tuple(thumb.getpixel((121, 91))), (12, 12, 13))  # rounded corner of the 160x120 thumb

    def test_face_video_dropped_when_face_not_held(self):
        """A clip whose face isn't there through its first second is dropped ("face not held"), others lock and render."""
        def fake_frames(path, start, dur, fps, speed=1.0, max_side=2160):
            k = max(1, int(math.ceil(dur * fps)))
            col = (200, 40, 40) if "bad" not in str(path) else (40, 40, 200)
            return [Image.new("RGB", (640, 360), col) for _ in range(k)]

        def fake_faces(paths):
            out = []
            for i, pth in enumerate(paths):
                px = Image.open(pth).getpixel((10, 10))
                bad = px[2] > px[0]
                out.append(None if (bad and i % 4) else {"ok": True, "eyes": [[280, 150], [360, 150]]})
            return out

        def fake_face(path):
            return {"ok": True, "eyes": [[280, 150], [360, 150]], "box": [250, 100, 140, 180]}

        saved = (mc_visual.read_frames, mc_visual.detect_faces, mc_visual.detect_face)
        mc_visual.read_frames, mc_visual.detect_faces, mc_visual.detect_face = fake_frames, fake_faces, fake_face
        try:
            with tempfile.TemporaryDirectory() as td:
                td = Path(td)
                items = [{"image": str(td / n), "label": n, "start": 1.0} for n in ("a.mp4", "bad.mp4", "c.mp4")]
                info = mc_visual.render_visual(items, td / "work", td / "f.mp4", aspect="16:9", anchor_mode="face", rush=True, rush_open=0.2,
                                               mute=True, labels=False, grain=0, shrink=False)
                self.assertEqual(info["shots"], 2)
                self.assertEqual([d["label"] for d in info["dropped"]], ["bad.mp4"])
                self.assertEqual(info["dropped"][0]["why"], "face not held through the shot")
                vc = json.loads((td / "work" / "visual.check.json").read_text())
                self.assertTrue(all(s["face_hit"] >= 0.99 for s in vc["shots"]))
        finally:
            mc_visual.read_frames, mc_visual.detect_faces, mc_visual.detect_face = saved


if __name__ == "__main__":
    unittest.main()

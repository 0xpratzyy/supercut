"""Motion match cut (mc_motion.py): subject tracking, camera-motion removal, reframing, cut cost, ordering and
in-point choice on synthetic clips.

Each clip is a textured block moving over a textured background (which can itself pan, like a tracking shot), written
with ffmpeg from raw frames, so the expected cuts are known exactly.
"""
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import os

import numpy as np

os.environ["SUPERCUT_DETECTOR"] = "off"   # the synthetic blocks are not people, animals or vehicles: test the blob path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import mc_motion as M  # noqa: E402

W, H, FPS = 320, 180, 30


def texture(h, w, seed):
    rng = np.random.default_rng(seed)
    t = rng.integers(0, 255, (h // 4 + 1, w // 4 + 1), dtype=np.uint8)
    return np.kron(t, np.ones((4, 4), np.uint8))[:h, :w]


def write_clip(path, moves, seed=0, speed_px=4.0, block=40, start=None, pan=0.0):
    """moves: list of (seconds, (dx, dy)) unit directions for the block (speed_px per frame); pan: background
    px per frame to the left (a camera tracking to the right)."""
    big = texture(H, W * 4, seed) // 3
    tex = texture(block, block, seed + 100) // 2 + 120
    x, y = start if start else (W / 2 - block / 2, H / 2 - block / 2)
    frames, off = [], 0.0
    for secs, (dx, dy) in moves:
        for _ in range(int(secs * FPS)):
            x = min(max(0, x + dx * speed_px), W - block)
            y = min(max(0, y + dy * speed_px), H - block)
            off += pan
            f = big[:, int(off) % (W * 3): int(off) % (W * 3) + W].copy()
            f[int(y):int(y) + block, int(x):int(x) + block] = tex
            frames.append(np.repeat(f[..., None], 3, 2))
    raw = np.stack(frames).astype(np.uint8).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                    "-i", "-", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", str(path)], input=raw, check=True)


class DetectorTests(unittest.TestCase):
    def test_iou(self):
        self.assertAlmostEqual(M.iou((0, 0, 10, 10), (0, 0, 10, 10)), 1.0)
        self.assertAlmostEqual(M.iou((0, 0, 10, 10), (5, 0, 10, 10)), 50 / 150)
        self.assertEqual(M.iou((0, 0, 10, 10), (20, 20, 5, 5)), 0.0)

    def test_detector_off_falls_back(self):
        self.assertIsNone(M.detector())


class MotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.right = cls.tmp / "right.mp4"
        cls.left_then_right = cls.tmp / "left_then_right.mp4"
        cls.down = cls.tmp / "down.mp4"
        cls.tracking = cls.tmp / "tracking.mp4"
        cls.small_right = cls.tmp / "small_right.mp4"
        cls.still = cls.tmp / "still.mp4"
        write_clip(cls.right, [(3.0, (1, 0))], seed=1, start=(10, 70))
        write_clip(cls.left_then_right, [(2.0, (-1, 0)), (2.0, (1, 0))], seed=2, start=(240, 70), speed_px=3.0)
        write_clip(cls.down, [(3.0, (0, 1))], seed=3, start=(140, 0), speed_px=1.8)
        write_clip(cls.tracking, [(3.0, (0, 0))], seed=4, pan=4.0)            # block still on screen, camera tracks right
        write_clip(cls.small_right, [(3.0, (1, 0))], seed=5, block=26, start=(10, 60))
        write_clip(cls.still, [(3.0, (0, 0))], seed=6)                         # nothing moves

    def test_tracks_the_subject(self):
        c = M.analyse_clip({"video": str(self.right)}, self.tmp / "w1")
        v = M.summarise(c["series"], 5, 30)
        self.assertGreater(c["found"], 0.7)
        self.assertGreater(v[M.VX], 0.05)                    # moving right
        self.assertLess(abs(v[M.VY]), abs(v[M.VX]) * 0.3)
        self.assertAlmostEqual(v[M.CY], 90 / H, delta=0.08)    # found where the block is
        d = M.analyse_clip({"video": str(self.down)}, self.tmp / "w1")
        vd = M.summarise(d["series"], 5, 30)
        self.assertGreater(vd[M.VY], 0.03)
        self.assertLess(abs(vd[M.VX]), abs(vd[M.VY]) * 0.4)

    def test_tracking_shot_reads_as_subject_moving(self):
        c = M.analyse_clip({"video": str(self.tracking)}, self.tmp / "w1")
        v = M.summarise(c["series"], 5, 40)
        self.assertGreater(c["found"], 0.6)
        self.assertGreater(v[M.VX], 0.05)                    # background streams left, so the subject moves right
        self.assertAlmostEqual(v[M.CX], 0.5, delta=0.1)      # and it is the block in the middle, not the background

    def test_cut_cost_prefers_same_direction(self):
        r, l, r2 = M.state(0.3, 0), M.state(-0.3, 0), M.state(0.6, 0)
        self.assertLess(M.cut_cost(r, r), M.cut_cost(r, r2))
        self.assertLess(M.cut_cost(r, r2), M.cut_cost(r, l))
        self.assertEqual(M.cut_report(r, r)["verdict"], "match")
        self.assertEqual(M.cut_report(r, l)["verdict"], "weak")
        self.assertEqual(M.cut_cost(r, M.state(0.3, 0, ok=0.0)), 4.0)   # no subject: not a motion cut

    def test_align_locks_position_and_size(self):
        target = M.state(0.3, 0, cx=0.3, cy=0.4, size=0.2)
        head = M.state(0.2, 0, cx=0.45, cy=0.5, size=0.13)
        z, u, pos, size = M.align(target, head)
        d = M.shown(head, z, u)
        self.assertAlmostEqual(z, 0.2 / 0.13, delta=0.05)
        self.assertLess(math.hypot(d[M.CX] - 0.3, d[M.CY] - 0.4), 0.02)
        self.assertAlmostEqual(d[M.SIZE], 0.2, delta=0.01)
        half = 0.5 / z
        self.assertTrue(half <= u[0] <= 1 - half and half <= u[1] <= 1 - half)   # the crop stays inside the frame

    def test_reframe_puts_subject_on_the_same_spot(self):
        items = [{"video": str(self.right)}, {"video": str(self.small_right)}]
        order, chosen, dropped = M.plan(items, self.tmp / "w6", 1.0, keep_order=True)
        self.assertEqual(dropped, [])
        a, b = chosen
        self.assertGreater(b["zoom_head"], 1.2)              # the smaller block is zoomed up to the same size
        rep = M.cut_report(M.at_cut(a, "tail"), M.at_cut(b, "head"))
        self.assertLess(rep["position_gap"], 0.08, rep)
        self.assertEqual(rep["verdict"], "match", rep)

    def test_drops_clips_without_a_moving_subject(self):
        items = [{"video": str(self.right)}, {"video": str(self.still)}, {"video": str(self.small_right)}]
        order, chosen, dropped = M.plan(items, self.tmp / "w7", 1.0)
        self.assertEqual([d[0] for d in dropped], [1])
        self.assertEqual(sorted(order), [0, 2])

    def test_picks_in_point_where_motion_continues(self):
        items = [{"video": str(self.right)}, {"video": str(self.left_then_right)}]
        order, chosen, _ = M.plan(items, self.tmp / "w2", 1.0, keep_order=True)
        # the second clip moves left for 2 s, then right: its in-point must land in the rightward half
        self.assertGreaterEqual(chosen[1]["t0"], 1.9)
        rep = M.cut_report(chosen[0]["tail"], chosen[1]["head"])
        self.assertLessEqual(rep["angle_deg"], 30, rep)

    def test_flip_turns_direction(self):
        items = [{"video": str(self.right)}, {"video": str(self.left_then_right), "end": 1.9}]
        _, plain, _ = M.plan(items, self.tmp / "w3", 1.0, keep_order=True)
        _, flipped, _ = M.plan(items, self.tmp / "w3", 1.0, keep_order=True, allow_flip=True)
        self.assertGreater(M.cut_report(plain[0]["tail"], plain[1]["head"])["angle_deg"], 120)
        self.assertTrue(flipped[0]["flip"] != flipped[1]["flip"])          # exactly one of them is mirrored
        self.assertLessEqual(M.cut_report(flipped[0]["tail"], flipped[1]["head"])["angle_deg"], 30)

    def test_order_keeps_matching_clips_together(self):
        items = [{"video": str(self.right)}, {"video": str(self.down)}, {"video": str(self.small_right)}]
        order, _, _ = M.plan(items, self.tmp / "w4", 1.0)
        pos = {k: i for i, k in enumerate(order)}
        self.assertEqual(abs(pos[0] - pos[2]), 1)      # the two rightward clips sit next to each other

    def test_cut_solve_zooms_one_side_only(self):
        tail, head = M.state(0.3, 0, cx=0.5, cy=0.5, size=0.3), M.state(0.3, 0, cx=0.5, cy=0.5, size=0.2)
        r = M.cut_solve(tail, head)
        self.assertAlmostEqual(float(r["zt"][0, 0]), 1.0, places=3)        # the bigger side stays at 1x
        self.assertAlmostEqual(float(r["zh"][0, 0]), 1.5, delta=0.02)      # the smaller one is zoomed to meet it
        r2 = M.cut_solve(head, tail)                                       # and the other way round
        self.assertAlmostEqual(float(r2["zt"][0, 0]), 1.5, delta=0.02)
        self.assertAlmostEqual(float(r2["zh"][0, 0]), 1.0, places=3)

    def test_match_speed_keeps_the_matched_frames_at_the_cut(self):
        items = [{"video": str(self.right)}, {"video": str(self.down)}, {"video": str(self.small_right)}]
        _, chosen, _ = M.plan(items, self.tmp / "w8", 1.0, keep_order=True, match_speed=True)
        for w in chosen:
            self.assertAlmostEqual(w["length"], 1.0 * w["speed"], places=6)   # the window read is the source the shot plays
            self.assertTrue(0.6 <= w["speed"] <= 1.8)

    def test_render_places_every_frame_on_its_keyframes(self):
        # a still frame with a bright dot; the shot eases from one framing to another
        img = np.full((H, W, 3), 40, np.uint8)
        img[100:110, 200:210] = 255                                   # dot centre at (205, 105) of 320x180
        src = self.tmp / "dot.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "30",
                        "-i", "-", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv420p", str(src)],
                       input=np.repeat(img[None], 60, 0).tobytes(), check=True)
        w = {"flip": False, "zoom_head": 1.0, "center_head": (0.5, 0.5), "zoom_tail": 1.5, "center_tail": (0.6, 0.55)}
        OW, OH = 320, 180
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vf", f"fps=30,{M.framing(w, OW, OH, frames=30)}",
                              "-frames:v", "30", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        fr = np.frombuffer(raw, np.uint8).reshape(-1, OH, OW)
        self.assertEqual(len(fr), 30)
        dot = M.state(cx=205 / W, cy=105 / H)
        for idx, side in ((0, "head"), (29, "tail")):
            ys, xs = np.nonzero(fr[idx] > 150)
            want = M.shown(dot, w[f"zoom_{side}"], w[f"center_{side}"])
            self.assertAlmostEqual(xs.mean() / OW, want[M.CX], delta=0.015, msg=side)
            self.assertAlmostEqual(ys.mean() / OH, want[M.CY], delta=0.02, msg=side)

    def test_best_path_picks_the_cheap_chain(self):
        C = np.full((6, 6), 3.0)
        np.fill_diagonal(C, np.inf)
        for a, b in [(4, 1), (1, 5), (5, 2)]:          # 4 -> 1 -> 5 -> 2 is the only good chain
            C[a, b] = 0.1
        self.assertEqual(M.best_path(C, [0] * 6, 4), [4, 1, 5, 2])
        self.assertEqual(sorted(M.best_path(C, [0] * 6, 0 or 6)), list(range(6)))

    def test_speed_plan_matches_speeds(self):
        slow = {"head": M.state(0.2, 0), "tail": M.state(0.2, 0)}
        fast = {"head": M.state(0.4, 0), "tail": M.state(0.4, 0)}
        sp = M.speed_plan([slow, fast])
        self.assertAlmostEqual(sp[1] * 0.4, sp[0] * 0.2, delta=0.05)   # speeds meet at the cut
        self.assertAlmostEqual(math.log(sp[0]) + math.log(sp[1]), 0.0, places=2)  # no drift: centred on 1x
        chain = M.speed_plan([slow, fast, slow, fast, slow, fast])
        self.assertTrue(all(0.6 <= v <= 1.8 for v in chain))
        self.assertLess(max(chain) / min(chain), 2.6)     # no compounding
        zoomed = M.speed_plan([slow, dict(slow, zoom_head=2.0)])               # zoom doubles on-screen speed
        self.assertAlmostEqual(zoomed[1] * 0.4, zoomed[0] * 0.2, delta=0.05)

    def test_end_to_end_render(self):
        work = self.tmp / "w5"
        out = self.tmp / "motion.mp4"
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "mc_motion.py"), str(self.right), str(self.small_right),
                            str(self.down), str(self.still), "--work", "w5", "--out", "motion.mp4", "--aspect", "16:9", "--bpm", "120",
                            "--match-speed"], capture_output=True, text=True, cwd=self.tmp)  # relative paths, as people type them
        self.assertEqual(r.returncode, 0, r.stderr)
        check = json.loads((work / "motion.check.json").read_text())
        self.assertEqual(len(check["shots"]), 3)
        self.assertEqual(len(check["dropped"]), 1)                       # the still clip
        self.assertEqual(len(check["cuts"]), 2)
        self.assertAlmostEqual(check["duration_s"], 3.0, places=1)
        self.assertTrue((work / "motion_cuts.jpg").exists())
        self.assertTrue((work / "sources.md").exists())
        self.assertTrue(out.with_suffix(".xml").exists())
        self.assertEqual(len(list((work / "shots").glob("*.mp4"))), 3)
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                                   capture_output=True, text=True).stdout)
        self.assertAlmostEqual(dur, 3.0, places=1)


if __name__ == "__main__":
    unittest.main()

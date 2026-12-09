"""Run: python3 -m unittest discover -s tests -v   (standard library only)"""
import importlib.util
import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import supercut_lib as L  # noqa: E402


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fixture():
    d = json.loads((ROOT / "tests/fixtures/fix1.words.json").read_text())
    d["sentences"] = L.build_sentences(d["words"])
    return d


class Sentences(unittest.TestCase):
    def test_split_on_terminal_punctuation(self):
        d = fixture()
        self.assertEqual(len(d["sentences"]), 7)
        self.assertTrue(d["sentences"][1]["text"].startswith("That is not a threat"))

    def test_every_word_in_exactly_one_sentence(self):
        d = fixture()
        covered = [i for s in d["sentences"] for i in range(s["i0"], s["i1"] + 1)]
        self.assertEqual(covered, list(range(len(d["words"]))))


class CaptionsMatchTranscript(unittest.TestCase):
    """The hard rule: captions are the source words verbatim, in order, per clip. Nothing spliced, nothing dropped."""

    def test_clip_words_equal_source_words(self):
        d = fixture()
        cursor = 0.0
        for s in (d["sentences"][1], d["sentences"][5]):  # "That is not a threat by itself." / "I am not worried about the technology."
            src = d["words"][s["i0"]:s["i1"] + 1]
            out = L.clip_words(src, 0.12, src[0]["start"] - 0.1, cursor)
            self.assertEqual([w["text"] for w in out], [w["text"] for w in src])
            self.assertEqual(" ".join(w["text"] for w in out), s["text"])
            self.assertGreaterEqual(out[0]["startMs"], cursor * 1000)
            self.assertLess(out[0]["startMs"], cursor * 1000 + 300)  # clip-relative, shifted to the cursor
            self.assertTrue(all(a["endMs"] <= b["startMs"] + 1 for a, b in zip(out, out[1:])))
            cursor += 5.0

    def test_negation_is_kept(self):
        d = fixture()
        s = d["sentences"][5]
        out = L.clip_words(d["words"][s["i0"]:s["i1"] + 1], 0, 0, 0)
        self.assertIn("not", [w["text"] for w in out])

    def test_render_words_are_the_planned_words(self):
        render = load("render")
        d = fixture()
        s = d["sentences"][1]
        src = d["words"][s["i0"]:s["i1"] + 1]
        t = {"title_s": 2.4, "end_s": 2.4, "duration": 5.0, "fps": 30, "width": 1920, "height": 1080,
             "clips": [{"words": L.clip_words(src, 0, src[0]["start"], 0)}]}
        cw = render.caption_words(t)
        self.assertEqual([w["text"] for w in cw["words"]], [w["text"] for w in src])
        self.assertGreaterEqual(cw["words"][0]["startMs"], 2400)  # after the title card


class Edges(unittest.TestCase):
    def synth(self, speech, total=6.0, frame=0.01):
        env = [-70.0] * int(total / frame)
        for a, b in speech:
            for i in range(int(a / frame), int(b / frame)):
                env[i] = -20.0
        return env

    def test_cut_lands_in_silence_around_speech(self):
        # speech 2.0-4.0 s; whisper says the phrase is 2.2-4.4 (loose), neighbours at 1.0 and 5.0
        env = self.synth([(1.0, 1.4), (2.0, 4.0), (5.0, 5.5)])
        t_in, t_out, onset, off = L.refine_edges(env, 2.2, 4.4, 1.4, 5.0)
        self.assertAlmostEqual(onset, 2.0, delta=0.02)
        self.assertAlmostEqual(off, 4.0, delta=0.02)
        self.assertLess(t_in, 2.0)
        self.assertGreater(t_in, 1.4)
        self.assertGreater(t_out, 4.0)
        self.assertLess(t_out, 5.0)
        self.assertLess(L.db_at(env, t_in, span=0.0), -60)
        self.assertLess(L.db_at(env, t_out, span=0.0), -60)

    def test_no_leak_when_next_word_is_close(self):
        env = self.synth([(2.0, 4.0), (4.05, 4.6)])  # next word starts 50 ms after
        t_in, t_out, _, _ = L.refine_edges(env, 2.0, 4.0, 1.0, 4.05)
        self.assertLessEqual(t_out, 4.05)

    def test_align_shift_finds_offset_and_ratio(self):
        d = fixture()
        src = d["words"][:6]
        seg = [{**w, "start": w["start"] + 0.5, "end": w["end"] + 0.5} for w in src]
        shift, ratio = L.align_shift(src, seg)
        self.assertAlmostEqual(shift, 0.5, places=3)
        self.assertEqual(ratio, 1.0)
        shift, ratio = L.align_shift(src, [{"text": "completely", "start": 0, "end": 1}])
        self.assertLess(ratio, 0.5)


class FindMoments(unittest.TestCase):
    def test_flags(self):
        fm = load("find-moments")
        self.assertTrue(fm.NEG.search("I am not worried"))
        self.assertTrue(fm.ASKING.search("What do you think?"))
        self.assertGreater(fm.score("I think AGI will be a big deal.", ["agi"], 10, 5, 24),
                           fm.score("Do you think AGI is coming?", ["agi"], 10, 5, 24))
        self.assertEqual(fm.score("nothing here", ["agi"], 10, 5, 24), 0.0)


class Search(unittest.TestCase):
    def test_dupes_and_primary_score(self):
        s = load("search")
        c = [{"id": "a", "title": "Sam Altman on AGI - full interview", "channel": "Big Podcast", "duration": 3000, "views": 900000},
             {"id": "b", "title": "Sam Altman on AGI full interview", "channel": "Clips Channel", "duration": 3001, "views": 1000},
             {"id": "c", "title": "Sam Altman REACTION compilation shorts", "channel": "x", "duration": 60, "views": 5}]
        for x in c:
            x["primary_score"] = s.primary_score(x, "Sam Altman")
        out = s.mark_dupes(c)
        by = {x["id"]: x for x in out}
        self.assertEqual(by["b"].get("dupe_of"), "a")
        self.assertNotIn("dupe_of", by["a"])
        self.assertLess(by["c"]["primary_score"], 0)


class Labels(unittest.TestCase):
    def test_label(self):
        self.assertEqual(L.label_for({"channel": "TED", "date": "2025-04-12"}), "TED · Apr 2025")
        self.assertEqual(L.label_for({"channel": "TED", "date": ""}), "TED")


if __name__ == "__main__":
    unittest.main()

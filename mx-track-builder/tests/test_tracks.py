"""Run: python -m unittest discover -s tests   (from the plugin folder)

Builds both examples and checks that broken track files are caught. Needs the two source
tracks installed; those tests are skipped without them.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import yaml
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from mxslib import game, measure  # noqa: E402
from mxslib.build import MARK, build  # noqa: E402
from mxslib.check import check  # noqa: E402
from mxslib.layout import SpecError, Track, game_dir  # noqa: E402
from mxslib.shapes import PRESETS, Item, expand  # noqa: E402

EX = {k: os.path.join(ROOT, "examples", f) for k, f in (("sx", "baker-sx.yaml"), ("mx", "outdoor.yaml"), ("angled", "angled-sx.yaml"))}
HAVE = {"sx": os.path.isdir(os.path.join(game_dir(), "26BHFSXRd1Miami")),
        "mx": os.path.isdir(os.path.join(game_dir(), "oakhill2025"))}
# terrain of the BakerSX the rider tuned
BAKER_TERRAIN = "6e2e8dfbced09e48cb3128542d070996737b5898f7d4d648e7daab6deb560cca"


def load(kind):
    with open(EX[kind], encoding="utf-8") as f:
        return yaml.safe_load(f)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def spec(self, d):
        p = os.path.join(self.dir, "t.yaml")
        with open(p, "w", encoding="utf-8") as f:
            yaml.safe_dump(d, f)
        return p

    def problems(self, d):
        p = self.spec(d)
        build(p, self.dir)
        return " | ".join(check(p, self.dir)[0])


class Layout(Base):
    def bad(self, d, text):
        with self.assertRaises(SpecError) as e:
            Track(self.spec(d))
        self.assertIn(text, str(e.exception))

    def test_bad_files_explain_themselves(self):
        d = load("sx"); d["name"] = "../oops"; self.bad(d, "name must be")
        d = load("sx"); d["type"] = "enduro"; self.bad(d, "type must be")
        d = load("sx"); d["lanes"][5]["features"][0]["shape"] = "quad"; self.bad(d, "unknown shape")
        d = load("sx"); d["lanes"][5]["features"][0]["heigth"] = 3; self.bad(d, "does not take")
        d = load("sx"); d["lanes"][2]["from"] = [217, 330]; self.bad(d, "level with each other")
        d = load("mx"); d["straights"][6]["corner"] = [1652, 880]; self.bad(d, "part of a hairpin")
        d = load("mx"); d["finish"]["at"] = 5000; self.bad(d, "past the end")

    def test_hairpin_merges_two_corners(self):
        t = Track(EX["mx"])
        self.assertEqual(sum(tn.hairpin for tn in t.turns), 3)
        self.assertNotIn(2, t.raw_to_leg)            # the short piece inside the hairpin

    def test_whoops_expand(self):
        its = [i for leg in Track(EX["sx"]).legs for i in leg.items if i.name == "whoop"]
        self.assertEqual([i.params["height"] for i in its], [1.3, 1.9] + [2.3] * 9 + [1.9])


class Shapes(unittest.TestCase):
    """A rider called the first version's jumps flat on top, rough in between and photoshopped in."""
    # sharpest top on real tracks is about 0.13 (sx) and 0.05 (mx); lips are sharper on purpose
    LIMIT = {"sx": 0.2, "mx": 0.1}

    def bend(self, item, step=0.25):
        s = np.arange(-5, item.length + 5, step)
        return np.gradient(np.gradient(item.f(s), step), step)

    def test_no_flat_spots_or_kinks(self):
        for kind, shapes in PRESETS.items():
            for name, p in shapes.items():
                it = Item(name, 0, p)
                c = self.bend(it)
                with self.subTest(kind=kind, shape=name):
                    self.assertAlmostEqual(float(it.f(it.length)), 0, 2)
                    if name not in ("lip", "triple_lip"):
                        self.assertLess(-c.min(), self.LIMIT[kind])
                    if p["type"] == "jump":
                        self.assertLess(np.abs(np.diff(c)).max(), 0.09)         # the bend never changes suddenly
                        s = np.arange(0, it.length, 0.05)
                        self.assertLess((it.f(s) > it.f(s).max() - 0.005).sum() * 0.05, 1.5)

    def test_low_and_steep_jumps_still_close(self):
        for h in (0.5, 1.5, 3, 12):
            for up in (8, 20, 40):
                it = Item("x", 0, dict(type="jump", height=h, up=up, top=14, down=15, ease_in=14, ease_out=16))
                self.assertAlmostEqual(it.crest()[2], h, 1)
                self.assertAlmostEqual(float(it.f(it.length)), 0, 2)

    def test_rhythm_spaces_evenly(self):
        its = expand([{"rhythm": ["single", "table", {"shape": "single", "height": 3}], "at": 4, "gap": 2}], "sx", PRESETS["sx"])
        self.assertEqual([round(b.at - a.end, 6) for a, b in zip(its, its[1:])], [2, 2])


@unittest.skipUnless(HAVE["sx"], "26BHFSXRd1Miami is not installed")
class Supercross(Base):
    def test_example_builds_clean_and_unchanged(self):
        _, out, _ = build(EX["sx"], self.dir)
        self.assertEqual(check(EX["sx"], self.dir)[0], [])
        px = np.array(Image.open(os.path.join(out, "terrain.png"))).astype("<u2")
        self.assertEqual(hashlib.sha256(px.tobytes()).hexdigest(), BAKER_TERRAIN)

    def test_angled_lanes_build_clean(self):
        self.assertEqual(self.problems(load("angled")), "")

    def test_steep_whoops_are_caught(self):
        d = load("sx"); d["lanes"][4]["features"] = [{"whoops": 12, "at": 18, "height": 3.6, "spacing": 19}]
        self.assertIn("cannot be skimmed", self.problems(d))

    def test_overlap_and_overrun_are_caught(self):
        d = load("sx"); d["lanes"][5]["features"][1]["at"] = 20; d["lanes"][0]["features"][0]["at"] = 60
        p = self.problems(d)
        self.assertIn("overlaps", p)
        self.assertIn("past the end", p)

    def test_finish_run_leaves_the_start_open(self):
        d = load("sx")
        for p in d["start"]["path"][-3:]:            # start lane closer to the run from the finish
            p[1] -= 8
            p[2] += 4
        self.assertNotIn("riding line", self.problems(d))

    def test_narrow_start_is_caught(self):
        d = load("sx"); d["start"]["path"][0][2] = 20
        self.assertIn("narrower than its 22 gates", self.problems(d))


@unittest.skipUnless(HAVE["mx"], "oakhill2025 is not installed")
class Outdoor(Base):
    def test_example_builds_clean(self):
        build(EX["mx"], self.dir)
        self.assertEqual(check(EX["mx"], self.dir)[0], [])

    def test_finish_banner_stands_across_the_track(self):
        t, out, _ = build(EX["mx"], self.dir)
        with open(os.path.join(out, "statues")) as f:
            rot = next(float(l.split("] ")[1].split()[0]) for l in f if "finishbanner" in l)
        leg = t.legs[t.finish_leg]                   # the model is wide along its own z axis
        self.assertAlmostEqual(np.sin(rot) * leg.ux + np.cos(rot) * leg.uz, 0, 4)

    def test_close_lanes_are_caught(self):
        d = load("mx")
        d["straights"][2]["corner"][0] = d["straights"][1]["corner"][0] = 1400
        d["straights"][3]["corner"][0] = d["straights"][4]["corner"][0] = 1360
        for i in (0, 1, 2, 3):
            d["straights"][i]["radius"] = 20
        self.assertIn("ft apart", self.problems(d))


class Packaging(unittest.TestCase):
    def test_claude_and_codex_manifests_agree(self):
        def load(*parts):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
                return json.load(f)
        a, b = load(".claude-plugin", "plugin.json"), load(".codex-plugin", "plugin.json")
        for k in ("name", "version", "description", "license", "repository"):
            self.assertEqual(a[k], b[k], k)


class Safety(Base):
    def fake(self, name, marked):
        p = os.path.join(self.dir, name)
        os.makedirs(p)
        with open(os.path.join(p, "desc"), "w") as f:
            f.write("mine")
        if marked:
            open(os.path.join(p, MARK), "w").close()
        return p

    def test_never_replaces_someone_elses_track(self):
        built = self.fake("T", True)
        root = os.path.join(self.dir, "game")
        os.makedirs(os.path.join(root, "T"))
        with mock.patch.dict(os.environ, MXS_DIR=root):
            with self.assertRaises(SpecError):
                game.install(built)
            self.assertEqual(os.listdir(os.path.join(root, "T")), [])
            game.install(built, adopt=True)
            lap = os.path.join(root, "T", "lastlap.mxdemo")
            open(lap, "w").close()
            game.install(built)
            self.assertTrue(os.path.exists(lap))     # lap recordings survive
            self.assertEqual(game.verify(built), [])
            with open(os.path.join(root, "T", "desc"), "w") as f:
                f.write("edited in the game")
            with self.assertRaises(SpecError):       # editor changes are not wiped silently
                game.install(built)
            game.install(built, overwrite_edits=True)
            self.assertEqual(game.verify(built), [])

    def test_build_refuses_a_folder_it_did_not_make(self):
        d = load("sx"); d["name"] = "Mine"
        self.fake("Mine", False)
        if HAVE["sx"]:
            with self.assertRaises(SpecError):
                build(self.spec(d), self.dir)

    def test_leaves_an_open_game_alone(self):
        with mock.patch.object(game, "running", return_value=True), mock.patch.object(game.subprocess, "Popen") as start:
            with self.assertRaises(SpecError):
                game.loadtest("BakerSX")
            start.assert_not_called()

    def test_whoop_slope(self):
        self.assertAlmostEqual(measure.whoop_face(1.75, 19), 16.1, 1)


if __name__ == "__main__":
    unittest.main()

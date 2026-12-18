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

    def test_wear_roughs_up_corners_and_spares_jumps(self):
        from mxslib import terrain
        d = load("sx"); d["wear"] = {"bumps": 1, "ruts": 1}
        self.assertEqual(self.problems(d), "")
        tr = Track(self.spec(d))
        W, J = terrain.wear(tr), terrain.obstacles(tr, berms=False)
        self.assertGreater(W.max(), 0.15)
        self.assertLess(W.min(), -0.3)
        self.assertLess(np.abs(W[J > 0.5]).max(), 0.01)
        d["wear"] = {"bumps": 5}
        with self.assertRaises(SpecError):
            Track(self.spec(d))

    def test_gate_skin_repaints_the_starting_gates(self):
        os.makedirs(os.path.join(self.dir, "art"))
        Image.new("RGBA", (64, 64), (255, 0, 160, 255)).save(os.path.join(self.dir, "art", "g.png"))
        d = load("sx"); d["art"] = {"folder": "art", "skins": {"gate": "g.png"}}
        self.assertEqual(self.problems(d), "")
        with open(os.path.join(self.dir, d["name"], "timing_gates"), encoding="latin-1") as h:
            gates = [l for l in h if "startgate.shp" in l]
        self.assertTrue(gates)
        self.assertTrue(all(f"@{d['name']}/art-g.png" in l for l in gates))

    def test_drop_props_leaves_a_stadium_prop_out(self):
        d = load("sx"); d["dress"] = dict(d.get("dress") or {}, drop_props=["FSX"])
        self.problems(d)
        with open(os.path.join(self.dir, d["name"], "statues"), encoding="latin-1") as h:
            self.assertNotRegex(h.read(), r"(?i)/FSX\.jm")

    def test_own_assets_leaves_no_borrowed_references(self):
        d = load("sx"); d["own_assets"] = True
        self.assertEqual(self.problems(d), "")
        out = os.path.join(self.dir, d["name"])
        src = json.load(open(os.path.join(ROOT, "packs", "miami-sx.json")))["track"]
        for f in ("statues", "decals", "billboards", "timing_gates", "tileinfo"):
            with open(os.path.join(out, f), encoding="latin-1") as h:
                self.assertNotIn("@" + src.lower() + "/", h.read().lower(), f)
        self.assertTrue(any(f.startswith("own-") for f in os.listdir(out)))

    def test_run_into_corner_carries_a_jump_past_the_end(self):
        d = load("sx"); d["lanes"][0]["features"] = [{"shape": "single", "at": 0}]
        L = Track(self.spec(d)).legs[0].L
        d["lanes"][0]["features"][0]["at"] = L - 20      # crest near the end, landing past it
        self.assertIn("past the end", self.problems(d))
        d["lanes"][0]["run_into_corner"] = 20
        self.assertNotIn("past the end", self.problems(d))
        leg = Track(self.spec(d)).legs[0]
        H = measure.Installed(os.path.join(self.dir, d["name"])).heights()
        from mxslib import terrain
        x, z = leg.at(leg.L + 6)
        self.assertGreater(float(terrain.sample(H, Track(self.spec(d)).scale, np.array([x]), np.array([z]))[0]), 0.5)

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


@unittest.skipUnless(HAVE["mx"], "oakhill2025 is not installed")
class Artwork(Base):
    def track(self, art, size=(64, 64)):
        os.makedirs(os.path.join(self.dir, "pics"), exist_ok=True)
        Image.new("RGBA", size, "red").save(os.path.join(self.dir, "pics", "a.png"))
        return self.spec(dict(load("mx"), art=dict(art, folder="pics")))

    def test_skins_and_paint_reach_the_track(self):
        p = self.track({"skins": {"banner": ["a.png"], "finish": "a.png"},
                        "paint": [{"image": "a.png", "xz": [1000, 700], "size": 100},
                                  {"image": "a.png", "straight": 1, "at": 80, "size": 20}]})
        t, out, _ = build(p, self.dir)
        self.assertEqual(check(p, self.dir)[0], [])
        with open(os.path.join(out, "statues")) as f:
            props = f.read()
        self.assertNotIn("banner-thor", props)
        self.assertIn(f"finishbanner.jm @{t.name}/art-a.png", props)
        with open(os.path.join(out, "decals")) as f:
            x, z, a = map(float, f.read().splitlines()[-1].replace("[", "").replace("]", "").split()[:3])
        leg = t.legs[0]
        self.assertAlmostEqual(x, leg.at(80)[0], 3)
        self.assertAlmostEqual(-np.sin(a), leg.ux, 4)    # the top of the picture points the way you ride
        self.assertAlmostEqual(-np.cos(a), leg.uz, 4)

    def test_own_models_sky_and_ground(self):
        self.track({})
        pics = os.path.join(self.dir, "pics")
        with open(os.path.join(pics, "m.jm"), "w") as f:
            f.write("JM1\n0 0 0 0 0\n3 1\n" + "0 0 0 0 1 0 0 0\n" * 3 + "0\n1\n2\n")
        with open(os.path.join(pics, "light.txt"), "w") as f:
            f.write("sun_vector [ 0 1 0 ]\nsun_color [ 1 1 1 ]\nambient [ 0.2 0.2 0.2 ]\nsky_n @art/a.png\n")
        prop = {"model": "m.jm", "texture": "a.png"}
        d = load("mx")
        d["ground"] = dict(d.get("ground") or {}, grid={"colour": "#00ffff"}, glow={"colour": "#ff00ff"})
        d["art"] = {"folder": "pics", "lighting": "light.txt", "skins": {"finish": prop}, "edge": [dict(prop, every=200)],
                    "props": [dict(prop, xz=[1000, 700], y=5), dict(prop, straight=1, at=10, count=3, every=20)]}
        p = self.spec(d)
        t, out, _ = build(p, self.dir)
        self.assertEqual(check(p, self.dir)[0], [])
        with open(os.path.join(out, "lighting")) as f:
            self.assertIn(f"sky_n @{t.name}/art-a.png", f.read())
        with open(os.path.join(out, "statues")) as f:
            own = [q for q in f.read().splitlines() if f"@{t.name}/art-m.jm @{t.name}/art-a.png null" in q]
        self.assertGreater(len(own), 5 + 10)
        self.assertTrue(any(q.startswith("[1000.000000 5.000000 700.000000]") for q in own))
        self.assertTrue(os.path.exists(os.path.join(out, "art-m.jm")))

    def test_props_stay_within_half_a_turn(self):
        """The game draws a prop the wrong way round when its angle is past pi: a finish arch stood sideways."""
        for name in ("sx", "mx"):
            _, out, _ = build(self.spec(load(name)), self.dir)
            with open(os.path.join(out, "statues")) as f:
                for q in f.read().splitlines():
                    if q.startswith("["):
                        self.assertLessEqual(abs(float(q.split("]")[1].split()[0])), np.pi + 1e-5, q)

    def test_bad_art_explains_itself(self):
        spot = {"image": "a.png", "xz": [1000, 700], "size": 100}
        for art, size, text in (({"paint": [spot]}, (60, 60), "each side must be"),
                                ({"paint": [spot]}, (64, 128), "must be square"),
                                ({"paint": [dict(spot, image="b.png")]}, (64, 64), "does not exist"),
                                ({"skins": {"bannner": "a.png"}}, (64, 64), "no prop called"),
                                ({"paint": [dict(spot, sise=4)]}, (64, 64), "does not take"),
                                ({"props": [{"texture": "a.png", "xz": [9, 9]}]}, (64, 64), "needs model"),
                                ({"props": [{"model": "no.jm", "texture": "a.png", "xz": [9, 9]}]}, (64, 64), "does not exist")):
            with self.subTest(text), self.assertRaises(SpecError) as e:
                Track(self.track(art, size))
            self.assertIn(text, str(e.exception))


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
            lap, old = (os.path.join(root, "T", f) for f in ("lastlap.mxdemo", "art-old.png"))
            for f in (lap, old):
                open(f, "w").close()
            game.install(built)
            self.assertFalse(os.path.exists(old))    # artwork dropped from the track goes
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

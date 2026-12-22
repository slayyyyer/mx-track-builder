"""Run: python -m unittest discover -s tests   (from the plugin folder)

Builds both examples and checks that broken track files are caught. Needs the two source
tracks installed; those tests are skipped without them.
"""
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np
import yaml
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from mxslib import game, measure  # noqa: E402
from mxslib.build import MARK, build  # noqa: E402
from mxslib.check import check, close_pass  # noqa: E402
from mxslib.layout import SpecError, Track, game_dir  # noqa: E402
from mxslib.shapes import PRESETS, Item, expand  # noqa: E402

EX = {k: os.path.join(ROOT, "examples", f) for k, f in (("sx", "baker-sx.yaml"), ("mx", "outdoor.yaml"),
                                                       ("angled", "angled-sx.yaml"), ("flow", "flowing.yaml"))}
HAVE = {"sx": os.path.isdir(os.path.join(game_dir(), "26BHFSXRd1Miami")),
        "mx": os.path.isdir(os.path.join(game_dir(), "oakhill2025"))}
HAVE["flow"] = HAVE["mx"] and any(os.path.exists(os.path.join(game_dir(), "cj_dustbowl" + e)) for e in ("", ".saf"))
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

    def test_a_double_can_change_its_own_landing(self):
        its = expand([{"shape": "double", "at": 0, "gap": 66, "landing": {"height": 4.5, "down": 24}},
                      {"shape": "double", "at": 300, "gap": 66}], "mx", PRESETS["mx"])
        land = [i for i in its if i.name == "landing"]
        self.assertEqual([i.params["height"] for i in land], [4.5, PRESETS["mx"]["landing"]["height"]])
        self.assertEqual(land[0].params["down"], 24)
        self.assertAlmostEqual(land[0].crest()[0] - its[0].crest()[1], 66, 6)   # the gap still holds
        with self.assertRaises(SpecError):
            expand([{"shape": "double", "at": 0, "landing": {"heigth": 4}}], "mx", PRESETS["mx"])

    def test_rhythm_spaces_evenly(self):
        its = expand([{"rhythm": ["single", "table", {"shape": "single", "height": 3}], "at": 4, "gap": 2}], "sx", PRESETS["sx"])
        self.assertEqual([round(b.at - a.end, 6) for a, b in zip(its, its[1:])], [2, 2])


@unittest.skipUnless(HAVE["sx"], "26BHFSXRd1Miami is not installed")
class Corners(unittest.TestCase):
    """How a `line` lap rounds its points, and how hairpins and corners are counted."""
    def lap(self, P, R):
        from mxslib.flow import rounded
        X, q, apex, radii = rounded(np.array(P, float), R)
        return X, q, radii

    def test_a_radius_makes_that_corner_and_leaves_straights(self):
        _, q, radii = self.lap([[0, 0], [1000, 0], [1000, 600], [0, 600]], [40] * 4)
        np.testing.assert_allclose(radii, 40)
        self.assertAlmostEqual(q[-1], 3200 - 8 * 40 + 2 * np.pi * 40, delta=1)

    def test_without_a_radius_a_corner_sweeps_as_wide_as_it_can(self):
        _, q, radii = self.lap([[0, 0], [1000, 0], [1000, 600], [0, 600]], [None] * 4)
        np.testing.assert_allclose(radii, 300)       # half the short side either way
        self.assertAlmostEqual(q[-1], 3200 - 8 * 300 + 2 * np.pi * 300, delta=1)

    def test_corners_with_too_little_room_explain_themselves(self):
        with self.assertRaises(SpecError) as e:
            self.lap([[0, 0], [1000, 0], [1000, 100], [0, 100]], [60] * 4)
        self.assertIn("their corners need 120 ft of the 100 ft", str(e.exception))
        with self.assertRaises(SpecError) as e:
            self.lap([[0, 0], [1000, 0], [100, 60], [-200, 300]], [None, 40, None, None])
        self.assertIn("ft of run on each side", str(e.exception))

    def test_hairpins_and_corners_are_counted_once(self):
        def count(P, R):
            X, q, _ = self.lap(P, R)
            X, s = np.vstack([X, X[:1]]), np.arange(0, q[-1], 1.0)   # q runs on back to the first point
            P = np.c_[np.interp(s, q, X[:, 0]), np.interp(s, q, X[:, 1])]
            return measure.turns(P, 200, np.radians(150)), measure.turns(P, 120, np.radians(90))
        self.assertEqual(count([[0, 0], [1000, 0], [1000, 60], [0, 60]], [30] * 4), (2, 2))   # two 180s
        self.assertEqual(count([[0, 0], [1000, 0], [1000, 600], [0, 600]], [40] * 4), (0, 4))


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
        with open(os.path.join(ROOT, "packs", "miami-sx.json")) as f:
            src = json.load(f)["track"]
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
        bad, notes = check(EX["mx"], self.dir)
        self.assertEqual(bad, [])
        rides = [n for n in notes if "lands on the landing at" in n]
        self.assertGreaterEqual(len(rides), 8, notes)  # each double, triple, table and step-up is ridden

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


@unittest.skipUnless(HAVE["flow"], "cj_dustbowl and oakhill2025 are not both installed")
class Flowing(Base):
    def test_example_has_hairpins_and_bends(self):
        c = Track(EX["flow"]).curve
        f = c.shape()
        self.assertGreaterEqual(f["hairpins"], 3)
        self.assertTrue(0.23 < f["straight"] < 0.52 and f["longest"] > 300, f)
        self.assertLess(min(c.radius), 35)
        c.sketch(Track(EX["flow"]), os.path.join(self.dir, "sketch.png"))
        with Image.open(os.path.join(self.dir, "sketch.png")) as im:
            self.assertEqual(im.size, (1000, 1000))

    def test_soft_inside_smooths_the_inside_edge_of_ruts(self):
        from mxslib import terrain
        d = load("flow")
        d["wear"] = {"bumps": 0, "ruts": 1}
        plain = terrain.wear(Track(self.spec(d)))
        d["wear"]["soft_inside"] = 0                  # off: exactly the ruts every other track has
        self.assertTrue(np.array_equal(plain, terrain.wear(Track(self.spec(d)))))
        d["wear"]["soft_inside"] = 1
        soft = terrain.wear(Track(self.spec(d)))
        self.assertLess(np.clip(soft, 0, None).sum(), 0.75 * np.clip(plain, 0, None).sum())   # the inside lips go
        self.assertAlmostEqual(soft.min(), plain.min(), delta=0.05)                            # as deep as before
        d["wear"]["soft_inside"] = 2
        with self.assertRaises(SpecError):
            Track(self.spec(d))

    def test_gates_keep_to_the_lap_round_hairpins(self):
        from mxslib.build import checkpoints
        t = Track(EX["flow"])
        c = t.curve
        cps, _, normal = checkpoints(t)
        G = np.array([cps[g] for g in normal])
        P, D = G[:, 1:3], G[:, 3:5] / G[:, [0]]
        near = c.s[((c.P[None] - P[:, None]) ** 2).sum(-1).argmin(1)]
        o = np.argsort(c.project(P[:, 0], P[:, 1], near)[0])
        P, D = P[o], D[o]
        line = []
        for a, b, u, v in zip(P, np.roll(P, -1, 0), D, np.roll(D, -1, 0)):   # the curve `compare` draws through them
            l, q = np.hypot(*(b - a)), np.linspace(0, 1, 40)[:, None]
            line.append((2 * q ** 3 - 3 * q ** 2 + 1) * a + (q ** 3 - 2 * q ** 2 + q) * u * l
                        + (-2 * q ** 3 + 3 * q ** 2) * b + (q ** 3 - q ** 2) * v * l)
        L = np.vstack(line)
        far = np.sqrt(((L[:, None] - c.P[None, ::3]) ** 2).sum(-1).min(1)).max()
        self.assertLess(far, 4)                       # with a gate every 85 ft it cut 11 ft inside a hairpin
        self.assertLess(len(P), 110)                  # no more gates than real tracks use

    def test_banners_thin_out(self):
        from mxslib import dress
        def banners(setting):
            d = load("flow")
            if setting is not None:
                d["dress"]["banners"] = setting
            t, got = Track(self.spec(d)), []
            dress.flow_edges(t, lambda x, z, ang, role, tex=None: got.append(role), ["a"])
            return got.count("banner")
        full = banners(None)
        self.assertGreater(full, 8)
        self.assertEqual(banners({"count": 4}), full)
        self.assertLess(banners({"every": 2, "count": 3}), full * 0.5)
        self.assertEqual(banners("none"), 0)
        self.assertEqual(banners({"count": 0}), 0)
        with self.assertRaises(SpecError):
            banners({"every": 0})

    def test_bad_points_explain_themselves(self):
        def bad(change, text):
            d = load("flow"); change(d["line"])
            with self.assertRaises(SpecError) as e:
                Track(self.spec(d))
            self.assertIn(text, str(e.exception))
        bad(lambda L: L[4].update(radius=10), "radius")
        bad(lambda L: L[4].update(xz=L[5]["xz"]), "apart")
        bad(lambda L: L[4].update(color="red"), "does not take")

    def test_distance_along_the_lap_runs_on_smoothly(self):
        c = Track(EX["flow"]).curve
        s = np.arange(0, c.lap, 5.0)
        for side in (-15.0, 0.0, 15.0):
            x, z = c.at(s, side)
            s2, l = c.project(x, z, s + 4)
            ds = (s2 - s + c.lap / 2) % c.lap - c.lap / 2
            self.assertLess(np.abs(ds).max(), 0.5, side)
            self.assertLess(np.abs(l - side).max(), 0.5, side)

    def test_example_builds_clean_on_its_own_assets(self):
        d = load("flow"); d["own_assets"] = True
        p = self.spec(d)
        build(p, self.dir)
        bad, notes = check(p, self.dir)
        self.assertEqual(bad, [])
        self.assertTrue(any("lands on the landing at" in n for n in notes), notes)
        out = os.path.join(self.dir, d["name"])
        for f in ("statues", "decals", "billboards", "timing_gates", "tileinfo"):
            with open(os.path.join(out, f), encoding="latin-1") as h:
                text = h.read().lower()
            for src in ("@cj_dustbowl/", "@oakhill2025/"):
                self.assertNotIn(src, text, f)
        own = [f for f in os.listdir(out) if f.startswith("own-")]
        self.assertTrue(any("_lod" in f for f in own))           # models bring their distance versions
        self.assertTrue(any(f.endswith("_tnorm.png") or f.endswith("_norm.png") for f in own))
        c = measure.character(out)
        self.assertGreaterEqual(c["hairpins"] * c["lap"] / 1000, 3)
        self.assertEqual(measure.difference(c, c), 0)

    def test_close_lanes_are_caught(self):
        d = load("flow")
        L = {p["name"]: p for p in d["line"]}
        L["Top hairpin two"]["radius"] = L["Top hairpin two exit"]["radius"] = 22
        L["Top hairpin two exit"]["xz"] = [656, 140]          # lanes 44 ft apart on the way back down
        L["Ridge"]["xz"] = [656, 420]
        self.assertIsNone(close_pass(Track(EX["flow"])))
        near = close_pass(Track(self.spec(d)))
        self.assertAlmostEqual(near[0], 44, delta=2)
        self.assertAlmostEqual(near[1], 58, delta=1)


@unittest.skipUnless(HAVE["mx"], "oakhill2025 is not installed")
class Rework(Base):
    """A new lap on the ground and among the scenery of an older track."""
    LINE = [dict(xz=[300, 300], radius=60), dict(xz=[900, 300], radius=60), dict(xz=[900, 900], radius=60, berm=0),
            dict(xz=[300, 900], radius=60)]

    def old(self):
        """An older track beside the new track file: a hill off the lap, and an 8 ft jump the new lap runs over."""
        d = os.path.join(self.dir, "Old")
        os.makedirs(d)
        X, Z = np.meshgrid(np.arange(257) * 4.8, np.arange(257) * 4.8)
        H = 40 * np.exp(-((X - 600) ** 2 + (Z - 600) ** 2) / (2 * 90 ** 2)) \
            + 8 * np.exp(-((X - 600) / 11) ** 2) * (np.abs(Z - 300) < 32) + 5
        Image.fromarray(np.round(H / 60 * 65535).astype(np.uint16)).save(os.path.join(d, "terrain.png"))
        tree = "@oakhill2025/statue/trees/bigtrunk.jm @oakhill2025/statue/trees/bigtrunk.png null"
        stake = "@oakhill2025/statue/acerbis.stake.jm @oakhill2025/statue/acerbis.stake.png null"
        pic = "@oakhill2025/statue/banners/banner-RM.png"
        for f, text in {"terrain.hf": "7 4.8 0 60\n", "timing_gates": "",
                        "statues": f"[600.0 0.0 302.0] 0.5 {tree}\n[600.0 0.0 400.0] 0.5 {tree}\n[640.0 0.0 400.0] 0.5 {stake}\n",
                        "billboards": f"[700.0 -1.0 301.0] 50 0.5 {pic}\n[700.0 -1.0 420.0] 50 0.5 {pic}\n[720.0 0.0 326.0] 6 0.5 {pic}\n",
                        "decals": "[600.0 600.0] 1.5 100 1 @oakhill2025/decal/sand2.png\n"
                                  "[500.0 600.0] 1.5 100 1 @oakhill2025/decal/other.png\n"}.items():
            with open(os.path.join(d, f), "w") as h:
                h.write(text)
        return H

    def track(self, **base):
        return self.spec(dict(name="NewTest", type="mx", base=dict(dict(track="Old"), **base), line=self.LINE,
                              settings=dict(res=9, scale=1.2), ground=dict(rough=0), finish=dict(straight=2, at=100),
                              start=dict(path=[[1100, 1010, 84], [900, 980, 50], [700, 930, 30], [560, 900, 22]]),
                              dress=dict(trees=0, trees2=0, bushes=0, grass=0)))

    def test_ground_keeps_the_hills_and_loses_the_old_jumps(self):
        from mxslib import terrain
        H = self.old()
        raw = terrain.natural(Track(self.track(soften=0)))
        for x, z in ((600, 600), (480, 700), (24, 1200), (1228, 1228)):
            self.assertAlmostEqual(raw[int(z / 1.2), int(x / 1.2)], H[int(z / 4.8), int(x / 4.8)], delta=0.6)
        soft = terrain.natural(Track(self.track(soften=30)))
        self.assertGreater(soft[500, 500], 38)                 # the hill stands
        jump = soft[250, 450:550]
        self.assertLess(jump.max() - jump.min(), 3.5)          # an 8 ft jump is down to a swell
        self.assertGreater(raw[250, 450:550].max() - raw[250, 450:550].min(), 6.5)

    def test_scenery_stays_where_it_is_clear_of_the_new_lap(self):
        self.old()
        p = self.track(props=["bigtrunk"], billboards=True, decals=["sand2"])
        t, out, _ = build(p, self.dir)
        self.assertEqual(check(p, self.dir)[0], [])

        def read(name):
            with open(os.path.join(out, name)) as f:
                return f.read().splitlines()
        trees = [l for l in read("statues") if "bigtrunk" in l]
        self.assertEqual([l.split("]")[0] for l in trees], ["[600.0 0.0 400.0"])          # not the one on the lane
        self.assertFalse([l for l in read("statues") if l.startswith("[640.0")])          # nor what was not asked for
        self.assertEqual([l.split("]")[0] for l in read("billboards")], ["[700.0 -1.0 420.0", "[720.0 0.0 326.0"])
        paint = read("decals")
        self.assertIn("ground.png", paint[0])
        self.assertTrue(paint[1].startswith("[600.0 600.0] 1.5 100"))                     # under the new dirt
        self.assertFalse([l for l in paint if "other.png" in l])
        self.assertIn("lane.png", paint[2])          # the painted lane again, over the older ground pictures
        with Image.open(os.path.join(out, "lane.png")) as im:
            k = im.width / t.world
            seen = lambda x, z: im.getpixel((int(x * k), int(z * k)))[3]
            self.assertEqual(im.mode, "RGBA")
            self.assertGreater(seen(600, 300), 250)  # solid where you ride, clear where the older ground shows
            self.assertEqual(seen(600, 600), 0)

    def test_no_second_lane_picture_when_no_ground_pictures_are_kept(self):
        self.old()
        _, out, _ = build(self.track(), self.dir)
        self.assertFalse(os.path.exists(os.path.join(out, "lane.png")))
        with open(os.path.join(out, "decals")) as f:
            self.assertNotIn("lane.png", f.read())

    def test_bad_base_explains_itself(self):
        self.old()
        for base, text in ((dict(track="NoSuchTrack"), "NoSuchTrack"), (dict(sotfen=3), "does not take"),
                           (dict(soften=-1), "soften"), (dict(props=["nothing_like_this"]), "nothing_like_this")):
            with self.subTest(text), self.assertRaises(SpecError) as e:
                Track(self.track(**base))
            self.assertIn(text, str(e.exception))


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

    def test_a_picture_brings_its_bump_and_shine_maps(self):
        p = self.track({"dirt": "a.png"})
        for f in ("a_tnorm.png", "b_tnorm.png"):
            Image.new("RGB", (64, 64), "blue").save(os.path.join(self.dir, "pics", f))
        _, out, _ = build(p, self.dir)
        self.assertTrue(os.path.exists(os.path.join(out, "art-a_tnorm.png")))
        self.assertFalse(os.path.exists(os.path.join(out, "art-b_tnorm.png")))    # belongs to a picture not used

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
    def test_companions_travel_together(self):
        from mxslib.build import family
        self.assertEqual(family("trees/pine.jm"), family("trees/pine_lod1.50.jm"))
        for f in ("dirt_norm.png", "dirt_tspec.png", "dirt.png.info", "Dirt_Spec.PNG"):
            self.assertEqual(family("dirt.png"), family(f), f)
        self.assertNotEqual(family("pine.jm"), family("pine.png"))
        self.assertNotEqual(family("pine.png"), family("pine2.png"))

    def test_claude_and_codex_manifests_agree(self):
        def load(*parts):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
                return json.load(f)
        a, b = load(".claude-plugin", "plugin.json"), load(".codex-plugin", "plugin.json")
        for k in ("name", "version", "description", "license", "repository"):
            self.assertEqual(a[k], b[k], k)


class FakeGame:
    """Stands in for mx.exe and the clock: writes lastlog.txt as the game does, at the given seconds after it starts."""
    def __init__(self, log, script, start):
        self.log, self.script, self.t0, self.now, self.done, self.killed = log, script, start, start, 0, None

    def __call__(self, args, cwd=None):          # subprocess.Popen
        return self

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        if self.now - self.t0 > 600:
            raise AssertionError("loadtest was still waiting after 10 minutes")
        while self.done < len(self.script) and self.script[self.done][0] <= self.now - self.t0 and self.killed is None:
            at, line = self.script[self.done]
            with open(self.log, "w" if self.done == 0 else "a", encoding="latin-1") as f:   # a new run starts a new log
                f.write(f"[0:00:{at:05.2f}] {line}\n")
            self.done += 1

    def poll(self):
        return None if self.killed is None else 1

    def kill(self):
        self.killed = self.now - self.t0

    def wait(self, timeout=None):
        return 1


class Safety(Base):
    def load_with(self, script, stale=False):
        """game.loadtest against a FakeGame; `stale` leaves the log of an earlier run that did load."""
        root, exe = os.path.join(self.dir, "game"), os.path.join(self.dir, "mx.exe")
        os.makedirs(root)
        open(exe, "w").close()
        log = os.path.join(root, "lastlog.txt")
        g = FakeGame(log, script, time.time())
        if stale:
            with open(log, "w") as f:
                f.write("[0:00:09.00] Loading track script\n")
            os.utime(log, (g.t0 - 3600, g.t0 - 3600))
        with mock.patch.dict(os.environ, MXS_DIR=root, MXS_EXE=exe), mock.patch.object(game, "running", return_value=False), \
                mock.patch.object(game, "time", g), mock.patch.object(game.subprocess, "Popen", g):
            loaded, odd = game.loadtest("T")
        return loaded, odd, g

    def test_load_test_waits_for_a_heavy_track_to_finish_loading(self):
        # Baker Timber's 5,900 props kept the game loading for 27 s; a fixed 25 s wait called that DID NOT LOAD
        loaded, odd, g = self.load_with([(2, "Logfile opened"), (11, "Loading statues"), (27, "Loading track script")],
                                        stale=True)
        self.assertTrue(loaded)
        self.assertEqual(odd, [])
        self.assertGreaterEqual(g.killed, 27)        # kept open until it had loaded, whatever the old log said

    def test_load_test_still_reports_trouble_logged_just_after_loading(self):
        loaded, odd, g = self.load_with([(1, "Logfile opened"), (6, "Loading track script"),
                                         (8, "Error: cannot open foo.png")])
        self.assertTrue(loaded)
        self.assertEqual(odd, ["[0:00:08.00] Error: cannot open foo.png"])

    def test_load_test_gives_up_on_a_track_that_never_loads(self):
        loaded, odd, g = self.load_with([(1, "Logfile opened"), (3, "Loading statues")])
        self.assertFalse(loaded)
        self.assertIsNotNone(g.killed)               # and closes the game it opened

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

    def test_an_archive_is_read_when_its_folder_only_holds_recorded_laps(self):
        # the game keeps NAME/lastlap.mxdemo for a track that is only installed as NAME.saf
        from mxslib.saf import source_dir
        root = os.path.join(self.dir, "game")
        folder = os.path.join(root, "T")
        os.makedirs(folder)
        with open(os.path.join(root, "T.saf"), "wb") as f:
            f.write(b"3 T/desc\n-\nabc")
        open(os.path.join(folder, "lastlap.mxdemo"), "w").close()
        with mock.patch.dict(os.environ, MXS_DIR=root), mock.patch.object(tempfile, "tempdir", self.dir):
            with open(os.path.join(source_dir("T"), "desc")) as f:
                self.assertEqual(f.read(), "abc")
            open(os.path.join(folder, "desc"), "w").close()     # a folder with a track in it still wins
            self.assertEqual(source_dir("T"), folder)

    def test_track_archives_unpack_safely(self):
        from mxslib.saf import unpack
        p = os.path.join(self.dir, "t.saf")
        with open(p, "wb") as f:
            f.write(b"5 t/a.txt\n3 t/b/c.txt\n-\nhellobye")
        out = unpack(p, self.dir)
        with open(os.path.join(out, "t", "b", "c.txt")) as f:
            self.assertEqual(f.read(), "bye")
        for name in (b"../evil.txt", b"t/../../evil.txt", b"t\\..\\..\\evil.txt", b"C:/evil.txt", b"/evil.txt"):
            with open(p, "wb") as f:
                f.write(b"4 " + name + b"\n-\nevil")
            with self.assertRaises(SpecError, msg=name):
                unpack(p, self.dir)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.dir), "evil.txt")))

    def test_whoop_slope(self):
        self.assertAlmostEqual(measure.whoop_face(1.75, 19), 16.1, 1)


if __name__ == "__main__":
    unittest.main()

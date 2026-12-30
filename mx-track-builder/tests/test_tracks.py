"""Run: python -m unittest discover -s tests   (from the plugin folder)

Builds the examples and checks that broken track files are caught. Every test sees an empty game
folder, so none of them reads or needs the tracks you have installed.
"""
import hashlib
import json
import os
import re
import shutil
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
from mxslib import dress, game, measure, saf  # noqa: E402
from mxslib.build import MARK, build  # noqa: E402
from mxslib.check import check, close_pass, flights  # noqa: E402
from mxslib.layout import SpecError, Track  # noqa: E402
from mxslib.shapes import PRESETS, Item, expand, profile  # noqa: E402

EX = {k: os.path.join(ROOT, "examples", f) for k, f in (("sx", "baker-sx.yaml"), ("mx", "outdoor.yaml"),
                                                       ("angled", "angled-sx.yaml"), ("flow", "flowing.yaml"))}
# terrain of the BakerSX the rider tuned
BAKER_TERRAIN = "03d1cf36efbe1d66b3ba0be06b9bef859be9779e63dbeb6d9de4d8cb6e2dfeb4"


def load(kind):
    with open(EX[kind], encoding="utf-8") as f:
        return yaml.safe_load(f)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.game = os.path.join(self.dir, "game")
        os.makedirs(self.game)
        p = mock.patch.dict(os.environ, MXS_DIR=self.game)
        p.start()
        self.addCleanup(p.stop)

    def spec(self, d):
        p = os.path.join(self.dir, "t.yaml")
        with open(p, "w", encoding="utf-8") as f:
            yaml.safe_dump(d, f)
        return p

    def problems(self, d):
        p = self.spec(d)
        build(p, self.dir)
        return " | ".join(check(p, self.dir)[0])

    def others(self, name):
        """The tracks a built track points at, besides itself."""
        found = set()
        for f in ("statues", "decals", "billboards", "timing_gates", "tileinfo", "lighting"):
            with open(os.path.join(self.dir, name, f), encoding="latin-1") as h:
                found |= {m.lower() for m in re.findall(r"@([^/\s\"]+)/", h.read())}
        return found - {name.lower()}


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
        self.assertEqual([i.params["height"] for i in its], [1.15, 2.07] + [2.3] * 9 + [1.9])


class WhoopsWayIn(unittest.TestCase):
    """The first two whoops of a supercross set, as on the replicas in references/sizes.md."""

    def ground(self, at, kind="sx"):
        its = expand([{"whoops": 10, "at": at, "height": 3.0, "spacing": 20}], kind, PRESETS[kind])
        s = np.arange(0, 260, 0.1)
        h = profile(its, s)
        return s, h, [i for i in range(20, len(s) - 20) if h[i] == h[i - 20:i + 21].max() and h[i] > 0.6]

    def test_a_long_low_ramp_leads_in(self):
        s, h, tops = self.ground(26)
        up = np.degrees(np.arctan(np.gradient(h, s)))
        first, second = tops[:2]
        start = np.flatnonzero(h > 0.02)[0]
        self.assertAlmostEqual(h[first], 1.5, delta=0.05)
        self.assertAlmostEqual(h[second], 2.7, delta=0.05)
        self.assertAlmostEqual(h[tops[2]], 3.0, delta=0.02)
        self.assertGreater(s[first] - s[start], 13)              # 13 to 16 ft of ramp
        self.assertLess(up[:first].max(), 9)                     # at 7 to 9 deg
        self.assertAlmostEqual(s[second] - s[first], 22, delta=0.5)
        self.assertLess(h[first:second].min(), 0.35)             # the first dip is almost at the floor

    def test_the_rest_of_the_set_stays_where_it_was(self):
        s, h, tops = self.ground(26)
        self.assertTrue(np.allclose(s[tops[1:]], 26 + 20 * (np.arange(1, 10) + 0.5), atol=0.15), s[tops])
        k = (s > 26 + 40) & (s < 26 + 180)
        wave = 0.55 + (3.0 - 0.55) * 0.5 * (1 - np.cos(2 * np.pi * (s - 26) / 20))
        self.assertLess(np.abs(h - wave)[k].max(), 0.01)

    def test_a_set_close_to_the_corner_keeps_its_ramp_on_the_straight(self):
        s, h, tops = self.ground(2)
        its = expand([{"whoops": 10, "at": 2, "height": 3.0, "spacing": 20}], "sx", PRESETS["sx"])
        self.assertGreaterEqual(its[0].at, 0)
        self.assertAlmostEqual(h[tops[0]], 1.5, delta=0.05)

    def test_outdoor_whoops_are_left_alone(self):
        its = expand([{"whoops": 6, "at": 20, "height": 2.0, "spacing": 26}], "mx", PRESETS["mx"])
        self.assertEqual([i.at for i in its], [20 + 26 * i for i in range(6)])
        self.assertEqual([i.length for i in its], [26] * 6)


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
        self.assertEqual(self.others(os.path.basename(out)), set())
        px = np.array(Image.open(os.path.join(out, "terrain.png"))).astype("<u2")
        self.assertEqual(hashlib.sha256(px.tobytes()).hexdigest(), BAKER_TERRAIN)

    def test_angled_lanes_build_clean(self):
        self.assertEqual(self.problems(load("angled")), "")
        self.assertEqual(self.others(load("angled")["name"]), set())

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

    def test_whoops_among_jumps_lie_on_the_whoops_surface(self):
        """Whoops in a lane of jumps wear like the whoops in a lane of their own; the jumps beside them do not."""
        d = load("sx")
        lane = d["lanes"][3]
        jumps = [{"shape": "single", "at": 10}, {"shape": "single", "at": 230}]

        def surfaces(features):
            lane["features"] = features
            t = Track(self.spec(d))
            T, leg = dress.tilemap(t), t.legs[3]
            at = lambda s, side=0: int(T[tuple(int(v / (2 * t.scale)) for v in leg.at(s, side)[::-1])])
            return t, T, leg, at
        t, T, leg, at = surfaces(jumps + [{"whoops": 6, "at": 80, "height": 2.9, "spacing": 20}])
        num = t.pack["tiles"]["surfaces"]
        a, b = (f(getattr(i, k) for i in leg.items if i.name == "whoop") for f, k in ((min, "at"), (max, "end")))
        for side in (-12, 0, 12):                    # the whole width that is ridden
            self.assertEqual({at(s, side) for s in np.arange(a + 1, b - 1, .5)}, {num["whoops"][0]})
        self.assertEqual((at(a - 1.5), at(b + 1.5)), tuple(num["whoops"][1:]))
        self.assertEqual({at(s) for s in (20, 40, 60, 210, 240, 255)}, {num["dirt"][0]})
        _, plain, _, _ = surfaces(jumps)
        changed = np.argwhere(T != plain) + .5       # nothing outside the set and its two edges
        s, _ = leg.coords(changed[:, 1] * 2 * t.scale, changed[:, 0] * 2 * t.scale)
        self.assertGreater(s.min(), a - 4)
        self.assertLess(s.max(), b + 4)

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

    def test_without_the_stadium_the_track_stands_in_a_field(self):
        d = load("sx"); d["dress"] = dict(d.get("dress") or {}, stadium=False)
        self.assertEqual(self.problems(d), "")
        out = os.path.join(self.dir, d["name"])
        files = {}
        for f in ("statues", "decals", "billboards", "tileinfo"):
            with open(os.path.join(out, f), encoding="latin-1") as h:
                files[f] = h.read()
        self.assertNotRegex(files["statues"], r"(?i)stadium")
        self.assertIn("dozer.jm", files["statues"])      # what stood on the floor stays
        self.assertNotIn("FSX.jm", files["statues"])     # what hung from the roof does not
        for jm in set(re.findall(r"@\S+?/(\S+\.jm)", files["statues"])):
            with open(os.path.join(out, jm), encoding="latin-1") as h:
                rows = h.read().splitlines()
            low = min(float(r.split()[1]) for r in rows[3:3 + int(rows[2].split()[0])])
            self.assertLess(low, .5, jm + " hangs in the air")
        self.assertRegex(files["statues"], r"/\S*finish\S*\.jm")
        self.assertEqual(files["billboards"], "")        # the glow of the stadium's lights goes with them
        self.assertNotIn("concrete", files["decals"])
        rows = [(*map(float, l.replace("[", "").replace("]", "").split()[:4]), l) for l in files["decals"].splitlines()]
        grass = np.array([r[:4] for r in rows if "maingrass" in r[4]])
        W = Track(self.spec(d)).world
        for x, z in ((3, 3), (W - 3, 3), (3, W - 3), (W - 3, W - 3), (W / 2, 3), (3, W / 2)):
            self.assertTrue((np.hypot(grass[:, 0] - x, grass[:, 1] - z) < grass[:, 3] * .35).any(), (x, z))
        self.assertLess(max(k for k, r in enumerate(rows) if "maingrass" in r[4]),
                        min(k for k, r in enumerate(rows) if "offtrack2" in r[4]))     # under the dirt, not on it
        base = re.search(r"^name Base\n.*?^texture @(\S+)", files["tileinfo"], re.M | re.S)[1]
        self.assertTrue(base.startswith(d["name"] + "/"), base)
        r, g, b = Image.open(os.path.join(out, base.split("/", 1)[1])).convert("RGB").getpixel((0, 0))
        self.assertTrue(g > r and g > b, (r, g, b))
        edge = np.asarray(Image.open(os.path.join(out, "field-edge.png"))).astype(int)
        seen = edge[edge[..., 3] > 10][:, :3].sum(1)     # the picture it is cut from is black where it is see-through
        self.assertGreater(seen.min(), seen.mean() / 5)

    def test_the_standing_arch_comes_along_when_nothing_else_is_copied(self):
        d = load("sx"); d["dress"] = dict(d.get("dress") or {}, stadium=False); d["own_assets"] = False
        _, out, _ = build(self.spec(d), self.dir)
        with open(os.path.join(out, "statues"), encoding="latin-1") as h:
            model, picture = re.search(r"(@\S*finish\S*\.jm) (\S+)", h.read()).groups()
        for ref in (model, picture):                     # no rider has a track by the plugin's name
            self.assertTrue(ref.startswith("@" + d["name"] + "/"), ref)
            self.assertTrue(os.path.exists(os.path.join(out, ref.split("/", 1)[1])), ref)

    def test_hills_stand_round_an_open_floor_and_spare_the_lap(self):
        from mxslib import terrain
        d = load("sx"); d["dress"] = dict(d.get("dress") or {}, stadium=False)
        flat = terrain.build(Track(self.spec(d)))[0]
        d["ground"] = {"around": {"high": 30, "low": 8}}
        rise = terrain.build(Track(self.spec(d)))[0] - flat
        self.assertTrue(25 < rise.max() < 35, rise.max())
        d["ground"] = {"around": {"high": 60, "low": 8}}         # more than there is room for
        t = Track(self.spec(d))
        H = terrain.build(t)[0]
        rise, xs = H - flat, np.arange(t.n) * t.scale
        x0, z0, x1, z1 = t.pack["floor"]
        X, Z = np.meshgrid(xs, xs)
        self.assertEqual(np.abs(rise[(X > x0) & (X < x1) & (Z > z0) & (Z < z1)]).max(), 0)      # the floor is as it was
        self.assertTrue(35 < rise.max() < 60, rise.max())
        self.assertGreater(rise.min(), -.5)
        c, tops = t.world / 2, []
        for a in np.radians(np.arange(0, 360, 5)):       # the skyline in every direction
            r = np.arange(0, t.world, 2.0)
            x, z = c + r * np.cos(a), c + r * np.sin(a)
            ok = (x > 0) & (x < t.world) & (z > 0) & (z < t.world)
            tops.append(terrain.sample(rise, t.scale, x[ok], z[ok]).max())
        self.assertGreater(min(tops), 5)                 # closed all round
        self.assertLess(min(tops), 16)                   # with low places to see out of
        gz, gx = np.gradient(H[::4, ::4], t.scale * 4)
        self.assertLess(np.degrees(np.arctan(np.hypot(gx, gz)[rise[::4, ::4] > 1])).max(), 42)
        sun = dress.sun(dress.lighting(t))[0]            # and no hill puts the lap in the shade
        far = np.hypot(sun[0], sun[2])
        lane = t.path(8.0)
        for q in np.arange(10, 400, 5.0):
            x, z = lane[:, 0] + sun[0] / far * q, lane[:, 1] + sun[2] / far * q
            ok = (x > 0) & (x < t.world) & (z > 0) & (z < t.world)
            self.assertLess((terrain.sample(rise, t.scale, x[ok], z[ok]) - q * sun[1] / far).max(initial=-1), 0)

    def test_hills_round_the_floor_reach_the_built_track(self):
        d = load("sx"); d["dress"] = dict(d.get("dress") or {}, stadium=False)
        d["ground"] = {"around": {"high": 45, "low": 8}}
        self.assertEqual(self.problems(d), "")
        out = os.path.join(self.dir, d["name"])
        H = measure.Installed(out).heights()
        self.assertGreater(H.max(), 30)
        self.assertAlmostEqual(float(H[H.shape[0] // 2, 5:200].min()), 0, delta=.5)

    def test_hills_round_the_floor_explain_what_they_need(self):
        for ground, stadium, text in (({"around": {"high": 40}}, True, "stadium: false"),
                                      ({"around": {"hihg": 40}}, False, "high and low"),
                                      ({"around": {"high": 10, "low": 20}}, False, "low"),
                                      ({"around": {"high": 400}}, False, "high")):
            d = load("sx"); d["dress"] = dict(d.get("dress") or {}, stadium=stadium); d["ground"] = ground
            with self.subTest(text), self.assertRaises(SpecError) as e:
                Track(self.spec(d))
            self.assertIn(text, str(e.exception))
        d = load("mx"); d["ground"] = dict(d.get("ground") or {}, around={"high": 40})
        with self.assertRaises(SpecError) as e:
            Track(self.spec(d))
        self.assertIn("supercross", str(e.exception))

    def test_a_pack_of_your_own_without_its_stadium(self):
        with open(os.path.join(ROOT, "packs", "miami-sx.json"), encoding="utf-8") as f:
            pack = json.load(f)
        d = load("sx"); d["dress"] = dict(d.get("dress") or {}, stadium=False); d["pack"] = "mine"

        def props(*without):
            with open(os.path.join(self.dir, "mine.json"), "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in pack.items() if k not in without}, f)
            return " ".join(dress.sx_statues(Track(self.spec(d))))
        self.assertIn(pack["statues"]["finish"]["model"], props("hung", "open"))      # nothing hangs, nothing to swap
        with self.assertRaises(SpecError) as e:                                       # no ground to put there
            props("field")
        self.assertIn("field", str(e.exception))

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


class Outdoor(Base):
    def test_example_builds_clean(self):
        build(EX["mx"], self.dir)
        bad, notes = check(EX["mx"], self.dir)
        self.assertEqual(bad, [])
        self.assertEqual(self.others(load("mx")["name"]), set())
        rides = [n for n in notes if "lands on the landing at" in n]
        self.assertGreaterEqual(len(rides), 8, notes)  # each double, triple, table and step-up is ridden

    def test_finish_banner_stands_across_the_track(self):
        t, out, _ = build(EX["mx"], self.dir)
        with open(os.path.join(out, "statues")) as f:
            rot = next(float(l.split("] ")[1].split()[0]) for l in f if "finishbanner" in l.lower())
        leg = t.legs[t.finish_leg]                   # the model is wide along its own z axis
        self.assertAlmostEqual(np.sin(rot) * leg.ux + np.cos(rot) * leg.uz, 0, 4)

    def test_close_lanes_are_caught(self):
        d = load("mx")
        d["straights"][2]["corner"][0] = d["straights"][1]["corner"][0] = 1400
        d["straights"][3]["corner"][0] = d["straights"][4]["corner"][0] = 1360
        for i in (0, 1, 2, 3):
            d["straights"][i]["radius"] = 20
        self.assertIn("ft apart", self.problems(d))


class Flights(Base):
    """What the jump check says about one jump on otherwise flat ground."""

    def ride(self, feature, ground):
        """Its note, with `ground` ft of extra height under the straight at each distance along it."""
        d = load("mx")
        for s in d["straights"]:
            s.pop("features", None)
        d["straights"][4]["features"] = [feature]
        t = Track(self.spec(d))
        leg = t.legs[t.raw_to_leg[5]]
        z, x = np.mgrid[0:t.n, 0:t.n] * t.scale
        s, note = leg.coords(x, z)[0], []
        flights(t, ground(s) + leg.items[0].f(s - leg.items[0].at), note)
        self.assertEqual(len(note), 1)
        return note[0]

    def speeds(self, way, note):
        said = re.search(way + r" at ([\d, toand]+)", note)
        return {m for a, b in re.findall(r"(\d+)(?: to (\d+))?", said[1] if said else "")
                for m in range(int(a), int(b or a) + 1)}

    def test_speeds_in_between_that_land_hard_are_named(self):
        # flat ground after the landing, then the hill drops away: 48 mph comes down on the flat
        note = self.ride({"shape": "table", "at": 30, "up": 24}, lambda s: -0.364 * np.clip(s - 195, 0, None))
        clean, short, hard = (self.speeds(w, note) for w in ("lands on the landing", "short", "hard"))
        for mph, there in ((26, short), (38, clean), (48, hard), (56, clean)):
            self.assertIn(mph, there, note)
        self.assertFalse(clean & hard | clean & short | short & hard, note)

    def test_a_hop_up_the_face_is_not_a_short_landing(self):
        note = self.ride({"shape": "single", "at": 40, "height": 8, "up": 20, "top": 24},
                         lambda s: 0.4 * np.exp(-((s - 61) / 2.5) ** 2))        # a ripple near the top of the face
        self.assertEqual(self.speeds("short", note), set(), note)
        self.assertLessEqual(set(range(22, 30)), self.speeds("lands on the landing", note), note)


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

    def test_shoulder_sets_how_fast_the_sides_of_a_jump_fall(self):
        from mxslib import terrain
        for kind in ("mx", "flow"):                   # straight lanes and a flowing lap
            with self.subTest(kind):
                d, H = load(kind), {}
                for wide in (None, 19, 12):
                    d["settings"] = dict(load(kind).get("settings") or {}, **({"shoulder": wide} if wide else {}))
                    H[wide] = terrain.obstacles(Track(self.spec(d)), berms=False)
                self.assertTrue(np.array_equal(H[None], H[19]))           # left out: as it always was
                self.assertTrue((H[12] <= H[19] + 1e-9).all())
                self.assertLess(H[12].sum(), .95 * H[19].sum())           # less dirt beside the lane
                self.assertAlmostEqual(H[12].max(), H[19].max(), delta=.01)   # and just as tall on it
                d["settings"]["shoulder"] = 25
                with self.assertRaises(SpecError):
                    Track(self.spec(d))

    def test_a_jump_can_stand_on_one_half_of_the_lane(self):
        from mxslib import terrain
        from mxslib.check import sample
        d = load("flow")
        for p in d["line"]:
            p.pop("features", None)
        k = 0
        one = {"type": "jump", "at": 30, "height": 4, "up": 20, "top": 11, "down": 17}
        for side, sign in (("left", -1), ("right", 1)):
            with self.subTest(side):
                d["line"][k]["features"] = [dict(one, side=side)]
                t = Track(self.spec(d))
                H, c, it = terrain.obstacles(t, berms=False), t.curve, t.curve.items[0]
                q = it.at + it.crest()[0] - it.at
                at = lambda off: float(sample(H, t.scale, *(np.atleast_1d(v) for v in c.at(q, off)))[0])
                self.assertGreater(at(8 * sign), 3.4)        # full height on its own half
                self.assertLess(at(-8 * sign), .05)          # and a flat way by on the other
                tx, tz = c.dir(q)                            # z runs south, so east's right hand is +z
                x0, z0 = c.at(q, 0)
                x1, z1 = c.at(q, 8 * sign)
                self.assertGreater(((z1 - z0) * tx - (x1 - x0) * tz) * sign, 0)
        for wrong in (dict(one, side="middle"), {"shape": "double", "at": 30, "side": "left"}):
            d["line"][k]["features"] = [wrong]
            with self.assertRaises(SpecError):
                Track(self.spec(d))
        s = load("mx")
        s["straights"][0]["features"] = [dict(one, side="left")]
        with self.assertRaises(SpecError):                   # straight lanes have no halves
            Track(self.spec(s))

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
        d = load("flow")
        p = self.spec(d)
        build(p, self.dir)
        bad, notes = check(p, self.dir)
        self.assertEqual(bad, [])
        self.assertTrue(any("lands on the landing at" in n for n in notes), notes)
        out = os.path.join(self.dir, d["name"])
        self.assertEqual(self.others(d["name"]), set())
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

    def test_sand_lies_on_its_own_stretch_of_a_flowing_lap(self):
        d = load("flow")
        plain = Track(self.spec(d))
        k = max(range(len(plain.legs)), key=lambda i: plain.legs[i].L)
        d["line"][k]["surface"] = "sand"
        t = Track(self.spec(d))
        base = dress.tilemap(plain)
        t.pack["tiles"] = {**t.pack["tiles"], "surfaces": {"sand": [7, 8, 9]}}
        T, leg = dress.tilemap(t), t.legs[k]
        at = lambda s, side=0: int(T[tuple(int(v / (2 * t.scale)) for v in leg.at(s, side)[::-1])])
        for side in (-10, 0, 10):
            self.assertEqual({at(s, side) for s in np.arange(15, leg.L - 17, 2)}, {7})
        self.assertEqual((at(9), at(leg.L - 11)), (8, 9))
        changed = np.argwhere(T != base) + .5
        s, l = leg.coords(changed[:, 1] * 2 * t.scale, changed[:, 0] * 2 * t.scale)
        self.assertTrue(s.min() >= 5.9 and s.max() <= leg.L - 7.9 and np.abs(l).max() <= t.half + 2.5)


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
            props = f.read().lower()                 # copies keep their maker's capitals, which the game ignores
        self.assertNotIn("banner-thor", props)
        self.assertIn(f"finishbanner.jm @{t.name}/art-a.png".lower(), props)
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

    def blocks(self, pictures, **more):
        """The blocks of a supercross track with its own ones: where each stands, its model, picture and shape."""
        self.track({})
        pics = os.path.join(self.dir, "pics")
        for f in pictures:
            Image.new("RGB", (32, 32), "red").save(os.path.join(pics, f))
        with open(os.path.join(pics, "b.jm"), "w") as f:
            f.write("JM1\n0 0 0 0 0\n3 1\n" + "0 0 0 0 1 0 0 0\n" * 3 + "0\n1\n2\n")
        with open(os.path.join(pics, "b.shp"), "w") as f:
            f.write("1\n0 0 0 1 1 300 20\n")
        d = load("sx")
        d["art"] = {"folder": "pics", "skins": {"block": dict(model="b.jm", texture=pictures, **more)}}
        p = self.spec(d)
        _, out, _ = build(p, self.dir)
        self.assertEqual(check(p, self.dir)[0], [])
        with open(os.path.join(out, "statues")) as f:
            rows = re.findall(r"\[(\S+) \S+ (\S+)\] \S+ (@\S+/art-b\.jm) (\S+) (\S+)", f.read())
        self.assertGreater(len(rows), 300)
        return np.array([r[:2] for r in rows], float), [r[3].split("art-")[1] for r in rows], {r[4] for r in rows}, out

    def test_a_new_block_can_be_solid(self):
        _, _, shapes, out = self.blocks(["p0.png"], shape="b.shp")
        self.assertEqual([s.split("/")[1] for s in shapes], ["art-b.shp"])
        self.assertTrue(os.path.exists(os.path.join(out, "art-b.shp")))
        self.assertEqual(self.blocks(["p0.png"])[2], {"null"})

    def test_mixed_skins_are_random_without_two_alike_side_by_side(self):
        names = [f"p{k}.png" for k in range(12)]
        at, pics, _, _ = self.blocks(names, mix=True)
        for k, (p, name) in enumerate(zip(at, pics)):
            near = np.hypot(*(at - p).T) < 25
            near[k] = False
            self.assertNotIn(name, [pics[j] for j in np.flatnonzero(near)])
        count = [pics.count(n) for n in names]
        self.assertLess(max(count) - min(count), 12)     # none left out, none everywhere
        self.assertNotEqual(pics[:12], pics[12:24])      # not one order over and over
        self.assertEqual(self.blocks(names, mix=True)[1], pics)          # the same again on the next build
        self.assertEqual(set(self.blocks(names[:2], mix=True)[1]), {"p0.png", "p1.png"})   # too few to keep apart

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


class MadeUp(Base):
    """A small made-up track: 128 ft square, with a round lap 40 ft from its middle."""
    EVEN = "sun_vector [ 0 1 0 ]\nsun_color [ 0 0 0 ]\nambient [ 1 1 1 ]\n"      # shows every colour as it is in its picture
    RED, GREEN, BLUE, WHITE, DIRT = (220, 0, 0), (0, 200, 0), (0, 0, 230), (255, 255, 255), (100, 80, 60)

    def track(self, decals=(), heights=None, lighting=EVEN, root=None, name="T", tiles="texture @T/dirt.png\n", lap=range(8), deep=40, high=50):
        f = os.path.join(root or self.game, name)
        os.makedirs(f)
        a = np.radians(np.arange(0, 360, 45))
        gates = "".join(f"20 [{64 + 40 * np.cos(q):.3f} 0 {64 + deep * np.sin(q):.3f}] [{-20 * np.sin(q):.3f} 0 {20 * np.cos(q):.3f}]\n" for q in a)
        text = {"terrain.hf": f"6 1.000000 0.000000 {high:.6f}\n", "tileinfo": tiles, "lighting": lighting,
                "decals": "".join(d + "\n" for d in decals),
                "timing_gates": f"startinggate:\n[64 0 {64 + deep * .9:.3f}] 0\ncheckpoints:\n{gates}firstlap:\n0 1\nnormallap:\n{' '.join(map(str, lap))}\n"}
        for n, t in text.items():
            with open(os.path.join(f, n), "w") as h:
                h.write(t)
        H = np.zeros((129, 129)) if heights is None else heights
        Image.fromarray(np.round(H / high * 65535).astype(np.uint16)).save(os.path.join(f, "terrain.png"))
        np.zeros(64 * 64, np.uint8).tofile(os.path.join(f, "tilemap"))
        for n, c in dict(dirt=self.DIRT, red=self.RED, green=self.GREEN, blue=self.BLUE, white=self.WHITE).items():
            Image.new("RGB", (32, 32), c).save(os.path.join(f, n + ".png"))
        return f


    def stand(self, f, statues=(), billboards=(), gate=""):
        """Puts props on a track, with a sign to use: 20 ft wide, 10 ft tall, facing south, a colour in each quarter."""
        name = os.path.basename(f)
        four = np.zeros((64, 64, 4), np.uint8)
        four[:32, :32, :3], four[:32, 32:, :3], four[32:, :32, :3], four[32:, 32:, :3] = self.RED, self.GREEN, self.BLUE, self.WHITE
        four[..., 3] = 255
        Image.fromarray(four).save(os.path.join(f, "four.png"))
        four[:, 32:] = 0                             # its right half is not there
        Image.fromarray(four).save(os.path.join(f, "left.png"))
        Image.new("RGBA", (32, 32), (*self.GREEN, 100)).save(os.path.join(f, "glass.png"))
        sign = [f"{x} {y} 0 0 0 1 {u} {v}" for x, y, u, v in ((-10, 0, 0, 0), (10, 0, 1, 0), (10, 10, 1, 1), (-10, 10, 0, 1))]
        faces = "0\n1\n2\n0\n2\n3\n"
        text = {"sign.jm": "JM1\n50 1 1 1 1\n4 2\n" + "\n".join(sign) + "\n" + faces,
                "two.jm": "JM2\n1\nstatic_prop\n50 1 1 1 1\n4 2\n" + "\n".join(q + " 1" for q in sign) + "\n" + faces,
                "torn.jm": "JM1\n50 1 1 1 1\n4 2\n" + sign[0], "statues": "\n".join(statues), "billboards": "\n".join(billboards),
                "slow.seq": f"ANIM1 1 2 1 1\n0\nPNG @{name}/four.png\nPNG @{name}/red.png\n"}
        for n, t in text.items():
            with open(os.path.join(f, n), "w") as h:
                h.write(t + "\n")
        if gate:
            with open(os.path.join(f, "timing_gates")) as h:
                t = h.read()
            with open(os.path.join(f, "timing_gates"), "w") as h:
                h.write(t.replace("] 0\n", f"] 0 {gate}\n", 1))
        return f

    def panels(self, f, names):
        """Panels in a row, 12 ft apart from x = 28 on, whose picture should be on each three times across and up."""
        name = os.path.basename(f)
        with open(os.path.join(f, "panel.jm"), "w") as h:
            h.write("JM1\n50 1 1 1 1\n4 2\n-5 0 0 0 0 1 0 0\n5 0 0 0 0 1 3 0\n5 9 0 0 0 1 3 3\n-5 9 0 0 0 1 0 3\n0\n1\n2\n0\n2\n3\n")
        for i, n in enumerate(names):
            if n.endswith(".seq"):                   # animated: its pictures have a name of their own
                n, pic = f"frame{i}.png", n
                with open(os.path.join(f, pic), "w") as h:
                    h.write(f"ANIM1 1 2 1 1\n0\nPNG @{name}/{n}\n")
            shutil.copyfile(os.path.join(f, "four.png"), os.path.join(f, n))
        return [f"[{28 + 12 * i} 0 64] 0 @{name}/panel.jm @{name}/{n} null" for i, n in enumerate(names)]


class Preview(MadeUp):
    def scene(self, *a, **k):
        from mxslib.preview import Scene
        return Scene(self.track(*a, **k))

    def shows(self, im, places, ppf=4):
        a = np.asarray(im).astype(int)
        for (x, z), colour in places.items():
            got = a[int(z * ppf), int(x * ppf)]
            self.assertLessEqual(np.abs(got - colour).max(), 4, f"at {x}, {z}: {got}, not {colour}")

    def spot(self, im, colour):
        """Middle of everything in one colour, as (across, down), 0 to 1. None if it is not to be seen."""
        a = np.asarray(im).astype(int)
        y, x = np.nonzero(np.abs(a - colour).max(-1) < 60)
        return (x.mean() / a.shape[1], y.mean() / a.shape[0]) if len(x) else None

    def test_decals_turn_and_stretch_as_in_the_game(self):
        # size is the length along the picture's height, the next number how many times wider it is; angles turn it left
        f = self.track(["[40 80] 0 20 2 @T/four.png", "[90 40] 1.570796 20 2 @T/four.png"])
        four = np.zeros((32, 64, 3), np.uint8)
        four[:16, :32], four[:16, 32:], four[16:, :32], four[16:, 32:] = self.RED, self.GREEN, self.BLUE, self.WHITE
        Image.fromarray(four).save(os.path.join(f, "four.png"))
        from mxslib.preview import Scene
        self.shows(Scene(f).paint(0, 0, 128, 128, 4), {
            (30, 75): self.RED, (50, 75): self.GREEN, (30, 85): self.BLUE, (50, 85): self.WHITE,
            (20.6, 70.6): self.RED, (19.4, 75): self.DIRT, (30, 69.4): self.DIRT, (59.4, 89.4): self.WHITE, (50, 90.6): self.DIRT,
            (85, 50): self.RED, (85, 30): self.GREEN, (95, 50): self.BLUE, (95, 30): self.WHITE, (75, 40): self.DIRT})
        self.shows(Scene(f).paint(45, 25, 43, 60, 4), {            # part of the ground, with the middle of both outside it
            (5, 50): self.GREEN, (5, 59): self.WHITE, (5, 40): self.DIRT, (40, 25): self.RED, (40, 5): self.GREEN, (30, 15): self.DIRT})

    def test_later_decals_lie_on_top_and_see_through_ones_mix(self):
        f = self.track(["[40 64] 0 60 1 @T/red.png", "[40 64] 0 20 1 @T/half.png",
                        "[100 64] 0 20 1 @T/half.png", "[100 64] 0 40 1 @T/red.png"])
        Image.new("RGBA", (32, 32), (*self.GREEN, 128)).save(os.path.join(f, "half.png"))
        from mxslib.preview import Scene
        self.shows(Scene(f).paint(0, 0, 128, 128, 4), {(20, 64): self.RED, (40, 64): (110, 100, 0), (100, 64): self.RED})

    def test_ground_without_decals_shows_its_surface(self):
        f = self.track(tiles="name a\ntexture @T/checks.png\naddtile\ntexture @T/green.png\naddtile\ntexture @dirt.ppm\n")
        c = np.zeros((32, 32, 3), np.uint8)
        c[::2], c[1::2] = (80, 60, 40), (120, 100, 80)
        Image.fromarray(c).save(os.path.join(f, "checks.png"))
        T = np.zeros((64, 64), np.uint8)             # a cell is two steps of the height map
        T[:, 20:40], T[41:, 40:] = 1, 2
        T.tofile(os.path.join(f, "tilemap"))
        from mxslib.preview import Scene
        self.shows(Scene(f).paint(0, 0, 128, 128, 4), {
            (20, 64): (100, 80, 60), (60, 64): self.GREEN, (100, 81): (100, 80, 60), (100, 83): (124, 99, 81)})

    def test_slopes_facing_the_sun_are_brighter(self):
        x = np.arange(129.0)
        H = np.tile(np.clip(20 - np.abs(x - 60), 0, None), (129, 1))      # a ridge with 45 degree sides, crest at x = 60
        s = self.scene(heights=H, lighting="sun_vector [ [-1 1 0] ]\nsun_color [ 1 1 1 ]\nambient [ .3 .3 .3 ]\n")
        self.shows(s.above(512), {
            (50, 64): (130, 104, 78), (20, 64): (101, 81, 60), (70, 64): (30, 24, 18),
            (38, 64): (101, 81, 60), (42, 64): (130, 104, 78), (58, 64): (130, 104, 78), (62, 64): (30, 24, 18)})

    def test_a_low_sun_shows_the_jumps_a_tracks_own_light_hides(self):
        from mxslib.preview import Scene, preview
        across, down = np.meshgrid(np.arange(129.0), np.arange(129.0))
        for name, along in (("Eastward", across), ("Southward", down)):      # a 5 ft ridge, 14 degrees up and down
            f = self.track(heights=np.clip(5 - np.abs(along - 60) / 4, 0, None), name=name, tiles=f"texture @{name}/dirt.png\n")
            for low in (False, True):
                a = np.asarray(Scene(f, low_sun=low).above(512)).astype(int).sum(-1)
                up, level, over = (int((a if along is across else a.T)[256, 4 * k]) for k in (50, 100, 70))
                with self.subTest(ridge=name, low=low):
                    if low:
                        self.assertGreater(up, level * 1.2)
                        self.assertGreater(level, over * 1.2)
                    else:
                        self.assertEqual((up, over), (level, level))         # lit evenly, so it does not show
        files = [preview(f, ["above"], self.dir, width=64, low_sun=low)[0][0] for low in (False, True)]
        self.assertEqual([os.path.basename(p) for p in files], ["Southward_preview_above.jpg", "Southward_preview_above_low_sun.jpg"])

    def test_a_camera_sees_the_ground_where_it_is_and_nothing_behind_a_hill(self):
        X, Z = np.meshgrid(np.arange(129), np.arange(129))
        H = 12.0 * ((np.abs(X - 64) < 20) & (np.abs(Z - 40) < 12))
        eye, yaw, pitch, fov = (84, 40, 118), -15, 20, 60
        s = self.scene(["[64 40] 0 6 1 @T/red.png"], H)
        got = self.spot(s.look(eye, yaw, pitch, fov, size=(480, 270)), self.RED)
        a, b = np.radians(yaw), np.radians(pitch)    # where a pinhole camera puts it, worked out on its own
        dx, dy, dz = 64 - eye[0], 12 - eye[1], 40 - eye[2]
        side, on = dx * np.cos(a) + dz * np.sin(a), dx * np.sin(a) - dz * np.cos(a)
        deep, up = on * np.cos(b) - dy * np.sin(b), dy * np.cos(b) + on * np.sin(b)
        k = 0.5 / np.tan(np.radians(fov / 2))
        self.assertAlmostEqual(got[0], 0.5 + side / deep * k, delta=0.005)
        self.assertAlmostEqual(got[1], 0.5 - up / deep * k * 16 / 9, delta=0.01)
        H[80:85] = 45                                # a wall between them
        s = self.scene(["[64 40] 0 6 1 @T/red.png"], H, name="Wall", tiles="texture @Wall/dirt.png\n")
        self.assertIsNone(self.spot(s.look(eye, yaw, pitch, fov, size=(480, 270)), self.RED))

    def test_a_side_view_holds_the_whole_lap(self):
        for deep in (40, 12):                        # as deep as it is wide, and much wider
            s = self.scene([f"[64 {64 - deep}] 0 8 1 @T/red.png", "[104 64] 0 8 1 @T/green.png", f"[64 {64 + deep}] 0 8 1 @T/blue.png",
                            "[24 64] 0 8 1 @T/white.png"], name=f"Deep{deep}", deep=deep)
            for side, (top, right, low, left) in {"south": "RGBW", "west": "GBWR", "north": "BWRG", "east": "WRGB"}.items():
                im = s.look(*s.side(side), size=(480, 270))
                at = {k: self.spot(im, c) for k, c in dict(R=self.RED, G=self.GREEN, B=self.BLUE, W=self.WHITE).items()}
                with self.subTest(side=side, deep=deep):
                    self.assertNotIn(None, at.values())
                    self.assertLess(at[top][1], at[left][1])
                    self.assertLess(at[left][1], at[low][1])
                    self.assertLess(at[left][0], at[top][0])
                    self.assertLess(at[top][0], at[right][0])
                    self.assertTrue(all(0.15 < v < 0.85 for p in at.values() for v in p), at)            # with room around it
                    self.assertGreater(max(np.ptp([p[i] for p in at.values()]) for i in (0, 1)), 0.5)    # and fills it

    def test_the_whole_map_is_shown_when_the_lap_is_not_on_it(self):
        corners = ["[8 8] 0 12 1 @T/red.png", "[120 8] 0 12 1 @T/green.png", "[120 120] 0 12 1 @T/blue.png", "[8 120] 0 12 1 @T/white.png"]
        for name, gates in (("Loose", {"lap": ()}), ("Outside", {"deep": 80})):       # no lap to read; gates beyond the map
            s = self.scene(corners, name=name, **gates)
            for side in ("above", "south", "west"):
                im = s.above(480) if side == "above" else s.look(*s.side(side), size=(480, 270))
                with self.subTest(gates=name, side=side):
                    a = np.asarray(im).astype(int)
                    for colour in (self.RED, self.GREEN, self.BLUE, self.WHITE):
                        self.assertGreater((np.abs(a - colour).max(-1) < 60).sum(), 200)
            with self.assertRaisesRegex(SpecError, "no lap"):
                s.spot(30)

    def test_a_spot_on_the_lap_is_seen_from_behind(self):
        from mxslib.preview import Scene
        tower = np.zeros((129, 129))
        tower[115:, 115:] = 150                      # the camera for 73 ft stands on top of it
        for feet, heights, lowest in ((100, None, .65), (73, tower, .85)):
            f = self.track(heights=heights, high=150, name=f"At{feet}", tiles=f"texture @At{feet}/dirt.png\n")
            x, z = Scene(f).lap[feet]
            with open(os.path.join(f, "decals"), "w") as h:
                h.write(f"[{x} {z}] 0 6 1 @At{feet}/red.png\n")
            s = Scene(f)
            (ex, _, ez), _, tilt, *_ = s.spot(feet)
            with self.subTest(feet=feet):
                across, down = self.spot(s.look(*s.spot(feet), size=(480, 270)), self.RED)
                self.assertAlmostEqual(across, 0.5, delta=0.05)
                self.assertTrue(0.35 < down < lowest, down)
                self.assertLessEqual(tilt, 60)       # looking straight down takes far more memory
                dx, dz = s.lap[feet + 4] - s.lap[feet - 4]
                self.assertLess((ex - x) * dx + (ez - z) * dz, 0)

    def test_a_close_up_has_the_tracks_sky_behind_it(self):
        from mxslib.preview import BACKDROP, Scene
        f = self.track(lighting=self.EVEN + "".join(f"sky_{q} @T/sky_{q}.png\n" for q in "nesw"))
        round_ = [self.RED, self.GREEN, self.BLUE, self.WHITE, self.RED]
        for i, q in enumerate("nesw"):                # each side is half one colour, half the next
            a = np.zeros((64, 64, 3), np.uint8)
            a[:, :32], a[:, 32:] = round_[i:i + 2]
            Image.fromarray(a).save(os.path.join(f, f"sky_{q}.png"))
        s = Scene(f)
        for i in range(4):
            im = s.look((64, 30, 64), i * 90, 0, 60, spot=(64, 64), size=(320, 180))
            with self.subTest(facing="nesw"[i]):
                self.assertEqual([im.getpixel((x, 10)) for x in (80, 240)], round_[i:i + 2])
        self.assertEqual(s.look((64, 30, 64), 0, 0, 60, size=(320, 180)).getpixel((80, 10)), BACKDROP)

    def quarters(self, f, eye=(64, 5, 104), yaw=0):
        """The colours a third of the way in from each corner of a sign at 64, 64, seen from 40 ft."""
        from mxslib.preview import Scene
        a = np.asarray(Scene(f).look(eye, yaw, 0, 60, size=(480, 270))).astype(int)
        k = 240 / np.tan(np.radians(30)) / 40
        return [tuple(a[int(135 - y * k), int(240 + x * k)]) for x, y in ((-5, 2.5), (5, 2.5), (-5, -2.5), (5, -2.5))]

    def test_a_statue_stands_on_the_ground_the_right_way_up_and_round(self):
        four, lines = [self.RED, self.GREEN, self.BLUE, self.WHITE], "[64 0 64] {} @{}/{} @{}/{} null"
        for n, (turn, model, pic, eye, yaw, sees) in enumerate((
                (0, "sign.jm", "four.png", (64, 5, 104), 0, True), (0, "two.jm", "four.png", (64, 5, 104), 0, True),
                (0, "sign.jm", "slow.seq", (64, 5, 104), 0, True), (0, "sign.jm", "four.png", (64, 5, 24), 180, False),
                (np.pi / 2, "sign.jm", "four.png", (104, 5, 64), 270, True), (np.pi / 2, "sign.jm", "four.png", (24, 5, 64), 90, False))):
            with self.subTest(turn=turn, model=model, pic=pic, eye=eye):
                f = self.track(name=f"S{n}", tiles=f"texture @S{n}/dirt.png\n")
                got = self.quarters(self.stand(f, [lines.format(turn, f"S{n}", model, f"S{n}", pic)]), eye, yaw)
                for g, c in zip(got, four):
                    if sees:
                        self.assertLessEqual(np.abs(np.subtract(g, c)).max(), 4)
                    else:                            # only its front shows
                        self.assertGreater(np.abs(np.subtract(g, c)).max(), 4)
        hill = self.track(heights=np.full((129, 129), 20.0), name="High", tiles="texture @High/dirt.png\n")
        got = self.quarters(self.stand(hill, ["[64 1 64] 0 @High/sign.jm @High/four.png null"]), (64, 26, 104))
        self.assertLessEqual(np.abs(np.subtract(got, four)).max(), 4)

    def test_a_statue_leans_with_the_ground_as_in_the_game(self):
        # where the middle of each coloured cube was in photographs of the game, on slopes of 35, 33 and 34 degrees
        from mxslib.preview import Scene
        cubes = {(255, 0, 0): (8, 4, 0), (0, 255, 255): (-8, 4, 0), (0, 0, 255): (0, 4, 8), (255, 255, 0): (0, 4, -8), (0, 255, 0): (0, 16, 0), (255, 0, 255): (0, 4, 0)}
        photos = ((.5, .5, .7, 10, [(.5676, .4426), (.3639, .6469), (.5482, .5135), (.4119, .5574), (.3876, .2083), (.4727, .5382)]),
                  (-.5, .4, 2.0, 0, [(.4674, .4472), (.6020, .6548), (.6222, .5875), (.4179, .4857), (.6174, .2130), (.5278, .5411)]),
                  (.3, -.6, -2.5, 0, [(.3715, .7608), (.5913, .4484), (.3973, .4148), (.5669, .7909), (.4145, .4481), (.4829, .6047)]))
        X, Z = np.meshgrid(np.arange(129.0) - 64, np.arange(129.0) - 64)
        for n, (gx, gz, turn, lift, seen) in enumerate(photos):
            f = self.track(heights=100 + gx * X + gz * Z, high=200, name=f"L{n}", tiles=f"texture @L{n}/dirt.png\n")
            V, F, corners = [], [], np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)])
            for i, mid in enumerate(cubes.values()):
                for ax in range(3):
                    for side in (1, -1):
                        q = np.insert(corners[::side], ax, side, 1) if ax != 1 else np.insert(corners[::-side], 1, side, 1)
                        F += [[len(V) + k for k in t] for t in ((0, 1, 2), (0, 2, 3))]
                        V += [(*(mid + .8 * c), 0, 1, 0, (i + .5) / 6, .5) for c in q]
            with open(os.path.join(f, "cubes.jm"), "w") as h:
                h.write(f"JM1\n0 0 0 0 0\n{len(V)} {len(F)}\n" + "\n".join(" ".join(map(str, v)) for v in V + F) + "\n")
            Image.fromarray(np.repeat(np.uint8([list(cubes)]), 8, 1).repeat(8, 0)).save(os.path.join(f, "cubes.png"))
            with open(os.path.join(f, "statues"), "w") as h:
                h.write(f"[64 {lift} 64] {turn} @L{n}/cubes.jm @L{n}/cubes.png null\n")
            wide = 2 * np.degrees(np.arctan(np.tan(np.radians(20)) * 4 / 3))
            im = Scene(f).look((64, 140 + lift, 112), 0, np.degrees(np.arctan2(34, 48)), wide, size=(960, 540))
            for c, there in zip(cubes, seen):
                with self.subTest(slope=(gx, gz), cube=c):
                    self.assertLess(np.abs(np.subtract(self.spot(im, c) or (9, 9), there)).max(), .003)

    def test_the_ground_a_statue_leans_with_is_the_next_foot_of_it(self):
        # measured in the game beside one height of a 2 ft grid that stands 2 ft up
        from mxslib.props import slope
        H = np.zeros((9, 9))
        H[4, 4] = 2
        for x, z, way in ((.5, .5, (-1, -1)), (1.5, 1.5, (-.5, -.5)), (.5, 1.5, (0, -.5)), (1.5, .5, (-.5, 0)), (-.5, .5, (0, -1))):
            with self.subTest(x=x, z=z):
                np.testing.assert_allclose(np.ravel(slope(H, 2, np.array([8 + x]), np.array([8 + z]))), way, atol=1e-6)

    def test_a_wide_prop_that_leans_is_worth_a_look(self):
        from mxslib.check import leaning
        X = np.meshgrid(np.arange(129.0), np.arange(129.0))[0]
        f = self.stand(self.track(heights=np.clip(X - 64, 0, None) * .2, high=60))
        for name, wide in (("stand.jm", 100), ("tent.jm", 40)):
            with open(os.path.join(f, "sign.jm")) as h, open(os.path.join(f, name), "w") as g:
                g.write(re.sub(r"^(-?)10 ", rf"\g<1>{wide // 2} ", h.read(), flags=re.M))
        def notes(*rows):
            with open(os.path.join(f, "statues"), "w") as h:
                h.write("".join(f"[{x} 0 64] 0 @T/{m} @T/four.png null\n" for x, m in rows))
            return leaning(f, measure.Installed(f).heights(), 1.0)
        self.assertEqual(notes((20, "stand.jm"), (100, "tent.jm"), (100, "gone.jm")), [])   # level, narrow, not there
        note, = notes((20, "stand.jm"), (90, "stand.jm"), (100, "stand.jm"))
        for said in ("2 x stand.jm", "100 ft wide", "11 deg", "20 ft higher", "(100, 64)"):
            self.assertIn(said, note)
        for i in range(5):                           # a stadium in pieces: the widest three, then how many more
            with open(os.path.join(f, "sign.jm")) as h, open(os.path.join(f, f"part{i}.jm"), "w") as g:
                g.write(re.sub(r"^(-?)10 ", rf"\g<1>{100 + 10 * i} ", h.read(), flags=re.M))
        said = notes(*((90, f"part{i}.jm") for i in range(5)))
        self.assertEqual([re.search(r"part\d", n)[0] for n in said[:3]], ["part4", "part3", "part2"])
        self.assertRegex(said[3], "^2 more")
        self.assertEqual(len(said), 4)

    def test_a_billboard_stands_straight_on_a_slope(self):
        X = np.meshgrid(np.arange(129.0), np.arange(129.0))[0]
        f = self.stand(self.track(heights=.5 * X, high=100), billboards=["[64 0 64] 10 2 @T/four.png"])
        red, green, blue, _ = self.quarters(f, (64, 37, 104))      # the hill hides the fourth
        self.assertLessEqual(np.abs(np.subtract((red, green, blue), (self.RED, self.GREEN, self.BLUE))).max(), 4)

    def test_a_picture_repeats_only_when_the_prop_names_it_so(self):
        # as photographed in the game: small letters, a hyphen, at the end, and an animated one by its own name
        from mxslib.preview import Scene
        f = self.stand(self.track())
        names = {"a-repeat.png": True, "b_repeat.png": False, "c-Repeat.png": False, "d-repeat-2.png": False, "e-repeat.seq": True, "f.seq": False}
        self.stand(f, self.panels(f, names))
        a = np.asarray(Scene(f).look((58, 5, 124), 0, 0, 62, size=(960, 540))).astype(int)
        k = 480 / np.tan(np.radians(31)) / 60
        for i, (name, again) in enumerate(names.items()):
            x, y = 480 + (28 + 12 * i - 58 + 2.5) * k, 270 + (5 - 6.75) * k      # in the last of the three each way
            with self.subTest(name=name):
                want = self.BLUE if again else self.GREEN          # past the edge its top right corner goes on
                self.assertLessEqual(np.abs(a[int(y), int(x)] - want).max(), 4)

    def test_a_flat_picture_turns_to_you_with_holes_and_a_tint(self):
        f = self.stand(self.track(), billboards=["[64 0 64] 10 2 @T/four.png"])
        for eye, yaw in (((64, 5, 104), 0), ((104, 5, 64), 270), ((64, 5, 24), 180)):
            self.assertLessEqual(np.abs(np.subtract(self.quarters(f, eye, yaw), [self.RED, self.GREEN, self.BLUE, self.WHITE])).max(), 4)
        f = self.stand(self.track(name="H", tiles="texture @H/dirt.png\n"), billboards=["[64 0 60] 10 2 @H/white.png", "[64 0 64] 10 2 #808080#@H/left.png"])
        red, through, blue, _ = self.quarters(f)
        self.assertLessEqual(np.abs(np.subtract(red, np.array(self.RED) * 128 / 255)).max(), 4)
        self.assertLessEqual(np.abs(np.subtract(blue, np.array(self.BLUE) * 128 / 255)).max(), 4)
        self.assertEqual(through, self.WHITE)        # what stands behind shows through the hole
        f = self.stand(self.track(name="G", tiles="texture @G/dirt.png\n"), billboards=["[64 0 64] 10 2 @G/glass.png", "[64 0 60] 10 2 @G/white.png"])
        self.assertLessEqual(np.abs(np.subtract(self.quarters(f)[0], np.array(self.GREEN) * 100 / 255 + 155)).max(), 4)

    def test_a_simpler_model_stands_in_from_far_away(self):
        f = self.stand(self.track(), ["[64 0 64] 0 @T/sign.jm @T/red.png null"])
        with open(os.path.join(f, "sign.jm")) as h, open(os.path.join(f, "sign_lod5.jm"), "w") as g:
            g.write(h.read().replace("0\n1\n2\n0\n2\n3\n", "0\n1\n2\n0\n1\n2\n"))     # only its lower right half
        from mxslib.preview import Scene
        s = Scene(f)
        share = lambda z: (np.abs(np.asarray(s.look((64, 5, z), 0, 0, 60, size=(480, 270))).astype(int) - self.RED).max(-1) < 9).sum() * (z - 64) ** 2
        self.assertAlmostEqual(share(104) / share(94), .5, delta=.03)     # 32 ft and more away

    def test_props_that_cannot_be_drawn_are_counted(self):
        from mxslib.preview import Scene
        f = self.stand(self.track(), ["[9 0 9] 0 @T/no.jm @T/red.png null", "[9 0 9] 0 @T/torn.jm @T/red.png null", "[9 0 9] 0 null null null",
                                      "[9 0 9] 0 @T/sign.jm @T/no.png null", "[9 0 9] 0 @gamegate.jm @gamegate.png null", "not a prop"],
                       ["[9 0 9] 5 1 @T/no.png", "[9 0 9] x 1 @T/red.png"], gate="@T/sign.jm @T/red.png null")
        s = Scene(f)
        self.assertEqual((dict(s.props.lost), len(s.props.P)), ({"T/no.jm": 1, "T/torn.jm": 1, "T/no.png": 2}, 1))      # the gate stands
        self.assertIsNone(Scene(f, props=False).props)

    def test_pictures_land_where_asked_and_the_track_is_left_alone(self):
        from mxslib.preview import preview
        f = self.track(["[64 64] 0 30 1 @T/red.png"] + ["[64 64] 0 30 1 @T/gone.png"] * 2 + ["[64 64] 0 30 1 @T/torn.png"])
        Image.effect_noise((64, 64), 50).save(os.path.join(f, "torn.png"))
        os.truncate(os.path.join(f, "torn.png"), 1000)
        now = lambda: {n: game.digest(os.path.join(f, n)) for n in os.listdir(f)}
        was, out = now(), os.path.join(self.dir, "pics")
        files, lost, gone = preview(f, ["above", "North", "30"], out, width=320)
        self.assertEqual([os.path.relpath(p, out) for p in files], [f"T_preview_{v}.jpg" for v in ("above", "north", "30ft")])
        for p in files:
            with Image.open(p) as im:
                self.assertEqual(max(im.size), 320)
        self.assertEqual((dict(lost), dict(gone)), ({"T/gone.png": 2, "T/torn.png": 1}, {}))
        self.assertEqual(now(), was)

    def test_the_command_takes_a_track_a_folder_or_a_track_file(self):
        import contextlib
        import io
        import mxs
        name, pics, home = "Made", os.path.join(self.dir, "pics"), os.getcwd()
        self.addCleanup(os.chdir, home)
        spec, elsewhere = self.spec(dict(load("sx"), name=name)), os.path.join(self.dir, "elsewhere")

        def run(*args):
            said = io.StringIO()
            with mock.patch.object(sys, "argv", ["mxs.py", "preview", *args, "--view", "above"]), contextlib.redirect_stdout(said):
                with self.assertRaises(SystemExit) as e:
                    mxs.main()
            drawn = [line.split(maxsplit=1)[1] for line in said.getvalue().splitlines() if line.startswith("picture")]
            self.assertTrue(all(map(os.path.isfile, drawn)))
            return e.exception.code or [os.path.relpath(p, self.dir) for p in drawn], said.getvalue()
        self.assertIn("run build first", run(spec)[0])
        beside, other = self.track(root=self.dir, name=name), self.track(["[64 64] 0 9 1 @Made/gone.png"], root=elsewhere, name=name)
        picture = "Made_preview_above.jpg"
        got, said = run(spec)                        # its build is beside it, and so is the picture
        self.assertEqual(got, [picture])
        self.assertIn(beside, said)
        got, said = run(spec, "--out", pics)         # still that build
        self.assertEqual(got, [os.path.join("pics", picture)])
        self.assertIn(beside, said)
        got, said = run(spec, "--out", elsewhere)    # built there with the same --out
        self.assertEqual(got, [os.path.join("elsewhere", picture)])
        self.assertIn(other, said)
        self.assertIn("1 decal(s) left out: Made/gone.png", said)
        os.chdir(pics)
        self.track()
        self.assertEqual(run("T")[0], [os.path.join("pics", "T_preview_above.jpg")])     # installed: where you are
        self.assertEqual(run("T", "--low-sun")[0], [os.path.join("pics", "T_preview_above_low_sun.jpg")])
        self.assertEqual(run(other)[0], [os.path.join("pics", picture)])

    def test_a_build_or_a_copy_is_drawn_from_its_own_pictures(self):
        from mxslib.preview import Scene
        aimx, drawn = os.path.join(self.dir, "aimx"), []
        for root, name, own, colour in (
                (self.game, "T", self.RED, self.RED), (aimx, "T", self.GREEN, self.GREEN), (aimx, "T_backup_monday", self.BLUE, self.BLUE),
                (self.game, "T_two", self.WHITE, self.RED)):     # another installed track, which borrows T's picture
            f = self.track(["[64 64] 0 30 1 @T/mark.png"], root=root, name=name)
            Image.new("RGB", (32, 32), own).save(os.path.join(f, "mark.png"))
            drawn.append((f, colour))
        for f, colour in drawn:
            with self.subTest(f):
                self.shows(Scene(f).paint(0, 0, 128, 128, 4), {(64, 64): colour})

    def test_what_it_cannot_draw_explains_itself(self):
        from mxslib.preview import preview
        f = self.track()
        os.remove(os.path.join(self.track(name="Bare"), "terrain.png"))
        for name, view, text in (("T", "sideways", "above, south"), ("T", "5000", "ft long"), ("T", "-1", "ft long"),
                                 ("Bare", "above", "terrain.png")):
            with self.subTest(text), self.assertRaises(SpecError) as e:
                preview(os.path.join(self.game, name), [view], self.dir, width=64)
            self.assertIn(text, str(e.exception))
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith("T_preview")], [])


class Viewer(MadeUp):
    """The viewer in `bin` against `preview.py`, on the same made-up tracks. Skipped where it cannot draw."""
    def setUp(self):
        super().setUp()
        from mxslib import viewer
        try:
            viewer.stills(self.track(name="Try"), {"above": os.path.join(self.dir, "try.png")}, "Try", width=64)
        except viewer.Unavailable as e:
            self.skipTest(str(e))

    def same(self, f, views, width=480, low=False, off=2.5):
        from mxslib import viewer
        from mxslib.preview import SIDES, Scene
        name = os.path.basename(f)
        shots = {v: os.path.join(self.dir, f"{name}-{v}.png") for v in views}
        (lost, gone), s = viewer.stills(f, shots, name, width, low), Scene(f, low_sun=low)
        for v, p in shots.items():
            im = s.above(width) if v == "above" else s.look(*(s.side(v) if v in SIDES else s.spot(float(v))), size=(width, width * 9 // 16))
            a, b = np.asarray(im).astype(int), np.asarray(Image.open(p)).astype(int)
            with self.subTest(track=name, view=v):
                self.assertEqual(a.shape, b.shape)
                self.assertLess(np.abs(a - b).mean(), off)
                self.assertLess((np.abs(a - b).max(-1) > 40).mean(), 0.02)       # edges are smoothed a little differently
        self.assertEqual(gone, s.props.lost)
        return lost

    def test_it_draws_what_the_slow_way_draws(self):
        X, Z = np.meshgrid(np.arange(129.0), np.arange(129.0))
        hills = 12 + 8 * np.sin(X / 11) * np.cos(Z / 17) + 6 * (np.hypot(X - 90, Z - 40) < 9)
        sky = "".join(f"sky_{q} @Hills/sky_{q}.png\n" for q in "nesw")
        f = self.track(["[40 80] 0.4 30 2 @Hills/four.png", "[90 40] 1.570796 20 .5 @Hills/four.png", "[60 60] -2 40 1 @Hills/half.png",
                        "[64 100] 0 12 3 @Hills/red.png", "[60 90] 0 20 1 @Hills/half.png", "[60 60] 0 9 1 @Hills/gone.png"],
                       hills, "sun_vector [ -1 .8 .5 ]\nsun_color [ .9 .8 .7 ]\nambient [ .3 .3 .4 ]\n" + sky, name="Hills",
                       tiles="texture @Hills/dirt.png\naddtile\ntexture @Hills/green.png\n")
        four = np.zeros((32, 64, 3), np.uint8)
        four[:16, :32], four[:16, 32:], four[16:, :32], four[16:, 32:] = self.RED, self.GREEN, self.BLUE, self.WHITE
        Image.fromarray(four).save(os.path.join(f, "four.png"))
        Image.new("RGBA", (32, 32), (*self.GREEN, 128)).save(os.path.join(f, "half.png"))
        T = np.zeros((64, 64), np.uint8)
        T[10:30, 5:20] = 1
        T.tofile(os.path.join(f, "tilemap"))
        for q, c in zip("nesw", (self.RED, self.GREEN, self.BLUE, self.WHITE)):
            a = np.zeros((64, 64, 3), np.uint8)
            a[:, :32], a[:, 32:] = c, self.DIRT
            Image.fromarray(a).save(os.path.join(f, f"sky_{q}.png"))
        now = lambda: {n: game.digest(os.path.join(f, n)) for n in os.listdir(f)}
        was = now()
        self.assertEqual(dict(self.same(f, ["above", "south", "west", "north", "east", "30", "100", "170"])), {"Hills/gone.png": 1})
        self.same(f, ["above", "100"], low=True)
        self.assertEqual(now(), was)                 # it leaves the track alone

    def test_it_stands_props_where_the_slow_way_does(self):
        X, Z = np.meshgrid(np.arange(129.0), np.arange(129.0))
        f = self.track(["[64 64] 0 60 1 @Props/blue.png"], 8 + 6 * np.sin(X / 14) * np.cos(Z / 19),
                       "sun_vector [ .4 .7 .6 ]\nsun_color [ .8 .7 .6 ]\nambient [ .3 .3 .4 ]\n", name="Props", tiles="texture @Props/dirt.png\n")
        self.stand(f, [f"[{x} {y} {z}] {turn} @Props/{m} @Props/{p} null" for x, y, z, turn, m, p in (
            (30, 0, 40, .3, "sign.jm", "four.png"), (80, 1, 70, -2, "two.jm", "left.png"), (100, 0, 30, 1.2, "sign.jm", "glass.png"),
            (60, 0, 100, 3, "sign.jm", "slow.seq"), (50, 0, 60, 0, "gone.jm", "red.png"), (64, 0, 20, 0, "sign.jm", "red.png"))],
            ["[40 0 90] 12 .5 @Props/four.png", "[90 0 95] 8 2 #40c0ff#@Props/left.png", "[96 0 88] 9 1 @Props/glass.png", "[20 -2 64] 6 1 @Props/gone.png"],
            "@Props/sign.jm @Props/four.png null")
        self.same(f, ["above", "south", "west", "north", "east", "30", "100", "170"])
        self.same(f, ["above", "100"], low=True)

    def test_props_lean_and_repeat_as_the_slow_way_has_them(self):
        X, Z = np.meshgrid(np.arange(129.0), np.arange(129.0))
        edge = np.minimum(np.minimum(X, 128 - X), np.minimum(Z, 128 - Z))
        f = self.track(heights=40 + 12 * np.sin(X / 9) * np.cos(Z / 13) * np.clip(edge / 20, 0, 1), name="Lean", tiles="texture @Lean/dirt.png\n", high=60)
        self.stand(f)
        rows = self.panels(f, ["a-repeat.png", "b_repeat.png", "c-Repeat.png", "d-repeat-2.png", "e-repeat.seq", "f.seq"])
        rows += [re.sub(r"(\S+) 64\] 0", rf"\1 {z}] {turn}", r) for z, turn in ((24, 2.2), (44, -.8), (94, 1), (110, 3)) for r in rows]
        self.stand(f, [r.replace(" 0 ", " 3 ", 1) for r in rows], gate="@Lean/sign.jm @Lean/four.png null")
        self.same(f, ["above", "south", "west", "north", "east", "30", "100", "170"])

    def test_it_finds_pictures_where_the_slow_way_does(self):
        with open(os.path.join(self.game, "Packed.saf"), "wb") as h:      # another track, only there as an archive
            Image.new("RGB", (32, 32), self.BLUE).save(os.path.join(self.dir, "blue.png"))
            with open(os.path.join(self.dir, "blue.png"), "rb") as b:
                data = b.read()
            h.write(b"3 Packed/desc\n%d Packed/blue.png\n-\nabc" % len(data) + data)
        self.same(self.track(["[64 64] 0 60 1 @Packed/blue.png"], name="Borrows", tiles="texture @Borrows/dirt.png\n"), ["above"])
        aimx = os.path.join(self.dir, "aimx")
        for root, name, colour in ((self.game, "T", self.RED), (aimx, "T", self.GREEN), (aimx, "T_backup_monday", self.BLUE)):
            f = self.track(["[64 64] 0 60 1 @T/mark.png"], root=root, name=name)
            Image.new("RGB", (32, 32), colour).save(os.path.join(f, "mark.png"))
            self.same(f, ["above"])

    def test_a_ride_is_saved_as_a_video(self):
        from mxslib import viewer
        def boxes(data):
            i = 0
            while i + 8 <= len(data):
                n = int.from_bytes(data[i:i + 4], "big")
                n, head = (int.from_bytes(data[i + 8:i + 16], "big"), 16) if n == 1 else (n or len(data) - i, 8)
                yield data[i + 4:i + 8], data[i + head:i + n]
                i += n
        f, out, told = self.track(), os.path.join(self.dir, "ride.mp4"), []
        self.assertEqual(viewer.film(f, "T", out, 20, .5, 640, tell=told.append), .5)
        self.assertEqual((told[-1], told), (100, sorted(told)))
        with open(out, "rb") as h:
            moov = dict(boxes(dict(boxes(h.read()))[b"moov"]))
        size = lambda b: int.from_bytes(b, "big")
        head, track = moov[b"mvhd"], dict(boxes(moov[b"trak"]))[b"tkhd"]
        self.assertEqual(head[0], 0)
        self.assertAlmostEqual(size(head[16:20]) / size(head[12:16]), .5, delta=.02)
        self.assertEqual((size(track[-8:-4]) >> 16, size(track[-4:]) >> 16), (640, 360))
        with self.assertRaisesRegex(SpecError, "no lap to ride"):
            viewer.film(self.track(name="Loose", lap=()), "Loose", os.path.join(self.dir, "none.mp4"))
        with self.assertRaisesRegex(SpecError, "ft long"):
            viewer.film(f, "T", os.path.join(self.dir, "none.mp4"), at=9999)
        with self.assertRaisesRegex(SpecError, "multiple of 32"):
            viewer.film(f, "T", os.path.join(self.dir, "none.mp4"), width=1000)
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".mp4")], ["ride.mp4"])

    def test_a_track_without_a_lap_shows_whole(self):
        for name, gates in (("Loose", {"lap": ()}), ("Outside", {"deep": 80})):
            f = self.track(["[8 8] 0 12 1 @T/red.png"], name=name, tiles=f"texture @{name}/dirt.png\n", **gates)
            self.same(f, ["above", "south"])


class ViewerFallback(MadeUp):
    def test_the_slow_way_draws_when_the_viewer_cannot(self):
        import contextlib
        import io
        import mxs
        self.track()
        broken = os.path.join(self.dir, "broken.exe")
        with open(broken, "w") as h:
            h.write("not a program")
        for given, extra in ((os.path.join(self.dir, "none.exe"), []), (broken, []), ("", ["--no-gpu"])):
            said, out = io.StringIO(), os.path.join(self.dir, f"out{len(given)}")
            with mock.patch.dict(os.environ, MXS_VIEWER=given), contextlib.redirect_stdout(said), \
                    mock.patch.object(sys, "argv", ["mxs.py", "preview", "T", "--view", "above", "--out", out, *extra]):
                with self.assertRaises(SystemExit) as e:
                    mxs.main()
            self.assertEqual(e.exception.code, 0)
            self.assertIn("without the graphics card", said.getvalue())
            self.assertTrue(os.path.isfile(os.path.join(out, "T_preview_above.jpg")))

    def test_the_window_says_why_it_cannot_open(self):
        from mxslib import viewer
        with mock.patch.dict(os.environ, MXS_VIEWER=os.path.join(self.dir, "none.exe")):
            with self.assertRaisesRegex(SpecError, "cannot open the viewer"):
                viewer.fly(self.track(), "T")
            with self.assertRaisesRegex(SpecError, "cannot make a video"):
                viewer.film(os.path.join(self.game, "T"), "T", os.path.join(self.dir, "x.mp4"))


class Scenery(Base):
    """The scenery comes with the plugin, so a track is built and ridden without its makers' tracks installed
    (the tests that build the examples check that nothing else is pointed at)."""
    PACKS = ("miami-sx", "oakhill-mx", "cj-dustbowl")
    PATHS = ("statues", "gate", "decals", "banner_textures", "paddock_textures")

    def pack(self, change):
        """The supercross example on a pack of the rider's own, kept beside the track file."""
        with open(os.path.join(ROOT, "packs", "miami-sx.json")) as f:
            pack = json.load(f)
        change(pack)
        with open(os.path.join(self.dir, "mine.json"), "w") as f:
            json.dump(pack, f)
        return dict(load("sx"), pack="mine")

    def test_a_track_can_still_point_at_the_installed_one(self):
        d = dict(load("sx"), own_assets=False)
        self.assertIn("missing file", self.problems(d))          # it is not installed here
        self.assertEqual(self.others(d["name"]), {"26bhfsxrd1miami"})
        self.assertFalse([f for f in os.listdir(os.path.join(self.dir, d["name"])) if f.startswith("own-")])

    def test_only_a_file_the_plugin_lacks_comes_from_the_installed_track(self):
        there = os.path.join(self.game, "26BHFSXRd1Miami", "statue")
        os.makedirs(there)
        for f in ("extra.png", "startpadblack.png"):          # the second comes with the plugin, which looks different
            Image.new("RGB", (4, 4), (9, 8, 7)).save(os.path.join(there, f))
        d = self.pack(lambda p: p["statues"]["finish"].update(texture="statue/extra.png"))
        self.assertEqual(self.problems(d), "")
        self.assertEqual(self.others(d["name"]), set())
        with Image.open(os.path.join(self.dir, d["name"], "own-statue-extra.png")) as im:
            self.assertEqual(im.getpixel((0, 0)), (9, 8, 7))
        with Image.open(os.path.join(self.dir, d["name"], "own-statue-startpadblack.png")) as im:
            self.assertGreater(im.size[0], 4)

    def test_installed_tracks_are_left_unopened_when_the_plugin_has_the_file(self):
        with mock.patch.object(saf, "source_dir", side_effect=AssertionError("looked for the installed track")):
            p = saf.borrowed("cj_dustbowl", "tileinfo")
        self.assertEqual(p, os.path.join(ROOT, "assets", "cj_dustbowl", "tileinfo"))

    def test_a_file_that_is_nowhere_is_reported(self):
        d = self.pack(lambda p: p["statues"]["finish"].update(texture="statue/nowhere.png"))
        self.assertEqual(self.problems(d), "missing file: 26BHFSXRd1Miami/statue/nowhere.png")

    def test_a_pack_of_your_own_points_at_its_installed_track(self):
        shutil.copytree(os.path.join(ROOT, "assets", "26BHFSXRd1Miami"), os.path.join(self.game, "another"))
        d = self.pack(lambda p: p.update(track="another"))
        self.problems(d)
        self.assertIn("another", self.others(d["name"]))

    def test_everything_a_pack_names_is_here_and_its_maker_is_credited(self):
        with open(os.path.join(ROOT, "assets", "CREDITS.md"), encoding="utf-8") as f:
            credits = f.read()
        self.assertIn("not covered by the plugin's MIT licence", credits)

        def names(v):
            if isinstance(v, dict) and "parts" in v:
                yield from (m + s for m in v["models"] for s, _ in v["parts"])
                yield from (p for _, p in v["parts"])
            elif isinstance(v, (dict, list)):
                for x in v.values() if isinstance(v, dict) else v:
                    yield from names(x)
            elif isinstance(v, str):
                yield v
        for name in self.PACKS:
            with open(os.path.join(ROOT, "packs", name + ".json")) as f:
                pack = json.load(f)
            wanted = {"tileinfo", *pack["copy_files"], *names([pack[k] for k in self.PATHS if k in pack])}
            if "block_texture" in pack:
                wanted |= {pack["block_texture"].format(c) for c in pack["block_colours"] + [pack["start_colour"]]}
            for w in wanted:
                track, path = w[1:].split("/", 1) if w.startswith("@") else (pack["track"], w)
                self.assertTrue(os.path.isfile(os.path.join(ROOT, "assets", track, path)), f"{name}: {w}")
                self.assertIn(track, credits)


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

    def test_every_command_is_in_a_skill(self):
        import re
        import subprocess
        tool = os.path.join(ROOT, "scripts", "mxs.py")
        usage = subprocess.run([sys.executable, "-B", tool, "-h"], capture_output=True, text=True, check=True).stdout
        commands = set(re.search(r"\{([\w,]+)\}", usage)[1].split(","))
        told = set()
        for root, _, files in os.walk(os.path.join(ROOT, "skills")):
            for n in files:
                with open(os.path.join(root, n), encoding="utf-8") as f:
                    told |= set(re.findall(r"`(\w+) [^`]*[A-Z\[]", f.read()))
        self.assertIn("preview", commands)
        self.assertEqual(commands - told, set())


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
        root, exe = self.game, os.path.join(self.dir, "mx.exe")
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
        root = self.game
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
        root = self.game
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

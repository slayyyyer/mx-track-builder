"""Real ground: fetching it, reading the jumps in it and building on it. Nothing here goes online."""
import contextlib
import io
import json
import os
import sys
import urllib.error
from unittest import mock

import numpy as np
import yaml
from PIL import Image
from scipy.ndimage import gaussian_filter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tracks import Base  # noqa: E402  (also puts scripts on the path)

import mxs  # noqa: E402
from mxslib import real, terrain  # noqa: E402
from mxslib.build import build  # noqa: E402
from mxslib.check import check  # noqa: E402
from mxslib.layout import SpecError, Track  # noqa: E402
from mxslib.shapes import make  # noqa: E402

SIZE = 1228.8                                        # res 9, scale 1.2


class Fetching(Base):
    def test_places_land_where_surveyors_put_them(self):
        for lat, lon, east, north, zone in ((45, -93, 500000, 4982950.4, 15), (43.642567, -79.387139, 630084, 4833438, 17)):
            e, n, z = real.utm(lat, lon)
            self.assertEqual(z, zone)
            self.assertAlmostEqual(e, east, delta=1)
            self.assertAlmostEqual(n, north, delta=1)

    def test_a_dropped_connection_is_tried_again(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value.read.return_value = b"ok"
        with mock.patch("urllib.request.urlopen", side_effect=[ConnectionResetError(), urllib.error.URLError("busy"), answer]), \
                mock.patch("time.sleep"):
            self.assertEqual(real.fetch("https://example.invalid"), b"ok")
        with mock.patch("urllib.request.urlopen", side_effect=ConnectionResetError()), mock.patch("time.sleep"), \
                self.assertRaisesRegex(SpecError, "did not answer"):
            real.fetch("https://example.invalid")

    def service(self, fine=1, photo=True):
        def fetch(url, tries=8, **q):
            if "getSamples" in url:
                return json.dumps({"samples": [{"value": "200", "attributes": {"Name": "Survey_1", "LowPS": fine}}]}).encode()
            out = io.BytesIO()
            if "Elevation" in url:
                m = int(q["size"].split(",")[0])
                x0, z0, x1, z1 = map(float, q["bbox"].split(","))
                self.assertAlmostEqual((x1 - x0) / m * (m - 1) * real.FT, 1000, places=3)     # edge to edge of the map
                H = np.full((m, m), 200, np.float32)
                H[:, m // 2:] = 210
                H[3, 3] = -999999
                Image.fromarray(H).save(out, "TIFF")
            elif photo:
                Image.new("RGB", (1600, 1600)).save(out, "JPEG")
            else:
                raise SpecError("no photo today")
            return out.getvalue()
        return mock.patch.object(real, "fetch", fetch)

    def run_tool(self, *args):
        said = io.StringIO()
        with mock.patch.object(sys, "argv", ["mxs.py", *map(str, args)]), contextlib.redirect_stdout(said), self.assertRaises(SystemExit) as e:
            mxs.main()
        return e.exception.code, said.getvalue()

    def test_grab_saves_feet_and_pictures_and_never_replaces_unasked(self):
        go = ("grab", 44, -92, "--name", "Place", "--size", 1000, "--out", self.dir)
        with self.service():
            code, said = self.run_tool(*go)
            self.assertEqual(code, 0)
            self.assertIn("Survey_1", said)
            self.assertIn("there already", self.run_tool(*go)[0])
            self.assertEqual(self.run_tool(*go, "--again")[0], 0)
        for f in ("Place_ground.npz", "Place_ground.png", "Place_ground_photo.jpg"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, f)), f)
        with np.load(os.path.join(self.dir, "Place_ground.npz")) as d:
            self.assertAlmostEqual(float(np.ptp(d["heights"])), 32.81, places=1)                 # 10 m, and the hole is filled
        with self.service(fine=10, photo=False):
            code, said = self.run_tool(*go, "--again")
            self.assertEqual(code, 0)
            self.assertIn("too far apart for jumps", said)
            self.assertIn("no aerial photo", said)

    def test_places_it_cannot_do_explain_themselves(self):
        for lat, lon, size, text in ((48.8, 2.3, 2048, "not in the United States"), (44, -92, 20, "500 to 8192")):
            with self.assertRaisesRegex(SpecError, text):
                real.grab(lat, lon, size, os.path.join(self.dir, "x.npz"))


class OnRealGround(Base):
    """A made-up survey: a hillside with three jumps on the lap and a knoll away from it, seen as sharply as a survey sees."""
    LINE = [dict(xz=[300, 300], radius=60), dict(xz=[900, 300], radius=60), dict(xz=[900, 900], radius=60),
            dict(xz=[300, 900], radius=60)]
    JUMPS = ((480, dict(type="jump", height=6, up=24, top=12, down=16, ease_in=12, ease_out=12)),
             (580, dict(type="stepdeck", height=6, up=20, deck=45, down=14, lip_length=8, lip=0, ease_in=14, ease_out=16, knee=10, over=10)),
             (720, dict(type="bump", height=2.5, length=36)))

    def survey(self, fine=1.0, size=SIZE):
        m = int(size / real.FT) + 2
        x = np.linspace(0, size, m)
        k = 4                                        # drawn finely, then smeared and thinned out
        X, Z = np.meshgrid(np.linspace(0, size, (m - 1) * k + 1), np.linspace(0, size, (m - 1) * k + 1))
        self.hill = lambda x, z: .05 * x + 12 * np.sin(z / 260) + 25 * np.exp(-((x - 600) ** 2 + (z - 600) ** 2) / 9000)
        H = self.hill(X, Z)
        for at, p in self.JUMPS:
            H += make(p)[0](X - at) * (np.abs(Z - 300) < 30)
        H = gaussian_filter(H, 3 / (x[1] / k))[::k, ::k]
        with open(os.path.join(self.dir, "Place_ground.npz"), "wb") as f:
            np.savez_compressed(f, heights=(H - H.min()).astype(np.float32), size=size, at=np.array([44., -92.]), survey="S", fine=fine, low=0)
        self.low = H.min()

    def track(self, **more):
        return self.spec(dict(dict(name="RealTest", type="mx", real="Place_ground.npz", line=self.LINE, settings=dict(res=9, scale=1.2),
                                   ground=dict(rough=0), finish=dict(straight=2, at=100),
                                   start=dict(path=[[1100, 1010, 84], [900, 980, 50], [700, 930, 30], [560, 900, 22]]),
                                   dress=dict(trees=0, trees2=0, bushes=0, grass=0)), **more))

    def test_jumps_come_back_at_their_real_size_and_place(self):
        self.survey()
        t = Track(self.track())
        found = real.read_jumps(t)
        self.assertEqual(len(found), 3)
        for (at, p), (k, f, err) in zip(self.JUMPS, found):
            f = dict(f)
            s = t.curve.knots[k] + f.pop("at")
            q = np.arange(0, 200, .5)
            top = lambda g, a: float(a + q[g(q) >= g(q).max() * .9].mean())
            self.assertLess(err, .4)
            self.assertAlmostEqual(make(f)[0](q).max(), p["height"], delta=.9)
            self.assertAlmostEqual(t.curve.at(top(make(f)[0], s))[0], top(make(p)[0], at), delta=5)

    def test_the_jumps_command_writes_a_track_that_builds_clean_and_matches(self):
        self.survey()
        new = os.path.join(self.dir, "new.yaml")
        with mock.patch.object(sys, "argv", ["mxs.py", "jumps", self.track(), "--into", new]), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
            mxs.main()
        self.assertEqual(e.exception.code, 0)
        with open(new, encoding="utf-8") as f:
            self.assertEqual(sum(len(p.get("features", [])) for p in yaml.safe_load(f)["line"]), 3)
        t, out, _ = build(new, self.dir)
        self.assertEqual(check(new, self.dir)[0], [])
        H, D = terrain.build(t)
        real_ground = t.real.ground(t)
        X, Z = np.meshgrid(np.arange(t.n) * t.scale, np.arange(t.n) * t.scale)
        away = (D > t.edge + 60) & ((X < 480) | (Z < 780))                                   # and off the start
        self.assertLess(np.abs(H - real_ground)[away].max(), 0.5)    # hills off the lap are untouched
        x = np.arange(400, 830, 2.0)
        self.assertLess(np.abs(terrain.sample(H, t.scale, x, x * 0 + 300) - terrain.sample(real_ground, t.scale, x, x * 0 + 300)).max(), 1.6)
        with open(os.path.join(out, "mxs-tracks.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["real_ground"], "S")

    def test_without_features_the_real_jumps_are_gone_and_leave_no_steps(self):
        self.survey()
        t = Track(self.track())
        H, _ = terrain.outdoor_ground(t)
        x = np.arange(440, 800, 2.0)
        h = terrain.sample(H, t.scale, x, x * 0 + 300) + self.low
        self.assertLess(np.abs(h - self.hill(x, 300)).max(), 1.2)

    def test_a_jump_that_runs_into_a_long_rise_leaves_no_step(self):
        s = np.arange(0, 1200, 1.0)
        above = 12 * np.exp(-((s - 300) / 20) ** 2) + 5 * ((s > 330) & (s < 640)) * np.minimum(1, (640 - s) / 60)
        above = gaussian_filter(above, 4)
        taken = np.zeros(len(s))
        for a, b, _, g in real.standing(above, 1.0):
            taken[np.arange(a, b + 1) % len(s)] = g
        self.assertGreater(taken.max(), 7)
        self.assertLess(np.abs(np.diff(taken)).max(), 1.0)
        self.assertLess(taken[400:600].max(), 1)     # the rise itself is ground

    def test_what_it_cannot_use_explains_itself(self):
        self.survey()
        for more, text in ((dict(real="Nowhere.npz"), "grab"), (dict(settings=dict(res=9, scale=1.0)), "--size 1024"),
                           (dict(line=None, straights=[]), "`line`"), (dict(type="sx"), "outdoor")):
            with self.subTest(text), self.assertRaises(SpecError) as e:
                Track(self.track(**more))
            self.assertIn(text, str(e.exception))
        self.survey(fine=10)
        with mock.patch.object(sys, "argv", ["mxs.py", "jumps", self.track()]), self.assertRaises(SystemExit) as e:
            mxs.main()
        self.assertIn("10 m apart", str(e.exception.code))

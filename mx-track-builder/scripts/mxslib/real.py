"""Real ground: heights measured from the air (USGS 3DEP, free, United States) and the jumps that show in them."""
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from .shapes import SpecError, make

FT = 3.280839895                                     # feet in a metre
HEIGHTS = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer"
PHOTOS = [f"https://imagery.nationalmap.gov/arcgis/rest/services/{s}/ImageServer" for s in ("USGSNAIPPlus", "USGSNAIPImagery")]
CREDIT = "Heights: U.S. Geological Survey, 3D Elevation Program (public domain)"
SHARP = 1.5                                          # metres between heights, at most, for jumps to show
STEEPEST = 36.0                                      # degrees from level: nearly no outdoor takeoff measured is steeper
LONGEST = 150.0                                      # ft: anything in the lane longer than this is the hill, not a jump
SOFT = 3.0                                           # ft the survey smears a sharp edge over


# --- fetching -------------------------------------------------------------------------------------------------------

def fetch(url, tries=8, **q):
    """One answer from a map service, asked again when it drops the connection, as these do when they are busy."""
    ask = urllib.request.Request(url + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "mx-track-builder"})
    for k in range(tries):
        try:
            with urllib.request.urlopen(ask, timeout=30) as r:
                return r.read()
        except (OSError, urllib.error.URLError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code < 500:
                raise SpecError(f"the map service refused the request: {e}")
            err = e
            time.sleep(min(1 + k, 4))
    raise SpecError(f"the map service did not answer after {tries} tries ({getattr(err, 'reason', err)}); try again in a minute")


def utm(lat, lon):
    """Metres east and north in the place's UTM zone, and that zone's number (NAD83)."""
    zone = int((lon + 180) // 6) + 1
    a, f = 6378137.0, 1 / 298.257222101
    e2 = f * (2 - f)
    p, d = math.radians(lat), math.radians(lon - (zone * 6 - 183))
    N = a / math.sqrt(1 - e2 * math.sin(p) ** 2)
    T, ep = math.tan(p) ** 2, e2 / (1 - e2)
    C, A = ep * math.cos(p) ** 2, d * math.cos(p)
    M = a * ((1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256) * p
             - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * p)
             + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * p) - 35 * e2 ** 3 / 3072 * math.sin(6 * p))
    x = N * (A + (1 - T + C) * A ** 3 / 6 + (5 - 18 * T + T * T + 72 * C - 58 * ep) * A ** 5 / 120)
    y = M + N * math.tan(p) * (A * A / 2 + (5 - T + 9 * C + 4 * C * C) * A ** 4 / 24
                               + (61 - 58 * T + T * T + 600 * C - 330 * ep) * A ** 6 / 720)
    return 500000 + 0.9996 * x, 0.9996 * y, zone


def survey(lat, lon):
    """Which survey the heights at a place come from, and metres between its heights."""
    r = json.loads(fetch(HEIGHTS + "/getSamples", geometryType="esriGeometryMultipoint", returnFirstValueOnly="true", outFields="*",
                         f="json", geometry=json.dumps({"points": [[lon, lat]], "spatialReference": {"wkid": 4326}})))
    got = r.get("samples")
    if not got or str(got[0].get("value")) == "NoData":
        raise SpecError(f"there are no heights for {lat:g}, {lon:g}; this source covers the United States only")
    a = got[0].get("attributes") or {}
    return str(a.get("Name", "unknown")), float(a.get("LowPS") or 99)


def grab(lat, lon, size, path):
    """Saves a square of real ground `size` ft wide round a place as `path` (.npz), with a shaded picture and an
    aerial photo beside it to trace the lap on. North is up, as z runs down the map."""
    if not (15 < lat < 72 and -180 <= lon < -64):
        raise SpecError(f"{lat:g}, {lon:g} is not in the United States; give latitude, then longitude (negative for west)")
    if not 500 <= size <= 8192:
        raise SpecError("--size is 500 to 8192 ft")
    e, n, zone = utm(lat, lon)
    wide = size / FT
    m = int(math.ceil(wide)) + 1                     # heights on the map's edges as well, about 1 m apart
    r = wide / 2 + wide / (m - 1) / 2                # a picture's outermost points are half a pixel in from its edge
    box = dict(bbox=f"{e - r},{n - r},{e + r},{n + r}", bboxSR=26900 + zone, imageSR=26900 + zone, f="image")
    stem = os.path.splitext(path)[0]
    with ThreadPoolExecutor(1) as other:             # the photo comes from another server, so ask for it meanwhile
        photo = other.submit(aerial, box, size, stem + "_photo.jpg")
        name, fine = survey(lat, lon)
        raw = fetch(HEIGHTS + "/exportImage", size=f"{m},{m}", format="tiff", pixelType="F32",
                    interpolation="RSP_BilinearInterpolation", **box)
    try:
        H = np.array(Image.open(BytesIO(raw)), float)
    except OSError:
        raise SpecError(f"the height service sent no picture: {raw[:200].decode('latin-1')}")
    if H.shape != (m, m):
        raise SpecError(f"the height service sent {H.shape} heights, not {m} x {m}")
    H = filled(H)
    low = float(H.min())
    H = ((H - low) * FT).astype(np.float32)
    with open(path, "wb") as f:
        np.savez_compressed(f, heights=H, size=float(size), at=np.array([lat, lon]), survey=name, fine=fine, low=low * FT)
    shaded(H, size).save(stem + ".png")
    return dict(survey=name, fine=fine, relief=float(H.max()), picture=stem + ".png", photo=photo.result())


def aerial(box, size, path):
    """Saves a photo from the air of the same square; its path, or None if neither service gives one."""
    for url in PHOTOS:
        try:
            raw = fetch(url + "/exportImage", tries=5, size="1600,1600", format="jpgpng", bandIds="0,1,2", **box)
            ruled(Image.open(BytesIO(raw)).convert("RGB"), size).save(path, quality=90)
            return path
        except (SpecError, OSError):                 # the heights are what matters
            pass
    return None


def filled(H):
    """Holes (water, the edge of a survey) take the height nearest to them."""
    hole = ~np.isfinite(H) | (H < -500) | (H > 9000)
    if hole.mean() > .5:
        raise SpecError("more than half of that square has no heights; move it")
    if hole.any():
        H = H[tuple(ndimage.distance_transform_edt(hole, return_distances=False, return_indices=True))]
    return H


def shaded(H, size, px=1600, rule=True):
    """The ground from above with the light in the north-west, its larger hills toned down so jumps show."""
    step = size / (H.shape[0] - 1)
    H = np.asarray(H, float)
    gz, gx = np.gradient(H - .6 * ndimage.gaussian_filter(H, 40 / step), step)
    s = np.clip((.55 * gx + .55 * gz + .62) / np.sqrt(gx * gx + gz * gz + 1), 0, 1)
    im = Image.fromarray(np.uint8(s * 255)).resize((px, px), Image.BICUBIC).convert("RGB")
    return ruled(im, size) if rule else im


def ruled(im, size):
    """Lines every 100 ft, numbered every 200, so points can be read off in the map's own feet."""
    k, d = im.width / size, ImageDraw.Draw(im, "RGBA")
    for v in range(100, int(size), 100):
        c = (255, 230, 60, 120 if v % 200 == 0 else 45)
        d.line([(v * k, 0), (v * k, im.height)], fill=c)
        d.line([(0, v * k), (im.width, v * k)], fill=c)
        if v % 200 == 0:
            for x, y in ((v * k + 2, 2), (2, v * k + 2)):
                d.text((x, y), str(v), fill=(255, 255, 90), stroke_width=2, stroke_fill=(0, 0, 0), font_size=17)
    return im


# --- the ground of a track ------------------------------------------------------------------------------------------

class Real:
    """The track file's `real`: a file `grab` saved, beside the track file."""

    def __init__(self, t, name):
        if not isinstance(name, str):
            raise SpecError("real is the name of a file made by `grab`, beside the track file")
        self.name, p = name, os.path.join(os.path.dirname(t.file), name)
        if not os.path.isfile(p):
            raise SpecError(f"real: there is no {name} beside the track file; make it with `grab`")
        try:
            with np.load(p, allow_pickle=False) as d:
                self.H, self.size, self.fine = d["heights"].astype(float), float(d["size"]), float(d["fine"])
                self.survey, self.place = str(d["survey"]), d["at"].tolist()
        except (OSError, ValueError, KeyError) as e:
            raise SpecError(f"real: {name} is not a file made by `grab` ({e})")
        if abs(self.size - t.world) > 1:
            raise SpecError(f"real: {name} is {self.size:g} ft wide and this track's map {t.world:g} ft; "
                            f"grab it again with --size {t.world:g}, or change settings res and scale")

    def ground(self, t):
        """Its heights on the track's grid."""
        q = np.arange(t.n) * (self.H.shape[0] - 1) / (t.n - 1)
        C = ndimage.spline_filter1d(self.H, axis=0, mode="nearest")
        C = ndimage.spline_filter1d(C, axis=1, mode="nearest")
        A = np.empty((t.n, t.n))
        for r in range(0, t.n, 256):                 # in rows, to keep memory down
            z, x = np.meshgrid(q[r:r + 256], q, indexing="ij")
            A[r:r + 256] = ndimage.map_coordinates(C, [z, x], order=3, mode="nearest", prefilter=False)
        return A

    def heights(self, x, z):
        k = (self.H.shape[0] - 1) / self.size
        return ndimage.map_coordinates(self.H, [np.asarray(z) * k, np.asarray(x) * k], order=1, mode="nearest")

    def along(self, c):
        """The ground down the middle of the lane, every step of the line, and how far it stands above the ground
        without its jumps. The middle half of the lane counts, so one rut or a trace a few feet off does not matter."""
        sides = np.linspace(-.5, .5, 7)[:, None] * c.hw
        h = np.median([self.heights(*c.at(c.s, s)) for s in sides], axis=0)
        above = h - under(h, c.step)
        keep = np.zeros(len(h))
        self.found = standing(above, c.step)
        for a, _, _, g in self.found:
            i = np.arange(a, a + len(g)) % len(h)
            keep[i] = np.maximum(keep[i], g)
        return h, keep

    def jumps(self, c):
        """(step it starts at, heights) of every jump on the lap; those that share a dip come as one."""
        self.along(c)
        out = []
        for a, b, _, g in self.found:
            if out and out[-1][0] + len(out[-1][1]) - 1 == a:
                out[-1] = out[-1][0], np.r_[out[-1][1][:-1], g]
            else:
                out.append((a, g))
        return out


def under(h, step, longest=LONGEST):
    """The ground a lap's jumps stand on: a smooth curve that keeps to the low side of the heights. Round a loop."""
    from scipy.linalg import solveh_banded
    n, pad = len(h), int(3 * longest / step)
    y = np.pad(h, pad, "wrap")
    m, lam = len(y), (longest / step / (2 * math.pi)) ** 4
    band = np.zeros((3, m))                          # lam * (second differences)' (second differences)
    band[2] = 6
    band[2, [0, -1]], band[2, [1, -2]] = 1, 5
    band[1, 1:], band[1, [1, -1]] = -4, -2
    band[0, 2:] = 1
    band *= lam
    w = np.ones(m)
    for _ in range(12):
        A = band.copy()
        A[2] += w
        z = solveh_banded(A, w * y)
        w = np.where(y > z + .15, .02, 1.0)
    return z[pad:pad + n]


def lumps(above, step, least=1.2):
    """(start, end, crest) steps of everything that stands `least` ft or more above the ground, split where it dips
    by a third or more. The end can run past the end of the lap."""
    n = len(above)
    v = ndimage.gaussian_filter1d(above, 2 / step, mode="wrap")
    low = int(np.argmin(v))                          # count from a low spot, so none is cut in two
    v = np.roll(v, -low)
    v = np.r_[v, v[0]]
    out = []
    on = np.flatnonzero(np.diff(np.r_[0, (v > .25).astype(int), 0]))
    for a, b in zip(on[::2], on[1::2]):
        if v[a:b].max() < least:
            continue
        tops = [i for i in range(a, b) if v[i] >= least * .8 and v[i] == v[max(a, i - int(7 / step)):i + int(7 / step) + 1].max()]
        cuts, kept = [], []
        for i in tops:
            if kept:
                j = kept[-1] + int(np.argmin(v[kept[-1]:i + 1]))
                if v[j] > .67 * min(v[kept[-1]], v[i]):          # hardly a dip: one lump, its higher top
                    kept[-1] = max(kept[-1], i, key=lambda q: v[q])
                    continue
                cuts.append(j)
            kept.append(i)
        for s, e, top in zip([a] + cuts, cuts + [b], kept):
            if 8 <= (e - s) * step <= 1.3 * LONGEST and v[top] >= least:
                out.append((int(s + low), int(e + low), int(top + low)))
    return out


def standing(above, step, least=1.2):
    """(start, end, crest, heights) of each jump, measured from the ground at its own two ends. An end shared with the
    next jump stays as it is, for the two of them share that dip; where nothing is taken off next to it, the ground
    there carries on under the jump, so that taking it off leaves no step."""
    n, L = len(above), lumps(above, step, least)
    while True:
        starts, ends, out = {a % n for a, _, _ in L}, {b % n for _, b, _ in L}, []
        for a, b, top in L:
            g = above[np.arange(a, b + 1) % n]
            foot = np.linspace(0 if a % n in ends else g[0], 0 if b % n in starts else g[-1], len(g))
            out.append((a, b, top, np.maximum(g - foot, 0)))
        keep = [o for o in out if o[3].max() >= least]
        if len(keep) == len(L):
            return out
        L = [o[:3] for o in keep]


# --- jumps ----------------------------------------------------------------------------------------------------------

# name of each value, a usual outdoor size, least and most
KINDS = {
    "bump": (("height", 2.2, .8, 16), ("length", 36, 10, 120)),
    "jump": (("height", 4.5, 1, 20), ("up", 18, 5, 34), ("top", 14, 6, 34), ("down", 15, 4, 28),
             ("ease_in", 14, 6, 26), ("ease_out", 14, 6, 30)),
    "stepdeck": (("height", 6, 1.5, 20), ("up", 20, 6, 34), ("deck", 40, 22, 110), ("down", 14, 4, 28)),
}
DECK = dict(lip_length=8.0, lip=0.0, ease_in=14.0, ease_out=16.0, knee=10.0, over=10.0)


def shape_of(kind, v):
    p = dict(type=kind, **{k: float(x) for (k, *_), x in zip(KINDS[kind], v)})
    return dict(p, **DECK) if kind == "stepdeck" else p


def blurred(q, at, p):
    """A shape as the survey would have seen it: its edges smeared over a few feet. q is evenly spaced."""
    f, _ = make(p)
    return ndimage.gaussian_filter1d(f(q - at), SOFT / (q[1] - q[0]), mode="nearest")


def fit(q, h, crest, slope=0.0):
    """The sharp jump that, smeared the way the survey smears, comes closest to heights h at feet q: (feet where it
    starts, its values, how far off it is in ft). `slope` is how steeply the ground under its face climbs, ft per ft."""
    from scipy.optimize import least_squares
    best, wide, tall = None, q[-1] - q[0], float(h.max())
    for kind, vals in KINDS.items():
        lo, hi = np.array([v[2] for v in vals], float), np.array([v[3] for v in vals], float)
        usual = np.array([v[1] for v in vals], float)
        if kind != "bump":                           # sharper than it was seen, but no cliff made out of a low swell
            deg = lambda v: math.degrees(math.atan(v))
            seen = np.gradient(h, q[1] - q[0])
            hi[1] = np.clip(min(deg(math.tan(math.radians(STEEPEST)) - max(slope, 0)), deg(1.25 * seen.max()) + 2), lo[1] + 2, hi[1])
            down = [v[0] for v in vals].index("down")
            hi[down] = np.clip(deg(-1.25 * seen.min()) + 2, lo[down] + 2, hi[down])
        first = usual.copy()
        first[0] = tall
        if kind != "jump":
            first[1 if kind == "bump" else 2] = .85 * wide if kind == "bump" else .4 * wide
        span = hi - lo
        first = np.clip(first, lo + .01 * span, hi - .01 * span)

        def off(v):
            try:
                p = shape_of(kind, v[1:])
                seen, end = blurred(q, v[0], p), v[0] + make(p)[1]
            except SpecError:                        # a deck too short for its curves
                return np.full(len(q) + len(usual) + 2, 9.0)
            over = .3 * np.maximum([q[0] - v[0], end - q[-1]], 0)    # keep off the jumps either side
            pull = .12 * (v[1:] - usual) / span      # what the survey cannot tell stays near the usual size
            pull[0] = 0
            return np.r_[(seen - h) / math.sqrt(len(q)), pull, over]
        try:
            length = make(shape_of(kind, first))[1]
        except SpecError:
            continue
        at = crest - length / 2 if kind == "bump" else q[0] + max(0, (wide - length) / 2)
        at = float(np.clip(at, q[0] - 24, crest - 1))
        r = least_squares(off, np.r_[at, first], bounds=(np.r_[q[0] - 25, lo], np.r_[crest, hi]),
                          x_scale=np.r_[10, span], diff_step=1e-3, max_nfev=40)
        p = shape_of(kind, r.x[1:])
        err = float(np.sqrt(np.mean((blurred(q, r.x[0], p) - h) ** 2)))
        score = err + dict(bump=0, jump=.05, stepdeck=.08)[kind]     # the plainer shape when it does as well
        if best is None or score < best[0]:
            best = score, float(r.x[0]), p, err
    return best[1:]


def read_jumps(t):
    """Every jump the real ground shows along the lap, sharpened: (point, feature for the track file, ft off)."""
    c = t.curve
    h, above = t.real.along(c)
    climb = np.gradient(ndimage.gaussian_filter1d(h - above, 8 / c.step, mode="wrap"), c.step)
    n, out = len(above), []
    knots = np.r_[c.knots, c.lap]
    for a, b, top, g in t.real.found:
        room = int(4 / c.step)
        i = np.arange(a - room, b + room + 1)
        g = np.pad(g, room)
        at, p, err = fit(i * c.step, g, top * c.step, climb[np.arange(a, top + 1) % n].max())
        s = at % c.lap
        k = min(int(np.searchsorted(knots, s, "right")) - 1, len(c.pts) - 1)
        f = dict(p, at=round(s - float(knots[k]), 1))
        out.append((k, {q: v if isinstance(v, str) else round(float(v), 1) for q, v in f.items()}, err))
    return sorted(out, key=lambda o: (o[0], o[1]["at"]))

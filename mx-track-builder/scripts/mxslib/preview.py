"""Pictures of any track, installed or just built, without opening the game: its height map painted with its decals,
in its own light, and the props that stand on it. Decals turn, stretch and stack as they do in the game. The props'
shadows are left out."""
import collections
import math
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageColor

from .dress import sun
from .layout import game_dir
from .measure import Installed
from .props import Props
from .saf import source_dir
from .shapes import SpecError
from .terrain import facing

SIDES = {"south": 0, "west": 90, "north": 180, "east": 270}    # the side you stand on, and the compass way you then face
BUILT_IN = {"dirt": "#7c6351", "grass": "#6d8540", "muddywater": "#3e5e4b"}    # the game's own surfaces, on average
LOW_SUN = (-1.4, .85, -1.5), (1.4, 1.4, 1.4), (.3, .3, .3)      # from the north-west, 22 degrees up; its light; its shade
CORES = min(8, os.cpu_count() or 1)                  # how much of the computer to use at once
KEEP = 1 << 27                                       # pixels of pictures to hold on to: half a gigabyte
SHEER = 1e4                                          # feet per foot: steeper than any line of sight
BACKDROP = 28, 30, 34                                # beyond the map when the whole of it is in view
DECAL = re.compile(r"\s*\[\s*(\S+)\s+(\S+)\s*\]\s+(\S+)\s+(\S+)\s+(\S+)\s+@(\S+)")


def at(A, row, col):
    """A map or picture read between its pixels, and past its edge at the edge."""
    n, m = A.shape[:2]
    row, col = np.clip(row, 0, n - 1.01), np.clip(col, 0, m - 1.01)
    i, j = row.astype(np.int32), col.astype(np.int32)
    v, u = (row - i).astype(np.float32), (col - j).astype(np.float32)
    F, k = A.reshape(n * m, *A.shape[2:]), i * m + j
    a, b, c, d = (F.take(k + q, 0) for q in (0, 1, m, m + 1))
    if A.ndim == 3:
        u, v = u[..., None], v[..., None]
    return (a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v


def axes(yaw, pitch):
    """Ahead, right and up for a camera facing compass `yaw` (0 is up the map, 90 is right), tilted `pitch` deg down."""
    y, p = math.radians(yaw), math.radians(pitch)
    ahead = np.array([math.sin(y) * math.cos(p), -math.sin(p), -math.cos(y) * math.cos(p)])
    right = np.array([math.cos(y), 0, math.sin(y)])
    return ahead, right, np.cross(right, ahead)


def shared(work, n):
    """What work(first, last) returns for each strip of 0 to n, several strips at a time, joined in order."""
    cuts = np.unique(np.linspace(0, n, 4 * CORES + 1).astype(int)).tolist()
    with ThreadPoolExecutor(CORES) as pool:
        return np.concatenate(list(pool.map(work, cuts[:-1], cuts[1:])))


class Scene:
    def __init__(self, folder, name=None, low_sun=False, props=True):
        self.dir, self.name = folder, name or os.path.basename(os.path.normpath(folder))
        lost = [f for f in ("terrain.hf", "terrain.png", "timing_gates") if not os.path.isfile(os.path.join(folder, f))]
        if lost:
            raise SpecError(f"cannot draw {self.name}: there is no {' or '.join(lost)} in {folder}")
        t = Installed(folder)
        self.H, self.scale = t.heights().astype(np.float32), t.scale
        self.world = (len(self.H) - 1) * t.scale
        light = LOW_SUN if low_sun else sun(self.read("lighting"))
        self.sun = way, *self.shine = tuple(map(np.float32, light))    # the sun's colour, then the shade's
        self.light = facing(self.H, t.scale, way).astype(np.float32)
        rows = [m.groups() for m in map(DECAL.match, self.read("decals").splitlines()) if m]
        self.refs, self.decals = [r[5] for r in rows], np.array([r[:5] for r in rows], float).reshape(-1, 5)
        self.sizes, self.kept, self.loading, self.map = {}, {}, threading.Lock(), None
        self.lap, self.about = None, self.world * np.array([[0, 0], [1, 0], [1, 1], [0, 1]])
        try:
            lap = t.line()[0]
        except (IndexError, ValueError):             # its gates make no lap, so views show the whole map
            lap = np.full((1, 2), -1)
        used = np.vstack([lap] + [[[g[0], g[2]]] for g in t.gates])
        if used.min() >= 0 and used.max() <= self.world:         # some gates are left over from another track
            self.lap, berms = lap, 25 * np.array([[1, 0], [-1, 0], [0, 1], [0, -1]])
            self.about = np.clip((used[:, None] + berms).reshape(-1, 2), 0, self.world)
        self.bare = self.surfaces()
        self.props = Props(self) if props else None

    def read(self, f):
        p = os.path.join(self.dir, f)
        if not os.path.isfile(p):
            return ""
        with open(p, encoding="latin-1") as h:
            return h.read()

    # ---------------------------------------------------------------- pictures
    def find(self, ref):
        """The file a track calls @ref. The track's own name means the folder being drawn, so a build shows its own
        pictures while an older copy is installed, and so does a copy kept elsewhere as NAME_something."""
        track, _, path = ref.replace("\\", "/").partition("/")
        if not path:
            tries = [os.path.join(game_dir(), track)]
        else:
            away = os.path.dirname(os.path.abspath(self.dir)).lower() != os.path.abspath(game_dir()).lower()
            own = self.name.lower() == track.lower() or away and re.match(re.escape(track) + "[^a-z0-9]", self.name, re.I)
            tries = [os.path.join(d, path) for d in ([self.dir] if own else []) + [source_dir(track), self.dir]]
        return next((p for p in tries if os.path.isfile(p)), None)

    def load(self, ref, mode="RGB"):
        """The picture a track calls @ref, or None if it is missing or damaged."""
        p = self.find(ref)
        try:
            if p:
                with Image.open(p) as im:
                    return im.convert(mode)
        except OSError:
            pass

    def picture(self, ref, w, h):
        """A decal's picture to fill w by h pixels, halved until it is about that size but never enlarged, and the
        width and height of it that count. None if there is no such picture."""
        with self.loading:                           # one at a time: some are hundreds of megabytes
            im = None
            if ref not in self.sizes:
                im = self.load(ref, "RGBA")
                self.sizes[ref] = im and im.size
            if not self.sizes[ref]:
                return None
            pw, ph = self.sizes[ref]
            n = 2 ** min(7, max(0, round(math.log2(pw * ph / (w * h)) / 2)))
            if (ref, n) not in self.kept:
                im = (im or self.load(ref, "RGBA")).convert("RGBa").reduce(n)
                if sum(q.width * q.height for q in (im, *self.kept.values())) > KEEP:
                    self.kept.clear()
                self.kept[ref, n] = im
            return self.kept[ref, n], pw / n, ph / n

    def surfaces(self):
        """The average colour of the surface in each cell of the tilemap, which shows where no decal lies."""
        names = [re.search(r"^\s*texture\s+@(\S+)", b, re.M) for b in self.read("tileinfo").split("addtile")]
        p = os.path.join(self.dir, "tilemap")
        T = np.fromfile(p, np.uint8) if os.path.isfile(p) else np.zeros(1, np.uint8)
        n, colours = math.isqrt(len(T)), np.zeros((256, 3), np.uint8)
        for k in np.unique(T):
            ref = names[k][1] if k < len(names) and names[k] else "dirt.ppm"
            im = self.load(ref)
            colours[k] = (im.resize((1, 1), Image.BOX).getpixel((0, 0)) if im else
                          ImageColor.getrgb(BUILT_IN.get(ref.split(".")[0], BUILT_IN["dirt"])))
        return Image.fromarray(colours[T[:n * n].reshape(n, n)])

    # ---------------------------------------------------------------- ground
    def paint(self, x0, z0, w, h, ppf):
        """The decals on the ground from straight above, before any light falls on them: w by h ft from (x0, z0), at
        `ppf` pixels a foot."""
        W, H, cell = round(w * ppf), round(h * ppf), self.world / self.bare.width
        x, z, turn, size, wider = self.decals.T
        u, v, high, wide, c, s = (x - x0) * ppf, (z - z0) * ppf, size * ppf, size * wider * ppf, np.cos(turn), np.sin(turn)
        ru, rv = (abs(c) * wide + abs(s) * high) / 2, (abs(s) * wide + abs(c) * high) / 2
        seen = (high > 0) & (wide > 0) & (u + ru > 0) & (u - ru < W)

        def strip(top, end):
            box = x0, z0 + top / ppf, x0 + W / ppf, z0 + end / ppf
            out = self.bare.transform((W, end - top), Image.EXTENT, tuple(q / cell for q in box), Image.NEAREST)
            for k in np.flatnonzero(seen & (v + rv > top) & (v - rv < end)).tolist():
                got = self.picture(self.refs[k], wide[k], high[k])
                if not got:
                    continue
                pic, pw, ph = got
                l, r = max(0, math.floor(u[k] - ru[k])), min(W, math.ceil(u[k] + ru[k]))
                t, b = max(top, math.floor(v[k] - rv[k])), min(end, math.ceil(v[k] + rv[k]))
                kx, ky, du, dv = pw / wide[k], ph / high[k], l - u[k], t - v[k]    # from the ground back to the picture
                back = (c[k] * kx, -s[k] * kx, (du * c[k] - dv * s[k]) * kx + pw / 2,
                        s[k] * ky, c[k] * ky, (du * s[k] + dv * c[k]) * ky + ph / 2)
                bit = pic.transform((r - l, b - t), Image.AFFINE, back, Image.BILINEAR)
                out.paste(bit, (l, t - top), bit)
            return np.asarray(out)
        return Image.fromarray(shared(strip, H))

    def lit(self, paint, light):
        """Those colours under the track's own sun."""
        return np.clip(paint * (self.shine[1] + self.shine[0] * light[..., None]), 0, 255).astype(np.uint8)

    def above(self, size=2048):
        """The whole map from straight above."""
        n = len(self.light)
        light = Image.fromarray(self.light).resize((size, size), Image.BILINEAR, (.5, .5, n - .5, n - .5))
        im = Image.fromarray(self.paintings(None)[-1][3]).resize((size, size), Image.BOX)
        out = self.lit(np.asarray(im), np.asarray(light))
        if self.props and len(self.props.P):         # drawn twice the size, then halved, for clean edges
            top = float(self.H.max()) + 1000
            deep = top - np.asarray(Image.fromarray(self.H).resize((2 * size, 2 * size), Image.BILINEAR, (.5, .5, n - .5, n - .5)))
            out = self.props.draw(np.repeat(np.repeat(out, 2, 0), 2, 1), deep, (0, top, 0))
            return Image.fromarray(out).reduce(2)
        return Image.fromarray(out)

    # ---------------------------------------------------------------- cameras
    def height(self, p):
        return float(at(self.H, np.float64([p[1] / self.scale]), np.float64([p[0] / self.scale]))[0])

    def side(self, name, pitch=38, fov=38):
        """A camera out over one side of the map, with the whole lap and the start in its picture."""
        yaw = SIDES[name]
        ahead, right, up = axes(yaw, pitch)
        k, shape = math.tan(math.radians(fov) / 2), 16 / 9
        x, z = self.about.T
        Q = np.c_[x, at(self.H, z / self.scale, x / self.scale), z]
        mid, back = (Q.max(0) + Q.min(0)) / 2, 2 * self.world
        for _ in range(40):                          # slide it and move it closer until they just fit
            v = Q - mid + ahead * back
            a, b = (v @ q / (v @ ahead) / k for q in (right, up))
            mid = mid + (right * (a.max() + a.min()) + up * (b.max() + b.min())) / 2 * back * k
            back *= max(np.ptp(a) / 2 / .93, np.ptp(b) / 2 * shape / .88)
        return mid - ahead * back, yaw, pitch, fov

    def spot(self, feet):
        """A camera 70 ft behind a place on the lap and 24 ft up, looking the way you ride."""
        if self.lap is None:
            raise SpecError(f"{self.name} has no lap through its gates to measure along; use above or a side")
        n = len(self.lap)
        if not 0 <= feet < n:
            raise SpecError(f"the lap of {self.name} is {n:,} ft long, so {feet:g} is not on it")
        i = int(feet)
        p, d = self.lap[i], self.lap[(i + 8) % n] - self.lap[i - 8]
        q, low = p - d / np.hypot(*d) * 70, self.height(p)
        eye = q[0], max(low, self.height(q)) + 24, q[1]
        return eye, math.degrees(math.atan2(d[0], -d[1])), min(60, math.degrees(math.atan2(eye[1] - low - 3, 70))), 62, p

    def look(self, eye, yaw, pitch, fov, spot=None, size=(2048, 1152)):
        """What a camera at `eye` (x, height, z) sees. With `spot` (x, z) the ground near it is painted finer and the
        track's own sky stands behind; without, a plain backdrop."""
        W, H = size[0] * 2, size[1] * 2              # drawn twice the size, then halved, for clean edges
        k, turn, tilt = math.tan(math.radians(fov) / 2), math.radians(yaw), math.radians(pitch)
        px, b = 2 * k / W, (1 - (np.arange(H) + .5) / H * 2) * k * H / W
        near = math.cos(tilt) - k * H / W * abs(math.sin(tilt))         # the corners look furthest to the side
        wide = math.atan2(k, near) if near > 0 else math.pi
        T, view = self.skyline(eye, turn - wide, int(2 * wide / px) + 2, px)
        depth = np.full((W, H), np.inf, np.float32)  # how far ahead the ground is
        paints, sky = self.paintings(spot), self.sky() if spot is not None else ()

        def strip(first, last):
            a = ((np.arange(first, last) + .5) / W * 2 - 1)[:, None] * k
            X, Y, Z = (np.float32(f + r * a + u * b).ravel() for f, r, u in zip(*axes(yaw, pitch)))
            flat = np.hypot(X, Z)
            line = np.rint(((np.arctan2(X, -Z) - turn + np.pi) % (2 * np.pi) - np.pi + wide) / px).astype(np.int64)
            lift = line * 4 * SHEER
            rise = Y / flat + lift                   # it ends at the first ground that stands as high in view as it points
            i = np.searchsorted(view, rise)
            j = i - line * len(T)
            hit, out = (j > 0) & (j < len(T)), np.empty((len(X), 3), np.uint8)
            hit[hit] = view[i[hit] - 1] - lift[hit] > -SHEER    # if not, it passes under the edge of the map
            i, j, rise, x, z = i[hit], j[hit], rise[hit], X[hit] / flat[hit], Z[hit] / flat[hit]
            t = T[j - 1] + (T[j] - T[j - 1]) * (rise - view[i - 1]) / (view[i] - view[i - 1])
            steep = np.abs(rise - lift[hit])
            slant = np.sqrt(1 + steep ** 2)          # how fine a painting each pixel needs, in pixels a foot
            fine = np.sqrt(np.maximum(steep, .03) / slant) / (t * slant * px)
            depth.reshape(-1)[first * H:last * H][hit] = t / flat[hit]
            out[hit] = self.ground(eye[0] + x * t, eye[2] + z * t, fine, paints)
            out[~hit] = BACKDROP
            for face, ahead, right in sky:           # sides of a cube around you, which its picture fills
                deep, across = X * ahead[0] + Z * ahead[1], X * right[0] + Z * right[1]
                q = ~hit & (deep >= np.maximum(np.abs(across), np.abs(Y)))
                out[q] = at(face, *((v[q] / deep[q] + 1) / 2 * n - .5 for v, n in zip((-Y, across), face.shape)))
            return out.reshape(last - first, H, 3)
        out = shared(strip, W).transpose(1, 0, 2)
        if self.props:
            out = self.props.draw(out, depth.T, eye, axes(yaw, pitch), fov)
        return Image.fromarray(out).reduce(2)

    def skyline(self, eye, first, n, px):
        """What hides what: n directions, `px` apart from compass direction `first` on, each walked outwards once.
        Returns the distances looked at and, for each direction in turn, how high in view the highest ground up to
        each distance stands, in feet per foot. Directions are set 4 SHEER apart, which makes it one sorted list."""
        (x0, y0, z0), w = eye, self.world
        T = [max(1.0, math.hypot(x0 - min(max(x0, 0), w), z0 - min(max(z0, 0), w)))]     # from the map's nearest edge
        end = max(math.hypot(x0 - a, z0 - b) for a in (0, w) for b in (0, w))            # to its furthest corner
        while T[-1] < end:
            T.append(T[-1] + max(self.scale * .9, T[-1] * px * 1.5))
        T = np.array(T)

        def some(a, b):
            line = np.arange(a, b)[:, None]
            x, z = x0 + np.sin(first + line * px) * T, z0 - np.cos(first + line * px) * T
            on = (x >= 0) & (x <= w) & (z >= 0) & (z <= w)
            view = np.where(on, (at(self.H, z / self.scale, x / self.scale) - y0) / T, -SHEER)
            return (np.maximum.accumulate(view, 1) + line * 4 * SHEER).ravel()
        return T, shared(some, n)

    def paintings(self, spot):
        """The ground painted from coarse to fine, as (x0, z0, pixels a foot, colours): all of it, then around `spot`."""
        if self.map is None:
            size = round(min(4096, 8 * self.world))
            im = self.paint(0, 0, self.world, self.world, size / self.world)
            self.map = [(0, 0, size / self.world / n, np.asarray(im.reduce(n))) for n in (4, 2, 1)]
        out = list(self.map)
        for side, ppf in ((640, 6), (220, 14)) if spot is not None else ():
            side = min(side, self.world)
            x0, z0 = (min(max(v - side / 2, 0), self.world - side) for v in spot)
            if ppf > 1.3 * out[-1][2]:
                out.append((x0, z0, ppf, np.asarray(self.paint(x0, z0, side, side, ppf))))
        return out

    def ground(self, x, z, fine, paints):
        """The lit ground at many places, each from the coarsest of the `paints` with `fine` pixels a foot there."""
        pick, sharp = np.zeros(len(x), np.int8), np.full(len(x), paints[0][2])
        for i, (x0, z0, ppf, a) in enumerate(paints):
            m = (sharp < fine) & (x >= x0) & (z >= z0) & (x <= x0 + a.shape[1] / ppf) & (z <= z0 + a.shape[0] / ppf)
            pick[m], sharp[m] = i, ppf
        out = np.empty((len(x), 3), np.float32)
        for i, (x0, z0, ppf, a) in enumerate(paints):
            m = pick == i
            out[m] = at(a, (z[m] - z0) * ppf - .5, (x[m] - x0) * ppf - .5)
        return self.lit(out, at(self.light, z / self.scale, x / self.scale))

    def sky(self):
        """The four sides of the track's sky: each picture, and which ways on the map are ahead and right in it."""
        ways = {"n": ((0, -1), (1, 0)), "e": ((1, 0), (0, 1)), "s": ((0, 1), (-1, 0)), "w": ((-1, 0), (0, -1))}
        sides = [(self.load(ref), *ways[q]) for q, ref in re.findall(r"^\s*sky_([nesw])\s+@(\S+)", self.read("lighting"), re.M)]
        return [(np.asarray(im), ahead, right) for im, ahead, right in sides if im]


def named(views, out, name, low_sun=False):
    """Each view by its usual name, and the picture it goes in. A place on the lap is its distance in feet."""
    shots = {}
    for v in (str(v).lower() for v in views):
        if v != "above" and v not in SIDES:
            try:
                v = f"{float(v):g}"
            except ValueError:
                raise SpecError(f"no view called {v}; there is above, {', '.join(SIDES)}, or a distance into the lap "
                                "in feet, as `measure` gives them") from None
        file = v if v == "above" or v in SIDES else v + "ft"
        shots[v] = os.path.join(out, f"{name}_preview_{file}{'_low_sun' if low_sun else ''}.jpg")
    return shots


def preview(folder, views, out, name=None, width=2048, low_sun=False, props=True):
    """Draws the track in `folder` once for each view: `above`, a side to see it from, or a distance into the lap in
    feet. With `low_sun` the light comes from low in the north-west, not from the track's own sun. Returns the
    pictures' paths, how many decals each missing picture left out, and how many props each missing file did."""
    s = Scene(folder, name, low_sun, props)
    shots = named(views, out, s.name, low_sun)
    cameras = {v: None if v == "above" else s.side(v) if v in SIDES else s.spot(float(v)) for v in shots}
    os.makedirs(out, exist_ok=True)
    for v, camera in cameras.items():
        im = s.look(*camera, size=(width, width * 9 // 16)) if camera else s.above(width)
        im.save(shots[v], quality=90, subsampling=0)
    return list(shots.values()), collections.Counter(ref for ref in s.refs if s.sizes.get(ref, ref) is None), s.props.lost if props else {}

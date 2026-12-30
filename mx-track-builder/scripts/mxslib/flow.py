"""A flowing lap: a loop that runs from point to point of the track file and rounds each one, smoothed so
every corner eases in and out. Its width, berms, banking and height can change from point to point, and
jumps can sit anywhere on it, bends included."""
import copy
import math

import numpy as np
from scipy.spatial import cKDTree

from .shapes import SpecError, expand, smooth

KEYS = {"xz", "name", "radius", "half", "berm", "bank", "lift", "features", "surface"}
EASE = 10.0                                          # ft the line is smoothed over, so corners ease in and out
FULL_BERM = 45.0                                     # radius, ft, at and below which a berm is at full height
FULL_BANK = 110.0                                    # radius, ft, at and below which a bank leans fully


def rounded(P, R):
    """A closed polygon with every corner rounded: corner i by radius R[i], or, where R[i] is None, as wide as
    its two stretches allow (half of each, or what a neighbour with a radius leaves). Returns points about
    every half foot from the middle of corner 0, where along them each corner's middle falls, and the radii."""
    n = len(P)
    d = np.roll(P, -1, 0) - P                        # stretch i runs from point i to point i + 1
    L = np.hypot(*d.T)
    u = d / L[:, None]
    ui = np.roll(u, 1, 0)                            # the stretch into each corner
    turn = np.arctan2(ui[:, 0] * u[:, 1] - ui[:, 1] * u[:, 0], (ui * u).sum(1))   # + toward N
    tn = np.tan(np.abs(turn) / 2)
    fixed = np.array([r is not None for r in R])
    T = np.array([float(r) * t if r is not None else 0.0 for r, t in zip(R, tn)])
    for i in range(n):                               # corners without a radius take what is left
        if not fixed[i] and abs(turn[i]) > 1e-4:
            j, k = (i - 1) % n, (i + 1) % n
            room_in = L[j] - T[j] if fixed[j] else L[j] / 2
            room_out = L[i] - T[k] if fixed[k] else L[i] / 2
            T[i] = max(0.0, min(room_in, room_out))
    for i in range(n):
        k = (i + 1) % n
        for c in (i, k):
            if fixed[c] and T[c] > L[i] + 1e-6:
                raise SpecError(f"line point {c + 1}: a {float(R[c]):g} ft radius where the lap turns "
                                f"{math.degrees(abs(turn[c])):.0f} deg needs {T[c]:.0f} ft of run on each side, more than the "
                                f"{L[i]:.0f} ft between points {i + 1} and {k + 1}; move them apart or make the turn less sharp")
        if T[i] + T[k] > L[i] + 1e-6:
            raise SpecError(f"line points {i + 1} and {k + 1}: their corners need {T[i] + T[k]:.0f} ft of the {L[i]:.0f} ft "
                            "between them; use smaller radii or move the points apart")
    r = np.where(tn > 1e-6, T / np.maximum(tn, 1e-9), np.inf)
    for i in range(n):
        if r[i] < 20:
            raise SpecError(f"line point {i + 1}: the lap turns {math.degrees(abs(turn[i])):.0f} deg there with too little room "
                            f"either side, a {r[i]:.0f} ft radius; move the points either side further away")
    out, apex, s = [], [], 0.0
    for i in range(n):                               # corner i's arc, then stretch i
        A = P[i] - ui[i] * T[i]
        if T[i] > 0 and np.isfinite(r[i]):
            sg = 1.0 if turn[i] > 0 else -1.0
            C = A + np.array([-ui[i, 1], ui[i, 0]]) * r[i] * sg
            m = max(2, int(math.ceil(r[i] * abs(turn[i]) / 0.5)))
            ph = np.linspace(0, turn[i], m, endpoint=False)
            v = A - C
            out.append(np.c_[C[0] + v[0] * np.cos(ph) - v[1] * np.sin(ph), C[1] + v[0] * np.sin(ph) + v[1] * np.cos(ph)])
            arc = r[i] * abs(turn[i])
        else:
            arc = 0.0
        apex.append(s + arc / 2)
        s += arc
        B, E = P[i] + u[i] * T[i], P[(i + 1) % n] - u[i] * T[(i + 1) % n]
        run = float(np.hypot(*(E - B)))
        m = max(1, int(math.ceil(run / 0.5)))
        out.append(B + (E - B) * np.arange(m)[:, None] / m)
        s += run
    X = np.vstack(out)
    q = np.r_[0, np.hypot(*np.diff(np.vstack([X, X[:1]]), axis=0).T)].cumsum()
    return X, q, np.array(apex), r


class Curve:
    def __init__(self, t, pts):
        if not isinstance(pts, list) or len(pts) < 4:
            raise SpecError("a line needs a list of at least 4 points")
        for i, p in enumerate(pts, 1):
            if not isinstance(p, dict) or "xz" not in p:
                raise SpecError(f"line point {i} needs xz: [x, z]")
            bad = set(p) - KEYS
            if bad:
                raise SpecError(f"line point {i} does not take {sorted(bad)}; it takes {sorted(KEYS)}")
            if "radius" in p and not float(p["radius"]) >= 20:
                raise SpecError(f"line point {i}: radius must be 20 ft or more")
        P = np.array([p["xz"] for p in pts], float)
        gap = np.hypot(*(np.roll(P, -1, 0) - P).T)
        k = int(gap.argmin())
        if gap[k] < 20:
            raise SpecError(f"line points {k + 1} and {(k + 1) % len(P) + 1} are only {gap[k]:.0f} ft apart; keep 20 ft or more")
        X, q, apex, self.radius = rounded(P, [p.get("radius") for p in pts])
        d = np.roll(P, -1, 0) - P                    # each point's own corner, for `straights`: degrees, + toward N
        u = d / np.hypot(*d.T)[:, None]
        ui = np.roll(u, 1, 0)
        self.corner = np.degrees(np.arctan2(ui[:, 0] * u[:, 1] - ui[:, 1] * u[:, 0], (ui * u).sum(1)))
        h = 0.5                                      # even spacing, then smoothed: corners ease in and out
        m = int(round(q[-1] / h))
        g = np.linspace(0, q[-1], m, endpoint=False)
        Y = np.c_[np.interp(g, q, np.r_[X[:, 0], X[0, 0]]), np.interp(g, q, np.r_[X[:, 1], X[0, 1]])]
        e = float(t.cfg.get("ease", EASE)) / h
        w = np.exp(-0.5 * (np.arange(-int(4 * e), int(4 * e) + 1) / e) ** 2)
        Y = np.c_[[np.convolve(np.pad(c, len(w) // 2, "wrap"), w / w.sum(), "valid") for c in Y.T]].T
        sq = np.r_[0, np.hypot(*np.diff(np.vstack([Y, Y[:1]]), axis=0).T)].cumsum()
        self.lap = float(sq[-1])
        n = int(round(self.lap))
        self.step = self.lap / n
        self.s = np.arange(n) * self.step
        self.P = np.c_[np.interp(self.s, sq, np.r_[Y[:, 0], Y[0, 0]]), np.interp(self.s, sq, np.r_[Y[:, 1], Y[0, 1]])]
        T = np.roll(self.P, -1, 0) - np.roll(self.P, 1, 0)
        self.T = T / np.hypot(*T.T)[:, None]
        self.N = np.c_[-self.T[:, 1], self.T[:, 0]]    # same side as a straight's `side`
        a = np.unwrap(np.arctan2(self.T[:, 1], self.T[:, 0]))
        k = (np.roll(a, -1) - np.roll(a, 1)) / (2 * self.step)
        k[0], k[-1] = (a[1] - a[-1] + 2 * math.pi * round((a[-1] - a[1]) / (2 * math.pi))) / (2 * self.step), k[-2]
        self.K = self._blur(k, 2)                     # 1 / radius, positive when turning toward N
        self.knots = np.interp(apex / (q[-1] / m), np.arange(m + 1), sq)   # each corner's middle, smoothed
        start = self.knots[0]                        # count the lap from the middle of point 1's corner
        if start > 1e-9:
            j = int(round(start / self.step)) % n
            self.P, self.T, self.N, self.K = (np.roll(v, -j, 0) for v in (self.P, self.T, self.N, self.K))
            self.knots = (self.knots - j * self.step) % self.lap
            self.knots[0] = 0.0
        self.pts = pts
        self.hw = self.ease("half", t.half)
        auto = np.clip((np.abs(self.K) - 1 / 220) / (1 / FULL_BERM - 1 / 220), 0, 1)
        self.berm = self._blur(self.ease("berm", t.cfg["berm180"]) * auto, 10)
        self.bank = self._blur(np.radians(self.ease("bank", 0)) * np.clip(self.K * FULL_BANK, -1, 1), 10)
        self.lift = self.ease("lift", 0)
        if self.hw.min() < 9 or self.hw.max() > 45:
            raise SpecError("line: half must be between 9 and 45 ft")
        if np.abs(np.degrees(self.bank)).max() > 25:
            raise SpecError("line: bank must be within 25 degrees")
        self.pieces, self.items = [], []
        for i, p in enumerate(pts):
            s0 = self.knots[i]
            s1 = self.knots[i + 1] if i + 1 < len(pts) else self.lap
            items = expand(p.get("features"), t.kind, t.presets, sides=True)
            self.pieces.append(Piece(self, p.get("name", f"Point {i + 1}"), s0, s1, items, p.get("surface", "dirt")))
            for it in items:
                g = copy.copy(it)
                g.at = it.at + s0
                g.piece = i
                self.items.append(g)
        self.items.sort(key=lambda it: it.at)

    def _blur(self, v, ft):
        r = int(3 * ft / self.step)
        k = np.exp(-0.5 * (np.arange(-r, r + 1) * self.step / ft) ** 2)
        return np.convolve(np.pad(v, r, "wrap"), k / k.sum(), "valid")

    def ease(self, key, default):
        """A point's value, eased smoothly to the next point's; points without one use the default."""
        v = np.array([float(p.get(key, default)) for p in self.pts])
        k = np.searchsorted(self.knots, self.s, "right") - 1
        nxt = np.r_[self.knots[1:], self.lap]
        f = (self.s - self.knots[k]) / (nxt[k] - self.knots[k])
        return v[k] + (v[(k + 1) % len(v)] - v[k]) * smooth(f)

    def value(self, a, s):
        """Any per-foot array (hw, berm, bank, lift, K) at distances s along the lap."""
        return np.interp(np.asarray(s, float) % self.lap, self.s, a, period=self.lap)

    def at(self, s, side=0.0):
        s = np.asarray(s, float) % self.lap
        x, z, nx, nz = (np.interp(s, self.s, c, period=self.lap) for c in (*self.P.T, *self.N.T))
        n = np.hypot(nx, nz)
        x, z = x + nx / n * side, z + nz / n * side
        return (float(x), float(z)) if x.ndim == 0 else (x, z)

    def project(self, x, z, s):
        """Feet along the lap and to the side (+ toward N) of map points, refined from a first guess s.
        A polyline's answer is constant past each of its corners and jumps on the inside of bends, which
        striped banked and lifted bends; this one changes smoothly."""
        x, z, s = (np.asarray(v, float) for v in (x, z, s))
        for _ in range(3):
            px, pz = self.at(s)
            tx, tz = (self.value(c, s) for c in self.T.T)
            rx, rz = x - px, z - pz
            l = rz * tx - rx * tz
            s = s + np.clip((rx * tx + rz * tz) / np.maximum(1 - self.value(self.K, s) * l, 0.3), -8, 8)
        px, pz = self.at(s)
        nx, nz = (self.value(c, s) for c in self.N.T)
        return s % self.lap, (x - px) * nx + (z - pz) * nz

    def shape(self):
        """What `compare` counts on a built track, from the line alone: hairpins and corners of 90 deg or more,
        the share of the lap dead straight and the longest straight, ft."""
        from .measure import turns
        st = np.abs(self.K) < 1 / 900
        run = best = 0
        for v in np.r_[st, st]:                      # twice round, so a straight over the start counts whole
            run = run + 1 if v else 0
            best = max(best, run)
        return dict(hairpins=turns(self.P, 200, math.radians(150)), tight=turns(self.P, 120, math.radians(90)),
                    straight=float(st.mean()), longest=min(best, len(st)) * self.step)

    def sketch(self, t, path):
        """A quick picture of the lap from above: its width, the points and their numbers, the jumps and the start."""
        from PIL import Image, ImageDraw
        k = 1000 / t.world
        if t.real:                                   # over the real ground, to see that the line keeps to the lane
            from .real import shaded
            k, im = 1600 / t.world, shaded(t.real.H, t.world)
        else:
            im = Image.new("RGB", (1000, 1000), (205, 190, 160))
        d = ImageDraw.Draw(im)
        for side in (-1, 1) if t.real else np.linspace(-1, 1, 9):
            x, z = self.at(self.s, side * self.hw)
            d.point(list(zip(x * k, z * k)), fill=(120, 90, 60))
        x, z = self.at(self.s)
        d.line(list(zip(x * k, z * k)) + [(x[0] * k, z[0] * k)], fill=(255, 210, 60))
        for i, p in enumerate(self.pts):
            px, pz = p["xz"]
            d.ellipse([px * k - 3, pz * k - 3, px * k + 3, pz * k + 3], outline=(200, 0, 0))
            ax, az = self.at(self.knots[i])
            d.text((ax * k + 4, az * k - 10), f"{i + 1} {p.get('name', '')}", fill=(0, 0, 0))
        for it in self.items:
            w = self.value(self.hw, it.at)
            (x0, z0), (x1, z1) = self.at(it.at, 0 if it.side == "right" else -w), self.at(it.at, 0 if it.side == "left" else w)
            d.line([(x0 * k, z0 * k), (x1 * k, z1 * k)], fill=(0, 0, 200), width=2)
        st = t.start
        d.line([tuple(np.multiply(st.world(s, st.mid(s)[0]), k)) for s in np.linspace(0, st.length, 30)],
               fill=(0, 160, 220), width=3)
        im.save(path)

    def dir(self, s):
        tx, tz = (np.interp(np.asarray(s, float) % self.lap, self.s, c, period=self.lap) for c in self.T.T)
        n = np.hypot(tx, tz)
        return (float(tx / n), float(tz / n)) if np.ndim(tx) == 0 else (tx / n, tz / n)

    def groups(self, room=15.0):
        """Obstacles that run into each other, built together so their run-outs blend."""
        out = []
        for it in self.items:
            if out and (it.at < out[-1][-1].end + room or (it.group and it.group == out[-1][-1].group)):
                out[-1].append(it)
            else:
                out.append([it])
        return out

    def bends(self, a, pad=25.0):
        """(start, end) of every stretch where per-foot array `a` is above zero, padded."""
        on = a > 1e-3
        if not on.any():
            return []
        if on.all():
            return [(0.0, self.lap)]
        k = int(np.flatnonzero(~on)[0])
        r = np.roll(on, -k).astype(int)
        e = np.flatnonzero(np.diff(np.r_[0, r, 0]))
        return [((self.s[k] + a0 * self.step) - pad, (self.s[k] + a1 * self.step) + pad) for a0, a1 in zip(e[::2], e[1::2])]


class Piece:
    """The stretch of a flowing lap from one point to the next. Rides like a straight in the rest of the tool."""
    bleed = math.inf                                 # features may carry on past the next point

    def __init__(self, c, name, s0, s1, items, surface):
        self.c, self.name, self.s0, self.items, self.surface = c, name, float(s0), items, surface
        self.L = float(s1 - s0)
        self.a, self.b = c.at(s0), c.at(s1)
        self.ux, self.uz = c.dir(s0)

    def at(self, s, side=0.0):
        return self.c.at(self.s0 + np.asarray(s, float), side)

    def dir(self, s=0.0):
        return self.c.dir(self.s0 + np.asarray(s, float))

    def coords(self, x, z, near=60.0):
        """Feet along the piece and to the side of map points; those over `near` ft from it only count as far off."""
        x, z = np.asarray(x, float), np.asarray(z, float)
        q = np.arange(-20.0, self.L + 20.0, 2.0)
        far, k = cKDTree(np.c_[self.at(q)]).query(np.c_[x.ravel(), z.ravel()], distance_upper_bound=near)
        on = np.isfinite(far)
        s, l = np.full(x.size, -1e6), np.full(x.size, 1e6)
        g, l[on] = self.c.project(x.ravel()[on], z.ravel()[on], self.s0 + q[k[on]])
        s[on] = (g - self.s0 + self.c.lap / 2) % self.c.lap - self.c.lap / 2
        return s.reshape(x.shape), l.reshape(x.shape)

    def turning(self):
        """Degrees turned from this point to the next (positive toward the side `side` counts up), and the tightest radius."""
        q = (self.s0 + np.arange(0, self.L, 1.0)) % self.c.lap
        k = self.c.value(self.c.K, q)
        return float(np.degrees(k.sum() * 1.0)), float(1 / max(np.abs(k).max(), 1e-6))

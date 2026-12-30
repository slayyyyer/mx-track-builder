"""Reads a track file and works out straights, corners, start and finish. World units are feet."""
import json
import math
import os
import re

import numpy as np
import yaml

from .art import Art
from .base import Base
from .real import Real
from .shapes import PRESETS, SpecError, expand

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULTS = {
    "sx": dict(res=10, scale=0.3492, half=16.0, edge=20.5, pack="miami-sx", gates=22, apart=34.0,
               berm180=7.3, berm90=5.5, gate_size=18, turn_gate=22),
    "mx": dict(res=11, scale=0.5, half=19.0, edge=28.0, pack="oakhill-mx", gates=40, apart=58.0,
               berm180=5.0, berm90=3.6, gate_size=24, turn_gate=30),
}


def game_dir():
    return os.environ.get("MXS_DIR") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "MX Simulator")


class Leg:
    def __init__(self, name, a, b, items, surface, bleed=0.0):
        self.name, self.a, self.b, self.items, self.surface = name, tuple(a), tuple(b), items, surface
        self.bleed = float(bleed)                    # feet its features may run on into the next corner
        self.L = math.hypot(b[0] - a[0], b[1] - a[1])
        self.ux, self.uz = (b[0] - a[0]) / self.L, (b[1] - a[1]) / self.L

    def coords(self, x, z):
        a = self.a
        return ((x - a[0]) * self.ux + (z - a[1]) * self.uz,
                (x - a[0]) * -self.uz + (z - a[1]) * self.ux)

    def at(self, s, side=0.0):
        return self.a[0] + self.ux * s - self.uz * side, self.a[1] + self.uz * s + self.ux * side

    def dir(self, s=0.0):
        return self.ux, self.uz


class Turn:
    def __init__(self, cx, cz, r, facing, sweep, berm):
        self.cx, self.cz, self.r, self.facing, self.sweep, self.berm = cx, cz, r, facing, sweep, berm

    @property
    def hairpin(self):
        return self.sweep >= 150

    def arc(self, r, n, trim=0.0):
        half = self.sweep / 2 - trim
        for a in np.linspace(self.facing - half, self.facing + half, n):
            t = math.radians(a)
            yield self.cx + r * math.cos(t), self.cz + r * math.sin(t), a


def join(u, b, v, a, where):
    """Corner that leaves point b heading u and arrives at point a heading v."""
    cross = u[0] * v[1] - u[1] * v[0]
    dot = u[0] * v[0] + u[1] * v[1]
    sweep = math.degrees(math.atan2(abs(cross), dot))
    if abs(cross) < 1e-6 and dot < 0:
        along = (a[0] - b[0]) * u[0] + (a[1] - b[1]) * u[1]
        if abs(along) > 1.5:
            raise SpecError(f"{where}: lanes must end level with each other for a 180 (off by {along:.0f} ft)")
        c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        r1 = r2 = math.dist(a, b) / 2
        sweep = 180.0
    elif abs(cross) < 1e-6:
        raise SpecError(f"{where}: these two lanes run the same way; merge them into one")
    else:
        # centre = b + t*n(u) = a + w*n(v), n = right-hand normal
        nu, nv = (-u[1], u[0]), (-v[1], v[0])
        M = np.array([[nu[0], -nv[0]], [nu[1], -nv[1]]])
        t, w = np.linalg.solve(M, [a[0] - b[0], a[1] - b[1]])
        c = (b[0] + t * nu[0], b[1] + t * nu[1])
        r1, r2 = abs(t), abs(w)
        if abs(r1 - r2) > 2 or t * cross < 0:
            raise SpecError(f"{where}: the lane ends do not line up with one round corner "
                            f"(radius {r1:.0f} ft on one side, {r2:.0f} on the other); move an end point")
    facing = round(math.degrees(math.atan2(u[1] - v[1], u[0] - v[0])), 6) % 360
    return c[0], c[1], (r1 + r2) / 2, facing, round(sweep, 6)


class Start:
    """Start straight: a funnel measured along the gate's heading."""

    def __init__(self, d, gates):
        self.path = [tuple(map(float, p)) for p in d["path"]]
        if len(self.path) < 2 or any(len(p) != 3 for p in self.path):
            raise SpecError("start.path needs at least two [x, z, half_width] points, the first at the gate")
        (x0, z0, _), (x1, z1, _) = self.path[:2]
        n = math.hypot(x1 - x0, z1 - z0)
        self.ux, self.uz = (x1 - x0) / n, (z1 - z0) / n
        self.nx, self.nz = self.uz, -self.ux
        self.gates, self.pitch = int(d.get("gates", gates)), float(d.get("pitch", 4.0))
        self.x, self.z = x0, z0
        self.q = [(p[0] - x0) * self.ux + (p[1] - z0) * self.uz for p in self.path]
        if any(b <= a for a, b in zip(self.q, self.q[1:])):
            raise SpecError("start.path points must keep moving away from the gate")
        self.lat = [(p[0] - x0) * self.nx + (p[1] - z0) * self.nz for p in self.path]
        self.half = [p[2] for p in self.path]
        self.open_from = float(d.get("open_from", self.q[-1] * 0.7))
        self.checkpoints = d.get("checkpoints")

    @property
    def length(self):
        return self.q[-1]

    def mid(self, q):
        return np.interp(q, self.q, self.lat), np.interp(q, self.q, self.half)

    def world(self, q, lat):
        return self.x + self.ux * q + self.nx * lat, self.z + self.uz * q + self.nz * lat

    def local(self, x, z):
        return ((x - self.x) * self.ux + (z - self.z) * self.uz,
                (x - self.x) * self.nx + (z - self.z) * self.nz)

    def gate_lat(self, i):
        return (i - (self.gates - 1) / 2) * self.pitch


class Track:
    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f)
        self.file = os.path.abspath(path)
        self.name = str(d.get("name", ""))
        if not re.fullmatch(r"[A-Za-z0-9_.-]{2,40}", self.name) or ".." in self.name:
            raise SpecError("name must be 2-40 letters, numbers, _ - or . (it becomes the folder name)")
        self.title = str(d.get("title", self.name))
        own = d.get("own_assets")                    # left out: only what comes with the plugin is copied in
        self.own_assets = own if own is None else bool(own)
        self.kind = d.get("type")
        if self.kind not in DEFAULTS:
            raise SpecError("type must be sx (supercross) or mx (outdoor)")
        c = dict(DEFAULTS[self.kind], **(d.get("settings") or {}))
        self.cfg = c
        self.res, self.scale, self.half, self.edge = int(c["res"]), float(c["scale"]), c["half"], c["edge"]
        self.shoulder = float(c.get("shoulder", 19))  # outdoors: feet a jump's sides take down to the ground
        if not 6 <= self.shoulder <= 19:
            raise SpecError("settings: shoulder must be 6 to 19 (feet)")
        self.n = 2 ** (self.res + 1) + 1
        self.world = (self.n - 1) * self.scale
        self.seed = int(d.get("seed", 577))
        self.pack_name = d.get("pack", c["pack"])
        pp = os.path.join(PLUGIN, "packs", self.pack_name + ".json")
        local = os.path.join(os.path.dirname(self.file), self.pack_name + ".json")
        pp = local if os.path.exists(local) else pp
        if not os.path.exists(pp):
            raise SpecError(f"no asset pack profile called {self.pack_name}")
        with open(pp, encoding="utf-8") as f:
            self.pack = json.load(f)
        self.presets = dict(PRESETS[self.kind], **(d.get("shapes") or {}))
        self.dress = d.get("dress") or {}
        self.ground = d.get("ground") or {}
        self._around()
        self.wear = d.get("wear") or {}
        self.base = Base(self, d["base"]) if d.get("base") else None
        if self.base and self.kind != "mx":
            raise SpecError("base is for outdoor tracks; a supercross floor is flat")
        self.real = Real(self, d["real"]) if d.get("real") else None
        if self.real:
            if self.kind != "mx" or not d.get("line") or self.base:
                raise SpecError("real is for outdoor tracks laid out with a `line`, and does not go with base")
            if "berm180" not in (d.get("settings") or {}):
                c["berm180"] = 0.0                   # the real berms are in the ground already
        bad = set(self.wear) - {"bumps", "ruts", "soft_inside"}
        if bad or not all(isinstance(v, (int, float)) and 0 <= v <= 3 for v in self.wear.values()) \
                or not 0 <= self.wear.get("soft_inside", 0) <= 1:
            raise SpecError("wear takes bumps and ruts, each a strength from 0 (none) to 3 (heavy) where 1 is normal, "
                            "and soft_inside, 0 to 1, which smooths each rut's edge on the corner's inside")
        self.link = [tuple(map(float, p)) for p in d.get("link") or []]
        self.link_checkpoints = d.get("link_checkpoints")
        self.raw_to_leg = {}
        self.curve = None
        if sum(bool(d.get(k)) for k in ("lanes", "straights", "line")) > 1:
            raise SpecError("use one of `lanes`, `straights` or `line`, not more")
        if d.get("lanes"):
            self._lanes(d["lanes"])
        elif d.get("straights"):
            self._corners(d["straights"])
        elif d.get("line"):
            self._line(d["line"])
        else:
            raise SpecError("the track needs `lanes` (from/to), `straights` (corner/radius) or `line` (points of a flowing loop)")
        if not d.get("start"):
            raise SpecError("the track needs a `start`")
        self.start = Start(d["start"], c["gates"])
        fin = d.get("finish") or {}
        k = fin.get("straight", len(self.raw_to_leg))
        if k not in self.raw_to_leg:
            raise SpecError(f"finish.straight must be 1 to {len(self.raw_to_leg)}")
        self.finish_leg = self.raw_to_leg[k]
        if "at" not in fin:
            raise SpecError("finish needs `at` (feet along its straight, normally the jump's lip)")
        self.finish_at = float(fin["at"])
        if not 0 < self.finish_at < self.legs[self.finish_leg].L:
            raise SpecError("finish.at is past the end of its straight")
        self.art = Art(self, d.get("art"))

    def _around(self):
        a = self.ground.get("around")
        if a is None:
            return
        if self.kind != "sx":
            raise SpecError("ground: around is for supercross; outdoors, use hills")
        if self.dress.get("stadium", True):
            raise SpecError("ground: around needs dress: stadium: false, or the hills would stand in the stands")
        if not isinstance(a, dict) or set(a) - {"high", "low"} or "high" not in a \
                or not all(isinstance(v, (int, float)) for v in a.values()):
            raise SpecError("ground: around takes high and low, the tallest and the lowest of the hills in ft")
        if not 0 <= a.get("low", 0) <= a["high"] <= 60:
            raise SpecError("ground: around: low is 0 or more, and high is no less than low and at most 60 ft")

    def borrowed(self, path):
        """A file of the track the scenery comes from."""
        from .saf import borrowed
        return borrowed(self.pack["track"], path)

    def _berm(self, sweep, spec):
        if spec is not None:
            return float(spec)
        if sweep >= 150:
            return self.cfg["berm180"]
        return self.cfg["berm90"] * min(1.0, sweep / 80)

    def _line(self, pts):
        from .flow import Curve
        if self.kind != "mx":
            raise SpecError("`line` is for outdoor tracks; supercross uses lanes or straights")
        if self.link:
            raise SpecError("a line is already a loop, so it takes no `link`")
        self.curve = Curve(self, pts)
        self.legs, self.turns = self.curve.pieces, []
        self.raw_to_leg = {i + 1: i for i in range(len(self.legs))}

    def _lanes(self, lanes):
        self.legs = [Leg(l.get("name", f"Lane {i + 1}"), l["from"], l["to"],
                         expand(l.get("features"), self.kind, self.presets), l.get("surface", "dirt"),
                         l.get("run_into_corner", 0))
                     for i, l in enumerate(lanes)]
        self.raw_to_leg = {i + 1: i for i in range(len(lanes))}
        self.turns = []
        for i, leg in enumerate(self.legs):
            t = lanes[i].get("turn_in") or {}
            if "center" in t:
                self.turns.append(Turn(*map(float, t["center"]), float(t["radius"]), float(t["facing"]),
                                       float(t["sweep"]), self._berm(float(t["sweep"]), t.get("berm"))))
                continue
            p = self.legs[i - 1]
            u, b = (p.ux, p.uz), p.b
            if i == 0 and self.link:
                (x0, z0), (x1, z1) = self.link[-2:]
                n = math.hypot(x1 - x0, z1 - z0)
                u, b = ((x1 - x0) / n, (z1 - z0) / n), (x1, z1)
                u = self._fit_link(u, b, leg)
            cx, cz, r, facing, sweep = join(u, b, (leg.ux, leg.uz), leg.a, f"corner into {leg.name}")
            self.turns.append(Turn(cx, cz, r, facing, sweep, self._berm(sweep, t.get("berm"))))

    def _fit_link(self, u, b, leg):
        """Heading at the end of the link that makes one round corner into lane 1."""
        dx, dz = b[0] - leg.a[0], b[1] - leg.a[1]
        side = dx * -leg.uz + dz * leg.ux            # link end, measured across lane 1
        if abs(side) < 10:
            raise SpecError("the link must end off to one side of lane 1, so there is a corner to turn")
        r = (dx * dx + dz * dz) / (2 * side)         # circle touching lane 1 and passing through b
        cx, cz = leg.a[0] - leg.uz * r, leg.a[1] + leg.ux * r
        v = (-(b[1] - cz) / r, (b[0] - cx) / r)
        kink = math.degrees(math.acos(max(-1, min(1, u[0] * v[0] + u[1] * v[1]))))
        if kink > 25:
            raise SpecError(f"the link meets the corner into lane 1 at a {kink:.0f} degree kink; "
                            "turn its last piece to run square to lane 1")
        return v

    def _corners(self, st):
        n = len(st)
        if n < 3:
            raise SpecError("an outdoor track needs at least 3 straights")
        C = [tuple(map(float, s["corner"])) for s in st]
        u = []
        for i in range(n):
            a, b = C[i - 1], C[i]
            L = math.dist(a, b)
            if L < 1:
                raise SpecError(f"straight {i + 1}: its corner sits on the previous corner")
            u.append(((b[0] - a[0]) / L, (b[1] - a[1]) / L))
        sw, sg = [], []
        for i in range(n):
            v, w = u[i], u[(i + 1) % n]
            cr = v[0] * w[1] - v[1] * w[0]
            sw.append(math.atan2(abs(cr), v[0] * w[0] + v[1] * w[1]))
            sg.append(1 if cr >= 0 else -1)
            if sw[-1] > math.radians(150):
                raise SpecError(f"corner {i + 1} folds back on itself; use two corners to make a hairpin")
        R = [float(s.get("radius", 55)) for s in st]
        for i in range(n):                           # two corners close together become one hairpin
            j = i - 1
            d, tj, ti = math.dist(C[j], C[i]), math.tan(sw[j] / 2), math.tan(sw[i] / 2)
            if sg[i] == sg[j] and R[j] * tj + R[i] * ti > d - 30 or R[j] * tj + R[i] * ti > d:
                if sg[i] != sg[j]:
                    raise SpecError(f"straight {i + 1} is too short for its corners' radii")
                R[i] = R[j] = d / (tj + ti)
        legs, turns, names = [], [], []
        T = [R[i] * math.tan(sw[i] / 2) for i in range(n)]

        def turn(i):
            v, w = u[i], u[(i + 1) % n]
            px, pz = C[i][0] - v[0] * T[i], C[i][1] - v[1] * T[i]
            cx, cz = px - v[1] * sg[i] * R[i], pz + v[0] * sg[i] * R[i]
            facing = math.degrees(math.atan2(v[1] - w[1], v[0] - w[0])) % 360
            return [cx, cz, R[i], facing, math.degrees(sw[i]), st[i].get("berm")]
        turns_raw = [turn(i) for i in range(n)]
        pending = turns_raw[-1]
        if math.dist(C[-1], C[0]) - T[-1] - T[0] < 8:
            raise SpecError("make straight 1 longer, or start the list on a longer straight")
        for i, s in enumerate(st):
            a = (C[i - 1][0] + u[i][0] * T[i - 1], C[i - 1][1] + u[i][1] * T[i - 1])
            b = (C[i][0] - u[i][0] * T[i], C[i][1] - u[i][1] * T[i])
            L = (b[0] - a[0]) * u[i][0] + (b[1] - a[1]) * u[i][1]
            if L < -0.5:
                raise SpecError(f"straight {i + 1} is too short for its corners' radii; lower a radius")
            if L < 8:
                if s.get("features"):
                    raise SpecError(f"straight {i + 1} is part of a hairpin, so it cannot hold features")
                p, q = pending, turns_raw[i]
                mid = (q[3] - p[3] + 180) % 360 - 180
                tot = p[4] + q[4]
                # sweep runs from p's entry to q's exit
                sgn = 1 if mid > 0 else -1
                entry = p[3] - sgn * p[4] / 2
                pending = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2,
                           (entry + sgn * tot / 2) % 360, tot, p[5] if p[5] is not None else q[5]]
                continue
            turns.append(pending)
            pending = turns_raw[i]
            legs.append(Leg(s.get("name", f"Straight {i + 1}"), a, b,
                            expand(s.get("features"), self.kind, self.presets), s.get("surface", "dirt"),
                            s.get("run_into_corner", 0)))
            self.raw_to_leg[i + 1] = len(legs) - 1
        if pending is not turns_raw[-1]:
            turns[0] = pending
        self.legs = legs
        self.turns = [Turn(*t[:5], self._berm(t[4], t[5])) for t in turns]

    def path(self, step=2.0):
        """Closed racing line, starting at straight 1."""
        if self.curve:
            return np.c_[self.curve.at(np.arange(0, self.curve.lap - step / 2, step))]
        pts = []

        def line(a, b):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            for q in np.arange(0, L, step):
                pts.append((a[0] + (b[0] - a[0]) * q / L, a[1] + (b[1] - a[1]) * q / L))

        def bend(t, frm):
            p = [(x, z) for x, z, _ in t.arc(t.r, max(8, int(math.radians(t.sweep) * t.r / step)))]
            if math.dist(p[0], frm) > math.dist(p[-1], frm):
                p.reverse()
            pts.extend(p)
        for i, leg in enumerate(self.legs):
            line(leg.a, leg.b)
            if i + 1 < len(self.legs):
                bend(self.turns[i + 1], leg.b)
        for a, b in zip(self.link, self.link[1:]):
            line(a, b)
        bend(self.turns[0], self.link[-1] if self.link else self.legs[-1].b)
        return np.array(pts)

    def lap(self):
        p = self.path()
        return float(np.hypot(*(np.roll(p, -1, 0) - p).T).sum())

    def half_along(self, n, step):
        """Half width of the lane at n points `step` ft apart from the start of the lap."""
        if self.curve:
            return self.curve.value(self.curve.hw, np.arange(n) * step)
        return np.full(n, float(self.half))

    def gap(self, x, z, berm=0.0):
        """Feet from the edge of the riding lane to (x, z); below zero is on it. `berm` ft are taken off beside
        a tight bend of a line, where the berm stands past the edge."""
        if not hasattr(self, "_gap"):
            p = self.path(2.0)
            self._gap = p, self.half_along(len(p), 2.0)
        p, hw = self._gap
        d = np.hypot(p[:, 0] - x, p[:, 1] - z)
        i = int(d.argmin())
        if berm and self.curve and abs(self.curve.value(self.curve.K, 2.0 * i)) > 1 / 110:
            return float(d[i] - hw[i] - berm)
        return float(d[i] - hw[i])


def dist_to(path, x, z):
    return float(np.hypot(path[:, 0] - x, path[:, 1] - z).min())

"""Reads installed tracks and measures what is really on them."""
import math
import os
import re
import time

import numpy as np
from PIL import Image

from .layout import game_dir
from .saf import source_dir
from .terrain import sample

Image.MAX_IMAGE_PIXELS = None
NUM = r"[-+0-9.eE]+"


class Installed:
    def __init__(self, folder):
        self.dir, self.name = folder, os.path.basename(folder)
        with open(os.path.join(folder, "terrain.hf")) as f:
            r, s, lo, hi = f.read().split()[:4]
        self.scale, self.lo, self.hi = float(s), float(lo), float(hi)
        self.gates, self.cps, self.first, self.normal = self._timing()

    def _timing(self):
        with open(os.path.join(self.dir, "timing_gates"), errors="replace") as f:
            sec = re.split(r"(startinggate|checkpoints|firstlap|normallap)\s*:", f.read())
        d = {sec[i]: sec[i + 1] for i in range(1, len(sec) - 1, 2)}
        row = lambda l: list(map(float, re.findall(NUM, l)[:7]))
        gates = [list(map(float, re.findall(NUM, l.split("]")[0]))) for l in d.get("startinggate", "").splitlines()
                 if l.strip().startswith("[")]
        cps = [row(l) for l in d.get("checkpoints", "").splitlines() if len(re.findall(NUM, l)) >= 7]
        ints = lambda k: list(map(int, d.get(k, "").split()))
        return gates, cps, ints("firstlap"), ints("normallap")

    def heights(self):
        im = Image.open(os.path.join(self.dir, "terrain.png"))
        a = np.array(im).astype(float)
        if a.ndim == 3:
            a = a[..., 0]
        return a / (65535.0 if im.mode.startswith("I") else 255.0) * (self.hi - self.lo) + self.lo

    def line(self):
        """Smooth racing line through the lap's checkpoints, with curvature."""
        G = np.array(self.cps)[self.normal]
        P, D = G[:, [1, 3]], G[:, [4, 6]] / G[:, [0]]
        Q, E = np.roll(P, -1, 0), np.roll(D, -1, 0)
        out = []
        for a, b, u, v, l in zip(P, Q, D, E, np.hypot(*(Q - P).T)):
            q = np.linspace(0, 1, max(4, int(l / 2)), endpoint=False)[:, None]
            out.append((2 * q ** 3 - 3 * q ** 2 + 1) * a + (q ** 3 - 2 * q ** 2 + q) * u * l
                       + (-2 * q ** 3 + 3 * q ** 2) * b + (q ** 3 - q ** 2) * v * l)
        P = np.vstack(out)
        P = P[np.r_[True, np.hypot(*np.diff(P, axis=0).T) > .05]]
        s = np.r_[0, np.hypot(*np.diff(P, axis=0).T)].cumsum()
        x = np.arange(0, s[-1], 1.0)
        P = np.c_[np.interp(x, s, P[:, 0]), np.interp(x, s, P[:, 1])]
        T = np.gradient(P, axis=0)
        k = np.hanning(21)
        curve = np.convolve(np.gradient(np.unwrap(np.arctan2(T[:, 1], T[:, 0]))), k / k.sum(), "same")
        return P, curve


def whoop_face(depth, spacing):
    """Steepest slope, in degrees, between a whoop's peak and the gap beside it."""
    return math.degrees(math.atan(math.pi * depth / spacing))


def measure(folder):
    t = Installed(folder)
    H = t.heights()
    P, K = t.line()
    h = sample(H, t.scale, P[:, 0], P[:, 1])
    w = min(151, len(h) // 4 * 2 - 1)
    k = np.hanning(w)
    ground = np.convolve(np.pad(h, w // 2, "wrap"), k / k.sum(), "valid")
    g = np.degrees(np.arctan(np.gradient(h)))
    peaks = [q for q in range(8, len(h) - 8) if h[q] == h[q - 8:q + 9].max() and abs(K[q]) < 1 / 40]
    peaks = [q for i, q in enumerate(peaks) if i == 0 or q - peaks[i - 1] > 5]
    jumps, runs, run = [], [], []
    for i, q in enumerate(peaks):
        a, b = max(0, q - 40), min(len(h), q + 90)
        rise = h[q] - h[a:q].min()
        if rise >= 2.5:
            jumps.append((q, rise, g[max(0, q - 25):q].max(), -g[q:b].min(), h[q] - h[q:b].min()))
        nxt = peaks[i + 1] if i + 1 < len(peaks) else 10 ** 9
        depth = h[q] - h[q:min(nxt, len(h))].min() if nxt - q < 45 else 0
        if 9 < nxt - q < 45 and 1 < depth < 4.5 and (not run or abs(run[-1][0] - (nxt - q)) < 4):
            run.append((nxt - q, depth, q))
        else:
            if len(run) >= 4:
                sp, dp = np.mean([r[0] for r in run]), np.mean([r[1] for r in run])
                runs.append(dict(at=run[0][2], count=len(run) + 1, spacing=sp, depth=dp, face=whoop_face(dp, sp)))
            run = []
    return dict(name=t.name, scale=t.scale, world=H.shape[0] * t.scale, lap=len(h), gates=len(t.gates),
                hills=float(np.ptp(ground)), jumps=jumps, whoops=runs)


def installed(match=None):
    """Track folders in the MX Simulator folder, most recently ridden first."""
    root = game_dir()
    out = []
    for n in os.listdir(root):
        p = os.path.join(root, n)
        if match and match.lower() not in n.lower():
            continue
        if all(os.path.exists(os.path.join(p, f)) for f in ("terrain.hf", "terrain.png", "timing_gates")):
            lap = os.path.join(p, "lastlap.mxdemo")
            out.append((os.path.getmtime(lap) if os.path.exists(lap) else 0, p))
    return sorted(out, key=lambda r: (-r[0], r[1].lower()))


def report(m):
    print(f"{m['name']}: lap {m['lap']:,} ft, world {m['world']:.0f} ft at {m['scale']:.3g} ft per pixel, "
          f"{m['gates']} gates, {m['hills']:.0f} ft of hills")
    for r in m["whoops"]:
        print(f"  bumps at {r['at']} ft: {r['count']} x {r['spacing']:.1f} ft apart, "
              f"{r['depth']:.1f} ft peak to gap, {r['face']:.0f} deg")
    print("  jumps (feet into the lap, rise, takeoff angle, steepest way down, drop):")
    for q, rise, up, dn, drop in m["jumps"]:
        print(f"    {q:5}  {rise:4.1f} ft  {up:3.0f} deg  {dn:3.0f} deg  {drop:4.1f} ft")


def survey(match=None, limit=None):
    rows, skipped = [], 0
    for ridden, p in installed(match)[:limit]:
        try:
            rows.append((ridden, measure(p)))
        except (OSError, ValueError, IndexError, ZeroDivisionError):
            skipped += 1                             # incomplete or oddly formatted tracks
    for ridden, m in rows:
        day = time.strftime("%Y-%m-%d", time.localtime(ridden)) if ridden else "never"
        print(f"{m['name'][:38]:38} ridden {day:10} lap {m['lap']:6,}  hills {m['hills']:4.0f}  jumps {len(m['jumps']):3}")
    print(f"\n{len(rows)} tracks measured, {skipped} could not be read. Percentiles 10 / 50 / 90:")

    def line(name, v, unit):
        if len(v):
            a, b, c = np.percentile(v, [10, 50, 90])
            print(f"  {name:28} {a:7.1f} {b:7.1f} {c:7.1f} {unit}  ({len(v)} samples)")
    J = [j for _, m in rows for j in m["jumps"]]
    W = [r for _, m in rows for r in m["whoops"]]
    line("lap", [m["lap"] for _, m in rows], "ft")
    line("hills", [m["hills"] for _, m in rows], "ft")
    line("jump rise", [j[1] for j in J], "ft")
    line("takeoff angle", [j[2] for j in J], "deg")
    line("jumps per 1,000 ft", [1000 * len(m["jumps"]) / m["lap"] for _, m in rows], "")
    line("whoop spacing", [r["spacing"] for r in W], "ft")
    line("whoop peak to gap", [r["depth"] for r in W], "ft")
    line("whoop face angle", [r["face"] for r in W], "deg")


# How real outdoor tracks spread (46 in one rider's folder, December 2026): 10th, 50th and 90th percentile.
CHARACTER = {
    "straight": ("share of the lap dead straight", 0.23, 0.32, 0.52),
    "longest": ("longest straight, ft", 201, 358, 720),
    "bend": ("share in gentle bends", 0.25, 0.42, 0.48),
    "corner": ("share in corners", 0.19, 0.25, 0.35),
    "hairpins": ("hairpins per 1,000 ft", 0.46, 0.99, 2.01),
    "tight": ("corners of 90 deg or more per 1,000 ft", 1.08, 1.74, 3.32),
    "swaps": ("left-right changes per 1,000 ft", 1.1, 2.5, 4.3),
    "range": ("height range, ft", 15, 40, 93),
    "climb": ("climbing per 1,000 ft, ft", 13, 31, 56),
    "grade": ("steepest tenth of the lap, deg", 4.1, 8.7, 14.4),
    "side": ("side slope outside corners, deg", 0.62, 1.46, 2.97),
    "jumps": ("jumps per 1,000 ft", 3.3, 4.9, 12.6),
    "rise": ("typical jump, ft", 3.8, 4.9, 7.2),
    "rise90": ("biggest jumps, ft", 7.8, 11.8, 15.7),
    "jbend": ("share of jumps on a bend", 0.32, 0.61, 0.72),
    "gapsd": ("unevenness of jump spacing", 0.71, 0.92, 1.30),
}
PAIRS = (0.29, 0.53, 0.96)                          # how far apart two of those tracks are, same percentiles


def _runs(mask):
    m = np.asarray(mask, bool)
    if m.all() or not m.any():
        return [len(m)] if m.all() else []
    m = np.roll(m, -int(np.flatnonzero(~m)[0]))
    e = np.flatnonzero(np.diff(np.r_[0, m.astype(int), 0]))
    return list(e[1::2] - e[::2])


def turns(P, span, need):
    """How many separate places the line through the gates turns `need` radians or more within `span` ft."""
    T = np.roll(P, -3, 0) - np.roll(P, 3, 0)
    a = np.unwrap(np.arctan2(T[:, 1], T[:, 0]))
    n = len(P)
    a2 = np.r_[a, a + (a[-1] - a[0]) + (a[1] - a[0])]   # a second lap, so a turn over the start counts once
    hit = np.abs(a2[span:span + n] - a2[:n]) >= need
    count, i = 0, 0
    while i < n:
        if hit[i]:
            count, i = count + 1, i + span           # one turn, not every window over it
        else:
            i += 1
    return count


def character(folder):
    """The numbers `compare` uses: how a track bends, climbs and jumps, along the line through its gates."""
    t = Installed(folder)
    H = t.heights()
    P, _ = t.line()
    n = len(P)
    T = np.roll(P, -3, 0) - np.roll(P, 3, 0)
    T /= np.maximum(np.hypot(*T.T), 1e-9)[:, None]
    a = np.unwrap(np.arctan2(T[:, 1], T[:, 0]))
    w = np.hanning(41)
    k = np.gradient(np.convolve(np.pad(a, 20, "edge"), w / w.sum(), "valid"))
    ak = np.abs(k)
    h = sample(H, t.scale, P[:, 0], P[:, 1])
    w = np.hanning(121)
    base = np.convolve(np.pad(h, 60, "wrap"), w / w.sum(), "valid")
    N = np.c_[-T[:, 1], T[:, 0]]
    tilt = (sample(H, t.scale, *(P + N * 12).T) - sample(H, t.scale, *(P - N * 12).T)) / 24
    side = np.degrees(np.arctan(np.convolve(np.pad(tilt, 20, "wrap"), np.ones(41) / 41, "valid")))
    m = measure(folder)
    J, at = [j[1] for j in m["jumps"]], [j[0] for j in m["jumps"]]
    corner = ak > 1 / 140
    sg = np.sign(k) * (ak > 1 / 400)
    G = np.array(t.cps)[t.normal]
    return dict(
        name=t.name, lap=n, straight=float((ak < 1 / 900).mean()), longest=int(max(_runs(ak < 1 / 900), default=0)),
        bend=float(((ak >= 1 / 900) & (ak <= 1 / 140)).mean()), corner=float(corner.mean()),
        hairpins=1000 * turns(P, 200, math.radians(150)) / n, tight=1000 * turns(P, 120, math.radians(90)) / n,
        swaps=1000 * int((np.diff(sg[sg != 0]) != 0).sum()) / n, range=float(np.ptp(base)),
        climb=float(np.clip(np.diff(base), 0, None).sum() * 1000 / n),
        grade=float(np.percentile(np.abs(np.degrees(np.arctan(np.gradient(base)))), 90)),
        side=float(np.percentile(np.abs(side[~corner]), 75)) if (~corner).any() else 0.0,
        jumps=1000 * len(J) / n, rise=float(np.median(J)) if J else 0.0, rise90=float(np.percentile(J, 90)) if J else 0.0,
        jbend=float(np.mean([ak[q] > 1 / 900 for q in at])) if at else 0.0,
        gapsd=float(np.std(np.diff(at)) / max(1, np.mean(np.diff(at)))) if len(at) > 3 else 0.0,
        width=float(np.median(G[:, 0])))


def difference(a, b):
    """How unlike two tracks ride, on a scale where two real tracks are 0.53 apart in the middle."""
    return float(np.sqrt(np.mean([((a[k] - b[k]) / (v[3] - v[1])) ** 2 for k, v in CHARACTER.items()])))


def compare(folders):
    rows = [character(f) for f in folders]
    names = [r["name"][:12] for r in rows]
    print(f"{'':34} {'real tracks 10/50/90':>22}  " + " ".join(f"{n:>12}" for n in names))
    for k, (label, lo, mid, hi) in CHARACTER.items():
        f = "{:.2f}" if hi < 2 else "{:.1f}" if hi < 20 else "{:.0f}"
        print(f"{label:34} {f.format(lo):>6} {f.format(mid):>7} {f.format(hi):>7}  " + " ".join(f"{f.format(r[k]):>12}" for r in rows))
    print(f"{'lap, ft':34} {'':22}  " + " ".join(f"{r['lap']:>12,}" for r in rows))
    print(f"\nHow unlike each pair rides. Two real tracks: {PAIRS[0]} (alike) / {PAIRS[1]} (typical) / {PAIRS[2]} (very different).")
    print("A hairpin turns 150 deg or more within 200 ft of lap.")
    out = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            d = difference(rows[i], rows[j])
            word = "too alike" if d < PAIRS[0] else "less different than most" if d < PAIRS[1] else "as different as most" if d < PAIRS[2] else "very different"
            print(f"  {rows[i]['name'][:24]:24} {rows[j]['name'][:24]:24} {d:.2f}  {word}")
            out.append((rows[i]["name"], rows[j]["name"], d))
    return out


def pieces(folder):
    """What a track is made of, for writing an asset pack profile."""
    import collections
    read = lambda f: open(os.path.join(folder, f), encoding="latin-1").read() if os.path.exists(os.path.join(folder, f)) else ""
    root = os.path.dirname(folder)
    for f in ("statues", "decals", "billboards"):
        c = collections.Counter()
        for l in read(f).splitlines():
            r = re.findall(r"@(\S+)", l)
            if r:
                c[" + ".join(r)] += 1
        print(f"== {f}")
        for k, n in c.most_common(60):
            lost = [p for p in k.split(" + ") if "/" in p and not os.path.exists(os.path.join(source_dir(p.split("/")[0]), p.split("/", 1)[1]))]
            print(f"{n:6}  {k}" + ("   MISSING" if lost else ""))
    print("== surfaces (tile numbers used in `tiles`)")
    tiles = read("tileinfo")
    names = [(re.search(r"^name\s+(.+)$", b, re.M) or re.search(r"texture\s+(\S+)", b)) for b in tiles.split("addtile")]
    used = np.bincount(np.fromfile(os.path.join(folder, "tilemap"), np.uint8), minlength=256)
    for i, n in enumerate(names):
        if n:
            print(f"{i:4}  {n[1].strip()}  ({used[i] / used.sum():.1%} of the map)")

"""Checks a built track: files, layout and how its obstacles compare with real ones."""
import math
import os
import re

import numpy as np

from .layout import Track, dist_to, game_dir
from .measure import Installed, whoop_face
from .terrain import sample

# Measured on installed tracks (61 supercross whoop sets, 3,635 outdoor jumps); see references/sizes.md.
WHOOP_FACE = {"sx": (13, 18, 25), "mx": (6, 17, 25)}        # easiest, skims, steepest seen
TAKEOFF_MAX = {"sx": 42, "mx": 36}
BLEND = {"sx": 10, "mx": 15}                                # how far a run-out may run into the next jump
ROOM = {"sx": (8, 25), "mx": (30, 60)}                      # flat before a corner: minimum after a jump, after whoops


def check(spec, outdir):
    """Returns (problems, notes). Problems must be fixed; notes are worth a look."""
    t = Track(spec)
    out = os.path.join(outdir, t.name)
    bad, note = [], []
    if not os.path.exists(os.path.join(out, "terrain.png")):
        return [f"{out} has not been built yet"], []
    if os.path.getmtime(spec) > os.path.getmtime(os.path.join(out, "terrain.png")):
        bad.append("the track file changed after the last build; build again")
    files(t, out, bad)
    b = Installed(out)
    H = b.heights()
    layout(t, b, bad, note)
    props(t, out, bad)
    paint(t, note)
    joins(t, H, bad)
    ride(t, H, bad, note)
    return bad, note


def files(t, out, bad):
    root, miss = game_dir(), set()
    for f in ("statues", "decals", "billboards", "timing_gates", "lighting", "tileinfo"):
        with open(os.path.join(out, f), encoding="latin-1") as h:
            for r in set(re.findall(r"@([^\s]+)", h.read())):
                if "/" not in r:                     # built into the game
                    continue
                own = r.startswith(t.name + "/")
                p = os.path.join(out, r.split("/", 1)[1]) if own else os.path.join(root, r)
                if not os.path.exists(p):
                    miss.add(r)
    for r in sorted(miss):
        bad.append(f"missing file: {r}")


def layout(t, b, bad, note):
    P = t.path(1.0)
    m = t.cfg["edge"] + 12
    if P.min() < m or P.max() > t.world - m:
        bad.append(f"the track runs within {m:.0f} ft of the edge of the {t.world:.0f} ft map")
    for x, z, half in t.start.path:
        if not (half < x < t.world - half and 5 < z < t.world - 5):
            bad.append(f"start point ({x:.0f}, {z:.0f}) is too close to the edge of the map")
    # lanes too close, or crossing, away from where they join
    q = P[::4]
    n = len(q)
    D = np.hypot(q[:, None, 0] - q[None, :, 0], q[:, None, 1] - q[None, :, 1])
    i = np.arange(n)
    along = np.abs(i[:, None] - i[None])
    along = np.minimum(along, n - along) * 4
    close = np.argwhere((D < t.cfg["apart"]) & (along > 3.2 * t.cfg["apart"]))
    if len(close):
        k = close[np.argmin(D[close[:, 0], close[:, 1]])]
        bad.append(f"two parts of the track are only {D[k[0], k[1]]:.0f} ft apart near "
                   f"({q[k[0], 0]:.0f}, {q[k[0], 1]:.0f}); keep {t.cfg['apart']:.0f} ft between centre lines")
    # gates in riding order, square to the track
    idx = []
    for g in b.normal:
        r, x, _, z, dx, _, dz = b.cps[g]
        d = np.hypot(P[:, 0] - x, P[:, 1] - z)
        j = int(d.argmin())
        v = P[(j + 3) % len(P)] - P[j - 3]
        c = (v @ np.array([dx, dz])) / (np.hypot(*v) * r)
        if d[j] > 12 or c < .55:
            bad.append(f"timing gate {g} is off the line or faces the wrong way near ({x:.0f}, {z:.0f})")
        idx.append(j)
    idx = np.roll(idx, -int(np.argmin(idx)))
    if (np.diff(idx) <= 0).any():
        bad.append("timing gates are not in riding order")
    if b.first[-1] != b.normal[-1]:
        bad.append("the first lap and later laps end at different gates")
    if len(b.gates) != t.start.gates:
        bad.append("wrong number of start gates")
    need = t.start.gates * t.start.pitch / 2
    if t.start.half[0] < need:
        bad.append(f"the start is narrower than its {t.start.gates} gates; make the first half width {need + 4:.0f}")
    lap = t.lap()
    lo, hi = (1900, 4300) if t.kind == "sx" else (3500, 10500)
    if not lo < lap < hi:
        note.append(f"lap is {lap:,.0f} ft; most {'supercross' if t.kind == 'sx' else 'outdoor'} laps are {lo:,} to {hi:,} ft")


SOLID = re.compile(r"/(tuff|180P|90turn|thundervalley|bigtrunk|shrub|semi|van\.|ezup|cd_banner|gp\.bale)", re.I)


def paint(t, note):
    P = t.path(1.0)
    for p in t.art.paint:
        if p.free and dist_to(P, p.x, p.z) < p.size / 2 + t.half:
            note.append(f"{p.image} at ({p.x:.0f}, {p.z:.0f}) is painted partly on the riding line; "
                        "make it smaller, move it, or place it by straight if you want that")


def props(t, out, bad):
    P, st, hit = t.path(1.0), t.start, {}
    lane = 13.5 if t.kind == "sx" else t.half - 1
    with open(os.path.join(out, "statues"), encoding="latin-1") as f:
        for l in f:
            m = re.match(r"\[(\S+) (\S+) (\S+)\] \S+ @(\S+)", l)
            if not m or not SOLID.search(m[4]):
                continue
            x, z = float(m[1]), float(m[3])
            q, lat = st.local(x, z)
            mid, half = st.mid(np.clip(q, 0, st.length))
            if dist_to(P, x, z) < lane or (2 < q < st.length and abs(lat - mid) < half - 3):
                hit.setdefault(os.path.basename(m[4]), []).append((x, z))
    for k, v in hit.items():
        bad.append(f"{len(v)} x {k} standing in the riding line, first at ({v[0][0]:.0f}, {v[0][1]:.0f})")


def joins(t, H, bad):
    """Steps where straights meet corners, and where the start runs into the lap."""
    if t.wear:                                       # bumps and ruts bend the ground on purpose; judge it without them
        from .terrain import wear
        H = H - wear(t)
    for k, leg in enumerate(t.legs):
        for s0, end in ((0, "start"), (leg.L, "end")):
            if any(i.at - 7 < s0 < i.end + 7 for i in leg.items):
                continue
            x = s0 + np.arange(-6, 6.1, .5)
            g = np.diff(sample(H, t.scale, *leg.at(x))) / .5
            if np.abs(np.diff(g)).max() > .12:
                bad.append(f"the ground has a step at the {end} of {leg.name}")
    st, P = t.start, t.path(1.0)
    for q in np.arange(10, st.length, 10.0):
        m, w = st.mid(q)
        x, z = st.world(q, m + np.linspace(-w, w, 25))
        free = np.array([dist_to(P, a, b) > t.cfg["edge"] + 4 for a, b in zip(x, z)])   # off the lap's own jumps
        g = np.abs(np.diff(sample(H, t.scale, x, z))) / (2 * w / 24)
        g = g[free[1:] & free[:-1]]
        if len(g) and g.max() > .15 and t.kind == "mx":
            bad.append(f"the start straight is not level side to side {q:.0f} ft from the gate")
            break


def ride(t, H, bad, note):
    raw = {v: k for k, v in t.raw_to_leg.items()}
    room_jump, room_whoops = ROOM[t.kind]
    for k, leg in enumerate(t.legs):
        where = f"straight {raw[k]} ({leg.name})"
        its = leg.items
        if not its:
            continue
        if its[0].at < 0:
            bad.append(f"{where}: first feature starts before the straight does")
        left = leg.L - max(i.end for i in its)
        if left < -leg.bleed:
            more = f"; run_into_corner allows {leg.bleed:g}" if leg.bleed else ""
            bad.append(f"{where}: features run {-left:.0f} ft past the end of the {leg.L:.0f} ft straight{more}")
            continue
        if left < 0:
            continue                                 # runs into the corner on purpose
        whoops = its[-1].name == "whoop"
        need = room_whoops if whoops else room_jump
        if left < need:
            note.append(f"{where}: only {left:.0f} ft from the last {'whoop' if whoops else 'landing'} to the corner; {need} ft or more is easier")
        for a, b in zip(its, its[1:]):
            if a.group and a.group == b.group and a.name == "whoop":
                continue
            room = 0.5 if "whoop" in (a.name, b.name) else BLEND[t.kind]
            if b.at < a.end - room and not (a.group and a.group == b.group):
                bad.append(f"{where}: {b.name} at {b.at:.0f} ft overlaps the {a.name} before it (ends {a.end:.0f} ft)")
        # measure what was actually built
        s = np.arange(0, leg.L, .25)
        h = sample(H, t.scale, *leg.at(s))
        if t.kind == "mx":                           # take the hill out so only the obstacle is left
            from .shapes import profile
            h = h - np.polyval(np.polyfit(s, h - profile(its, s), 4), s)
        sets = {}
        for i in its:
            if i.name == "whoop":
                sets.setdefault(i.group, []).append(i)
                continue
            m = (s >= i.at) & (s <= i.end)
            if m.sum() < 8:
                continue
            up = math.degrees(math.atan(np.gradient(h[m], .25).max()))
            if up > TAKEOFF_MAX[t.kind]:
                note.append(f"{where}: {i.name} at {i.at:.0f} ft has a {up:.0f} deg face; "
                            f"over {TAKEOFF_MAX[t.kind]} is steeper than nearly every track measured")
        lo, good, worst = WHOOP_FACE[t.kind]
        for g in sets.values():
            mids = [i.at + i.length / 2 for i in g[2:-1]]
            sp = g[1].at - g[0].at
            top = np.interp(mids, s, h)
            gap = np.interp([m + sp / 2 for m in mids[:-1]], s, h)
            face = whoop_face(float(top.mean() - gap.mean()), sp)
            text = f"{where}: {len(g)} whoops, {top.mean() - gap.mean():.1f} ft peak to gap every {sp:g} ft = {face:.0f} deg"
            if face > worst:
                bad.append(text + f"; steeper than any set measured ({worst} deg), so they cannot be skimmed")
            elif face > good:
                note.append(text + f"; {lo} to {good} deg is the range to skim")
            else:
                note.append(text + " (in the range to skim)")

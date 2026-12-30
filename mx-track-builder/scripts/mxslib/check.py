"""Checks a built track: files, layout and how its obstacles compare with real ones."""
import math
import os
import re

import numpy as np

from .layout import Track, dist_to, game_dir
from .measure import Installed, whoop_face
from .props import PROP, model, numbers, slope
from .saf import source_dir
from .terrain import sample

# Measured on installed tracks (61 supercross whoop sets, 3,635 outdoor jumps); see references/sizes.md.
WHOOP_FACE = {"sx": (13, 18, 25), "mx": (6, 17, 25)}        # easiest, skims, steepest seen
TAKEOFF_MAX = {"sx": 42, "mx": 36}
BLEND = {"sx": 10, "mx": 15}                                # how far a run-out may run into the next jump
WIDE, LEVEL = 60, 2                                         # feet across, degrees: a prop this wide shows a lean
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
    note += leaning(out, H, t.scale)
    paint(t, note)
    joins(t, H, bad)
    ride(t, H, bad, note)
    if t.kind == "mx":
        flights(t, H, note)
    return bad, note


def files(t, out, bad):
    miss = set()
    for f in ("statues", "decals", "billboards", "timing_gates", "lighting", "tileinfo"):
        with open(os.path.join(out, f), encoding="latin-1") as h:
            for r in set(re.findall(r"@([^\s]+)", h.read())):
                if "/" not in r:                     # built into the game
                    continue
                own = r.startswith(t.name + "/")
                src, rest = r.split("/", 1)
                p = os.path.join(out, rest) if own else os.path.join(source_dir(src), rest)
                if not os.path.exists(p):
                    miss.add(r)
    for r in sorted(miss):
        bad.append(f"missing file: {r}")


def close_pass(t):
    """Where two parts of the track come nearer than they need, away from where they join:
    (feet apart, feet wanted, x, z) at the closest such place, or None."""
    P = t.path(1.0)
    q = P[::4]
    n = len(q)
    D = np.hypot(q[:, None, 0] - q[None, :, 0], q[:, None, 1] - q[None, :, 1])
    i = np.arange(n)
    along = np.abs(i[:, None] - i[None])
    along = np.minimum(along, n - along) * 4
    need = t.cfg["apart"]
    if t.curve:                                      # lanes of their own width, with the usual room between
        hw = t.half_along(len(P), 1.0)[::4]
        need = hw[:, None] + hw[None] + (t.cfg["apart"] - 2 * t.half)
    close = np.argwhere((D < need) & (along > 3.2 * t.cfg["apart"]))
    if not len(close):
        return None
    k = close[np.argmin(D[close[:, 0], close[:, 1]])]
    want = need if np.isscalar(need) else need[k[0], k[1]]
    return float(D[k[0], k[1]]), float(want), float(q[k[0], 0]), float(q[k[0], 1])


def close_text(c):
    return f"two parts of the track are only {c[0]:.0f} ft apart near ({c[2]:.0f}, {c[3]:.0f}); keep {c[1]:.0f} ft between centre lines there"


def layout(t, b, bad, note):
    P = t.path(1.0)
    m = t.cfg["edge"] + 12
    if P.min() < m or P.max() > t.world - m:
        bad.append(f"the track runs within {m:.0f} ft of the edge of the {t.world:.0f} ft map")
    for x, z, half in t.start.path:
        if not (half < x < t.world - half and 5 < z < t.world - 5):
            bad.append(f"start point ({x:.0f}, {z:.0f}) is too close to the edge of the map")
    c = close_pass(t)                                # lanes too close, or crossing, away from where they join
    if c:
        bad.append(close_text(c))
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
            on = t.gap(x, z) < -1 if t.curve else dist_to(P, x, z) < lane
            if on or (2 < q < st.length and abs(lat - mid) < half - 3):
                hit.setdefault(os.path.basename(m[4]), []).append((x, z))
    for k, v in hit.items():
        bad.append(f"{len(v)} x {k} standing in the riding line, first at ({v[0][0]:.0f}, {v[0][1]:.0f})")


def leaning(out, H, scale):
    """Notes on wide props whose spot is not level: the game leans every statue with the ground right there."""
    with open(os.path.join(out, "statues"), encoding="latin-1") as f:
        rows = [(m[5], numbers(m.groups()[:4])) for m in PROP.finditer(f.read())]
    spots = {}
    for ref, at in rows:
        if not at or "/" not in ref:
            continue
        lean = math.degrees(math.atan(math.hypot(*map(float, slope(H, scale, at[0], at[2])))))
        if lean > LEVEL:
            spots.setdefault(ref, []).append((lean, at[0], at[2]))
    said = []
    for ref, there in spots.items():
        track, rest = ref.split("/", 1)
        got = model(os.path.join(out if track.lower() == os.path.basename(out).lower() else source_dir(track), rest))
        if not got or not len(got[0]):
            continue
        wide = float(np.ptp(got[0][:, (0, 2)], axis=0).max())
        if wide > WIDE:
            lean, x, z = max(there)
            said.append((wide * math.sin(math.radians(lean)), f"{len(there)} x {os.path.basename(ref)}, {wide:.0f} ft wide", lean, x, z))
    said.sort(reverse=True)
    notes = [f"{what}, on ground that is not level: the game leans it {lean:.0f} deg at ({x:.0f}, {z:.0f}), one side {rise:.0f} ft "
             "higher than the other; fine for a truck parked there, but a building needs a level spot, with its model shifted to "
             "where it belongs" for rise, what, lean, x, z in said[:3]]
    return notes + [f"{len(said) - 3} more wide props lean like that"] * (len(said) > 3)


def joins(t, H, bad):
    """Steps where straights meet corners, and where the start runs into the lap."""
    if t.wear:                                       # bumps and ruts bend the ground on purpose; judge it without them
        from .terrain import wear
        H = H - wear(t)
    for k, leg in enumerate(t.legs if not t.curve else ()):   # a line has no joins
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
    if t.curve:
        line_order(t, bad, note)
    for k, leg in enumerate(t.legs):
        where = f"{'point' if t.curve else 'straight'} {raw[k]} ({leg.name})"
        its = leg.items
        if not its:
            continue
        if t.curve:
            measured(t, H, leg, where, its, note, bad)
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
        measured(t, H, leg, where, its, note, bad)


def measured(t, H, leg, where, its, note, bad):
    """Takeoff faces and whoop slopes, measured on what was built."""
    halves = {i.side for i in its} - {None}
    if halves:                                       # up the middle of the half a jump stands on
        for half in sorted(halves):
            measure_along(t, H, leg, where, [i for i in its if i.side == half], note, bad, 8 if half == "right" else -8)
        its = [i for i in its if i.side is None]
    if its:
        measure_along(t, H, leg, where, its, note, bad)


def measure_along(t, H, leg, where, its, note, bad, off=0):
    if t.curve:                                      # a line's features may run on past the next point
        s = np.arange(its[0].at - 20, max(leg.L, max(i.end for i in its) + 20), .25)
    else:
        s = np.arange(0, leg.L, .25)
    h = sample(H, t.scale, *(t.curve.at(leg.s0 + s, off) if t.curve else leg.at(s)))
    if t.kind == "mx":                               # take the hill out so only the obstacle is left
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
        sp = g[-1].at - g[-2].at                     # a supercross set starts with a wider gap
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


def line_order(t, bad, note):
    """On a line, features may run past the next point, so overlaps are judged round the whole lap; a
    landing straight into a tight corner is worth a look."""
    c, its = t.curve, t.curve.items
    where = lambda i: f"point {i.piece + 1} ({c.pieces[i.piece].name})"
    for a, b in zip(its, its[1:]):
        if a.group and a.group == b.group:
            continue
        room = 0.5 if "whoop" in (a.name, b.name) else BLEND["mx"]
        if b.at < a.end - room:
            bad.append(f"{where(b)}: {b.name} at {b.at - c.pieces[b.piece].s0:.0f} ft overlaps the {a.name} before it")
    for i in its:
        q = np.arange(i.end, i.end + 30, 2.0)
        if abs(c.value(c.K, q)).max() > 1 / 45:
            note.append(f"{where(i)}: the {i.name} at {i.at - c.pieces[i.piece].s0:.0f} ft lands within 30 ft of a corner "
                        "tighter than 45 ft; riders need room to set up")


def speeds(t, P, h):
    """A rough idea of how fast a rider goes round the lap, mph: corners as fast as the grip allows, strong
    acceleration that fades with speed, hard braking, and hills taken into account."""
    T = np.gradient(P, axis=0)
    a = np.unwrap(np.arctan2(T[:, 1], T[:, 0]))
    k = np.hanning(21)
    K = np.abs(np.convolve(np.pad(np.gradient(a), 10, "wrap"), k / k.sum(), "valid"))
    cap = np.minimum(np.sqrt(0.9 * 32.2 / np.maximum(K, 1e-6)), 95.0) ** 2
    v2, n = cap.copy(), len(P)
    dh = np.diff(np.r_[h, h[:1]])
    for _ in range(2):                               # twice round, so the lap closes on itself
        for i in range(n):                           # accelerate
            j = (i + 1) % n
            v = math.sqrt(v2[i])
            v2[j] = min(v2[j], cap[j], v2[i] + 2 * 26 * max(0.0, 1 - v / 110) - 2 * 32.2 * dh[i])
        for i in range(n - 1, -1, -1):               # brake for what comes next
            j = (i + 1) % n
            v2[i] = min(v2[i], v2[j] + 2 * 26 + 2 * 32.2 * dh[i])
    return np.sqrt(np.maximum(v2, 0)) / 1.4667


def spans(speeds):
    """[35, 36, 37, 61] in words: 35 to 37 and 61."""
    runs = np.split(speeds, np.flatnonzero(np.diff(speeds) > 1) + 1)
    said = [f"{r[0]} to {r[-1]}" if len(r) > 1 else f"{r[0]}" for r in runs]
    return " and ".join([", ".join(said[:-1])] * (len(said) > 1) + said[-1:])


def flights(t, H, note):
    """Each double, triple, table, step-up and big single ridden at every speed from 18 to 66 mph: which of them
    reach its landing and meet the ground no harder than a 9 ft drop to flat, which come down short of it and which
    land hard, against a rough idea of the speed a rider has there. The bike leaves where the ground curves away
    faster than gravity can hold it down; a speed too slow for that is not named."""
    P = t.path(1.0)
    h = sample(H, t.scale, P[:, 0], P[:, 1])
    have = speeds(t, P, h)
    n = len(P)
    jumps = {}
    for k, leg in enumerate(t.legs):
        for it in leg.items:
            if it.name in ("whoop", "roller") or it.side or it.crest()[2] < 3:   # the middle of the lane passes a half one
                continue
            together = it.group and it.group.split("@")[0] in ("double", "triple")
            jumps.setdefault((k, it.group if together else id(it)), []).append(it)
    raw = {v: k for k, v in t.raw_to_leg.items()}
    w = np.exp(-0.5 * (np.arange(-6, 7) / 3.0) ** 2)                # smooth over about 3 ft: bumps don't launch
    for (k, _), its in jumps.items():
        leg, first, last = t.legs[k], its[0], its[-1]
        if len(its) == 1 and first.crest()[2] < 6:
            continue
        q = np.arange(0, first.length, 0.25)
        f = first.f(q)
        rim = int(np.argmax(f >= 0.9 * f.max()))                 # near the top of the face
        x, z = leg.at(first.at + q[rim])
        j = int(np.argmin(np.hypot(P[:, 0] - x, P[:, 1] - z)))
        idx = np.arange(j - 40, j + 260)
        g = h[idx % n]
        H1 = lambda q: np.interp(q, idx, g)
        near = lambda s: float(idx[int(np.argmin(np.hypot(*(P[idx % n] - np.array(leg.at(s))).T)))])
        top0 = last.crest()[0]                                   # short of the landing's top is short
        z0 = near(top0)
        face = near(first.at + q[rim + int(np.argmax(np.gradient(f, 0.25)[rim:] < 0.02))])   # where its own face ends
        x1 = np.arange(j - 30, j + 20, 0.5)
        y1 = np.convolve(np.pad(H1(x1), 6, "edge"), w / w.sum(), "valid")
        sl = np.gradient(y1, 0.5)
        bend = -np.gradient(sl, 0.5) / (1 + sl * sl) ** 1.5      # how fast the ground curves away, 1/ft
        how = {"lands on the landing at": [], "short at": [], "hard at": [], "flies over 240 ft at": []}
        clean, short, hard, far = how.values()
        for mph in range(18, 67):
            v = mph * 1.4667                         # ride up the face; leave where the ground curves away faster
            off = np.flatnonzero((v * v * bend > 32.2 / np.sqrt(1 + sl * sl)) & (x1 > j - 8))   # than gravity holds the bike down
            while len(off):
                q0, s1 = x1[off[0]], sl[off[0]]
                vx, vy = v / math.hypot(1, s1), v * s1 / math.hypot(1, s1)
                tt = np.arange(0.08, 4, 0.005)
                X, Y = q0 + vx * tt, H1(q0) + vy * tt - 16.1 * tt * tt
                down = np.flatnonzero((Y <= H1(X)) | (X > idx[-1]))
                if not len(down) or X[down[0]] > idx[-1]:
                    far.append(mph)
                    break
                m = down[0]
                if X[m] < face - 3:                  # only a hop up its own face: ride on from there
                    off = off[x1[off] > X[m]]
                    continue
                ground = math.degrees(math.atan((H1(X[m] + .5) - H1(X[m] - .5))))
                bike = math.degrees(math.atan2(vy - 32.2 * tt[m], vx))
                soft = v * math.sin(math.radians(ground - bike)) < 24           # about a 9 ft drop to flat
                (short if X[m] < z0 - 3 else clean if soft else hard).append(mph)
                break
        name = first.group.split("@")[0] if len(its) > 1 else first.name
        where = f"{'point' if t.curve else 'straight'} {raw[k]} ({leg.name}): {name} at {first.at:.0f} ft"
        speed = f"a rider has about {have[j]:.0f} mph there (a rough guess)"
        ways = ", ".join(f"{way} {spans(at)}" for way, at in how.items() if at)
        if not clean:
            ways = f" ({ways} mph)" if ways else ""
            note.append(f"{where} has no speed from 18 to 66 mph that lands on its landing{ways}; {speed}")
            continue
        text = f"{where}: {ways} mph; {speed}"
        if have[j] < clean[0] - 3:
            text += "; riders may come up short"
        elif have[j] > max([c for c in clean if c <= have[j]], default=clean[0]) + 6 and len(its) > 1:
            text += "; fast riders have to roll off for it"
        note.append(text)

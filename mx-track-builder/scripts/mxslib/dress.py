"""Everything you see: blocks, stakes, trees, gates, ground paint and surface types."""
import math
import os
import re

import numpy as np
from PIL import Image

from .layout import dist_to
from .shapes import half_turn, smooth
from .terrain import noise


def lighting(t):
    return t.art.lighting or read(t, "lighting")


def read(t, name):
    with open(os.path.join(t.src, name), encoding="latin-1") as f:
        return f.read()


def along(dx, dz):
    return math.atan2(dx, dz)


class Statues:
    def __init__(self, t):
        self.t, self.out, self.root, self.used = t, [], t.pack["track"], {}

    def put(self, x, z, ang, role, tex=None, y=0.0):
        r = self.t.pack["statues"][role]
        png, shp = tex or r["texture"], r.get("shape")
        own, jm = self.t.art.skins.get(role), self.t.art.models.get(role)
        if own and not png.startswith("@"):          # the track's own artwork, in turn
            k = self.used[role] = self.used.get(role, -1) + 1
            png = self.t.art.ref(own[k % len(own)])
        png = png if png.startswith("@") else f"@{self.root}/{png}"
        tail = f"@{self.root}/{shp}" if shp and not jm else "null"
        model = self.t.art.ref(jm) if jm else f"@{self.root}/{r['model']}"
        self.out.append(f"[{x:.6f} {y:.6f} {z:.6f}] {half_turn(ang):.6f} {model} {png} {tail}")


def start_props(t, S):
    st = t.start
    back, fwd = along(-st.ux, -st.uz), along(st.ux, st.uz)
    for i in range(st.gates):
        S.put(*st.world(-t.pack["pad_back"], st.gate_lat(i)), back, "start_pad")
    for e in t.pack["start_extras"]:
        S.put(*st.world(e["ahead"], e.get("side", 0)), fwd if e["faces"] == "forward" else back, e["role"])


def start_lap_side(t):
    """Which side of the start straight the lap joins from: -1 or 1."""
    st = t.start
    q, lat = st.local(*t.path().T)
    near = (q > st.open_from * .5) & (q < st.length + 40)
    return -1 if not near.any() or np.mean(lat[near] - np.interp(q[near], st.q, st.lat)) < 0 else 1


# ------------------------------------------------------------------ supercross
def sx_statues(t):
    S, P, st = Statues(t), t.pack, t.start
    colours, off = P["block_colours"] * 9, P["block_offset"]

    def block(x, z, dx, dz, c):
        S.put(x, z, along(dx, dz), "block", tex=P["block_texture"].format(c))

    def edge(x, z, dx, dz, c):                       # a lane's edge block, left out where the start runs through
        q, lat = st.local(x, z)
        mid, half = st.mid(q)
        if not (0 < q < st.length and abs(lat - mid) < half - 2):
            block(x, z, dx, dz, c)
    for leg, c in zip(t.legs, colours):
        n = max(2, int(round(leg.L / 16.5)))
        for k in range(n):
            for side in (-1, 1):
                edge(*leg.at((k + 0.5) * leg.L / n, side * off), leg.ux, leg.uz, c)
    for tn, c in zip(t.turns, colours):
        ro = tn.r + 19.5
        n = int(round(math.radians(tn.sweep) * ro / 9.0))
        for x, z, ang in tn.arc(ro, n, trim=12 if tn.hairpin else 4):
            block(x, z, -math.sin(math.radians(ang)), math.cos(math.radians(ang)), c)
        if tn.hairpin:
            S.put(tn.cx, tn.cz, math.radians(180 - tn.facing), "inside_180")
        elif tn.sweep > 50:                          # a gentle bend needs no inside marker
            f, q = math.radians(tn.facing), max(0, tn.r - 15)
            S.put(tn.cx + q * math.cos(f), tn.cz + q * math.sin(f), -1.570796, "inside_90")
    for a, b in zip(t.link[:-1], t.link[1:]):        # inside edge of the run from the finish to turn one
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uz = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        n = max(1, int(round(L / 17)))
        for k in range(n):
            s = (k + 0.5) * L / n
            edge(a[0] + ux * s - uz * off, a[1] + uz * s + ux * off, ux, uz, 5)
    lap_side = start_lap_side(t)
    for q in np.arange(17, st.length + 10, 16.5):    # both sides of the start, until the lap joins
        for side in (-1, 1):
            if side == lap_side and q >= st.open_from:
                continue
            (m, w), (m2, w2) = st.mid(q), st.mid(q + 5)
            x, z = st.world(q, m + side * w)
            x2, z2 = st.world(q + 5, m2 + side * w2)
            block(x, z, x2 - x, z2 - z, P["start_colour"])
    start_props(t, S)
    leg = t.legs[t.finish_leg]
    S.put(*leg.at(t.finish_at, -P["finish_side"]), along(leg.ux, leg.uz), "finish")
    for k in t.dress.get("nets", []):
        tn = t.turns[k - 1]
        f = math.radians(tn.facing)
        S.put(tn.cx + 46 * math.cos(f), tn.cz + 46 * math.sin(f), math.radians(270 - tn.facing), "net")
    # stadium shell, plus the pack's own props wherever they stand clear of the new lanes
    path = t.path()
    box = t.dress.get("keep_props_outside", [*(path.min(0) - 25), *(path.max(0) + 25)])
    drop = [re.compile("/" + re.escape(str(n)) + r"\.jm\b", re.I) for n in t.dress.get("drop_props", [])]
    for l in read(t, "statues").splitlines():
        m = re.match(r"\[([-\d.]+) [-\d.]+ ([-\d.]+)\]", l)
        if not m:
            continue
        x, z = float(m[1]), float(m[2])
        clear = x < box[0] or x > box[2] or z < box[1] or z > box[3]
        if any(d.search(l) for d in drop):           # props the track file leaves out, by model name
            continue
        if re.search(P["shell"], l) or (x > P["props_min_x"] and clear and re.search(P["props"], l)):
            S.out.append(l.strip())
    return S.out


def decal(x, z, a, size, ref):
    return f"[{x:.6f} {z:.6f}] {a:.6f} {size:.6f} 1.000000 {ref}"


def paint_decals(t):
    """The track's own ground paint, laid on top of the dirt. The top of each picture points along (ux, uz)."""
    return [decal(p.x, p.z, p.angle, p.size, t.art.ref(p.image)) for p in t.art.paint]


def sx_decals(t):
    rng = np.random.default_rng(t.seed)
    P = t.pack
    fx0, fz0, fx1, fz1 = P["floor"]
    out = []
    for x in np.arange(fx0, fx1, 11.0):              # even coat of dirt over the whole floor
        for z in np.arange(fz0, fz1, 11.0):
            out.append((x + rng.uniform(-1.5, 1.5), z + rng.uniform(-1.5, 1.5), "floor"))
    for x, z in t.path()[::3]:
        for _ in range(3):
            out.append((x + rng.uniform(-11, 11), z + rng.uniform(-11, 11), "lane"))
    st = t.start
    for q in np.arange(7, st.length, 7.0):
        m, w = st.mid(q)
        for l in np.arange(-w + 8, w - 7, 11.0):
            x, z = st.world(q, m + l)
            out.append((x + rng.uniform(-3, 3), z + rng.uniform(-3, 3), "lane"))
    for leg in t.legs:
        if leg.surface == "sand":
            for s in np.arange(12, leg.L - 10, 8.0):
                for q in (-9, 0, 9):
                    ds = rng.uniform(-2, 2)
                    out.append((*leg.at(s + ds, q + rng.uniform(-1.5, 1.5)), "sand"))
    keep = [l.strip() for l in read(t, "decals").splitlines() if l.strip() and re.search(P["keep_decals"], l)]
    return keep + [decal(x, z, rng.uniform(-math.pi, math.pi), 36 if k == "floor" else 24,
                         f"@{P['track']}/{P['decals'][k]}") for x, z, k in out]


# ------------------------------------------------------------------ outdoor
def mx_statues(t):
    S, P = Statues(t), t.pack
    rng = np.random.default_rng(t.seed + 7)
    path, st, d = t.path(), t.start, t.dress
    off = t.half + 1.0
    pad = d.get("paddock")

    def in_start(x, z, room):
        q, lat = st.local(x, z)
        m, w = st.mid(np.clip(q, 0, st.length))
        return -70 - room < q < st.length + room and abs(lat - m) < w + room

    def edge(x, z, ang, role, tex=None):             # only where it is clear of every lane
        if dist_to(path, x, z) > t.half - 0.5 and not in_start(x, z, -1):
            S.put(x, z, ang, role, tex)
    ads, b = [t.art.ref(f) for f in t.art.skins.get("banner", [])] or P["banner_textures"], 0
    for leg in t.legs:
        ang = along(leg.ux, leg.uz)
        n = max(2, int(leg.L / 24))
        for k in range(n + 1):
            for side in (-1, 1):
                edge(*leg.at(k * leg.L / n, side * off), ang, "stake")
        for it in leg.items:                         # bales mark the foot of each bigger jump
            if it.name != "whoop" and it.crest()[2] >= 5:
                for side in (-1, 1):
                    for s in (it.at + 4, it.at + 12):
                        edge(*leg.at(s, side * (off + 3)), ang, "bale")
        if leg.L > 260:                              # a short row of banners on the longer straights
            side, s0 = rng.choice((-1, 1)), rng.uniform(.3, .55) * leg.L
            for k in range(4):
                edge(*leg.at(s0 + k * 13, side * (off + 12)), math.atan2(-leg.uz, leg.ux), "banner", ads[b % len(ads)])
            b += 1
    for tn in t.turns:
        r = tn.r + t.half + 20
        for x, z, a in tn.arc(r, max(2, int(math.radians(tn.sweep) * r / 24)), trim=4):
            edge(x, z, math.radians(-a), "stake")
        ri = tn.r - t.half - 1
        if ri > 3:
            for x, z, a in tn.arc(ri, max(2, int(math.radians(tn.sweep) * ri / 12)), trim=2):
                edge(x, z, math.radians(-a), "bale")
        if tn.sweep > 60:
            r += 14
            n = min(5, int(math.radians(tn.sweep) * r / 14))
            for k in range(n):
                a = math.radians(tn.facing) + (k - (n - 1) / 2) * 13 / r
                edge(tn.cx + r * math.cos(a), tn.cz + r * math.sin(a), math.atan2(-math.cos(a), -math.sin(a)),
                     "banner", ads[b % len(ads)])
            b += 1
    start_props(t, S)
    side = start_lap_side(t)
    for q in np.arange(20, st.length, 24):
        for sd in (-1, 1):
            if sd == side and q >= st.open_from:
                continue
            m, w = st.mid(q)
            x, z = st.world(q, m + sd * (w + 2))
            if dist_to(path, x, z) > t.half + 1:
                S.put(x, z, along(st.ux, st.uz), "stake")
    leg = t.legs[t.finish_leg]
    S.put(*leg.at(t.finish_at), along(leg.ux, leg.uz) + P["finish_turn"], "finish")
    if pad:                                          # trucks, vans and tents in rows
        for r, (role, gap) in enumerate((("semi", 26), ("van", 15), ("tent", 18))):
            tex = P["paddock_textures"][role]
            for k in range(int(d.get("paddock_columns", 7))):
                x, z = pad[0] + k * gap, pad[1] + r * 70
                if max(x, z) < t.world - 15 and dist_to(path, x, z) > 60 and not in_start(x, z, 25):
                    S.put(x, z, 0.0, role, tex[k % len(tex)])
    clump, cell = noise(t.seed + 90, 257, 9), t.world / 256

    def scatter(role, count, near, far, clumped, apart):
        made, tries = [], 0
        while len(made) < count and tries < count * 80:
            tries += 1
            x, z = rng.uniform(25, t.world - 25, 2)
            if clumped and clump[int(z / cell), int(x / cell)] < rng.uniform(-.25, .5):
                continue
            if not near < dist_to(path, x, z) < far or in_start(x, z, near - t.half):
                continue
            if pad and pad[0] - 45 < x < pad[0] + 215 and pad[1] - 60 < z < pad[1] + 190:
                continue
            if t.art.covers(x, z, 18 if role.startswith("tree") else 4):
                continue
            if any((x - a) ** 2 + (z - c) ** 2 < apart * apart for a, c in made):
                continue
            made.append((x, z))
            S.put(x, z, rng.uniform(-math.pi, math.pi), role)
    scatter("tree", int(d.get("trees", 230)), 62, 1e9, True, 22)
    scatter("tree2", int(d.get("trees2", 45)), 62, 1e9, True, 30)
    scatter("bush", int(d.get("bushes", 40)), 45, 400, False, 25)
    scatter("grass", int(d.get("grass", 620)), 40, 170, False, 9)
    return S.out


def mx_decals(t):
    rng = np.random.default_rng(t.seed)
    ref = t.art.ref(t.art.dirt) if t.art.dirt else f"@{t.pack['track']}/{t.pack['decals']['lane']}"
    out = [decal(t.world / 2, t.world / 2, 0.0, t.world, f"@{t.name}/ground.png")]
    spin = lambda: rng.uniform(-math.pi, math.pi)
    for x, z in t.path(6.0):
        for _ in range(3):
            out.append(decal(x + rng.uniform(-13, 13), z + rng.uniform(-13, 13), spin(), 30, ref))
    st = t.start
    for q in np.arange(-8, st.length, 11.0):
        m, w = st.mid(max(q, 0))
        for l in np.arange(-w + 8, w - 7, 13.0):
            x, z = st.world(q, m + l)
            out.append(decal(x + rng.uniform(-3, 3), z + rng.uniform(-3, 3), spin(), 30, ref))
    return out


def lines(t, out, X, Z, d, g):
    """Glowing lines on the ground: `grid` squares off the track, `glow` stripes beside the dirt."""
    rgb = lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32)

    def add(m, colour):
        for k in range(3):
            out[..., k] = np.clip(out[..., k] * (1 - m) + colour[k] * m, 0, 255)
    v = g.get("grid")
    if v:
        n, w = float(v.get("every", 64)), float(v.get("width", 1.5))
        a = np.minimum(np.abs((X + n / 2) % n - n / 2), np.abs((Z + n / 2) % n - n / 2))
        m = np.maximum(np.clip(w / 2 + .5 - a, 0, 1) * .9, .3 * np.exp(-np.maximum(a - w / 2, 0) / 2.2))
        add((m * smooth((d - t.half - 12) / 14)).astype(np.float32), rgb(v["colour"]))
    v = g.get("glow")
    if v:
        a = np.abs(d - t.half - float(v.get("offset", 8)))
        w = float(v.get("width", 1.6))
        m = np.maximum(np.clip(w / 2 + .5 - a, 0, 1), .45 * np.exp(-np.maximum(a - w / 2, 0) / 2.5))
        add(m.astype(np.float32), rgb(v["colour"]))


def ground_image(t, D, size=4096):
    """Painted aerial for outdoor tracks: grass, worn edges, dirt where you ride."""
    rng = np.random.default_rng(t.seed + 3)
    rgb = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]
    g = t.ground
    green, dry = rgb(g.get("grass", "#5f6f3a")), rgb(g.get("dry_grass", "#94875a"))
    dirt = rgb(g.get("dirt", t.pack["dirt_colour"]))
    c0, c1, c2, c3 = (noise(t.seed + 20 + k, size, c).astype(np.float32) for k, c in enumerate((7, 40, 230, 900)))
    mix = np.clip(.45 + .35 * c0 + .25 * c1 + .2 * c2 + .12 * c3, 0, 1)
    d = np.array(Image.fromarray(np.minimum(D, 500).astype(np.float32)).resize((size, size), Image.BILINEAR))
    wob = 5 * c1 + 4 * c2 + 2.5 * c3                 # ragged edges, not a ruler line
    lane = 1 - smooth((d + wob * .6 - t.half - 4) / 9)
    worn = .55 * (1 - smooth((d + wob * 2 - t.half - 14) / 34))
    xs = (np.arange(size) + .5) * t.world / size
    X, Z = np.meshgrid(xs, xs)
    st = t.start
    q, lat = st.local(X, Z)
    m, w = st.mid(np.clip(q, 0, st.length))
    e = np.hypot(np.maximum(np.abs(lat - m) - w, 0), np.maximum(np.maximum(-35 - q, q - st.length), 0))
    lane = np.maximum(lane, 1 - smooth((e + wob * .6 - 3) / 9))
    e0 = e + t.half                                  # distance from the dirt, counting the start straight
    pad = t.dress.get("paddock")
    if pad:
        e = np.hypot(np.maximum(np.maximum(pad[0] - 30 - X, X - pad[0] - 190), 0),
                     np.maximum(np.maximum(pad[1] - 40 - Z, Z - pad[1] - 170), 0))
        worn = np.maximum(worn, .8 * (1 - smooth((e + wob * 2) / 25)))
    worn *= float(g.get("worn", 1))
    a = np.maximum(lane, worn)
    grain = rng.normal(0, 1, (size, size)).astype(np.float32) * (5 - 2 * lane)
    out = np.zeros((size, size, 3), np.uint8)
    for k in range(3):
        c = green[k] * (1 - mix) + dry[k] * mix
        out[..., k] = np.clip(c * (1 - a) + dirt[k] * (1 + .05 * c2) * a + grain, 0, 255)
    if g.get("grid") or g.get("glow"):
        lines(t, out, X, Z, np.minimum(d, e0), g)
    return Image.fromarray(out)


# ------------------------------------------------------------------ surfaces
def tilemap(t):
    """Surface numbers. Plain base dirt heaps up as it is ridden, so short strips of it between a
    corner and a jump go rough; blend straight from one surface to the next there instead."""
    n = 2 ** t.res
    c = (np.arange(n) + 0.5) * 2 * t.scale
    TX, TZ = np.meshgrid(c, c)
    P = t.pack["tiles"]
    T = np.full((n, n), P["base"], np.uint8)
    blend = 6.0
    if "berm" in P:
        for tn in t.turns:
            d = np.hypot(TX - tn.cx, TZ - tn.cz)
            ang = np.degrees(np.arctan2(TZ - tn.cz, TX - tn.cx))
            past = np.radians(np.abs((ang - tn.facing + 180) % 360 - 180) - tn.sweep / 2) * tn.r   # ft beyond the arc
            ring = (d > max(0, tn.r - 16)) & (d < tn.r + 20)
            T[ring & (past >= 0) & (past < blend) & (T == P["base"])] = P["berm_edge"]
            T[ring & (past < 0)] = P["berm"]
    for leg in t.legs:
        surf = P["surfaces"].get(leg.surface)
        if not surf or not (leg.items or leg.surface == "sand"):
            continue
        s, l = leg.coords(TX, TZ)
        main, ent, ex = surf
        if leg.surface == "sand":
            s0, s1 = 12, leg.L - 14
        else:
            s0, s1 = leg.items[0].at - 2, max(i.end for i in leg.items) + 2
        a, b = s0 - blend, s1 + blend
        if "berm" in P:                              # no room for a proper stretch of base: carry on to the berm
            join = P.get("berm_jump", ent) if leg.surface == "dirt" else None
            if s0 < 25:
                a, s0, ent = -2, (blend - 2 if join else s0), join or ent
            if leg.L - s1 < 25:
                b, s1, ex = leg.L + 2, (leg.L + 2 - blend if join else s1), join or ex
        wide = np.abs(l) < t.half + 2.5
        T[wide & (s >= a) & (s < s0)] = ent
        T[wide & (s > s1) & (s <= b)] = ex
        T[wide & (s >= s0) & (s <= s1)] = main
    st = t.start
    q, lat = st.local(TX, TZ)
    T[(q < 1) & (q > -9) & (np.abs(lat) < st.gates * st.pitch / 2 + 2)] = P["gate_pad"]
    return T

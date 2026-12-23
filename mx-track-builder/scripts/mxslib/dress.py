"""Everything you see: blocks, stakes, trees, gates, ground paint and surface types."""
import math
import os
import re
import shutil

import numpy as np
from PIL import Image

from .layout import dist_to
from .shapes import SpecError, half_turn, smooth
from .terrain import noise


def lighting(t):
    return t.art.lighting or read(t, "lighting")


def sun(text):
    """Which way the sun is, its colour and the colour of the shade, from what a `lighting` file says."""
    out = []
    for key, usual in (("sun_vector", (-1, 1.2, 1)), ("sun_color", (.8, .78, .74)), ("ambient", (.4, .4, .42))):
        m = re.search(rf"^\s*{key}\b(.*)", text, re.M)
        v = [float(n) for n in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", m[1])] if m else []
        out.append(np.array(v[:3] if len(v) >= 3 else usual, float))
    return out


def read(t, name):
    with open(t.borrowed(name), encoding="latin-1") as f:
        return f.read()


def along(dx, dz):
    return math.atan2(dx, dz)


class Statues:
    def __init__(self, t):
        self.t, self.out, self.root, self.used = t, [], t.pack["track"], {}
        self.rng = np.random.default_rng(t.seed + 11)  # which size of a plant, apart from every other choice
        self.mix = np.random.default_rng(t.seed + 13)  # which of the track's own pictures, where they are mixed

    def ref(self, p):
        """A pack path: in the source track, or `@other_track/...` for one borrowed from another track."""
        return p if p.startswith("@") else f"@{self.root}/{p}"

    def has(self, role):
        return role in self.t.pack["statues"]

    def skin(self, role, own, x, z):
        """The track's own artwork: in turn or, where it is mixed, at random. Then it is one of those used least that
        is not within 30 ft already or, with too few for that, the one that is furthest off."""
        if role not in self.t.art.mixed:
            k = self.used[role] = self.used.get(role, -1) + 1
            return own[k % len(own)]
        used = self.used.setdefault(role, {f: [] for f in own})
        off = {f: min((math.hypot(a - x, b - z) for a, b in used[f]), default=math.inf) for f in own}
        free = [f for f in own if off[f] >= 30] or [max(own, key=off.get)]
        few = min(len(used[f]) for f in free)
        free = [f for f in free if len(used[f]) <= few + 2]
        f = free[int(self.mix.integers(len(free)))]
        used[f].append((x, z))
        return f

    def put(self, x, z, ang, role, tex=None, y=0.0):
        r = self.t.pack["statues"][role]
        if self.t.kind == "sx" and not stadium(self.t):
            r = self.t.pack.get("open", {}).get(role, r)     # what hangs in the stadium stands on the ground without it
        if "parts" in r:                             # several models with their own pictures, in one or more sizes
            k = int(self.rng.integers(len(r["models"])))
            stem, lift = r["models"][k], (r.get("y") or [0.0] * len(r["models"]))[k]
            for n, (suffix, png) in enumerate(r["parts"]):
                tail = self.ref(stem + r["shape"]) if r.get("shape") and n == 0 else "null"
                self.out.append(f"[{x:.6f} {y + lift:.6f} {z:.6f}] {half_turn(ang):.6f} {self.ref(stem + suffix)} {self.ref(png)} {tail}")
            return
        png, shp = tex or r["texture"], r.get("shape")
        own, jm, solid = (d.get(role) for d in (self.t.art.skins, self.t.art.models, self.t.art.shapes))
        if own and not png.startswith("@"):
            png = self.t.art.ref(self.skin(role, own, x, z))
        png = self.ref(png)
        tail = self.t.art.ref(solid) if solid else self.ref(shp) if shp and not jm else "null"
        model = self.t.art.ref(jm) if jm else self.ref(r["model"])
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
def stadium(t):
    """Whether the pack's stadium stands round the track. `stadium: false` leaves it out."""
    v = t.dress.get("stadium", True)
    if not isinstance(v, bool):
        raise SpecError("dress: stadium is true or false")
    if not v and "field" not in t.pack:
        raise SpecError(f"pack {t.pack_name} names no field, the ground to lay where its stadium stood; see references/packs.md")
    return v


def field(t):
    """The ground round a supercross floor with no stadium on it: grass out to every edge, the dirt fraying into it."""
    P, rng, out = t.pack, np.random.default_rng(t.seed + 17), []
    x0, z0, x1, z1 = P["floor"]
    any_way = lambda: rng.uniform(-math.pi, math.pi)
    for x in np.arange(0, t.world + 15, 30.0):
        for z in np.arange(0, t.world + 15, 30.0):
            if not (x0 + 20 < x < x1 - 20 and z0 + 20 < z < z1 - 20):
                out.append(decal(x + rng.uniform(-6, 6), z + rng.uniform(-6, 6), any_way(), rng.uniform(56, 76),
                                 f"@{P['track']}/{P['field']}"))
    for a, b, ox, oz in (((x0, z0), (x1, z0), 0, -1), ((x1, z0), (x1, z1), 1, 0), ((x1, z1), (x0, z1), 0, 1), ((x0, z1), (x0, z0), -1, 0)):
        L, p1 = math.dist(a, b), rng.uniform(0, 2 * math.pi)
        for s in np.arange(0, L, 11.0):              # the edge wanders in and out
            q, size = 5 + 6 * math.sin(s / 24 + p1) + rng.uniform(-6, 6), rng.uniform(34, 64)
            out.append(decal(a[0] + (b[0] - a[0]) * s / L + ox * q, a[1] + (b[1] - a[1]) * s / L + oz * q, any_way(), size,
                             f"@{t.name}/field-edge.png"))
    return out


def field_edge(t):
    """The floor's dirt as a patch with a ragged outline, to lay along its edge: the pack's own picture is a round disc."""
    with Image.open(t.borrowed(t.pack["decals"]["floor"])) as im:
        a = np.array(im.convert("RGBA").resize((1024, 1024), Image.LANCZOS))
    n = a.shape[0]
    full = np.array([(a[k:n - k, k:n - k, 3] > 250).all() for k in range(n // 2)])
    k = min(int(full.argmax()) + 2, n // 2 - 8)      # the largest square of it that is dirt all through, mirrored on
    a = np.pad(a[k:n - k, k:n - k], ((k, k), (k, k), (0, 0)), "symmetric")
    y, x = np.mgrid[:n, :n] / (n - 1) - .5
    rough = sum(w * noise(t.seed + 80 + k, n, c) for k, (c, w) in enumerate(((5, 1.0), (11, .6), (24, .4), (60, .25))))
    r = np.hypot(x, y)
    a[..., 3] = (255 * smooth(((.31 - r) / .1 + 1.5 * rough) / .5 + .5) * smooth((.49 - r) / .05)).astype(np.uint8)
    return Image.fromarray(a)


def bare_field(t, tiles):
    """One pixel's worth of that grass, for the ground under its paint, and the surfaces with it as the usual one."""
    with Image.open(t.borrowed(t.pack["field"])) as im:
        a = np.asarray(im.convert("RGBA")).reshape(-1, 4)
    colour = a[a[:, 3] > 250][:, :3].mean(0).round().astype(int).tolist()
    return Image.new("RGB", (16, 16), tuple(colour)), re.sub(r"(?m)^texture @\S+", f"texture @{t.name}/field.png", tiles, count=1)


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
        if not stadium(t) and "hung" in P and re.search(P["hung"], l):
            continue
        if stadium(t) and re.search(P["shell"], l) or (x > P["props_min_x"] and clear and re.search(P["props"], l)):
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
    keep = [l.strip() for l in read(t, "decals").splitlines() if l.strip() and re.search(P["keep_decals"], l)] if stadium(t) else field(t)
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
        clear = t.gap(x, z) > -0.5 if t.curve else dist_to(path, x, z) > t.half - 0.5
        if clear and not in_start(x, z, -1) and S.has(role):
            S.put(x, z, ang, role, tex)
    ads, b = [t.art.ref(f) for f in t.art.skins.get("banner", [])] or P.get("banner_textures") or [None], 0
    every, count = banner_rows(t)
    row = -1
    for leg in t.legs if not t.curve else ():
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
            row += 1
            n = 4 if count is None else count
            if row % every == 0 and n:
                for k in range(n):
                    edge(*leg.at(s0 + k * 13, side * (off + 12)), math.atan2(-leg.uz, leg.ux), "banner", ads[b % len(ads)])
                b += 1
    if t.curve:
        flow_edges(t, edge, ads)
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
            row += 1
            n = n if count is None else min(count, n)
            if row % every or not n:
                continue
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
    for role, n, near, far, clumped, apart in (("tree", 230, 62, 1e9, True, 22), ("tree2", 45, 62, 1e9, True, 30),
                                                ("bush", 40, 45, 400, False, 25), ("grass", 620, 40, 170, False, 9)):
        key = {"tree": "trees", "tree2": "trees2", "bush": "bushes"}.get(role, role)
        if S.has(role):
            scatter(role, int(d.get(key, n)), near, far, clumped, apart)
    plants(t, S, in_start)
    if t.base:
        S.out += clear_of_lap(t, t.base.props)
    for k, q in enumerate(d.get("place") or [], 1):  # the pack's own props, one by one
        q = dict(q)
        if q.get("prop") not in P["statues"] or "xz" not in q or set(q) - {"prop", "xz", "turn", "y"}:
            raise SpecError(f"dress place {k}: needs prop (one of {sorted(P['statues'])}) and xz; turn and y are optional")
        S.put(*map(float, q["xz"]), math.radians(float(q.get("turn", 0))), q["prop"], y=float(q.get("y", 0)))
    return S.out


def clear_of_lap(t, rows, room=14.0):
    """The lines of an older track's props or billboards that stand clear of the new lap and start: `room` ft from the
    lane's edge, or a billboard's own height when that is less, and behind the berm in tight bends."""
    st, out = t.start, []
    for x, z, line in rows:
        m = re.match(r"\[[^\]]+\] (\S+) \S+ @\S+$", line)     # a billboard: height, width over height, picture
        r = min(room, float(m[1])) if m else room
        q, lat = st.local(x, z)
        mid, w = st.mid(np.clip(q, 0, st.length))
        if t.gap(x, z, berm=20.0) > r and not (-30 - r < q < st.length + r and abs(lat - mid) < w + r):
            out.append(line)
    return out


def banner_rows(t):
    """How thickly the track file wants rows of banners: a row at every `every`-th place, `count` banners in
    each (None keeps each place's usual number, 0 leaves banners out)."""
    b = t.dress.get("banners")
    if b is None:
        return 1, None
    if b == "none":
        return 1, 0
    ok = isinstance(b, dict) and not set(b) - {"every", "count"}
    every, count = (b.get("every", 1), b.get("count")) if ok else (0, None)
    if not ok or not isinstance(every, int) or every < 1 or count is not None and (not isinstance(count, int) or count < 0):
        raise SpecError("dress banners takes every (a row at every so many places, 1 or more) and count "
                        "(banners in a row, 0 for none), or none")
    return every, count


def flow_edges(t, edge, ads):
    """A flowing lap's trackside: markers down both sides, bales on the inside of tight bends, banners round
    the outside of the bigger ones and on the long gentle stretches, and bales at the foot of the bigger jumps."""
    c, d = t.curve, t.dress
    e, ins = d.get("edge") or {}, d.get("inside") or {}
    role, every = e.get("prop", "stake"), float(e.get("every", 24))
    irole, ievery = ins.get("prop", "bale"), float(ins.get("every", 12))
    for k in (e, ins):
        if set(k) - {"prop", "every"} or k.get("prop", "stake") not in t.pack["statues"] and k.get("prop") != "none":
            raise SpecError(f"dress edge and inside take prop (none or one of {sorted(t.pack['statues'])}) and every")
    tight = lambda s: abs(c.value(c.K, s)) > 1 / 110
    if role != "none" and every > 0:
        for s in np.arange(0, c.lap, every):
            k, hw, ang = c.value(c.K, s), c.value(c.hw, s), along(*c.dir(s))
            for side in (-1, 1):
                if tight(s) and side * k > 0 and irole != "none":
                    continue                         # the inside of a tight bend gets bales instead
                edge(*c.at(s, side * (hw + (20 if tight(s) else 1))), ang, role)   # outside a tight bend: behind the berm
    if irole != "none" and ievery > 0:
        for s in np.arange(0, c.lap, ievery):
            if tight(s):
                side = 1 if c.value(c.K, s) > 0 else -1
                edge(*c.at(s, side * (c.value(c.hw, s) + 1)), along(*c.dir(s)), irole)
    b, (every, count), row = 0, banner_rows(t), -1
    for s0, s1 in c.bends(c.berm, pad=0):            # banners round the outside of each bend with a real berm
        q = np.linspace(s0, s1, 30)
        if c.value(c.berm, q).max() < 1.5:
            continue
        row += 1
        n = 4 if count is None else count
        if row % every or not n:
            continue
        m = float(q[np.argmax(np.abs(c.value(c.K, q)))])
        side = -1 if c.value(c.K, m) > 0 else 1
        for j in range(n):
            s = m + (j - n / 2) * 14 + 7
            dx, dz = c.dir(s)
            edge(*c.at(s, side * (c.value(c.hw, s) + 34)), math.atan2(side * dz, -side * dx), "banner", ads[b % len(ads)])
        b += 1
    for it in c.items:                               # bales mark the foot of each bigger jump
        if it.name != "whoop" and it.crest()[2] >= 5:
            for side in (-1, 1):
                for s in (it.at + 4, it.at + 12):
                    edge(*c.at(s, side * (c.value(c.hw, s) + 4)), along(*c.dir(s)), "bale")


PLANT = {"prop", "count", "gap", "apart", "clump", "within"}


def plants(t, S, in_start):
    """`dress: plants:` rows, each one kind of prop spread around the track: `gap` is [nearest, farthest] ft
    from the edge of the lane, `apart` the least space between two, `clump` 0 (even) to 1 (in thickets),
    `within` [x, z, radius] keeps them to one area."""
    rng = np.random.default_rng(t.seed + 13)
    pad = t.dress.get("paddock")
    D = getattr(t, "D", None)
    for k, p in enumerate(t.dress.get("plants") or [], 1):
        where = f"dress plants {k}"
        if not isinstance(p, dict) or set(p) - PLANT or p.get("prop") not in t.pack["statues"] or "count" not in p:
            raise SpecError(f"{where}: needs prop (one of {sorted(t.pack['statues'])}) and count; "
                            "gap, apart, clump and within are optional")
        near, far = map(float, p.get("gap", [40, 1e9]))
        apart, clump, count = float(p.get("apart", 12)), float(p.get("clump", 0)), int(p["count"])
        box = p.get("within")
        field = noise(t.seed + 500 + k, 257, max(3, int(t.world / 220)))
        cell, made, grid, tries = max(apart, 1.0), 0, {}, 0
        while made < count and tries < count * 80:
            tries += 1
            if box:
                a, r = rng.uniform(0, 2 * math.pi), box[2] * math.sqrt(rng.uniform())
                x, z = box[0] + r * math.cos(a), box[1] + r * math.sin(a)
            else:
                x, z = rng.uniform(20, t.world - 20, 2)
            if not 20 < x < t.world - 20 or not 20 < z < t.world - 20:
                continue
            if clump and field[int(z / t.world * 256), int(x / t.world * 256)] < rng.uniform(-1, 1) * clump + (clump - 1):
                continue
            g = D[int(z / t.scale), int(x / t.scale)] - t.half if D is not None else 1e6
            if g > 1e5:                              # beyond the measured band: work it out
                g = t.gap(x, z)
            if not near < g < far or in_start(x, z, max(near, 8)):
                continue
            if pad and pad[0] - 45 < x < pad[0] + 215 and pad[1] - 60 < z < pad[1] + 190:
                continue
            if t.art.covers(x, z, 6):
                continue
            i, j = int(x // cell), int(z // cell)
            if any((x - a) ** 2 + (z - b) ** 2 < apart * apart for di in (-1, 0, 1) for dj in (-1, 0, 1)
                   for a, b in grid.get((i + di, j + dj), ())):
                continue
            grid.setdefault((i, j), []).append((x, z))
            made += 1
            S.put(x, z, rng.uniform(-math.pi, math.pi), p["prop"])


def decal_refs(t, kind):
    """The pack's ground pictures of one kind (lane, edge, off): recoloured copies when the pack asks for it."""
    v = t.pack["decals"].get(kind) or []
    v = [v] if isinstance(v, str) else v
    if t.pack["decals"].get("tint"):
        return [f"@{t.name}/art-tint-{kind}-{os.path.basename(f)}" for f in v]
    return [f if f.startswith("@") else f"@{t.pack['track']}/{f}" for f in v]


def write_tints(t, out):
    """Recolour the pack's ground pictures to this track's dirt and grass, keeping their bump and shine maps."""
    if not t.pack["decals"].get("tint"):
        return
    g, rgb = t.ground, lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32)
    dirt = rgb(g.get("dirt", t.pack["dirt_colour"]))
    want = {"lane": dirt, "edge": np.minimum(dirt * 1.12, 255), "off": rgb(g.get("dry_grass", t.pack.get("dry_grass", "#94875a")))}
    for kind, colour in want.items():
        v = t.pack["decals"].get(kind) or []
        for f in [v] if isinstance(v, str) else v:
            with Image.open(t.borrowed(f)) as im:
                a = np.array(im.convert("RGBA"), np.float32)
            on = a[..., 3] > 128
            gain = colour / np.maximum(a[..., :3][on].mean(0), 1)
            a[..., :3] = np.clip(a[..., :3] * gain, 0, 255)
            name = f"art-tint-{kind}-{os.path.basename(f)}"
            Image.fromarray(a.astype(np.uint8)).save(os.path.join(out, name))
            stem, ext = os.path.splitext(f)
            for extra in ("_tnorm", "_tspec", "_norm", "_spec"):
                if os.path.exists(t.borrowed(stem + extra + ext)):
                    shutil.copyfile(t.borrowed(stem + extra + ext), os.path.join(out, os.path.splitext(name)[0] + extra + ext))


def mx_decals(t):
    rng = np.random.default_rng(t.seed)
    lane = [t.art.ref(t.art.dirt)] if t.art.dirt else decal_refs(t, "lane")
    ref = lane[0]
    out = [decal(t.world / 2, t.world / 2, 0.0, t.world, f"@{t.name}/ground.png")]
    if t.base and t.base.decals:                     # the older ground pictures, and the painted lane again on top
        out += [line for _, _, line in t.base.decals] + [decal(t.world / 2, t.world / 2, 0.0, t.world, f"@{t.name}/lane.png")]
    spin = lambda: rng.uniform(-math.pi, math.pi)
    c = t.curve
    if c:                                            # patches off the track, then the edges, then the lane on top
        more = float(t.ground.get("patches", 1))
        off, rim = decal_refs(t, "off"), decal_refs(t, "edge")
        for x in np.arange(13, t.world, 26 / max(more, 0.2) ** 0.5) if off and more > 0 else ():
            for z in np.arange(13, t.world, 26 / max(more, 0.2) ** 0.5):
                x1, z1 = x + rng.uniform(-9, 9), z + rng.uniform(-9, 9)
                if 4 < t.D[min(int(z1 / t.scale), t.n - 1), min(int(x1 / t.scale), t.n - 1)] - t.half < 130:
                    out.append(decal(x1, z1, spin(), 34, off[rng.integers(len(off))]))
        for s in np.arange(0, c.lap, 9.0) if rim else ():
            hw = c.value(c.hw, s)
            for side in (-1, 1):
                out.append(decal(*c.at(s + rng.uniform(-3, 3), side * (hw + rng.uniform(1, 6))), spin(), 22, rim[rng.integers(len(rim))]))
        for s in np.arange(0, c.lap, 6.0):
            hw = c.value(c.hw, s)
            for _ in range(max(2, int(round(3 * hw / 19)))):
                out.append(decal(*c.at(s + rng.uniform(-3, 3), rng.uniform(-1, 1) * (hw - 6)), spin(), 30, lane[rng.integers(len(lane))]))
    else:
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


def ground_image(t, D, size=4096, lane_only=False):
    """Painted aerial for outdoor tracks: grass, worn edges, dirt where you ride. `lane_only` is just its dirt,
    see-through everywhere else."""
    rng = np.random.default_rng(t.seed + 3)
    rgb = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]
    g = t.ground
    green, dry = rgb(g.get("grass", t.pack.get("grass", "#5f6f3a"))), rgb(g.get("dry_grass", t.pack.get("dry_grass", "#94875a")))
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
    if lane_only:
        out = np.dstack([dirt[k] * (1 + .05 * c2) + grain for k in range(3)] + [a * 255])
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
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
    if "lane" in P and getattr(t, "D", None) is not None:   # the riding lane and its edges on their own surfaces
        d = t.D[1::2, 1::2][:n, :n] - t.half
        T[d < 14] = P.get("edge", P["lane"])
        T[d < 2] = P["lane"]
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
        own = P["surfaces"].get("whoops") if leg.surface == "dirt" else None
        for g in {i.group for i in leg.items if own and i.name == "whoop"}:   # whoops among jumps: their own surface
            its = [i for i in leg.items if i.group == g]
            a, b = its[0].at, its[-1].end
            for lo, hi, tile in ((a - 3, a, own[1]), (a, b, own[0]), (b, b + 3, own[2])):
                T[wide & (s >= max(lo, s0)) & (s < min(hi, s1))] = tile
    st = t.start
    q, lat = st.local(TX, TZ)
    T[(q < 1) & (q > -9) & (np.abs(lat) < st.gates * st.pitch / 2 + 2)] = P["gate_pad"]
    return T

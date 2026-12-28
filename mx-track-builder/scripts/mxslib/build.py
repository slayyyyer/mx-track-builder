"""Writes a complete track folder from a track file."""
import glob
import json
import math
import os
import re
import shutil

import numpy as np
from scipy.ndimage import maximum_filter1d
from PIL import Image, ImageDraw

from . import dress, terrain
from .layout import SpecError, Track, game_dir
from .saf import bundled, scenery
from .shapes import profile

MARK = "mxs-tracks.json"                          # marks a track as ours; keep the name, installed tracks carry it


def checkpoints(t):
    """Gates across the track, plus the order for the first lap and every later lap."""
    cps = []

    def add(x, z, dx, dz, size):
        n = math.hypot(dx, dz)
        cps.append((size, x, z, dx / n * size, dz / n * size))
        return len(cps) - 1
    st, size = t.start, t.cfg["gate_size"]
    if st.checkpoints:
        first = [add(*c) for c in st.checkpoints]
    else:
        first = []
        for f in (.42, .8):
            m, w = st.mid(st.length * f)
            first.append(add(*st.world(st.length * f, m), st.ux, st.uz, w + 6))
    link = [add(*c) for c in t.link_checkpoints or []]
    lap, after = [], []
    if t.curve:                                      # a flowing lap: gates square to the line, about every 85 ft
        c, fin = t.curve, t.legs[t.finish_leg].s0 + t.finish_at
        gate = lambda s: add(*c.at(s), *c.dir(s), c.value(c.hw, s) + 8)
        # and closer in tight corners, 1.5 times the radius, so a line drawn through them (as `compare` and
        # `measure` do) keeps to the lap round hairpins instead of cutting across them
        s = np.arange(0, c.lap, 1.0)
        k = maximum_filter1d(np.abs(c.value(c.K, s)), 41, mode="wrap")
        at = np.r_[s, c.lap]
        cum = np.r_[0, np.cumsum(1 / np.clip(1.5 / np.maximum(k, 1e-9), 30, 85))]   # gates so far
        n = lambda q: np.interp(q, at, cum)
        where = lambda a, b, m: np.interp(np.linspace(n(a), n(b), m + 1)[1:], cum, at)
        lap = [gate(q) for q in where(0, fin, max(2, int(round(n(fin) - n(0)))))]
        after = [gate(q) for q in where(fin, c.lap, max(1, int(round(n(c.lap) - n(fin)))))]
        return cps, first + lap, link + after + lap
    for i, leg in enumerate(t.legs):
        tn, prev = t.turns[i], t.legs[i - 1]
        into = lap if i <= t.finish_leg else after
        f = math.radians(tn.facing)
        px, pz = math.cos(f), math.sin(f)
        if i == 0 and t.link:
            into.append(add(tn.cx + tn.r * px, tn.cz + tn.r * pz,
                            leg.a[0] - t.link[-1][0], leg.a[1] - t.link[-1][1], 32))
        else:                                        # at the apex, travel is square to the berm
            s = 1 if prev.ux * leg.uz - prev.uz * leg.ux > 0 else -1
            if tn.sweep >= 179:
                s = 1 if prev.ux * (tn.cz - prev.b[1]) - prev.uz * (tn.cx - prev.b[0]) > 0 else -1
            into.append(add(tn.cx + px * (tn.r + 3), tn.cz + pz * (tn.r + 3), -pz * s, px * s, t.cfg["turn_gate"]))
        rest = []
        if i == t.finish_leg:
            marks = [min(30, t.finish_at * .5), t.finish_at]
            if leg.L - t.finish_at > 260:
                rest = [t.finish_at + (leg.L - t.finish_at) * .6]
        else:
            k = (3 if leg.L > 200 else 2) if t.kind == "sx" else max(1, int(round(leg.L / 170)))
            marks = [leg.L * (j + 0.5) / k for j in range(k)]
        into += [add(*leg.at(m), leg.ux, leg.uz, size) for m in marks]
        after += [add(*leg.at(m), leg.ux, leg.uz, size) for m in rest]
    return cps, first + lap, link + after + lap


def timing(t, cps, first, normal):
    st, P = t.start, t.pack
    rot = math.atan2(-st.ux, -st.uz)
    ref = lambda p: p if p.startswith("@") else f"@{P['track']}/{p}"
    if "gate" in P:
        tex = t.art.ref(t.art.skins["gate"][0]) if "gate" in t.art.skins else ref(P["gate"]["texture"])
        g = f" {ref(P['gate']['model'])} {tex} @startgate.shp"
    else:                                            # the game's own gate
        g = ""
    out = ["startinggate:"]
    for i in range(st.gates):
        x, z = st.world(0, st.gate_lat(i))
        out.append(f"[{x:.6f} 0.000000 {z:.6f}] {rot:.6f}{g}")
    out.append("checkpoints:")
    out += [f"{s:.6f} [{x:.6f} 0.000000 {z:.6f}] [{dx:.6f} 0.000000 {dz:.6f}]" for s, x, z, dx, dz in cps]
    out += ["firstlap:", " ".join(map(str, first)) + " ", "normallap:", " ".join(map(str, normal)) + " "]
    return "\n".join(out) + "\n"


def shading(t, H, out):
    sun, col, amb = dress.sun(dress.lighting(t))
    ndl = terrain.facing(H, t.scale, sun)
    img = [np.clip((amb[k] + col[k] * ndl) * 255, 0, 255) for k in range(3)]
    for name, k in (("shading.ppm", 1.0), ("shadingx2.ppm", 0.5)):
        with open(os.path.join(out, name), "wb") as f:
            f.write(b"P6\n%d %d\n255\n" % (t.n, t.n))
            f.write(np.stack([(c * k).astype(np.uint8) for c in img], -1).tobytes())


def edinfo(t):
    """One editable gradient per straight for the in-game editor."""
    out = []
    for leg in t.legs:
        s = np.arange(0, leg.L, 2.0)
        out.append(f"add_gradient {leg.a[0]:.6f} {leg.a[1]:.6f} {leg.b[0]:.6f} {leg.b[1]:.6f}")
        out += [f"add_point 0 {q:.6f} {v:.6f}" for q, v in zip(s, profile(leg.items, s))]
        out.append(f"add_point 0 {leg.L:.6f} 0.000000")
    return "\n".join(out) + "\n"


def minimap(t, out):
    size = 4096
    k = size / t.world
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    P = lambda x, z: (x * k, z * k)
    path = t.path()
    loop = [P(*p) for p in path] + [P(*path[0]), P(*path[1])]
    w = 19.5 if t.kind == "sx" else 34
    d.line([P(p[0], p[1]) for p in t.start.path], fill=(255, 255, 255, 120), width=int(w * 1.1 * k), joint="curve")
    d.line(loop, fill=(255, 255, 255, 255), width=int(w * 1.22 * k), joint="curve")
    d.line(loop, fill=(30, 30, 30, 230), width=int(w * k), joint="curve")

    def bar(leg, s, half, colour, width):
        d.line([P(*leg.at(s, half)), P(*leg.at(s, -half))], fill=colour, width=int(width * k))
    for leg in t.legs:
        c = (230, 200, 130, 255) if leg.surface == "sand" else (255, 150, 40, 255)
        for it in leg.items:
            bar(leg, it.at + it.length / 2, w * .5, c, w * .13)
    bar(t.legs[t.finish_leg], t.finish_at, w * .75, (255, 40, 40, 255), w * .28)
    im.resize((2048, 2048), Image.LANCZOS).save(os.path.join(out, "map.png"))


def layout_picture(t, H, path):
    """Labelled picture from above, saved beside the track folder."""
    gz, gx = np.gradient(H, t.scale)
    h = np.clip((.6 * gx + .5 * gz + .65) / np.sqrt(gx * gx + gz * gz + 1), 0, 1) * 1.45
    p, st = t.path(), t.start
    pts = np.vstack([p, [[a, b] for a, b, _ in st.path]])
    m = 45 if t.kind == "sx" else 110
    (x0, z0), (x1, z1) = np.maximum(pts.min(0) - m, 0), np.minimum(pts.max(0) + m, t.world)
    i = [int(v / t.scale) for v in (x0, z0, x1, z1)]
    im = Image.fromarray(np.clip(h[i[1]:i[3], i[0]:i[2], None] * np.array([176, 140, 104.]), 0, 255).astype(np.uint8))
    K = 1700 / max(im.size)
    im = im.resize((int(im.width * K), int(im.height * K)), Image.LANCZOS)
    q = lambda x, z: ((x - x0) / t.scale * K, (z - z0) / t.scale * K)
    for a in t.art.paint:
        s = max(2, int(a.size / t.scale * K))
        with Image.open(t.art.path(a.image)) as src:
            pic = src.convert("RGBA").resize((s, s)).rotate(math.degrees(a.angle), expand=True)
        u, v = q(a.x, a.z)
        im.paste(pic, (int(u - pic.width / 2), int(v - pic.height / 2)), pic)
    d = ImageDraw.Draw(im)

    def label(x, z, text):
        b = d.textbbox(q(x, z), text, anchor="mm", font_size=19)
        d.rectangle((b[0] - 6, b[1] - 4, b[2] + 6, b[3] + 4), fill=(20, 20, 20))
        d.text(q(x, z), text, fill="white", anchor="mm", font_size=19)
    d.line([q(*a) for a in p] + [q(*p[0])], fill=(255, 210, 60), width=2)
    qs = np.linspace(0, st.length, 40)
    for side in (-1, 1):                             # edges of the start straight
        d.line([q(*st.world(v, st.mid(v)[0] + side * st.mid(v)[1])) for v in qs], fill=(90, 220, 255), width=3)
    raw = {v: k for k, v in t.raw_to_leg.items()}
    for k, leg in enumerate(t.legs):
        a = min(9, leg.L / 8)
        for f in (.12, .88):
            x, z = leg.at(leg.L * f)
            ux, uz = leg.dir(leg.L * f)
            d.polygon([q(x + ux * a, z + uz * a), q(x - uz * a * .7, z + ux * a * .7),
                       q(x + uz * a * .7, z - ux * a * .7)], fill=(255, 210, 60))
        label(*leg.at(leg.L / 2, 0 if t.kind == "sx" else t.half + 24), f"{raw[k]} {leg.name}"[:30])
    label(*st.world(0, 0), "Gate")
    leg = t.legs[t.finish_leg]
    d.line([q(*leg.at(t.finish_at, t.half)), q(*leg.at(t.finish_at, -t.half))], fill=(255, 40, 40), width=7)
    im.save(path)


COMPANION = re.compile(r"(.+?)(_lod[\d.]+|_t?norm|_t?spec)?(-repeat)?\.(jm|png|ppm|seq|jpg|tga|bmp)(\.info)?$", re.I)


def family(p):
    """Files the game finds beside a model or picture by name: a model's distance versions (_lod), a picture's
    bump and shine maps (_norm, _spec, _tnorm, _tspec) and settings (.info)."""
    m = COMPANION.match(p)
    return m and (m[1].lower(), (m[3] or "").lower(), m[4].lower() == "jm")


def own_assets(t, out):
    """Copy what the track borrows from other tracks into its own folder, flat, as own-<path> (from the pack's
    source) or own-<track>-<path> (from any other), together with its companions, and point the references there.
    That is whatever comes with the plugin, which riders do not have; with `own_assets: true` it is everything, so
    the track needs no other track installed, and with `own_assets: false` only the plugin's own props, which are in no
    track at all."""
    main, idx, used, done = t.pack["track"].lower(), {}, {}, {}

    def index(folder):
        if folder not in idx:
            files, fam = {}, {}
            for root, _, fs in os.walk(folder):
                for f in fs:
                    p = os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/")
                    files[p.lower()] = p
                    fam.setdefault(family(p), []).append(p)
            idx[folder] = files, fam
        return idx[folder]

    def mine(m):
        if m[0] not in done:
            done[m[0]] = place(m)
        return done[m[0]]

    def place(m):
        src = m[1].lower()
        if src == t.name.lower() or not (t.own_assets or bundled(src)) or t.own_assets is False and src != "mx-track-builder":
            return m[0]
        for folder in scenery(src):
            files, fam = index(folder)
            p = files.get(m[2].lower())              # the game ignores capitals; the copies keep the source's
            if p:
                break
        else:
            if src == main and t.own_assets:
                raise SpecError(f"{m[1]} has no {m[2]}")
            return m[0]                              # not there to copy: left as it was, for `check` to report
        name = lambda q: "own-" + ("" if src == main else src + "-") + q.replace("/", "-")
        for q in [p] + (fam.get(family(p), []) if family(p) else []):
            used[name(q)] = os.path.join(folder, q)
        return f"@{t.name}/{name(p)}"
    pat = re.compile(r"@([^/\s\"\]@]+)/([^\s\"\]]+)")
    for f in os.listdir(out):
        p = os.path.join(out, f)
        if not os.path.isfile(p) or f.startswith(("art-", "own-")) or f.endswith((".png", ".ppm", ".jm", ".shp", ".json")) \
                or f in ("tilemap", "terrain.hf"):
            continue
        with open(p, encoding="latin-1") as h:
            text = h.read()
        new = pat.sub(mine, text)
        if new != text:
            with open(p, "w", encoding="latin-1", newline="\n") as h:
                h.write(new)
    for f in os.listdir(out):                         # copies a rebuild no longer uses
        if f.startswith("own-") and f not in used:
            os.remove(os.path.join(out, f))
    for f, p in used.items():
        shutil.copyfile(p, os.path.join(out, f))
    return used


def build(spec, outdir):
    t = Track(spec)
    if not any(scenery(t.pack["track"])):
        raise SpecError(f"this track borrows scenery from {t.pack['track']}, which is not installed in {game_dir()}")
    out = os.path.join(outdir, t.name)
    if os.path.isdir(out) and os.listdir(out) and not os.path.exists(os.path.join(out, MARK)):
        raise SpecError(f"{out} already exists and was not made by this tool; pick another name or folder")
    os.makedirs(out, exist_ok=True)

    def write(name, text):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    write(MARK, json.dumps({"made_by": "mx-track-builder", "type": t.kind, "borrows_from": t.pack["track"],
                            "credit": t.pack["credit"], "source": os.path.basename(t.file),
                            **({"reworked_from": t.base.name} if t.base else {}),
                            **({"real_ground": t.real.survey, "at": t.real.place} if t.real else {})}, indent=1))
    H, D = terrain.build(t)
    t.D = D
    lo, hi = math.floor(H.min()) - 1.0, math.ceil(H.max()) + 1.0
    if t.kind == "sx":
        lo, hi = -3.0 if t.wear else -1.0, hi if t.ground.get("around") else 12.0
    if H.min() <= lo or H.max() >= hi:
        raise SpecError(f"heights {H.min():.1f} to {H.max():.1f} ft do not fit the {lo:g} to {hi:g} ft range")
    Image.fromarray(np.round((H - lo) / (hi - lo) * 65535).astype(np.uint16)).save(os.path.join(out, "terrain.png"))
    write("terrain.hf", f"{t.res} {t.scale:.6f} {lo:.6f} {hi:.6f}\n")
    write("desc", t.title)
    cps, first, normal = checkpoints(t)
    write("timing_gates", timing(t, cps, first, normal))
    sx = t.kind == "sx"
    st = (dress.sx_statues(t) if sx else dress.mx_statues(t)) + t.art.statues()
    dc = (dress.sx_decals(t) if sx else dress.mx_decals(t)) + dress.paint_decals(t)
    t.art.copy(out)
    if not sx:
        dress.write_tints(t, out)
    write("statues", "\n".join(st) + "\n")
    write("decals", "\n".join(dc) + "\n")
    if sx:
        write("edinfo", edinfo(t))
    else:
        dress.ground_image(t, D).save(os.path.join(out, "ground.png"))
        lane = os.path.join(out, "lane.png")
        if t.base and t.base.decals:
            dress.ground_image(t, D, 2048, lane_only=True).save(lane)
        elif os.path.exists(lane):                   # left by a build that kept ground pictures
            os.remove(lane)
        write("billboards", "".join(l + "\n" for l in dress.clear_of_lap(t, t.base.billboards)) if t.base else "")
    dress.tilemap(t).tofile(os.path.join(out, "tilemap"))
    shading(t, H, out)
    minimap(t, out)
    tiles = dress.read(t, "tileinfo")
    for a, b in t.pack.get("tileinfo_fixes", []):
        tiles = re.sub(a, b, tiles)
    if sx and not dress.stadium(t):
        im, tiles = dress.bare_field(t, tiles)
        im.save(os.path.join(out, "field.png"))
        dress.field_edge(t).save(os.path.join(out, "field-edge.png"))
        bumps = t.borrowed(t.pack["decals"]["floor"].replace(".png", "_tnorm.png"))
        if os.path.exists(bumps):
            shutil.copyfile(bumps, os.path.join(out, "field-edge_tnorm.png"))
    else:
        for f in glob.glob(os.path.join(out, "field*.png")):      # left by a build without the stadium
            os.remove(f)
    write("tileinfo", tiles)
    for f in t.pack["copy_files"]:
        shutil.copyfile(t.borrowed(f), os.path.join(out, f))
    if sx and not dress.stadium(t):
        write("billboards", "")                      # the glow of the stadium's lights
    if t.art.lighting:
        write("lighting", t.art.lighting)
    own_assets(t, out)
    pic = os.path.join(outdir, t.name + "_layout.png")
    layout_picture(t, H, pic)
    return t, out, dict(lap=t.lap(), gates=len(normal), statues=len(st), decals=len(dc),
                        low=float(H.min()), high=float(H.max()), picture=pic)

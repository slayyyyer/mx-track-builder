"""Writes a complete track folder from a track file."""
import json
import math
import os
import re
import shutil

import numpy as np
from PIL import Image, ImageDraw

from . import dress, terrain
from .layout import SpecError, Track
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
    tex = t.art.ref(t.art.skins["gate"][0]) if "gate" in t.art.skins else f"@{P['track']}/{P['gate']['texture']}"
    g = f"@{P['track']}/{P['gate']['model']} {tex} @startgate.shp"
    out = ["startinggate:"]
    for i in range(st.gates):
        x, z = st.world(0, st.gate_lat(i))
        out.append(f"[{x:.6f} 0.000000 {z:.6f}] {rot:.6f} {g}")
    out.append("checkpoints:")
    out += [f"{s:.6f} [{x:.6f} 0.000000 {z:.6f}] [{dx:.6f} 0.000000 {dz:.6f}]" for s, x, z, dx, dz in cps]
    out += ["firstlap:", " ".join(map(str, first)) + " ", "normallap:", " ".join(map(str, normal)) + " "]
    return "\n".join(out) + "\n"


def shading(t, H, out):
    light = dict(re.findall(r"^(\w+)\s+\[([^\]]+)\]", dress.lighting(t), re.M))
    v = lambda k: np.array(list(map(float, light[k].split())))
    sun, col, amb = v("sun_vector"), v("sun_color"), v("ambient")
    gz, gx = np.gradient(H, t.scale)
    ndl = np.clip((-gx * sun[0] + sun[1] - gz * sun[2]) / np.sqrt(gx ** 2 + gz ** 2 + 1) / np.linalg.norm(sun), 0, 1)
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


def preview(t, H, path):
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
            d.polygon([q(x + leg.ux * a, z + leg.uz * a), q(x - leg.uz * a * .7, z + leg.ux * a * .7),
                       q(x + leg.uz * a * .7, z - leg.ux * a * .7)], fill=(255, 210, 60))
        label(*leg.at(leg.L / 2, 0 if t.kind == "sx" else t.half + 24), f"{raw[k]} {leg.name}"[:30])
    label(*st.world(0, 0), "Gate")
    leg = t.legs[t.finish_leg]
    d.line([q(*leg.at(t.finish_at, t.half)), q(*leg.at(t.finish_at, -t.half))], fill=(255, 40, 40), width=7)
    im.save(path)


def own_assets(t, out):
    """Copy every file the track borrows from the source track into its own folder, flat, as own-<path>,
    and point the references there, so the track no longer needs the source installed."""
    src, idx = t.pack["track"], {}
    for root, _, fs in os.walk(t.src):
        for f in fs:
            p = os.path.relpath(os.path.join(root, f), t.src).replace(os.sep, "/")
            idx[p.lower()] = p
    used = {}

    def mine(m):
        p = idx.get(m[1].lower())                    # the game ignores capitals; the copies keep the source's
        if p is None:
            raise SpecError(f"{src} has no {m[1]}")
        used["own-" + p.replace("/", "-")] = p
        return f"@{t.name}/own-{p.replace('/', '-')}"
    pat = re.compile("@" + re.escape(src) + r"/([^\s\"\]]+)", re.I)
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
        shutil.copyfile(os.path.join(t.src, p), os.path.join(out, f))
    return used


def build(spec, outdir):
    t = Track(spec)
    if not os.path.isdir(t.src):
        raise SpecError(f"this track borrows scenery from {t.pack['track']}, "
                        f"which is not installed in {os.path.dirname(t.src)}")
    out = os.path.join(outdir, t.name)
    if os.path.isdir(out) and os.listdir(out) and not os.path.exists(os.path.join(out, MARK)):
        raise SpecError(f"{out} already exists and was not made by this tool; pick another name or folder")
    os.makedirs(out, exist_ok=True)

    def write(name, text):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    write(MARK, json.dumps({"made_by": "mx-track-builder", "type": t.kind, "borrows_from": t.pack["track"],
                            "credit": t.pack["credit"], "source": os.path.basename(t.file)}, indent=1))
    H, D = terrain.build(t)
    lo, hi = (-3.0 if t.wear else -1.0, 12.0) if t.kind == "sx" else (math.floor(H.min()) - 1.0, math.ceil(H.max()) + 1.0)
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
    write("statues", "\n".join(st) + "\n")
    write("decals", "\n".join(dc) + "\n")
    if sx:
        write("edinfo", edinfo(t))
    else:
        dress.ground_image(t, D).save(os.path.join(out, "ground.png"))
        write("billboards", "")
    dress.tilemap(t).tofile(os.path.join(out, "tilemap"))
    shading(t, H, out)
    minimap(t, out)
    tiles = dress.read(t, "tileinfo")
    for a, b in t.pack.get("tileinfo_fixes", []):
        tiles = re.sub(a, b, tiles)
    write("tileinfo", tiles)
    for f in t.pack["copy_files"]:
        with open(os.path.join(t.src, f), "rb") as a, open(os.path.join(out, f), "wb") as b:
            b.write(a.read())
    if t.art.lighting:
        write("lighting", t.art.lighting)
    if t.own_assets:
        own_assets(t, out)
    pic = os.path.join(outdir, t.name + "_layout.png")
    preview(t, H, pic)
    return t, out, dict(lap=t.lap(), gates=len(normal), statues=len(st), decals=len(dc),
                        low=float(H.min()), high=float(H.max()), picture=pic)

"""The track's own pictures, models, sky and light: skins for borrowed props, ground paint, new props."""
import math
import os
import re

from PIL import Image

from .shapes import SpecError, half_turn

SIZES = {2 ** k for k in range(5, 13)}              # the game wants sides of 32, 64 ... 4096 px
KEYS = {"folder", "skins", "paint", "props", "edge", "dirt", "lighting"}


class Paint:
    def __init__(self, image, x, z, ux, uz, size, free):
        self.image, self.x, self.z, self.size, self.free = image, x, z, size, free
        self.angle = math.atan2(-ux, -uz)            # turns the top of the picture to point along (ux, uz)


class Art:
    def __init__(self, t, d):
        self.t, self.skins, self.models, self.paint, self.props, self.edge = t, {}, {}, [], [], []
        self.shapes, self.mixed = {}, set()
        self.dirt = self.lighting = None
        self.files = set()
        if d is None:
            return
        extra = set(d) - KEYS
        if extra or "folder" not in d:
            raise SpecError(f"art takes {', '.join(sorted(KEYS))}, not {sorted(extra)}" if extra else "art needs a folder")
        self.folder = os.path.join(os.path.dirname(t.file), d["folder"])
        for role, v in (d.get("skins") or {}).items():
            gate = role == "gate" and "gate" in t.pack     # the starting gates, a new picture only
            if role not in t.pack["statues"] and not gate:
                raise SpecError(f"art skins: no prop called {role!r}; known: {sorted(t.pack['statues']) + ['gate']}")
            if gate and isinstance(v, dict):
                raise SpecError("art skin gate takes a picture, not a model")
            if isinstance(v, dict):                  # a new model as well as a new picture
                v = dict(v)
                if "model" in v or "mix" not in v:
                    self.models[role] = self.model(v.pop("model", None), f"art skin {role}")
                if "shape" in v:                     # what riders hit
                    self.shapes[role] = self.have(v.pop("shape"), ".shp")
                if v.pop("mix", False):
                    self.mixed.add(role)
                files = v.pop("texture", [])
                if v:
                    raise SpecError(f"art skin {role} takes model, shape, texture and mix, not {sorted(v)}")
                v = files
            self.skins[role] = [self.look(f) for f in ([v] if isinstance(v, str) else v)]
            if not self.skins[role]:
                raise SpecError(f"art skin {role} needs a picture")
        if d.get("dirt"):
            self.dirt = self.look(d["dirt"], square=True)
        if d.get("lighting"):
            self.lighting = self._lighting(d["lighting"])
        for k, p in enumerate(d.get("paint") or [], 1):
            self._paint(dict(p), f"art paint {k}")
        for k, p in enumerate(d.get("props") or [], 1):
            self._prop(dict(p), f"art prop {k}")
        for k, p in enumerate(d.get("edge") or [], 1):
            p, where = dict(p), f"art edge {k}"
            e = dict(model=self.model(p.pop("model", None), where), texture=self.look(p.pop("texture", "")),
                     every=float(p.pop("every", 48)), offset=float(p.pop("offset", t.half + 11)), start=float(p.pop("start", 0)))
            if p:
                raise SpecError(f"{where}: does not take {sorted(p)}")
            self.edge.append(e)

    # ---------------------------------------------------------------- files
    def path(self, f):
        return os.path.join(self.folder, f)

    def ref(self, f):
        return f"@{self.t.name}/art-{f}"

    def have(self, f, ends):
        if not isinstance(f, str) or os.path.basename(f) != f or " " in f or not f.lower().endswith(ends):
            raise SpecError(f"art: {f!r} must be the name of a {ends or 'plain'} file in the art folder, without spaces")
        if not os.path.exists(self.path(f)):
            raise SpecError(f"art: {self.path(f)} does not exist")
        self.files.add(f)
        return f

    def look(self, f, square=False):
        self.have(f, ".png")
        with Image.open(self.path(f)) as im:
            # foliage pictures are half as tall again: smaller copies of the picture sit below it
            if im.width not in SIZES or not {im.height, im.height * 2 / 3} & SIZES:
                raise SpecError(f"art: {f} is {im.width} x {im.height}; each side must be 32, 64 ... 2048 or 4096 px")
            if square and im.width != im.height:
                raise SpecError(f"art: {f} must be square to be painted on the ground")
        return f

    def model(self, f, where):
        if f is None:
            raise SpecError(f"{where}: needs model")
        return self.have(f, ".jm")

    def _lighting(self, f):
        """A lighting file in the art folder; `@art/x.png` in it means a picture in that folder."""
        with open(self.path(self.have(f, "")), encoding="latin-1") as h:
            text = h.read()
        self.files.discard(f)
        for p in re.findall(r"@art/(\S+)", text):
            self.look(p)
        for key in ("sun_vector", "sun_color", "ambient"):
            if not re.search(rf"^{key}\s+\[", text, re.M):
                raise SpecError(f"art: {f} needs a {key} line")
        return text.replace("@art/", f"@{self.t.name}/art-")

    def copy(self, out):
        for f in os.listdir(out):
            if f.startswith("art-"):
                os.remove(os.path.join(out, f))
        maps = [s + k + e for s, e in map(os.path.splitext, self.files) if e.lower() == ".png"
                for k in ("_norm", "_spec", "_tnorm", "_tspec")]   # the game finds a picture's bump and shine maps by name
        for f in self.files | {m for m in maps if os.path.exists(self.path(m))}:
            with open(self.path(f), "rb") as a, open(os.path.join(out, "art-" + f), "wb") as b:
                b.write(a.read())

    # ---------------------------------------------------------------- places
    def spot(self, p, where):
        """(x, z, ux, uz, free): on the map by xz and turn, or on the track by straight, at and side."""
        turn = math.radians(p.pop("turn", 0))
        if "xz" in p:                                # turn is clockwise from up on the picture
            x, z = p.pop("xz")
            return x, z, math.sin(turn), -math.cos(turn), True
        if "straight" not in p:
            raise SpecError(f"{where}: needs xz, or straight and at")
        n, s, side = p.pop("straight"), p.pop("at", 0), p.pop("side", 0)
        if n not in self.t.raw_to_leg:
            raise SpecError(f"{where}: straight {n} is inside a hairpin or does not exist")
        leg = self.t.legs[self.t.raw_to_leg[n]]
        c, q = math.cos(turn), math.sin(turn)
        ux, uz = leg.dir(s)
        return *leg.at(s, side), ux * c - uz * q, uz * c + ux * q, False

    def _paint(self, p, where):
        if "image" not in p or "size" not in p:
            raise SpecError(f"{where}: needs image and size")
        image, size = p.pop("image"), float(p.pop("size"))
        x, z, ux, uz, free = self.spot(p, where)
        if p:
            raise SpecError(f"{where}: does not take {sorted(p)}")
        self.paint.append(Paint(self.look(image, square=True), x, z, ux, uz, size, free))

    def _prop(self, p, where):
        """A model standing at one spot, or `count` of them `every` so many feet along a straight."""
        model, tex = self.model(p.pop("model", None), where), self.look(p.pop("texture", ""))
        y, room, count, every = (float(p.pop(k, v)) for k, v in (("y", 0), ("room", 0), ("count", 1), ("every", 0)))
        for k in range(int(count)):
            q = dict(p)
            if count > 1:
                if "straight" not in q or every <= 0:
                    raise SpecError(f"{where}: count needs straight and every")
                q["at"] = q.get("at", 0) + k * every
            x, z, ux, uz, free = self.spot(q, where)
            if q:
                raise SpecError(f"{where}: does not take {sorted(q)}")
            self.props.append((model, tex, x, y, z, math.atan2(ux, uz), room))

    def covers(self, x, z, room):
        """True where a plant or tree would stand on ground paint or against one of the track's own props."""
        return (any(p.free and math.hypot(x - p.x, z - p.z) < p.size / 2 + room for p in self.paint)
                or any(q[6] and math.hypot(x - q[2], z - q[4]) < q[6] + room for q in self.props))

    def statues(self):
        """Lines for the track's own props. They have no collision shape, so a rider passes through them."""
        line = lambda m, tex, x, y, z, a: f"[{x:.6f} {y:.6f} {z:.6f}] {half_turn(a):.6f} {self.ref(m)} {self.ref(tex)} null"
        out = [line(*q[:6]) for q in self.props]
        if self.edge:
            import numpy as np
            from .layout import dist_to
            P, st = self.t.path(1.0), self.t.start
            s = np.r_[0, np.hypot(*np.diff(P, axis=0).T)].cumsum()
            for e in self.edge:
                for at in np.arange(e["start"], s[-1] - e["every"] / 2, e["every"]):
                    i = min(int(np.searchsorted(s, at)), len(P) - 4)
                    (dx, dz), (px, pz) = P[min(i + 3, len(P) - 1)] - P[max(i - 3, 0)], P[i]
                    n = math.hypot(dx, dz)
                    for side in (-1, 1):
                        x, z = px - dz / n * e["offset"] * side, pz + dx / n * e["offset"] * side
                        q, lat = st.local(x, z)
                        m, w = st.mid(np.clip(q, 0, st.length))
                        if dist_to(P, x, z) > e["offset"] - 2 and not (-60 < q < st.length + 8 and abs(lat - m) < w + 3):
                            out.append(line(e["model"], e["texture"], x, 0, z, math.atan2(dx, dz)))
        return out

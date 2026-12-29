"""The models and flat pictures that stand on a track, drawn into a preview: its `statues`, `billboards` and the gates
in `timing_gates`. The viewer's `props.rs` does the same, so change both together. How props lean and which pictures
repeat was measured in photographs of the game, to a fifth of a degree."""
import collections
import math
import os
import re

import numpy as np
from PIL import Image

BIG = 150                                            # feet across: a building you can be inside
SIDE = 2048                                          # the most a picture is drawn with
NEAR = .5
AT_ONCE = 1 << 20                                    # pixels tried at a time
SPOT = r"^[^\S\n]*\[[^\S\n]*(\S+)[^\S\n]+(\S+)[^\S\n]+(\S+?)[^\S\n]*\][^\S\n]+(\S+)[^\S\n]+"
PROP = re.compile(SPOT + r"@(\S+)[^\S\n]+(?:@(\S+)|null)", re.M)
BOARD = re.compile(SPOT + r"(\S+)[^\S\n]+(?:#([0-9a-fA-F]{6})\w*#)?@(\S+)", re.M)
FLAT = (np.float32([[-.5, 0, 0, 0, 1, 0, 0, 1], [.5, 0, 0, 0, 1, 0, 1, 1], [.5, 1, 0, 0, 1, 0, 1, 0], [-.5, 1, 0, 0, 1, 0, 0, 0]]),
        np.array([[0, 1, 2], [0, 2, 3]]))            # a flat square, one foot each way, standing on the ground


def numbers(v):
    try:
        v = [float(n) for n in v]
    except ValueError:
        return None
    return v if all(map(math.isfinite, v)) else None


def model(path):
    """A model's corners (place, which way they face, place in the picture) and triangles, or None if it cannot be read.
    `JM1`, a line about its shine, how many corners and triangles, then those. `JM2` has several of these with names."""
    try:
        with open(path, "rb") as f:
            w = f.read().split()
        parts, each, k = (1, 8, 1) if w[0] == b"JM1" else (int(w[1]), 9, 2) if w[0] == b"JM2" else (0, 0, 0)
        if not parts:
            return None
        V, F, n = [], [], 0
        for _ in range(parts):
            k += 6 if each == 9 else 5
            a, b, k = int(w[k]), int(w[k + 1]), k + 2
            v = np.array(w[k:k + a * each]).astype(np.float32).reshape(a, each)[:, :8]
            k += a * each
            f = np.array(w[k:k + b * 3]).astype(np.int64).reshape(b, 3)
            k += b * 3
            if b and not 0 <= f.min() <= f.max() < a:
                return None
            V.append(v)
            F.append(f + n)
            n += a
        V = np.concatenate(V)
        V[:, 7] = 1 - V[:, 7]                        # counted from the bottom of the picture
        return V, np.concatenate(F)
    except (OSError, ValueError, IndexError):
        return None


def floor(H, scale, x, z):
    """How high the ground is as the game has it: each cell in two triangles, cut corner to corner, every other one the
    other way."""
    n = len(H)
    row, col = (np.clip(np.asarray(q, float) / scale, 0, n - 1.01) for q in (z, x))
    i, j = row.astype(np.int64), col.astype(np.int64)
    v, u = row - i, col - j
    a, b, c, d = H[i, j], H[i, j + 1], H[i + 1, j], H[i + 1, j + 1]
    even = np.where(u >= v, a + (b - a) * u + (d - b) * v, a + (d - c) * u + (c - a) * v)
    odd = np.where(u + v <= 1, a + (b - a) * u + (c - a) * v, d + (c - d) * (1 - u) + (b - d) * (1 - v))
    return np.where((i + j) % 2 == 0, even, odd)


def slope(H, scale, x, z):
    """How much the ground rises to the east and to the south, feet per foot, where the game leans a statue with it."""
    here = floor(H, scale, x, z)
    return floor(H, scale, x + 1, z) - here, floor(H, scale, x, z + 1) - here


def stood(turn, east=0, south=0):
    """Which ways a prop's own right, up and front point, as the columns of a matrix for each: turned, then leaned with
    ground that rises so much. Its right stays over the way it would point on level ground."""
    c, n, o = np.cos(turn), np.sin(turn), np.zeros(len(turn))
    up = np.stack([o - east, o + 1, o - south], 1)
    up /= np.linalg.norm(up, axis=1)[:, None]
    front = np.cross(np.stack([c, o, -n], 1), up)
    front /= np.linalg.norm(front, axis=1)[:, None]
    return np.stack([np.cross(up, front), up, front], 2)


def repeats(name):
    """Whether a picture goes on past its edges, by the name the prop gives it. Else its edge does."""
    return (name or "").rsplit(".", 1)[0].endswith("-repeat")


class Props:
    def __init__(self, scene):
        self.scene, self.models, self.pics, self.sizes, self.lost = scene, {None: [(0, *FLAT)]}, {}, {}, collections.Counter()
        self.shapes = {}
        P = []
        for text in (scene.read("statues"), scene.read("timing_gates").split("checkpoints")[0]):
            for m in PROP.finditer(text):
                v = numbers(m.groups()[:4])
                if v and self.there(m[5], m[6]):
                    P.append((*v, 1, 1, 0xffffff, m[5], self.still(m[6]), repeats(m[6])))
        for m in BOARD.finditer(scene.read("billboards")):
            v = numbers(m.groups()[:5])
            if v and v[3] > 0 and v[4] > 0 and self.there(None, m[7]):
                P.append((*v[:3], 0, v[3] * v[4], v[3], int(m[6] or "ffffff", 16), None, self.still(m[7]), repeats(m[7])))
        self.what = [p[7:] for p in P]
        self.P = np.array([p[:7] for p in P], float).reshape(-1, 7)
        x, z = self.P[:, 0], self.P[:, 2]
        self.P[:, 1] += floor(scene.H, scene.scale, x, z)       # heights are given from the ground, straight up
        self.ways = stood(self.P[:, 3], *slope(scene.H, scene.scale, x, z))

    # ---------------------------------------------------------------- files
    def there(self, name, pic):
        """Whether a prop's model and picture can both be read. Those that cannot are counted, but for the game's own files,
        whose names have no folder: they are locked away inside it."""
        if name not in self.models:
            self.models[name] = self.levels(name)
        bad = name if not self.models[name] else pic if pic and not self.size(self.still(pic)) else None
        if bad and "/" in bad:
            self.lost[bad] += 1
        return not bad

    def levels(self, name):
        """The model, then the simpler ones beside it, `name_lodN.jm`, each from 2 to the N feet away on."""
        p = self.scene.find(name)
        first = p and model(p)
        if not first:
            return None
        out, far = [(0, *first)], re.compile(re.escape(os.path.basename(p)[:-3]) + r"_lod([\d.]+)\.jm$", re.I)
        if not hasattr(self, "listed"):
            self.listed = {}
        folder = os.path.dirname(p)
        if folder not in self.listed:
            self.listed[folder] = [f for f in os.listdir(folder) if "_lod" in f.lower()]
        for f in self.listed[folder]:
            m = far.match(f)
            got = m and numbers([m[1]]) and model(os.path.join(folder, f))
            if got:
                out.append((2 ** float(m[1]), *got))
        return sorted(out, key=lambda q: q[0])

    def still(self, name):
        """The picture that stands for an animated one: its first, or the last of a slow change."""
        kind = (name or "").rsplit(".")[-1].lower()
        if kind not in ("seq", "sec"):
            return name
        if name not in self.shapes:
            p = self.scene.find(name)
            with open(p, encoding="latin-1") if p else open(os.devnull) as f:
                every = re.findall(r"^\s*\w+\s+@(\S+)", f.read(), re.M)
            self.shapes[name] = every[0 if kind == "seq" else -1] if every else name
        return self.shapes[name]

    def size(self, name):
        if name not in self.sizes:
            p, self.sizes[name] = self.scene.find(name), None
            try:
                if p:
                    with Image.open(p) as im:
                        self.sizes[name] = im.size
            except OSError:
                pass
        return self.sizes[name]

    def picture(self, name, n):
        """That picture made 2 ** n times smaller, its colours multiplied by how solid they are."""
        if (name, n) not in self.pics:
            im = self.scene.load(name, "RGBA") if name else Image.new("RGBA", (1, 1), (255,) * 4)
            im = (im or Image.new("RGBA", (1, 1))).convert("RGBa").reduce(2 ** n)
            self.pics[name, n] = np.asarray(im)
        return self.pics[name, n]

    # ---------------------------------------------------------------- drawing
    def gather(self, eye, axes, k, shape, px):
        """The corners of every triangle in view: for each three of across, up, deep, u, v, red, green, blue, and which
        picture it has. `axes` are None from straight above, where across and down are places on the map."""
        s, out, pics = self.scene, [], []
        if not len(self.P):
            return None
        way, sun, shade = s.sun
        way = way / np.linalg.norm(way)
        if axes:
            ahead, right, up = axes
            face = math.atan2(-ahead[0], -ahead[2])
            away = not (0 <= eye[0] <= s.world and 0 <= eye[2] <= s.world)
            sides = k, k / shape
        groups = collections.defaultdict(list)
        for i, w in enumerate(self.what):
            groups[w].append(i)
        for (name, pic, again), rows in groups.items():
            if not axes and name is None:
                continue                             # flat pictures stand on edge from above
            levels, P = self.models[name], self.P[rows]
            V = levels[0][1]
            if not len(V):
                continue
            lo, hi = V[:, :3].min(0), V[:, :3].max(0)
            R = self.ways[rows] if name else stood(np.full(len(P), face))      # billboards stand straight on any ground
            wide, high = P[:, 4], P[:, 5]
            m, reach = (lo + hi) / 2, np.linalg.norm((hi - lo) * np.c_[wide, high, np.ones(len(P))], axis=1) / 2
            mid = P[:, :3] + np.einsum("nij,nj->ni", R, np.c_[m[0] * wide, m[1] * high, np.full(len(P), m[2])])
            big = name and max(hi[0] - lo[0], hi[2] - lo[2]) > BIG
            if axes:
                v = mid - eye
                off, deep = np.linalg.norm(v, axis=1), v @ ahead
                keep = (reach >= .25 * px * off) & (deep > -reach)
                for q, t in zip((right, up), sides):
                    keep &= np.abs(v @ q) - deep * t < reach * math.hypot(1, t)
                if big:                              # from outside, a stadium's roof and walls would hide the track
                    keep &= (not away) & (eye[1] <= P[:, 1] + hi[1])
            else:
                off, keep = np.full(len(P), px * 1024), (reach >= .25 * px) & (not big)
            level = np.searchsorted([q[0] for q in levels], off, "right") - 1
            for j in np.unique(level[keep]):
                on = np.flatnonzero(keep & (level == j))
                V, F = levels[j][1:]
                if not len(F):
                    continue
                Q = R[on]
                x, y, z = V[:, 0] * wide[on, None], V[:, 1] * high[on, None], V[:, 2]
                x, y, z = (P[on, i, None] + x * Q[:, i, 0, None] + y * Q[:, i, 1, None] + z * Q[:, i, 2, None] for i in range(3))
                lit = np.clip(way @ Q @ V[:, 3:6].T, 0, None) / np.maximum(np.linalg.norm(V[:, 3:6], axis=1), 1e-6)
                if axes:
                    x, y, z = x - eye[0], y - eye[1], z - eye[2]
                    x, y, z = (x * q[0] + y * q[1] + z * q[2] for q in (right, up, ahead))
                else:
                    x, y, z = x, -z, eye[1] - y
                T = np.empty((len(on), len(F), 3, 8), np.float32)
                for i, q in enumerate((x, y, z, np.broadcast_to(V[:, 6], x.shape), np.broadcast_to(V[:, 7], x.shape))):
                    T[..., i] = q[:, F]
                tint = P[on, 6].astype(int)
                for i in range(3):
                    T[..., 5 + i] = (shade[i] + sun[i] * lit[:, F]) * ((tint >> 16 - 8 * i & 255) / 255)[:, None, None]
                T = T.reshape(-1, 3, 8)
                if axes and T[..., 2].min() < NEAR:
                    T = clip(T)
                out.append(T)
                pics.append(((pic, again), len(T)))
        return (np.concatenate(out), pics) if out else None

    def draw(self, img, deep, eye, axes=None, fov=None):
        """Draws them into a picture of the ground, H by W by 3, where `deep` says how far ahead of the camera the ground is.
        Without `axes` it is the whole map from straight above, and `eye` only says from how high `deep` counts."""
        from .preview import shared
        H, W = img.shape[:2]
        k = math.tan(math.radians(fov) / 2) if axes else None
        px = 2 * k / W if axes else self.scene.world / W
        got = self.gather(eye, axes, k, W / H, px)
        if not got:
            return img
        T, pics = got
        if axes:                                     # to pixels
            z = 1 / T[..., 2]
            X, Y = T[..., 0] * z / px + W / 2, H / 2 - T[..., 1] * z / px
        else:
            z, X, Y = 1 - T[..., 2] * 1e-4, T[..., 0] / px, -T[..., 1] / px      # nearer is more, as with one over it
        near = 1 / np.maximum(deep, 1e-9) if axes else 1 - deep * 1e-4
        area = (X[:, 1] - X[:, 0]) * (Y[:, 2] - Y[:, 0]) - (X[:, 2] - X[:, 0]) * (Y[:, 1] - Y[:, 0])
        x0, x1 = (np.clip(q, 0, W).astype(np.int64) for q in (np.ceil(X.min(1) - .5), np.floor(X.max(1) - .5) + 1))
        y0, y1 = (np.clip(q, 0, H).astype(np.int64) for q in (np.ceil(Y.min(1) - .5), np.floor(Y.max(1) - .5) + 1))
        keep = (area < -1e-6) & (x1 > x0) & (y1 > y0)     # seen from behind, or between pixels: not drawn
        # how many of its picture's pixels fall on one of ours, and so which copy of it to take
        which = np.repeat(np.arange(len(pics)), [n for _, n in pics])
        size = np.array([self.size(p) or (1, 1) if p else (1, 1) for (p, _), _ in pics])
        u, v = T[..., 3], T[..., 4]
        cover = np.abs((u[:, 1] - u[:, 0]) * (v[:, 2] - v[:, 0]) - (u[:, 2] - u[:, 0]) * (v[:, 1] - v[:, 0])) * size[which].prod(1)
        least = np.ceil(np.log2(np.maximum(size.max(1) / SIDE, 1)))[which]
        level = np.clip(np.floor(np.log2(np.maximum(cover / np.maximum(-area, 1e-6), 1)) / 2 + .25), least, 7).astype(int)
        names = {}
        for i, (p, _) in enumerate(pics):
            names.setdefault(p, []).append(i)
        number, first, flat, dims = np.zeros(len(T), np.int64), 0, [], []
        ident = np.zeros(len(pics), np.int64)
        for q, rows in enumerate(names.values()):
            ident[rows] = q
        code = ident[which] * 8 + level
        for q in np.unique(code[keep]):
            name, again = list(names)[q // 8]
            a = self.picture(name, int(q % 8))
            number[code == q] = len(dims)
            dims.append((first, a.shape[1], a.shape[0], again))
            flat.append(a.reshape(-1, 4))
            first += a.shape[0] * a.shape[1]
        if not dims:
            return img
        flat, dims = np.concatenate(flat), np.array(dims)
        on = np.flatnonzero(keep)
        X, Y, z, area, number = X[on], Y[on], z[on], area[on], number[on]
        x0, x1, y0, y1 = x0[on], x1[on], y0[on], y1[on]
        A = T[on, :, 3:] * (z[..., None] if axes else 1)       # these run evenly over the picture once divided by the distance

        def colours(t, uv):
            """Their pictures' colours at these places, between pixels, and past an edge as each one's name says."""
            first, w, h, again = dims[number[t]].T
            col, row = uv[:, 0] * w - .5, uv[:, 1] * h - .5
            col, row = (np.where(again, q, np.clip(q, 0, np.maximum(m - 1, 0))) for q, m in ((col, w), (row, h)))
            i, j = np.floor(row).astype(np.int64), np.floor(col).astype(np.int64)
            b, a = (row - i).astype(np.float32)[:, None], (col - j).astype(np.float32)[:, None]
            get = lambda i, j: flat.take(first + np.where(again, i % h, np.minimum(i, h - 1)) * w + np.where(again, j % w, np.minimum(j, w - 1)), 0)
            return (get(i, j) * (1 - a) + get(i, j + 1) * a) * (1 - b) + (get(i + 1, j) * (1 - a) + get(i + 1, j + 1) * a) * b

        def band(top, end):
            some = np.flatnonzero((y1 > top) & (y0 < end))
            img_, near_ = img[top:end].reshape(-1, 3).astype(np.float32), near[top:end].ravel().copy()
            soft = []
            t0, w = np.maximum(y0[some], top), x1[some] - x0[some]
            count = w * (np.minimum(y1[some], end) - t0)
            ends = np.cumsum(count)
            a = 0
            while a < len(some):
                b = max(a + 1, int(np.searchsorted(ends, (ends[a - 1] if a else 0) + AT_ONCE, "right")))
                n = count[a:b]
                q = np.repeat(np.arange(a, b), n)
                i = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
                a = b
                t, col, row = some[q], x0[some[q]] + i % w[q], t0[q] + i // w[q]
                px_, py = col + .5, row + .5
                B = []
                for e in range(3):                   # how far inside each side
                    f, g = (e + 1) % 3, (e + 2) % 3
                    ax, ay = X[t, f], Y[t, f]
                    B.append(((X[t, g] - ax) * (py - ay) - (Y[t, g] - ay) * (px_ - ax)) / area[t])
                B = np.stack(B, 1)
                m = np.flatnonzero((B >= 0).all(1))
                t, B, at = t[m], B[m].astype(np.float32), (row[m] - top) * W + col[m]
                d = (B * z[t]).sum(1)
                m = d > near_[at]
                t, B, at, d = t[m], B[m], at[m], d[m]
                if not len(t):
                    continue
                V = np.einsum("ij,ijk->ik", B, A[t])
                if axes:
                    V /= d[:, None]
                c = colours(t, V[:, :2])
                c[:, :3] = np.minimum(c[:, :3] * V[:, 2:], c[:, 3:])
                m = c[:, 3] >= 250
                np.maximum.at(near_, at[m], d[m])
                won = np.flatnonzero(m)[near_[at[m]] == d[m]]
                img_[at[won]] = c[won, :3]
                m = ~m & (c[:, 3] > 2.5)
                soft.append((at[m], d[m], c[m]))
            if soft:                                 # what can be seen through, from the furthest to the nearest
                at, d, c = map(np.concatenate, zip(*soft))
                m = np.flatnonzero(d > near_[at])
                m = m[np.lexsort((d[m], at[m]))]
                at, c = at[m], c[m]
                new = np.r_[True, at[1:] != at[:-1]] if len(at) else np.zeros(0, bool)
                start = np.maximum.accumulate(np.where(new, np.arange(len(at)), 0))
                turn = np.arange(len(at)) - start
                order = np.argsort(turn, kind="stable")
                for m in np.split(order, np.cumsum(np.bincount(turn))[:-1]) if len(at) else ():
                    img_[at[m]] = c[m, :3] + img_[at[m]] * (1 - c[m, 3:] / 255)
            return np.clip(img_, 0, 255).astype(np.uint8).reshape(end - top, W, 3)
        return shared(band, H)


def clip(T):
    """Those triangles cut off just in front of the camera."""
    d = T[..., 2] >= NEAR
    n = d.sum(1)
    out = [T[n == 3]]
    for count in (1, 2):
        S, e = T[n == count], d[n == count]
        if not len(S):
            continue
        lone = np.argmax(e if count == 1 else ~e, 1)     # the corner on its own side, first
        S = np.take_along_axis(S, ((lone[:, None] + np.arange(3)) % 3)[..., None], 1)
        a, b, c = S[:, 0], S[:, 1], S[:, 2]
        cut = lambda p, q: p + (q - p) * ((NEAR - p[:, 2]) / (q[:, 2] - p[:, 2]))[:, None]
        ab, ac = cut(a, b), cut(a, c)
        out += [np.stack([a, ab, ac], 1)] if count == 1 else [np.stack([ab, b, c], 1), np.stack([ab, c, ac], 1)]
    return np.concatenate(out)

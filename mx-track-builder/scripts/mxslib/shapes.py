"""Obstacle cross-sections. Every shape is (height function of distance, length) in feet."""
import math

import numpy as np


def half_turn(a):
    """The same angle between -pi and pi. The game draws a prop the wrong way round beyond that."""
    return a if -math.pi <= a <= math.pi else (a + math.pi) % (2 * math.pi) - math.pi


class SpecError(ValueError):
    pass


def curve(pieces):
    """Height along a run of (length, slope at its end) pieces. The slope starts at zero and blends
    smoothly through every piece, so nothing has a kink in it."""
    parts, s, y, g = [], 0.0, 0.0, 0.0
    for L, e in pieces:
        if L > 1e-9:
            parts.append((s, L, y, g, e))
            s, y = s + L, y + L * (g + e) / 2
        g = e

    def f(q):
        q = np.asarray(q, float)
        out = np.zeros_like(q)
        for s0, L, y0, a, b in parts:
            x = (q - s0) / L
            out = np.where((x > 0) & (x <= 1), y0 + L * (a * x + (b - a) * (x ** 3 - x ** 4 / 2)), out)
        return out
    return f, s


def turnover(a, b):
    """Rise to the peak and fall after it, per foot of rounding, where slope a rolls over into slope -b."""
    lo, hi = 0.0, 1.0
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if 3 * m * m - 2 * m ** 3 < a / (a + b) else (lo, m)
    up = a * lo - (a + b) * (lo ** 3 - lo ** 4 / 2)
    return up, up - (a - b) / 2


def jump(h, up, top, dn, t_up=8.0, t_dn=10.0):
    """Curved base, face, a top that rolls over without a flat spot, landing, curved run-out."""
    a, b = math.tan(math.radians(up)), math.tan(math.radians(dn))
    ru, rd = turnover(a, b)
    k = min(1.0, h / (a * t_up / 2 + ru * top), h / (b * t_dn / 2 + rd * top))   # low jumps: shorten every curve
    t_up, t_dn, top = t_up * k, t_dn * k, top * k
    face = (h - a * t_up / 2 - ru * top) / a
    land = (h - b * t_dn / 2 - rd * top) / b
    return curve([(t_up, a), (face, a), (top, -b), (land, -b), (t_dn, 0)])


def stepdeck(h, up, deck, lip_len, lip_deg, dn, t_up=8.0, t_dn=10.0, knee=7.0, over=5.0):
    """Face that rounds onto a deck, whose last lip_len feet curve up to lip_deg, then a landing."""
    a, b, c = (math.tan(math.radians(v)) for v in (up, dn, lip_deg))
    k = min(1.0, h / (a * (t_up + knee) / 2))
    t_up, knee = t_up * k, knee * k
    face = (h - a * (t_up + knee) / 2) / a
    flat = deck - lip_len - knee / 2
    if flat < 0:
        raise SpecError(f"a {deck:g} ft deck is too short for a {lip_len:g} ft lip")
    edge = h + c * lip_len / 2 + over * (c - b) / 2
    t_dn = min(t_dn, 1.6 * edge / b)
    land = (edge - b * t_dn / 2) / b
    return curve([(t_up, a), (face, a), (knee, 0), (flat, 0), (lip_len, c), (over, -b), (land, -b), (t_dn, 0)])


def bump(h, length, base=0.0):
    def f(s):
        s = np.asarray(s, float)
        out = base + (h - base) * 0.5 * (1 - np.cos(2 * np.pi * s / length))
        return np.where((s <= 0) | (s >= length), 0, out)
    return f, length


def wave(h, front, back, foot=0.0, base=0.0):
    """An uneven whoop: up from `foot` to h over `front` ft, down to `base` over `back` ft. One that starts on the
    floor goes up a nearly straight ramp."""
    if foot:
        def up(s):
            return foot + (h - foot) * 0.5 * (1 - np.cos(np.pi * s / front))
    else:
        m = h / (front * 11 / 15)
        up, _ = curve([(front / 3, m), (front * 7 / 15, m), (front / 5, 0)])

    def f(s):
        s = np.asarray(s, float)
        down = base + (h - base) * 0.5 * (1 + np.cos(np.pi * (s - front) / back))
        return np.where((s <= 0) | (s >= front + back), 0, np.where(s < front, up(s), down))
    return f, front + back


# Field names used in track files -> builder arguments.
JUMP = dict(height="h", up="up", top="top", down="dn", ease_in="t_up", ease_out="t_dn")
DECK = dict(height="h", up="up", deck="deck", lip_length="lip_len", lip="lip_deg", down="dn",
            ease_in="t_up", ease_out="t_dn", knee="knee", over="over")
BUMP = dict(height="h", length="length", base="base")
WAVE = dict(height="h", front="front", back="back", foot="foot", base="base")
TYPES = {"jump": (jump, JUMP), "stepdeck": (stepdeck, DECK), "bump": (bump, BUMP), "wave": (wave, WAVE)}


def J(height, up, top, down, ease_in=8.0, ease_out=10.0):
    return dict(type="jump", height=height, up=up, top=top, down=down, ease_in=ease_in, ease_out=ease_out)


def D(height, up, deck, lip_length, lip, down, ease_in=8.0, ease_out=10.0, knee=7.0, over=5.0):
    return dict(type="stepdeck", height=height, up=up, deck=deck, lip_length=lip_length, lip=lip,
                down=down, ease_in=ease_in, ease_out=ease_out, knee=knee, over=over)


# Fitted to real jumps (118 supercross, 26 outdoor); the supercross fits are within 0.03 ft at the median.
PRESETS = {
    "sx": {
        "single": J(3.7, 23, 12, 19.5, 12, 14),
        "small": J(2.0, 13, 11, 12, 9, 11),
        "table": J(5.6, 24, 14, 19.5, 12.5, 14),
        "onoff": D(4.5, 25, 30.0, 12.0, 9, 24, 12, 14),
        "triple_lip": J(8.3, 37, 6.5, 34, 20, 18),
        "triple_middle": J(5.6, 28, 9, 25, 12, 13),
        "triple_landing": J(7.5, 26, 14, 19, 13, 14),
        "finish_landing": J(9.2, 29, 15, 20, 14, 15),
        "roller": dict(type="bump", height=1.2, length=28.0),
    },
    "mx": {
        "single": J(4.3, 16, 16, 14, 14, 14),
        "small": J(2.6, 11, 16, 10, 12, 14),
        "lip": J(6.5, 23, 10, 20, 20, 16),
        "landing": J(6.5, 19, 16, 14, 14, 20),
        "middle": J(4.5, 19, 14, 16, 14, 14),
        "table": D(6.5, 21, 40.0, 14.0, 3, 15, 18, 18, 12, 12),
        "stepup": D(7.5, 21, 52.0, 10.0, 0, 11, 18, 20, 14, 14),
        "roller": dict(type="bump", height=2.2, length=36.0),
    },
}
WHOOPS = {"sx": dict(height=2.3, spacing=19.0, valley=0.55), "mx": dict(height=2.2, spacing=34.0, valley=0.3)}
# The way into a supercross set, as on the replicas in references/sizes.md: a long low ramp up to half height, a dip
# almost at the floor, then a second whoop at 0.9 of full height, 2 ft further on than the others are apart.
WAY_IN = dict(ramp=15.0, first=0.5, dip=0.2, second=0.9, further=2.0)


def make(params):
    p = dict(params)
    kind = p.pop("type", None)
    if kind not in TYPES:
        raise SpecError(f"unknown shape type {kind!r}; use one of {sorted(TYPES)}")
    fn, names = TYPES[kind]
    bad = set(p) - set(names)
    if bad:
        raise SpecError(f"{kind} does not take {sorted(bad)}; it takes {sorted(names)}")
    return fn(**{names[k]: float(v) for k, v in p.items()})


class Item:
    """One obstacle placed on a straight."""

    def __init__(self, name, at, params, group=None, valley=0.0, side=None):
        self.name, self.at, self.params, self.group, self.valley = name, float(at), params, group, valley
        self.side = side                             # "left" or "right": on that half of the lane only
        self.f, self.length = make(params)

    @property
    def end(self):
        return self.at + self.length

    def crest(self):
        s = np.arange(0, self.length, 0.1)
        h = self.f(s)
        top = np.flatnonzero(h >= h.max() - 0.02)
        return self.at + s[top[0]], self.at + s[top[-1]], float(h.max())


def way_in(at, h, spacing, valley, clear):
    """The first two whoops of a supercross set. The second and all after it stay on the even spacing; the ramp
    starts before `at`, but not before `clear`, where the corner or the jump before it ends."""
    w = WAY_IN
    top = at + spacing / 2
    top = min(top, max(top - w["further"], clear + w["ramp"]))
    ramp, gap = min(w["ramp"], top - clear), at + 1.5 * spacing - top
    first = dict(type="wave", height=w["first"] * h, front=ramp, back=.4 * gap, base=w["dip"])
    second = dict(type="wave", height=w["second"] * h, front=.6 * gap, back=spacing / 2, foot=w["dip"], base=valley)
    group = f"whoops@{at:g}"
    return [Item("whoop", top - ramp, first, group=group), Item("whoop", top + .4 * gap, second, group=group, valley=valley)]


def expand(entries, kind, presets, sides=False):
    """Turn a straight's `features` list into Items. Composite entries: whoops, rhythm, double, triple.
    `sides`: a jump may stand on one half of the lane, as on a `line`."""
    out = []
    for n, e in enumerate(entries or []):
        e = dict(e)
        where = f"feature {n + 1}"
        if "at" not in e:
            raise SpecError(f"{where} needs `at` (feet from the start of the straight)")
        at = float(e.pop("at"))
        if "whoops" in e:
            count = int(e.pop("whoops"))
            d = dict(WHOOPS[kind], **e)
            h, sp, v = float(d.pop("height")), float(d.pop("spacing")), float(d.pop("valley"))
            if d:
                raise SpecError(f"{where}: whoops take height, spacing and valley, not {sorted(d)}")
            if count < 4:
                raise SpecError(f"{where}: use at least 4 whoops")
            hs = [round(.565 * h, 1), round(.826 * h, 1)] + [h] * (count - 3) + [round(.826 * h, 1)]
            its = [Item("whoop", at + i * sp, dict(type="bump", height=x, length=sp, base=v if 0 < i < count - 1 else 0.0),
                        group=f"whoops@{at:g}", valley=v) for i, x in enumerate(hs)]
            if kind == "sx":
                clear = min(at, max([0.0] + [i.end for i in out if i.at < at]))
                its[:2] = way_in(at, h, sp, v, clear)
            out += its
            continue
        if "rhythm" in e:
            names, gap = e.pop("rhythm"), float(e.pop("gap", 3 if kind == "sx" else 10))
            if e:
                raise SpecError(f"{where}: rhythm takes a list of shapes, at and gap, not {sorted(e)}")
            for n2 in names:
                q = dict(n2) if isinstance(n2, dict) else {"shape": n2}
                name = q.pop("shape", None)
                if name not in presets:
                    raise SpecError(f"{where}: unknown shape {name!r} in rhythm; known: {sorted(presets)}")
                it = Item(name, at, dict(presets[name], **q))
                out.append(it)
                at = it.end + gap
            continue
        shape = e.pop("shape", None)
        if shape in ("double", "triple") and kind == "mx":
            gap = float(e.pop("gap", 72 if shape == "double" else 105))
            scale = float(e.pop("height", 6.5)) / 6.5
            parts = ["lip", "landing"] if shape == "double" else ["lip", "middle", "landing"]
            own = {p: e.pop(p) for p in parts if p in e}   # this jump's own changes to one of its parts
            if e:
                raise SpecError(f"{where}: {shape} takes gap, height and changes to its {', '.join(parts)}, not {sorted(e)}")
            items = []
            for p in parts:
                q = dict(presets[p])
                q["height"] = q["height"] * scale
                c = own.get(p) or {}
                if not isinstance(c, dict) or set(c) - (set(q) - {"type"}):
                    raise SpecError(f"{where}: the {shape}'s {p} takes {sorted(set(q) - {'type'})}")
                q.update(c)                          # a height given here is the part's own, not scaled
                items.append(Item(p, 0, q, group=f"{shape}@{at:g}"))
            lip = items[0].crest()[1]               # gap runs from lip edge to landing crest
            items[0].at = at
            items[-1].at = at + lip + gap - items[-1].crest()[0]
            if shape == "triple":
                c = items[1].crest()
                items[1].at = at + lip + gap / 2 - (c[0] + c[1]) / 2
            for a, b in zip(items, items[1:]):
                if b.at < a.at + a.length - 1e-6:
                    raise SpecError(f"{where}: a {gap:g} ft {shape} is too short for {scale * 6.5:g} ft jumps")
            out += items
            continue
        side = e.pop("side", None)
        if side is not None and not sides:
            raise SpecError(f"{where}: `side` works only on a `line`")
        if side not in (None, "left", "right"):
            raise SpecError(f"{where}: `side` is left or right, not {side!r}")
        count, every = int(e.pop("count", 1)), float(e.pop("every", 0))
        if count > 1 and every <= 0:
            raise SpecError(f"{where}: `count` needs `every` (feet between them)")
        if shape is None and "type" in e:
            params, shape = e, e["type"]
        elif shape in presets:
            params = dict(presets[shape], **e)
        else:
            raise SpecError(f"{where}: unknown shape {shape!r}; known: "
                            f"{sorted(presets) + ['whoops'] + (['double', 'triple'] if kind == 'mx' else [])}")
        for i in range(count):
            out.append(Item(shape, at + i * every, params, group=f"{shape}@{at:g}" if count > 1 else None, side=side))
    return sorted(out, key=lambda i: i.at)


def profile(items, s):
    s = np.asarray(s, float)
    h = np.zeros_like(s)
    for it in items:
        h = h + it.f(s - it.at)                      # run-outs that overlap add up to one smooth valley
    groups = {}
    for it in items:
        if it.name == "whoop":
            groups.setdefault(it.group, []).append(it)
    for g in groups.values():                        # whoop valleys sit a little off the floor
        g = [i for i in g if i.valley]               # all but the first dip of a supercross set
        if not g:
            continue
        a, b = g[0].at + 10, g[-1].at + 10
        h = np.maximum(h, g[0].valley * smooth((s - a) / 10) * smooth((b - s) / 10))
    return h


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)

"""Obstacle cross-sections. Every shape is (height function of distance, length) in feet."""
import math

import numpy as np


def jump(h, up, top, dn, t_up=8.0, t_dn=6.0):
    """Curved base, straight face, flat top, straight landing, curved run-out."""
    a, b = math.tan(math.radians(up)), math.tan(math.radians(dn))
    if h < t_up * a / 2 or h < t_dn * b / 2:      # too low for that much curve: shorten it
        t_up, t_dn = min(t_up, 1.6 * h / a), min(t_dn, 1.6 * h / b)
    face = t_up + (h - t_up * a / 2) / a
    land = t_dn + (h - t_dn * b / 2) / b

    def f(s):
        s = np.asarray(s, float)
        d = face + top + land - s
        rise = np.where(s < t_up, a * s * s / (2 * t_up), a * (s - t_up / 2))
        fall = np.where(d < t_dn, b * d * d / (2 * t_dn), b * (d - t_dn / 2))
        out = np.minimum(np.minimum(rise, fall), h)
        return np.where((s <= 0) | (d <= 0), 0, out)
    return f, face + top + land


def stepdeck(h, up, deck, lip_len, lip_deg, dn, t_up=8.0, t_dn=8.0):
    """Face up to a flat deck whose last lip_len feet curve up to lip_deg, then a landing."""
    a, b, c = (math.tan(math.radians(v)) for v in (up, dn, lip_deg))
    face = t_up + (h - t_up * a / 2) / a
    peak = h + c * lip_len / 2
    land = t_dn + (peak - t_dn * b / 2) / b
    edge = face + deck

    def f(s):
        s = np.asarray(s, float)
        d = edge + land - s
        rise = np.where(s < t_up, a * s * s / (2 * t_up), a * (s - t_up / 2))
        q = np.clip(s - (edge - lip_len), 0, None)
        top = np.minimum(rise, h) + c * q * q / (2 * lip_len)
        fall = np.where(d < t_dn, b * d * d / (2 * t_dn), b * (d - t_dn / 2))
        return np.where((s <= 0) | (d <= 0), 0, np.where(s <= edge, top, fall))
    return f, edge + land


def bump(h, length, base=0.0):
    def f(s):
        s = np.asarray(s, float)
        out = base + (h - base) * 0.5 * (1 - np.cos(2 * np.pi * s / length))
        return np.where((s <= 0) | (s >= length), 0, out)
    return f, length


# Field names used in track files -> builder arguments.
JUMP = dict(height="h", up="up", top="top", down="dn", ease_in="t_up", ease_out="t_dn")
DECK = dict(height="h", up="up", deck="deck", lip_length="lip_len", lip="lip_deg", down="dn",
            ease_in="t_up", ease_out="t_dn")
BUMP = dict(height="h", length="length", base="base")
TYPES = {"jump": (jump, JUMP), "stepdeck": (stepdeck, DECK), "bump": (bump, BUMP)}


def J(height, up, top, down, ease_in=8.0, ease_out=6.0):
    return dict(type="jump", height=height, up=up, top=top, down=down, ease_in=ease_in, ease_out=ease_out)


def D(height, up, deck, lip_length, lip, down, ease_in=8.0, ease_out=8.0):
    return dict(type="stepdeck", height=height, up=up, deck=deck, lip_length=lip_length, lip=lip,
                down=down, ease_in=ease_in, ease_out=ease_out)


PRESETS = {
    "sx": {
        "single": J(3.7, 23, 2.5, 19),
        "small": J(2.0, 13, 2.5, 12),
        "table": J(5.8, 25, 6.0, 20),
        "onoff": D(6.5, 25, 28.0, 9.0, 10, 24),
        "triple_lip": J(8.3, 39, 2.0, 35, 14, 9),
        "triple_middle": J(5.6, 28, 3.0, 25),
        "triple_landing": J(7.5, 26, 6.0, 19, 9, 9),
        "finish_landing": J(9.2, 30, 7.0, 20, 10, 10),
        "roller": dict(type="bump", height=1.2, length=28.0),
    },
    "mx": {
        "single": J(4.5, 20, 4.0, 18, 10, 10),
        "small": J(3.0, 15, 4.0, 14, 10, 10),
        "lip": J(7.0, 26, 3.0, 28, 14, 10),
        "landing": J(7.0, 26, 5.0, 17, 10, 14),
        "middle": J(5.0, 22, 4.0, 20, 10, 10),
        "table": J(7.0, 25, 38.0, 17, 14, 14),
        "stepup": D(8.0, 25, 50.0, 8.0, 0, 12, 14, 14),
        "roller": dict(type="bump", height=2.4, length=36.0),
    },
}
WHOOPS = {"sx": dict(height=2.3, spacing=19.0, valley=0.55), "mx": dict(height=2.2, spacing=34.0, valley=0.3)}


class SpecError(ValueError):
    pass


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

    def __init__(self, name, at, params, group=None, valley=0.0):
        self.name, self.at, self.params, self.group, self.valley = name, float(at), params, group, valley
        self.f, self.length = make(params)

    @property
    def end(self):
        return self.at + self.length

    def crest(self):
        s = np.arange(0, self.length, 0.1)
        h = self.f(s)
        top = np.flatnonzero(h >= h.max() - 0.02)
        return self.at + s[top[0]], self.at + s[top[-1]], float(h.max())


def expand(entries, kind, presets):
    """Turn a straight's `features` list into Items. Composite entries: whoops, double, triple."""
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
            for i, x in enumerate(hs):
                base = 0.0 if i in (0, count - 1) else v
                out.append(Item("whoop", at + i * sp, dict(type="bump", height=x, length=sp, base=base),
                                group=f"whoops@{at:g}", valley=v))
            continue
        shape = e.pop("shape", None)
        if shape in ("double", "triple") and kind == "mx":
            gap = float(e.pop("gap", 72 if shape == "double" else 105))
            scale = float(e.pop("height", 7.0)) / 7.0
            if e:
                raise SpecError(f"{where}: {shape} takes gap and height, not {sorted(e)}")
            parts = ["lip", "landing"] if shape == "double" else ["lip", "middle", "landing"]
            items = []
            for p in parts:
                q = dict(presets[p])
                q["height"] = q["height"] * scale
                items.append(Item(p, 0, q, group=f"{shape}@{at:g}"))
            lip = items[0].crest()[1]               # gap runs from lip edge to landing crest
            items[0].at = at
            items[-1].at = at + lip + gap - items[-1].crest()[0]
            if shape == "triple":
                c = items[1].crest()
                items[1].at = at + lip + gap / 2 - (c[0] + c[1]) / 2
            for a, b in zip(items, items[1:]):
                if b.at < a.at + a.length - 1e-6:
                    raise SpecError(f"{where}: a {gap:g} ft {shape} is too short for {scale * 7:g} ft jumps")
            out += items
            continue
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
            out.append(Item(shape, at + i * every, params, group=f"{shape}@{at:g}" if count > 1 else None))
    return sorted(out, key=lambda i: i.at)


def profile(items, s):
    s = np.asarray(s, float)
    h = np.zeros_like(s)
    for it in items:
        h = np.maximum(h, it.f(s - it.at))
    groups = {}
    for it in items:
        if it.name == "whoop":
            groups.setdefault(it.group, []).append(it)
    for g in groups.values():                        # whoop valleys sit a little off the floor
        a, b = g[0].at + 10, g[-1].at + 10
        h = np.maximum(h, g[0].valley * smooth((s - a) / 10) * smooth((b - s) / 10))
    return h


def smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)

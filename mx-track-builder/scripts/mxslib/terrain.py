"""Heights: natural ground (outdoor), graded track bed, obstacles and berms."""
import math

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt, gaussian_filter, gaussian_filter1d, maximum_filter1d

from .shapes import SpecError, profile, smooth

BERM_R = np.array([0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36]) - 0.0
BERM_H = np.array([0, .02, .05, .13, .27, .46, .74, 1, .97, .83, .67, .53, .37, .24, .13, .07, .04, .01, 0])


def window(t, x0, x1, z0, z1):
    """Array slices and coordinates covering a rectangle of the map."""
    f = lambda v: int(np.clip(v / t.scale, 0, t.n - 1))
    i0, i1, j0, j1 = f(z0), min(f(z1) + 2, t.n), f(x0), min(f(x1) + 2, t.n)
    xs = np.arange(t.n) * t.scale
    X, Z = np.meshgrid(xs[j0:j1], xs[i0:i1])
    return (slice(i0, i1), slice(j0, j1)), X, Z


def berm(turn, X, Z, reach):
    d = np.hypot(X - turn.cx, Z - turn.cz)
    ang = np.degrees(np.arctan2(Z - turn.cz, X - turn.cx))
    off = np.abs((ang - turn.facing + 180) % 360 - 180)
    if turn.sweep > 185:                             # hold full height round a long bend
        half = turn.sweep / 2 + 5
        w = np.where(off < half, np.cos(np.radians(90 * np.clip((off - half + 60) / 60, 0, 1))) ** 2, 0)
    else:
        half, p = (turn.sweep / 2 + 5, 2) if turn.hairpin else (turn.sweep / 2 + 12, 1.3)
        w = np.where(off < half, np.maximum(np.cos(np.radians(90 * np.minimum(off, half) / half)), 0) ** p, 0)
    return turn.berm * w * np.interp(d - (turn.r + 2), BERM_R * reach, BERM_H, left=0, right=0)


def obstacles(t, berms=True):
    H = np.zeros((t.n, t.n))
    mx = t.kind == "mx"
    if mx:                                           # outdoor jumps are pushed up by a dozer, not cut with a ruler
        skew, sag, spread = (noise(t.seed + 60 + k, t.n, c) for k, c in enumerate((32, 40, 45)))
        flat, foot = t.half + 1, t.half + 1 + t.shoulder
    else:
        flat, foot = t.half, t.edge
    reach = 1.0 if t.kind == "sx" else 1.15
    if t.real:                                       # these are shaped like the real ones, so they stay as they are
        skew = sag = spread = np.zeros((t.n, t.n), np.float32)
    if t.curve:
        return flow_obstacles(t, H, berms, skew, sag, spread, reach)
    for leg in t.legs:
        m = foot + 4 + leg.bleed
        w, X, Z = window(t, min(leg.a[0], leg.b[0]) - m, max(leg.a[0], leg.b[0]) + m,
                         min(leg.a[1], leg.b[1]) - m, max(leg.a[1], leg.b[1]) + m)
        s, l = leg.coords(X, Z)
        a, k = np.abs(l), 1.0
        if mx:
            s, a, k = s + 3.0 * skew[w], a + 2.5 * spread[w], 1 + 0.07 * sag[w]
        near = (a < foot) & (s > -1) & (s < leg.L + 1 + leg.bleed)
        side = 1 - smooth((a[near] - flat) / (foot - flat))
        h = H[w]
        h[near] = np.maximum(h[near], (profile(leg.items, s) * k)[near] * side)
    for tn in t.turns if berms else ():
        m = tn.r + 2 + 36 * reach + 2
        w, X, Z = window(t, tn.cx - m, tn.cx + m, tn.cz - m, tn.cz + m)
        H[w] = np.maximum(H[w], berm(tn, X, Z, reach))
    return H


def flow_patch(t, s0, s1, reach):
    """The map around the lap from s0 to s1 ft: slices, which pixels are within reach of it, and for those,
    feet along the lap and feet to the side (positive toward the side a straight's `side` counts)."""
    c = t.curve
    s = np.linspace(s0, s1, max(2, int(math.ceil((s1 - s0) / 3.0)) + 1))
    x, z = c.at(s)
    w, X, Z = window(t, x.min() - reach, x.max() + reach, z.min() - reach, z.max() + reach)
    D, S = distance_field(t, np.c_[x, z], reach, w)
    near = D < reach
    q, l = c.project(X[near], Z[near], s0 + S[near].astype(float) * (s[1] - s[0]))
    q = s0 + (q - s0 + c.lap / 2) % c.lap - c.lap / 2      # keep q counting on from s0 across the lap's end
    return w, near, q, l


def flow_obstacles(t, H, berms, skew, sag, spread, reach):
    """Jumps and berms of a flowing lap, one stretch at a time so a lane never cuts into the one beside it."""
    c = t.curve
    for g in c.groups():
        s0, s1 = g[0].at - 6, max(i.end for i in g) + 6
        far = float(c.value(c.hw, np.linspace(s0, s1, 25)).max()) + 22
        w, near, q, l = flow_patch(t, s0, s1, far)
        hw = c.value(c.hw, q)
        a = np.abs(l) + 2.5 * spread[w][near]
        side = np.where(a < hw + 1 + t.shoulder, 1 - smooth((a - hw - 1) / t.shoulder), 0)
        if t.real:
            side = side * inner(c, q, l)
        h, s = H[w], q + 3.0 * skew[w][near]
        for half in dict.fromkeys(i.side for i in g):
            up = profile([i for i in g if i.side == half], s) * (1 + 0.07 * sag[w][near]) * side
            h[near] = np.maximum(h[near], up * across(half, l))
    for b0, b1 in c.bends(c.berm) if berms else ():
        w, near, q, l = flow_patch(t, b0, b1, float(c.hw.max()) + 27)
        hw, out = c.value(c.hw, q), -l * np.sign(c.value(c.K, q))   # feet toward the outside of the bend
        h = H[w]
        h[near] = np.maximum(h[near], c.value(c.berm, q) * np.interp(out - (hw - 17.1), BERM_R * reach, BERM_H, left=0, right=0))
    return H


def across(half, l):
    """How much of its height a jump on one half of the lane has, l ft to the right of the middle: none 3.5 ft past the
    middle, so there is a flat way by, and all of it from 3.5 ft on its own side."""
    return 1.0 if half is None else smooth((l * (1 if half == "right" else -1) + 3.5) / 7)


def inner(c, q, l):
    """Shoulders end before the middle of a tight bend, where one spot is beside many places on the lap at once."""
    k = int(80 / c.step)                             # from 40 ft before the bend, so it does not start all at once
    left, right = (maximum_filter1d(np.maximum(v, 0), k, mode="wrap") for v in (c.K, -c.K))
    return 1 - smooth((np.where(l > 0, c.value(left, q), c.value(right, q)) * np.abs(l) - .6) / .3)


def real_jumps(t):
    """The jumps that stand on real ground, to be taken off it: the same shoulders as `flow_obstacles` gives the ones
    that take their place, and one stretch at a time as well, so that two lanes side by side meet without a crease."""
    c, J = t.curve, np.zeros((t.n, t.n))
    for a, g in t.real.jumps(c):
        s0, s1 = a * c.step, (a + len(g) - 1) * c.step
        far = float(c.value(c.hw, np.linspace(s0, s1, 25)).max()) + 22
        w, near, q, l = flow_patch(t, s0 - 6, s1 + 6, far)
        side = (1 - smooth((np.abs(l) - c.value(c.hw, q) - 1) / t.shoulder)) * inner(c, q, l)
        j = J[w]
        j[near] = np.maximum(j[near], np.interp(q, np.linspace(s0, s1, len(g)), g, left=0, right=0) * side)
    return J


def blur(H, sigma_px=1.3):
    """Soften creases over about a foot."""
    r = 4 if sigma_px == 1.3 else max(1, int(round(3 * sigma_px)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_px) ** 2)
    k /= k.sum()
    for ax in (0, 1):
        H = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), ax, H)
    return H


def upsample(a, n):
    return np.array(Image.fromarray(a.astype(np.float32)).resize((n, n), Image.BICUBIC), dtype=float)


def noise(seed, n, cells):
    """Smooth random field, about -1 to 1, with `cells` bumps across the map."""
    rng = np.random.default_rng(seed)
    return upsample(rng.uniform(-1, 1, (cells + 3, cells + 3)), n)


def natural(t):
    g = t.ground
    relief, n = float(g.get("relief", 0 if t.base or t.real else 30)), 513
    f = sum(w * noise(t.seed + k, n, c) for k, (c, w) in enumerate(((3, 1.0), (6, .45), (13, .16), (29, .05))))
    f = (f - f.min()) / (f.max() - f.min()) * relief
    x = np.linspace(0, t.world, n)
    X, Z = np.meshgrid(x, x)
    for k, h in enumerate(g.get("hills") or []):
        if isinstance(h, dict):
            f = f + form(t, h, X, Z, k)
            continue
        hx, hz, hh, width = h
        f = f + hh * np.exp(-((X - hx) ** 2 + (Z - hz) ** 2) / (2 * (width / 4) ** 2))
    if g.get("dunes"):
        f = f + dunes(t, g["dunes"], X, Z)
    under = t.base or t.real
    return upsample(f, t.n) + (under.ground(t) if under else 0)


FORM = {"xz", "path", "height", "width", "flat", "ragged"}


def form(t, h, X, Z, k):
    """A hill, hollow, ridge, gully, mesa or bench: `xz` for a round one, `path` for one that runs along a line.
    `flat` is the share of it that is level on top, so its sides get steeper; `ragged` wobbles its outline, ft."""
    bad = set(h) - FORM
    if bad or "height" not in h or "width" not in h or ("xz" in h) == ("path" in h):
        raise SpecError("a hill written out takes height, width and either xz or path; flat and ragged are optional"
                        + (f", not {sorted(bad)}" if bad else ""))
    pts = np.array([h["xz"]] if "xz" in h else h["path"], float).reshape(-1, 2)
    d = np.hypot(X - pts[0, 0], Z - pts[0, 1])
    for (ax, az), (bx, bz) in zip(pts, pts[1:]):
        L2 = max((bx - ax) ** 2 + (bz - az) ** 2, 1e-9)
        q = np.clip(((X - ax) * (bx - ax) + (Z - az) * (bz - az)) / L2, 0, 1)
        d = np.minimum(d, np.hypot(X - ax - q * (bx - ax), Z - az - q * (bz - az)))
    w, flat = float(h["width"]), float(h.get("flat", 0))
    if w <= 0 or not 0 <= flat < 1:
        raise SpecError("a hill's width must be above 0 and flat from 0 to just under 1")
    d = d + float(h.get("ragged", 0.05 * w)) * noise(t.seed + 300 + k, X.shape[0], max(4, int(t.world / max(w, 60) * 3)))
    r = w / 2
    v = 1 - smooth((d - flat * r) / (r * (1 - flat))) if flat else np.exp(-d ** 2 / (2 * (w / 4) ** 2))
    return float(h["height"]) * v


def dunes(t, d, X, Z):
    """Rows of rounded dunes `every` ft apart, `turn` degrees from running north to south, gentle on one side."""
    bad = set(d) - {"height", "every", "turn"}
    if bad:
        raise SpecError(f"dunes take height, every and turn, not {sorted(bad)}")
    h, every, turn = float(d.get("height", 4)), float(d.get("every", 110)), math.radians(float(d.get("turn", 0)))
    u = X * math.cos(turn) + Z * math.sin(turn)
    n = X.shape[0]
    ph = 2 * np.pi * (u + noise(t.seed + 400, n, max(3, int(t.world / every / 2))) * every * 0.35) / every
    wave = 0.5 + 0.42 * (np.sin(ph) + 0.22 * np.sin(2 * ph + 1))
    return h * wave * (0.6 + 0.4 * noise(t.seed + 401, n, 5))


def sample(H, scale, x, z):
    n = H.shape[0] - 2
    i, j = np.clip(np.asarray(z) / scale, 0, n), np.clip(np.asarray(x) / scale, 0, n)
    a, b = i.astype(int), j.astype(int)
    u, v = i - a, j - b
    return (H[a, b] * (1 - u) * (1 - v) + H[a + 1, b] * u * (1 - v)
            + H[a, b + 1] * (1 - u) * v + H[a + 1, b + 1] * u * v)


def facing(H, scale, sun):
    """How squarely the ground faces the sun at every height: 1 straight on, 0 side on or turned away."""
    gz, gx = np.gradient(H, scale)
    return np.clip((-gx * sun[0] + sun[1] - gz * sun[2]) / np.sqrt(gx ** 2 + gz ** 2 + 1) / np.linalg.norm(sun), 0, 1)


def distance_field(t, pts, reach, area=None):
    """For every pixel near the line: distance to it, and how far along it (point index). With `area`
    (slices from `window`) only that part of the map, which must hold the line and its reach."""
    (i0, j0) = (area[0].start, area[1].start) if area else (0, 0)
    shape = (area[0].stop - i0, area[1].stop - j0) if area else (t.n, t.n)
    D = np.full(shape, 1e6, np.float32)
    S = np.zeros(shape, np.float32)
    for k in range(len(pts) - 1):
        (ax, az), (bx, bz) = pts[k], pts[k + 1]
        L2 = (bx - ax) ** 2 + (bz - az) ** 2
        if L2 < 1e-9:
            continue
        w, X, Z = window(t, min(ax, bx) - reach, max(ax, bx) + reach, min(az, bz) - reach, max(az, bz) + reach)
        w = (slice(w[0].start - i0, w[0].stop - i0), slice(w[1].start - j0, w[1].stop - j0))
        q = np.clip(((X - ax) * (bx - ax) + (Z - az) * (bz - az)) / L2, 0, 1)
        d = np.hypot(X - ax - q * (bx - ax), Z - az - q * (bz - az))
        m = d < D[w]
        D[w][m] = d[m]
        S[w][m] = k + q[m]
    return D, S


def ring_smooth(h, sigma):
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(h, r, "wrap"), k, "valid")


def outdoor_ground(t):
    """Natural hills with the track bed and start straight graded into them."""
    B = natural(t)
    step = 4.0
    p = t.path(1.0)
    p = np.vstack([p, p[:1]])
    s = np.r_[0, np.hypot(*np.diff(p, axis=0).T)].cumsum()
    q = np.linspace(0, s[-1], int(s[-1] / step))     # even spacing, or the bed steps where lines meet arcs
    p = np.c_[np.interp(q, s, p[:, 0]), np.interp(q, s, p[:, 1])]
    c = t.curve
    if t.real:                                       # the ground as it is, with only its jumps taken off
        above = np.interp(q[:-1], c.s, t.real.along(c)[1], period=c.lap)
        bed = ring_smooth(sample(B, t.scale, p[:-1, 0], p[:-1, 1]) - above, 2)
        lift = c.value(c.lift, q) + float(t.ground.get("raise", 0))
    else:
        bed = ring_smooth(sample(B, t.scale, p[:-1, 0], p[:-1, 1]), float(t.ground.get("grade_smoothing", 60)) / step)
    if c:                                            # a line can lift or sink the bed from point to point
        bed = bed + c.value(c.lift, q[:-1])
    bed = np.r_[bed, bed[:1]] + float(t.ground.get("raise", 0))
    D, S = distance_field(t, p, float(c.hw.max()) + 56 if c else 75)
    if c:
        D, bank, S = flow_lane(t, D, S, q[1] - q[0])
    lap_h = np.interp(S, np.arange(len(bed)), bed)
    cam = float(t.ground.get("camber", 0))
    tilt = 0
    if cam and not t.real:                           # keep part of the hillside's slope across the track: off-camber turns
        raw = np.r_[sample(B, t.scale, p[:-1, 0], p[:-1, 1]), 0]
        raw[-1] = raw[0]
        tilt = cam * (B - np.interp(S, np.arange(len(raw)), raw))
    if c:
        tilt = tilt + bank
    st = t.start
    end = st.world(st.length, st.lat[-1])
    # height along the start: an even slope off the gate, then level with the lap where they run together
    lq, ll = st.local(p[:, 0], p[:, 1])
    beside = (lq > 0) & (lq < st.length + 10) & (np.abs(ll - st.mid(lq)[0]) < 140)
    if beside.any():
        o = np.argsort(lq[beside])
        join_q, join_h = lq[beside][o], bed[beside][o]
    else:
        join_q, join_h = np.array([st.length]), bed[[np.hypot(p[:, 0] - end[0], p[:, 1] - end[1]).argmin()]]
    qq = np.arange(0, st.length + 1, 4.0)
    lap_side = np.interp(qq, join_q, join_h)
    h1 = float(np.interp(st.open_from, qq, lap_side))
    gx, gz = zip(*[st.world(v, 0) for v in range(0, 60, 5)])
    lim = 0.05 * st.open_from                        # about 5 percent at most
    h0 = float(np.clip(np.mean(sample(B, t.scale, gx, gz)), h1 - lim, h1 + lim))
    run = np.where(qq < st.open_from, h0 + (h1 - h0) * smooth(qq / st.open_from), lap_side)
    if t.real:                                       # its own real slope, running into the lap at the end
        own = gaussian_filter1d(sample(B, t.scale, *st.world(qq, st.mid(qq)[0])), 20 / 4, mode="nearest")
        meet = bed[np.hypot(p[:, 0] - end[0], p[:, 1] - end[1]).argmin()]
        run = own + (meet - own) * smooth((qq - st.length + 80) / 80)
    m = max(st.half) + 90
    a = st.world(-40, 0)
    w, X, Z = window(t, min(a[0], end[0]) - m, max(a[0], end[0]) + m, min(a[1], end[1]) - m, max(a[1], end[1]) + m)
    q, lat = st.local(X, Z)
    mid, half = st.mid(np.clip(q, 0, st.length))
    away = np.hypot(np.maximum(np.abs(lat - mid) - half - 8, 0),
                    np.maximum(np.maximum(-30 - q, q - st.length), 0))
    ws = 1 - smooth(away / 50)
    G = B.copy()
    G[w] = B[w] * (1 - ws) + np.interp(q, qq, run) * ws
    if cam or c:                                     # the start stays level from side to side
        flat = np.zeros_like(B)
        flat[w] = ws
        tilt = tilt * (1 - flat)
    L = lap_h + tilt
    if t.real:
        lap = np.arange(len(bed))
        own = B - real_jumps(t) + np.interp(S, lap, lift) + tilt
        level = lap_h.copy()                         # where the start runs between two parts of the lap, the nearer one's
        near = D[w] < 1e5                            # height changes all at once halfway: ease over to the start's own there
        cut = np.zeros(near.shape, bool)
        cut[1:] |= (np.abs(np.diff(lap_h[w], axis=0)) > .2) & near[1:] & near[:-1]
        cut[:, 1:] |= (np.abs(np.diff(lap_h[w], axis=1)) > .2) & near[:, 1:] & near[:, :-1]
        if cut.any():
            k = smooth(distance_transform_edt(~cut) * t.scale / 14)
            level[w] = level[w] * k + G[w] * (1 - k)
        L = own * (1 - flat) + level * flat          # level from side to side where the start runs in
    elif c:
        L = extend(t, L, D)
    wl = 1 - smooth((D - (t.edge + 2)) / 42)
    G = G * (1 - wl) + L * wl
    if t.real:                                       # nothing was cut into it, so there is no crease to round
        return G, D
    soft = smooth((D - (t.edge + 2)) / 25)           # rounds the crease on the inside of tight corners
    return G * (1 - soft) + blur(G, 4 / t.scale) * soft, D


def flow_lane(t, D, S, dq):
    """For a line: distance to the lane as if it were the standard width (so edges, grass and props follow
    a lane that widens and narrows), and the lean of banked bends. S is in steps of dq ft."""
    c = t.curve
    De, tilt, S2 = np.full(D.shape, 1e6), np.zeros(D.shape), S.astype(float)
    for r in range(0, t.n, 512):                     # in blocks, to keep memory down
        d, sq = D[r:r + 512], S[r:r + 512]
        m = d < 1e5
        if not m.any():
            continue
        i, j = np.nonzero(m)
        q, l = c.project(j * t.scale, (i + r) * t.scale, sq[m].astype(float) * dq)
        hw = c.value(c.hw, q)
        De[r:r + 512][m] = d[m] - hw + t.half
        tilt[r:r + 512][m] = -np.tan(c.value(c.bank, q)) * np.clip(l, -(hw + 4), hw + 4)
        S2[r:r + 512][m] = q / dq
    return De, tilt, S2


def extend(t, L, D):
    """Lane heights carried smoothly out from the lane, so two lanes that pass close at different heights
    meet in a slope instead of a step."""
    from scipy import ndimage
    k = 4
    hold = D < t.half + 4
    a = ndimage.gaussian_filter(np.where(hold, L, 0)[::k, ::k].astype(np.float32), 12 / (t.scale * k))
    b = ndimage.gaussian_filter(hold[::k, ::k].astype(np.float32), 12 / (t.scale * k))
    E = upsample(a / np.maximum(b, 1e-3), t.n)
    weight = upsample(smooth(b / 0.05), t.n) * smooth((D - t.half - 4) / 6)
    return L + (E - L) * weight


def wear(t):
    """Braking bumps before corners, acceleration chop after them and ruts through them, laid along the
    racing line and kept off jumps and whoops. Bumps follow wear measured on hand-made tracks: about 7 ft
    long and 0.3 to 0.7 ft tall at uneven spacing. Ruts are 2 or 3 per corner, U-shaped, about 5 ft wide and
    0.35 to 0.9 ft deep (a rider smoothed deeper ones back to this), opening as a wide shallow funnel. Strengths come from the track file's `wear` (1 is normal).
    `soft_inside` (0 to 1) eases each rut's wall on the corner's inside out over up to twice the width and takes the raised
    lip off that side, at the same depth: a rider found that edge caught the bike. At 0 the ruts are exactly as before."""
    from scipy import ndimage
    bumps, ruts = float(t.wear.get("bumps", 1)), float(t.wear.get("ruts", 1))
    soft = float(t.wear.get("soft_inside", 0))
    rng = np.random.default_rng(t.seed + 90)
    p = t.path(1.0)
    n = len(p)
    T = (np.roll(p, -1, 0) - np.roll(p, 1, 0)) / 2
    T /= np.hypot(*T.T)[:, None]
    N = np.c_[-T[:, 1], T[:, 0]]
    k = np.hanning(15)
    k /= k.sum()
    K = np.c_[*(np.convolve(np.pad(c, 7, "wrap"), k, "valid") for c in ((np.roll(T, -1, 0) - np.roll(T, 1, 0)) / 2).T)]
    corner = np.hypot(*K.T) > (1 / 130 if t.curve else 1 / 300)   # a flowing lap bends almost everywhere
    if not corner.any():
        return np.zeros((t.n, t.n))
    i = np.arange(n)
    starts = np.flatnonzero(corner & ~np.roll(corner, 1))
    ends = np.flatnonzero(corner & ~np.roll(corner, -1))
    if not len(starts):                              # one corner all the way round
        starts, ends = np.array([0]), np.array([n - 1])
    nxt = starts[np.searchsorted(starts, i) % len(starts)]
    before = (nxt - i) % n                           # to the next corner, ft
    prev_end = ends[np.searchsorted(ends, i, "right") - 1]
    after = (i - prev_end) % n                       # since the last one
    walk = lambda scale, size: np.interp(i / scale, np.arange(n // scale + 3), rng.normal(0, size, int(n // scale) + 3))
    W = np.zeros((t.n, t.n))
    hw = t.half_along(n, 1.0)                        # half width at each foot of the line
    half = float(hw.max()) if t.curve else t.half

    def blob(x, z, ax, az, h, la, lc):
        """A rounded bump: la ft along (ax, az), lc ft across."""
        r = 3 * max(la, lc)
        w, X, Z = window(t, x - r, x + r, z - r, z + r)
        a = (X - x) * ax + (Z - z) * az
        c = -(X - x) * az + (Z - z) * ax
        W[w] += h * np.exp(-0.5 * ((a / la) ** 2 + (c / lc) ** 2))

    # bumps, one by one at uneven spacing: braking bumps over the last 70 ft into a corner and its first
    # 15 ft, chop over the first 45 ft out of it
    zones = [(np.flatnonzero((~corner & (before < 70)) | (corner & ((i - nxt) % n < 15))), 0.45, 2.0, (2.0, 4.5), 9.0, lambda j: np.clip(1.15 - before[j] / 80, 0.35, 1)),
             (np.flatnonzero((~corner & (after < 45)) | (corner & ((ends[np.searchsorted(ends, i) % len(ends)] - i) % n < 8))), 0.25, 1.3, (1.4, 3.0), 6.0,
              lambda j: np.clip(1 - after[j] / 55, 0.3, 1))]
    for idx, height, along, across, gap, ramp in zones:
        if not len(idx) or bumps == 0:
            continue
        count = int(len(idx) * 2 * (float(hw[idx].mean()) if t.curve else half) * 0.8 / (gap * 7.0))
        js = rng.choice(idx, count)
        lats = rng.uniform(-0.8, 0.8, count) * (hw[js] if t.curve else half)
        placed = []
        for j, l in zip(js, lats):
            if any(min((j - q) % n, (q - j) % n) < gap * 0.45 and abs(l - m) < 3.5 for q, m in placed[-60:]):
                continue
            placed.append((j, l))
            ang = rng.normal(0, 0.25)                # not quite square to the line
            ax, az = T[j, 0] * np.cos(ang) - N[j, 0] * np.sin(ang), T[j, 1] * np.cos(ang) - N[j, 1] * np.sin(ang)
            h = bumps * height * rng.lognormal(0, 0.35) * ramp(j)
            blob(p[j, 0] + l * N[j, 0], p[j, 1] + l * N[j, 1], ax, az, h,
                 along * rng.uniform(0.8, 1.25), rng.uniform(*across))
    W -= ndimage.gaussian_filter(W, 5 / t.scale)     # the dirt between them is dug out, not piled up

    # ruts: each corner gets its own 2 to 4 lines, wandering and changing depth, running on past both ends
    D, S = distance_field(t, p[::2], half + 4)
    on = D < half + 3
    j = np.clip(np.round(S[on] * 2).astype(int), 0, n - 1)
    X, Z = np.nonzero(on)[1] * t.scale, np.nonzero(on)[0] * t.scale
    dx, dz = X - p[j, 0], Z - p[j, 1]
    lat = dx * N[j, 0] + dz * N[j, 1]
    R = np.zeros(len(j))
    for a in starts:
        b = ends[np.searchsorted(ends, a) % len(ends)]   # this corner's own end
        span = (b - a) % n
        mid = (a + span // 2) % n
        inward = 1.0 if K[mid] @ N[mid] > 0 else -1.0
        lines = rng.choice([2, 3, 3])
        u = np.sort(rng.uniform(-0.55, 0.6, lines)) * (hw[mid] if t.curve else half)
        for m in range(1, lines):                    # at least 6 ft apart
            u[m] = max(u[m], u[m - 1] + 6.5)
        for m in range(lines):
            rel = (j - a + 40) % n                   # measured from 40 ft before the corner
            s0, s1 = rng.uniform(0, 15), span + 45 + rng.uniform(0, 30)
            inside = (rel > s0) & (rel < s1)
            fade = smooth((rel - s0) / 20) * smooth((s1 - rel) / 18)
            drift = walk(45, 0.9)[j] + walk(13, 0.15)[j]
            depth = ruts * 0.6 * np.clip(1 + walk(18, 0.22)[j], 0.6, 1.5) * rng.uniform(0.85, 1.15)
            # a wide shallow funnel where it starts, narrowing to a U about 5 ft across
            width = rng.uniform(4.6, 5.6) * np.clip(1 + walk(22, 0.08)[j], 0.85, 1.15) * (1 + 0.7 * (1 - fade))
            e = (lat * inward - (u[m] + drift)) / (width / 2)        # across the rut, + toward the corner's inside
            d = np.abs(e) / np.where(e > 0, 1 + soft, 1)            # soft_inside eases that wall out wider
            lip = 0.22 * np.sin(np.pi * (d - 1) / 0.7) ** 2 * np.where(e > 0, 1 - soft, 1)   # and lowers that lip
            groove = np.where(d < 1, -np.clip(1 - d ** 2, 0, 1) ** 1.5 / (1 + 0.3 * (1 - fade)),
                              np.where(d < 1.7, lip, 0))
            g = groove * depth * fade                # where ruts cross, the deeper one wins; the lips stay
            R = np.where(inside, np.minimum(R, np.minimum(g, 0)) + np.maximum(g, 0), R)
    if t.curve:
        W[on] += R * smooth((hw[j] + 3 - D[on]) / 4)
        m = D < 1e5
        W[m] *= smooth((hw[np.clip(np.round(S[m] * 2).astype(int), 0, n - 1)] + 4 - D[m]) / 5)
        W[~m] = 0
    else:
        W[on] += R * smooth((half + 3 - D[on]) / 4)
        W *= smooth((half + 4 - np.minimum(D, 99)) / 5)
    J = obstacles(t, berms=False)                    # leave jump faces and whoops smooth
    return W * (1 - smooth(J / 0.4))


def around(t):
    """Hills round a supercross floor with no stadium on it: a closed ring that climbs from 20 ft outside the floor to a
    crest near the edge of the map, `high` ft in some places and `low` in others. It stays lower where there is little
    room, so no side is a wall, and where the light comes from, so no hill puts the lap in the shade."""
    g, n, rng = t.ground["around"], 513, np.random.default_rng(t.seed + 70)
    high = float(g["high"])
    low = float(g.get("low", min(8.0, high)))
    x0, z0, x1, z1 = t.pack["floor"]
    beyond = lambda X, Z: np.hypot(np.maximum(np.maximum(x0 - X, X - x1), 0), np.maximum(np.maximum(z0 - Z, Z - z1), 0)) - 20
    x = np.linspace(0, t.world, n)
    X, Z = np.meshgrid(x, x)
    d = np.maximum(beyond(X, Z), 0)                  # what stands beside the floor keeps those 20 ft
    room = d + soft_min(np.minimum(X, t.world - X), np.minimum(Z, t.world - Z), 3)
    wide = smooth((room - 60) / 90)
    foot = .12 * (1 + noise(t.seed + 75, n, 8)) * wide       # they do not all start on one line
    u = np.maximum(d / np.maximum(room, 1) - foot, 0) / (1 - foot)
    a = np.arctan2(Z - (z0 + z1) / 2, X - (x0 + x1) / 2) + .16 * noise(t.seed + 71, n, 7)
    waves = lambda ks: sum(rng.uniform(.6, 1) / k ** .4 * np.cos(k * a + rng.uniform(0, 2 * np.pi)) for k in ks)
    tall = waves((1, 2, 3, 5, 7)) + 1.2 * wide       # the tallest stand where there is room for them
    lo, hi = tall[d > 0].min(), tall[d > 0].max()
    tall = smooth((tall - lo) / (hi - lo))
    crest = .9 - .1 * wide + .05 * np.tanh(waves((3, 4, 6)))         # how far out the top is; behind it the ground falls a little
    top = soft_min(low + (high - low) * tall, .43 * room * (1 - foot) * crest)       # about 33 degrees at the steepest
    h = top * (smooth(u / crest) - .7 * np.maximum(u - crest, 0) ** 2 / (1 - crest))
    h = h * (1 + .13 * noise(t.seed + 72, n, 9)) + (1.0 * noise(t.seed + 73, n, 22) + .3 * noise(t.seed + 74, n, 55)) * smooth(h / 12)
    h = gaussian_filter(soft_min(np.maximum(h, 0), .9 * unshaded(t, X, Z)), 2.5, mode="nearest")
    xs = np.arange(t.n) * t.scale
    return np.maximum(upsample(h, t.n), 0) * smooth(beyond(*np.meshgrid(xs, xs)) / 6)


def soft_min(a, b, sharp=6):
    """The lower of the two, going over from one to the other without a crease."""
    a, b = np.maximum(a, 1e-6), np.maximum(b, 1e-6)
    return a / (1 + (a / b) ** sharp) ** (1 / sharp)


def unshaded(t, X, Z):
    """How high the ground can stand at each spot without its shadow reaching the lap or the start."""
    from .dress import lighting, sun
    s = sun(lighting(t))[0]
    far = math.hypot(s[0], s[2])
    if far < 1e-6:
        return np.full(X.shape, 1e6)
    wx, wz = (v if abs(v) > 1e-9 else 1e-9 for v in (-s[0] / far, -s[2] / far))       # where shadows fall
    st = t.start
    pts = np.vstack([t.path(8.0)] + [[st.world(q, m + k * h) for q, m, h in zip(st.q, st.lat, st.half)] for k in (-1, 1)])
    (ax, az), (bx, bz) = pts.min(0) - 18, pts.max(0) + 18
    across, ahead = X * -wz + Z * wx, X * wx + Z * wz
    ends = [x * -wz + z * wx for x in (ax, bx) for z in (az, bz)]
    q = np.clip(across, min(ends), max(ends))
    miss = np.abs(across - q)                        # by how far a shadow from here would pass the lap
    sx, sz = [(v + q * wz) / wx for v in (ax, bx)], [(v - q * wx) / wz for v in (az, bz)]
    into = np.maximum(np.minimum(*sx), np.minimum(*sz))
    out = np.maximum(np.minimum(np.maximum(*sx), np.maximum(*sz)), into)
    return np.maximum(into - ahead, 0) * s[1] / far + .6 * (np.maximum(ahead - out, 0) + miss)


def build(t):
    """Returns heights in feet and, outdoors, each pixel's distance to the racing line."""
    H = obstacles(t)
    W = wear(t) if t.wear else 0
    if t.kind == "sx":
        return blur(H) + W + (around(t) if t.ground.get("around") else 0), None
    G, D = outdoor_ground(t)
    H = blur(H, 1.6)
    rough = (noise(t.seed + 50, t.n, 260) * 0.25 + noise(t.seed + 51, t.n, 700) * 0.1) * float(t.ground.get("rough", 0.3 if t.real else 1))
    roll = noise(t.seed + 55, t.n, 28) * 1.2 + noise(t.seed + 56, t.n, 60) * 0.5   # the lane is never dead flat
    if t.real:
        roll = 0                                     # real ground has its own
    xs = np.arange(t.n) * t.scale
    X, Z = np.meshgrid(xs, xs)
    q, lat = t.start.local(X, Z)
    mid, half = t.start.mid(np.clip(q, 0, t.start.length))
    away = np.hypot(np.maximum(np.abs(lat - mid) - half - 6, 0), np.maximum(np.maximum(-30 - q, q - t.start.length), 0))
    return G + H + W + (rough * smooth((D - t.edge) / 20) + roll) * smooth(away / 20), D

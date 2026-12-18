"""Heights: natural ground (outdoor), graded track bed, obstacles and berms."""
import numpy as np
from PIL import Image

from .shapes import profile, smooth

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


def obstacles(t):
    H = np.zeros((t.n, t.n))
    mx = t.kind == "mx"
    if mx:                                           # outdoor jumps are pushed up by a dozer, not cut with a ruler
        skew, sag, spread = (noise(t.seed + 60 + k, t.n, c) for k, c in enumerate((32, 40, 45)))
        flat, foot = t.half + 1, t.half + 20
    else:
        flat, foot = t.half, t.edge
    reach = 1.0 if t.kind == "sx" else 1.15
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
    for tn in t.turns:
        m = tn.r + 2 + 36 * reach + 2
        w, X, Z = window(t, tn.cx - m, tn.cx + m, tn.cz - m, tn.cz + m)
        H[w] = np.maximum(H[w], berm(tn, X, Z, reach))
    return H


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
    relief, n = float(g.get("relief", 30)), 513
    f = sum(w * noise(t.seed + k, n, c) for k, (c, w) in enumerate(((3, 1.0), (6, .45), (13, .16), (29, .05))))
    f = (f - f.min()) / (f.max() - f.min()) * relief
    x = np.linspace(0, t.world, n)
    X, Z = np.meshgrid(x, x)
    for hx, hz, hh, width in g.get("hills") or []:
        f = f + hh * np.exp(-((X - hx) ** 2 + (Z - hz) ** 2) / (2 * (width / 4) ** 2))
    return upsample(f, t.n)


def sample(H, scale, x, z):
    n = H.shape[0] - 2
    i, j = np.clip(np.asarray(z) / scale, 0, n), np.clip(np.asarray(x) / scale, 0, n)
    a, b = i.astype(int), j.astype(int)
    u, v = i - a, j - b
    return (H[a, b] * (1 - u) * (1 - v) + H[a + 1, b] * u * (1 - v)
            + H[a, b + 1] * (1 - u) * v + H[a + 1, b + 1] * u * v)


def distance_field(t, pts, reach):
    """For every pixel near the line: distance to it, and how far along it (point index)."""
    D = np.full((t.n, t.n), 1e6, np.float32)
    S = np.zeros((t.n, t.n), np.float32)
    for k in range(len(pts) - 1):
        (ax, az), (bx, bz) = pts[k], pts[k + 1]
        L2 = (bx - ax) ** 2 + (bz - az) ** 2
        if L2 < 1e-9:
            continue
        w, X, Z = window(t, min(ax, bx) - reach, max(ax, bx) + reach, min(az, bz) - reach, max(az, bz) + reach)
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
    bed = ring_smooth(sample(B, t.scale, p[:-1, 0], p[:-1, 1]), float(t.ground.get("grade_smoothing", 60)) / step)
    bed = np.r_[bed, bed[:1]]
    D, S = distance_field(t, p, 75)
    lap_h = np.interp(S, np.arange(len(bed)), bed)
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
    wl = 1 - smooth((D - (t.edge + 2)) / 42)
    G = G * (1 - wl) + lap_h * wl
    soft = smooth((D - (t.edge + 2)) / 25)           # rounds the crease on the inside of tight corners
    return G * (1 - soft) + blur(G, 4 / t.scale) * soft, D


def build(t):
    """Returns heights in feet and, outdoors, each pixel's distance to the racing line."""
    H = obstacles(t)
    if t.kind == "sx":
        return blur(H), None
    G, D = outdoor_ground(t)
    H = blur(H, 1.6)
    rough = noise(t.seed + 50, t.n, 260) * 0.25 + noise(t.seed + 51, t.n, 700) * 0.1
    roll = noise(t.seed + 55, t.n, 28) * 1.2 + noise(t.seed + 56, t.n, 60) * 0.5   # the lane is never dead flat
    xs = np.arange(t.n) * t.scale
    X, Z = np.meshgrid(xs, xs)
    q, lat = t.start.local(X, Z)
    mid, half = t.start.mid(np.clip(q, 0, t.start.length))
    away = np.hypot(np.maximum(np.abs(lat - mid) - half - 6, 0), np.maximum(np.maximum(-30 - q, q - t.start.length), 0))
    return G + H + (rough * smooth((D - t.edge) / 20) + roll) * smooth(away / 20), D

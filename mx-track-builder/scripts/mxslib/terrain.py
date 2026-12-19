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


def obstacles(t, berms=True):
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
    for tn in t.turns if berms else ():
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
    cam = float(t.ground.get("camber", 0))
    tilt = 0
    if cam:                                          # keep part of the hillside's slope across the track: off-camber turns
        raw = np.r_[sample(B, t.scale, p[:-1, 0], p[:-1, 1]), 0]
        raw[-1] = raw[0]
        tilt = cam * (B - np.interp(S, np.arange(len(raw)), raw))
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
    if cam:                                          # the start stays level from side to side
        flat = np.zeros_like(B)
        flat[w] = ws
        tilt = tilt * (1 - flat)
    wl = 1 - smooth((D - (t.edge + 2)) / 42)
    G = G * (1 - wl) + (lap_h + tilt) * wl
    soft = smooth((D - (t.edge + 2)) / 25)           # rounds the crease on the inside of tight corners
    return G * (1 - soft) + blur(G, 4 / t.scale) * soft, D


def wear(t):
    """Braking bumps before corners, acceleration chop after them and ruts through them, laid along the
    racing line and kept off jumps and whoops. Bumps follow wear measured on hand-made tracks: about 7 ft
    long and 0.3 to 0.7 ft tall at uneven spacing. Ruts are 2 or 3 per corner, U-shaped, about 5 ft wide and
    0.35 to 0.9 ft deep (a rider smoothed deeper ones back to this), opening as a wide shallow funnel. Strengths come from the track file's `wear` (1 is normal)."""
    from scipy import ndimage
    bumps, ruts = float(t.wear.get("bumps", 1)), float(t.wear.get("ruts", 1))
    rng = np.random.default_rng(t.seed + 90)
    p = t.path(1.0)
    n = len(p)
    T = (np.roll(p, -1, 0) - np.roll(p, 1, 0)) / 2
    T /= np.hypot(*T.T)[:, None]
    N = np.c_[-T[:, 1], T[:, 0]]
    k = np.hanning(15)
    k /= k.sum()
    K = np.c_[*(np.convolve(np.pad(c, 7, "wrap"), k, "valid") for c in ((np.roll(T, -1, 0) - np.roll(T, 1, 0)) / 2).T)]
    corner = np.hypot(*K.T) > 1 / 300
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
    half = t.half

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
        count = int(len(idx) * 2 * half * 0.8 / (gap * 7.0))
        js = rng.choice(idx, count)
        lats = rng.uniform(-0.8, 0.8, count) * half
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
        u = np.sort(rng.uniform(-0.55, 0.6, lines)) * half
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
            d = np.abs(lat * inward - (u[m] + drift)) / (width / 2)
            groove = np.where(d < 1, -np.clip(1 - d ** 2, 0, 1) ** 1.5 / (1 + 0.3 * (1 - fade)),
                              np.where(d < 1.7, 0.22 * np.sin(np.pi * (d - 1) / 0.7) ** 2, 0))
            g = groove * depth * fade                # where ruts cross, the deeper one wins; the lips stay
            R = np.where(inside, np.minimum(R, np.minimum(g, 0)) + np.maximum(g, 0), R)
    W[on] += R * smooth((half + 3 - D[on]) / 4)
    W *= smooth((half + 4 - np.minimum(D, 99)) / 5)
    J = obstacles(t, berms=False)                    # leave jump faces and whoops smooth
    return W * (1 - smooth(J / 0.4))


def build(t):
    """Returns heights in feet and, outdoors, each pixel's distance to the racing line."""
    H = obstacles(t)
    W = wear(t) if t.wear else 0
    if t.kind == "sx":
        return blur(H) + W, None
    G, D = outdoor_ground(t)
    H = blur(H, 1.6)
    rough = noise(t.seed + 50, t.n, 260) * 0.25 + noise(t.seed + 51, t.n, 700) * 0.1
    roll = noise(t.seed + 55, t.n, 28) * 1.2 + noise(t.seed + 56, t.n, 60) * 0.5   # the lane is never dead flat
    xs = np.arange(t.n) * t.scale
    X, Z = np.meshgrid(xs, xs)
    q, lat = t.start.local(X, Z)
    mid, half = t.start.mid(np.clip(q, 0, t.start.length))
    away = np.hypot(np.maximum(np.abs(lat - mid) - half - 6, 0), np.maximum(np.maximum(-30 - q, q - t.start.length), 0))
    return G + H + W + (rough * smooth((D - t.edge) / 20) + roll) * smooth(away / 20), D

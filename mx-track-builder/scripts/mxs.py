"""MX Simulator track tools. Run `python mxs.py` for the list of commands."""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import numpy, PIL, scipy, yaml  # noqa: E401,F401
except ImportError as e:
    sys.exit(f"Missing Python package: {e.name}. Install with: python -m pip install numpy pillow PyYAML scipy")
import numpy as np  # noqa: E402
import yaml  # noqa: E402

from mxslib import game, measure  # noqa: E402
from mxslib.build import build  # noqa: E402
from mxslib.check import check, close_pass, close_text  # noqa: E402
from mxslib.layout import SpecError, Track, game_dir  # noqa: E402
from mxslib.real import CREDIT, SHARP, grab, read_jumps  # noqa: E402


def folder(name):
    if name.lower().endswith((".yaml", ".yml")):     # a track file: its built folder beside it
        return os.path.join(os.path.dirname(os.path.abspath(name)), Track(name).name)
    if not os.path.basename(name) == name:
        return name
    from mxslib.saf import source_dir
    p = source_dir(name)
    if not os.path.isdir(p):
        near = [os.path.basename(q) for _, q in measure.installed(name[:5])][:8]
        raise SpecError(f"no installed track called {name}" + (f"; close names: {', '.join(near)}" if near else ""))
    return p


def outdir(a):
    return os.path.abspath(a.out or os.path.dirname(os.path.abspath(a.track)))


def show_check(a):
    bad, note = check(a.track, outdir(a))
    for b in bad:
        print("PROBLEM", b)
    for n in note:
        print("note   ", n)
    print("check: " + (f"{len(bad)} problem(s) to fix" if bad else "passed"))
    return 1 if bad else 0


def cmd_build(a):
    t, out, r = build(a.track, outdir(a))
    print(f"built {out}\nlap {r['lap']:,.0f} ft, {r['gates']} timing gates, {r['statues']} props, "
          f"{r['decals']} ground decals, heights {r['low']:.1f} to {r['high']:.1f} ft")
    print(f"picture {r['picture']}\nborrows from {t.pack['track']}. {t.pack['credit']}")
    if t.base:
        print(f"on the ground of {t.base.name}, which was only read")
    if t.real:
        print(f"on real ground, survey {t.real.survey}. {CREDIT}")
    return show_check(a)


def cmd_grab(a):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{2,40}", a.name):
        raise SpecError("--name is 2-40 letters, numbers, _ - or .")
    out = os.path.abspath(a.out or ".")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, a.name + "_ground.npz")
    if os.path.exists(path) and not a.again:         # a new square would slide out from under a lap traced on the old one
        raise SpecError(f"{path} is there already; use another --name, or --again to fetch it anew")
    r = grab(a.lat, a.lon, a.size, path)
    print(f"saved {path}\n{a.size:g} ft square, {r['relief']:.0f} ft from its lowest point to its highest; survey {r['survey']}, "
          f"heights {r['fine']:.0f} m apart. {CREDIT}")
    if r["fine"] > SHARP:
        print("note     too far apart for jumps to show: the hills are real, but lay out the jumps yourself")
    print(f"picture {r['picture']}")
    print(f"picture {r['photo']}" if r["photo"] else "note     no aerial photo came back for it")


def cmd_jumps(a):
    t = Track(a.track)
    if not t.real:
        raise SpecError("jumps reads real ground, and this track file has no `real`")
    if t.real.fine > SHARP:
        raise SpecError(f"its heights are {t.real.fine:.0f} m apart, too far for jumps to show; lay them out yourself")
    found, points = read_jumps(t), {}
    for k, f, err in found:
        points.setdefault(k, []).append(f)
        size = ", ".join(f"{n} {v:g}" for n, v in f.items() if n not in ("type", "at"))
        print(f"point {k + 1:3} {t.legs[k].name:22} at {f['at']:6.1f}  {f['type']:9} {size}  (within {err:.1f} ft)")
    print(f"{len(found)} jumps on a {t.lap():,.0f} ft lap")
    if a.into:
        if os.path.exists(a.into) and not os.path.samefile(a.into, a.track):
            raise SpecError(f"{a.into} is there already")
        with open(a.track, encoding="utf-8") as f:
            d = yaml.safe_load(f)
        for k, p in enumerate(d["line"]):
            p.pop("features", None)
            if k in points:
                p["features"] = points[k]
        with open(a.into, "w", encoding="utf-8") as f:
            yaml.safe_dump(d, f, sort_keys=False, default_flow_style=None, width=150, allow_unicode=True)
        print(f"wrote {a.into}")


def cmd_straights(a):
    t = Track(a.track)
    raw = {v: k for k, v in t.raw_to_leg.items()}
    if t.curve:
        c = t.curve
        for i, leg in enumerate(t.legs):
            ang, R = c.corner[i], c.radius[i]
            if abs(ang) < 1 or not np.isfinite(R):
                corner = "no corner"
            else:
                corner = f"corner {abs(ang):.0f} deg {'right' if ang > 0 else 'left'} at {R:.0f} ft radius"
                if c.pts[i].get("radius") is None:
                    corner += ", as wide as the points allow"
                else:                                # the line is eased, so a set radius comes out a little tighter
                    half = R * np.radians(abs(ang)) / 2
                    k = np.abs(c.value(c.K, c.knots[i] + np.arange(-half, half + 1, 1.0))).max()
                    corner += f" ({1 / k:.0f} ft once eased)"
            hw = c.value(c.hw, leg.s0 + np.arange(0, leg.L, 5.0))
            print(f"{i + 1:3} {leg.name}: {corner}, then {leg.L:.0f} ft to the next point's corner; "
                  f"half width {hw.min():.0f} to {hw.max():.0f} ft")
            for it in leg.items:
                lip, _, h = it.crest()
                print(f"        {it.at:6.0f} to {it.end:4.0f} ft  {it.name:15} {h:4.1f} ft tall, crest at {lip:.0f}"
                      + (f", {it.side} half of the lane" if it.side else ""))
        print(f"lap {t.lap():,.0f} ft; finish {t.finish_at:.0f} ft after point {raw[t.finish_leg]}")
        f, per, R = c.shape(), 1000 / c.lap, measure.CHARACTER
        rng = lambda k: f"real tracks {R[k][1]:g} / {R[k][2]:g} / {R[k][3]:g}"
        print(f"{f['hairpins']} hairpins, {f['hairpins'] * per:.1f} per 1,000 ft ({rng('hairpins')}); "
              f"{f['tight']} corners of 90 deg or more, {f['tight'] * per:.1f} per 1,000 ft ({rng('tight')}); "
              f"about {f['straight']:.2f} of the lap dead straight ({rng('straight')}), the longest {f['longest']:.0f} ft")
        near = close_pass(t)
        if near:
            print("PROBLEM " + close_text(near))
        if a.picture:
            c.sketch(t, a.picture)
            print(f"picture {a.picture}")
        return
    for i, leg in enumerate(t.legs):
        tn = t.turns[i]
        print(f"   corner: {tn.sweep:.0f} deg, {tn.r:.0f} ft radius, {tn.berm:.1f} ft berm")
        print(f"{raw[i]:3} {leg.name}: {leg.L:.0f} ft, ({leg.a[0]:.0f}, {leg.a[1]:.0f}) to ({leg.b[0]:.0f}, {leg.b[1]:.0f})")
        for it in leg.items:
            lip, _, h = it.crest()
            print(f"        {it.at:6.0f} to {it.end:4.0f} ft  {it.name:15} {h:4.1f} ft tall, crest at {lip:.0f}")
    print(f"lap {t.lap():,.0f} ft; finish on straight {raw[t.finish_leg]} at {t.finish_at:.0f} ft")


def built(a):
    return os.path.join(outdir(a), Track(a.track).name)


def shown(a):
    """The folder to draw a track from, and what the track is called."""
    if not a.track.lower().endswith((".yaml", ".yml")):
        return folder(a.track), os.path.basename(os.path.normpath(a.track))
    src = built(a)
    if not os.path.isdir(src):                       # built beside its file, and --out is only for the pictures
        src = folder(a.track)
        if not os.path.isdir(src):
            raise SpecError(f"there is no {src} yet; run build first")
    return src, os.path.basename(src)


def cmd_preview(a):
    from mxslib import viewer
    from mxslib.preview import named, preview
    src, name = shown(a)
    out = outdir(a) if a.track.lower().endswith((".yaml", ".yml")) else os.path.abspath(a.out or ".")
    try:
        if a.no_gpu:
            raise viewer.Unavailable("--no-gpu was given")
        shots = named(a.view, out, name, a.low_sun)
        os.makedirs(out, exist_ok=True)
        files, (lost, gone) = list(shots.values()), viewer.stills(src, shots, name, low_sun=a.low_sun)
    except viewer.Unavailable as e:
        print(f"note     drawn the slow way, without the graphics card: {e}")
        files, lost, gone = preview(src, a.view, out, name, low_sun=a.low_sun)
    print(f"drew {src}")
    for f in files:
        print(f"picture {f}")
    for ref, n in lost.most_common():
        print(f"note     {n} decal(s) left out: {ref} is missing or damaged")
    for ref, n in gone.most_common():
        print(f"note     {n} prop(s) left out: {ref} is missing or damaged")


def cmd_video(a):
    from mxslib import viewer
    src, name = shown(a)
    out = outdir(a) if a.track.lower().endswith((".yaml", ".yml")) else os.path.abspath(a.out or ".")
    os.makedirs(out, exist_ok=True)
    part = f"_{a.at:g}ft" * (a.at > 0) + (f"_{a.seconds:g}s" if a.seconds else "")
    path = os.path.join(out, f"{name}_lap{part}{'_low_sun' * a.low_sun}.mp4")
    long = viewer.film(src, name, path, a.at, a.seconds, a.width, a.low_sun, lambda n: n % 10 or print(f"{n}%", flush=True))
    print(f"filmed {src}, {long:.1f} s")
    print(f"video {path}")


def cmd_fly(a):
    from mxslib import viewer
    src, name = shown(a)
    viewer.fly(src, name, a.at, a.low_sun, a.play)
    print(f"showing {src} in a window. It loads the track again by itself after every change to that folder")


def cmd_install(a):
    if show_check(a) and not a.force:
        sys.exit("not installed: fix the problems above first")
    dest = game.install(built(a), a.adopt, a.overwrite_edits)
    print(f"installed to {dest}; reload the track in the game to see it")


def cmd_verify(a):
    diff = game.verify(built(a))
    print("installed copy matches the build" if not diff else "NOT installed or out of date: " + ", ".join(diff))
    return 1 if diff else 0


def cmd_loadtest(a):
    ok, odd = game.loadtest(Track(a.track).name if a.track.lower().endswith((".yaml", ".yml")) else a.track)
    for l in odd:
        print("log:", l)
    print("loaded" if ok else "DID NOT LOAD")
    return 0 if ok and not odd else 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    s = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help, track=True):
        c = s.add_parser(name, help=help)
        c.set_defaults(fn=fn)
        if track:
            c.add_argument("track", help="track file (.yaml)")
            c.add_argument("--out", help="folder to build in (default: beside the track file)")
        return c
    c = add("straights", cmd_straights, "list every straight, its length and what is on it")
    c.add_argument("--picture", help="for a `line` lap: also draw it from above into this .png")
    c = add("grab", cmd_grab, "fetch the real ground of a place in the United States, to build a track on", track=False)
    c.add_argument("lat", type=float, help="latitude of the middle, like 44.3006")
    c.add_argument("lon", type=float, help="longitude, negative for west, like -92.2625")
    c.add_argument("--name", required=True, help="what to call it: NAME_ground.npz and its pictures")
    c.add_argument("--size", type=float, default=2048, help="width of the square in feet, the same as the track's map (default 2048)")
    c.add_argument("--out", help="folder to save it in (default: the current folder)")
    c.add_argument("--again", action="store_true", help="fetch it again over the one that is there")
    c = add("jumps", cmd_jumps, "read the real jumps along a line on real ground", track=False)
    c.add_argument("track", help="track file (.yaml) with `real` and a `line`")
    c.add_argument("--into", help="also write the track file with those jumps as its features, replacing any it has (comments are lost)")
    add("build", cmd_build, "write the track folder and a picture, then check it")
    add("check", show_check, "check a built track")
    c = add("install", cmd_install, "copy a built track into MX Simulator")
    c.add_argument("--adopt", action="store_true", help="replace a folder this tool did not install")
    c.add_argument("--overwrite-edits", action="store_true", help="replace changes saved from the in-game editor")
    c.add_argument("--force", action="store_true", help="install even with problems")
    add("verify", cmd_verify, "compare the installed copy with the build")
    add("loadtest", cmd_loadtest, "open the track until it has loaded, then read the game's log")
    c = add("measure", lambda a: [measure.report(measure.measure(folder(n))) for n in a.names] and None,
            "measure installed tracks", track=False)
    c.add_argument("names", nargs="+")
    c = add("survey", lambda a: measure.survey(a.match, a.limit), "measure many installed tracks", track=False)
    c.add_argument("match", nargs="?", help="only names containing this")
    c.add_argument("--limit", type=int, help="only the most recently ridden")
    c = add("pieces", lambda a: measure.pieces(folder(a.name)), "list the models, decals and surfaces a track uses", track=False)
    c.add_argument("name")
    c = add("preview", cmd_preview, "draw a track without opening the game: its height map, decals, props and light", track=False)
    c.add_argument("track", help="an installed track, a track folder, or a track file (.yaml) that has been built")
    c.add_argument("--view", nargs="+", default=["above", "south"], metavar="VIEW",
                   help="any of: above; south, west, north or east, the side to see the whole lap from; or a distance into "
                        "the lap in feet, as `measure` gives them, for a close-up (default: above south)")
    c.add_argument("--low-sun", action="store_true",
                   help="light it from low in the north-west, not with the track's own sun, so that jumps and ruts stand out")
    c.add_argument("--out", help="folder for the pictures (default: beside the track file, otherwise the current folder)")
    c.add_argument("--no-gpu", action="store_true", help="draw it without the graphics card, which takes longer")
    c = add("video", cmd_video, "save a ride round the lap as a video, without opening the game", track=False)
    c.add_argument("track", help="an installed track, a track folder, or a track file (.yaml) that has been built")
    c.add_argument("--at", type=float, default=0, metavar="FEET", help="start at this distance into the lap (default: the finish line)")
    c.add_argument("--seconds", type=float, help="how long a video (default: once round the lap)")
    c.add_argument("--width", type=int, default=1920, help="1280, 1920, 2560 or 3840 pixels, always 16 to 9 (default: 1920)")
    c.add_argument("--low-sun", action="store_true", help="light it from low in the north-west")
    c.add_argument("--out", help="folder for the video (default: beside the track file, otherwise the current folder)")
    c = add("fly", cmd_fly, "open a window to fly around a track in, without opening the game", track=False)
    c.add_argument("track", help="an installed track, a track folder, or a track file (.yaml) that has been built")
    c.add_argument("--at", type=float, metavar="FEET", help="start at this distance into the lap (default: over the south side)")
    c.add_argument("--play", action="store_true", help="start riding the lap at once; the space bar pauses")
    c.add_argument("--low-sun", action="store_true", help="light it from low in the north-west; L in the window changes it")
    c.add_argument("--out", help="for a track file: the folder it was built in, if not beside it")
    c = add("compare", lambda a: measure.compare([folder(n) for n in a.names]) and None,
            "how unlike installed tracks or built track files ride, pair by pair", track=False)
    c.add_argument("names", nargs="+")
    a = p.parse_args()
    try:
        sys.exit(a.fn(a) or 0)
    except SpecError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()

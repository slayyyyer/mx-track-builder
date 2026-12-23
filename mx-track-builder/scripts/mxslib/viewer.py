"""The track viewer in `bin`: the same pictures as `preview.py`, drawn by the graphics card, and a window to fly around
a track in. It only reads a track's files. Its source is in the repository's `viewer` folder."""
import collections
import os
import subprocess
import tempfile
import time

from .layout import PLUGIN, game_dir
from .shapes import SpecError


class Unavailable(Exception):
    """The viewer cannot draw this here; `preview.py` may."""


def exe():
    p = os.environ.get("MXS_VIEWER") or os.path.join(PLUGIN, "bin", "mxs-view.exe")
    if os.name != "nt" or not os.path.isfile(p):
        raise Unavailable("the viewer is not here, or this is not Windows")
    return p


def command(what, folder, name, low_sun):
    return [exe(), what, os.path.abspath(folder), "--name", name, "--game", game_dir()] + ["--low-sun"] * low_sun


def why(text, code):
    lines = [l for l in text.splitlines() if l.strip()]
    return lines[-1].removeprefix("ERROR: ") if lines else f"the viewer stopped with code {code}"


def stills(folder, shots, name, width=2048, low_sun=False):
    """Draws each of `shots`, a picture's path for each view. Returns how many decals each missing picture left out, and
    how many props each missing file did."""
    c = command("stills", folder, name, low_sun) + ["--width", str(width)]
    for view, path in shots.items():
        c += ["--view", view, path]
    try:
        r = subprocess.run(c, capture_output=True, encoding="utf-8", errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unavailable(str(e)) from None
    if r.returncode:
        raise Unavailable(why(r.stderr, r.returncode))
    lost = {"lost": collections.Counter(), "gone": collections.Counter()}
    for l in r.stdout.splitlines():
        if l.startswith(("lost ", "gone ")):
            what, n, ref = l.split(" ", 2)
            lost[what][ref] = int(n)
    return lost["lost"], lost["gone"]


def film(folder, name, path, at=0, seconds=None, width=1920, low_sun=False, tell=lambda percent: None):
    """Rides the lap into an MP4 at `path`: once round from `at` feet, or only so many `seconds` of it. Returns how many
    seconds the video lasts."""
    try:
        c = command("video", folder, name, low_sun) + ["--to", os.path.abspath(path), "--at", f"{at:g}", "--width", str(width)]
        c += [] if seconds is None else ["--seconds", f"{seconds:g}"]
        with subprocess.Popen(c, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace") as p:
            text, long = "", None
            for l in p.stdout:
                if l.startswith("at "):
                    tell(int(l[3:]))
                elif l.startswith("video "):
                    long = float(l.split(" ", 2)[1])
                else:
                    text += l
    except (Unavailable, OSError) as e:
        raise SpecError(f"cannot make a video: {e}") from None
    if p.returncode or long is None:
        raise SpecError(f"no video was made: {why(text, p.returncode)}")
    return long


def fly(folder, name, at=None, low_sun=False, play=False, wait=60):
    """Opens the window and leaves it open. Returns once the track is showing in it."""
    try:
        c = command("fly", folder, name, low_sun) + ([] if at is None else ["--at", f"{at:g}"]) + ["--play"] * play
        f, log = tempfile.mkstemp(prefix="mxs-view-", suffix=".log")
        with open(f, "wb") as h:
            p = subprocess.Popen(c, stdin=subprocess.DEVNULL, stdout=h, stderr=h,
                                 creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    except (Unavailable, OSError) as e:
        raise SpecError(f"cannot open the viewer: {e}. `preview` draws pictures instead") from None
    end = time.time() + wait
    while time.time() < end:
        with open(log, encoding="utf-8", errors="replace") as h:
            text = h.read()
        if p.poll() is not None and p.returncode:
            raise SpecError(f"the viewer closed: {why(text, p.returncode)}. `preview` draws pictures instead")
        if "ready" in text.splitlines() or p.poll() is not None:
            return
        time.sleep(.1)
    raise SpecError(f"the viewer is open but the track has not shown in {wait} seconds; see {log}")

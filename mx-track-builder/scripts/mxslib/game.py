"""Installing into MX Simulator and test-loading. Never touches a game the rider has open."""
import hashlib
import json
import os
import shutil
import subprocess
import time

from .build import MARK
from .layout import SpecError, game_dir

# seen on packs that ride fine; comes from the tile settings a track borrows
HARMLESS = ("bad roll_resist parameters", "Non power of 2 texture")


def files(folder):
    return sorted(f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f)))


def digest(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def verify(built):
    dest = os.path.join(game_dir(), os.path.basename(built))
    return [f for f in files(built)
            if not os.path.exists(os.path.join(dest, f)) or digest(os.path.join(dest, f)) != digest(os.path.join(built, f))]


RECORD = "mxs-tracks-installed.json"               # what was last copied in, to spot editor changes


def edited(dest):
    """Files changed in the game folder (normally by the in-game track editor) since the last install."""
    try:
        with open(os.path.join(dest, RECORD)) as f:
            was = json.load(f)
    except FileNotFoundError:
        return []
    return [f for f, h in was.items() if not os.path.exists(os.path.join(dest, f)) or digest(os.path.join(dest, f)) != h]


def install(built, adopt=False, overwrite_edits=False):
    if not os.path.exists(os.path.join(built, MARK)):
        raise SpecError(f"{built} is not a track this tool built")
    root = game_dir()
    if not os.path.isdir(root):
        raise SpecError(f"MX Simulator folder not found at {root}; set MXS_DIR")
    dest = os.path.join(root, os.path.basename(built))
    if os.path.isdir(dest) and not os.path.exists(os.path.join(dest, MARK)) and not adopt:
        raise SpecError(f"{dest} already exists and was not installed by this tool. Rename the track, "
                        "or pass --adopt if the rider says that folder is theirs to replace")
    changed = edited(dest)
    if changed and not overwrite_edits:
        raise SpecError(f"the copy in the game was changed since the last install ({', '.join(changed)}), probably saved "
                        "from the in-game editor. Installing would wipe that out. Ask the rider, then pass --overwrite-edits")
    os.makedirs(dest, exist_ok=True)
    for f in files(built):                           # copies over; leaves lap recordings alone
        shutil.copyfile(os.path.join(built, f), os.path.join(dest, f))
    for f in os.listdir(dest):                       # artwork or copied files from an earlier build that it no longer has
        if f.startswith(("art-", "own-")) and not os.path.exists(os.path.join(built, f)):
            os.remove(os.path.join(dest, f))
    with open(os.path.join(dest, RECORD), "w") as h:
        json.dump({f: digest(os.path.join(dest, f)) for f in files(built)}, h)
    return dest


def running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq mx.exe", "/NH"], capture_output=True, text=True).stdout
    return "mx.exe" in out.lower()


def exe():
    for p in (os.environ.get("MXS_EXE"),
              os.path.join(os.environ.get("ProgramFiles(x86)", ""), "MX Simulator", "mx.exe"),
              os.path.join(os.environ.get("ProgramFiles", ""), "MX Simulator", "mx.exe")):
        if p and os.path.exists(p):
            return p
    raise SpecError("mx.exe not found; set MXS_EXE to its full path")


def loadtest(name, seconds=120, settle=5):
    """Opens the track, waits until the game's log says it has loaded (a track with thousands of props takes half a
    minute) or `seconds` have gone by, keeps it open `settle` seconds more for anything logged straight after, then
    closes it. Returns (loaded, worrying lines)."""
    if running():
        raise SpecError("MX Simulator is already open, so the load test was skipped. Leave that game alone")
    log = os.path.join(game_dir(), "lastlog.txt")
    t0 = time.time()

    def read():                                      # this run's log so far; one left by an earlier run doesn't count
        if not os.path.exists(log) or os.path.getmtime(log) < t0 - 2:
            return None
        with open(log, encoding="latin-1") as f:
            return [l.strip() for l in f]

    p = subprocess.Popen([exe(), "--track", name, "--practice", "--nosound"], cwd=os.path.dirname(exe()))
    try:
        end = t0 + seconds
        while time.time() < end and p.poll() is None:
            time.sleep(1)
            if any("Loading track script" in l for l in read() or ()):
                end = min(end, time.time() + settle)
        alive = p.poll() is None
    finally:
        if p.poll() is None:
            p.kill()                                 # only the copy started here
            p.wait(10)
    lines = read()
    if lines is None:
        return False, ["the game wrote no log"]
    words = ("error", "cannot", "can't", "could not", "missing", "fail", "bad ", "warning")
    odd = [l for l in lines if any(w in l.lower() for w in words) and "extension" not in l.lower()
           and not any(h in l for h in HARMLESS)]
    return alive and any("Loading track script" in l for l in lines), odd

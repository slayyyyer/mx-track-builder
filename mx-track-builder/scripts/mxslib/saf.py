"""Where other tracks' files are read from: the plugin's own copy of the scenery, or an installed track. One that
comes only as a NAME.saf archive is unpacked once into a cache, so the rest of the tool reads it as a folder.
Nothing in an archive is ever run; its paths are checked before anything is written."""
import os
import shutil
import tempfile

from .shapes import SpecError


def unpack(saf, root):
    """Every file of the archive into a new folder under root. Returns that folder."""
    with open(saf, "rb") as f:
        rows = []
        while True:
            line = f.readline()
            if not line or len(rows) > 100000:
                raise SpecError(f"{saf} is not a track archive")
            if line.strip() == b"-":
                break
            size, name = line.rstrip(b"\r\n").split(b" ", 1)
            name = name.decode("latin-1").replace("\\", "/")
            if any(p in ("", ".", "..") for p in name.split("/")) or ":" in name or name.startswith("/"):
                raise SpecError(f"{saf} holds an unsafe path: {name}")
            rows.append((int(size), name))
        out = tempfile.mkdtemp(dir=root)
        for size, name in rows:
            p = os.path.join(out, *name.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as g:
                g.write(f.read(size))
    return out


def source_dir(name):
    """The folder of an installed track, unpacked from NAME.saf first when there is no folder, or only the one
    where the game keeps the rider's recorded laps."""
    from .layout import game_dir
    p = os.path.join(game_dir(), name)
    saf = p + ".saf"
    if not os.path.isfile(saf) or os.path.isdir(p) and any(not f.lower().endswith(".mxdemo") for f in os.listdir(p)):
        return p
    st = os.stat(saf)
    root = os.path.join(tempfile.gettempdir(), "mx-track-builder")
    keep = os.path.join(root, f"{name}-{st.st_size}-{int(st.st_mtime)}")
    if not os.path.isdir(keep):
        os.makedirs(root, exist_ok=True)
        tmp = unpack(saf, root)
        try:
            os.rename(tmp, keep)
        except OSError:                              # another build unpacked it at the same moment
            shutil.rmtree(tmp, ignore_errors=True)
    inner = os.path.join(keep, name)
    return inner if os.path.isdir(inner) else keep


def bundled(name):
    """The scenery of that track which comes with the plugin, or None."""
    from .layout import PLUGIN
    p = os.path.join(PLUGIN, "assets", name)
    return p if os.path.isdir(p) else None


def scenery(name):
    """The folders that track's scenery is read from, in order: the plugin's own copy, then the installed track
    (looked up, and unpacked, only when the first lacks something)."""
    if bundled(name):
        yield bundled(name)
    if os.path.isdir(source_dir(name)):
        yield source_dir(name)


def borrowed(name, path):
    """One file of that track's scenery."""
    for d in scenery(name):
        if os.path.exists(os.path.join(d, path)):
            return os.path.join(d, path)
    return os.path.join(source_dir(name), path)

"""Reworking an older track: a new lap on its ground, among the scenery it already has."""
import fnmatch
import os
import re

import numpy as np

from .shapes import SpecError

KEYS = {"track", "soften", "props", "billboards", "decals"}
FILE = re.compile(r"@\S*?([^/\s]+)\.\w+(?=\s|$)")         # the first model or picture a line names, without its ending


class Base:
    """The track file's `base`. The older track is a folder beside the track file (a copy that stays as it is
    when the original changes) or, if there is none, an installed track."""

    def __init__(self, t, d):
        from .saf import source_dir
        d = {"track": d} if isinstance(d, str) else d
        if not isinstance(d, dict) or "track" not in d or set(d) - KEYS:
            more = sorted(set(d) - KEYS) if isinstance(d, dict) else []
            raise SpecError(f"base does not take {more}; it takes {sorted(KEYS)}" if more else "base needs the track to start from")
        self.name = str(d["track"])
        beside = os.path.join(os.path.dirname(t.file), self.name)
        self.folder = beside if os.path.isdir(beside) else source_dir(self.name)
        if self.name.lower() == t.name.lower():
            raise SpecError("base: a track cannot start from itself; give the new one its own name")
        if not os.path.exists(os.path.join(self.folder, "terrain.hf")):
            raise SpecError(f"base: no track called {self.name}, beside the track file or installed")
        self.soften = float(d.get("soften", 30))
        if self.soften < 0:
            raise SpecError("base: soften is in feet, 0 or more")
        self.props = self._named("statues", d.get("props"))
        self.decals = self._named("decals", d.get("decals"))
        self.billboards = self._lines("billboards") if d.get("billboards") else []

    def _lines(self, f):
        """(x, z, line) for everything placed in one of the older track's files."""
        p, out = os.path.join(self.folder, f), []
        if os.path.exists(p):
            with open(p, encoding="latin-1") as h:
                for l in h:
                    m = re.match(r"\s*\[([^\]]+)\]", l)
                    v = m[1].split() if m else ()
                    if len(v) in (2, 3):
                        out.append((float(v[0]), float(v[-1]), l.strip()))
        return out

    def _named(self, f, names):
        rows, out = self._lines(f) if names else [], []
        stems = [m[1].lower() if (m := FILE.search(l)) else "" for _, _, l in rows]
        for n in [names] if isinstance(names, str) else names or []:
            hit = [k for k, s in enumerate(stems) if fnmatch.fnmatchcase(s, str(n).lower())]
            if not hit:
                raise SpecError(f"base: {self.name} has nothing called {n} in its {f}; it has {', '.join(sorted(set(stems)))}")
            out += hit
        return [rows[k] for k in sorted(set(out))]       # in the order the older track drew them

    def ground(self, t):
        """Its heights on the new track's grid, with anything shorter than about twice `soften` ft (its jumps, berms
        and ruts) smoothed down. Past the older map's edge, the height at that edge runs on."""
        from scipy import ndimage
        from .measure import Installed
        old = Installed(self.folder)
        A = old.heights()
        if self.soften:
            A = ndimage.gaussian_filter(A, self.soften / old.scale, mode="nearest")
        q = np.minimum(np.arange(t.n) * t.scale / old.scale, A.shape[0] - 1)
        i = np.minimum(q.astype(int), A.shape[0] - 2)
        f = q - i
        B = A[i] * (1 - f)[:, None] + A[i + 1] * f[:, None]
        return B[:, i] * (1 - f) + B[:, i + 1] * f

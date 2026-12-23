"""Fill mx-track-builder/assets with the scenery the plugin's packs use, read from the installed tracks.

Run again after changing a pack:  py -3 -B tools/collect_scenery.py
Copies only what a build can use: everything a pack names, whatever its tile, light and stadium files point at, and
the files the game finds beside those by name. Files no pack uses any more are removed. CREDITS.md is written by hand.
"""
import glob
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(HERE, "mx-track-builder")
sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
from mxslib.build import family  # noqa: E402
from mxslib.saf import source_dir  # noqa: E402

REF = re.compile(r"@([^/\s\"\]@]+)/([^\s\"\]]+)")
PATHS = ("statues", "gate", "decals", "banner_textures", "paddock_textures")     # a pack's other fields hold no file names


def named(v):
    """Every model, picture and collision file a pack names."""
    if isinstance(v, dict) and "parts" in v:
        for m in v["models"]:
            yield from (m + suffix for suffix, _ in v["parts"])
            yield from [m + v["shape"]] if v.get("shape") else []
        yield from (png for _, png in v["parts"])
    elif isinstance(v, (dict, list)):
        for x in v.values() if isinstance(v, dict) else v:
            yield from named(x)
    elif isinstance(v, str):
        yield v


def needs(pack):
    """(track, path) for everything a build with this pack can read."""
    main = pack["track"]
    out = {REF.match(p).groups() if p.startswith("@") else (main, p)
           for p in named([pack[k] for k in PATHS if k in pack])}
    if "block_texture" in pack:
        out |= {(main, pack["block_texture"].format(c)) for c in pack["block_colours"] + [pack["start_colour"]]}
    whole = ["tileinfo", *pack["copy_files"]] + (["statues", "decals"] if pack["type"] == "sx" else [])
    keep = {"statues": f"{pack.get('shell')}|{pack.get('props')}", "decals": pack.get("keep_decals")}
    for f in whole:
        with open(os.path.join(source_dir(main), f), encoding="latin-1") as h:
            text = h.read()
        for a, b in pack.get("tileinfo_fixes", []) if f == "tileinfo" else []:
            text = re.sub(a, b, text)
        out.add((main, f))
        out |= {m.groups() for l in text.splitlines() if f not in keep or re.search(keep[f], l) for m in REF.finditer(l)}
    return out


def main():
    want, folders = {}, {}
    for p in sorted(glob.glob(os.path.join(PLUGIN, "packs", "*.json"))):
        with open(p) as f:
            pack = json.load(f)
        for track, path in needs(pack):
            if track.lower() not in folders:
                files, beside = {}, {}
                for root, _, fs in os.walk(source_dir(track)):
                    for f in fs:
                        q = os.path.relpath(os.path.join(root, f), source_dir(track)).replace(os.sep, "/")
                        files[q.lower()] = q
                        beside.setdefault(family(q), []).append(q)
                folders[track.lower()] = track, files, beside
            name, files, beside = folders[track.lower()]
            if path.lower() not in files:
                sys.exit(f"{os.path.basename(p)}: {track} has no {path}")
            q = files[path.lower()]
            for f in [q] + (beside.get(family(q), []) if family(q) else []):
                want[f"{name}/{f}"] = os.path.join(source_dir(name), f)
    dest, size = os.path.join(PLUGIN, "assets"), 0
    for root, _, fs in os.walk(dest):
        for f in fs:
            q = os.path.relpath(os.path.join(root, f), dest).replace(os.sep, "/")
            if q != "CREDITS.md" and q not in want:
                os.remove(os.path.join(root, f))
    for q, src in want.items():
        p = os.path.join(dest, q)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        shutil.copyfile(src, p)
        size += os.path.getsize(p)
    print(f"{len(want)} files, {size / 1e6:.0f} MB, from {', '.join(sorted(n for n, _, _ in folders.values()))}")


if __name__ == "__main__":
    main()

# MX Track Builder

A plugin for Claude Code and Codex that makes MX Simulator tracks, supercross and outdoor. Ask for a track, ride it, say what felt wrong, and it gets changed.

- **build-track** lays out a track from one short YAML file of straights, corners and jumps, or of points a flowing outdoor lap rounds, then builds everything the game needs: terrain, dirt, gates, blocks or trees, and a picture from above. It can also rebuild an outdoor track you already have: a new lap on its ground, among its scenery, beside the original.
- **tune-track** turns feedback like "can't skim the whoops" into the right change.
- **measure-tracks** reads jumps and whoops off the tracks you already have, and `compare` says how much alike two tracks ride.

To see a track without opening the game, ask for a preview. It draws the height map with its decals on, in the track's own light or under a low sun that brings out the jumps, for a track you are building or any you have installed: the whole map from above, the whole lap from one side, or a close-up of any spot. Trees, banners, other objects and their shadows are left out.

Sizes come from measuring real tracks, and every build is checked for blocked lanes, missing files, steps in the ground and whoops too steep to skim.

## Needs

- Windows with MX Simulator
- Python 3 with `numpy`, `scipy`, `pillow` and `PyYAML`: `py -3 -m pip install numpy scipy pillow PyYAML`
- The installed track each type borrows its scenery from: `26BHFSXRd1Miami` (supercross), `oakhill2025` (outdoor), or `cj_dustbowl` with `oakhill2025` (the flowing example). You can [set up a different one](mx-track-builder/references/packs.md).

No game assets are included. Built tracks point at models and textures in those installed tracks, so anyone riding yours needs them too, unless the track file says `own_assets: true`, which copies the ones it uses into the track. Either way they are someone else's work: ask their makers before releasing anything.

## Install

Claude Code:

```
/plugin marketplace add slayyyyer/mx-track-builder
/plugin install mx-track-builder@mx-track-builder
```

Codex:

```
codex plugin marketplace add slayyyyer/mx-track-builder
codex plugin add mx-track-builder@mx-track-builder
```

Start a new session, then ask for a track.

## Without an assistant

From the inner `mx-track-builder` folder:

```
python scripts/mxs.py build examples/outdoor.yaml --out .
python scripts/mxs.py preview examples/outdoor.yaml --out .
python scripts/mxs.py install examples/outdoor.yaml --out .
python scripts/mxs.py loadtest examples/outdoor.yaml
```

Every field is described in [track-file.md](mx-track-builder/references/track-file.md).

Tests: `python -m unittest discover -s tests`, also from the inner folder.

## Version 2

Version 2 is a rewrite and does not read version 1 track files. Version 1 is in this repository's history.

## License

[MIT](LICENSE). It covers this plugin only, not the models, textures and tracks it borrows from, which belong to their makers.

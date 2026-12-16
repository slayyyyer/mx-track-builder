# MX Track Builder

A Claude Code plugin for making MX Simulator tracks, supercross and outdoor. Ask for a track, ride it, say what felt wrong, and Claude changes it.

- **build-track** lays out a track from one short YAML file of straights, corners and jumps, then builds everything the game needs: terrain, dirt, gates, blocks or trees, and a picture from above.
- **tune-track** turns feedback like "can't skim the whoops" into the right change.
- **measure-tracks** reads jumps and whoops off the tracks you already have.

Sizes come from measuring real tracks, and every build is checked for blocked lanes, missing files, steps in the ground and whoops too steep to skim.

## Needs

- Windows with MX Simulator
- Python 3 with `numpy`, `pillow` and `PyYAML`: `py -3 -m pip install numpy pillow PyYAML`
- The installed track each type borrows its scenery from: `26BHFSXRd1Miami` (supercross) or `oakhill2025` (outdoor). You can [set up a different one](mx-track-builder/references/packs.md).

No game assets are included. Built tracks point at models and textures in those installed tracks, so anyone riding yours needs them too. Ask their makers before releasing anything.

## Install

```
/plugin marketplace add slayyyyer/mx-track-builder
/plugin install mx-track-builder@mx-track-builder
```

Start a new session, then ask for a track.

## Without Claude

From the inner `mx-track-builder` folder:

```
python scripts/mxs.py build examples/outdoor.yaml --out .
python scripts/mxs.py install examples/outdoor.yaml --out .
python scripts/mxs.py loadtest examples/outdoor.yaml
```

Every field is described in [track-file.md](mx-track-builder/references/track-file.md).

Tests: `python -m unittest discover -s tests`, also from the inner folder.

## Version 2

Version 2 is a rewrite and does not read version 1 track files. Version 1 is in this repository's history.

## License

[MIT](LICENSE). It covers this plugin only, not the models, textures and tracks it borrows from, which belong to their makers.

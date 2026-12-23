# Asset packs

A pack profile maps roles ("block", "tree", "finish") to files of a source track. For the three profiles below those files come with the plugin, in `assets/` ([whose they are](../assets/CREDITS.md)), and a build copies the ones it uses into the new track. Anything missing there is read from the installed track.

A profile of your own reads an installed track, and the new track refers to its files where they are, so that track must stay installed, unless the track file sets `own_assets: true`. Copied files bring the files the game finds beside it by name (a model's `_lod` distance versions, a picture's `_norm`, `_spec`, `_tnorm` and `_tspec` maps, and `.info` settings). An installed source can be a folder or a `NAME.saf` archive; an archive is unpacked once into the temp folder and read from there.

| Profile | Type | Source |
|---|---|---|
| `miami-sx` | sx | `26BHFSXRd1Miami`, by Seth Crotty |
| `oakhill-mx` | mx | `oakhill2025` |
| `cj-dustbowl` | mx | Plants, tires, ground and sky from `cj_dustbowl` (CJ: Dustbowl); gates, banners, bales and paddock from `oakhill2025` |

## Making one

1. Run `pieces NAME` on a track the user likes. Prefer one whose files are nearly all its own, with few marked MISSING; each outside folder is another track players need.
2. Copy the nearest profile to `NAME.json` **beside the track file** and set `pack: NAME`. Files there win over the plugin's, and survive plugin updates.
3. Set `track`, `credit`, and every role under `statues`. Paths are relative to the source folder. Each needs `model` and `texture`; add `shape` for things riders can hit.
4. Set `tiles` to the numbers `pieces` prints under surfaces. `surfaces` values are `[main, entry, exit]`.
5. Build, then load-test. A model facing the wrong way or sunk in the ground only shows in the game, so ask the user to look at the start, the finish and one corner.

Profile notes:

- `pad_back` and `start_extras[].ahead` are feet behind and ahead of the gate row. Copy them from the source: compare its `startpad` statues with the gate lines in its `timing_gates`.
- `finish_turn` is added to the riding direction to rotate the finish model, in radians. Work it out from the source: its finish statue's rotation minus `atan2(dx, dz)` of the last `firstlap` gate. An arch or banner left at 0 usually stands sideways. `finish_side` (sx) is how far beside the lane the finish structure stands.
- `floor` (sx) is the rectangle `[x0, z0, x1, z1]` of stadium floor to cover in dirt. Supercross stadiums have a fixed place on the map, so lanes must fit inside it.
- For `dress: stadium: false` (sx): `shell` matches the stands, `hung` the props that hang from them and go too, `field` is the grass picture laid outside the floor (the one of these such a pack must have), and `open` gives roles another model for that case, such as a finish that stands on the ground. The plugin's own arch is `@mx-track-builder/finish.jm`, made by `assets/mx-track-builder/make_finish.py`; its middle is 33 ft to the side of where it is placed, like the Miami sign.
- `tileinfo_fixes` are `[pattern, replacement]` pairs for textures the source itself is missing.
- A path that starts with `@other_track/` borrows that file from a second installed track.
- A role made of several models, as plants often are, is `{"models": ["hms-model-15", ...], "parts": [["-0.jm", "skin-a.png"], ["-1.jm", "skin-b.png"]], "y": [0, ...], "shape": ".shp"}`: each placement picks one of `models` and stands every part of it, each with its own texture. `y` lifts each model (from the source's statues), `shape` is the suffix of the first part's collision file.
- `decals` may list several pictures each for `lane`, `edge` and `off` (patches beside the track). With `"tint": true` the build recolours copies of them to the track's `dirt` and `dry_grass`, keeping their bump and shine maps, so one pack fits tracks of different colours. `tiles` `lane` and `edge` give the lane and its edges their own surface.
- `dirt_colour`, `grass` and `dry_grass` are the colours a track gets when its file sets none. Leave out `gate` to use the game's own start gate.

## Game facts

- Statue height is measured from the ground, so `0` always sits on the terrain.
- A checkpoint's size is its half-width; the second bracket is the travel direction multiplied by that size.
- Start gate, pads and structures face back toward the riders: rotation is `atan2(-dx, -dz)` for travel direction `(dx, dz)`.
- `bad roll_resist parameters` and `Non power of 2 texture` in the log come from source packs and are harmless.

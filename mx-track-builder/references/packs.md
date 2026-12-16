# Asset packs

A pack profile maps roles ("block", "tree", "finish") to files in one installed track. Nothing is copied except small settings files, so the source track must stay installed.

| Profile | Type | Source |
|---|---|---|
| `miami-sx` | sx | `26BHFSXRd1Miami`, by Seth Crotty |
| `oakhill-mx` | mx | `oakhill2025` |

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
- `tileinfo_fixes` are `[pattern, replacement]` pairs for textures the source itself is missing.

## Game facts

- Statue height is measured from the ground, so `0` always sits on the terrain.
- A checkpoint's size is its half-width; the second bracket is the travel direction multiplied by that size.
- Start gate, pads and structures face back toward the riders: rotation is `atan2(-dx, -dz)` for travel direction `(dx, dz)`.
- `bad roll_resist parameters` and `Non power of 2 texture` in the log come from source packs and are harmless.

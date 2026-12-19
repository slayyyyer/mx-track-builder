# Track file

All distances are feet, all angles degrees. `x` runs left to right and `z` top to bottom on the picture. The complete working examples are `examples/baker-sx.yaml` (square lanes), `examples/angled-sx.yaml` (slanted lanes and mixed corners) and `examples/outdoor.yaml`.

## Top level

| Field | Meaning |
|---|---|
| `name` | Folder name: letters, numbers, `_ - .` |
| `title` | Name shown in the game. A leading `!` sorts it to the top |
| `type` | `sx` or `mx` |
| `seed` | Changes the random scatter and, outdoors, the natural hills |
| `pack` | Asset profile in `packs/` (default `miami-sx` or `oakhill-mx`). A JSON of that name beside the track file wins |
| `shapes` | Your own presets: `mytable: {type: jump, height: 6, up: 24, top: 14, down: 20}` |
| `settings` | Rarely needed overrides: `half` (flat half-width of the lane), `edge`, `scale`, `gate_size` |

The map is 715 ft square for sx and 2,048 ft square for mx. Keep the line at least 35 ft (sx) or 40 ft (mx) from its edge.

## Supercross: `lanes`

Each lane has `from` and `to` points. Corners between them are worked out:

- **180:** the next lane runs the opposite way and starts level with where this one ends. 40 ft between lanes is standard.
- **90:** the next lane starts the same distance across as it does along (28 ft and 28 ft gives a 28 ft radius).
- `turn_in: {berm: 6}` sets the berm height of the corner leading into that lane. `turn_in` with `center, radius, facing, sweep, berm` sets the corner by hand; `facing` is the direction the berm bulges, 0 = +x, 90 = +z.

`surface` is `dirt` (default), `whoops` or `sand`.

`wear: {bumps: 1, ruts: 1}` (top level) roughs up the racing line: rounded braking bumps scattered over the last 70 ft before each corner, smaller chop over the first 45 ft after it, and 2 or 3 U-shaped ruts through each corner that open as a wide shallow funnel, then narrow and deepen. At 1 the bumps are about 7 ft long and 0.3 to 0.7 ft tall (as measured on hand-made tracks) and the ruts about 5 ft wide and 0.35 to 0.9 ft deep; 0 is none, up to 3. Jumps and whoops stay smooth.

`own_assets: true` (top level) copies every file the track borrows from the source track into its own folder as `own-<path>` (about 35 MB for the Miami stadium) and points the references there, so riders no longer need the source track installed. The source's author still has to agree before you share it.

`run_into_corner: 12` lets a straight's last feature carry on 12 ft past its end, into the next corner (it is drawn on the straight's line, under the berm). Use it for a jump that lands in the turn; without it, a feature past the end is a problem.

`link` is a list of points for a flat run from the last lane to the corner into lane 1. Start it at the last lane's `to`, curve gently, and finish running square to lane 1 and off to its side, level with lane 1's `from` or a little before it; the corner is fitted for you. `link_checkpoints` are `[x, z, dx, dz, half_width]`.

## Supercross: `straights`

For slanted lanes, bowls and gentle bends, give corner points instead of lanes, in the form described under Outdoor below. `examples/angled-sx.yaml` is laid out this way. It needs no `link`: the last straight runs to the first turn, and the start straight joins it just before that corner.

- Parallel slanted lanes stay 40 ft apart measured **across** the lanes. For lanes heading `(ux, uz)`, the next corner is `(-uz * 40, ux * 40)` away, or the opposite.
- A hairpin is two corners 40 ft apart with `radius: 20`. A bowl is two corners 80 to 90 ft apart with `radius: 34` or so.
- A bend of 20 to 30 degrees takes `radius: 60`.
- Leave 60 ft between the centre of a hairpin and the lane beside it, or its berm spills onto that lane.

## Outdoor: `straights`

Each straight runs from the previous corner to its own `corner: [x, z]`, rounded by `radius` (55 to 90 is normal). The list is a loop: straight 1 starts at the last corner. Two corners the same way and close together become one hairpin, and that short straight holds no features. `berm` sets the height at that corner. Keep 58 ft or more between centre lines.

`ground`:

| Field | Meaning |
|---|---|
| `relief` | Natural rise and fall across the map (default 30) |
| `hills` | List of `[x, z, height, width]`; negative height makes a hollow |
| `grade_smoothing` | Higher makes the track cut through hills instead of following them (default 60) |
| `camber` | How much of the hillside's slope the track keeps from side to side: 0 is flat across (default), 0.5 keeps half, so corners on a slope go off-camber |
| `grass`, `dry_grass`, `dirt` | Colours as `"#rrggbb"` |

## Features

`at` is feet from the start of the straight to where the obstacle begins. `straights T.yaml` prints where each one ends and crests.

| Entry | Result |
|---|---|
| `{shape: single, at: 4}` | A preset |
| `{shape: single, at: 4, height: 2, up: 13}` | A preset with changes, here only |
| `{rhythm: [single, single, table], at: 2, gap: 1}` | Jumps one after another, `gap` ft from the end of one to the start of the next (default 3 sx, 10 mx). An entry can carry changes: `{shape: single, height: 3}` |
| `{shape: roller, at: 30, count: 6, every: 28}` | A row |
| `{whoops: 12, at: 18, height: 2.3, spacing: 19}` | A set that builds up over two and tapers on the last |
| `{shape: double, at: 75, gap: 76, height: 6.5}` | mx only; gap is lip to landing crest |
| `{shape: triple, at: 60, gap: 112}` | mx only; gap is first lip to last landing crest |
| `{type: jump, at: 20, height: 5, up: 24, top: 13, down: 19}` | Fully custom |

Types: `jump` (height, up, top, down, ease_in, ease_out), `stepdeck` (height, up, deck, lip_length, lip, down, ease_in, ease_out, knee, over), `bump` (height, length, base).

`top` is the length of the curve where the face rolls over into the landing, not a flat spot: 12 to 14 ft reads as a normal round jump, 6 as a sharp lip. `ease_in` and `ease_out` are the curves at the base. `knee` and `over` round the front and back edges of a deck. Run-outs may overlap the next jump by up to 10 ft (sx) or 15 ft (mx); they blend into one valley. Keep 0 to 4 ft between jumps in a supercross rhythm, as odd flat pockets feel rough.

Presets, sx: `single small table onoff triple_lip triple_middle triple_landing finish_landing roller`. Presets, mx: `single small lip middle landing table stepup roller`.

In supercross build doubles and triples from `triple_lip`, `triple_middle`, `triple_landing` and `finish_landing`. Lip edge to landing crest is about 72 ft over the finish and 79 ft across the triple on the example.

## Start and finish

`start.path` lists `[x, z, half_width]` from the gate to where it meets the lap, always moving away from the gate. The first half-width must cover the gates: gates x 2 ft, plus 4. `open_from` is how far along the lap-side edge opens so riders can merge. `gates` defaults to 22 (sx) or 40 (mx).

`finish: {straight: 9, at: 65.5}` puts the line on a lip. Straights are numbered as listed in the file. On an outdoor track put it before the start merges in.

## Art

Your own pictures, for either type of track:

```yaml
art:
  folder: MyTrack_art                  # beside the track file
  skins:                               # replace the borrowed logos; a list is used in turn
    banner: [a.png, b.png]
    finish: finish.png
  paint:
    - {image: robot.png, xz: [700, 520], size: 270, turn: 12}   # on the grass; turn is clockwise
    - {image: send.png, straight: 2, at: 86, size: 24, side: 0} # on the track, upright to the rider
```

`skins` takes any prop name under `statues` in the pack, and `gate` for the starting gates (a picture only, laid out like the pack's gate texture). Start from the borrowed texture so the picture lands in the right place: an outdoor banner has two cloth strips, one per side. Paint pictures are square with see-through backgrounds. Every side must be 32, 64 ... 4096 px. Trees and grass keep clear of `xz` paint, and `check` notes any that laps onto the riding line. Takeoff paint reads best about 11 ft before the crest. Draw original artwork; leave out real company logos.

To change the whole world rather than just the signs:

```yaml
ground:
  grid: {every: 64, width: 1.5, colour: "#19c9e6"}              # glowing squares off the track (mx)
  glow: {offset: 9, width: 1.8, colour: "#ff2fb3"}              # a glowing stripe down both sides (mx)
  worn: 0.45                                                    # less bare dirt beside the track
art:
  folder: MyTrack_art
  lighting: lighting.txt     # sun, ambient, fog and sky; write @art/sky-n.png for a picture in the folder
  dirt: dust.png             # the soft dirt patch the track surface is painted with
  skins:
    finish: {model: finish.jm, texture: future.png}             # a new shape as well as a new picture
  edge:                      # one model repeated down both sides of the lap
    - {model: pylon.jm, texture: future.png, every: 96, offset: 36, start: 0}
  props:                     # placed like paint; y lifts it, room keeps trees away
    - {model: tower.jm, texture: future.png, xz: [300, 200], turn: 8, room: 34}
    - {model: ring.jm, texture: future.png, straight: 10, at: 40, count: 4, every: 180}
```

- **Models** are text: `JM1`, a line of five numbers (`0 0 0 0 0`), a line with the vertex and triangle counts, then one `x y z nx ny nz u v` line per vertex and one index per line, three per triangle. Feet, y up, +z forward. Give glowing parts normals that point straight up so they stay bright. The outdoor finish prop is laid out along z instead of x.
- **Riders pass through** your own models, so keep them off the racing line unless they span it.
- **Sky pictures** are cube faces: n, e, s, w read left to right as you turn clockwise, and the foot of `u` points north.
- **In low light jumps are hard to see.** Paint a bright band on each crest, about 3 ft deep and fading down the take-off face. Thinner lines wash out at riding height.

## Dress

sx: `nets` (corner numbers with a catch net), `keep_props_outside: [x0, z0, x1, z1]` (where the stadium's own props may stay), `drop_props: [FSX, stage]` (the stadium's own props to leave out, by model file name).

mx: `trees`, `trees2`, `bushes`, `grass` (counts), `paddock: [x, z]` (top-left corner of a 200 x 180 ft parking area), `paddock_columns`.

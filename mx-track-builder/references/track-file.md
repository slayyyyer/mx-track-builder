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
| `settings` | Rarely needed overrides: `half` (flat half-width of the lane), `edge`, `scale`, `gate_size`. Outdoors also `shoulder`: over how many ft a jump's sides fall to the ground beside the lane, 6 to 19 (default 19; 12 gives a built, square table) |
| `real` | mx only, with `line`: real ground saved by `grab`. See below |
| `base` | mx only: an older track to rebuild, whose ground and scenery the new lap uses. See below |

The map is 715 ft square for sx and 2,048 ft square for mx. Keep the line at least 35 ft (sx) or 40 ft (mx) from its edge.

## Supercross: `lanes`

Each lane has `from` and `to` points. Corners between them are worked out:

- **180:** the next lane runs the opposite way and starts level with where this one ends. 40 ft between lanes is standard.
- **90:** the next lane starts the same distance across as it does along (28 ft and 28 ft gives a 28 ft radius).
- `turn_in: {berm: 6}` sets the berm height of the corner leading into that lane. `turn_in` with `center, radius, facing, sweep, berm` sets the corner by hand; `facing` is the direction the berm bulges, 0 = +x, 90 = +z.

`surface` is `dirt` (default), `whoops` or `sand`. Set `whoops` on a lane that is all whoops; whoops among the jumps of a `dirt` lane get that surface by themselves.

`wear: {bumps: 1, ruts: 1}` (top level) roughs up the racing line: rounded braking bumps scattered over the last 70 ft before each corner, smaller chop over the first 45 ft after it, and 2 or 3 U-shaped ruts through each corner that open as a wide shallow funnel, then narrow and deepen. At 1 the bumps are about 7 ft long and 0.3 to 0.7 ft tall (as measured on hand-made tracks) and the ruts about 5 ft wide and 0.35 to 0.9 ft deep; 0 is none, up to 3. Jumps and whoops stay smooth. `soft_inside: 1` (0 to 1, default 0) smooths each rut's edge on the corner's inside, where a rider found it caught the bike: that wall eases out over up to twice the width and the raised lip on that side goes, at the same depth.

Scenery that comes with the plugin is copied into the track's own folder as `own-<path>` (about 130 MB for the Miami stadium, 80 MB for Oak Hill) and the references point there, so riders need no other track installed. `own_assets: true` (top level) does the same with files from any other track, such as those a pack of your own or a `base` track uses. `own_assets: false` copies nothing: a much smaller folder, but every rider needs the source track installed. Either way its makers have to agree before you share it.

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
| `hills` | List of `[x, z, height, width]`; negative height makes a hollow. An entry can also be a landform: `{xz: [x, z], height, width}`, or `{path: [[x, z], ...], height, width}` for a ridge or a valley along a line. `flat: 0.5` gives it a level top and steep sides (a mesa or a bench), `ragged` wobbles its outline (default 0.05 of the width) |
| `dunes` | `{height: 3, every: 120, turn: 35}`: long rolling swells across the whole map, `every` ft apart, running `turn` degrees off north. For the track to ride over them rather than cut through, set `grade_smoothing` to about a tenth of `every` |
| `grade_smoothing` | Higher makes the track cut through hills instead of following them (default 60, in ft along the lap). Anything in the ground shorter than about twice this, such as dunes or short ramps between benches, is smoothed out of the track bed |
| `camber` | How much of the hillside's slope the track keeps from side to side: 0 is flat across (default), 0.5 keeps half, so corners on a slope go off-camber |
| `raise` | Feet the track bed stands above the ground beside it, as on tracks built up from the surrounding field (default 0) |
| `rough` | How rough the ground off the track is (default 1; 0.5 is smoother) |
| `patches` | With a pack whose ground pictures are recoloured (`tint`), how thickly they are scattered off the track (default 1) |
| `grass`, `dry_grass`, `dirt` | Colours as `"#rrggbb"`. A pack can set its own defaults |

## Outdoor: `line`

A lap that mixes hairpins, sweepers and straights, with its width, banking and height changing along it. `examples/flowing.yaml` is laid out this way. The lap runs from point to point, in order and back to the first, and rounds each point like the corners of `straights`: give a point a `radius` and its corner is that tight, leaving straight run either side; leave it out and the corner sweeps as wide as the points around it allow, so a row of such points makes one long flowing bend. Points in a straight row make a dead straight. The whole line is then smoothed over about 10 ft (`settings: {ease: 10}`), so every corner eases in and out. Use `line` or `straights`, not both.

- **Hairpin:** one point where the lap doubles back, 150 to 165 deg, with `radius: 25` to `35`. The sharper the turn, the more straight run it needs either side (`straights` and the error say how much). Or two points about 60 ft apart, both `radius: 30`, turning the same way: a 180 with parallel lanes. The two points must be at least twice the radius apart, and more once either one turns past 90 deg.
- **Corner:** a point with `radius: 40` to `90`.
- **Sweeper and S-bend:** points without a radius, 150 to 300 ft apart, a little off the straight line between their neighbours.
- **Mix:** the rider's 46 outdoor tracks have about one hairpin per 1,000 ft (6 a lap), 1.7 corners of 90 deg or more per 1,000 ft, a third of the lap dead straight and 60 percent of their jumps on a bend. Giving every point a radius makes straights and corners, which reads like the old tracks; giving none makes one endless sweeper. Run `compare` on the built track.

| Point field | Meaning |
|---|---|
| `xz` | The corner point, ft. The lap rounds it, so it runs inside the point by more the wider the corner |
| `radius` | Corner radius, ft, 20 or more. Leave out for as wide as the points around it allow |
| `name` | Shown in the picture and in `straights` |
| `half` | Half-width of the lane at this point, 9 to 45 ft, eased to the next point's. A point without one uses `settings.half`, so set it on every point of a stretch that should stay wide or narrow |
| `berm` | Berm height on the outside of this point's bend, eased to the next point's; bends tighter than about 220 ft radius get one, full height at 45 ft or tighter. A point without one uses the default |
| `bank` | Lean the bed into this point's bend, degrees, up to 25; negative leans it out (off-camber). Eased to the next point's; a point without one is flat |
| `lift` | Raise or lower the bed at this point, ft, eased to the next point's: a bench cut into a hill, or a run built up over a hollow. A point without one is 0 |
| `features` | As on straights, with `at` in ft after the middle of this point's corner. A double, triple or rhythm may carry on past the next point, so jumps can sit on bends |
| `surface` | As on straights |

`straights` lists each point's length (from the middle of its corner to the next), the degrees it turns, its tightest radius and its widths, then counts hairpins, corners and straight as `compare` would and names any lanes too close; `straights T.yaml --picture P.png` draws the lap, its points and jumps, so a layout can be tried in a second before the full build. Riders leave a hairpin slowly, so keep doubles and triples out of the 150 ft after one; `check` says how fast a rider must hit each jump and roughly how fast they can. Keep the centre lines of two parts of the lap at least the two half-widths plus 20 ft apart. The start's last point must sit on the lap, on a straight part, after a corner rather than in it.

## Outdoor: `real`, a real place

`real: NAME_ground.npz` puts the lap on ground measured from the air, saved beside the track file by `grab`. North is up. The map must be as wide as what was grabbed (2,048 ft unless you changed either).

- **The ground stays as it is,** berms, banks and hills included. Only the jumps along the line are taken off, whether or not `features` puts others in their place, so run `jumps T.yaml --into NEW.yaml` to have them back, sharpened. After that they are ordinary features: change, move or remove any of them. Things lower than 1.2 ft or longer than about 195 ft are left in the ground.
- **What changes with it:** `berm` is 0 unless a point or `settings: {berm180: 5}` sets it, `rough` is 0.3, and `grade_smoothing` and `camber` do nothing. `lift`, `bank`, `raise`, `hills` and `wear` add to the real ground.
- **Moving the line** changes which jumps are found, so trace first and read the jumps after.

## Outdoor: `base`, rebuilding an older track

A new lap on the ground of a track that is already installed, among the scenery it already has. The older track is only read; the result is a separate track beside it.

```yaml
name: OldTrack2                   # its own name; Windows sees names that differ only in capitals as one folder
settings: {res: 11, scale: 0.4}   # the same map size as the older track, so its coordinates carry over
base:
  track: OldTrack                 # an installed track, or a folder of that name beside the track file
  soften: 30                      # ft of smoothing: its hills stay, its jumps, berms and ruts go (default 30; 0 keeps them)
  props: ["pine_*", bleachers]    # its models to keep, by file name without the ending; * stands for anything
  billboards: true                # its flat trees and crowd
  decals: [grass]                 # its ground pictures to keep; they go under the new lap's dirt
```

- **Copy the older track's `terrain.hf`, `terrain.png`, `statues`, `billboards` and `decals`** to a folder beside the track file and name that one, so editing the older track later does not move the new one's ground.
- **Map size** is `2^(res + 1) x scale` ft; the first two numbers in the older track's `terrain.hf` are its res and scale. A finer grid is fine: res 10 at 0.8 and res 11 at 0.4 are both 1,638 ft. `relief` is 0 on such a track unless you set it, and `hills` and `dunes` add to the older ground.
- **Scenery stays where it is clear** of the new lap and start: 14 ft from the lane's edge, or a billboard's own height when that is less, and behind the berm in tight bends. `pieces OldTrack` lists the names; a name that matches nothing is an error that lists what there is.
- **Name what to keep.** Leave out its stakes, bales, banners and finish, which marked the old lap; the new one gets its own. `props: ["*"]` keeps everything.
- **Its dirt and light:** copy the dirt picture into the art folder as `art: dirt`, and its `lighting` file as `art: lighting`.
- Run `measure` and `compare` on the older track first: they show whether its trouble is the width, the straights, the corners or the jumps. Its timing gates may not follow the lap people ride, and then those numbers mean little.

## Features

`at` is feet from the start of the straight to where the obstacle begins. `straights T.yaml` prints where each one ends and crests.

| Entry | Result |
|---|---|
| `{shape: single, at: 4}` | A preset |
| `{shape: single, at: 4, height: 2, up: 13}` | A preset with changes, here only |
| `{rhythm: [single, single, table], at: 2, gap: 1}` | Jumps one after another, `gap` ft from the end of one to the start of the next (default 3 sx, 10 mx). An entry can carry changes: `{shape: single, height: 3}` |
| `{shape: roller, at: 30, count: 6, every: 28}` | A row |
| `{whoops: 12, at: 18, height: 2.3, spacing: 19}` | A set that tapers on the last. The way in, in supercross: a long low ramp that starts about 7 ft before `at` and tops out at half height, a dip almost to the floor, a nearly full whoop, then even ones. Outdoors it builds up over two |
| `{shape: double, at: 75, gap: 76, height: 6.5}` | mx only; gap is lip to landing crest |
| `{shape: double, at: 75, gap: 66, landing: {height: 4.5, down: 24}}` | One double's or triple's own `lip`, `middle` or `landing`, changed from the preset; the others keep it |
| `{shape: triple, at: 60, gap: 112}` | mx only; gap is first lip to last landing crest |
| `{type: jump, at: 20, height: 5, up: 24, top: 13, down: 19}` | Fully custom |
| `{shape: single, at: 40, side: left}` | On a `line` only: stands on the left (or `right`) half of the lane as ridden, with a flat way past it on the other half. Two in a row on opposite sides give riders an inside and an outside line |

Types: `jump` (height, up, top, down, ease_in, ease_out), `stepdeck` (height, up, deck, lip_length, lip, down, ease_in, ease_out, knee, over), `bump` (height, length, base).

`top` is the length of the curve where the face rolls over into the landing, not a flat spot: 12 to 14 ft reads as a normal round jump, 6 as a sharp lip. `ease_in` and `ease_out` are the curves at the base. `knee` and `over` round the front and back edges of a deck. Run-outs may overlap the next jump by up to 10 ft (sx) or 15 ft (mx); they blend into one valley. Keep 0 to 4 ft between jumps in a supercross rhythm, as odd flat pockets feel rough.

Presets, sx: `single small table onoff triple_lip triple_middle triple_landing finish_landing roller`. Presets, mx: `single small lip middle landing table stepup roller`.

In supercross build doubles and triples from `triple_lip`, `triple_middle`, `triple_landing` and `finish_landing`. Lip edge to landing crest is about 72 ft over the finish and 79 ft across the triple on the example.

## Start and finish

`start.path` lists `[x, z, half_width]` from the gate to where it meets the lap, always moving away from the gate. The first half-width must cover the gates: gates x 2 ft, plus 4. `open_from` is how far along the lap-side edge opens so riders can merge. `gates` defaults to 22 (sx) or 40 (mx). A jump on the lap beside the start path spreads its shoulders over its half width plus 20 ft, so keep jumps that far from the start or check says the start is not level side to side.

`finish: {straight: 9, at: 65.5}` puts the line on a lip. Straights are numbered as listed in the file. On an outdoor track put it before the start merges in.

## Art

Your own pictures, for either type of track:

```yaml
art:
  folder: MyTrack_art                  # beside the track file
  skins:                               # replace the borrowed logos; a list is used in turn
    banner: [a.png, b.png]
    finish: finish.png
    block: {model: bale.jm, shape: bale.shp, texture: [a.png, b.png, c.png], mix: true}   # another block, pictures at random
  paint:
    - {image: robot.png, xz: [700, 520], size: 270, turn: 12}   # on the grass; turn is clockwise
    - {image: send.png, straight: 2, at: 86, size: 24, side: 0} # on the track, upright to the rider
```

`skins` takes any prop name under `statues` in the pack, and `gate` for the starting gates (a picture only, laid out like the pack's gate texture). `mix: true` picks from the list at random instead of in turn: each about equally often, never the same one twice within 30 ft when there are enough of them. Start from the borrowed texture so the picture lands in the right place: an outdoor banner has two cloth strips, one per side. Paint pictures are square with see-through backgrounds. Every side must be 32, 64 ... 4096 px. Bump and shine maps beside a picture in the art folder (`dirt_norm.png`, `_spec`, `_tnorm`, `_tspec`) go with it. Trees and grass keep clear of `xz` paint, and `check` notes any that laps onto the riding line. Takeoff paint reads best about 11 ft before the crest. Draw original artwork; leave out real company logos.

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
- **The game leans every prop** with the ground right where its own zero stands, by the rise over the next foot east and south, and previews show it. Stand a building, arch or stadium on a level spot, and shift its model to where it belongs if there is none; `check` notes props over 60 ft wide on more than 2 degrees. Billboards stay upright.
- **A picture tiles** past its edges only when its name ends in `-repeat`, in small letters with a hyphen (`crowd-repeat.png`). Any other name smears its edge.
- **Riders pass through** your own models, so keep them off the racing line unless they span it. A skin can bring a `shape`, a `.shp` file of what riders hit: the number of balls, then `x y z radius 1 300 20` for each, in the model's own feet.
- **Sky pictures** are cube faces: n, e, s, w read left to right as you turn clockwise, and the foot of `u` points north.
- **Jumps that are hard to see need a lower sun,** about 15 to 25 deg up and along the lanes rather than across them, so that each face is lit or in shade (`preview --low-sun` shows the effect). Leave the crests unpainted: the rider had bands on them taken off again.

## Dress

sx: `nets` (corner numbers with a catch net), `keep_props_outside: [x0, z0, x1, z1]` (where the stadium's own props may stay), `drop_props: [FSX, stage]` (the stadium's own props to leave out, by model file name).

`stadium: false` puts the track in the open: no stands and no light towers' glow, grass outside the dirt, whose edge frays into it, and an arch that stands on the ground in place of the finish sign that hangs in the stadium. The pack's sky was painted to be seen above stands, so its horizon may be too low; give the track its own (`art: lighting`). With it, hills can stand round the floor:

```yaml
dress:
  stadium: false
ground:
  around: {high: 50, low: 8}   # ft, at most 60; low is 8 unless you set it
```

The hills start 20 ft outside the floor, which stays exactly as it was, and close all the way round, with their tops near `high` in some places and `low` in others. Where there is little room (the two short sides) they stay under about 20 ft, elsewhere under about 45, so that none is steeper than about 38 degrees, and on the side the light comes from none is tall enough to shade the lap. Another `seed` moves them, along with every other random choice.

mx: `trees`, `trees2`, `bushes`, `grass` (counts), `paddock: [x, z]` (top-left corner of a 200 x 180 ft parking area), `paddock_columns`. On a `line` track, and with any pack:

- `edge: {prop: stake, every: 24}` marks the edge of the lane, standing back on the outside of tight bends; `inside: {prop: bale, every: 12}` lines the inside of tight bends. `prop: none` leaves either out.
- `plants` scatters any of the pack's props: `[{prop: pine, count: 60, gap: [45, 1000], apart: 26, clump: 0.6, within: [x, z, radius]}]`. `gap` is the nearest and furthest ft from the lane edge, `apart` the least ft between two, `clump` (0 to 1) bunches them into stands, `within` keeps them to one area. The start, paddock and art are kept clear.
- `place` puts single props by hand: `[{prop: oak, xz: [400, 220], turn: 30, y: 0}]`.
- `banners: {every: 2, count: 3}` thins the borrowed banners: a row at every second place they would go (bermed bends, corners, long straights), three to a row. `count: 0` or `banners: none` leaves them out. Any layout.

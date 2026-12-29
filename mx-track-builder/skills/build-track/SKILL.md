---
name: build-track
description: Use when the user wants a new MX Simulator (MXS, mxsim) track, supercross or outdoor/national, or wants one laid out, extended, dressed, installed or load-tested, or wants a real place or real-life track rebuilt from real height (elevation, lidar) data. Also when a track folder needs terrain.png, timing_gates, statues, decals or tilemap made.
---

# Build an MX Simulator track

A track is one YAML file. The tool turns it into a complete folder the game can load. Edit the YAML and rebuild; every generated file is overwritten on the next build.

## Run the tool

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/mxs.py" COMMAND ...
```

Claude Code fills in `${CLAUDE_PLUGIN_ROOT}`. In Codex, or wherever it still shows as a variable, replace it with the full path of the folder two levels above the one holding this file. `examples/`, `references/` and `packs/` are in that folder too. It needs Python 3 with numpy, scipy, pillow and PyYAML. On Windows plain `python` is often a Store stub that does nothing; try `py -3`, then `%LOCALAPPDATA%\Python\bin\python.exe`.

| Command | What it does |
|---|---|
| `survey [text] [--limit N]` | Measures installed tracks, most recently ridden first |
| `measure NAME...` | Lists one installed track's jumps and whoops |
| `straights T.yaml` | Every straight's (or point's) length, turn and what is on it, before building. For a `line` it also counts hairpins, corners and straight against real tracks and names lanes too close; `--picture P.png` draws it in a second |
| `grab LAT LON --name NAME [--size FEET]` | Fetches the real ground of a place in the United States: `NAME_ground.npz` for the track file's `real`, a shaded picture and an aerial photo, both ruled in the map's own feet |
| `jumps T.yaml [--into NEW.yaml]` | Reads the real jumps along a `line` laid on real ground and sharpens them; `--into` writes the track file with them in it |
| `build T.yaml` | Writes the folder and a picture beside the YAML, then checks it |
| `check T.yaml` | Checks files, gate order, blocked lanes, slopes, whoops, wide props that would lean |
| `install T.yaml` | Copies it into MX Simulator (refuses to replace a track it did not make) |
| `verify T.yaml` | Confirms the installed copy matches the build |
| `loadtest T.yaml` | Opens the track until it has loaded (up to 2 minutes), reads the game's log, closes it |
| `preview TRACK [--view VIEW ...] [--low-sun]` | Draws a track without opening the game: its height map with its decals on, in its own light, with its trees, banners and other props but not their shadows. TRACK is a built T.yaml, an installed track's name (this shows what the rider changed in the game's editor) or a track folder. VIEW is `above` (the whole map), `south`, `west`, `north` or `east` (the whole lap from that side), or feet into the lap for a close-up. `--low-sun` lights it from low in the north-west instead, which brings out jumps and ruts |
| `video TRACK [--at FEET] [--seconds N] [--width PIXELS] [--low-sun]` | Saves a ride round the lap as an MP4 at a race pace, 60 pictures a second, as the play button of `fly` rides it, without opening a window. TRACK is as for `preview`. It is the whole lap from the finish line unless `--at` and `--seconds` pick a part. 1920 wide by default, about 2 MB a second; `--width 1280` makes it smaller |
| `fly TRACK [--at FEET] [--play] [--low-sun]` | Opens a window on the rider's screen to fly around the same view of the track, and leaves it open. `--play` starts it riding the lap at a race pace, from `--at` or the finish line; its play button does the same. In the window C saves a screenshot to their Pictures folder and V a video of the lap to their Videos folder. TRACK is as for `preview`. It loads the track again by itself after every `build`, so one window serves a whole tuning session. Open it only when the rider wants to look around; to look yourself, use `preview` |
| `compare A B ...` | How unlike tracks ride, pair by pair; names of installed tracks or built track files |

## Steps

1. **Look at what they ride.** Run `survey --limit 15`. Use it for the type, size and style when the request leaves them open.
2. **Copy the nearest example** into the user's working folder under a new name: `examples/baker-sx.yaml` (supercross, square lanes), `examples/angled-sx.yaml` (supercross, slanted lanes and mixed corners), `examples/outdoor.yaml` (outdoor, straights and corners) or `examples/flowing.yaml` (outdoor, a flowing `line` with its width, banking and height changing, on CJ Dustbowl scenery). Fields are in `references/track-file.md`.
3. **Lay out the line first.** Set lanes or corners, start and finish. Give a new track its own shape: compare it with the pictures of the tracks this rider already has, and change at least three of these: lane direction, slant, corner mix (hairpin, square, bowl, gentle bend), which side starts, where the long lane goes. Moving the same jumps onto the same back-and-forth lanes reads as the same track. Supercross need not stand in a stadium: `dress: stadium: false` puts it in the open, with hills round it if you like. Outdoors, change the ground too (`hills` landforms, `dunes`, `raise`, `relief`) and the width, and put some jumps on bends; real outdoor tracks put about 60 percent of their jumps on a bend and have about one hairpin per 1,000 ft. A `line` with a radius only on its hairpins and real corners mixes those with sweepers and straights; see `references/track-file.md`. Bigger numbers on the same recipe still read as the same track. Run `straights` and read the lengths; for a `line`, try layouts with `straights T.yaml --picture P.png` before the full build.
4. **Place features** by distance along each straight, using the preset shapes. Their sizes come from measured tracks; `references/sizes.md` has the ranges.
5. **Build.** Fix every `PROBLEM` line in the YAML. Read the `note` lines and decide on each. Outdoors, `check` rides each double, triple, table, step-up and big single at every speed from 18 to 66 mph and names the ones that land on its landing, come up short or land hard, next to a rough guess of the speed a rider has there. "May come up short" means move it further from the corner before it or shorten the gap. Hard speeds around that guess mean a longer down side, a lower jump, or a spot where the ground falls away past the landing. Then run `compare` on the new track and the rider's other tracks: two real tracks are typically 0.53 apart, and under 0.3 reads as the same track.
6. **Look at the picture** it names. Check the flow, the start merging into the lap, and that each straight has the obstacle you meant. Then run `preview T.yaml` and look at the two pictures it names: they show the ground and its paint close to how the game draws them. Look closer wherever something could be wrong, with `--view 1250 2400` for 1,250 and 2,400 ft into the lap; `measure` gives each jump's distance. If the jumps hardly show, the track's sun is too high or too soft. Look again with `--low-sun`, and offer the rider a lower sun for the track itself (`lighting` in `references/track-file.md`), since its jumps will be as hard to see in the game. Show the rider the previews before installing.
7. **Install, verify, load-test** (below).
8. **Report** lap length, what is on each straight, whose assets it borrows, and that only the rider can judge feel. Ask for one lap of feedback, then use the `tune-track` skill.

## A real place

Real ground at true scale, from the U.S. Geological Survey's free height data. United States only.

1. **Find the place's latitude and longitude** (search the web for it), then run `grab LAT LON --name NAME` in the working folder. Tell the user it asks the USGS for that spot. If the place is off to one side of the picture, grab again with a better middle and `--again`; do it before tracing, since the feet move with it. A place wider than 2,048 ft needs `--size 4096` and `settings: {scale: 1.0}`.
2. **Read what it says about the survey.** Heights 1 m apart show the jumps. Coarser ones hold only the hills, so lay out the jumps yourself.
3. **Trace the lap** as a `line` with `real: NAME_ground.npz`, reading points off both pictures: the photo shows which lanes are the lap (dark watered dirt) and where the start is, the shaded one where each lane's middle is. The two can be from different years; the ground is what gets built. Draw it with `straights T.yaml --picture P.png`, which lays the line over the ground, and move points until it keeps within about 8 ft of the middle of the lane all the way round. Look at it close up. A jump is read wrongly where the line runs along its side.
4. **Run `jumps T.yaml --into NEW.yaml`.** Then `finish` goes on one of the jumps it found. Each says how near it is to the survey.
5. **Build, check, preview** as for any track. Real lanes can lie closer together than the tool allows: set `settings: {apart: 40}` or what they need. Do not "fix" real jumps because of a speed note, but tell the rider about them.
6. **Say what it is:** the track as it was when it was surveyed, with lips and whoops sharpened by estimate, on a lap you traced. Name the survey, and any part you left out. Changes the rider asks for go in the YAML as always.

## Improving a track the rider already has

For a track this tool did not build, use `base` (outdoor; `references/track-file.md`): a new `line` on that track's own ground, among its trees, crowd and dirt, installed beside it under a new name. The original is never written to. Measure what is wrong with it first, keep the route and the landmarks the rider knows it by, and report the same measurements before and after.

## Custom artwork

For themed banners, decals or painted ground, use the `art` section in `references/track-file.md`. Draw the pictures with a small Pillow script kept in the art folder, look at them on one contact sheet before placing them, then `preview` the built track, which shows them in place. The same section also covers your own sky, light and 3D models. A close-up shows the light and sky; look at models in the game.

## Installing

`install` writes to MX Simulator's folder in AppData, outside the working folder. Windows can give a desktop app (Claude or Codex) a private copy of AppData, so files written from there may never reach the game.

- **You have a tool that types into the user's own terminal** (`run_in_terminal` in Claude): run `install` with it. It accepts literal paths only: no `$env:` or `$HOME`.
- **You are in a desktop app without one:** give the user the full `install` command to run in PowerShell, and wait for them to say it ran.
- **You are in a command-line session:** run it yourself. In Codex, `install` and `loadtest` need approval to run outside the sandbox.

Then run `verify`.

## When install refuses

- **"not installed by this tool":** that folder belongs to someone. Rename the track. Use `--adopt` only after the user confirms the folder is theirs to replace.
- **"changed since the last install":** the rider saved it in the game's track editor. Tell them which files changed and ask: keep their edits, or replace them. Use `--overwrite-edits` only on their yes. To keep both, `measure` the game's copy and carry the changed sizes into the YAML.

## Load-testing

`loadtest` refuses to run when the game is already open, because that game is the rider's. Leave it running, skip the test, and say it was skipped. Installing while they ride is fine; they reload the track to see it.

## Borrowed scenery

The scenery the three packs use comes with the plugin, in `assets/`, and each build copies what it uses into the track, so neither the user nor other riders need the source track. It is still other people's work: tell the user whose (`assets/CREDITS.md`), and that they need permission before releasing. To use the scenery of another installed track, read `references/packs.md`.

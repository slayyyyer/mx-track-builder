---
name: build-track
description: Use when the user wants a new MX Simulator (MXS, mxsim) track, supercross or outdoor/national, or wants one laid out, extended, dressed, installed or load-tested. Also when a track folder needs terrain.png, timing_gates, statues, decals or tilemap made.
---

# Build an MX Simulator track

A track is one YAML file. The tool turns it into a complete folder the game can load. Edit the YAML and rebuild; every generated file is overwritten on the next build.

## Run the tool

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/mxs.py" COMMAND ...
```

Claude Code fills in `${CLAUDE_PLUGIN_ROOT}`. In Codex, or wherever it still shows as a variable, replace it with the full path of the folder two levels above the one holding this file. `examples/`, `references/` and `packs/` are in that folder too. It needs Python 3 with numpy, pillow and PyYAML. On Windows plain `python` is often a Store stub that does nothing; try `py -3`, then `%LOCALAPPDATA%\Python\bin\python.exe`.

| Command | What it does |
|---|---|
| `survey [text] [--limit N]` | Measures installed tracks, most recently ridden first |
| `measure NAME...` | Lists one installed track's jumps and whoops |
| `straights T.yaml` | Every straight's length and what is on it, before building |
| `build T.yaml` | Writes the folder and a picture beside the YAML, then checks it |
| `check T.yaml` | Checks files, gate order, blocked lanes, slopes, whoops |
| `install T.yaml` | Copies it into MX Simulator (refuses to replace a track it did not make) |
| `verify T.yaml` | Confirms the installed copy matches the build |
| `loadtest T.yaml` | Opens the track for 25 seconds, reads the game's log, closes it |

## Steps

1. **Look at what they ride.** Run `survey --limit 15`. Use it for the type, size and style when the request leaves them open.
2. **Copy the nearest example** into the user's working folder under a new name: `examples/baker-sx.yaml` (supercross, square lanes), `examples/angled-sx.yaml` (supercross, slanted lanes and mixed corners) or `examples/outdoor.yaml`. Fields are in `references/track-file.md`.
3. **Lay out the line first.** Set lanes or corners, start and finish. Give a new track its own shape: compare it with the pictures of the tracks this rider already has, and change at least three of these: lane direction, slant, corner mix (hairpin, square, bowl, gentle bend), which side starts, where the long lane goes. Moving the same jumps onto the same back-and-forth lanes reads as the same track. Run `straights` and read the lengths.
4. **Place features** by distance along each straight, using the preset shapes. Their sizes come from measured tracks; `references/sizes.md` has the ranges.
5. **Build.** Fix every `PROBLEM` line in the YAML. Read the `note` lines and decide on each.
6. **Look at the picture** it names. Check the flow, the start merging into the lap, and that each straight has the obstacle you meant.
7. **Install, verify, load-test** (below).
8. **Report** lap length, what is on each straight, whose assets it borrows, and that only the rider can judge feel. Ask for one lap of feedback, then use the `tune-track` skill.

## Custom artwork

For themed banners, decals or painted ground, use the `art` section in `references/track-file.md`. Draw the pictures with a small Pillow script kept in the art folder, look at them on one contact sheet before placing them, then check the track picture, which shows the paint. The same section also covers your own sky, light and 3D models; look at those in the game, not just in the picture.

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

Tracks use models and textures from a track already installed, described by a file in `packs/`. The player needs that track too. Tell the user whose work it is, and that they need permission before releasing. To use a different source, read `references/packs.md`.

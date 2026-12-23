---
name: measure-tracks
description: Use when the user asks how big, steep, long or far apart something is on an installed MX Simulator track, wants tracks compared, wants an obstacle copied from a track they like, wants to see or preview a track without opening the game, or asks what a track is made of.
---

# Measure installed MX Simulator tracks

Reads the player's own track folders. It never changes them. Run the tool as described in the `build-track` skill.

- `measure NAME...` gives lap length, hills, every jump (rise, takeoff angle, way down, drop) and every run of whoops (count, spacing, peak to gap, slope) along the racing line.
- `survey [text] [--limit N]` gives one line per track, most recently ridden first, then percentiles. Use `--limit` first; hundreds of tracks take minutes.
- `preview NAME [--view VIEW ...] [--low-sun]` draws the track into the current folder (or `--out FOLDER`): its height map with its decals on, in its own light. It gives the whole map from `above` and the whole lap from the `south` unless you ask for other views: `west`, `north`, `east`, or a distance into the lap for a close-up, counted as `measure` counts it. When the track's own light hardly shows its jumps, `--low-sun` brings them out. Trees, banners and other props are drawn without their shadows, and ground no decal covers is one flat colour. A side view that misses part of the track means its timing gates do not follow its lanes.
- `video NAME [--at FEET] [--seconds N] [--width PIXELS] [--low-sun]` saves a ride round the lap at a race pace as an MP4 in the current folder (or `--out FOLDER`): the whole lap from the finish line unless `--at` and `--seconds` pick a part.
- `fly NAME [--at FEET] [--play] [--low-sun]` opens a window on the rider's screen to fly around that same view in, when they want to look around for themselves. `--play` rides the lap for them at a race pace. In the window C saves a screenshot and V a video of the lap, to their Pictures and Videos folders. It stays open, and shows changes to the track as they are saved.
- `pieces NAME` lists models, decals and surfaces, and marks files that are missing.
- `compare A B ...` sets tracks side by side: how much of the lap is straight, bends and corners, hairpins and corners of 90 deg or more, how often it changes direction, climbing, side slope, how many jumps, how big, and how many sit on bends, each against how 46 real outdoor tracks spread. Then it scores each pair: two real tracks are typically 0.53 apart, under 0.29 is alike, over 0.96 very different. Names can be installed tracks or built track files.

Reading the numbers:

- They follow a line drawn through the timing gates, so a wide or split lane may be measured off the best line. Rough ground, berms and hills also show up as small "jumps". Compare sets of numbers, not single odd ones.
- Whoop **slope** matters more than height. 14 to 17 deg is this plugin's target for skimming in supercross; the steepest set found on 61 tracks was 25 deg.
- On outdoor tracks the hill is included in a jump's rise and drop.

To copy an obstacle the user likes, measure it, then enter its height, angles and spacing as a feature in their track file. Copying a track's terrain or models is different: that is someone else's work, so ask the user whether they have permission.

Tracks that come only as `.saf` archives are unpacked once into the temp folder and read from there.

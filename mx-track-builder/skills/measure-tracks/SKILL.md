---
name: measure-tracks
description: Use when the user asks how big, steep, long or far apart something is on an installed MX Simulator track, wants tracks compared, wants an obstacle copied from a track they like, or asks what a track is made of.
---

# Measure installed MX Simulator tracks

Reads the player's own track folders. It never changes them. Run the tool as described in the `build-track` skill.

- `measure NAME...` gives lap length, hills, every jump (rise, takeoff angle, way down, drop) and every run of whoops (count, spacing, peak to gap, slope) along the racing line.
- `survey [text] [--limit N]` gives one line per track, most recently ridden first, then percentiles. Use `--limit` first; hundreds of tracks take minutes.
- `pieces NAME` lists models, decals and surfaces, and marks files that are missing.
- `compare A B ...` sets tracks side by side: how much of the lap is straight, bends and corners, hairpins and corners of 90 deg or more, how often it changes direction, climbing, side slope, how many jumps, how big, and how many sit on bends, each against how 46 real outdoor tracks spread. Then it scores each pair: two real tracks are typically 0.53 apart, under 0.29 is alike, over 0.96 very different. Names can be installed tracks or built track files.

Reading the numbers:

- They follow a line drawn through the timing gates, so a wide or split lane may be measured off the best line. Rough ground, berms and hills also show up as small "jumps". Compare sets of numbers, not single odd ones.
- Whoop **slope** matters more than height. 14 to 17 deg is this plugin's target for skimming in supercross; the steepest set found on 61 tracks was 25 deg.
- On outdoor tracks the hill is included in a jump's rise and drop.

To copy an obstacle the user likes, measure it, then enter its height, angles and spacing as a feature in their track file. Copying a track's terrain or models is different: that is someone else's work, so ask the user whether they have permission.

Tracks that come only as `.saf` archives are unpacked once into the temp folder and read from there.

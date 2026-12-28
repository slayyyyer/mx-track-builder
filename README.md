# MX Track Builder

A plugin for Claude Code and Codex that makes MX Simulator tracks, supercross and outdoor. Ask for a track, ride it, say what felt wrong, and it gets changed.

- **build-track** lays out a track from one short YAML file of straights, corners and jumps, or of points a flowing outdoor lap rounds, then builds everything the game needs: terrain, dirt, gates, blocks or trees, and a picture from above. A supercross track stands in a stadium, or out in the open with hills round it. It can also rebuild an outdoor track you already have: a new lap on its ground, among its scenery, beside the original.
  It can also build on [the real ground of a place in the United States](#real-places), with the real jumps that stand on it.
- **tune-track** turns feedback like "can't skim the whoops" into the right change.
- **measure-tracks** reads jumps and whoops off the tracks you already have, and `compare` says how much alike two tracks ride.

To see a track without opening the game, ask for a preview. It draws the height map with its decals and props on, in the track's own light or under a low sun that brings out the jumps, for a track you are building or any you have installed: the whole map from above, the whole lap from one side, or a close-up of any spot. Shadows of trees, banners and other objects are left out.

Or ask to fly around it: that opens a window with the same view of the track, where you go anywhere, jump along the lap and switch the low sun and the props on and off. Its play button rides the lap for you at a race pace, over the jumps as they would throw you. C saves a screenshot to your Pictures folder, and V saves a video of the whole lap to your Videos folder while you go on looking around. Or ask for a video of a lap, or of some seconds of it. The window loads the track again after every rebuild. All of this uses the graphics card. Without one that can, previews are still drawn, only slower, but there is no window and no video.

![The window riding a lap of an outdoor track: buttons for the views, props and low sun at the top, the lap's hills to drag along at the bottom](viewer/window.jpg)

Sizes come from measuring real tracks, and every build is checked for blocked lanes, missing files, steps in the ground and whoops too steep to skim.

## Real places

Ask for a track at a real place, such as "build Spring Creek in Millville, Minnesota from its real heights". It fetches the U.S. Geological Survey's height data for that spot and builds on it at true scale, in feet.

![Spring Creek twice from above: the surveyed ground in grey, and the track built on it, with the same lanes, hills and jumps](docs/img/real-ground.jpg)

*Left, the ground as surveyed. Right, the track built on it, with dirt, trees and a start added.*

1. It saves the ground, with a shaded picture and an aerial photo of it.
2. The assistant traces the lap over those pictures, or you do.
3. It finds the real jumps along the lap, sharpens them and writes them into the track file. From there they are like any others, so "make that table longer" works on them too.

Hills, banks and berms stay as they were measured. On the Spring Creek above, the middle of the lane is typically within half a foot of the survey, and 3.2 ft off at the worst spot.

What to know first:

- **United States only.** Jumps show only where the survey has heights about 1 m apart; `grab` says whether they are. Elsewhere the hills are real, and the jumps are laid out by hand.
- **It is the track as it was when it was surveyed**, which can be years ago.
- **Lips are an estimate.** Heights 1 m apart blur a sharp edge, so how sharp it was is worked out, not measured.
- **The lap is traced, not known.** Check that it goes the way the real one does.
- **Trees, banners and dirt are the plugin's own scenery**, not the place's.

## Needs

- Windows with MX Simulator
- Python 3 with `numpy`, `scipy`, `pillow` and `PyYAML`: `py -3 -m pip install numpy scipy pillow PyYAML`
- For a real place, an internet connection while its ground is fetched. No account or key.

The stadium, blocks, gates, trees, dirt and sky its tracks use come with it, and every build copies what it uses into the track, so neither you nor anyone riding yours needs another track installed. You can [use the scenery of a track you have](mx-track-builder/references/packs.md) instead.

That scenery is other people's work: [whose it is](mx-track-builder/assets/CREDITS.md). Ask its makers before releasing a track that uses it.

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

The download is about 230 MB, nearly all of it scenery. Claude Code gives up on one after two minutes; on a slow connection, set the environment variable `CLAUDE_CODE_PLUGIN_GIT_TIMEOUT_MS` to `600000` first, which allows ten.

## Without an assistant

From the inner `mx-track-builder` folder:

```
python scripts/mxs.py build examples/outdoor.yaml --out .
python scripts/mxs.py preview examples/outdoor.yaml --out .
python scripts/mxs.py fly examples/outdoor.yaml --out .
python scripts/mxs.py install examples/outdoor.yaml --out .
python scripts/mxs.py loadtest examples/outdoor.yaml
```

For a real place, `grab` its ground by latitude and longitude:

```
python scripts/mxs.py grab 44.30062 -92.26254 --name SpringCreek
```

Trace the lap in a track file beside it, as a `line` with `real: SpringCreek_ground.npz` ([how](mx-track-builder/references/track-file.md#outdoor-real-a-real-place)). Draw it over the ground to see that it keeps to the lane, then have its jumps read into a new file, which builds like any other:

```
python scripts/mxs.py straights MyTrack.yaml --picture lap.png
python scripts/mxs.py jumps MyTrack.yaml --into MyTrack2.yaml
```

`preview`, `fly` and `video` also take the name of any installed track:

```
python scripts/mxs.py preview NAME --view above south 1200 --low-sun
python scripts/mxs.py fly NAME --play
python scripts/mxs.py video NAME
python scripts/mxs.py video NAME --at 1200 --seconds 20
```

A `--view` is `above`, a side (`south`, `west`, `north` or `east`) or feet into the lap. `--low-sun` works with all three. `video` saves the whole lap as an MP4 unless `--at` and `--seconds` pick a part; it is 1920 pixels wide and about 2 MB a second, and `--width 1280` makes it smaller. Pictures and videos go into the current folder, or the one `--out` names.

Every field is described in [track-file.md](mx-track-builder/references/track-file.md).

Tests: `python -m unittest discover -s tests`, also from the inner folder. After changing a file in `packs`, run `python tools/collect_scenery.py` from the outer folder, with the source tracks installed, to refresh `assets`. The window is a small Rust program: its source is in `viewer`, and after changing it, `python tools/build_viewer.py` puts a new `mxs-view.exe` in the plugin's `bin`.

## Version 2

Version 2 is a rewrite and does not read version 1 track files. Version 1 is in this repository's history.

## License

[MIT](LICENSE). It covers the plugin itself, not the models, textures and other files in [`mx-track-builder/assets`](mx-track-builder/assets/CREDITS.md), which belong to their makers.

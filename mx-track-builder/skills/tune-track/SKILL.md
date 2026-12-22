---
name: tune-track
description: Use when a rider gives feedback on an MX Simulator track built with this plugin, such as "can't skim the whoops", "too much lip", "that single is too steep", "overjumping the landing", "too far apart", "needs adjusted", or asks to make an obstacle bigger, smaller, taller, smoother, closer or longer.
---

# Tune a track from rider feedback

The rider knows what went wrong; their words rarely say which dimension caused it. Find out what they want the bike to **do**, then change the one measurement that controls it.

## First: is it clear what they want the bike to do?

| They said | Do |
|---|---|
| A direction and a thing ("lip is too much", "add two whoops", "table needs to be taller") | Make the change |
| A goal ("can't skim them", "can't clear it", "keep casing") | Look it up below and make the change |
| Only that it is wrong ("whoops need adjusted", "spacing feels off") | Ask one question before touching the file |

For whoops, that question is: do you want to skim across the top, or jump through them, and what happens now: front end drops in, or kicked up? "Too easy" and "spacing feels off" each have two opposite fixes. Guessing the direction costs the rider a wasted session.

## What to change

Run `straights T.yaml` first for current sizes (see the `build-track` skill for running the tool).

| Feedback | Likely cause | First step |
|---|---|---|
| Can't skim whoops, front drops in | Peak-to-gap slope too steep | Lower `height` until `check` reports 14 to 17 deg; keep `spacing` |
| Whoops too far apart | Spacing | `spacing` down 2 to 3 ft, **and** lower `height` to hold the same angle |
| Whoops boring once they skim | Too shallow | `height` up 0.2 ft |
| Not enough speed for whoops | Run-up | Move the set further from the corner, or cut one |
| Too much lip, kicks the rear | Lip angle | `lip` down by a third to a half |
| Needs more lip or pop | Lip angle | `lip` up 3 to 4 deg |
| Too steep | Face angle | `up` down 4 to 6 deg |
| Too big | Height | `height` down a fifth; a set-up bump before a big jump can drop by half |
| Coming up short, casing | Gap too long | Landing 5 to 8 ft closer |
| Overjumping | Gap too short for the speed | Landing 5 to 8 ft further, or a longer `ease_out` |
| Doubles or triples too close together | `gap` too short | `gap` up 10 to 15 ft on a double, 20 on a triple, shortest ones first |
| Flat spot on top, jumps feel square | `top` too short for the height, or a deck where a jump was meant | `top` up 2 to 4 ft; use `table`, not a `stepdeck`, in a rhythm |
| Rough between jumps | Odd flat pockets, or a run-out that stops short | Use `rhythm` with `gap` 0 to 4; `ease_out` up 3 ft |
| Jumps look pasted on (outdoor) | Faces too steep for the height | `up` and `down` down 3 to 4 deg, `ease_in` and `ease_out` up 4 ft |
| Can't settle before the corner | No braking room | Drop or move the last feature |

Override one obstacle in place, leaving the others alone: `{shape: single, at: 6, height: 2.0, up: 13}`. Changing the preset under `shapes:` changes every one of them.

## Then

1. Change only what the feedback covers. Resizing a feature moves its crest and end, so re-read `straights` and shift its neighbours to keep their gaps.
2. `build`, fix any `PROBLEM`, and look at each spot you changed with `preview T.yaml --view FEET`. Then install, verify and load-test as in `build-track`.
3. Report a small before/after table in feet and degrees, anything else that moved as a result, and what to try if it still isn't right. Say it is built and measured; whether it rides right is theirs to call.

If a second change to the same obstacle misses, stop adjusting by feel. Measure that obstacle on tracks they ride often (`survey --limit 15`, `measure NAME`) and compare. That is how unskimmable whoops turned out to be steeper than all 61 sets measured.

//! The models and flat pictures that stand on a track: its `statues`, `billboards` and the gates in `timing_gates`.
//! `mxslib/props.py` does the same, and is what this is checked against.
use std::collections::HashMap;

use bytemuck::{Pod, Zeroable};
use glam::Vec3;
use rayon::prelude::*;

use crate::track::{pictures, re, Finder, Pic};

const PIXELS: u64 = 180_000_000; // of their pictures on the graphics card at once
const SIDE: u32 = 2048; // the most a picture is drawn with
pub const BIG: f32 = 150.0; // feet across: a building you can be inside

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
pub struct Corner {
    pub at: [f32; 3],
    pub out: [f32; 3], // which way its surface faces
    pub uv: [f32; 2],
}

pub struct Model {
    pub levels: Vec<(f32, std::ops::Range<u32>)>, // from how many feet away, and which corners: finest first
    pub middle: Vec3,
    pub reach: f32,
    pub top: f32,
    pub big: bool,
}

pub struct Prop {
    pub at: Vec3,
    pub turn: f32,
    pub side: Vec3, // which ways its own right and up point
    pub up: Vec3,
    pub model: usize,
    pub pic: usize,
}

/// A flat picture that always turns to you.
pub struct Board {
    pub at: Vec3, // the middle of its foot
    pub wide: f32,
    pub high: f32,
    pub tint: [u8; 4],
    pub pic: usize,
}

#[derive(Default)]
pub struct Props {
    pub corners: Vec<Corner>,
    pub index: Vec<u32>,
    pub models: Vec<Model>, // the first is a billboard's flat square
    pub props: Vec<Prop>,
    pub boards: Vec<Board>,
    pub pics: Vec<Pic>,
    pub repeat: Vec<bool>, // which pictures go on past their edges
    pub lost: Vec<(String, usize)>,
}

impl Prop {
    /// Stands it on the ground, leaned with it as the game does: by how much it rises over the next foot east and south.
    /// Its right stays over the way it would point on level ground.
    pub fn stand(&mut self, ground: impl Fn(f32, f32) -> f32) {
        let Vec3 { x, z, .. } = self.at;
        let here = ground(x, z);
        let (sin, cos) = self.turn.sin_cos();
        self.up = Vec3::new(here - ground(x + 1.0, z), 1.0, here - ground(x, z + 1.0)).normalize();
        self.side = self.up.cross(Vec3::new(cos, 0.0, -sin).cross(self.up).normalize());
        self.at.y += here; // heights are given from the ground, straight up
    }
}

/// Whether a picture goes on past its edges, by the name the prop gives it. Else its edge does.
fn repeats(name: &str) -> bool {
    name.rsplit_once('.').map_or(name, |n| n.0).ends_with("-repeat")
}

type Mesh = (Vec<Corner>, Vec<u32>);

/// A model: `JM1`, a line about its shine, how many corners and triangles, then those. `JM2` has several with names.
fn model(data: &[u8]) -> Option<Mesh> {
    let mut words = data.split(|b| b.is_ascii_whitespace()).filter(|w| !w.is_empty()).map(|w| std::str::from_utf8(w).unwrap_or(""));
    let (parts, each) = match words.next()? {
        "JM1" => (1, 8),
        "JM2" => (words.next()?.parse().ok()?, 9),
        _ => return None,
    };
    let (mut corners, mut index) = (Vec::new(), Vec::new());
    for _ in 0..parts {
        for _ in 0..if each == 9 { 6 } else { 5 } {
            words.next()?;
        }
        let (n, faces): (usize, usize) = (words.next()?.parse().ok()?, words.next()?.parse().ok()?);
        let first = corners.len() as u32;
        for _ in 0..n {
            let mut v = [0f32; 9];
            for q in &mut v[..each] {
                *q = words.next()?.parse().ok()?;
            }
            corners.push(Corner { at: [v[0], v[1], v[2]], out: [v[3], v[4], v[5]], uv: [v[6], 1.0 - v[7]] }); // counted from the bottom of the picture
        }
        for _ in 0..3 * faces {
            let k: u32 = words.next()?.parse().ok()?;
            if k as usize >= n {
                return None;
            }
            index.push(first + k);
        }
    }
    Some((corners, index))
}

/// The picture that stands for an animated one: its first, or the last of a slow change.
fn still(f: &Finder, name: &str) -> String {
    let kind = name.rsplit('.').next().unwrap_or("").to_lowercase();
    if kind != "seq" && kind != "sec" {
        return name.into();
    }
    let text = String::from_utf8_lossy(&f.bytes(name).unwrap_or_default()).into_owned();
    let all: Vec<_> = re(r"(?m)^\s*\w+\s+@(\S+)").captures_iter(&text).map(|c| c[1].to_string()).collect();
    if kind == "seq" { all.first() } else { all.last() }.cloned().unwrap_or(name.into())
}

struct Names(Vec<String>, HashMap<String, usize>);

impl Names {
    fn of(&mut self, n: &str) -> usize {
        if let Some(&k) = self.1.get(n) {
            return k;
        }
        self.1.insert(n.into(), self.0.len());
        self.0.push(n.into());
        self.0.len() - 1
    }
}

impl Props {
    pub fn load(f: &Finder, statues: &str, boards: &str, gates: &str) -> Props {
        let spot = r"(?m)^[^\S\n]*\[[^\S\n]*(\S+)[^\S\n]+(\S+)[^\S\n]+(\S+?)[^\S\n]*\][^\S\n]+(\S+)[^\S\n]+";
        let gates = gates.split("checkpoints").next().unwrap_or("");
        let numbers = |c: &regex::Captures| -> Option<[f32; 4]> {
            let v: Vec<f32> = (1..5).filter_map(|i| c[i].parse().ok()).filter(|v: &f32| v.is_finite()).collect();
            v.try_into().ok()
        };
        let (mut models, mut pics) = (Names(vec![], HashMap::new()), Names(vec!["null".into()], HashMap::from([("null".into(), 0)])));
        let mut out = Props::default();
        let row = re(&format!(r"{spot}@(\S+)[^\S\n]+(?:@(\S+)|null)"));
        for c in row.captures_iter(statues).chain(row.captures_iter(gates)) {
            let Some([x, y, z, turn]) = numbers(&c) else { continue };
            out.props.push(Prop { at: Vec3::new(x, y, z), turn, side: Vec3::X, up: Vec3::Y, model: models.of(&c[5]) + 1, pic: pics.of(c.get(6).map_or("null", |m| m.as_str())) });
        }
        for c in re(&format!(r"{spot}(\S+)[^\S\n]+(?:#([0-9a-fA-F]{{6}})\w*#)?@(\S+)")).captures_iter(boards) {
            let (Some([x, y, z, high]), Ok(wider)) = (numbers(&c), c[5].parse::<f32>()) else { continue };
            let tint = c.get(6).and_then(|t| u32::from_str_radix(t.as_str(), 16).ok()).unwrap_or(0xffffff);
            out.boards.push(Board { at: Vec3::new(x, y, z), wide: high * wider, high, tint: [(tint >> 16) as u8, (tint >> 8) as u8, tint as u8, 255], pic: pics.of(&c[7]) });
        }

        let (read, seen) = rayon::join(
            || models.0.par_iter().map(|n| {
                let mut all = vec![(0.0, model(&f.bytes(n)?)?)];
                for (from, data) in f.levels(n) {
                    all.extend(model(&data).map(|m| (from, m)));
                }
                Some(all)
            }).collect::<Vec<Option<Vec<(f32, Mesh)>>>>(),
            || {
                let files: Vec<String> = pics.0.iter().map(|n| still(f, n)).collect();
                let repeat = pics.0.iter().map(|n| repeats(n)).collect();
                (pictures(f, &files, |_, w, h| w.max(h).div_ceil(SIDE).next_power_of_two(), PIXELS), repeat)
            });
        let mut seen: (Vec<Option<Pic>>, Vec<bool>) = seen;
        seen.0[0] = Some(Pic::dot([255; 4]));

        // a flat square, one foot each way, standing on the ground
        let flat = [([-0.5, 0.0], [0.0, 1.0]), ([0.5, 0.0], [1.0, 1.0]), ([0.5, 1.0], [1.0, 0.0]), ([-0.5, 1.0], [0.0, 0.0])]
            .map(|([x, y], uv)| Corner { at: [x, y, 0.0], out: [0.0, 1.0, 0.0], uv }).to_vec();
        let mut lost: HashMap<&str, usize> = HashMap::new();
        for m in std::iter::once(Some(vec![(0.0, (flat, vec![0, 1, 2, 0, 2, 3]))])).chain(read.iter().cloned()) {
            let (mut lo, mut hi, mut levels) = (Vec3::MAX, Vec3::MIN, Vec::new());
            for (from, (corners, index)) in m.into_iter().flatten() {
                if from == 0.0 {
                    for c in &corners {
                        (lo, hi) = (lo.min(c.at.into()), hi.max(c.at.into()));
                    }
                }
                let (base, first) = (out.corners.len() as u32, out.index.len() as u32);
                out.corners.extend(corners);
                out.index.extend(index.iter().map(|k| k + base));
                levels.push((from, first..out.index.len() as u32));
            }
            if lo.x > hi.x {
                (lo, hi) = (Vec3::ZERO, Vec3::ZERO);
            }
            out.models.push(Model { levels, middle: (lo + hi) / 2.0, reach: (hi - lo).length() / 2.0, top: hi.y, big: (hi - lo).x.max((hi - lo).z) > BIG });
        }
        for p in &out.props {
            if read[p.model - 1].is_none() {
                *lost.entry(&models.0[p.model - 1]).or_default() += 1;
            } else if seen.0[p.pic].is_none() {
                *lost.entry(&pics.0[p.pic]).or_default() += 1;
            }
        }
        for b in out.boards.iter().filter(|b| seen.0[b.pic].is_none()) {
            *lost.entry(&pics.0[b.pic]).or_default() += 1;
        }
        // a name without a folder is one of the game's own files, which are locked away inside it
        out.lost = lost.into_iter().filter(|(n, _)| n.contains('/')).map(|(n, k)| (n.to_string(), k)).collect();
        out.lost.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
        out.props.retain(|p| read[p.model - 1].is_some() && seen.0[p.pic].is_some());
        out.boards.retain(|b| seen.0[b.pic].is_some() && b.high > 0.0 && b.wide > 0.0);
        out.repeat = seen.1;
        out.pics = seen.0.into_iter().map(|p| p.unwrap_or(Pic::dot([0; 4]))).collect();
        out
    }
}

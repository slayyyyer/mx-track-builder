//! Reads a track folder. It only ever reads: nothing here opens a file for writing.
//! Everything follows `mxslib/preview.py`, which is what this is checked against.
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Cursor, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use glam::{DVec2, DVec3};
use image::{DynamicImage, ImageFormat, ImageReader};
use rayon::prelude::*;
use regex::Regex;

use crate::props::Props;

pub const FINEST: f64 = 18.6; // pixels a foot in the finest painting of the ground
pub const BACKDROP: [u8; 4] = [28, 30, 34, 255];
const MOST_PIXELS: u64 = 300_000_000; // of decal pictures on the graphics card at once: 1.2 GB, before smaller copies
const LOW_SUN: [[f32; 3]; 3] = [[-1.4, 0.85, -1.5], [1.4; 3], [0.3; 3]];
/// What a track is made of, as far as it is drawn. A change to any of these, or to a picture beside them, is a change to it.
const PARTS: [&str; 9] = ["terrain.hf", "terrain.png", "timing_gates", "decals", "lighting", "tileinfo", "tilemap", "statues", "billboards"];

pub type Res<T> = Result<T, String>;

/// Premultiplied, 8 bits a channel.
pub struct Pic {
    pub w: u32,
    pub h: u32,
    pub px: Vec<u8>,
}

impl Pic {
    pub fn dot(c: [u8; 4]) -> Pic {
        Pic { w: 1, h: 1, px: c.to_vec() }
    }
}

pub struct Decal {
    pub x: f32,
    pub z: f32,
    pub turn: f32,
    pub high: f32,
    pub wide: f32,
    pub pic: usize,
}

pub struct Track {
    pub name: String,
    pub n: usize,
    pub h: Vec<f32>,
    pub scale: f64,
    pub world: f64,
    pub decals: Vec<Decal>, // in the order they are laid
    pub pics: Vec<Pic>,
    pub bare: Pic,         // one pixel for each cell of the tilemap
    pub sun: [[f32; 3]; 3], // which way it is, its colour, the shade's
    pub sky: [Option<Pic>; 4], // north, east, south, west
    pub lap: Option<Vec<DVec2>>,
    pub about: Vec<DVec2>, // what a view of the whole lap has to hold
    pub props: Props,
    pub lost: Vec<(String, usize)>, // missing pictures, and how many decals wanted each
}

/// Where a file is: on its own, or inside a track archive, which is read in place and never unpacked.
enum Place {
    File(PathBuf),
    Inside(PathBuf, u64, u64),
}

type Archive = HashMap<String, (u64, u64)>;

pub struct Finder {
    dir: PathBuf,
    name: String,
    game: PathBuf,
    archives: Mutex<HashMap<String, Option<(PathBuf, Archive)>>>,
    listed: Mutex<HashMap<PathBuf, Vec<String>>>,
}

fn full(p: &Path) -> String {
    std::path::absolute(p).unwrap_or_else(|_| p.into()).to_string_lossy().to_lowercase()
}

impl Finder {
    /// Whether `@track/...` means the folder being drawn: its own name, or a copy kept elsewhere as NAME_something.
    fn own(&self, track: &str) -> bool {
        let (name, track) = (self.name.to_lowercase(), track.to_lowercase());
        if name == track {
            return true;
        }
        let away = self.dir.parent().map(full) != Some(full(&self.game));
        away && name.strip_prefix(&track).and_then(|r| r.chars().next()).is_some_and(|c| !c.is_ascii_alphanumeric())
    }

    /// An archive that stands in for an installed folder: there is no folder, or only recorded laps in it.
    fn archive(&self, track: &str) -> Option<(PathBuf, Archive)> {
        let saf = self.game.join(format!("{track}.saf"));
        if !saf.is_file() {
            return None;
        }
        if let Ok(rows) = std::fs::read_dir(self.game.join(track)) {
            if rows.flatten().any(|e| !e.file_name().to_string_lossy().to_lowercase().ends_with(".mxdemo")) {
                return None;
            }
        }
        let mut f = BufReader::new(std::fs::File::open(&saf).ok()?);
        let (mut rows, mut line) = (Vec::new(), Vec::new());
        loop {
            line.clear();
            if f.read_until(b'\n', &mut line).ok()? == 0 || rows.len() > 100_000 {
                return None;
            }
            let text: String = line.iter().map(|&b| b as char).collect();
            if text.trim() == "-" {
                break;
            }
            let (size, name) = text.trim_end_matches(['\r', '\n']).split_once(' ')?;
            rows.push((size.parse::<u64>().ok()?, name.replace('\\', "/").to_lowercase()));
        }
        let mut at = f.stream_position().ok()?;
        let mut all = Archive::new();
        for (size, name) in rows {
            all.insert(name, (at, size));
            at = at.checked_add(size)?;
        }
        Some((saf, all))
    }

    fn find(&self, name: &str) -> Option<Place> {
        let name = name.replace('\\', "/");
        let file = |p: PathBuf| p.is_file().then_some(Place::File(p));
        let Some((track, path)) = name.split_once('/').filter(|(_, p)| !p.is_empty()) else {
            return file(self.game.join(name.trim_end_matches('/')));
        };
        if self.own(track) {
            if let Some(p) = file(self.dir.join(path)) {
                return Some(p);
            }
        }
        let mut kept = self.archives.lock().unwrap();
        if let Some((saf, all)) = kept.entry(track.to_lowercase()).or_insert_with(|| self.archive(track)) {
            let path = path.to_lowercase();
            let got = all.get(&format!("{}/{path}", track.to_lowercase())).or_else(|| all.get(&path));
            if let Some(&(at, size)) = got {
                return Some(Place::Inside(saf.clone(), at, size));
            }
        } else if let Some(p) = file(self.game.join(track).join(path)) {
            return Some(p);
        }
        drop(kept);
        file(self.dir.join(path))
    }

    /// The simpler models beside `name.jm`, `name_lodN.jm`, and from how far away each is drawn: 2 to the N feet.
    pub fn levels(&self, name: &str) -> Vec<(f32, Vec<u8>)> {
        let Some(stem) = name.len().checked_sub(3).and_then(|n| name.get(..n)) else { return vec![] };
        let file = stem.replace('\\', "/").rsplit('/').next().unwrap_or("").to_lowercase() + "_lod";
        let files: Vec<String> = match self.find(name) {
            Some(Place::File(p)) => {
                let dir = p.parent().unwrap().to_path_buf();
                self.listed.lock().unwrap().entry(dir.clone()).or_insert_with(|| {
                    let all = std::fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.file_name().to_string_lossy().to_lowercase());
                    all.filter(|n| n.contains("_lod")).collect()
                }).clone()
            }
            Some(Place::Inside(..)) => {
                let track = name.split(['/', '\\']).next().unwrap_or("").to_lowercase();
                let kept = self.archives.lock().unwrap();
                kept.get(&track).into_iter().flatten().flat_map(|a| a.1.keys()).filter_map(|k| k.rsplit('/').next()).filter(|n| n.contains("_lod")).map(String::from).collect()
            }
            None => vec![],
        };
        let mut out: Vec<(f32, Vec<u8>)> = files.iter().filter_map(|n| {
            let far = n.strip_prefix(&file)?.strip_suffix(".jm")?;
            Some((2f32.powf(far.parse().ok()?), self.bytes(&format!("{stem}_lod{far}.jm"))?))
        }).collect();
        out.sort_by(|a, b| a.0.total_cmp(&b.0));
        out.dedup_by_key(|l| l.0);
        out
    }

    pub fn bytes(&self, name: &str) -> Option<Vec<u8>> {
        match self.find(name)? {
            Place::File(p) => std::fs::read(p).ok(),
            Place::Inside(p, at, size) => {
                let mut f = std::fs::File::open(p).ok()?;
                f.seek(SeekFrom::Start(at)).ok()?;
                let mut out = Vec::new();
                f.take(size).read_to_end(&mut out).ok()?;
                Some(out)
            }
        }
    }

    fn picture(&self, name: &str) -> Option<DynamicImage> {
        decode(&self.bytes(name)?, name)
    }
}

fn reader<'a>(data: &'a [u8], name: &str) -> Option<ImageReader<Cursor<&'a [u8]>>> {
    let mut r = ImageReader::new(Cursor::new(data)).with_guessed_format().ok()?;
    if r.format().is_none() {
        r.set_format(ImageFormat::from_path(name).ok()?);
    }
    r.no_limits();
    Some(r)
}

fn decode(data: &[u8], name: &str) -> Option<DynamicImage> {
    reader(data, name)?.decode().ok()
}

/// Colours multiplied by how solid they are, which is how they are averaged and laid.
fn premultiplied(im: DynamicImage) -> Pic {
    let im = im.into_rgba8();
    let (w, h) = im.dimensions();
    let mut px = im.into_raw();
    px.par_chunks_mut(1 << 16).for_each(|c| {
        for p in c.chunks_exact_mut(4) {
            let a = p[3] as u32;
            if a < 255 {
                for v in &mut p[..3] {
                    *v = ((*v as u32 * a + 127) / 255) as u8;
                }
            }
        }
    });
    Pic { w, h, px }
}

/// A picture made `by` times smaller each way, every pixel the average of those it replaces.
pub fn reduce(p: Pic, by: u32) -> Pic {
    if by <= 1 {
        return p;
    }
    let (w, h) = (p.w.div_ceil(by), p.h.div_ceil(by));
    let mut px = vec![0u8; (w * h * 4) as usize];
    px.par_chunks_mut((w * 4) as usize).enumerate().for_each(|(j, row)| {
        let (y0, y1) = (j as u32 * by, ((j as u32 + 1) * by).min(p.h));
        for (i, out) in row.chunks_exact_mut(4).enumerate() {
            let (x0, x1) = (i as u32 * by, ((i as u32 + 1) * by).min(p.w));
            let mut sum = [0u32; 4];
            for y in y0..y1 {
                let a = ((y * p.w + x0) * 4) as usize;
                for q in p.px[a..a + ((x1 - x0) * 4) as usize].chunks_exact(4) {
                    for (s, &v) in sum.iter_mut().zip(q) {
                        *s += v as u32;
                    }
                }
            }
            let n = (x1 - x0) * (y1 - y0);
            for (o, s) in out.iter_mut().zip(sum) {
                *o = ((s + n / 2) / n) as u8;
            }
        }
    });
    Pic { w, h, px }
}

pub fn re(s: &str) -> Regex {
    Regex::new(s).unwrap()
}

fn numbers(s: &str) -> Option<Vec<f64>> {
    re(r"[-+0-9.eE]+").find_iter(s).map(|m| m.as_str().parse().ok()).collect()
}

/// The lap through its checkpoints, a point every foot, and where the starting gates are.
fn timing(text: &str) -> (Option<Vec<DVec2>>, Vec<DVec2>) {
    let mut parts: HashMap<&str, &str> = HashMap::new();
    let heads: Vec<_> = re(r"(startinggate|checkpoints|firstlap|normallap)\s*:").captures_iter(text)
        .map(|c| (c.get(0).unwrap().range(), c.get(1).unwrap().as_str())).collect();
    for (i, (at, key)) in heads.iter().enumerate() {
        parts.insert(key, &text[at.end..heads.get(i + 1).map_or(text.len(), |h| h.0.start)]);
    }
    let part = |k: &str| parts.get(k).copied().unwrap_or("");
    let gates = part("startinggate").lines().filter(|l| l.trim_start().starts_with('['))
        .filter_map(|l| numbers(l.split(']').next()?)).filter(|g| g.len() >= 3).map(|g| DVec2::new(g[0], g[2])).collect();
    (lap(part("checkpoints"), part("normallap")), gates)
}

fn lap(checkpoints: &str, order: &str) -> Option<Vec<DVec2>> {
    let num = re(r"[-+0-9.eE]+");
    let rows: Vec<Vec<f64>> = checkpoints.lines().filter(|l| num.find_iter(l).count() >= 7)
        .map(|l| num.find_iter(l).take(7).map(|m| m.as_str().parse().ok()).collect()).collect::<Option<_>>()?;
    let mut g = Vec::new();
    for k in order.split_whitespace() {
        let r = rows.get(k.parse::<usize>().ok()?)?;
        g.push((DVec2::new(r[1], r[3]), DVec2::new(r[4], r[6]) / r[0]));
    }
    let mut raw = Vec::new();
    for (i, &(a, u)) in g.iter().enumerate() {
        let (b, v) = g[(i + 1) % g.len()];
        let l = (b - a).length();
        let n = ((l / 2.0) as usize).max(4);
        for k in 0..n {
            let q = k as f64 / n as f64;
            let (q2, q3) = (q * q, q * q * q);
            raw.push((2.0 * q3 - 3.0 * q2 + 1.0) * a + (q3 - 2.0 * q2 + q) * u * l + (3.0 * q2 - 2.0 * q3) * b + (q3 - q2) * v * l);
        }
    }
    let mut p = vec![*raw.first()?];
    p.extend(raw.windows(2).filter(|w| (w[1] - w[0]).length() > 0.05).map(|w| w[1]));
    let mut s = vec![0.0];
    for w in p.windows(2) {
        s.push(s[s.len() - 1] + (w[1] - w[0]).length());
    }
    let (end, mut out, mut i) = (s[s.len() - 1], Vec::new(), 0);
    if !end.is_finite() || end > 1e6 {
        return None;
    }
    while (out.len() as f64) < end {
        let x = out.len() as f64;
        while i + 2 < s.len() && s[i + 1] < x {
            i += 1;
        }
        out.push(p[i].lerp(p[i + 1], (x - s[i]) / (s[i + 1] - s[i])));
    }
    (out.len() >= 2).then_some(out)
}

fn sun(text: &str) -> [[f32; 3]; 3] {
    let num = re(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?");
    [("sun_vector", [-1.0, 1.2, 1.0]), ("sun_color", [0.8, 0.78, 0.74]), ("ambient", [0.4, 0.4, 0.42])].map(|(key, usual)| {
        let v: Vec<f32> = re(&format!(r"(?m)^\s*{key}\b(.*)")).captures(text)
            .map(|c| num.find_iter(&c[1]).filter_map(|n| n.as_str().parse().ok()).collect()).unwrap_or_default();
        if v.len() >= 3 { [v[0], v[1], v[2]] } else { usual }
    })
}

fn heights(im: DynamicImage, lo: f64, hi: f64) -> (usize, usize, Vec<f32>) {
    let (w, h, k) = (im.width() as usize, im.height() as usize, im.color().channel_count() as usize);
    let of = |v: f64| (v * (hi - lo) + lo) as f32;
    let data = match im.color().bytes_per_pixel() as usize / k {
        1 => im.as_bytes().par_chunks_exact(k).map(|p| of(p[0] as f64 / 255.0)).collect(),
        2 => im.as_bytes().par_chunks_exact(2 * k).map(|p| of(u16::from_ne_bytes([p[0], p[1]]) as f64 / 65535.0)).collect(),
        _ => Vec::new(),
    };
    (w, h, data)
}

fn surfaces(f: &Finder, info: &str) -> Pic {
    let texture = re(r"(?m)^\s*texture\s+@(\S+)");
    let names: Vec<Option<String>> = info.split("addtile").map(|b| texture.captures(b).map(|c| c[1].to_string())).collect();
    let cells = std::fs::read(f.dir.join("tilemap")).ok().filter(|t| !t.is_empty()).unwrap_or(vec![0]);
    let n = cells.len().isqrt();
    let mut used = [false; 256];
    cells.iter().for_each(|&c| used[c as usize] = true);
    let colours: Vec<[u8; 4]> = (0..256usize).into_par_iter().map(|k| {
        if !used[k] {
            return [0; 4];
        }
        let name = names.get(k).cloned().flatten().unwrap_or("dirt.ppm".into());
        if let Some(im) = f.picture(&name) {
            let im = im.into_rgb8();
            let mut sum = [0u64; 3];
            for p in im.pixels() {
                (0..3).for_each(|i| sum[i] += p[i] as u64);
            }
            let m = (im.width() as u64 * im.height() as u64).max(1);
            let c = sum.map(|s| ((s + m / 2) / m) as u8);
            return [c[0], c[1], c[2], 255];
        }
        match name.split('.').next() {
            Some("grass") => [0x6d, 0x85, 0x40, 255],
            Some("muddywater") => [0x3e, 0x5e, 0x4b, 255],
            _ => [0x7c, 0x63, 0x51, 255],
        }
    }).collect();
    Pic { w: n as u32, h: n as u32, px: cells[..n * n].iter().flat_map(|&c| colours[c as usize]).collect() }
}

/// Pictures by name, each made smaller by at least what `less` says for its size, and all of them no more than `most`
/// pixels together.
pub fn pictures(f: &Finder, names: &[String], less: impl Fn(usize, u32, u32) -> u32, most: u64) -> Vec<Option<Pic>> {
    let sizes: Vec<Option<(u32, u32)>> = names.par_iter().map(|n| {
        // the first part of a file says how large its picture is, but some keep other things there
        let data = f.bytes(n)?;
        reader(&data, n)?.into_dimensions().ok()
    }).collect();
    let mut by: Vec<u32> = sizes.iter().enumerate().map(|(i, s)| s.map_or(1, |(w, h)| less(i, w, h))).collect();
    let cost = |i: usize, by: u32| sizes[i].map_or(0, |(w, h)| w.div_ceil(by) as u64 * h.div_ceil(by) as u64);
    while (0..names.len()).map(|i| cost(i, by[i])).sum::<u64>() > most {
        let big = (0..names.len()).max_by_key(|&i| cost(i, by[i])).unwrap();
        by[big] *= 2;
    }
    let pool = rayon::ThreadPoolBuilder::new().num_threads(4).build().unwrap(); // some are hundreds of megabytes
    pool.install(|| names.par_iter().zip(&by).with_max_len(1).map(|(n, &by)| Some(reduce(premultiplied(f.picture(n)?), by))).collect())
}

/// The decals and their pictures, each picture no finer than the closest view can show.
fn decals(f: &Finder, text: &str) -> (Vec<Decal>, Vec<Pic>, Vec<(String, usize)>) {
    let row = re(r"(?m)^[^\S\n]*\[[^\S\n]*(\S+)[^\S\n]+(\S+)[^\S\n]*\][^\S\n]+(\S+)[^\S\n]+(\S+)[^\S\n]+(\S+)[^\S\n]+@(\S+)");
    let (mut names, mut index, mut rows) = (Vec::<String>::new(), HashMap::<String, usize>::new(), Vec::new());
    for c in row.captures_iter(text) {
        let v: Vec<f32> = (1..6).filter_map(|i| c[i].parse().ok()).filter(|v: &f32| v.is_finite()).collect();
        let [x, z, turn, high, wider] = v[..] else { continue };
        let pic = *index.entry(c[6].to_string()).or_insert_with(|| {
            names.push(c[6].to_string());
            names.len() - 1
        });
        rows.push(Decal { x, z, turn, high, wide: high * wider, pic });
    }
    let mut area = vec![0f64; names.len()]; // of the largest decal with each picture, in the finest painting's pixels
    for d in rows.iter().filter(|d| d.high > 0.0 && d.wide > 0.0) {
        area[d.pic] = area[d.pic].max(d.high as f64 * d.wide as f64 * FINEST * FINEST);
    }
    let less = |i: usize, w: u32, h: u32| {
        let half = ((w as f64 * h as f64 / area[i].max(1.0)).log2() / 2.0).floor().clamp(0.0, 7.0) as u32;
        (1 << half).max(w.max(h).div_ceil(8192).next_power_of_two())
    };
    let pics = pictures(f, &names, less, MOST_PIXELS);
    let mut lost: Vec<(String, usize)> = names.iter().enumerate().filter(|(i, _)| pics[*i].is_none())
        .map(|(i, n)| (n.clone(), rows.iter().filter(|d| d.pic == i).count())).collect();
    lost.sort_by_key(|l| std::cmp::Reverse(l.1));
    rows.retain(|d| pics[d.pic].is_some() && d.high > 0.0 && d.wide > 0.0);
    (rows, pics.into_iter().map(|p| p.unwrap_or(Pic::dot([0; 4]))).collect(), lost)
}

/// When the files that make up the track last changed, to notice a rebuild.
pub fn stamp(dir: &Path) -> Vec<(String, u64, std::time::SystemTime)> {
    let mut out: Vec<_> = std::fs::read_dir(dir).into_iter().flatten().flatten().filter_map(|e| {
        let name = e.file_name().to_string_lossy().to_lowercase();
        let ours = PARTS.contains(&name.as_str()) || [".png", ".jpg", ".ppm", ".jm"].iter().any(|x| name.ends_with(x));
        let m = e.metadata().ok()?;
        ours.then(|| Some((name, m.len(), m.modified().ok()?)))?
    }).collect();
    out.sort();
    out
}

impl Track {
    pub fn load(dir: &Path, name: &str, game: &Path, props: bool) -> Res<Track> {
        let f = Finder { dir: dir.into(), name: name.into(), game: game.into(), archives: Default::default(), listed: Default::default() };
        let text = |n: &str| -> String {
            std::fs::read(dir.join(n)).map(|b| b.iter().map(|&c| c as char).collect()).unwrap_or_default()
        };
        for n in &PARTS[..3] {
            if !dir.join(n).is_file() {
                return Err(format!("cannot draw {name}: there is no {n} in {}", dir.display()));
            }
        }
        let hf: Vec<f64> = text("terrain.hf").split_whitespace().skip(1).take(3).filter_map(|v| v.parse().ok()).collect();
        let [scale, lo, hi] = hf[..] else { return Err("terrain.hf cannot be read".into()) };
        let light = text("lighting");
        let ground = || -> Res<(usize, Vec<f32>)> {
            let data = std::fs::read(dir.join("terrain.png")).map_err(|e| format!("terrain.png: {e}"))?;
            let (w, h, data) = heights(decode(&data, "terrain.png").ok_or("terrain.png cannot be read")?, lo, hi);
            if w != h || w < 2 || data.len() != w * h {
                return Err(format!("terrain.png is {w} by {h}, not a square height map"));
            }
            Ok((w, data))
        };
        let skies = || {
            let row = re(r"(?m)^\s*sky_([nesw])\s+@(\S+)");
            let mut sky = [None, None, None, None];
            for c in row.captures_iter(&light) {
                let i = "nesw".find(&c[1]).unwrap();
                if sky[i].is_none() {
                    sky[i] = f.picture(&c[2]).map(|im| {
                        let im = DynamicImage::ImageRgb8(im.into_rgb8()); // solid, whatever its fourth channel says
                        let by = im.width().max(im.height()).div_ceil(4096);
                        reduce(premultiplied(im), by)
                    });
                }
            }
            sky
        };
        let ((ground, (decals, pics, lost)), ((sky, bare), mut stands)) = rayon::join(
            || rayon::join(ground, || decals(&f, &text("decals"))),
            || rayon::join(|| rayon::join(skies, || surfaces(&f, &text("tileinfo"))), || {
                if props { Props::load(&f, &text("statues"), &text("billboards"), &text("timing_gates")) } else { Props::default() }
            }));
        let (n, h) = ground?;
        let world = (n - 1) as f64 * scale;
        let (lap, gates) = timing(&text("timing_gates"));
        let whole = vec![DVec2::ZERO, DVec2::new(world, 0.0), DVec2::splat(world), DVec2::new(0.0, world)];
        let inside = |p: &DVec2| p.x >= 0.0 && p.y >= 0.0 && p.x <= world && p.y <= world;
        let lap = lap.filter(|l| l.iter().chain(&gates).all(inside)); // some gates are left over from another track
        let about = lap.as_ref().map_or(whole, |l| {
            l.iter().chain(&gates).flat_map(|&p| [DVec2::X, -DVec2::X, DVec2::Y, -DVec2::Y]
                .map(|q| (p + 25.0 * q).clamp(DVec2::ZERO, DVec2::splat(world)))).collect()
        });
        let mut t = Track { name: name.into(), n, h, scale, world, decals, pics, bare, sun: sun(&light), sky, lap, about, props: Props::default(), lost };
        let ground = |x: f32, z: f32| t.floor(DVec2::new(x as f64, z as f64)) as f32;
        stands.props.iter_mut().for_each(|p| p.stand(ground));
        stands.boards.iter_mut().for_each(|b| b.at.y += ground(b.at.x, b.at.z));
        t.props = stands;
        Ok(t)
    }

    pub fn light(&self, low: bool) -> [[f32; 3]; 3] {
        if low { LOW_SUN } else { self.sun }
    }

    /// How squarely the ground faces the sun at every height: 1 straight on, 0 side on or turned away.
    pub fn facing(&self, low: bool) -> Vec<f32> {
        let (n, [x, y, z]) = (self.n, self.light(low)[0]);
        let (len, s) = ((x * x + y * y + z * z).sqrt(), self.scale as f32);
        let mut out = vec![0f32; n * n];
        out.par_chunks_mut(n).enumerate().for_each(|(i, row)| {
            let (a, b) = (i.saturating_sub(1), (i + 1).min(n - 1));
            for (j, o) in row.iter_mut().enumerate() {
                let (c, d) = (j.saturating_sub(1), (j + 1).min(n - 1));
                let gz = (self.h[b * n + j] - self.h[a * n + j]) / ((b - a) as f32 * s);
                let gx = (self.h[i * n + d] - self.h[i * n + c]) / ((d - c) as f32 * s);
                *o = ((-gx * x + y - gz * z) / (gx * gx + gz * gz + 1.0).sqrt() / len).clamp(0.0, 1.0);
            }
        });
        out
    }

    /// The cell a place is in, how far across and down it, and the heights at its corners.
    fn cell(&self, p: DVec2) -> (usize, usize, f64, f64, [f64; 4]) {
        let q = (p / self.scale).clamp(DVec2::ZERO, DVec2::splat(self.n as f64 - 1.01));
        let (i, j) = (q.y as usize, q.x as usize);
        let at = |i: usize, j: usize| self.h[i * self.n + j] as f64;
        (i, j, q.x - j as f64, q.y - i as f64, [at(i, j), at(i, j + 1), at(i + 1, j), at(i + 1, j + 1)])
    }

    pub fn height(&self, p: DVec2) -> f64 {
        let (_, _, u, v, [a, b, c, d]) = self.cell(p);
        (a * (1.0 - u) + b * u) * (1.0 - v) + (c * (1.0 - u) + d * u) * v
    }

    /// How high the ground is as the game has it: each cell in two triangles, cut corner to corner, every other one the
    /// other way. Props stand on this.
    pub fn floor(&self, p: DVec2) -> f64 {
        let (i, j, u, v, [a, b, c, d]) = self.cell(p);
        match ((i + j) % 2 == 0, u >= v, u + v <= 1.0) {
            (true, true, _) => a + (b - a) * u + (d - b) * v,
            (true, false, _) => a + (d - c) * u + (c - a) * v,
            (false, _, true) => a + (b - a) * u + (c - a) * v,
            _ => d + (c - d) * (1.0 - u) + (b - d) * (1.0 - v),
        }
    }
}

/// Where a picture is taken from. `yaw` is a compass way, 0 up the map and 90 right; `pitch` is down; all in degrees.
#[derive(Clone, Copy, Debug)]
pub struct Camera {
    pub eye: DVec3,
    pub yaw: f64,
    pub pitch: f64,
    pub fov: f64, // across
}

/// A picture `shape` times as wide as it is tall, and how much of its height is covered at the top and the bottom.
#[derive(Clone, Copy)]
pub struct Room {
    pub shape: f64,
    pub top: f64,
    pub bottom: f64,
}

pub const PICTURE: Room = Room { shape: 16.0 / 9.0, top: 0.0, bottom: 0.0 };

impl Room {
    fn tall(&self) -> f64 {
        (1.0 - self.top - self.bottom).max(0.2)
    }

    /// How far the middle of what is left lies above the picture's own, in halves of its width.
    fn middle(&self) -> f64 {
        (self.bottom - self.top) / self.shape
    }
}

impl Camera {
    /// Straight above the middle of the map, all of it in what room there is.
    pub fn above(t: &Track, room: Room) -> Camera {
        let (mid, fov) = (t.world / 2.0, 62f64);
        let k = (fov / 2.0).to_radians().tan();
        let up = (mid * room.shape / room.tall()).max(mid) / k * 1.04;
        let eye = DVec3::new(mid, up + t.height(DVec2::splat(mid)), mid + room.middle() * k * up);
        Camera { eye, yaw: 0.0, pitch: 90.0, fov }
    }

    pub fn axes(&self) -> (DVec3, DVec3, DVec3) {
        let (y, p) = (self.yaw.to_radians(), self.pitch.to_radians());
        let ahead = DVec3::new(y.sin() * p.cos(), -p.sin(), -y.cos() * p.cos());
        let right = DVec3::new(y.cos(), 0.0, y.sin());
        (ahead, right, right.cross(ahead))
    }

    /// Out over one side of the map, with the whole lap and the start in what room its picture has.
    pub fn side(t: &Track, yaw: f64, room: Room) -> Camera {
        let mut c = Camera { eye: DVec3::ZERO, yaw, pitch: 38.0, fov: 38.0 };
        let (ahead, right, up) = c.axes();
        let k = (c.fov.to_radians() / 2.0).tan();
        let pts: Vec<DVec3> = t.about.iter().map(|p| DVec3::new(p.x, t.height(*p), p.y)).collect();
        let lo = pts.iter().copied().reduce(DVec3::min).unwrap();
        let hi = pts.iter().copied().reduce(DVec3::max).unwrap();
        let (mut mid, mut back) = ((lo + hi) / 2.0, 2.0 * t.world);
        for _ in 0..40 {
            let (mut a, mut b) = (DVec2::INFINITY, DVec2::NEG_INFINITY);
            for &q in &pts {
                let v = q - mid + ahead * back;
                let s = DVec2::new(v.dot(right), v.dot(up)) / v.dot(ahead) / k;
                (a, b) = (a.min(s), b.max(s));
            }
            mid += (right * (a.x + b.x) + up * (a.y + b.y - 2.0 * room.middle())) / 2.0 * back * k;
            back *= ((b.x - a.x) / 2.0 / 0.93).max((b.y - a.y) / 2.0 * room.shape / room.tall() / 0.88);
        }
        c.eye = mid - ahead * back;
        c
    }

    /// 70 ft behind a place on the lap and 24 ft up, looking the way you ride. Also that place.
    pub fn spot(t: &Track, feet: f64) -> Res<(Camera, DVec2)> {
        let lap = t.lap.as_ref().ok_or(format!("{} has no lap through its gates to measure along", t.name))?;
        let n = lap.len();
        if !(feet >= 0.0 && feet < n as f64) {
            return Err(format!("the lap of {} is {n} ft long, so {feet} is not on it", t.name));
        }
        let i = feet as usize;
        let (p, d) = (lap[i], lap[(i + 8) % n] - lap[(i + n - 8 % n) % n]);
        let (q, low) = (p - d.normalize_or_zero() * 70.0, t.height(p));
        let y = low.max(t.height(q)) + 24.0;
        let pitch = ((y - low - 3.0) / 70.0).atan().to_degrees().min(60.0);
        Ok((Camera { eye: DVec3::new(q.x, y, q.y), yaw: d.x.atan2(-d.y).to_degrees(), pitch, fov: 62.0 }, p))
    }
}

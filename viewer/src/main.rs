//! Draws MX Simulator tracks on the graphics card. The plugin's `mxs.py` starts it; it can also be run by hand.
mod app;
mod gpu;
mod movie;
mod props;
mod ride;
mod track;
mod ui;

use std::path::PathBuf;
use std::time::Instant;

use gpu::{Gpu, Renderer};
use track::{Camera, Res, Track};

const HELP: &str = "mxs-view stills FOLDER --view VIEW PICTURE.jpg [--view ...] [--width 2048] [common]
mxs-view video FOLDER --to VIDEO.mp4 [--at FEET] [--seconds N] [--width 1920] [common]
mxs-view fly FOLDER [--at FEET] [--play] [--saves FOLDER] [common]
mxs-view speed FOLDER [common]
  VIEW is above, south, west, north, east, or feet into the lap
  common: --name NAME  what the track calls itself   --game FOLDER  where installed tracks are
          --no-props   leave out what stands on the ground
          --low-sun    light it from low in the north-west";

struct Args {
    folder: PathBuf,
    name: String,
    game: PathBuf,
    low: bool,
    views: Vec<(String, PathBuf)>,
    width: Option<u32>,
    to: Option<PathBuf>,
    seconds: Option<f64>,
    saves: Option<PathBuf>,
    at: Option<f64>,
    play: bool,
    props: bool,
}

fn args(mut a: impl Iterator<Item = String>) -> Res<(String, Args)> {
    let (what, folder) = (a.next().ok_or(HELP)?, PathBuf::from(a.next().ok_or(HELP)?));
    let game = std::env::var_os("MXS_DIR").filter(|d| !d.is_empty()).map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(std::env::var_os("LOCALAPPDATA").unwrap_or_default()).join("MX Simulator"));
    let name = folder.file_name().unwrap_or_default().to_string_lossy().into_owned();
    let mut out = Args { folder, name, game, low: false, views: vec![], width: None, to: None, seconds: None, saves: None, at: None, play: false, props: true };
    while let Some(k) = a.next() {
        let mut next = || a.next().ok_or(format!("{k} needs something after it"));
        match k.as_str() {
            "--name" => out.name = next()?,
            "--game" => out.game = next()?.into(),
            "--no-props" => out.props = false,
            "--play" => out.play = true,
            "--low-sun" => out.low = true,
            "--view" => out.views.push((next()?, next()?.into())),
            "--width" => out.width = Some(next()?.parse().ok().filter(|w| (16..=8192).contains(w)).ok_or("--width is a number from 16 to 8192")?),
            "--to" => out.to = Some(next()?.into()),
            "--saves" => out.saves = Some(next()?.into()),
            "--seconds" => out.seconds = Some(next()?.parse().ok().filter(|s| (0.1..=3600.0).contains(s)).ok_or("--seconds is a number from 0.1 to 3600")?),
            "--at" => out.at = Some(next()?.parse().map_err(|_| "--at is a number of feet")?),
            _ => return Err(format!("{k} is not something this knows\n{HELP}")),
        }
    }
    Ok((what, out))
}

pub fn side(name: &str) -> Option<f64> {
    Some(match name { "south" => 0.0, "west" => 90.0, "north" => 180.0, "east" => 270.0, _ => return None })
}

fn stills(a: Args) -> Res<()> {
    let start = Instant::now();
    let instance = wgpu::Instance::new(&Default::default());
    let (gpu, track) = rayon::join(|| Gpu::new(&instance, None), || Track::load(&a.folder, &a.name, &a.game, a.props));
    let (r, track) = (Renderer::new(gpu?, wgpu::TextureFormat::Rgba8Unorm, 1), track?);
    println!("on {}", r.gpu.name());
    let mut s = r.scene(track, a.low)?;
    println!("ready {:.2}", start.elapsed().as_secs_f64());
    let width = a.width.unwrap_or(2048);
    for (view, path) in &a.views {
        let camera = match (view.as_str(), side(view)) {
            ("above", _) => None,
            (_, Some(yaw)) => Some((Camera::side(&s.track, yaw, track::PICTURE), None)),
            _ => {
                let (c, at) = Camera::spot(&s.track, view.parse().map_err(|_| format!("no view called {view}"))?)?;
                Some((c, Some(at)))
            }
        };
        let tall = if camera.is_some() { width * 9 / 16 } else { width };
        let im = r.still(&mut s, camera, width, tall)?;
        let save = || -> Result<(), Box<dyn std::error::Error>> {
            if path.extension().is_some_and(|e| e == "png") {
                return Ok(im.save(path)?);
            }
            let f = std::io::BufWriter::new(std::fs::File::create(path)?);
            Ok(image::codecs::jpeg::JpegEncoder::new_with_quality(f, 90).encode_image(&im)?)
        };
        save().map_err(|e| format!("{}: {e}", path.display()))?;
        println!("picture {}", path.display());
    }
    for (name, n) in &s.track.lost {
        println!("lost {n} {name}");
    }
    for (name, n) in &s.track.props.lost {
        println!("gone {n} {name}");
    }
    println!("done {:.2}", start.elapsed().as_secs_f64());
    Ok(())
}

/// Rides the lap, or some seconds of it, into a video.
fn video(a: Args) -> Res<()> {
    let to = a.to.ok_or("video needs --to VIDEO.mp4")?;
    let w = a.width.unwrap_or(1920);
    if w % 32 != 0 || !(320..=3840).contains(&w) {
        return Err("a video's width is 320 to 3840 and a multiple of 32, such as 1280, 1920 or 2560".into());
    }
    let h = w * 9 / 16;
    let (gpu, track) = rayon::join(|| Gpu::new(&wgpu::Instance::new(&Default::default()), None), || Track::load(&a.folder, &a.name, &a.game, a.props));
    let r = Renderer::new(gpu?, wgpu::TextureFormat::Rgba8Unorm, 1);
    println!("on {}", r.gpu.name());
    let mut s = r.scene(track?, a.low)?;
    let ride = s.track.lap.as_ref().and_then(|l| ride::Ride::new(l, |p| s.track.height(p))).ok_or("it has no lap to ride")?;
    let (lap, start) = (ride.len() as f64, a.at.unwrap_or(0.0));
    if !(0.0..lap).contains(&start) {
        return Err(format!("the lap is {lap} ft long, so {start} is not on it"));
    }
    let (mut places, mut feet) = (Vec::new(), start);
    while a.seconds.map_or(feet < start + lap, |s| (places.len() as f64) < s * movie::RATE as f64) {
        places.push(feet);
        feet += ride.speed(feet) / movie::RATE as f64;
    }
    let part = movie::part(&to);
    let done = (|| {
        let mut m = movie::Movie::new(&part, w, h)?;
        let (mut n, mut said) = (0, usize::MAX);
        r.film(&mut s, places.iter().map(|&f| ride.camera(f)), w, h, |data, row| {
            m.add(data, row)?;
            n += 1;
            if n * 100 / places.len() != said {
                said = n * 100 / places.len();
                println!("at {said}");
            }
            Ok(())
        })?;
        m.finish()?;
        std::fs::rename(&part, &to).map_err(|e| format!("{}: {e}", to.display()))
    })();
    if done.is_err() {
        drop(std::fs::remove_file(&part));
    }
    done?;
    println!("video {:.1} {}", places.len() as f64 / movie::RATE as f64, to.display());
    Ok(())
}

/// Rides the lap without a window, a picture every 60th of a second, and says how long each took.
fn speed(a: Args) -> Res<()> {
    let gpu = Gpu::new(&wgpu::Instance::new(&Default::default()), None)?;
    println!("on {}", gpu.name());
    let r = Renderer::new(gpu, wgpu::TextureFormat::Bgra8Unorm, 4);
    let mut s = r.scene(Track::load(&a.folder, &a.name, &a.game, a.props)?, a.low)?;
    let (t, d) = (r.target(1920, 1080), &r.gpu.device);
    let to = d.create_texture(&wgpu::TextureDescriptor {
        label: None, size: wgpu::Extent3d { width: t.w, height: t.h, depth_or_array_layers: 1 }, mip_level_count: 1, sample_count: 1,
        dimension: wgpu::TextureDimension::D2, format: r.format, usage: wgpu::TextureUsages::RENDER_ATTACHMENT, view_formats: &[],
    }).create_view(&Default::default());
    let mut took = Vec::new();
    let ride = s.track.lap.as_ref().and_then(|l| ride::Ride::new(l, |p| s.track.height(p))).ok_or("it has no lap to ride")?;
    let mut feet = 0.0;
    while feet < ride.len() as f64 {
        let start = Instant::now();
        let c = ride.camera(feet);
        feet += ride.speed(feet) / 60.0;
        r.focus(&mut s, Some(gpu::ahead_of(&c)));
        let mut e = d.create_command_encoder(&Default::default());
        r.draw(&mut e, &s, Some(&c), true, &to, &t);
        r.gpu.queue.submit([e.finish()]);
        d.poll(wgpu::Maintain::Wait);
        took.push(start.elapsed().as_secs_f64() * 1e3);
    }
    let air = ride.air.iter().filter(|&&a| a).count() * 100 / ride.len();
    println!("a lap of {} ft in {:.1} s, {air}% of it in the air", ride.len(), took.len() as f64 / 60.0);
    took.sort_by(f64::total_cmp);
    if let Some(most) = took.last() {
        let at = |q: f64| took[(q * (took.len() - 1) as f64) as usize];
        println!("{} pictures 1920 by 1080, in ms: half under {:.1}, 95% under {:.1}, 99% under {:.1}, worst {most:.1}", took.len(), at(0.5), at(0.95), at(0.99));
    }
    Ok(())
}

fn main() {
    let done = args(std::env::args().skip(1)).and_then(|(what, a)| match what.as_str() {
        "stills" => stills(a),
        "video" => video(a),
        "speed" => speed(a),
        "fly" => app::fly(a.folder, a.name, a.game, a.low, a.at, a.play, a.props, a.saves),
        _ => Err(HELP.into()),
    });
    if let Err(e) = done {
        eprintln!("ERROR: {e}");
        std::process::exit(1);
    }
}

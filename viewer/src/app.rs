//! A window to fly around a track in. It draws only when something changes, and loads the track again when its files do.
use std::collections::HashSet;
use std::io::{BufRead, BufReader, Read};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::Arc;
use std::time::{Duration, Instant};

use egui_wgpu::ScreenDescriptor;
use glam::{DVec2, DVec3};
use wgpu::*;
use winit::application::ApplicationHandler;
use winit::event::{DeviceEvent, DeviceId, ElementState, MouseButton, MouseScrollDelta, WindowEvent};
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop};
use winit::keyboard::{KeyCode, PhysicalKey};
use winit::platform::windows::{Color as Shade, WindowAttributesExtWindows};
use winit::window::{CursorGrabMode, Icon, Theme, Window, WindowAttributes, WindowId};

use crate::gpu::{ahead_of, Gpu, Renderer, Scene, Target};
use crate::movie::{part, place};
use crate::ride::Ride;
use crate::track::{stamp, Camera, Res, Room, Track};
use crate::ui;

const LOOK: Duration = Duration::from_millis(500); // how often to see whether the track's files changed
const LOWEST: f64 = 3.0; // feet from the ground to your eye

type Stamp = Vec<(String, u64, std::time::SystemTime)>;

struct Source {
    folder: PathBuf,
    name: String,
    game: PathBuf,
}

impl Source {
    /// Reads the track away from the window, which stays usable.
    fn load(&self) -> Receiver<Res<Track>> {
        let (tx, rx) = channel();
        let (folder, name, game) = (self.folder.clone(), self.name.clone(), self.game.clone());
        std::thread::spawn(move || {
            let got = std::panic::catch_unwind(|| Track::load(&folder, &name, &game, true));
            drop(tx.send(got.unwrap_or(Err("the track could not be read".into()))));
        });
        rx
    }
}

struct Shown {
    window: Arc<Window>,
    surface: Surface<'static>,
    config: SurfaceConfiguration,
    target: Target,
    r: Renderer,
    ui: egui_winit::State,
    paint: egui_wgpu::Renderer,
}

/// A video being made by another of this program, so that the window stays free.
struct Filming {
    by: Child,
    to: PathBuf,
    done: u32, // of 100
}

enum News {
    At(u32),
    Filmed(Res<PathBuf>),
    Shot(Res<PathBuf>),
}

struct App {
    from: Source,
    shown: Option<Shown>,
    scene: Option<Scene>,
    camera: Camera,
    low: bool,
    at: f64,        // feet into the lap
    start: Option<f64>,
    speed: f64,     // feet a second
    held: HashSet<KeyCode>,
    turning: bool,
    loading: Option<Receiver<Res<Track>>>,
    drawn: Stamp,   // the files as they were when last read
    seen: Stamp,    // and when last looked at
    looked: Instant,
    last: Instant,
    ui_at: Option<Instant>, // when the panel next wants drawing
    note: String,
    until: Option<Instant>, // when what it says has been read
    hills: Vec<f32>,
    hidden: bool,
    props: bool,
    ride: Option<Ride>,
    playing: bool,
    pace: f64,           // times as fast as a rider goes
    glance: (f64, f64),  // degrees looked aside while riding
    saves: Option<PathBuf>,
    filming: Option<Filming>,
    news: (Sender<News>, Receiver<News>),
    failed: Option<String>,
}

pub fn fly(folder: PathBuf, name: String, game: PathBuf, low: bool, at: Option<f64>, play: bool, props: bool, saves: Option<PathBuf>) -> Res<()> {
    let from = Source { folder, name, game };
    let drawn = stamp(&from.folder);
    let mut app = App {
        loading: Some(from.load()), from, shown: None, scene: None,
        camera: Camera { eye: DVec3::ZERO, yaw: 0.0, pitch: 0.0, fov: 62.0 },
        low, at: at.unwrap_or(0.0), start: at, speed: 120.0, held: HashSet::new(), turning: false, seen: drawn.clone(), drawn,
        looked: Instant::now(), last: Instant::now(), ui_at: None, note: "Loading the track".into(), until: None, hills: vec![], hidden: false, props, ride: None, playing: play, pace: 1.0, glance: (0.0, 0.0), saves, filming: None, news: channel(), failed: None,
    };
    let events = EventLoop::new().map_err(|e| e.to_string())?;
    events.run_app(&mut app).map_err(|e| e.to_string())?;
    app.stop_filming();
    app.failed.map_or(Ok(()), Err)
}

impl Shown {
    fn new(el: &ActiveEventLoop, title: &str) -> Res<Shown> {
        let want = WindowAttributes::default().with_title(title).with_inner_size(winit::dpi::LogicalSize::new(1280, 760))
            .with_min_inner_size(winit::dpi::LogicalSize::new(720, 420)).with_theme(Some(Theme::Dark))
            .with_window_icon(Icon::from_rgba(ui::icon(64), 64, 64).ok())
            .with_title_background_color(Some(Shade::from_rgb(ui::NIGHT.r(), ui::NIGHT.g(), ui::NIGHT.b())));
        let window = Arc::new(el.create_window(want).map_err(|e| e.to_string())?);
        let instance = Instance::new(&Default::default());
        let surface = instance.create_surface(window.clone()).map_err(|e| e.to_string())?;
        let gpu = Gpu::new(&instance, Some(&surface))?;
        let size = window.inner_size();
        let mut config = surface.get_default_config(&gpu.adapter, size.width.max(1), size.height.max(1)).ok_or("this graphics card cannot draw in a window")?;
        // colours are mixed as they are stored in the pictures, as the game does
        config.format = surface.get_capabilities(&gpu.adapter).formats.iter().copied()
            .find(|f| matches!(f, TextureFormat::Bgra8Unorm | TextureFormat::Rgba8Unorm)).unwrap_or(config.format);
        config.present_mode = PresentMode::AutoVsync;
        surface.configure(&gpu.device, &config);
        let r = Renderer::new(gpu, config.format, 4);
        let ctx = egui::Context::default();
        ui::dress(&ctx);
        let most = r.gpu.device.limits().max_texture_dimension_2d as usize;
        let ui = egui_winit::State::new(ctx, egui::ViewportId::ROOT, &window, Some(window.scale_factor() as f32), None, Some(most));
        let paint = egui_wgpu::Renderer::new(&r.gpu.device, config.format, None, 1, false);
        let target = r.target(config.width, config.height);
        Ok(Shown { window, surface, config, target, r, ui, paint })
    }

    fn resize(&mut self, w: u32, h: u32) {
        if w > 0 && h > 0 {
            (self.config.width, self.config.height) = (w, h);
            self.surface.configure(&self.r.gpu.device, &self.config);
            self.target = self.r.target(w, h);
        }
    }
}

impl App {
    /// Rides on from the flag, or stops where it is.
    fn play(&mut self, on: bool) {
        self.playing = on && self.ride.is_some();
        (self.glance, self.last) = ((0.0, 0.0), Instant::now());
        self.redraw();
    }

    fn say(&mut self, note: String) {
        self.note = note;
        self.until = Some(Instant::now() + Duration::from_secs(8));
        self.redraw();
    }

    /// Saves what the window shows, without the panel.
    fn shoot(&mut self) {
        let (Some(s), Some(w)) = (&self.scene, &self.shown) else { return };
        let got = w.r.snap(s, &self.camera, w.config.width, w.config.height)
            .and_then(|im| Ok((im, place(self.saves.as_deref(), false, &self.from.name)?)));
        match got {
            Ok((im, to)) => {
                let tell = self.news.0.clone();
                // packing it takes a moment, and the ride goes on
                std::thread::spawn(move || drop(tell.send(News::Shot(im.save(&to).map(|_| to).map_err(|e| e.to_string())))));
            }
            Err(e) => self.say(format!("No screenshot: {e}")),
        }
    }

    /// Starts saving a lap as a video, or stops and throws away what there is of it.
    fn film(&mut self) {
        if self.filming.is_some() {
            self.stop_filming();
            return self.say("Video stopped, nothing saved".into());
        }
        if self.ride.is_none() {
            return;
        }
        let start = || -> Res<Filming> {
            let to = place(self.saves.as_deref(), true, &self.from.name)?;
            let mut c = Command::new(std::env::current_exe().map_err(|e| e.to_string())?);
            c.arg("video").arg(&self.from.folder).arg("--name").arg(&self.from.name).arg("--game").arg(&self.from.game).arg("--to").arg(&to);
            c.args(self.low.then_some("--low-sun")).args((!self.props).then_some("--no-props"));
            let mut by = c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).creation_flags(0x0800_0000) // no console window
                .spawn().map_err(|e| e.to_string())?;
            let (out, mut err, tell, path) = (by.stdout.take().unwrap(), by.stderr.take().unwrap(), self.news.0.clone(), to.clone());
            std::thread::spawn(move || {
                let mut whole = false;
                for l in BufReader::new(out).lines().map_while(Result::ok) {
                    if let Some(n) = l.strip_prefix("at ").and_then(|n| n.parse().ok()) {
                        drop(tell.send(News::At(n)));
                    }
                    whole |= l.starts_with("video ");
                }
                let mut why = String::new();
                drop(err.read_to_string(&mut why));
                let why = why.trim().lines().last().unwrap_or("it stopped").trim_start_matches("ERROR: ").to_string();
                drop(tell.send(News::Filmed(if whole { Ok(path) } else { Err(why) })));
            });
            Ok(Filming { by, to, done: 0 })
        };
        match start() {
            Ok(f) => self.filming = Some(f),
            Err(e) => self.say(format!("No video: {e}")),
        }
        self.redraw();
    }

    fn stop_filming(&mut self) {
        if let Some(mut f) = self.filming.take() {
            drop(f.by.kill());
            drop(f.by.wait());
            drop(std::fs::remove_file(part(&f.to)));
            self.news = channel(); // what it still had to say is about a video that is gone
        }
    }

    fn hear(&mut self) {
        while let Ok(n) = self.news.1.try_recv() {
            match n {
                News::At(n) => {
                    if let Some(f) = &mut self.filming {
                        f.done = n;
                    }
                    self.redraw();
                }
                News::Filmed(got) => {
                    if let Some(mut f) = self.filming.take() {
                        drop(f.by.wait());
                    }
                    self.say(got.map_or_else(|e| format!("No video: {e}"), |p| format!("Saved {}", p.display())));
                }
                News::Shot(got) => self.say(got.map_or_else(|e| format!("No screenshot: {e}"), |p| format!("Saved {}", p.display()))),
            }
        }
    }

    /// Moves the flag, and the camera to it.
    fn spot(&mut self, feet: f64) {
        if self.playing {
            self.at = feet;
            return;
        }
        if let Some(s) = &self.scene {
            if let Ok((c, _)) = Camera::spot(&s.track, feet) {
                (self.camera, self.at) = (c, feet);
            }
        }
    }

    fn view(&mut self, side: &str) {
        let Some(s) = &self.scene else { return };
        let Some(w) = &self.shown else { return };
        let (wide, tall) = (w.config.width as f64, w.config.height as f64);
        let part = |points: f32| if self.hidden { 0.0 } else { points as f64 * w.window.scale_factor() / tall };
        let room = Room { shape: wide / tall, top: part(ui::TOP), bottom: part(ui::BOTTOM) };
        self.playing = false;
        self.camera = crate::side(side).map_or_else(|| Camera::above(&s.track, room), |yaw| Camera::side(&s.track, yaw, room));
    }

    /// A track that has been read goes on the graphics card. The first one also places the camera.
    fn take(&mut self, got: Res<Track>) {
        self.loading = None;
        let first = self.scene.is_none();
        let r = &self.shown.as_ref().unwrap().r;
        match got.and_then(|t| {
            self.scene = None; // before the new one, so that the graphics card never has to hold both
            r.scene(t, self.low)
        }) {
            Ok(mut s) => {
                s.props = self.props;
                let lost = s.track.lost.len() + s.track.props.lost.len();
                self.note = if lost > 0 { format!("{lost} file{} missing or damaged", if lost == 1 { " is" } else { "s are" }) } else { String::new() };
                self.hills = s.track.lap.iter().flatten().map(|&p| s.track.height(p) as f32).collect();
                self.at = self.at.min(self.hills.len().saturating_sub(1) as f64);
                self.ride = s.track.lap.as_ref().and_then(|l| Ride::new(l, |p| s.track.height(p)));
                self.scene = Some(s);
                let play = self.playing;
                if first {
                    self.view("south");
                    if let Some(at) = self.start {
                        self.spot(at);
                    }
                    println!("ready");
                } else {
                    self.note = format!("Loaded again after a change. {}", self.note);
                    self.until = Some(Instant::now() + Duration::from_secs(5));
                }
                self.play(play);
            }
            Err(e) if first => self.failed = Some(e),
            Err(e) => self.note = format!("Changed, but could not be read: {e}"),
        }
    }

    /// Reads the track again once its files have changed and then stayed still.
    fn watch(&mut self) {
        if self.looked.elapsed() < LOOK || self.loading.is_some() {
            return;
        }
        self.looked = Instant::now();
        let now = stamp(&self.from.folder);
        let still = now == self.seen;
        self.seen = now;
        if still && self.seen != self.drawn && self.seen.iter().any(|f| f.0 == "terrain.png") {
            self.drawn = self.seen.clone();
            self.loading = Some(self.from.load());
            self.until = None;
            self.note = "Changed, loading it again".into();
            self.redraw();
        }
    }

    fn redraw(&self) {
        if let Some(s) = &self.shown {
            s.window.request_redraw();
        }
    }

    fn moving(&self) -> bool {
        use KeyCode::*;
        [KeyW, KeyA, KeyS, KeyD, KeyQ, KeyE, ArrowUp, ArrowDown, ArrowLeft, ArrowRight].iter().any(|k| self.held.contains(k))
    }

    fn step(&mut self) {
        let dt = self.last.elapsed().as_secs_f64().min(0.1);
        self.last = Instant::now();
        if let Some(r) = self.ride.as_ref().filter(|_| self.playing) {
            self.at = (self.at + r.speed(self.at) * self.pace * dt).rem_euclid(r.len() as f64);
            if !self.turning {
                let less = (-dt * 5.0).exp(); // look back at the track once the mouse is let go
                self.glance = (self.glance.0 * less, self.glance.1 * less);
            }
            self.camera = r.camera(self.at);
            self.camera.yaw += self.glance.0;
            self.camera.pitch = (self.camera.pitch + self.glance.1).clamp(-89.0, 90.0);
            return;
        }
        let on = |a: KeyCode, b: KeyCode| (self.held.contains(&a) || self.held.contains(&b)) as i32 as f64;
        use KeyCode::*;
        let (ahead, right, _) = self.camera.axes();
        let go = ahead * (on(KeyW, ArrowUp) - on(KeyS, ArrowDown)) + right * (on(KeyD, ArrowRight) - on(KeyA, ArrowLeft))
            + DVec3::Y * (on(KeyE, KeyE) - on(KeyQ, KeyQ));
        let fast = if on(ShiftLeft, ShiftRight) > 0.0 { 4.0 } else { 1.0 };
        self.camera.eye += go.normalize_or_zero() * self.speed * fast * dt;
        let Some(s) = &self.scene else { return };
        let (w, e) = (s.track.world, &mut self.camera.eye);
        *e = e.clamp(DVec3::new(-5.0 * w, -1e4, -5.0 * w), DVec3::new(6.0 * w, 6.0 * w, 6.0 * w));
        if e.x >= 0.0 && e.z >= 0.0 && e.x <= w && e.z <= w {
            e.y = e.y.max(s.track.height(DVec2::new(e.x, e.z)) + LOWEST);
        }
        // low over the lap, the flag keeps up: a view of a place on it is from 70 ft behind
        let Some(lap) = s.track.lap.as_ref().filter(|_| go != DVec3::ZERO) else { return };
        let to = DVec2::new(e.x, e.z) + DVec2::new(ahead.x, ahead.z).normalize_or_zero() * 70.0;
        let near = lap.iter().map(|p| p.distance_squared(to)).enumerate().min_by(|a, b| a.1.total_cmp(&b.1)).unwrap();
        if near.1 < 60.0 * 60.0 && e.y - (self.hills[near.0] as f64) < 100.0 {
            self.at = near.0 as f64;
        }
    }

    /// Where the flag's place on the lap is in the window, when it is seen from afar.
    fn dot(&self, w: u32, h: u32) -> Option<(f32, f32)> {
        let t = &self.scene.as_ref()?.track;
        let p = *t.lap.as_ref()?.get(self.at as usize)?;
        let v = DVec3::new(p.x, t.height(p), p.y) - self.camera.eye;
        let (ahead, right, up) = self.camera.axes();
        let (deep, k) = (v.dot(ahead), (self.camera.fov.to_radians() / 2.0).tan());
        let (x, y) = (v.dot(right) / deep / k, v.dot(up) / deep / k * w as f64 / h as f64);
        (deep > 0.0 && v.length() > 250.0 && x.abs() < 1.0 && y.abs() < 1.0).then_some(((x / 2.0 + 0.5) as f32, (0.5 - y / 2.0) as f32))
    }

    fn turn(&mut self, on: bool) {
        self.turning = on;
        if let Some(s) = &self.shown {
            let hold = |m| s.window.set_cursor_grab(m);
            drop(if on { hold(CursorGrabMode::Locked).or_else(|_| hold(CursorGrabMode::Confined)) } else { hold(CursorGrabMode::None) });
            s.window.set_cursor_visible(!on);
        }
    }

    fn stand(&mut self, on: bool) {
        self.props = on;
        if let Some(s) = &mut self.scene {
            s.props = on;
        }
    }

    fn sun(&mut self, low: bool) {
        self.low = low;
        if let (Some(s), Some(w)) = (&mut self.scene, &self.shown) {
            w.r.relight(s, low);
        }
    }

    fn draw(&mut self) {
        self.step();
        let moving = self.moving() || self.playing;
        let Some(mut w) = self.shown.take() else { return };
        let frame = match w.surface.get_current_texture() {
            Ok(f) => f,
            Err(_) => {
                // the window was resized or hidden, or the graphics card was busy: try again shortly
                w.surface.configure(&w.r.gpu.device, &w.config);
                self.ui_at = Some(Instant::now() + Duration::from_millis(100));
                self.shown = Some(w);
                return;
            }
        };
        let view = frame.texture.create_view(&Default::default());
        let input = w.ui.take_egui_input(&w.window);
        let ctx = w.ui.egui_ctx().clone();
        if self.until.is_some_and(|t| t <= Instant::now()) {
            (self.until, self.note) = (None, String::new());
        }
        let mut ask = ui::Ask::default();
        let shown = ui::Shown {
            name: &self.from.name, ready: self.scene.is_some(), hills: &self.hills, at: self.at, dot: self.dot(w.config.width, w.config.height),
            low: self.low, props: self.props, speed: self.speed, ride: self.ride.as_ref().map(|r| (self.playing, r.speed(self.at) * self.pace, self.pace)), filming: self.filming.as_ref().map(|f| f.done), note: &self.note,
        };
        let hidden = self.hidden && self.scene.is_some();
        let out = ctx.run(input, |ctx| if !hidden { ask = ui::show(ctx, &shown) });
        w.ui.handle_platform_output(&w.window, out.platform_output);
        let (wide, tall) = (w.config.width, w.config.height);
        let mut e = w.r.gpu.device.create_command_encoder(&Default::default());
        if let Some(s) = &mut self.scene {
            w.r.focus(s, Some(ahead_of(&self.camera)));
            w.r.draw(&mut e, s, Some(&self.camera), true, &view, &w.target);
        }
        let shapes = ctx.tessellate(out.shapes, out.pixels_per_point);
        let screen = ScreenDescriptor { size_in_pixels: [wide, tall], pixels_per_point: out.pixels_per_point };
        for (id, d) in &out.textures_delta.set {
            w.paint.update_texture(&w.r.gpu.device, &w.r.gpu.queue, *id, d);
        }
        let mut first = w.paint.update_buffers(&w.r.gpu.device, &w.r.gpu.queue, &mut e, &shapes, &screen);
        {
            let load = if self.scene.is_some() { LoadOp::Load } else { LoadOp::Clear(Color { r: 0.11, g: 0.118, b: 0.133, a: 1.0 }) };
            let mut p = e.begin_render_pass(&RenderPassDescriptor {
                color_attachments: &[Some(RenderPassColorAttachment { view: &view, resolve_target: None, ops: Operations { load, store: StoreOp::Store } })],
                ..Default::default()
            }).forget_lifetime();
            w.paint.render(&mut p, &shapes, &screen);
        }
        first.push(e.finish());
        w.r.gpu.queue.submit(first);
        w.window.pre_present_notify();
        frame.present();
        for id in &out.textures_delta.free {
            w.paint.free_texture(id);
        }
        let wait = out.viewport_output.get(&egui::ViewportId::ROOT).map_or(Duration::MAX, |v| v.repaint_delay);
        self.ui_at = [Instant::now().checked_add(wait), self.until].into_iter().flatten().min();
        self.shown = Some(w);
        let asked = ask != ui::Ask::default();
        if let Some(feet) = ask.feet {
            self.spot(feet);
        }
        if let Some(v) = ask.view {
            self.view(v);
        }
        if let Some(on) = ask.play {
            self.play(on);
        }
        if let Some(on) = ask.props {
            self.stand(on);
        }
        if let Some(low) = ask.low {
            self.sun(low);
        }
        if ask.shot {
            self.shoot();
        }
        if ask.film {
            self.film();
        }
        if moving || asked {
            self.redraw();
        }
    }
}

impl ApplicationHandler for App {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        if self.shown.is_none() {
            match Shown::new(el, &format!("{} - track viewer", self.from.name)) {
                Ok(s) => {
                    println!("on {}", s.r.gpu.name());
                    self.shown = Some(s);
                    self.redraw();
                }
                Err(e) => {
                    self.failed = Some(e);
                    el.exit();
                }
            }
        }
    }

    fn window_event(&mut self, el: &ActiveEventLoop, _: WindowId, event: WindowEvent) {
        let Some(w) = &mut self.shown else { return };
        // the space bar is for playing, and would press the last button again as well
        let space = matches!(&event, WindowEvent::KeyboardInput { event, .. } if event.physical_key == PhysicalKey::Code(KeyCode::Space));
        let got = if space { Default::default() } else { w.ui.on_window_event(&w.window, &event) };
        if got.repaint && event != WindowEvent::RedrawRequested {      // or it would never rest
            w.window.request_redraw();
        }
        match event {
            WindowEvent::CloseRequested => el.exit(),
            WindowEvent::Resized(s) => {
                w.resize(s.width, s.height);
                w.window.request_redraw();
            }
            WindowEvent::Focused(false) => {
                self.held.clear();
                self.turn(false);
            }
            WindowEvent::RedrawRequested => self.draw(),
            WindowEvent::KeyboardInput { event, .. } => {
                let PhysicalKey::Code(k) = event.physical_key else { return };
                if event.state == ElementState::Released {
                    self.held.remove(&k);
                } else {
                    if !self.moving() {
                        self.last = Instant::now();
                    }
                    self.held.insert(k);
                    if self.playing && self.moving() {
                        self.play(false); // fly off from there
                    }
                    if k == KeyCode::Space && !event.repeat {
                        self.play(!self.playing);
                    }
                    if k == KeyCode::KeyL && !event.repeat {
                        self.sun(!self.low);
                    }
                    if k == KeyCode::KeyP && !event.repeat {
                        self.stand(!self.props);
                    }
                    if k == KeyCode::KeyC && !event.repeat {
                        self.shoot();
                    }
                    if k == KeyCode::KeyV && !event.repeat {
                        self.film();
                    }
                    if k == KeyCode::KeyH && !event.repeat {
                        self.hidden = !self.hidden;
                    }
                    self.redraw();
                }
            }
            WindowEvent::MouseInput { state, button: MouseButton::Left | MouseButton::Right, .. } => {
                if state == ElementState::Released {
                    self.turn(false);
                } else if !got.consumed {
                    self.turn(true);
                }
            }
            WindowEvent::MouseWheel { delta, .. } if !got.consumed => {
                let by = match delta {
                    MouseScrollDelta::LineDelta(_, y) => y as f64,
                    MouseScrollDelta::PixelDelta(p) => p.y / 60.0,
                };
                if self.playing {
                    self.pace = (self.pace * 1.2f64.powf(by)).clamp(0.1, 5.0);
                } else {
                    self.speed = (self.speed * 1.2f64.powf(by)).clamp(10.0, 1000.0);
                }
                self.redraw();
            }
            _ => {}
        }
    }

    fn device_event(&mut self, _: &ActiveEventLoop, _: DeviceId, event: DeviceEvent) {
        if let (DeviceEvent::MouseMotion { delta: (x, y) }, true) = (event, self.turning) {
            if self.playing {
                self.glance = ((self.glance.0 + x * 0.12).clamp(-180.0, 180.0), (self.glance.1 + y * 0.12).clamp(-80.0, 80.0));
                return;
            }
            self.camera.yaw = (self.camera.yaw + x * 0.12).rem_euclid(360.0);
            self.camera.pitch = (self.camera.pitch + y * 0.12).clamp(-89.0, 90.0);
            self.redraw();
        }
    }

    fn about_to_wait(&mut self, el: &ActiveEventLoop) {
        if self.shown.is_some() {
            if let Some(got) = self.loading.as_ref().and_then(|l| l.try_recv().ok()) {
                self.take(got);
                self.redraw();
            }
            self.watch();
            self.hear();
        }
        if self.failed.is_some() {
            return el.exit();
        }
        if self.ui_at.is_some_and(|t| t <= Instant::now()) {
            self.ui_at = None;
            self.redraw();
        }
        let soon = Instant::now() + if self.loading.is_some() { Duration::from_millis(30) } else { LOOK };
        el.set_control_flow(ControlFlow::WaitUntil(self.ui_at.map_or(soon, |t| t.min(soon))));
    }
}

//! A window to fly around a track in. It draws only when something changes, and loads the track again when its files do.
use std::collections::HashSet;
use std::path::PathBuf;
use std::sync::mpsc::{channel, Receiver};
use std::sync::Arc;
use std::time::{Duration, Instant};

use egui_wgpu::ScreenDescriptor;
use glam::{DVec2, DVec3};
use wgpu::*;
use winit::application::ApplicationHandler;
use winit::event::{DeviceEvent, DeviceId, ElementState, MouseButton, MouseScrollDelta, WindowEvent};
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop};
use winit::keyboard::{KeyCode, PhysicalKey};
use winit::window::{CursorGrabMode, Window, WindowAttributes, WindowId};

use crate::gpu::{ahead_of, Gpu, Renderer, Scene, Target};
use crate::track::{stamp, Camera, Res, Track};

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
            let got = std::panic::catch_unwind(|| Track::load(&folder, &name, &game));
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
    failed: Option<String>,
}

pub fn fly(folder: PathBuf, name: String, game: PathBuf, low: bool, at: Option<f64>) -> Res<()> {
    let from = Source { folder, name, game };
    let drawn = stamp(&from.folder);
    let mut app = App {
        loading: Some(from.load()), from, shown: None, scene: None,
        camera: Camera { eye: DVec3::ZERO, yaw: 0.0, pitch: 0.0, fov: 62.0 },
        low, at: at.unwrap_or(0.0), start: at, speed: 120.0, held: HashSet::new(), turning: false, seen: drawn.clone(), drawn,
        looked: Instant::now(), last: Instant::now(), ui_at: None, note: "Loading...".into(), failed: None,
    };
    let events = EventLoop::new().map_err(|e| e.to_string())?;
    events.run_app(&mut app).map_err(|e| e.to_string())?;
    app.failed.map_or(Ok(()), Err)
}

impl Shown {
    fn new(el: &ActiveEventLoop, title: &str) -> Res<Shown> {
        let want = WindowAttributes::default().with_title(title).with_inner_size(winit::dpi::LogicalSize::new(1280, 760));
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
    fn spot(&mut self, feet: f64) {
        if let Some(s) = &self.scene {
            if let Ok((c, _)) = Camera::spot(&s.track, feet) {
                (self.camera, self.at) = (c, feet);
            }
        }
    }

    fn view(&mut self, side: &str) {
        let Some(s) = &self.scene else { return };
        self.camera = match crate::side(side) {
            Some(yaw) => Camera::side(&s.track, yaw),
            None => {
                let (mid, k) = (s.track.world / 2.0, (31f64).to_radians().tan() * 9.0 / 16.0);
                Camera { eye: DVec3::new(mid, mid / k * 1.05 + s.track.height(DVec2::splat(mid)), mid), yaw: 0.0, pitch: 90.0, fov: 62.0 }
            }
        };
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
            Ok(s) => {
                let lost = s.track.lost.len();
                self.note = if lost > 0 { format!("{lost} pictures are missing or damaged") } else { String::new() };
                self.scene = Some(s);
                if first {
                    self.view("south");
                    if let Some(at) = self.start {
                        self.spot(at);
                    }
                    println!("ready");
                } else {
                    self.note = format!("Loaded again after a change. {}", self.note);
                }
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
            self.note = "Changed: loading it again...".into();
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
        let on = |a: KeyCode, b: KeyCode| (self.held.contains(&a) || self.held.contains(&b)) as i32 as f64;
        use KeyCode::*;
        let (ahead, right, _) = self.camera.axes();
        let go = ahead * (on(KeyW, ArrowUp) - on(KeyS, ArrowDown)) + right * (on(KeyD, ArrowRight) - on(KeyA, ArrowLeft))
            + DVec3::Y * (on(KeyE, KeyE) - on(KeyQ, KeyQ));
        let fast = if on(ShiftLeft, ShiftRight) > 0.0 { 4.0 } else { 1.0 };
        self.camera.eye += go.normalize_or_zero() * self.speed * fast * dt;
        let Some(s) = &self.scene else { return };
        let (w, e) = (s.track.world, &mut self.camera.eye);
        *e = e.clamp(DVec3::new(-w, -1e4, -w), DVec3::new(2.0 * w, 4.0 * w, 2.0 * w));
        if e.x >= 0.0 && e.z >= 0.0 && e.x <= w && e.z <= w {
            e.y = e.y.max(s.track.height(DVec2::new(e.x, e.z)) + LOWEST);
        }
    }

    fn turn(&mut self, on: bool) {
        self.turning = on;
        if let Some(s) = &self.shown {
            let hold = |m| s.window.set_cursor_grab(m);
            drop(if on { hold(CursorGrabMode::Locked).or_else(|_| hold(CursorGrabMode::Confined)) } else { hold(CursorGrabMode::None) });
            s.window.set_cursor_visible(!on);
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
        let moving = self.moving();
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
        let mut ask = Ask::default();
        let out = ctx.run(input, |ctx| self.panel(ctx, &mut ask));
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
        self.ui_at = Instant::now().checked_add(wait);
        self.shown = Some(w);
        let asked = ask != Ask::default();
        if let Some(feet) = ask.feet {
            self.spot(feet);
        }
        if let Some(v) = ask.view {
            self.view(v);
        }
        if let Some(low) = ask.low {
            self.sun(low);
        }
        if moving || asked {
            self.redraw();
        }
    }

    fn panel(&mut self, ctx: &egui::Context, ask: &mut Ask) {
        let title = self.from.name.clone();
        egui::Window::new(title).id("panel".into()).anchor(egui::Align2::LEFT_TOP, [10.0, 10.0]).resizable(false).show(ctx, |ui| {
            if let Some(s) = &self.scene {
                if let Some(lap) = &s.track.lap {
                    let (mut feet, end) = (self.at, (lap.len() - 1) as f64);
                    ui.label("Along the lap, in feet");
                    ui.spacing_mut().slider_width = 220.0;
                    if ui.add(egui::Slider::new(&mut feet, 0.0..=end).fixed_decimals(0)).changed() {
                        ask.feet = Some(feet);
                    }
                }
                ui.horizontal(|ui| {
                    for (name, v) in [("Above", "above"), ("South", "south"), ("West", "west"), ("North", "north"), ("East", "east")] {
                        if ui.button(name).clicked() {
                            ask.view = Some(v);
                        }
                    }
                });
                let mut low = self.low;
                if ui.checkbox(&mut low, "Low sun, to bring out the jumps (L)").changed() {
                    ask.low = Some(low);
                }
                ui.add(egui::Slider::new(&mut self.speed, 10.0..=1000.0).logarithmic(true).fixed_decimals(0).text("ft/s"));
                ui.separator();
                ui.small("Hold a mouse button and move to look around\nW A S D to fly, Q down, E up, Shift faster\nMouse wheel changes speed");
            }
            if !self.note.is_empty() {
                ui.label(&self.note);
            }
        });
    }
}

#[derive(Default, PartialEq)]
struct Ask {
    feet: Option<f64>,
    view: Option<&'static str>,
    low: Option<bool>,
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
        let got = w.ui.on_window_event(&w.window, &event);
        if got.repaint && event != WindowEvent::RedrawRequested {      // or it would never rest
            w.window.request_redraw();
        }
        let typing = w.ui.egui_ctx().wants_keyboard_input();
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
                } else if !typing {
                    if !self.moving() {
                        self.last = Instant::now();
                    }
                    self.held.insert(k);
                    if k == KeyCode::KeyL && !event.repeat {
                        self.sun(!self.low);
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
                self.speed = (self.speed * 1.2f64.powf(by)).clamp(10.0, 1000.0);
                self.redraw();
            }
            _ => {}
        }
    }

    fn device_event(&mut self, _: &ActiveEventLoop, _: DeviceId, event: DeviceEvent) {
        if let (DeviceEvent::MouseMotion { delta: (x, y) }, true) = (event, self.turning) {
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

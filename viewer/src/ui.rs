//! What lies over the track: its name, the views, and the lap as a strip of ground to drag along.
//! Colours, lettering and the strip are those of the website (docs/style.css).
use std::sync::Arc;

use egui::epaint::{Mesh, Vertex, WHITE_UV};
use egui::{pos2, vec2, Align2, Area, Color32, Context, CursorIcon, FontData, FontDefinitions, FontFamily, FontId, Id, LayerId, Order, Painter, Pos2, Rect, Sense, Shape, Stroke, StrokeKind};

pub const NIGHT: Color32 = Color32::from_rgb(17, 8, 13);
const NIGHT_2: Color32 = Color32::from_rgb(38, 24, 32);
const INK: Color32 = Color32::from_rgb(249, 243, 246);
const INK_2: Color32 = Color32::from_rgb(215, 206, 211);
const PINK: Color32 = Color32::from_rgb(255, 71, 171);
const PINK_2: Color32 = Color32::from_rgb(255, 121, 191);
const ON_PINK: Color32 = Color32::from_rgb(30, 5, 18);
const SAND: Color32 = Color32::from_rgb(189, 158, 126);
const ON_SAND: Color32 = Color32::from_rgb(31, 19, 12);
const RADIUS: f32 = 6.0;
const EDGE: f32 = 24.0;
const BAND: f32 = 40.0; // the ground the strip stands on, which says what the keys do
const HILLS: f32 = 84.0;
pub const TOP: f32 = 64.0; // what is covered at the top and the bottom
pub const BOTTOM: f32 = BAND + 10.0 + HILLS;
const FLAG: egui::Vec2 = vec2(118.0, 38.0);

/// The website's icon, a jump: pink, `n` pixels a side, with four channels.
pub fn icon(n: u32) -> Vec<u8> {
    let top = |x: f32| {
        let ease = |q: f32| { let q = q.clamp(0.0, 1.0); q * q * (3.0 - 2.0 * q) };
        25.0 - 14.0 * ease((x - 1.0) / 14.0) * ease((31.0 - x) / 12.0)
    };
    (0..n * n).flat_map(|k| {
        let (x, y) = (((k % n) as f32 + 0.5) * 32.0 / n as f32, ((k / n) as f32 + 0.5) * 32.0 / n as f32);
        let solid = if (1.0..31.0).contains(&x) && y < 25.0 { (y - top(x) + 0.5).clamp(0.0, 1.0) } else { 0.0 };
        [255, 79, 166, (solid * 255.0) as u8]
    }).collect()
}

pub fn dress(ctx: &Context) {
    let mut f = FontDefinitions::default();
    for (name, data) in [("regular", &include_bytes!("../fonts/Archivo-Regular.ttf")[..]), ("bold", include_bytes!("../fonts/Archivo-Bold.ttf")),
                         ("wide", include_bytes!("../fonts/Archivo-ExtraBoldWide.ttf"))] {
        f.font_data.insert(name.into(), Arc::new(FontData::from_static(data)));
        let mut order = vec![name.to_string()];
        order.extend(f.families[&FontFamily::Proportional].clone()); // for letters Archivo lacks
        f.families.insert(FontFamily::Name(name.into()), order);
    }
    ctx.set_fonts(f);
}

fn font(name: &str, size: f32) -> FontId {
    FontId::new(size, FontFamily::Name(name.into()))
}

pub struct Shown<'a> {
    pub name: &'a str,
    pub ready: bool,
    pub hills: &'a [f32], // how high the lap is, foot by foot; none if it has no lap
    pub at: f64,
    pub dot: Option<(f32, f32)>, // where that is in the window, 0 to 1 across and down, when seen from afar
    pub low: bool,
    pub props: bool,
    pub speed: f64,
    pub ride: Option<(bool, f64, f64)>, // if it can be ridden: riding now, feet a second, times a rider's pace
    pub filming: Option<u32>, // how much of a video is made, of 100
    pub note: &'a str,
}

#[derive(Default, PartialEq)]
pub struct Ask {
    pub feet: Option<f64>,
    pub view: Option<&'static str>,
    pub low: Option<bool>,
    pub props: Option<bool>,
    pub play: Option<bool>,
    pub shot: bool,
    pub film: bool,
}

fn fade(p: &Painter, r: Rect, top: Color32, bottom: Color32) {
    let mut m = Mesh::default();
    m.colored_vertex(r.left_top(), top);
    m.colored_vertex(r.right_top(), top);
    m.colored_vertex(r.left_bottom(), bottom);
    m.colored_vertex(r.right_bottom(), bottom);
    m.add_triangle(0, 1, 2);
    m.add_triangle(1, 3, 2);
    p.add(m);
}

fn button(ui: &mut egui::Ui, text: &str, on: bool) -> bool {
    let line = ui.painter().layout_no_wrap(text.into(), font("bold", 14.0), Color32::PLACEHOLDER);
    let (r, got) = ui.allocate_exact_size(vec2(line.size().x + 28.0, 36.0), Sense::click());
    let (back, ink) = match (on, got.hovered()) {
        (true, true) => (PINK_2, ON_PINK),
        (true, false) | (false, true) => (PINK, ON_PINK),
        _ => (NIGHT_2, INK),
    };
    let r = if got.is_pointer_button_down_on() { r.translate(vec2(0.0, 1.0)) } else { r };
    ui.painter().rect_filled(r, RADIUS, back);
    if got.has_focus() {
        ui.painter().rect_stroke(r.expand(3.0), RADIUS, Stroke::new(2.0_f32, INK), StrokeKind::Middle);
    }
    ui.painter().galley(r.center() - line.size() / 2.0, line, ink);
    got.on_hover_cursor(CursorIcon::PointingHand).clicked()
}

pub fn show(ctx: &Context, s: &Shown) -> Ask {
    let mut ask = Ask::default();
    let all = ctx.screen_rect();
    let back = ctx.layer_painter(LayerId::background());
    if !s.ready {
        back.rect_filled(all, 0.0, NIGHT);
        let r = back.text(all.center(), Align2::CENTER_BOTTOM, s.name, font("wide", 44.0), INK);
        back.text(pos2(all.center().x, r.bottom() + 12.0), Align2::CENTER_TOP, s.note, font("regular", 18.0), INK_2);
        return ask;
    }
    let clear = NIGHT.gamma_multiply(0.0);
    fade(&back, Rect::from_min_max(all.min, pos2(all.right(), 120.0)), NIGHT.gamma_multiply(0.7), clear);

    // the views and the sun, then the name in what room is left
    let views = Area::new(Id::new("views")).order(Order::Middle).anchor(Align2::RIGHT_TOP, vec2(-EDGE, 20.0)).show(ctx, |ui| {
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 6.0;
            for (name, v) in [("Above", "above"), ("South", "south"), ("West", "west"), ("North", "north"), ("East", "east")] {
                if button(ui, name, false) {
                    ask.view = Some(v);
                }
            }
            ui.add_space(12.0);
            if button(ui, "Props", s.props) {
                ask.props = Some(!s.props);
            }
            if button(ui, "Low sun", s.low) {
                ask.low = Some(!s.low);
            }
        });
    }).response.rect;
    let room = (views.left() - 2.0 * EDGE).max(80.0);
    let mut size = 26.0;
    let wide = back.layout_no_wrap(s.name.into(), font("wide", size), INK).size().x;
    size = (size * room / wide).clamp(13.0, size);
    let name = back.text(pos2(EDGE, 38.0), Align2::LEFT_CENTER, s.name, font("wide", size), INK);
    if !s.note.is_empty() {
        back.text(pos2(EDGE, name.bottom().max(52.0) + 6.0), Align2::LEFT_TOP, s.note, font("regular", 14.0), INK_2);
    }

    let ground = all.bottom() - BAND;
    if let ([_, _, ..], end) = (s.hills, s.hills.len().saturating_sub(1)) {
        fade(&back, Rect::from_min_max(pos2(all.left(), ground - 190.0), pos2(all.right(), ground)), clear, NIGHT.gamma_multiply(0.82));
        if let Some((x, y)) = s.dot {
            let c = pos2(all.left() + x * all.width(), all.top() + y * all.height());
            back.circle(c, 7.5, PINK, Stroke::new(3.0_f32, INK));
        }
        // the highest ground in each step across, so that no jump goes missing between two of them
        let (lo, hi) = s.hills.iter().fold((f32::MAX, f32::MIN), |(a, b), &h| (a.min(h), b.max(h)));
        let steps = (all.width() * ctx.pixels_per_point()).ceil().max(2.0) as usize;
        let line: Vec<Pos2> = (0..=steps).map(|i| {
            let a = i * end / steps;
            let b = ((i + 1) * end / steps).clamp(a + 1, end + 1);
            let h = s.hills[a..b].iter().copied().fold(f32::MIN, f32::max);
            pos2(all.left() + all.width() * i as f32 / steps as f32, ground - 10.0 - (h - lo) / (hi - lo).max(1.0) * HILLS)
        }).collect();
        let mut m = Mesh::default();
        for (i, p) in line.iter().enumerate() {
            for pos in [*p, pos2(p.x, ground + 1.0)] {
                m.vertices.push(Vertex { pos, uv: WHITE_UV, color: SAND });
            }
            if i > 0 {
                let k = 2 * i as u32;
                m.indices.extend([k - 2, k, k - 1, k, k + 1, k - 1]);
            }
        }
        let q = (s.at as f32 / end as f32).clamp(0.0, 1.0);
        let x = all.left() + q * all.width();
        let top = ground - 10.0 - HILLS - 24.0 - FLAG.y;
        let stop = line[((q * steps as f32) as usize).min(steps)].y;
        let flag = Rect::from_min_size(pos2((x - FLAG.x / 2.0).clamp(all.left() + 12.0, (all.right() - FLAG.x - 12.0).max(all.left() + 12.0)), top), FLAG);
        back.rect_filled(Rect::from_min_max(pos2(x - 1.0, flag.center().y), pos2(x + 1.0, stop + 1.0)), 0.0, PINK);
        back.add(m);
        back.add(Shape::line(line, Stroke::new(1.0_f32, SAND))); // for a smooth edge

        let strip = Rect::from_min_max(pos2(all.left(), ground - 10.0 - HILLS), pos2(all.right(), ground));
        for (id, r) in [("strip", strip), ("flag", flag)] {
            Area::new(Id::new(id)).order(Order::Middle).fixed_pos(r.min).constrain(false).show(ctx, |ui| {
                let (_, got) = ui.allocate_exact_size(r.size(), Sense::click_and_drag());
                let got = got.on_hover_cursor(CursorIcon::ResizeHorizontal);
                if id == "flag" {
                    let p = ui.painter();
                    p.rect_filled(r, RADIUS, if got.hovered() || got.dragged() { PINK_2 } else { PINK });
                    let n = s.at.round() as u64;
                    let n = if n >= 1000 { format!("{},{:03} ft", n / 1000, n % 1000) } else { format!("{n} ft") };
                    p.text(r.center(), Align2::CENTER_CENTER, n, font("bold", 15.0), ON_PINK);
                    for (x, way) in [(r.left() + 15.0, -1.0), (r.right() - 15.0, 1.0)] {
                        let c = pos2(x, r.center().y);
                        p.add(Shape::convex_polygon(vec![c + vec2(4.0 * way, 0.0), c + vec2(-2.0 * way, 5.0), c + vec2(-2.0 * way, -5.0)], ON_PINK, Stroke::NONE));
                    }
                }
                // the flag is moved from where it was taken hold of, the strip goes to the pointer
                let to = if id == "flag" { got.dragged().then(|| x + got.drag_delta().x) } else if got.is_pointer_button_down_on() || got.clicked() {
                    got.interact_pointer_pos().map(|p| p.x)
                } else { None };
                if let Some(to) = to.filter(|to| (to - x).abs() > 0.01) {
                    ask.feet = Some((((to - all.left()) / all.width()).clamp(0.0, 1.0) * end as f32) as f64);
                }
            });
        }
    }

    // the ground it stands on
    back.rect_filled(Rect::from_min_max(pos2(all.left(), ground), all.max), 0.0, SAND);
    let mid = ground + BAND / 2.0;
    let playing = s.ride.is_some_and(|r| r.0);
    let said = match s.ride {
        Some((true, v, pace)) if (pace - 1.0).abs() < 0.01 => format!("{:.0} mph", v * 3600.0 / 5280.0),
        Some((true, v, pace)) => format!("{pace:.1}x  {:.0} mph", v * 3600.0 / 5280.0),
        _ => format!("{:.0} ft/s", s.speed),
    };
    let speed = back.layout_no_wrap(said, font("bold", 14.0), ON_SAND);
    let end = all.right() - EDGE - speed.size().x;
    back.galley(pos2(end, mid - speed.size().y / 2.0), speed, ON_SAND);
    let mut x = all.left() + EDGE;
    let mut dark = |id: &str, text: &str, mark: Option<bool>| {
        let line = back.layout_no_wrap(text.into(), font("bold", 14.0), Color32::PLACEHOLDER);
        let left = if mark.is_some() { 29.0 } else { 12.0 };
        let r = Rect::from_min_size(pos2(x, mid - 14.0), vec2(left + line.size().x.max(if mark.is_some() { 41.0 } else { 0.0 }) + 12.0, 28.0));
        if r.right() > end - 12.0 {
            return false;
        }
        x = r.right() + 6.0;
        Area::new(Id::new(id)).order(Order::Middle).fixed_pos(r.min).constrain(false).show(ctx, |ui| {
            let (_, got) = ui.allocate_exact_size(r.size(), Sense::click());
            let (ground, ink) = if got.hovered() { (PINK, ON_PINK) } else { (NIGHT, INK) };
            let r = if got.is_pointer_button_down_on() { r.translate(vec2(0.0, 1.0)) } else { r };
            let (p, c) = (ui.painter(), pos2(r.left() + 17.0, r.center().y));
            p.rect_filled(r, RADIUS, ground);
            if mark == Some(true) {
                for x in [-3.0, 3.0] {
                    p.rect_filled(Rect::from_center_size(c + vec2(x, 0.0), vec2(3.0, 10.0)), 0.0, ink);
                }
            } else if mark.is_some() {
                p.add(Shape::convex_polygon(vec![c + vec2(5.0, 0.0), c + vec2(-4.0, 5.5), c + vec2(-4.0, -5.5)], ink, Stroke::NONE));
            }
            p.galley(pos2(r.left() + left, r.center().y - line.size().y / 2.0), line, ink);
            got.on_hover_cursor(CursorIcon::PointingHand).clicked()
        }).inner
    };
    if s.ride.is_some() && dark("play", if playing { "Pause" } else { "Play" }, Some(playing)) {
        ask.play = Some(!playing);
    }
    ask.shot = dark("shot", "Screenshot", None);
    if s.ride.is_some() {
        ask.film = dark("film", &s.filming.map_or("Save video".into(), |n| format!("Stop video, {n}%")), None);
    }
    x += 18.0;
    let keys: &[(&str, &str)] = if playing {
        &[("Space", "pause"), ("Hold mouse", "look aside"), ("Wheel", "pace"), ("W A S D", "fly off"), ("C", "screenshot"), ("V", "video"), ("H", "hide all this"), ("P", "props"), ("L", "low sun")]
    } else {
        &[("Space", "play"), ("Hold mouse", "look"), ("W A S D", "fly"), ("Q E", "down, up"), ("Shift", "faster"), ("Wheel", "speed"), ("C", "screenshot"), ("V", "video"), ("H", "hide all this"), ("P", "props"), ("L", "low sun")]
    };
    for &(key, does) in keys.iter().filter(|k| s.ride.is_some() || !["Space", "V"].contains(&k.0)) {
        let key = back.layout_no_wrap(key.into(), font("bold", 14.0), ON_SAND);
        let does = back.layout_no_wrap(does.into(), font("regular", 14.0), ON_SAND);
        let (a, b) = (key.size(), does.size());
        if x + a.x + 6.0 + b.x + EDGE > end {
            break;
        }
        back.galley(pos2(x, mid - a.y / 2.0), key, ON_SAND);
        back.galley(pos2(x + a.x + 6.0, mid - b.y / 2.0), does, ON_SAND);
        x += a.x + 6.0 + b.x + 24.0;
    }
    ask
}

#[cfg(test)]
mod tests {
    use super::*;
    use egui::{Event, Modifiers, PointerButton, RawInput};

    struct Mouse {
        ctx: Context,
        hills: Vec<f32>,
        at: f64,
    }

    impl Mouse {
        fn new(lap: usize) -> Mouse {
            let ctx = Context::default();
            dress(&ctx);
            let mut m = Mouse { ctx, hills: (0..lap).map(|i| (i as f32 / 50.0).sin() * 9.0).collect(), at: 1000.0 };
            m.does(vec![]);
            m.does(vec![]);
            m
        }

        /// One picture after these events, and what it asks for. The flag then goes where it was asked to.
        fn does(&mut self, events: Vec<Event>) -> Ask {
            let mut ask = Ask::default();
            let input = RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, vec2(1280.0, 760.0))), events, ..Default::default() };
            let shown = Shown { name: "Test", ready: true, hills: &self.hills, at: self.at, dot: None, low: false, props: true, speed: 120.0, ride: (!self.hills.is_empty()).then_some((false, 60.0, 1.0)), filming: None, note: "" };
            let _ = self.ctx.run(input, |ctx| ask = show(ctx, &shown));
            self.at = ask.feet.unwrap_or(self.at);
            ask
        }

        fn to(&mut self, x: f32, y: f32) -> Ask {
            self.does(vec![Event::PointerMoved(pos2(x, y))])
        }

        fn press(&mut self, x: f32, y: f32, pressed: bool) -> Ask {
            self.does(vec![Event::PointerButton { pos: pos2(x, y), button: PointerButton::Primary, pressed, modifiers: Modifiers::NONE }])
        }
    }

    #[test]
    fn the_strip_and_the_flag_go_where_they_are_dragged() {
        let mut m = Mouse::new(4001);
        m.to(640.0, 680.0);
        assert!(m.ctx.wants_pointer_input()); // so the window does not take it for looking around
        m.press(640.0, 680.0, true);
        assert!((m.at - 2000.0).abs() < 2.0, "{}", m.at);
        m.to(800.0, 660.0);
        m.to(960.0, 300.0); // off the strip, still held
        assert!((m.at - 3000.0).abs() < 2.0, "{}", m.at);
        m.press(960.0, 300.0, false);
        m.to(700.0, 680.0);
        assert!((m.at - 3000.0).abs() < 2.0, "{}", m.at);

        let y = 760.0 - BAND - 10.0 - HILLS - 24.0 - FLAG.y / 2.0;
        m.to(990.0, y); // not its middle: it must not jump there
        m.press(990.0, y, true);
        assert!((m.at - 3000.0).abs() < 2.0, "{}", m.at);
        for x in [970.0, 900.0, 830.0, 670.0] {
            m.to(x, y);
        }
        assert!((m.at - 2000.0).abs() < 25.0, "{}", m.at);
    }

    #[test]
    fn the_buttons_ask_and_the_track_itself_does_not() {
        let mut m = Mouse::new(4001);
        let mut asked = Vec::new();
        for x in (620..1270).step_by(8) {
            m.to(x as f32, 38.0);
            m.press(x as f32, 38.0, true);
            let a = m.press(x as f32, 38.0, false);
            asked.extend(a.view);
            asked.extend(a.props.map(|on| if on { "props" } else { "no props" }));
            asked.extend(a.low.map(|low| if low { "low" } else { "own" }));
        }
        asked.dedup();
        assert_eq!(asked, ["above", "south", "west", "north", "east", "no props", "low"]);
        m.to(60.0, 740.0);
        m.press(60.0, 740.0, true);
        assert_eq!(m.press(60.0, 740.0, false).play, Some(true));
        let mut band = Vec::new();
        for x in (150..500).step_by(8) {
            m.to(x as f32, 740.0);
            m.press(x as f32, 740.0, true);
            let a = m.press(x as f32, 740.0, false);
            band.extend(a.shot.then_some("shot"));
            band.extend(a.film.then_some("film"));
        }
        band.dedup();
        assert_eq!(band, ["shot", "film"]);
        m.to(500.0, 300.0);
        assert!(!m.ctx.wants_pointer_input());
        m.press(500.0, 300.0, true);
        assert!(m.press(500.0, 300.0, false) == Ask::default());
    }

    #[test]
    fn a_track_without_a_lap_has_only_the_views() {
        let mut m = Mouse::new(0);
        m.to(640.0, 680.0);
        assert!(m.press(640.0, 680.0, true) == Ask::default());
    }
}

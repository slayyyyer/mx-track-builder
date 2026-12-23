//! A lap as a rider sees it. How fast it goes and how it flies follow laps recorded in the game: 0.9 g of grip in
//! corners, 37 mph 50 ft after a tight one and 47 mph after 200, and off a face at the slope of its steepest foot.
use std::f64::consts::{PI, TAU};

use glam::{DVec2, DVec3};

use crate::track::Camera;

const G: f64 = 32.0; // feet a second, each second
const GRIP: f64 = 0.9 * G;
const PUSH: f64 = 22.0; // from a standstill, less and less up to
const TOP: f64 = 74.0; // feet a second, on the level
const BRAKE: f64 = 24.0;
const FACE: usize = 12; // feet of a jump's face that throw you
const EYES: f64 = 6.0; // above the wheels

pub struct Ride {
    eye: Vec<DVec3>, // foot by foot
    yaw: Vec<f64>,   // in degrees, and never jumping a whole turn
    pitch: Vec<f64>,
    speed: Vec<f64>, // feet a second
    pub air: Vec<bool>,
}

/// Each value averaged with its neighbours up to `reach` away, nearer ones counting more. The lap is a loop, over
/// which the values grow by `turn`.
fn smooth(v: &[f64], reach: usize, turn: f64) -> Vec<f64> {
    let (n, r) = (v.len() as i64, reach as i64);
    let weigh: Vec<f64> = (-r..=r).map(|k| 1.0 + (PI * k as f64 / (r + 1) as f64).cos()).collect();
    let all: f64 = weigh.iter().sum();
    (0..n).map(|i| (-r..=r).zip(&weigh).map(|(k, w)| w * (v[(i + k).rem_euclid(n) as usize] + turn * (i + k).div_euclid(n) as f64)).sum::<f64>() / all).collect()
}

impl Ride {
    /// `lap` has a point every foot. None if it is too short to ride.
    pub fn new(lap: &[DVec2], height: impl Fn(DVec2) -> f64) -> Option<Ride> {
        let n = lap.len();
        if n < 100 {
            return None;
        }
        let ground: Vec<f64> = lap.iter().map(|&p| height(p)).collect();
        // which way it goes, unwound
        let mut way: Vec<f64> = (0..n).map(|i| lap[(i + 1) % n] - lap[(i + n - 1) % n]).map(|d| d.x.atan2(-d.y)).collect();
        for i in 1..n {
            way[i] -= ((way[i] - way[i - 1]) / TAU).round() * TAU;
        }
        let turn = way[n - 1] + {
            let d = way[0] - way[n - 1];
            d - (d / TAU).round() * TAU
        } - way[0];
        let way = smooth(&way, 10, turn);
        let bend = |i: usize| (way[(i + 1) % n] + if i + 1 == n { turn } else { 0.0 } - way[i]).abs();
        let hills = smooth(&ground, 30, 0.0);
        let mut speed: Vec<f64> = (0..n).map(|i| (GRIP / bend(i).max(1e-6)).sqrt().clamp(12.0, TOP * 1.3)).collect();
        for i in (0..2 * n).rev() {
            // slow down in time for what comes
            speed[i % n] = speed[i % n].min((speed[(i + 1) % n].powi(2) + 2.0 * BRAKE).sqrt());
        }
        for i in 0..2 * n {
            let (v, j) = (speed[i % n], (i + 1) % n);
            let more = PUSH * (1.0 - (v / TOP).powi(2)) - G * (hills[j] - hills[i % n]);
            speed[j] = speed[j].min((v * v + 2.0 * more).max(144.0).sqrt());
        }

        // the wheels: on the ground, or thrown off it. The second time round starts as the first ended
        let (mut wheels, mut air) = (ground.clone(), vec![false; n]);
        let (mut y, mut up, mut flying) = (ground[0], 0.0, false);
        for i in 0..2 * n {
            let (a, b) = (i % n, (i + 1) % n);
            let dt = 1.0 / speed[a];
            if !flying {
                let slope = ground[a] - ground[(a + n - 1) % n];
                if ground[b] < ground[a] + slope - G / 2.0 * dt * dt - 0.02 {
                    let face = (0..FACE).map(|k| ground[(a + n - k) % n] - ground[(a + 2 * n - k - 1) % n]).fold(slope, f64::max);
                    // the suspension soaks up what would not clear the ground by a foot
                    let over = |k: usize| {
                        let t = k as f64 / speed[a];
                        ground[a] + speed[a] * face * t - G / 2.0 * t * t - ground[(a + k) % n]
                    };
                    if (1..n).map(over).take_while(|&h| h > 0.0).any(|h| h > 1.0) {
                        (flying, up) = (true, speed[a] * face);
                    }
                }
            }
            if flying {
                y += up * dt - G / 2.0 * dt * dt;
                up -= G * dt;
            }
            if !flying || y <= ground[b] {
                (flying, y) = (false, ground[b]);
            }
            (wheels[b], air[b]) = (y, flying);
        }

        let level = smooth(&wheels, 9, 0.0); // the suspension, and your knees
        let line = |v: fn(&DVec2) -> f64| smooth(&lap.iter().map(v).collect::<Vec<_>>(), 6, 0.0);
        let (x, z) = (line(|p| p.x), line(|p| p.y));
        let eye: Vec<DVec3> = (0..n).map(|i| {
            let p = DVec2::new(x[i], z[i]);
            DVec3::new(p.x, level[i].max(height(p) - 2.0) + EYES, p.y)
        }).collect();
        // look where you will be, a little below your eyes there
        let ahead = |i: usize, by: usize| eye[(i + by) % n];
        let mut yaw: Vec<f64> = (0..n).map(|i| ahead(i, 40) - eye[i]).map(|d| d.x.atan2(-d.z)).collect();
        for i in 0..n {
            yaw[i] += ((way[i] - yaw[i]) / TAU).round() * TAU;
        }
        let pitch: Vec<f64> = (0..n).map(|i| {
            let (d, q) = (eye[i].y - ahead(i, 60).y, DVec2::new(ahead(i, 60).x - eye[i].x, ahead(i, 60).z - eye[i].z));
            (((d * 0.7 + 5.0) / q.length().max(40.0)).atan().to_degrees()).clamp(-20.0, 30.0)
        }).collect();
        let yaw = smooth(&yaw, 15, turn).iter().map(|v| v.to_degrees()).collect();
        Some(Ride { yaw, pitch: smooth(&pitch, 20, 0.0), eye, speed, air })
    }

    pub fn len(&self) -> usize {
        self.eye.len()
    }

    fn between(&self, feet: f64) -> (usize, usize, f64) {
        let at = feet.rem_euclid(self.len() as f64);
        let i = (at as usize).min(self.len() - 1);
        (i, (i + 1) % self.len(), at - i as f64)
    }

    /// Feet a second at this place.
    pub fn speed(&self, feet: f64) -> f64 {
        let (i, j, q) = self.between(feet);
        self.speed[i] * (1.0 - q) + self.speed[j] * q
    }

    pub fn camera(&self, feet: f64) -> Camera {
        let (i, j, q) = self.between(feet);
        let step = self.yaw[j] - self.yaw[i];
        Camera {
            eye: self.eye[i].lerp(self.eye[j], q),
            yaw: self.yaw[i] + (step - (step / 360.0).round() * 360.0) * q,
            pitch: self.pitch[i] * (1.0 - q) + self.pitch[j] * q,
            fov: 80.0,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Two 600 ft straights joined by half circles 40 ft across the middle, ridden clockwise, starting on the first.
    fn oval() -> Vec<DVec2> {
        let bend = 40.0 * PI;
        let n = (1200.0 + 2.0 * bend) as usize;
        (0..n).map(|i| {
            let s = i as f64 * (1200.0 + 2.0 * bend) / n as f64;
            let round = |x: f64, s: f64, from: f64| DVec2::new(x + 40.0 * (from + s / 40.0).sin(), 340.0 - 40.0 * (from + s / 40.0).cos());
            if s < 600.0 { DVec2::new(100.0 + s, 300.0) }
            else if s < 600.0 + bend { round(700.0, s - 600.0, 0.0) }
            else if s < 1200.0 + bend { DVec2::new(700.0 - (s - 600.0 - bend), 380.0) }
            else { round(100.0, s - 1200.0 - bend, PI) }
        }).collect()
    }

    fn mph(v: f64) -> f64 {
        v * 3600.0 / 5280.0
    }

    #[test]
    fn it_rides_as_fast_as_the_recorded_laps() {
        let r = Ride::new(&oval(), |_| 5.0).unwrap();
        assert!((mph(r.speed(663.0)) - mph((GRIP * 40f64).sqrt())).abs() < 1.0); // middle of the corner
        let out = 1200.0 + 2.0 * 40.0 * PI;
        for (feet, real) in [(50.0, 37.0), (100.0, 42.0), (200.0, 47.0)] {
            let got = mph(r.speed(out + feet));
            assert!((got - real).abs() < 3.0, "{feet} ft after the corner: {got:.1}, not {real} mph");
        }
        assert!(!r.air.iter().any(|&a| a));
    }

    #[test]
    fn it_flies_a_jump_as_far_as_the_game_does() {
        // an 8 ft lip 20 degrees steep at its top, 300 ft along, then flat
        let slope = 20f64.to_radians().tan();
        let lip = |p: DVec2| if p.y < 340.0 && (256.0..=300.0).contains(&(p.x - 100.0)) { slope / 88.0 * (p.x - 356.0).powi(2) } else { 0.0 };
        let r = Ride::new(&oval(), lip).unwrap();
        let from = r.air.iter().position(|&a| a).unwrap();
        let far = r.air[from..].iter().position(|&a| !a).unwrap() as f64;
        let v = r.speed(300.0);
        let up = v * slope * 43.5 / 44.0;
        let want = v * (up + (up * up + 2.0 * G * lip(DVec2::new(400.0, 300.0))).sqrt()) / G;
        assert!((298..=302).contains(&from), "{from}");
        assert!((far - want).abs() < 5.0, "flew {far}, not {want}");
        assert!(r.camera(300.0 + far / 2.0).eye.y > 10.0 + EYES);
    }

    #[test]
    fn the_camera_never_jerks_not_even_over_the_line() {
        for back in [false, true] {
            let mut lap = oval();
            if back {
                lap.reverse();
            }
            let r = Ride::new(&lap, |p| 5.0 + 3.0 * (p.x / 15.0).sin()).unwrap();
            for i in 0..2 * r.len() {
                let (a, b) = (r.camera(i as f64), r.camera(i as f64 + 1.0));
                let turn = (b.yaw - a.yaw + 180.0).rem_euclid(360.0) - 180.0;
                assert!(turn.abs() < 2.5 && (b.pitch - a.pitch).abs() < 1.0 && a.eye.distance(b.eye) < 1.5, "at {i}: {a:?} {b:?}");
                let (ahead, to) = (a.axes().0, b.eye - a.eye);
                assert!(ahead.x * to.x + ahead.z * to.z > 0.5, "looks the wrong way at {i}");
            }
        }
        assert!(Ride::new(&oval()[..50], |_| 0.0).is_none());
    }
}

//! Draws a track with the graphics card. The decals are painted onto pictures of the ground first, one of the whole
//! map and two finer ones that follow the camera; the ground is then drawn with those laid over it.
use bytemuck::{Pod, Zeroable};
use glam::{DVec2, DVec3, Mat4, Vec3, Vec4};
use rayon::prelude::*;
use wgpu::util::DeviceExt;
use wgpu::*;

use crate::props::Corner;
use crate::track::{Camera, Pic, Res, Track};

const PAINT: TextureFormat = TextureFormat::Rgba8Unorm;
const DEPTH: TextureFormat = TextureFormat::Depth32Float;
const CLOSE: [(f64, u32); 2] = [(640.0, 4096), (220.0, 4096)]; // feet a side and pixels a side of the finer paintings
const PIECE: usize = 64; // steps of the height map in one piece of ground
const STRIDES: usize = 7; // drawn with every point, every second, every fourth and so on
const NEAR: f32 = 0.5;
const AT_ONCE: f64 = 4e8; // pixels to paint before letting the graphics card do something else

pub struct Gpu {
    pub adapter: Adapter,
    pub device: Device,
    pub queue: Queue,
}

impl Gpu {
    pub fn new(instance: &Instance, surface: Option<&Surface>) -> Res<Gpu> {
        let want = RequestAdapterOptions { power_preference: PowerPreference::HighPerformance, compatible_surface: surface, ..Default::default() };
        let adapter = pollster::block_on(instance.request_adapter(&want)).ok_or("no graphics card was found that can draw this")?;
        if adapter.get_info().device_type == DeviceType::Cpu {
            return Err("there is no graphics card here, only a slow stand-in for one".into());
        }
        let ask = DeviceDescriptor { required_limits: adapter.limits(), ..Default::default() };
        let (device, queue) = pollster::block_on(adapter.request_device(&ask, None)).map_err(|e| e.to_string())?;
        Ok(Gpu { adapter, device, queue })
    }

    pub fn name(&self) -> String {
        let i = self.adapter.get_info();
        format!("{} ({:?})", i.name, i.backend)
    }

    fn texture(&self, w: u32, h: u32, levels: u32, samples: u32, format: TextureFormat, usage: TextureUsages) -> Texture {
        self.device.create_texture(&TextureDescriptor {
            label: None, size: Extent3d { width: w, height: h, depth_or_array_layers: 1 }, mip_level_count: levels,
            sample_count: samples, dimension: TextureDimension::D2, format, usage, view_formats: &[],
        })
    }

    fn fill(&self, t: &Texture, data: &[u8]) {
        let bytes = t.format().block_copy_size(None).unwrap() * t.width();
        self.queue.write_texture(t.as_image_copy(), data,
            TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(bytes), rows_per_image: None },
            Extent3d { width: t.width(), height: t.height(), depth_or_array_layers: 1 });
    }
}

fn levels(w: u32, h: u32) -> u32 {
    w.max(h).ilog2() + 1
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Laid {
    mid: [f32; 2],
    turn: f32,
    size: [f32; 2],
}

/// A prop in this picture.
#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Stood {
    at: [f32; 3],
    side: [f32; 3], // which ways its own right and up point
    up: [f32; 3],
    size: [f32; 2], // times the model's own: across and up
    tint: [u8; 4],
}

struct Layer {
    paint: Texture,
    at: [f32; 4],
}

/// One track on the graphics card.
pub struct Scene {
    pub track: Track,
    pub low: bool,
    pics: Vec<BindGroup>,
    bare: BindGroup,
    laid: Buffer,
    layers: [Layer; 3],
    light: Texture,
    bind: BindGroup,
    uniform: Buffer,
    pieces: Vec<([u32; 2], Vec3, Vec3)>, // first step, lowest and highest corner
    pub props: bool,                     // whether to show them
    looks: Vec<BindGroup>,
    corners: Buffer,
    index: Buffer,
}

pub struct Renderer {
    pub gpu: Gpu,
    pub format: TextureFormat,
    pub samples: u32,
    ground: RenderPipeline,
    sky: RenderPipeline,
    decal: RenderPipeline,
    plain: RenderPipeline,
    halve: [RenderPipeline; 2],
    solid: RenderPipeline,
    soft: RenderPipeline,
    again: Sampler,
    linear: Sampler,
    smooth: Sampler,
    exact: Sampler,
    index: Buffer,
    ranges: Vec<std::ops::Range<u32>>,
}

/// The triangles of a piece of ground for each stride, with a skirt around each.
fn grid() -> (Vec<u16>, Vec<std::ops::Range<u32>>) {
    let (mut out, mut ranges) = (Vec::new(), Vec::new());
    let at = |i: usize, j: usize| (j * (PIECE + 1) + i) as u16;
    for level in 0..STRIDES {
        let (from, s) = (out.len() as u32, 1 << level);
        for j in (0..PIECE).step_by(s) {
            for i in (0..PIECE).step_by(s) {
                let (a, b, c, d) = (at(i, j), at(i + s, j), at(i, j + s), at(i + s, j + s));
                out.extend([a, b, c, b, d, c]);
            }
        }
        for k in (0..PIECE).step_by(s) {
            for (a, b) in [(at(k, 0), at(k + s, 0)), (at(k, PIECE), at(k + s, PIECE)), (at(0, k), at(0, k + s)), (at(PIECE, k), at(PIECE, k + s))] {
                out.extend([a, b, a + 8192, b, b + 8192, a + 8192]);
            }
        }
        ranges.push(from..out.len() as u32);
    }
    (out, ranges)
}

impl Renderer {
    pub fn new(gpu: Gpu, format: TextureFormat, samples: u32) -> Renderer {
        let d = &gpu.device;
        let draw = d.create_shader_module(include_wgsl!("shader.wgsl"));
        let paint = d.create_shader_module(include_wgsl!("paint.wgsl"));
        let stand = d.create_shader_module(include_wgsl!("props.wgsl"));
        let entry = |binding, visibility, ty| BindGroupLayoutEntry { binding, visibility, ty, count: None };
        let uniform = BindingType::Buffer { ty: BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None };
        let texture = |filterable| BindingType::Texture {
            sample_type: TextureSampleType::Float { filterable }, view_dimension: TextureViewDimension::D2, multisampled: false,
        };
        let sampler = BindingType::Sampler(SamplerBindingType::Filtering);
        let group = |entries: &[BindGroupLayoutEntry]| d.create_bind_group_layout(&BindGroupLayoutDescriptor { label: None, entries });
        let both = ShaderStages::VERTEX_FRAGMENT;
        let mut all = vec![entry(0, both, uniform), entry(1, ShaderStages::VERTEX, texture(false)), entry(6, ShaderStages::FRAGMENT, sampler)];
        all.extend([2, 3, 4, 5, 7, 8, 9, 10].map(|i| entry(i, ShaderStages::FRAGMENT, texture(true))));
        let scene = group(&all);
        let area = group(&[entry(0, both, uniform)]);
        let picture = group(&[entry(0, ShaderStages::FRAGMENT, texture(true)), entry(1, ShaderStages::FRAGMENT, sampler)]);

        let make = |module: &ShaderModule, v: &str, f: &str, groups: &[&BindGroupLayout], format: TextureFormat, buffers: &[VertexBufferLayout],
                    topology: PrimitiveTopology, blend: Option<BlendState>, deep: Option<(bool, CompareFunction, Option<Face>)>, count: u32| {
            let layout = d.create_pipeline_layout(&PipelineLayoutDescriptor { label: None, bind_group_layouts: groups, push_constant_ranges: &[] });
            d.create_render_pipeline(&RenderPipelineDescriptor {
                label: Some(v),
                layout: Some(&layout),
                vertex: VertexState { module, entry_point: Some(v), compilation_options: Default::default(), buffers },
                primitive: PrimitiveState { topology, cull_mode: deep.and_then(|d| d.2), ..Default::default() },
                depth_stencil: deep.map(|(depth_write_enabled, depth_compare, _)| DepthStencilState {
                    format: DEPTH, depth_write_enabled, depth_compare, stencil: Default::default(), bias: Default::default(),
                }),
                multisample: MultisampleState { count, ..Default::default() },
                fragment: Some(FragmentState {
                    module, entry_point: Some(f), compilation_options: Default::default(),
                    targets: &[Some(ColorTargetState { format, blend, write_mask: ColorWrites::ALL })],
                }),
                multiview: None,
                cache: None,
            })
        };
        let list = PrimitiveTopology::TriangleList;
        let piece = VertexBufferLayout { array_stride: 12, step_mode: VertexStepMode::Instance, attributes: &vertex_attr_array![0 => Uint32x3] };
        let laid = VertexBufferLayout { array_stride: 20, step_mode: VertexStepMode::Instance,
            attributes: &vertex_attr_array![0 => Float32x2, 1 => Float32, 2 => Float32x2] };
        let ground = make(&draw, "ground_v", "ground_f", &[&scene], format, &[piece], list, None, Some((true, CompareFunction::Greater, None)), samples);
        let sky = make(&draw, "whole_v", "sky_f", &[&scene], format, &[], list, None, Some((false, CompareFunction::GreaterEqual, None)), samples);
        let decal = make(&paint, "decal_v", "show", &[&area, &picture], PAINT, &[laid], PrimitiveTopology::TriangleStrip,
            Some(BlendState::PREMULTIPLIED_ALPHA_BLENDING), None, 1);
        let plain = make(&paint, "bare_v", "show", &[&area, &picture], PAINT, &[], list, None, None, 1);
        let halve = [PAINT, TextureFormat::R16Float].map(|f| make(&paint, "copy_v", "show", &[&area, &picture], f, &[], list, None, None, 1));

        let corner = VertexBufferLayout { array_stride: 32, step_mode: VertexStepMode::Vertex,
            attributes: &vertex_attr_array![0 => Float32x3, 1 => Float32x3, 2 => Float32x2] };
        let stood = VertexBufferLayout { array_stride: 48, step_mode: VertexStepMode::Instance,
            attributes: &vertex_attr_array![3 => Float32x3, 4 => Float32x3, 5 => Float32x3, 6 => Float32x2, 7 => Unorm8x4] };
        let [solid, soft] = [("solid_f", true), ("soft_f", false)].map(|(f, hides)| make(&stand, "prop_v", f, &[&scene, &picture], format,
            &[corner.clone(), stood.clone()], list, Some(BlendState::PREMULTIPLIED_ALPHA_BLENDING), Some((hides, CompareFunction::Greater, Some(Face::Back))), samples));

        let near = SamplerDescriptor::default();
        let linear = SamplerDescriptor { mag_filter: FilterMode::Linear, min_filter: FilterMode::Linear, mipmap_filter: FilterMode::Linear, ..near.clone() };
        let (index, ranges) = grid();
        let index = d.create_buffer_init(&util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&index), usage: BufferUsages::INDEX });
        let smooth = d.create_sampler(&SamplerDescriptor { anisotropy_clamp: 16, ..linear.clone() });
        let on = AddressMode::Repeat;
        let again = d.create_sampler(&SamplerDescriptor { anisotropy_clamp: 16, address_mode_u: on, address_mode_v: on, ..linear.clone() });
        let (linear, exact) = (d.create_sampler(&linear), d.create_sampler(&near));
        Renderer { format, samples, ground, sky, decal, plain, halve, solid, soft, again, linear, smooth, exact, index, ranges, gpu }
    }

    fn picture(&self, view: &TextureView, how: &Sampler) -> BindGroup {
        self.gpu.device.create_bind_group(&BindGroupDescriptor {
            label: None, layout: &self.decal.get_bind_group_layout(1), entries: &[
                BindGroupEntry { binding: 0, resource: BindingResource::TextureView(view) },
                BindGroupEntry { binding: 1, resource: BindingResource::Sampler(how) },
            ],
        })
    }

    fn area(&self, at: [f32; 4]) -> BindGroup {
        let b = self.gpu.device.create_buffer_init(&util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&at), usage: BufferUsages::UNIFORM });
        self.gpu.device.create_bind_group(&BindGroupDescriptor {
            label: None, layout: &self.decal.get_bind_group_layout(0), entries: &[BindGroupEntry { binding: 0, resource: b.as_entire_binding() }],
        })
    }

    /// Fills in the smaller copies of a picture.
    fn shrink(&self, e: &mut CommandEncoder, t: &Texture) {
        let view = |level| t.create_view(&TextureViewDescriptor { base_mip_level: level, mip_level_count: Some(1), ..Default::default() });
        let none = self.area([0.0; 4]);
        for level in 1..t.mip_level_count() {
            let from = self.picture(&view(level - 1), &self.linear);
            let to = view(level);
            let mut p = pass(e, &to, LoadOp::Clear(Color::TRANSPARENT));
            p.set_pipeline(&self.halve[(t.format() != PAINT) as usize]);
            p.set_bind_group(0, &none, &[]);
            p.set_bind_group(1, &from, &[]);
            p.draw(0..3, 0..1);
        }
    }

    fn upload(&self, e: &mut CommandEncoder, p: &Pic, small: bool) -> Texture {
        let usage = TextureUsages::TEXTURE_BINDING | TextureUsages::COPY_DST | TextureUsages::RENDER_ATTACHMENT;
        let t = self.gpu.texture(p.w, p.h, if small { levels(p.w, p.h) } else { 1 }, 1, PAINT, usage);
        self.gpu.fill(&t, &p.px);
        self.shrink(e, &t);
        t
    }

    fn begin(&self) -> CommandEncoder {
        self.gpu.device.create_command_encoder(&Default::default())
    }

    /// Puts a track on the graphics card. The pictures it was read with are let go.
    pub fn scene(&self, mut track: Track, low: bool) -> Res<Scene> {
        let (d, limits) = (&self.gpu.device, self.gpu.device.limits());
        let (n, side) = (track.n as u32, limits.max_texture_dimension_2d);
        if n > side || track.bare.w > side {
            return Err(format!("its height map is {n} pixels a side; this graphics card stops at {side}"));
        }
        let from = TextureUsages::TEXTURE_BINDING | TextureUsages::COPY_DST;
        let whole = |t: &Texture| t.create_view(&Default::default());
        let heights = self.gpu.texture(n, n, 1, 1, TextureFormat::R32Float, from);
        self.gpu.fill(&heights, bytemuck::cast_slice(&track.h));
        let light = self.gpu.texture(n, n, levels(n, n), 1, TextureFormat::R16Float, from | TextureUsages::RENDER_ATTACHMENT);
        let mut pics = Vec::new();
        for p in std::mem::take(&mut track.pics) {
            let mut e = self.begin();
            let t = self.upload(&mut e, &p, true);
            self.gpu.queue.submit([e.finish()]);
            pics.push(self.picture(&whole(&t), &self.smooth));
        }
        let mut looks = Vec::new();
        for (p, again) in std::mem::take(&mut track.props.pics).iter().zip(&track.props.repeat) {
            let mut e = self.begin();
            let t = self.upload(&mut e, p, true);
            self.gpu.queue.submit([e.finish()]);
            looks.push(self.picture(&whole(&t), if *again { &self.again } else { &self.smooth }));
        }
        let mut e = self.begin();
        let bare = self.picture(&whole(&self.upload(&mut e, &track.bare, false)), &self.exact);
        let sky = std::mem::take(&mut track.sky).map(|p| whole(&self.upload(&mut e, &p.unwrap_or(Pic::dot(crate::track::BACKDROP)), false)));
        self.gpu.queue.submit([e.finish()]);

        let laid: Vec<Laid> = track.decals.iter().map(|d| Laid { mid: [d.x, d.z], turn: d.turn, size: [d.wide, d.high] }).collect();
        let laid = if laid.is_empty() { vec![Laid::zeroed()] } else { laid };
        let laid = d.create_buffer_init(&util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&laid), usage: BufferUsages::VERTEX });
        let layer = |px: u32| Layer {
            paint: self.gpu.texture(px, px, levels(px, px), 1, PAINT, TextureUsages::TEXTURE_BINDING | TextureUsages::RENDER_ATTACHMENT),
            at: [0.0, 0.0, 1.0, 0.0],
        };
        let layers = [layer((8.0 * track.world).clamp(64.0, side.min(8192) as f64) as u32), layer(CLOSE[0].1), layer(CLOSE[1].1)];
        let uniform = d.create_buffer(&BufferDescriptor { label: None, size: 240, usage: BufferUsages::UNIFORM | BufferUsages::COPY_DST, mapped_at_creation: false });
        let views = [whole(&heights), whole(&light), whole(&layers[0].paint), whole(&layers[1].paint), whole(&layers[2].paint)];
        let mut entries = vec![BindGroupEntry { binding: 0, resource: uniform.as_entire_binding() },
            BindGroupEntry { binding: 6, resource: BindingResource::Sampler(&self.smooth) }];
        for (i, v) in views.iter().enumerate() {
            entries.push(BindGroupEntry { binding: i as u32 + 1, resource: BindingResource::TextureView(v) });
        }
        for (i, v) in sky.iter().enumerate() {
            entries.push(BindGroupEntry { binding: i as u32 + 7, resource: BindingResource::TextureView(v) });
        }
        let bind = d.create_bind_group(&BindGroupDescriptor { label: None, layout: &self.ground.get_bind_group_layout(0), entries: &entries });

        let (n, across) = (track.n, (track.n - 1).div_ceil(PIECE));
        let pieces = (0..across * across).into_par_iter().map(|k| {
            let (j0, i0) = (k / across * PIECE, k % across * PIECE);
            let (j1, i1) = ((j0 + PIECE).min(n - 1), (i0 + PIECE).min(n - 1));
            let (mut lo, mut hi) = (f32::MAX, f32::MIN);
            for j in j0..=j1 {
                for &h in &track.h[j * n + i0..=j * n + i1] {
                    (lo, hi) = (lo.min(h), hi.max(h));
                }
            }
            let s = track.scale as f32;
            ([i0 as u32, j0 as u32], Vec3::new(i0 as f32 * s, lo, j0 as f32 * s), Vec3::new(i1 as f32 * s, hi, j1 as f32 * s))
        }).collect();
        let (mut corners, mut index) = (std::mem::take(&mut track.props.corners), std::mem::take(&mut track.props.index));
        corners.resize(corners.len().max(1), Corner::zeroed());
        index.resize(index.len().max(1), 0);
        let most = limits.max_buffer_size as usize;
        if corners.len() * 32 > most || index.len() * 4 > most {
            return Err("its models are more than this graphics card can hold".into());
        }
        let corners = d.create_buffer_init(&util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&corners), usage: BufferUsages::VERTEX });
        let index = d.create_buffer_init(&util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&index), usage: BufferUsages::INDEX });
        let mut s = Scene { track, low, props: true, looks, corners, index, pics, bare, laid, layers, light, bind, uniform, pieces };
        self.relight(&mut s, low);
        let world = s.track.world;
        self.paint(&mut s, 0, DVec2::ZERO, world);
        Ok(s)
    }

    /// Lights it with the track's own sun, or a low one that brings out the jumps.
    pub fn relight(&self, s: &mut Scene, low: bool) {
        s.low = low;
        let half: Vec<u16> = s.track.facing(low).into_par_iter().map(half).collect();
        self.gpu.fill(&s.light, bytemuck::cast_slice(&half));
        let mut e = self.begin();
        self.shrink(&mut e, &s.light);
        self.gpu.queue.submit([e.finish()]);
    }

    /// Paints the bare ground and every decal on it, in order, into one of the paintings.
    fn paint(&self, s: &mut Scene, which: usize, from: DVec2, side: f64) {
        let l = &mut s.layers[which];
        l.at = [from.x as f32, from.y as f32, side as f32, 1.0];
        let area = self.area([l.at[0], l.at[1], l.at[2], s.track.world as f32]);
        let top = l.paint.create_view(&TextureViewDescriptor { mip_level_count: Some(1), ..Default::default() });
        let (mut e, mut todo, finer) = (self.begin(), 0.0, (l.paint.width() as f64 / side).powi(2));
        {
            let mut p = pass(&mut e, &top, LoadOp::Clear(Color::BLACK));
            p.set_pipeline(&self.plain);
            p.set_bind_group(0, &area, &[]);
            p.set_bind_group(1, &s.bare, &[]);
            p.draw(0..3, 0..1);
        }
        let (lo, hi) = (from.as_vec2(), (from + side).as_vec2());
        let seen = |k: usize| {
            let d = &s.track.decals[k];
            let r = d.wide.hypot(d.high) / 2.0;
            d.x + r > lo.x && d.x - r < hi.x && d.z + r > lo.y && d.z - r < hi.y
        };
        let (mut k, n) = (0, s.track.decals.len());
        while k < n {
            {
                let mut p = pass(&mut e, &top, LoadOp::Load);
                p.set_pipeline(&self.decal);
                p.set_bind_group(0, &area, &[]);
                p.set_vertex_buffer(0, s.laid.slice(..));
                while k < n && todo < AT_ONCE {
                    if !seen(k) {
                        k += 1;
                        continue;
                    }
                    let (first, pic) = (k, s.track.decals[k].pic);
                    while k < n && s.track.decals[k].pic == pic && todo < AT_ONCE && seen(k) {
                        let d = &s.track.decals[k];
                        todo += (d.wide as f64 * d.high as f64).min(side * side) * finer;
                        k += 1;
                    }
                    p.set_bind_group(1, &s.pics[pic], &[]);
                    p.draw(0..4, first as u32..k as u32);
                }
            }
            if todo >= AT_ONCE {
                self.gpu.queue.submit([std::mem::replace(&mut e, self.begin()).finish()]);
                self.gpu.device.poll(Maintain::Wait);
                todo = 0.0;
            }
        }
        self.shrink(&mut e, &l.paint);
        self.gpu.queue.submit([e.finish()]);
    }

    /// Paints the ground around a place finer, unless that is still done from last time.
    pub fn focus(&self, s: &mut Scene, at: Option<DVec2>) {
        for (i, (side, px)) in CLOSE.into_iter().enumerate() {
            let (which, side) = (i + 1, side.min(s.track.world));
            let coarser = s.layers[0].paint.width() as f64 / s.track.world;
            let Some(at) = at.filter(|_| px as f64 / side > 1.1 * coarser) else {
                s.layers[which].at[3] = 0.0;
                continue;
            };
            let from = (at - side / 2.0).clamp(DVec2::ZERO, DVec2::splat(s.track.world - side));
            let [x, z, _, done] = s.layers[which].at.map(f64::from);
            if done == 0.0 || (from - DVec2::new(x, z)).abs().max_element() > side * 0.12 {
                self.paint(s, which, from, side);
            }
        }
    }

    pub fn target(&self, w: u32, h: u32) -> Target {
        let to = TextureUsages::RENDER_ATTACHMENT;
        let view = |t: Texture| t.create_view(&Default::default());
        Target {
            deep: view(self.gpu.texture(w, h, 1, self.samples, DEPTH, to)),
            many: (self.samples > 1).then(|| view(self.gpu.texture(w, h, 1, self.samples, self.format, to))),
            w, h,
        }
    }

    /// Draws what a camera sees, or with none the whole map from straight above.
    pub fn draw(&self, e: &mut CommandEncoder, s: &Scene, c: Option<&Camera>, sky: bool, to: &TextureView, t: &Target) {
        let world = s.track.world as f32;
        let (eye, ahead, right, up, view, px) = match c {
            Some(c) => {
                let (ahead, right, up) = c.axes();
                let k = (c.fov.to_radians() / 2.0).tan();
                let tall = k * t.h as f64 / t.w as f64;
                let look = Mat4::look_to_rh(c.eye.as_vec3(), ahead.as_vec3(), up.as_vec3());
                let lens = Mat4::perspective_infinite_reverse_rh(2.0 * (tall.atan() as f32), t.w as f32 / t.h as f32, NEAR);
                (c.eye.as_vec3(), ahead.as_vec3(), (right * k).as_vec3(), (up * tall).as_vec3(), lens * look, (2.0 * k / t.w as f64) as f32)
            }
            None => {
                let (lo, hi) = s.pieces.iter().fold((f32::MAX, f32::MIN), |(a, b), p| (a.min(p.1.y), b.max(p.2.y)));
                let look = Mat4::look_to_rh(Vec3::new(0.0, hi + 10.0, 0.0), Vec3::NEG_Y, Vec3::NEG_Z);
                let lens = Mat4::orthographic_rh(0.0, world, -world, 0.0, hi - lo + 100.0, 0.0);
                (Vec3::ZERO, Vec3::NEG_Y, Vec3::X, Vec3::NEG_Z, lens * look, world / t.w as f32)
            }
        };
        let [way, sun, shade] = s.track.light(s.low);
        let mut u: Vec<f32> = view.to_cols_array().to_vec();
        let four = |v: Vec3, w: f32| [v.x, v.y, v.z, w];
        for v in [four(eye, 1.0), four(sun.into(), 0.0), four(shade.into(), 0.0), [world, s.track.scale as f32, s.track.n as f32, sky as u8 as f32],
                  s.layers[0].at, s.layers[1].at, s.layers[2].at, four(ahead, 0.0), four(right, 0.0), four(up, 0.0), four(Vec3::from(way).normalize_or_zero(), 0.0)] {
            u.extend(v);
        }
        self.gpu.queue.write_buffer(&s.uniform, 0, bytemuck::cast_slice(&u));

        // each piece in view, with as many points as show: about one every pixel and a half
        let rows: [Vec4; 4] = std::array::from_fn(|i| view.row(i));
        let planes = [rows[3] + rows[0], rows[3] - rows[0], rows[3] + rows[1], rows[3] - rows[1]];
        let mut by: [Vec<[u32; 3]>; STRIDES] = Default::default();
        for (first, lo, hi) in &s.pieces {
            if planes.iter().any(|p| {
                let far = Vec3::select(p.truncate().cmpgt(Vec3::ZERO), *hi, *lo);
                p.truncate().dot(far) + p.w < 0.0
            }) {
                continue;
            }
            let size = if c.is_some() { (eye.clamp(*lo, *hi) - eye).length() * px } else { px };
            let level = ((size * 1.5 / s.track.scale as f32).max(1.0).log2() as usize).min(STRIDES - 1);
            by[level].push([first[0], first[1], 1 << level]);
        }
        let all = by.concat();
        let pieces = self.gpu.device.create_buffer_init(&util::BufferInitDescriptor {
            label: None, contents: bytemuck::cast_slice(if all.is_empty() { &[[0u32; 3]] } else { &all[..] }), usage: BufferUsages::VERTEX,
        });
        let (stood, batches) = self.stood(s, c, eye, ahead, &planes, px);
        let mut p = e.begin_render_pass(&RenderPassDescriptor {
            label: None,
            color_attachments: &[Some(RenderPassColorAttachment {
                view: t.many.as_ref().unwrap_or(to), resolve_target: t.many.as_ref().map(|_| to),
                ops: Operations { load: LoadOp::Clear(Color::BLACK), store: if t.many.is_some() { StoreOp::Discard } else { StoreOp::Store } },
            })],
            depth_stencil_attachment: Some(RenderPassDepthStencilAttachment {
                view: &t.deep, depth_ops: Some(Operations { load: LoadOp::Clear(0.0), store: StoreOp::Discard }), stencil_ops: None,
            }),
            ..Default::default()
        });
        p.set_bind_group(0, &s.bind, &[]);
        p.set_pipeline(&self.ground);
        p.set_vertex_buffer(0, pieces.slice(..));
        p.set_index_buffer(self.index.slice(..), IndexFormat::Uint16);
        let mut from = 0;
        for (level, some) in by.iter().enumerate() {
            let to = from + some.len() as u32;
            if to > from {
                p.draw_indexed(self.ranges[level].clone(), 0, from..to);
            }
            from = to;
        }
        p.set_pipeline(&self.sky);
        p.draw(0..3, 0..1);
        if let Some(stood) = stood {
            p.set_vertex_buffer(0, s.corners.slice(..));
            p.set_vertex_buffer(1, stood.slice(..));
            p.set_index_buffer(s.index.slice(..), IndexFormat::Uint32);
            for pipeline in [&self.solid, &self.soft] {
                p.set_pipeline(pipeline);
                for (pic, corners, some) in &batches {
                    p.set_bind_group(1, &s.looks[*pic], &[]);
                    p.draw_indexed(corners.clone(), 0, some.clone());
                }
            }
        }
    }

    /// The props in view, those with the same picture and model together: picture, corners, and which of the buffer.
    #[allow(clippy::type_complexity)]
    fn stood(&self, s: &Scene, c: Option<&Camera>, eye: Vec3, ahead: Vec3, planes: &[Vec4], px: f32)
        -> (Option<Buffer>, Vec<(usize, std::ops::Range<u32>, std::ops::Range<u32>)>) {
        if !s.props {
            return (None, vec![]);
        }
        let (all, world) = (&s.track.props, s.track.world as f32);
        let away = c.is_none() || eye.x < 0.0 || eye.z < 0.0 || eye.x > world || eye.z > world;
        // how far off a ball is, unless it is out of view or smaller than half a pixel
        let far = |mid: Vec3, reach: f32| {
            let off = (mid - eye).length();
            let small = if c.is_some() { reach < 0.25 * px * off } else { reach < 0.25 * px };
            (!small && planes.iter().all(|p| p.truncate().dot(mid) + p.w > -reach * p.truncate().length())).then_some(off)
        };
        let mut some: Vec<(usize, usize, usize, Stood)> = Vec::new();
        for p in &all.props {
            let m = &all.models[p.model];
            if m.big && (away || eye.y > p.at.y + m.top) {
                continue; // a stadium's roof and walls, seen from outside, would hide the track
            }
            let mid = p.at + p.side * m.middle.x + p.up * m.middle.y + p.side.cross(p.up) * m.middle.z;
            if let Some(off) = far(mid, m.reach) {
                // from above, everything is as far away as its pixels are small
                let off = if c.is_some() { off } else { px * 1024.0 };
                let level = m.levels.iter().rposition(|l| l.0 <= off).unwrap_or(0);
                some.push((p.pic, p.model, level, Stood { at: p.at.into(), side: p.side.into(), up: p.up.into(), size: [1.0; 2], tint: [255; 4] }));
            }
        }
        let (sin, cos) = (-ahead.x).atan2(-ahead.z).sin_cos(); // billboards stand straight on any ground
        for b in all.boards.iter().filter(|_| c.is_some()) {
            if far(b.at + Vec3::Y * b.high / 2.0, b.wide.hypot(b.high) / 2.0).is_some() {
                some.push((b.pic, 0, 0, Stood { at: b.at.into(), side: [cos, 0.0, -sin], up: [0.0, 1.0, 0.0], size: [b.wide, b.high], tint: b.tint }));
            }
        }
        if some.is_empty() {
            return (None, vec![]);
        }
        // within a batch the furthest first, so that leaves mix with what is behind them and not with the sky
        let deep = |p: &Stood| (Vec3::from(p.at) - eye).dot(ahead);
        some.sort_by(|a, b| (a.0, a.1, a.2).cmp(&(b.0, b.1, b.2)).then(deep(&b.3).total_cmp(&deep(&a.3))));
        let mut batches: Vec<(usize, std::ops::Range<u32>, std::ops::Range<u32>)> = Vec::new();
        for (i, group) in some.chunk_by(|a, b| (a.0, a.1, a.2) == (b.0, b.1, b.2)).scan(0, |at, g| { *at += g.len(); Some((*at - g.len(), g)) }) {
            batches.push((group[0].0, all.models[group[0].1].levels[group[0].2].1.clone(), i as u32..(i + group.len()) as u32));
        }
        let stood: Vec<Stood> = some.iter().map(|p| p.3).collect();
        let stood = self.gpu.device.create_buffer_init(&util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&stood), usage: BufferUsages::VERTEX });
        (Some(stood), batches)
    }

    /// A finished picture: drawn twice the size, then halved, for clean edges.
    pub fn still(&self, s: &mut Scene, c: Option<(Camera, Option<DVec2>)>, w: u32, h: u32) -> Res<image::RgbImage> {
        let g = &self.gpu;
        let (bw, bh) = (w * 2, h * 2);
        if bw.max(bh) > g.device.limits().max_texture_dimension_2d {
            return Err(format!("a picture {w} pixels wide is more than this graphics card can draw"));
        }
        let near = c.and_then(|c| c.1);
        self.focus(s, near);
        let big = g.texture(bw, bh, 1, 1, PAINT, TextureUsages::RENDER_ATTACHMENT | TextureUsages::COPY_SRC);
        let mut e = self.begin();
        self.draw(&mut e, s, c.as_ref().map(|c| &c.0), near.is_some(), &big.create_view(&Default::default()), &self.target(bw, bh));
        let px = self.read(e, &big, |data, row| {
            let mut px = vec![0u8; (w * h * 3) as usize];
            px.par_chunks_mut(w as usize * 3).enumerate().for_each(|(j, line)| {
                let (a, b) = (&data[2 * j * row..], &data[(2 * j + 1) * row..]);
                for (i, o) in line.iter_mut().enumerate() {
                    let k = i / 3 * 8 + i % 3;
                    *o = ((a[k] as u32 + a[k + 4] as u32 + b[k] as u32 + b[k + 4] as u32 + 2) / 4) as u8;
                }
            });
            px
        })?;
        image::RgbImage::from_raw(w, h, px).ok_or("the picture came out the wrong size".into())
    }

    /// What the window shows, without the panel over it.
    pub fn snap(&self, s: &Scene, c: &Camera, w: u32, h: u32) -> Res<image::RgbImage> {
        let t = self.gpu.texture(w, h, 1, 1, self.format, TextureUsages::RENDER_ATTACHMENT | TextureUsages::COPY_SRC);
        let mut e = self.begin();
        self.draw(&mut e, s, Some(c), true, &t.create_view(&Default::default()), &self.target(w, h));
        let blue = matches!(self.format, TextureFormat::Bgra8Unorm | TextureFormat::Bgra8UnormSrgb);
        let px = self.read(e, &t, |data, row| {
            data.chunks(row).flat_map(|l| l[..w as usize * 4].chunks_exact(4))
                .flat_map(|p| if blue { [p[2], p[1], p[0]] } else { [p[0], p[1], p[2]] }).collect()
        })?;
        image::RgbImage::from_raw(w, h, px).ok_or("the picture came out the wrong size".into())
    }

    /// Finishes these orders, and hands over the picture they made and the bytes from one row to the next.
    fn read<T>(&self, mut e: CommandEncoder, t: &Texture, f: impl FnOnce(&[u8], usize) -> T) -> Res<T> {
        let mut out = self.fetch(&mut e, t, None);
        out.sent = Some(self.gpu.queue.submit([e.finish()]));
        self.got(&out, f)
    }

    fn fetch(&self, e: &mut CommandEncoder, t: &Texture, again: Option<Fetch>) -> Fetch {
        let row = (t.width() * t.format().block_copy_size(None).unwrap()).next_multiple_of(COPY_BYTES_PER_ROW_ALIGNMENT);
        let out = again.unwrap_or_else(|| Fetch { row, sent: None, data: self.gpu.device.create_buffer(&BufferDescriptor {
            label: None, size: row as u64 * t.height() as u64, usage: BufferUsages::COPY_DST | BufferUsages::MAP_READ, mapped_at_creation: false,
        }) });
        e.copy_texture_to_buffer(t.as_image_copy(),
            TexelCopyBufferInfo { buffer: &out.data, layout: TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(row), rows_per_image: None } }, t.size());
        out
    }

    fn got<T>(&self, b: &Fetch, f: impl FnOnce(&[u8], usize) -> T) -> Res<T> {
        let (tx, rx) = std::sync::mpsc::channel();
        b.data.slice(..).map_async(MapMode::Read, move |r| drop(tx.send(r)));
        self.gpu.device.poll(b.sent.clone().map_or(Maintain::Wait, Maintain::WaitForSubmissionIndex));
        rx.recv().map_err(|e| e.to_string())?.map_err(|e| e.to_string())?;
        let done = f(&b.data.slice(..).get_mapped_range(), b.row as usize);
        b.data.unmap();
        Ok(done)
    }

    /// Draws what each camera sees, and hands the pictures over in turn as `film.wgsl` lays them out, with the bytes from
    /// one row to the next. The graphics card draws the next ones meanwhile.
    pub fn film(&self, s: &mut Scene, cameras: impl Iterator<Item = Camera>, w: u32, h: u32, mut each: impl FnMut(&[u8], usize) -> Res<()>) -> Res<()> {
        let (g, d) = (&self.gpu, &self.gpu.device);
        if 2 * w > d.limits().max_texture_dimension_2d {
            return Err(format!("a video {w} pixels wide is more than this graphics card can draw"));
        }
        let module = d.create_shader_module(include_wgsl!("film.wgsl"));
        let turn = d.create_render_pipeline(&RenderPipelineDescriptor {
            label: Some("film"), layout: None, primitive: Default::default(), depth_stencil: None, multisample: Default::default(), multiview: None, cache: None,
            vertex: VertexState { module: &module, entry_point: Some("film_v"), compilation_options: Default::default(), buffers: &[] },
            fragment: Some(FragmentState { module: &module, entry_point: Some("film_f"), compilation_options: Default::default(),
                targets: &[Some(TextureFormat::R8Unorm.into())] }),
        });
        let big = g.texture(2 * w, 2 * h, 1, 1, self.format, TextureUsages::RENDER_ATTACHMENT | TextureUsages::TEXTURE_BINDING);
        let small = g.texture(w, h * 3 / 2, 1, 1, TextureFormat::R8Unorm, TextureUsages::RENDER_ATTACHMENT | TextureUsages::COPY_SRC);
        let (big, to, deep) = (big.create_view(&Default::default()), small.create_view(&Default::default()), self.target(2 * w, 2 * h));
        let from = d.create_bind_group(&BindGroupDescriptor { label: None, layout: &turn.get_bind_group_layout(0),
            entries: &[BindGroupEntry { binding: 0, resource: BindingResource::TextureView(&big) }] });
        let mut on = std::collections::VecDeque::<Fetch>::new();
        for c in cameras {
            let free = if on.len() < 3 { None } else {
                let b = on.pop_front().unwrap();
                self.got(&b, &mut each)??;
                Some(b)
            };
            self.focus(s, Some(ahead_of(&c)));
            let mut e = self.begin();
            self.draw(&mut e, s, Some(&c), true, &big, &deep);
            {
                let mut p = pass(&mut e, &to, LoadOp::Clear(Color::BLACK));
                p.set_pipeline(&turn);
                p.set_bind_group(0, &from, &[]);
                p.draw(0..3, 0..1);
            }
            let mut b = self.fetch(&mut e, &small, free);
            b.sent = Some(g.queue.submit([e.finish()]));
            on.push_back(b);
        }
        on.iter().try_for_each(|b| self.got(b, &mut each)?)
    }
}

/// A picture on its way back from the graphics card.
struct Fetch {
    data: Buffer,
    row: u32, // bytes
    sent: Option<SubmissionIndex>,
}

pub struct Target {
    deep: TextureView,
    many: Option<TextureView>,
    pub w: u32,
    pub h: u32,
}

fn pass<'a>(e: &'a mut CommandEncoder, to: &TextureView, load: LoadOp<Color>) -> RenderPass<'a> {
    e.begin_render_pass(&RenderPassDescriptor {
        color_attachments: &[Some(RenderPassColorAttachment { view: to, resolve_target: None, ops: Operations { load, store: StoreOp::Store } })],
        ..Default::default()
    })
}

/// A number from 0 to 1 in half precision.
fn half(v: f32) -> u16 {
    if v < 6.2e-5 {
        return (v * 16777216.0) as u16;
    }
    let b = v.to_bits() + 0x1000;
    (((b >> 23) - 112) << 10 | (b >> 13 & 0x3ff)) as u16
}

/// Where the ground is painted finest for a camera that flies: a little ahead of it.
pub fn ahead_of(c: &Camera) -> DVec2 {
    let a = c.axes().0;
    let flat = DVec3::new(a.x, 0.0, a.z).normalize_or_zero() * 60.0;
    DVec2::new(c.eye.x + flat.x, c.eye.z + flat.z)
}

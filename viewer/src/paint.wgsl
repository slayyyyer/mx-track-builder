@group(0) @binding(0) var<uniform> area: vec4f;     // x0, z0, side, world
@group(1) @binding(0) var picture: texture_2d<f32>;
@group(1) @binding(1) var how: sampler;

struct Spot {
    @builtin(position) at: vec4f,
    @location(0) uv: vec2f,
};

@vertex fn decal_v(@builtin(vertex_index) k: u32, @location(0) mid: vec2f, @location(1) turn: f32, @location(2) size: vec2f) -> Spot {
    let uv = vec2f(f32(k & 1u), f32(k >> 1u));
    let p = (uv - 0.5) * size;
    let c = cos(turn);
    let n = sin(turn);
    let q = (mid + vec2f(p.x * c + p.y * n, p.y * c - p.x * n) - area.xy) / area.z;
    return Spot(vec4f(q.x * 2.0 - 1.0, 1.0 - q.y * 2.0, 0.0, 1.0), uv);
}

@vertex fn bare_v(@builtin(vertex_index) k: u32) -> Spot {
    let uv = vec2f(f32((k << 1u) & 2u), f32(k & 2u));
    return Spot(vec4f(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0, 0.0, 1.0), (area.xy + uv * area.z) / area.w);
}

@vertex fn copy_v(@builtin(vertex_index) k: u32) -> Spot {
    let uv = vec2f(f32((k << 1u) & 2u), f32(k & 2u));
    return Spot(vec4f(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0, 0.0, 1.0), uv);
}

@fragment fn show(w: Spot) -> @location(0) vec4f {
    return textureSample(picture, how, w.uv);
}

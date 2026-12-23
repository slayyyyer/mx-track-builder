struct Scene {
    view: mat4x4f,
    eye: vec4f,
    sun: vec4f,
    shade: vec4f,
    geo: vec4f,
    layers: array<vec4f, 3>,
    ahead: vec4f,
    right: vec4f,
    up: vec4f,
    way: vec4f,                 // to the sun
};
@group(0) @binding(0) var<uniform> s: Scene;
@group(1) @binding(0) var picture: texture_2d<f32>;
@group(1) @binding(1) var how: sampler;

struct Prop {
    @builtin(position) at: vec4f,
    @location(0) uv: vec2f,
    @location(1) light: vec3f,
};

@vertex fn prop_v(@location(0) p: vec3f, @location(1) out: vec3f, @location(2) uv: vec2f,
                  @location(3) at: vec3f, @location(4) turn: f32, @location(5) size: vec2f, @location(6) tint: vec4f) -> Prop {
    let c = cos(turn);
    let n = sin(turn);
    let q = vec3f(p.xy * size, p.z);
    let w = at + vec3f(q.x * c + q.z * n, q.y, q.z * c - q.x * n);
    let o = vec3f(out.x * c + out.z * n, out.y, out.z * c - out.x * n);
    let lit = max(dot(o, s.way.xyz), 0.0) / max(length(o), 1e-6);
    return Prop(s.view * vec4f(w, 1.0), uv, tint.rgb * (s.shade.rgb + s.sun.rgb * lit));
}

fn colour(p: Prop) -> vec4f {
    let c = textureSample(picture, how, p.uv);
    return vec4f(min(c.rgb * p.light, vec3f(c.a)), c.a);
}

// What is mostly solid hides what is behind it; the rest is laid over the finished picture.
@fragment fn solid_f(p: Prop) -> @location(0) vec4f {
    let c = colour(p);
    if (c.a < 0.5) { discard; }
    return c;
}

@fragment fn soft_f(p: Prop) -> @location(0) vec4f {
    let c = colour(p);
    if (c.a >= 0.5 || c.a < 0.01) { discard; }
    return c;
}

struct Scene {
    view: mat4x4f,
    eye: vec4f,
    sun: vec4f,
    shade: vec4f,
    geo: vec4f,                 // world, feet per height, heights a side, 1 to show the sky
    layers: array<vec4f, 3>,    // x0, z0, side, 1 if painted
    ahead: vec4f,
    right: vec4f,
    up: vec4f,
};
@group(0) @binding(0) var<uniform> s: Scene;
@group(0) @binding(1) var heights: texture_2d<f32>;
@group(0) @binding(2) var light: texture_2d<f32>;
@group(0) @binding(3) var paint0: texture_2d<f32>;
@group(0) @binding(4) var paint1: texture_2d<f32>;
@group(0) @binding(5) var paint2: texture_2d<f32>;
@group(0) @binding(6) var smooth_: sampler;
@group(0) @binding(7) var north: texture_2d<f32>;
@group(0) @binding(8) var east: texture_2d<f32>;
@group(0) @binding(9) var south: texture_2d<f32>;
@group(0) @binding(10) var west: texture_2d<f32>;

struct Ground {
    @builtin(position) at: vec4f,
    @location(0) xz: vec2f,
};

// A corner of a 64 by 64 piece of ground. Those from 8192 on hang below its edges, to close the gaps between
// neighbours drawn with fewer points.
@vertex fn ground_v(@builtin(vertex_index) k: u32, @location(0) piece: vec3u) -> Ground {
    let q = k & 8191u;
    let last = u32(s.geo.z) - 1u;
    let c = min(piece.xy + vec2u(q % 65u, q / 65u), vec2u(last));
    var y = textureLoad(heights, c, 0).r;
    if (k >= 8192u && all(c > vec2u(0u)) && all(c < vec2u(last))) {
        y -= 2.0 + 2.0 * f32(piece.z) * s.geo.y;
    }
    let xz = vec2f(c) * s.geo.y;
    return Ground(s.view * vec4f(xz.x, y, xz.y, 1.0), xz);
}

fn inside(i: i32, xz: vec2f) -> vec3f {
    let l = s.layers[i];
    let uv = (xz - l.xy) / l.z;
    let edge = min(min(uv.x, uv.y), min(1.0 - uv.x, 1.0 - uv.y));
    return vec3f(uv, l.w * smoothstep(0.0, 0.05, edge));
}

@fragment fn ground_f(g: Ground) -> @location(0) vec4f {
    let b = inside(1, g.xz);
    let c = inside(2, g.xz);
    var paint = textureSample(paint0, smooth_, (g.xz - s.layers[0].xy) / s.layers[0].z).rgb;
    paint = mix(paint, textureSample(paint1, smooth_, b.xy).rgb, b.z);
    paint = mix(paint, textureSample(paint2, smooth_, c.xy).rgb, c.z);
    let lit = textureSample(light, smooth_, (g.xz / s.geo.y + 0.5) / s.geo.z).r;
    return vec4f(clamp(paint * (s.shade.rgb + s.sun.rgb * lit), vec3f(0.0), vec3f(1.0)), 1.0);
}

struct Whole {
    @builtin(position) at: vec4f,
    @location(0) uv: vec2f,      // 0 to 1 from the top left
};

@vertex fn whole_v(@builtin(vertex_index) k: u32) -> Whole {
    let uv = vec2f(f32((k << 1u) & 2u), f32(k & 2u));
    return Whole(vec4f(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0, 0.0, 1.0), uv);
}

// The sides of a cube around you. Past 45 degrees up or down their edges carry on.
@fragment fn sky_f(w: Whole) -> @location(0) vec4f {
    if (s.geo.w == 0.0) { return vec4f(28.0, 30.0, 34.0, 255.0) / 255.0; }
    let d = s.ahead.xyz + s.right.xyz * (w.uv.x * 2.0 - 1.0) + s.up.xyz * (1.0 - w.uv.y * 2.0);
    let deep = max(abs(d.x), abs(d.z));
    let v = clamp(-d.y / deep, -1.0, 1.0) * 0.5 + 0.5;
    if (abs(d.z) >= abs(d.x)) {
        if (d.z < 0.0) { return textureSampleLevel(north, smooth_, vec2f(d.x / deep * 0.5 + 0.5, v), 0.0); }
        return textureSampleLevel(south, smooth_, vec2f(-d.x / deep * 0.5 + 0.5, v), 0.0);
    }
    if (d.x > 0.0) { return textureSampleLevel(east, smooth_, vec2f(d.z / deep * 0.5 + 0.5, v), 0.0); }
    return textureSampleLevel(west, smooth_, vec2f(-d.z / deep * 0.5 + 0.5, v), 0.0);
}

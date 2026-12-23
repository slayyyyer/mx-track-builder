// A picture drawn twice as large, as video wants it: h rows of brightness, then h / 2 of colour, one part blue and one
// part red by turns. Limited BT.709, which players take video of this size to be in.
@group(0) @binding(0) var big: texture_2d<f32>;

@vertex fn film_v(@builtin(vertex_index) k: u32) -> @builtin(position) vec4f {
    return vec4f(f32((k << 1u) & 2u) * 2.0 - 1.0, 1.0 - f32(k & 2u) * 2.0, 0.0, 1.0);
}

fn mean(at: vec2u, n: u32) -> vec3f {
    var sum = vec3f(0.0);
    for (var j = 0u; j < n; j++) {
        for (var i = 0u; i < n; i++) {
            sum += textureLoad(big, at + vec2u(i, j), 0).rgb;
        }
    }
    return sum / f32(n * n);
}

@fragment fn film_f(@builtin(position) at: vec4f) -> @location(0) vec4f {
    let p = vec2u(at.xy);
    let h = textureDimensions(big).y / 2u;
    let weigh = vec3f(0.2126, 0.7152, 0.0722);
    if (p.y < h) {
        return vec4f((16.0 + 219.0 * dot(mean(p * 2u, 2u), weigh)) / 255.0);
    }
    let c = mean(vec2u(p.x / 2u, p.y - h) * 4u, 4u);
    let y = dot(c, weigh);
    let v = select((c.b - y) / 1.8556, (c.r - y) / 1.5748, (p.x & 1u) == 1u);
    return vec4f((128.0 + 224.0 * v) / 255.0);
}

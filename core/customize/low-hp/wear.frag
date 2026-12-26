#version 440
// Made by core/tools/low-hp-shader.py from the desktop shell's own shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 u_size;
    vec2 u_origin;
    vec2 u_screen;
    float u_level;
    float u_full;
    float u_strength;
    float u_scale;
    vec3 u_hot;
    vec3 u_deep;
};
float hash(vec2 p) {
    vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}
vec2 hash2(vec2 p) { return vec2(hash(p), hash(p + 57.31)); }

float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { v += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 7.7; a *= 0.5; }
    return v;
}

// Angular chips: x is the chip's own random number, y a second one, z how far inside it this pixel is.
vec3 chips(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 near = vec2(0.0);
    float best = 8.0, next = 8.0;
    for (int y = -1; y <= 1; y++)
        for (int x = -1; x <= 1; x++) {
            vec2 c = vec2(float(x), float(y));
            vec2 d = c + hash2(i + c) - f;
            float l = dot(d, d);
            if (l < best) { next = best; best = l; near = c; } else next = min(next, l);
        }
    return vec3(hash(i + near + 3.7), hash(i + near + 19.1), sqrt(next) - sqrt(best));
}

void main() {
    vec2 p = (qt_TexCoord0 * u_size) + u_origin;
    vec2 d = min(p, u_screen - p);

    // How deep into the wear this pixel is: 1 on the edge, 0 at the reach. The corners take the most, the middle of a
    // side only fills in as the battery runs down, and the bottom, where the last line of text sits, takes the least.
    float low = p.y > u_screen.y * 0.5 ? 0.68 : 0.80;
    vec2 reach = mix(60.0, 114.0, u_level) * mix(0.84, 1.0, u_full) * (0.8 + 0.2 * u_strength) * vec2(1.0, low);
    vec2 s = max(vec2(0.0), 1.0 - d / reach);
    if (s.x + s.y <= 0.0) { fragColor = vec4(0.0); return; }
    vec2 far = exp(-d.yx / (u_screen.yx * mix(0.10, 0.26, u_level)));
    s *= mix(vec2(mix(0.38, 0.74, u_level)), vec2(1.0), far);
    float depth = s.x * s.x + s.y * s.y + 0.15 * s.x * s.y;

    // The spill is uneven along the edge, so it never looks like a frame.
    float spill = smoothstep(0.24, 0.76, fbm(p * 0.0125 + 3.0));
    float cover = depth * mix(0.30, 1.35, spill) * mix(0.66, 1.0, u_full) * mix(1.0, u_strength, 0.5);

    // Everything is scraped toward the middle: along is the way in, across is around it.
    vec2 m = p - 0.5 * u_screen;
    float along = length(m), across = atan(m.x, m.y) * 0.42 * u_screen.x;
    float bend = noise(p * 0.02) * 6.0;
    float scrape = fbm(vec2(along * 0.016, (across + bend) * 0.28));
    float grime = fbm(p * 0.09);

    // Three sizes of chip. Each fades in as the wear reaches its number, so the two pictures melt into each other.
    vec3 big = chips(vec2(along * 0.050, across * 0.095) + 1.1 * vec2(grime, fbm(p * 0.09 + 31.0)));
    vec3 small = chips(vec2(along * 0.14, across * 0.28) + 0.9 * vec2(grime, scrape));
    vec3 dust = chips(vec2(along * 0.38, across * 0.58) + 0.8 * vec2(scrape, grime));
    float bigOn = smoothstep(-0.03, 0.08, cover + 0.40 * (scrape - 0.5) - (big.x * 0.90 + 0.34));
    float smallOn = smoothstep(-0.03, 0.08, cover + 0.50 * (grime - 0.5) - (small.x * 0.95 + 0.24));
    float dustOn = smoothstep(-0.03, 0.08, cover * 0.9 + 0.70 * (grime - 0.48) - (dust.x * 0.95 + 0.16));
    float px = 1.0 / u_scale;

    // Everything thins out on its way in: near the text there is only a tint and a few specks.
    float body = smoothstep(0.0, 0.95, cover);
    float wash = min(0.85, 0.44 * u_strength * body * (0.5 + 0.5 * body));
    float dark = max(bigOn * step(0.40, big.y) * mix(0.55, 1.0, smoothstep(0.0, 0.10 * px, big.z)),
                     smallOn * step(0.50, small.y) * smoothstep(0.0, 0.26 * px, small.z));
    dark = max(dark, 0.8 * dustOn * step(0.46, dust.y) * smoothstep(0.0, 0.5 * px, dust.z));
    float scratch = smoothstep(0.55, 0.70, scrape) * smoothstep(0.02, 0.55, cover);
    float fleck = dustOn * step(dust.y, 0.16) * smoothstep(0.0, 0.5 * px, dust.z);
    float grain = hash(floor(p * u_scale)) - 0.5;

    // The red wash, dark chips, then what is lit: scratches, a few flecks and the broken rim.
    vec3 c = u_hot * wash;
    float a = wash;
    float tone = mix(big.y, small.y, smallOn) * 0.45 + grime * 0.55;
    vec3 chip = mix(u_deep, u_hot * 0.55, clamp(tone * 0.75, 0.0, 1.0));
    float solid = dark * min(0.94, mix(0.18, 0.62, body) * u_strength);
    c = mix(c, chip, solid);
    a = mix(a, 1.0, solid);
    float lit = min(0.85, max(scratch * 0.42, fleck * mix(0.18, 0.48, body)) * u_strength);
    c = mix(c, u_hot, lit);
    a = mix(a, 1.0, lit);
    float rim = exp(-min(d.x, d.y) / 1.5) * smoothstep(0.02, 0.6, cover) * min(1.0, mix(0.40, 0.70, u_level) * u_strength);
    c = mix(c, mix(u_hot, vec3(1.0, 0.70, 0.64), rim * 0.4), rim);
    a = mix(a, 1.0, rim);
    c *= 1.0 + grain * 0.20;
    a = clamp(a, 0.0, 1.0);
    fragColor = vec4(min(c, vec3(a)), a) * qt_Opacity;
}

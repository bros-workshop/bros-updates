// scene: bokeh
// kind: ambient
// fps: 20
// scale: 0.3 0.38 0.55
// title: twinkling out-of-focus lights drifting at different depths
// SPDX-License-Identifier: MIT
//
// The companion for the other monitors (and a calm hero of its own): soft discs of light in the deck's
// colors at four depths, the near ones big and faint, the far ones small and bright, drifting slowly
// upward and sideways and twinkling out of step. Cheap: one light per cell per layer, no clipping.

vec3 layer(vec2 p, float scale, float depth, float t, vec2 shift) {
    vec2 q = p * scale + shift + vec2(t * 0.012 * (1.0 + depth), t * (0.02 + depth * 0.03));
    vec2 cell = floor(q);
    vec2 h = hash22(cell + depth * 11.0);
    if (h.y > 0.30) return vec3(0.0);
    vec2 c = cell + 0.5 + (h - 0.5) * 0.4;
    float r = 0.17 + 0.13 * hash12(cell + 5.3 + depth);
    float d = length(q - c) / r;
    if (d > 1.05) return vec3(0.0);
    float blur = mix(0.6, 0.12, depth);
    float disc = smoothstep(1.0, 1.0 - blur, d);
    float rim = smoothstep(0.55, 0.98, d) * disc;
    float hue = hash12(cell + 2.9 + depth);
    vec3 col = rainbow(hue + t * 0.004);
    // twinkle: slow breathing, out of step, now and then a brief sparkle
    float tw = 0.55 + 0.45 * sin(t * (0.35 + h.x * 0.9) + h.y * 40.0);
    tw += 0.6 * pow(max(0.0, sin(t * (0.21 + h.y * 0.3) + h.x * 70.0)), 40.0);
    float b = mix(0.10, 0.55, depth) * tw;
    return col * (disc * 0.5 + rim * 0.55) * b;
}

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 70.0;
    vec2 p = (fc - 0.5 * u_res) / u_res.y;
    vec3 c = u_bg * 0.35 + mix(u_accent2, u_accent, 0.5 + 0.5 * p.y) * 0.02 * (0.6 + 0.8 * fbm(p * 1.2 + t * 0.01, 3));
    c += layer(p + u_pointer * 0.04, 1.2, 0.0, t, vec2(0.3, 0.7)) * 0.9;
    c += layer(p + u_pointer * 0.025, 2.0, 0.35, t, vec2(0.71, 0.2));
    c += layer(p + u_pointer * 0.015, 3.3, 0.7, t, vec2(0.13, 0.55));
    if (u_quality > 0) c += layer(p + u_pointer * 0.008, 5.0, 1.0, t, vec2(0.52, 0.91)) * 0.9;
    c *= (1.0 + 0.4 * u_energy) * mix(vec3(1.0), vec3(1.25, 0.5, 0.5), u_alarm * 0.6);
    return aces(c * 1.2) * smoothstep(0.0, 1.0, u_intro) * (1.0 - 0.5 * dot(p, p));
}

// scene: rainglass
// kind: hero
// fps: 30
// scale: 0.45 0.6 0.85
// pairs: bokeh
// title: neon city lights out of focus behind a rain-streaked pane - drops refract them and run down
// SPDX-License-Identifier: MIT
//
// Night city bokeh (three depths of soft discs with brighter rims, drifting like traffic, twinkling) seen
// through a cold pane of glass: tiny beads sit everywhere, bigger drops run down in stop-and-go and leave
// clear trails through the condensation, and every drop is a lens that shows the lights behind it small
// and sharp. Now and then a passing light throws an anamorphic flare. The pointer moves your head (the
// depths shift) and wipes the fogged glass where it passes; the wipe fogs over again.

// ---- the city behind: bokeh discs. Each layer has at most one light per cell, kept inside its cell (no
// clipping), with the cells offset per layer so no grid shows. Lights cluster at street level.
vec3 bokeh_layer(vec2 p, float scale, float depth, float t, float sharp, vec2 shift) {
    vec2 q = p * scale + shift;
    q.x += t * (0.02 + depth * 0.035) * (mod(floor(depth * 9.0), 2.0) < 1.0 ? 1.0 : -0.7);  // traffic drifting
    vec2 cell = floor(q);
    vec2 h = hash22(cell + depth * 17.3);
    vec2 center = cell + 0.5 + (h - 0.5) * 0.5;
    float r = (0.13 + 0.12 * hash12(cell + 3.7 + depth)) * mix(1.0, 0.35, sharp);
    float d = length(q - center) / r;
    if (d >= 1.0) return vec3(0.0);
    // the city's structure: dense along the street band, sparse above (decided per light, not per pixel)
    float py = (cell.y + 0.5 - shift.y) / scale;
    float street = smoothstep(0.55, -0.05, py) * smoothstep(-1.15, -0.6, py);
    float present = mix(0.16, 0.8, street) * (0.6 + 0.8 * vnoise(cell * 0.31 + depth * 3.0));
    if (h.y > present) return vec3(0.0);
    float edge = mix(0.08, 0.02, sharp);
    float disc = smoothstep(1.0, 1.0 - edge * 3.0, d);
    float rim = smoothstep(0.6, 0.97, d) * disc;
    float hue = hash12(cell + 9.1 + depth);
    vec3 col = hue < 0.5 ? rainbow(hue * 1.8 + depth * 0.3) : (hue < 0.78 ? vec3(1.0, 0.6, 0.3) : vec3(0.7, 0.82, 1.0));
    float tw = 0.72 + 0.28 * sin(t * (0.5 + h.x * 1.6) + h.y * 30.0);
    float b = (0.3 + 0.7 * h.x) * tw * (0.35 + 0.65 * depth) * (0.6 + 0.6 * street);
    return col * (disc * 0.5 + rim * 0.5) * b;
}

vec3 city(vec2 p, float t, float sharp) {
    vec3 c = vec3(0.0);
    vec2 pp = u_pointer;
    c += bokeh_layer(p + pp * 0.008, 5.5, 0.15, t, sharp, vec2(0.13, 0.71)) * 0.45;
    c += bokeh_layer(p + pp * 0.012, 4.1, 0.30, t, sharp, vec2(0.57, 0.29)) * 0.55;
    c += bokeh_layer(p + pp * 0.020, 2.9, 0.50, t, sharp, vec2(0.91, 0.43)) * 0.70;
    if (u_quality > 0) c += bokeh_layer(p + pp * 0.035, 1.9, 0.75, t, sharp, vec2(0.31, 0.83)) * 0.85;
    if (u_quality > 1) c += bokeh_layer(p + pp * 0.050, 1.3, 0.95, t, sharp, vec2(0.71, 0.11)) * 0.9;
    // the city's glow: warm along the street, a cool sky glow above, slow clouds of light in between
    float glowN = fbm(vec2(p.x * 0.8 + t * 0.01, p.y * 1.4), 3);
    c += mix(u_accent2, vec3(1.0, 0.5, 0.25), 0.45) * 0.07 * smoothstep(0.4, -0.8, p.y) * (0.6 + 0.8 * glowN);
    c += mix(u_accent, vec3(0.4, 0.5, 1.0), 0.5) * 0.025 * smoothstep(-0.3, 1.0, p.y) * (0.5 + glowN);
    return c;
}

// ---- rain: a running drop per cell (stop-and-go), its trail of beads, and the static beads
// returns xy = refraction offset, z = drop mask, w = clear-trail mask
vec4 running_drops(vec2 p, float t, float size) {
    vec2 q = p * size;
    float colw = 1.0;
    vec2 cell = vec2(floor(q.x / colw), 0.0);
    float h = hash11(cell.x * 7.31 + size);
    float speed = 0.18 + 0.25 * h;
    // stop-and-go: progress along the column
    float tt = t * speed + h * 10.0;
    float y = -(floor(tt) + smoothstep(0.0, 0.7, fract(tt)) * 1.0) * 1.4 + h * 4.0;
    float wob = sin(tt * 3.0 + h * 20.0) * 0.12;
    vec2 local = vec2(fract(q.x / colw) - 0.5 - wob * 0.3, q.y - mod(y, 7.0) + 3.5);
    local.y = mod(local.y + 3.5, 7.0) - 3.5;
    // The trail is narrower than the drop and centered on the same local x.
    if (abs(local.x) > 0.16) return vec4(0.0);
    vec2 e = local * vec2(1.0, 0.8);
    float r = 0.11 + 0.05 * h;
    float d = length(e) / r;
    float m = smoothstep(1.0, 0.85, d);
    vec2 off = -normalize(e + 1e-5) * (1.0 - d * d) * 0.06 * m;
    // its trail: a clear stripe above it with a few beads left behind
    float trail = smoothstep(0.07, 0.02, abs(local.x)) * 0.8 * smoothstep(-0.05, 0.3, local.y) * smoothstep(3.0, 0.4, local.y);
    float bead_y = fract(local.y * 3.0) - 0.5;
    vec2 be = vec2(local.x * 3.0, bead_y);
    float bd = length(be) / 0.16;
    float bead = smoothstep(1.0, 0.8, bd) * trail * step(0.35, hash11(floor(local.y * 3.0) + h * 40.0));
    off += -normalize(be + 1e-5) * (1.0 - bd * bd) * 0.02 * bead;
    return vec4(off, max(m, bead), trail);
}

vec3 static_beads(vec2 p, float t) {
    vec2 q = p * 9.0;
    vec2 cell = floor(q);
    vec2 h = hash22(cell);
    vec2 c = cell + 0.5 + (h - 0.5) * 0.7;
    float r = 0.08 + 0.18 * h.y * h.y;
    float life = 0.5 + 0.5 * sin(t * 0.07 + h.x * 40.0);          // beads come and go, slowly
    vec2 e = (q - c) * vec2(1.0, 0.9);
    float d = length(e) / r;
    float m = smoothstep(1.0, 0.8, d) * step(0.35, h.x) * smoothstep(0.2, 0.5, life);
    vec2 off = -normalize(e + 1e-5) * (1.0 - min(d * d, 1.0)) * 0.015 * m;
    return vec3(off, m);
}

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 50.0;
    float asp = u_res.x / u_res.y;
    vec2 p = (fc / u_res * 2.0 - 1.0) * vec2(asp, 1.0);
    float fade = smoothstep(0.0, 1.0, u_intro);

    // the pointer wipes the fogged glass (fogs back over ~4 s)
    float wipe = 0.0;
    for (int i = 0; i < 16; i++) {
        vec4 s = u_trail[i];
        if (s.z < 0.0) continue;
        float d = length(p - s.xy * vec2(asp, 1.0));
        wipe = max(wipe, smoothstep(0.16, 0.05, d) * exp(-s.z / 4.0));
    }

    vec4 r1 = running_drops(p, t, 3.0);
    vec4 r2 = u_quality > 0 ? running_drops(p + vec2(0.37, 1.3), t * 0.8, 5.0) : vec4(0.0);
    vec3 sb = static_beads(p, t);
    vec2 off = r1.xy + r2.xy + sb.xy;
    float drop = clamp(r1.z + r2.z + sb.z, 0.0, 1.0);
    float clear = clamp(max(max(r1.w, r2.w), wipe), 0.0, 1.0);

    // what the glass shows: through a drop the lights are small and sharp (each drop a lens), elsewhere
    // soft bokeh dimmed by the condensation unless a trail or a wipe cleared it
    float fog = 1.0 - clear;
    vec3 col;
    {
        vec3 soft = city(p, t, 0.0);
        // where a drop ran or a hand wiped, the glass is clear: the lights look crisper there
        if (clear > 0.02 && u_quality > 0) soft = mix(soft, city(p, t, 0.55) * 1.15, clear);
        // each drop is a lens: a magnified, brighter view of the lights behind it
        vec3 lens = drop > 0.01 ? city(p + off * 6.0, t, 0.5) * 1.7 : vec3(0.0);
        col = mix(soft * mix(1.0, 0.85, fog), lens, drop);
        col += vec3(0.011, 0.014, 0.022) * fog * (1.0 - drop);              // the cold haze of condensation
    }
    if (u_quality > 0) col *= 1.0 - 0.12 * fog * (1.0 - drop) * (fbm(p * 24.0, 2) - 0.5);
    // a drop catches a highlight at its upper edge and darkens at its lower rim
    col += vec3(0.85, 0.92, 1.0) * drop * smoothstep(0.01, 0.05, off.y) * 0.22;
    col *= 1.0 - drop * smoothstep(0.01, 0.05, -off.y) * 0.35;

    // a passing light: an anamorphic flare now and then
    float fl = smoothstep(0.0, 1.0, sin(t * 0.045 + 1.3)) * smoothstep(0.6, 1.0, sin(t * 0.11));
    if (fl > 0.001) {
        vec2 lp = vec2(sin(t * 0.08) * asp * 0.9, -0.25 + 0.1 * sin(t * 0.13));
        vec2 d = p - lp;
        vec3 fc2 = mix(vec3(0.6, 0.8, 1.0), u_accent, 0.4);
        col += fc2 * fl * (exp(-abs(d.y) * 60.0) * exp(-abs(d.x) * 0.9) * 0.35 + exp(-dot(d, d) * 40.0) * 0.5);
        col += fc2 * fl * 0.05 * smoothstep(0.12, 0.0, abs(length(p + lp * 0.6) - 0.08));
    }

    // a cold sheen on the pane and the night tint
    vec2 uv = fc / u_res;
    col += vec3(0.5, 0.6, 0.8) * 0.018 * exp(-pow((uv.x * 0.7 - uv.y + 0.3 + 0.2 * sin(t * 0.04)) * 4.0, 2.0));
    col *= 1.0 + 0.5 * u_energy;
    col *= mix(vec3(1.0), vec3(1.3, 0.5, 0.5), u_alarm * 0.7);
    col = aces(col * 1.3) * fade;
    vec2 v = uv - 0.5;
    return col * (1.0 - 0.6 * dot(v, v));
}

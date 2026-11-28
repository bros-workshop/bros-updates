// scene: plasma
// kind: hero
// fps: 30
// feedback: yes
// scale: 0.4 0.5 0.7
// pairs: lavalamp
// title: luminous fluid ink behind smoked glass - follows the pointer, fades slowly, stirs on its own
// SPDX-License-Identifier: MIT
//
// The cursor-fluid look as a small feedback fluid: the state is the ink (half-float RGB). Every step it
// is carried back along a curling flow (curl of a slow noise potential) plus the pointer's drag, fades
// slowly (~7 s), and receives new ink where the pointer moves - and from a few slow ghost emitters that
// wander in when nobody touches anything, so it always stirs a little. The display pass shades the ink
// like a glossy liquid from its own slope, lets dense ink glow white-hot, adds a soft bloom and puts a
// pane of smoked glass in front.

vec2 to_x(vec2 uv) { return (uv * 2.0 - 1.0) * vec2(u_res.x / u_res.y, 1.0); }

float potential(vec2 x, float t) { return fbm(x * 1.15 + vec2(t * 0.021, -t * 0.017), u_quality == 0 ? 2 : 3); }

vec2 curl(vec2 x, float t) {
    float e = 0.02;
    float a = potential(x + vec2(0.0, e), t), b = potential(x - vec2(0.0, e), t);
    float c = potential(x + vec2(e, 0.0), t), d = potential(x - vec2(e, 0.0), t);
    return vec2(a - b, -(c - d)) / (2.0 * e);
}

vec2 ghost(int j, float t) {
    float fj = float(j);
    return vec2(1.25 * sin(t * (0.067 + fj * 0.017) + fj * 2.1) + 0.35 * sin(t * 0.21 + fj),
                0.68 * sin(t * (0.049 + fj * 0.013) + fj * 1.3) + 0.2 * cos(t * 0.17 + fj * 3.0));
}

float seg_d(vec2 x, vec2 a, vec2 b) {
    vec2 pa = x - a, ba = b - a;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-6), 0.0, 1.0);
    return length(pa - ba * h);
}

vec4 scene_state(vec2 fc) {
    if (u_frame == 0) return vec4(0.0);
    float t = u_time + u_seed * 60.0;
    float asp = u_res.x / u_res.y;
    vec2 uv = fc / u_res;
    vec2 x = to_x(uv);
    // velocity: the slow curling flow + the pointer dragging the ink it passes through
    vec2 v = curl(x, t) * 0.16;
    vec2 p = u_pointer * vec2(asp, 1.0);
    vec2 pv = u_pointer_v * vec2(asp, 1.0);
    float near = exp(-dot(x - p, x - p) / 0.02);
    v += pv * near * 0.55;
    // eddies shed along the stroke's wake: small alternating vortices that curl the ink as it settles
    for (int i = 1; i < 7; i++) {
        vec4 s = u_trail[i];
        if (s.z < 0.0 || s.z > 3.0) continue;
        vec2 c = s.xy * vec2(asp, 1.0);
        vec2 dx = x - c;
        float k = exp(-dot(dx, dx) / 0.012) * exp(-s.z * 0.8) * clamp(s.w * 0.3, 0.0, 1.0);
        v += vec2(-dx.y, dx.x) * k * (mod(float(i), 2.0) < 1.0 ? 6.0 : -6.0);
    }
    if (u_energy > 0.02) {  // a key press: a soft push outwards from the middle
        vec2 dx = x;
        v += dx / (dot(dx, dx) + 0.05) * u_energy * 0.05;
    }
    // semi-Lagrangian advection (in uv: x spans 2*asp, y spans 2)
    vec2 back = uv - v * u_dt / vec2(2.0 * asp, 2.0);
    vec3 ink = texture(u_prev, back).rgb * exp(-u_dt / 9.0);

    // new ink where the pointer moves now
    vec4 s0 = u_trail[0], s1 = u_trail[1];
    if (s0.z >= 0.0 && s1.z >= 0.0 && s0.z < 0.25) {
        // ink by distance moved (slow strokes don't over-paint), a hot core in a softer halo
        float d = seg_d(x, s1.xy * vec2(asp, 1.0), p);
        float moved = length(pv) * u_dt;
        float r = 0.045;
        vec3 hue = rainbow(t * 0.09 + d * 0.8);
        ink += hue * (exp(-d * d / (r * r)) * 2.2 + exp(-d * d / (r * r * 6.0)) * 0.6) * clamp(moved * 14.0, 0.0, 1.2);
    }
    // the ghosts: always a little, more when idle
    float idle = (s0.z < 0.0) ? 1.0 : smoothstep(2.0, 5.0, s0.z);
    for (int j = 0; j < 3; j++) {
        float fj = float(j);
        float on = smoothstep(0.15, 0.75, 0.5 + 0.5 * sin(t * (0.041 + fj * 0.011) + fj * 2.4));
        float amt = on * (0.18 + 0.82 * idle) * (1.0 + 2.0 * (1.0 - u_intro));
        if (amt < 0.01) continue;
        vec2 g0 = ghost(j, t), g1 = ghost(j, t - u_dt);
        float d = seg_d(x, g1, g0);
        ink += rainbow(fj * 0.33 + t * 0.017) * (exp(-d * d / 0.0025) + 0.25 * exp(-d * d / 0.02)) * amt * u_dt * 3.0;
    }
    return vec4(min(ink, vec3(6.0)), 1.0);
}

vec3 dye(vec2 uv) { return texture(u_state, uv).rgb; }

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 60.0;
    vec2 uv = fc / u_res;
    vec2 px = 1.0 / u_res;
    vec3 c = dye(uv);
    float dens = dot(c, vec3(0.333));
    // slope of the ink -> glossy shading
    float dx = dot(dye(uv + vec2(px.x, 0.0)) - dye(uv - vec2(px.x, 0.0)), vec3(0.333));
    float dy = dot(dye(uv + vec2(0.0, px.y)) - dye(uv - vec2(0.0, px.y)), vec3(0.333));
    vec3 n = normalize(vec3(-dx * 3.0, -dy * 3.0, 1.0));
    vec3 L = normalize(vec3(-0.45, 0.55, 0.7));
    float diff = 0.78 + 0.22 * dot(n, L);
    float spec = pow(max(dot(reflect(-L, n), vec3(0.0, 0.0, 1.0)), 0.0), 28.0);
    // soft bloom from a few wide taps
    vec3 bloom = vec3(0.0);
    for (int i = 0; i < 6; i++) {
        float a = float(i) * 1.0472 + 0.3;
        bloom += dye(uv + vec2(cos(a), sin(a)) * px * 9.0) + dye(uv + vec2(cos(a + 0.5), sin(a + 0.5)) * px * 22.0);
    }
    bloom /= 12.0;

    vec3 base = u_bg * 0.32 + mix(u_accent2, u_accent, fbm(vec3(to_x(uv) * 1.1, t * 0.03), 3)) * 0.014;
    float body = 1.0 - exp(-dens * 1.3);
    vec3 hue = c / max(dens, 1e-4) * 0.333;
    hue = mix(vec3(dot(hue, vec3(0.333))), hue, 1.25);  // keep mixed inks saturated (neon, not pastel)
    hue = max(hue, 0.0);
    vec3 col = base * (1.0 - body) + hue * body * diff * 1.9;
    col += mix(hue, vec3(1.0), 0.45) * smoothstep(1.8, 4.5, dens) * 0.28;  // white-hot only where it is very dense
    col += vec3(1.0) * spec * body * 0.22;
    col += bloom * 0.34;
    col *= 1.0 + 0.6 * u_energy;
    col *= mix(vec3(1.0), vec3(1.25, 0.42, 0.42), u_alarm * 0.8);

    // smoked glass: a cool sheen sliding across, scanlines only in the bright ink
    float sheen = exp(-pow((uv.x * 0.8 + uv.y * 0.6 - 0.85 - 0.25 * sin(t * 0.05)) * 3.0, 2.0));
    col = col * 0.82 + vec3(0.55, 0.65, 0.9) * sheen * 0.02;
    col *= mix(1.0, 0.84 + 0.16 * hb_scanline(fc.y, u_res.y / 720.0), clamp(body, 0.0, 1.0) * 0.6);
    col = aces(col * 1.2) * smoothstep(0.0, 1.0, u_intro);
    vec2 v = uv - 0.5;
    return col * (1.0 - 0.7 * dot(v, v));
}

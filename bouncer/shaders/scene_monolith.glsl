// scene: monolith
// kind: hero
// fps: 30
// scale: 0.42 0.55 0.85
// pairs: shadows
// title: the boot ring as an object - a turning neon-glass ring over a wet mirror floor, haze and light shafts
// SPDX-License-Identifier: MIT
//
// The ring is the boot chain's keyframe (dropin: conic rainbow from 12 o'clock, clockwise, hot white core,
// glow + bloom) made physical: an upright glass tube hovering just above black water-glass, turning a
// little, breathing. Its light hangs in drifting haze as a halo and leaks out in slow shafts; the floor
// mirrors it through ripples and catches caustics. The entrance ignites it from 12 o'clock clockwise.

const float RING_R = 1.0;      // centerline radius
const float TUBE = 0.028;      // glass tube radius
const float FLOOR_Y = -1.02;
const vec3 RING_C = vec3(0.0, 0.10, 0.0);

struct Ring {
    vec3 n, up, right;
};

Ring ring_frame(float t) {
    float yaw = 0.40 * sin(t * 0.083) + 0.15 * sin(t * 0.031 + 1.7);
    float tilt = 0.05 * sin(t * 0.047 + 0.4);
    vec3 n = normalize(vec3(sin(yaw), sin(tilt), cos(yaw)));
    vec3 up = normalize(vec3(0.0, 1.0, 0.0) - n * n.y);
    Ring r;
    r.n = n;
    r.up = up;
    r.right = cross(up, n);
    return r;
}

// distance from p to the ring's centerline circle
float ring_d(vec3 p, Ring g) {
    vec3 q = p - RING_C;
    float h = dot(q, g.n);
    float rho = length(q - g.n * h);
    return sqrt((rho - RING_R) * (rho - RING_R) + h * h);
}
// angle around the ring at p (turns, 0 = 12 o'clock, clockwise as seen from the front)
float ring_a(vec3 p, Ring g) {
    vec3 q = p - RING_C;
    vec3 qi = q - g.n * dot(q, g.n);
    return fract(atan(dot(qi, g.right), dot(qi, g.up)) / TAU);
}

// the ignition: the lit part of the ring (0..1, sweeping clockwise from 12 o'clock); softer further out
float ignite_lead() { return clamp(u_intro * 1.15, 0.0, 1.0); }
float ignite_done() { return smoothstep(1.0, 1.15, u_intro * 1.15); }
float lit_mask(float a, float d) {
    float lead = ignite_lead();
    float w = 0.025 + d * 0.5;
    float as = a > 0.5 ? a - 1.0 : a;                     // signed around 12 o'clock: no seam at the wrap
    float front = smoothstep(lead + w * 0.3, lead - w, a);
    // just before 12 o'clock the light spills softly back from the start (continuous at the wrap)
    float m = as < 0.0 ? max(smoothstep(-w, 0.0, as) * smoothstep(0.0, w, lead), front) : front;
    return mix(m * smoothstep(-0.02, 0.06, lead), 1.0, ignite_done());
}

vec3 ring_color(float a, float t) { return rainbow(a + t * 0.03); }

// closest approach of the ray to the ring: coarse scan around the plane crossing, then refine
vec2 closest(vec3 ro, vec3 rd, Ring g, out float sbest) {
    float dn = dot(rd, g.n);
    float s0 = dot(RING_C - ro, g.n) / (abs(dn) > 1e-3 ? dn : (dn < 0.0 ? -1e-3 : 1e-3));
    s0 = clamp(s0, 0.0, 40.0);
    float best = 1e9;
    sbest = s0;
    const int K = 7;
    float span = 1.6;
    for (int i = 0; i < K; i++) {
        float s = max(s0 - span + 2.0 * span * float(i) / float(K - 1), 0.0);
        float d = ring_d(ro + rd * s, g);
        if (d < best) {
            best = d;
            sbest = s;
        }
    }
    float lo = max(sbest - 2.0 * span / float(K - 1), 0.0), hi = sbest + 2.0 * span / float(K - 1);
    int it = u_quality == 0 ? 6 : (u_quality == 1 ? 8 : 11);
    for (int i = 0; i < 11; i++) {
        if (i >= it) break;
        float m1 = lo + (hi - lo) * 0.382, m2 = lo + (hi - lo) * 0.618;
        if (ring_d(ro + rd * m1, g) < ring_d(ro + rd * m2, g)) hi = m2;
        else lo = m1;
    }
    sbest = 0.5 * (lo + hi);
    vec3 p = ro + rd * sbest;
    return vec2(ring_d(p, g), ring_a(p, g));
}

// the ring's light along a ray (blur widens everything: rough reflections)
vec3 ring_light(vec3 ro, vec3 rd, Ring g, float t, float blur, float bright, out float sb) {
    vec2 da = closest(ro, rd, g, sb);
    float d = da.x;
    float lit = lit_mask(da.y, d);
    vec3 c = ring_color(da.y, t);
    float w = TUBE * (1.0 + blur * 5.0);
    float s1 = 0.10 * (1.0 + blur * 2.0), s2 = 0.032 * (1.0 + blur * 3.0);
    float core = smoothstep(w * 1.25, w * 0.55, d);
    float hot = exp(-(d * d) / (w * w * 0.12)) * (1.0 - blur);
    float glow = 0.55 * exp(-d * d / (2.0 * s1 * s1)) + 0.42 * exp(-d * d / (2.0 * s2 * s2));
    float bloom = 0.10 / (1.0 + d * d * 4.0);
    // a glint of light traveling slowly around the glass, like a reflection catching the tube
    float ga = fract(da.y - t * 0.021);
    float glint = exp(-min(ga, 1.0 - ga) * 40.0) * (1.0 - blur);
    vec3 col = c * (core * 1.6 + glow * 0.75 + bloom) + vec3(1.0) * (hot * 0.95 + glint * core * 0.9 + glint * glow * 0.25);
    col *= lit * bright;
    // the comet head of the ignition: a round point of light at the sweep's front
    float done = ignite_done();
    if (done < 1.0 && u_intro > 0.0) {
        float a = ignite_lead() * TAU;
        vec3 ph = RING_C + RING_R * (sin(a) * g.right + cos(a) * g.up);
        vec3 w2 = ph - ro;
        float along = max(dot(w2, rd), 0.0);
        float dh = length(w2 - rd * along);
        float k = (1.0 - done) * smoothstep(0.0, 0.03, u_intro);
        col += (vec3(1.0) * exp(-dh * dh / (0.0016 * (1.0 + blur * 6.0))) * 1.6 + ring_color(ignite_lead(), t) * 0.35 / (1.0 + dh * dh * 60.0)) * k;
    }
    return col;
}

// the floor's slope: slow swell, a few drip rings that come and go, and the key-press ring
vec2 floor_slope(vec2 xz, float t) {
    vec2 g = vec2(0.0);
    g += 0.012 * vec2(cos(xz.x * 2.1 + t * 0.6), cos(xz.y * 1.7 - t * 0.45));
    g += 0.008 * vec2(cos(xz.y * 3.7 + xz.x * 1.3 + t * 0.9), cos(xz.x * 3.1 - t * 0.7));
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        float period = 8.0 + fi * 2.3;
        float cyc = floor((t + fi * 2.9) / period);
        float age = mod(t + fi * 2.9, period);
        vec2 c = (hash22(vec2(cyc, fi * 7.1)) - 0.5) * vec2(4.0, 3.0) + vec2(0.0, 0.3);
        vec2 dv = xz - c;
        float r = length(dv);
        float front = age * 0.5;
        // eased in (the drop lands) and out (no pop when the cycle wraps)
        float wave = sin((r - front) * 20.0) * exp(-abs(r - front) * 7.0) * exp(-age * 0.4) * smoothstep(0.0, 0.18, age) *
                     (1.0 - smoothstep(period - 1.2, period, age));
        g += dv / (r + 1e-3) * wave * 0.03;
    }
    if (u_energy > 0.01) {
        float r = length(xz);
        float front = (1.0 - u_energy) * 3.0 + 0.3;
        g += xz / (r + 1e-3) * sin((r - front) * 16.0) * exp(-abs(r - front) * 5.0) * u_energy * 0.06;
    }
    return g;
}

float caustics(vec2 p, float t) {
    vec2 q = p;
    float c = 0.0;
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        q += 0.55 * vec2(sin(q.y * 1.3 + t * (0.31 + fi * 0.07)), cos(q.x * 1.1 - t * (0.27 + fi * 0.05)));
        c += 1.0 / (1.0 + 30.0 * abs(sin(q.x * 2.3) * sin(q.y * 2.1)));
    }
    return c / 3.0;
}

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 40.0;
    vec2 uv = (fc - 0.5 * u_res) / u_res.y;
    // low camera over the water: the reflection sits right under the ring. The pointer tilts it.
    float yaw = u_pointer.x * 0.07 + 0.03 * sin(t * 0.05);
    float pitch = u_pointer.y * 0.04 + 0.01 * sin(t * 0.071);
    float dist = 6.3;
    vec3 ro = vec3(sin(yaw) * dist, -0.62 + pitch * 3.0, cos(yaw) * dist);
    vec3 ta = vec3(0.0, -0.22 + pitch * 1.5, 0.0);
    vec3 fw = normalize(ta - ro);
    vec3 rt = normalize(cross(fw, vec3(0.0, 1.0, 0.0)));
    vec3 upv = cross(rt, fw);
    float focal = 1.85;
    vec3 rd = normalize(fw * focal + uv.x * rt + uv.y * upv);

    Ring g = ring_frame(t);
    float breathe = 0.80 + 0.20 * sin(t * 0.69 + 0.9 * sin(t * 0.23));
    float bright = breathe * (1.0 + 0.8 * u_energy) * (1.0 - 0.6 * u_alarm * step(0.4, hash11(floor(t * 22.0))));
    float fade = smoothstep(0.2, 1.0, u_intro);

    // the void: near-black, a cool breath of light around the horizon
    vec3 col = u_bg * 0.30 + vec3(0.006, 0.008, 0.016) * exp(-abs(rd.y) * 9.0) * fade;

    // haze lit by the ring: drifting fog sampled at the ring's plane, brightest near the ring
    vec3 toC = RING_C - ro;
    float sc = dot(toC, fw);
    vec2 cs = vec2(dot(toC, rt), dot(toC, upv)) / sc * focal;
    float rr = RING_R * focal / sc;
    vec2 dv = uv - cs;
    float r = length(dv);
    float hueA = fract(atan(dv.x, dv.y) / TAU);
    vec2 dir2 = dv / max(r, 1e-4);
    {
        float fog = fbm(vec3(uv * 2.2, t * 0.035), u_quality == 0 ? 2 : 4);
        float nearRing = exp(-abs(r - rr) * 3.0);
        float inside = (1.0 - smoothstep(0.0, rr, r));
        vec3 hazeC = mix(ring_color(hueA, t), u_accent, 0.35);
        col += hazeC * nearRing * 0.075 * (0.3 + 1.4 * fog * fog) * breathe * fade;
        col += mix(u_accent, u_accent2, 0.5 + 0.5 * sin(t * 0.13)) * inside * 0.014 * (0.4 + fog) * breathe * fade;
        // shafts: the ring's light leaking outward in slow, uneven beams (noise on a circle: no seam)
        vec2 polar = dir2 * 3.4 + vec2(t * 0.012, -t * 0.009);
        float beams = fbm(vec3(polar, r * 1.1 - t * 0.04), u_quality == 0 ? 2 : 3);
        beams = smoothstep(0.50, 0.88, beams);
        float out_ = smoothstep(rr * 0.98, rr * 1.12, r) * exp(-(r - rr) * 1.7);
        col += ring_color(hueA, t) * beams * beams * out_ * 0.22 * breathe * fade;
    }

    // the wet mirror floor
    float floorMix = 0.0;
    if (rd.y < 0.0) {
        float s = (FLOOR_Y - ro.y) / rd.y;
        vec3 fp = ro + rd * s;
        vec2 sl = floor_slope(fp.xz, t);
        vec3 n = normalize(vec3(-sl.x, 1.0, -sl.y));
        vec3 rf = reflect(rd, n);
        float fres = 0.04 + 0.96 * pow(1.0 - max(dot(-rd, n), 0.0), 5.0);
        float rough = clamp(0.10 + length(fp.xz) * 0.05, 0.0, 0.7);
        float sbr;
        vec3 refl = ring_light(fp, rf, g, t, rough, bright, sbr);
        // the ring's light pooled on the floor, caustics crawling in it
        float dfl = ring_d(fp, g);
        float lit = lit_mask(ring_a(fp, g), dfl);
        float pool = 1.0 / (1.0 + dfl * dfl * 5.0);
        float cau = u_quality == 0 ? 0.35 : caustics(fp.xz * 1.8, t * 0.5);
        vec3 lightc = ring_color(ring_a(fp, g), t);
        vec3 fl = u_bg * 0.15 + lightc * pool * (0.02 + 0.10 * cau * cau) * lit * breathe;
        fl += refl * (0.35 + 0.65 * fres) * 0.85;
        float far = exp(-max(s - 6.0, 0.0) * 0.12);
        floorMix = smoothstep(0.0, 0.012, -rd.y);
        col = mix(col, fl * far * fade + col * 0.25, floorMix);
    }

    // the ring itself, in front of everything
    float sb;
    col += ring_light(ro, rd, g, t, 0.0, bright, sb);

    // dust motes in the light near the ring
    if (u_quality > 0) {
        vec2 dp = uv * 46.0 + vec2(t * 0.30, -t * 0.10);
        vec2 cell = floor(dp);
        vec2 h = hash22(cell);
        vec2 f = fract(dp) - 0.5 - (h - 0.5) * 0.6;
        float mote = smoothstep(0.09, 0.0, length(f)) * step(0.88, h.x);
        float near = exp(-abs(r - rr) * 2.5) * (1.0 - floorMix);
        col += mix(vec3(0.7, 0.8, 1.0), ring_color(hueA, t), 0.5) * mote * near * 0.22 * fade * (0.5 + 0.5 * sin(t * 1.7 + h.y * 40.0));
    }

    col = aces(col * 1.35);
    col *= 1.0 - 0.30 * dot(uv * vec2(0.6, 1.0), uv * vec2(0.6, 1.0));
    return col;
}

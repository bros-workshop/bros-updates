// common.glsl - prepended (after "#version 300 es") to EVERY vertex and fragment shader.
// Owner: integrator. The SURFACE pass author may tune the *internals* of igniteTime() (shape of the
// burn front), but must keep its name, signature and the meaning of its return value, because the
// flames and particles passes are built on it.
precision highp float;
precision highp int;

// ---------------------------------------------------------------- uniforms set for every program
uniform mat3  uProjection;  // framebuffer px (top-left origin, y down) -> clip xy
uniform mat3  uTexUV;       // window uv (0..1, top-left origin) -> texture coords for uWindow
uniform vec4  uBox;         // window rect in framebuffer px: x, y, w, h
uniform vec4  uBounds;      // effectBounds(): everything must be drawn inside this rect (fb px)
uniform vec2  uFbSize;      // framebuffer size in px
uniform float uProgress;    // 0..1 over the whole effect
uniform float uTime;        // seconds since start
uniform float uSeed;        // per-window random in [0,1)
uniform float uAlpha;       // window opacity multiplier
uniform float uScale;       // monitor scale: 1 logical px = uScale framebuffer px
uniform sampler2D uWindow;  // premultiplied RGBA snapshot of the window
// drip additions (fire colors + deck palette). The burn's default colors (uFire = 0) are untouched.
// DRIP_FIRE (compile-time, set by buildProgram): 0 inferno (the approved look), 1 spirit (blue), 2 hellfire (green),
// 3 cycling palette, 4 hand-picked temperature ramp. Inferno compiles without the color remapping.
#ifndef DRIP_FIRE
#define DRIP_FIRE 0
#endif
uniform vec3  uPalette[8];  // deck rainbow stops (sRGB 0..1), used by palette fire and the drop-in effects
uniform int   uPaletteN;    // number of valid stops (2..8)
float gFireHue = 0.0;       // palette fire: where on the deck palette this fragment/particle sits (set per shader)

// ---------------------------------------------------------------- helpers
vec2 pxToClip(vec2 px) { return (uProjection * vec3(px, 1.0)).xy; }
vec2 uvToPx(vec2 uv) { return uBox.xy + uv * uBox.zw; }
vec2 pxToUv(vec2 px) { return (px - uBox.xy) / uBox.zw; }
float boxAspect() { return uBox.z / max(uBox.w, 1.0); }

// Premultiplied window color at window-local uv (0..1). Transparent outside the window.
vec4 windowColor(vec2 uv) {
    if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) return vec4(0.0);
    vec2 tc = (uTexUV * vec3(uv, 1.0)).xy;
    return texture(uWindow, tc) * uAlpha;
}

// ---------------------------------------------------------------- hashing & noise
// hash11/12/22/31: David Hoskins, "Hash without Sine" (MIT License), https://www.shadertoy.com/view/4djSRW
float hash11(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }
float hash12(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * 0.1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }
vec2  hash22(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973)); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.xx + p3.yz) * p3.zy); }
vec3  hash31(float p) { vec3 p3 = fract(vec3(p) * vec3(0.1031, 0.1030, 0.0973)); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.xxy + p3.yzz) * p3.zyx); }

// Value noise in [0,1], smooth.
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1, 0)), u.x), mix(hash12(i + vec2(0, 1)), hash12(i + vec2(1, 1)), u.x), u.y);
}

// Gradient noise in [-1,1].
float gnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    vec2 g00 = hash22(i) * 2.0 - 1.0, g10 = hash22(i + vec2(1, 0)) * 2.0 - 1.0;
    vec2 g01 = hash22(i + vec2(0, 1)) * 2.0 - 1.0, g11 = hash22(i + vec2(1, 1)) * 2.0 - 1.0;
    float n00 = dot(g00, f), n10 = dot(g10, f - vec2(1, 0)), n01 = dot(g01, f - vec2(0, 1)), n11 = dot(g11, f - vec2(1, 1));
    return 1.4142 * mix(mix(n00, n10, u.x), mix(n01, n11, u.x), u.y);
}

// Fractal noise in roughly [-1,1]. Keep octaves small (<=5) for Iris Xe.
float fbm(vec2 p, int octaves) {
    float s = 0.0, a = 0.5;
    mat2 r = mat2(0.8, -0.6, 0.6, 0.8);
    for (int i = 0; i < 6; i++) {
        if (i >= octaves) break;
        s += a * gnoise(p);
        p = r * p * 2.03 + 17.1;
        a *= 0.5;
    }
    return s;
}

// Fire color ramp. t = 0 black, ~0.25 deep red, ~0.5 orange, ~0.75 yellow, 1 near-white. Linear-ish RGB.
vec3 blackbodyInferno(float t) {
    t = clamp(t, 0.0, 1.0);
    vec3 c = vec3(smoothstep(0.05, 0.45, t), smoothstep(0.30, 0.80, t), smoothstep(0.62, 1.0, t));
    return c * c * (1.0 + 2.5 * t * t);  // brighter as it gets hotter (values may exceed 1: use additively)
}

// Deck palette, cyclic: x in [0,1) walks through every stop and back to the first.
vec3 paletteAt(float x) {
    int n = clamp(uPaletteN, 2, 8);
    float f = fract(x) * float(n);
    int i = int(floor(f));
    vec3 a = uPalette[i % n], b = uPalette[(i + 1) % n];
    float u = f - float(i);
    return mix(a, b, u * u * (3.0 - 2.0 * u));
}

// Fire color variants: remap an inferno color c (at temperature t) to the selected fire.
//   spirit   = channel-swapped ramp: deep blue -> cyan -> white-hot
//   hellfire = channel-swapped ramp: deep green -> acid lime -> white-hot
//   palette  = cycling colors (hue from gFireHue) with white-hot cores
//   custom   = picked colors from hottest to coolest, with white heat at the center
vec3 fireRemap(vec3 c, float t) {
#if DRIP_FIRE == 1
    return vec3(0.55 * c.g * c.g / (1.0 + c.g) + 0.08 * c.b, 0.25 * c.r + 0.75 * c.g, c.r * 1.05);
#elif DRIP_FIRE == 2
    return vec3(0.45 * c.g, c.r * 0.95, 0.25 * c.g + 0.6 * c.b);
#elif DRIP_FIRE == 4
    int last = clamp(uPaletteN, 2, 4) - 1;
    float stop = (1.0 - smoothstep(0.46, 0.91, t)) * float(last);
    int from = min(int(stop), last - 1);
    vec3 hue = mix(uPalette[from], uPalette[from + 1], stop - float(from));
    // Leave a trace of light even for black stops. The temperature still drives
    // brightness, and only the hottest part of the flame goes white.
    float lum = dot(c, vec3(0.3, 0.55, 0.15));
    return mix(max(hue * hue, vec3(0.04)) * lum * 2.0, vec3(lum), smoothstep(0.77, 1.0, t));
#else
    float lum = dot(c, vec3(0.3, 0.55, 0.15));
    vec3 hue = paletteAt(gFireHue);
    return mix(hue * hue * lum * 1.9, vec3(lum), smoothstep(0.72, 1.0, t));
#endif
}
#if DRIP_FIRE == 0
#define blackbody blackbodyInferno
#define fireTint(c) (c)
#else
vec3 blackbody(float t) { return fireRemap(blackbodyInferno(t), clamp(t, 0.0, 1.0)); }
// Constant fire-light colors (spill, scorch) follow the selected fire too.
vec3 fireTint(vec3 c) { return fireRemap(c, 0.55); }
#endif

// ---------------------------------------------------------------- THE BURN FRONT CONTRACT
// BURN_END: progress by which every point of the window has ignited. After that, only ash/embers/
// smoke keep moving and fading until progress = 1.
const float BURN_END = 0.66;

// Returns the progress value in [0, BURN_END] at which the window point `uv` (0..1, top-left origin)
// catches fire (the burn front passes it). Deterministic for a given uSeed and window aspect.
// Everything downstream keys off this:
//   heat = uProgress - igniteTime(uv)   (<0: not burning yet, 0: the front is here, >0: burned for that long)
float igniteTime(vec2 uv) {
    // Window space: height = 1, x scaled by the aspect so the front spreads isotropically in pixels.
    float aspect = boxAspect();
    vec2 p = vec2(uv.x * aspect, uv.y);
    // ---- per-window parameters (all from uSeed; keep in sync with surface_front.glsl)
    vec3 ra = hash31(uSeed * 71.31 + 0.17);
    vec3 rb = hash31(uSeed * 29.17 + 3.71);
    // Primary source, low on the window: bottom edge (50%), low on a side (25%), low interior (25%).
    vec2 s0 = ra.z < 0.5 ? vec2((0.14 + 0.72 * ra.x) * aspect, 0.97)
            : ra.z < 0.75 ? vec2(ra.x < 0.5 ? 0.04 : aspect - 0.04, 0.68 + 0.26 * ra.y)
            : vec2((0.22 + 0.56 * ra.x) * aspect, 0.64 + 0.22 * ra.y);
    // Secondary spot fire on the other side, lit later (65% of windows). Its delay is expressed as
    // extra front distance so both fronts share one clock.
    vec2 s1 = vec2((s0.x < 0.5 * aspect ? 0.60 + 0.32 * rb.x : 0.08 + 0.32 * rb.x) * aspect, 0.42 + 0.5 * rb.y);
    float delay1 = rb.z < 0.65 ? 0.28 + 0.2 * fract(rb.x * 7.13 + rb.y) : 1e3;
    // Anisotropic "egg" metric: climbs ~2-2.6x faster than it spreads sideways, creeps down slower.
    float climb = 0.42 + 0.1 * ra.y;
    const vec2 SQ = vec2(1.0, 0.92);
    // Pacing: the latest point (corners / edge midpoints, noise-free) ignites just before BURN_END.
    float far = 0.0;
    for (int i = 0; i < 8; i++) {
        vec2 c = i < 4 ? vec2(float(i & 1), float(i >> 1)) : (i < 6 ? vec2(0.5, float(i - 4)) : vec2(float(i - 6), 0.5));
        c.x *= aspect;
        vec2 c0 = c - s0, c1 = c - s1;
        far = max(far, min(length(c0 * SQ) + climb * c0.y, length(c1 * SQ) + climb * c1.y + delay1));
    }
    vec2 o = hash22(vec2(uSeed * 17.0, 3.0)) * 64.0;
    // Domain warp (large curly lobes) + fractal detail stretched vertically (climbing tongues).
    vec2 w = vec2(gnoise(p * 1.5 + o), gnoise(p * 1.5 + o.yx + 31.7));
    float n = 0.6 * gnoise(p * vec2(4.6, 1.9) + w * 0.8 + o * 1.3) + 0.4 * gnoise(p * vec2(10.3, 5.1) + o.yx * 0.7);
    vec2 v0 = p - s0, v1 = p - s1;
    // Warp and noise fade in away from the sources so each fire starts as a clean growing spot.
    float a0 = smoothstep(0.0, 0.3, length(v0)), a1 = smoothstep(0.0, 0.3, length(v1));
    v0 += 0.15 * w * a0;
    v1 += 0.15 * w * a1;
    float d = min(length(v0 * SQ) + climb * v0.y + 0.2 * n * a0, length(v1 * SQ) + climb * v1.y + delay1 + 0.2 * n * a1);
    // Soft-saturate past 85% so noisy outliers near the last corner never plateau at BURN_END.
    float x = max(d / far, 0.0);
    x = x < 0.85 ? x : 0.85 + 0.15 * tanh((x - 0.85) / 0.15);
    // Accelerating spread (a fire grows): front distance ~ time^1.3.
    const float T0 = 0.02;
    return T0 + (BURN_END - T0) * pow(x, 0.78);
}

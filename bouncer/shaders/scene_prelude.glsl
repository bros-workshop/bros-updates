// scene_prelude.glsl - prepended to every background scene (shaders/scene_*.glsl). SPDX-License-Identifier: MIT
//
// A scene is one GLSL ES 3.00 fragment shader that defines   vec3 scene_color(vec2 fc)
// fc = gl_FragCoord.xy: pixels of the render target (u_res), origin bottom-left, y up. Return display-ready
// RGB in 0..1 (tone-map it yourself; this prelude only clamps and dithers). The target is often smaller than
// the output (u_quality picks the scale) and is upscaled with film grain added at output resolution.
//
// Header lines at the top of a scene file (parsed by scene.c):
//   // scene: name         (= the file name; how users pick it)
//   // kind: hero|ambient  (ambient = cheap companion for secondary monitors; every scene can be a hero)
//   // fps: 30             (frame rate it is designed for; Bouncer may pace it lower)
//   // scale: 0.5 0.6 0.85 (render scale for u_quality 0 / 1 / 2)
//   // pairs: shadows      (the ambient scene that suits the other monitors)
//   // title: one line for `bro lock config`

uniform vec2 u_res;          // render target size (px)
uniform float u_time;        // seconds since the scene started (keeps counting; precision is fine for hours)
uniform float u_intro;       // 0 -> 1 over the first 2.5 s after the lock's switch-off: stage the entrance
uniform vec2 u_pointer;      // pointer, -1..1 on both axes (0 = output center, +y up), smoothed (~0.4 s)
uniform vec2 u_pointer_v;    // pointer velocity in those units per second (smoothed)
uniform vec4 u_trail[16];    // recent pointer samples, newest first: xy (-1..1), z = age (s), w = speed; z < 0 = unused
uniform float u_energy;      // 0..1 input energy (key presses, waking the screen), decays over ~0.8 s
uniform float u_alarm;       // 0..1 wrong-password kick, decays over ~0.6 s
uniform int u_quality;       // 0 low, 1 medium, 2 high (march steps, octaves, extra light effects)
uniform vec3 u_rb[8];        // the deck rainbow (sRGB 0..1), u_nrb entries (2..8)
uniform int u_nrb;
uniform vec3 u_accent;       // deck accent colors and background
uniform vec3 u_accent2;
uniform vec3 u_bg;
uniform float u_seed;        // 0..1, new per lock: small variations between locks
uniform int u_ambient;       // 1 = drawn as the ambient companion on a secondary monitor

out vec4 o_scene;

#ifdef SCENE_FEEDBACK
// Feedback scenes (header "feedback: yes") also define   vec4 scene_state(vec2 fc)
// run first each frame: it reads its previous output from u_prev (same size, linear filtered, half float
// when the GPU has it; texture coordinates = fc / u_res) and returns the new state. u_frame == 0 is the
// first step (u_prev is zero). Then scene_color() runs and reads the new state from u_state.
uniform sampler2D u_prev;
uniform sampler2D u_state;
uniform int u_pass;
uniform float u_dt;          // seconds since the previous step (<= 0.1)
uniform int u_frame;
vec4 scene_state(vec2 fc);
#endif

const float PI = 3.14159265359;
const float TAU = 6.28318530718;

// cyclic walk through the deck rainbow, t in turns
vec3 rainbow(float t) {
    float n = float(u_nrb);
    float f = fract(t) * n;
    int i = int(floor(f));
    vec3 a = u_rb[i % u_nrb];
    vec3 b = u_rb[(i + 1) % u_nrb];
    return mix(a, b, smoothstep(0.0, 1.0, fract(f)));
}

// PCG-style integer hashes (after Jarzynski & Olano 2020), fed with the float bits
uint pcg_u(uint v) {
    uint s = v * 747796405u + 2891336453u;
    uint w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u;
    return (w >> 22u) ^ w;
}
float hash11(float p) { return float(pcg_u(floatBitsToUint(p))) / 4294967295.0; }
float hash12(vec2 p) {
    uvec2 q = floatBitsToUint(p);
    return float(pcg_u(q.x ^ pcg_u(q.y))) / 4294967295.0;
}
vec2 hash22(vec2 p) {
    uvec2 q = floatBitsToUint(p);
    uint a = pcg_u(q.x ^ pcg_u(q.y));
    return vec2(float(a), float(pcg_u(a))) / 4294967295.0;
}
vec3 hash33(vec3 p) {
    uvec3 q = floatBitsToUint(p);
    uint a = pcg_u(q.x ^ pcg_u(q.y ^ pcg_u(q.z)));
    uint b = pcg_u(a);
    return vec3(float(a), float(b), float(pcg_u(b))) / 4294967295.0;
}
// lattice hashes (integer cells: stable and cheaper)
float lhash2(ivec2 c) { return float(pcg_u(uint(c.x) * 1597334677u ^ pcg_u(uint(c.y)))) / 4294967295.0; }
float lhash3(ivec3 c) { return float(pcg_u(uint(c.x) * 1597334677u ^ pcg_u(uint(c.y) * 3812015801u ^ pcg_u(uint(c.z))))) / 4294967295.0; }

#ifdef SCENE_LATTICE
uniform highp sampler2D u_lattice;
#endif
// smooth value noise, 0..1
float vnoise(vec2 p) {
    ivec2 i = ivec2(floor(p));
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
#ifdef SCENE_LATTICE
    // Cover the common octave offsets. Never wrap a drifting field.
    ivec2 at = i + ivec2(256, 48);
    if (all(lessThan(uvec2(at), uvec2(textureSize(u_lattice, 0))))) {
        vec4 v = texelFetch(u_lattice, at, 0);
        return mix(mix(v.x, v.y, u.x), mix(v.z, v.w, u.x), u.y);
    }
#endif
    float a = lhash2(i), b = lhash2(i + ivec2(1, 0)), c = lhash2(i + ivec2(0, 1)), d = lhash2(i + ivec2(1, 1));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}
float vnoise(vec3 p) {
    ivec3 i = ivec3(floor(p));
    vec3 f = fract(p);
    vec3 u = f * f * (3.0 - 2.0 * f);
    float n000 = lhash3(i), n100 = lhash3(i + ivec3(1, 0, 0)), n010 = lhash3(i + ivec3(0, 1, 0)), n110 = lhash3(i + ivec3(1, 1, 0));
    float n001 = lhash3(i + ivec3(0, 0, 1)), n101 = lhash3(i + ivec3(1, 0, 1)), n011 = lhash3(i + ivec3(0, 1, 1)), n111 = lhash3(i + ivec3(1, 1, 1));
    return mix(mix(mix(n000, n100, u.x), mix(n010, n110, u.x), u.y), mix(mix(n001, n101, u.x), mix(n011, n111, u.x), u.y), u.z);
}
float fbm(vec2 p, int octaves) {
    float s = 0.0, a = 0.5;
    for (int i = 0; i < 8; i++) {
        if (i >= octaves) break;
        s += a * vnoise(p);
        p = mat2(1.6, 1.2, -1.2, 1.6) * p + 17.0;
        a *= 0.5;
    }
    return s;
}
float fbm(vec3 p, int octaves) {
    float s = 0.0, a = 0.5;
    for (int i = 0; i < 8; i++) {
        if (i >= octaves) break;
        s += a * vnoise(p);
        p = p * 2.02 + vec3(17.0, 31.0, 7.0);
        a *= 0.5;
    }
    return s;
}

mat2 rot(float a) {
    float c = cos(a), s = sin(a);
    return mat2(c, s, -s, c);
}

// filmic tone map (Narkowicz's ACES fit) for scenes that accumulate light above 1
vec3 aces(vec3 x) { return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }

// house scanlines (bouncer/shaders/scanlines.glsl is prepended before this prelude): hb_scanline(y, scale)

vec3 scene_color(vec2 fc);

void main() {
#ifdef SCENE_FEEDBACK
    if (u_pass == 0) {
        o_scene = scene_state(gl_FragCoord.xy);
        return;
    }
#endif
    vec3 c = clamp(scene_color(gl_FragCoord.xy), 0.0, 1.0);
    c += (hash12(gl_FragCoord.xy + fract(u_time * 7.31) * 113.0) - 0.5) / 255.0;  // dither the dark gradients
    o_scene = vec4(c, 1.0);
}

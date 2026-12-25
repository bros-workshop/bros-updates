// GLSL ES 3.00 sources for the cube. All lighting/glow terms are multiplied by uK (the "presence",
// 0 at rest): with uK = 0 a face samples its texture 1:1, so the first and last frames of a
// transition are pixel-identical to Hyprland's own rendering.
#pragma once

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::shaders {

    // ---------------------------------------------------------------------------------------- faces
    inline constexpr const char* FACE_VS = R"GLSL(#version 300 es
precision highp float;
layout(location = 0) in vec4 aClip; // clip position (perspective already applied: w = view depth)
layout(location = 1) in vec2 aUV;   // face uv, top-left = (0,0); may leave [0,1] (halo margin)
layout(location = 2) in vec3 aCam;  // camera-space position, px units, camera at origin looking -z
out vec2 vUV;
out vec3 vCam;
void main() {
    vUV         = aUV;
    vCam        = aCam;
    gl_Position = aClip;
}
)GLSL";

    // HyprBro house-style CRT scanlines: plugin/scanlines.glsl is a verbatim copy of bouncer/shaders/scanlines.glsl
    // (MIT; Bouncer's lock screen compiles from that file, so these are the user-approved numbers; `make test`
    // warns when the two drift apart).
    inline constexpr char SCANLINES_GLSL[] = {
#embed "scanlines.glsl"
        , 0};

    // the face program = FACE_FS_HEAD + SCANLINES_GLSL + FACE_FS_BODY (CCubeRenderer::init)
    inline constexpr const char* FACE_FS_HEAD = "#version 300 es\nprecision highp float;\n";

    // uPass: 0 = face interior, 1 = halo (outside the face only, additive), 2 = floor reflection
    inline constexpr const char* FACE_FS_BODY = R"GLSL(
in vec2 vUV;
in vec3 vCam;
uniform sampler2D uTex;
uniform sampler2D uBefore;
uniform float uBeforeMix;
uniform int   uPass;
uniform vec3  uNormal;    // outward face normal, camera space
uniform float uK;         // presence 0..1
uniform float uShade;     // darkening strength
uniform float uShine;     // specular strength
uniform float uGlow;      // edge glow strength
uniform float uReflect;   // reflection strength
uniform vec2  uFacePx;    // face size in px
uniform float uTime;      // s
uniform float uSeed;      // per-face phase of the rainbow
uniform float uAngle;     // face angle (radians, 0 = facing the camera): drives the glass sweep
uniform float uScale;     // output scale: neon line width and scanline pitch are in logical px
uniform int   uScanAxis;  // 1: the user's rows run along framebuffer columns (from the projection)
uniform float uHolo;      // holographic foil strength (0 = off)
uniform vec3  uRight;     // the face's right axis, camera space
uniform vec3  uRainbow[8];
uniform int   uRainbowN;
out vec4 fragColor;

vec3 rainbow(float t) {
    float n = float(uRainbowN);
    float x = fract(t) * n;
    int   i = int(floor(x));
    float f = x - float(i);
    vec3  a = uRainbow[i % uRainbowN];
    vec3  b = uRainbow[(i + 1) % uRainbowN];
    return mix(a, b, smoothstep(0.0, 1.0, f));
}

float hash21(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

// Holographic foil (written for kickflip from first principles; the deck's rainbow is the spectrum):
//   * iridescence: the hue follows the optical path of a thin film (cos of the view angle) plus a slanted
//     diffraction grating (the half-vector projected on the grating axis), so rainbow bands slide across the
//     face while it turns, in stripes rather than a flat wash
//   * a white-hot catch where the grating sends the key light straight at the eye
//   * foil micro-structure: fine diagonal lines and sparse flecks, each tilted its own way so they glint one
//     by one; both fade out where they would alias (far, turned faces)
//   * everything scales with the glance (1 - cos of the view angle) and the presence: nothing flat-on, so a
//     face reads exactly as it is at rest and in the last frame of a turn
vec3 holoFoil(vec3 c, vec2 px, vec3 H, float facing, float lineFade) {
    float glance = 1.0 - facing;
    float amt    = uHolo * uK * smoothstep(0.02, 0.40, glance);
    if (amt <= 0.002)
        return c;
    vec3  g      = normalize(uRight * 0.82 + vec3(0.0, 0.57, 0.0));
    float grat   = dot(H, g);
    // the hue walks across the face (a slanted gradient) and with the view: bands slide as the face turns
    float hueC   = grat * 2.4 + facing * 1.8 + vUV.x * 0.95 - vUV.y * 0.45 + uSeed;
    vec3  irid   = rainbow(hueC);
    // distinct stripes with dark gaps, like a foil card, not a flat wash
    float bands  = pow(0.5 + 0.5 * sin(6.2832 * hueC * 1.5), 2.2);
    float catchL = exp(-pow((grat - 0.16) / 0.20, 2.0));
    float pitch  = 3.0 * uScale;
    float lines  = mix(1.0, 0.72 + 0.28 * sin((px.x + px.y) * 0.7071 * 6.2832 / pitch), lineFade);
    vec2  cell   = floor(px / (6.0 * uScale));
    float fleck  = 0.0;
    if (hash21(cell + uSeed * 17.0) > 0.982) {
        vec3 fn = normalize(vec3(hash21(cell + 3.1) - 0.5, hash21(cell + 7.7) - 0.5, 0.9));
        vec3 fc = normalize(uRight * fn.x + vec3(0.0, fn.y, 0.0) + uNormal * fn.z);
        fleck   = pow(max(dot(fc, H), 0.0), 70.0) * 2.2 * lineFade;
    }
    vec3 light = irid * (0.42 * bands + 0.40 * catchL) * lines + vec3(1.0, 0.97, 0.93) * catchL * 0.14 + mix(irid, vec3(1.0), 0.55) * fleck;
    return c + light * amt * (1.0 - 0.4 * c);
}

void main() {
    vec2  px      = vUV * uFacePx;
    vec2  outside = max(max(-px, px - uFacePx), vec2(0.0));
    float dOut    = length(outside);
    vec2  dEdge   = min(px, uFacePx - px);
    float dIn     = max(min(dEdge.x, dEdge.y), 0.0);
    float isVert  = step(dEdge.x, dEdge.y); // nearest edge is a vertical (cube) edge
    // the gradient flows along the edges; vertical edges carry most of the glow
    float along   = isVert > 0.5 ? vUV.y * 0.55 + (vUV.x > 0.5 ? 0.5 : 0.0) : vUV.x * 0.55 + (vUV.y > 0.5 ? 0.25 : 0.75);
    float wpx     = uFacePx.y * (0.006 + 0.010 * uK);
    float edgeW   = mix(0.45, 1.0, isVert); // soft glow: the vertical (cube) edges carry most of it
    float lineW   = mix(0.75, 1.0, isVert); // the crisp line runs along every edge
    // house style "neon on smoked glass": a crisp Tron line centered on the edge (half inside the face,
    // half in the halo pass) with a white-hot core; the soft glow around it carries the subtle CRT
    // scanlines (emissive only: never over the face content, never on the crisp line, which would shimmer
    // as edges move across the rows)
    float lw      = 1.75 * uScale;          // half width of the line, face px
    float glowAmt = uGlow * uK;

    if (uPass == 1) {
        if (dOut <= 0.0)
            discard;
        vec3  gcol = rainbow(along + uTime * 0.11 + uSeed);
        float scan = hb_scan_tint(hb_scanline(uScanAxis == 1 ? gl_FragCoord.x : gl_FragCoord.y, uScale), 1.0);
        float aa   = max(fwidth(dOut), 0.3);
        float line = 1.0 - smoothstep(lw - aa, lw + aa, dOut);
        float core = 1.0 - smoothstep(lw * 0.4 - aa, lw * 0.4 + aa, dOut);
        float halo = exp(-dOut / (wpx * 2.2)) * 0.30 * edgeW * scan;
        vec3  neon = gcol * (line * 0.9 * lineW + halo) + vec3(core * 0.55 * lineW);
        fragColor  = vec4(neon * glowAmt, 0.0); // premultiplied, alpha 0 => pure add
        return;
    }
    if (dOut > 0.0)
        discard;

    vec2  uv     = clamp(vUV, vec2(0.0), vec2(1.0));
    vec3  c      = texture(uTex, uv).rgb;
    if (uBeforeMix > 0.0)
        c = mix(c, texture(uBefore, uv).rgb, uBeforeMix);
    vec3  V      = normalize(-vCam);
    float facing = clamp(dot(uNormal, V), 0.0, 1.0);
    // turning away darkens (view-facing term); a key light from the upper left adds a soft highlight
    float shade  = mix(1.0, 0.30 + 0.70 * pow(facing, 1.3), uK * uShade);
    vec3  L      = normalize(vec3(-0.62, 0.42, 0.66));
    vec3  H      = normalize(L + V);
    float nh     = max(dot(uNormal, H), 0.0);
    float spec   = (pow(nh, 90.0) * 0.22 + pow(nh, 14.0) * 0.05) * uShine * uK;
    float fres   = pow(1.0 - facing, 4.0) * 0.16 * uShine * uK;
    // glass sweep: a soft diagonal band of reflected light that travels across the face as it turns
    float diag   = vUV.x * 0.86 + (1.0 - vUV.y) * 0.32;
    float phase  = 0.5 + uAngle * 0.75;   // arriving faces: the band wipes from the far edge to the middle
    float band   = exp(-pow((diag - phase) / 0.16, 2.0)) * 0.085 + exp(-pow((diag - phase - 0.05) / 0.035, 2.0)) * 0.05;
    float sweep  = band * uShine * uK * smoothstep(0.0, 0.25, abs(uAngle));
    c            = c * shade + vec3(spec) * vec3(1.0, 0.98, 0.95) + fres * vec3(0.70, 0.85, 1.0) + sweep * vec3(0.85, 0.92, 1.0);
    float aa     = max(fwidth(dIn), 0.3); // before the branch: derivatives need uniform control flow
    // foil micro-structure would alias once a screen pixel covers more than ~1/3 of its 3 px pitch
    float lineFade = 1.0 - smoothstep(0.35, 0.9, max(fwidth(px.x), fwidth(px.y)) / (3.0 * uScale));
    c            = holoFoil(c, px, H, facing, lineFade);
    if (glowAmt > 0.0 && dIn < lw + aa + wpx * 6.0) { // the edge band only: most of the face skips this
        vec3  gcol  = rainbow(along + uTime * 0.11 + uSeed);
        float scan  = hb_scan_tint(hb_scanline(uScanAxis == 1 ? gl_FragCoord.x : gl_FragCoord.y, uScale), 1.0);
        float line  = 1.0 - smoothstep(lw - aa, lw + aa, dIn);
        float core  = 1.0 - smoothstep(lw * 0.4 - aa, lw * 0.4 + aa, dIn);
        float spill = exp(-dIn / (wpx * 0.7)) * 0.30 * edgeW * scan; // the line's light on the glass
        c          += (gcol * (line * 0.9 * lineW + spill) + vec3(core * 0.55 * lineW)) * glowAmt;
    }

    if (uPass == 2) {
        // floor reflection: uv is flipped (v = 1 at the floor line); fade out quickly
        float fade = smoothstep(0.42, 1.0, vUV.y) * uReflect * uK * 0.30;
        c *= 0.55;
        fragColor = vec4(c * fade, fade);
        return;
    }
    fragColor = vec4(c, 1.0);
}
)GLSL";

    // ------------------------------------------------------------------------------------------ rays
    // Light bursting from inside the cube, drawn after the backdrop and before the (opaque) faces so it only shows
    // outside the silhouette. One flared quad per edge (its ends pushed away from the cube's center), so the
    // quads tile the space around the cube and each fragment looks at a single edge: shafts streaming out of
    // the edges - strongest at the vertical seams and the corners - plus a soft neon bloom. uMix: 0 = bloom
    // only, 1 = shafts only.
    inline constexpr const char* RAYS_FS_BODY = R"GLSL(
in vec2 vUV;
uniform vec2  uRes;       // px (logical orientation): vUV * uRes = this fragment's px
uniform vec4  uSeg;       // the edge, px: x0 y0 x1 y1
uniform vec2  uInfo;      // weight, hue
uniform vec2  uCenter;    // cube center on screen, px
uniform float uK;
uniform float uRays;
uniform float uMix;
uniform float uTime;
uniform float uSpin;
uniform float uScale;
uniform int   uScanAxis;
uniform float uAmbient;   // 0..1: the cube is held still, the light drifts (0 = exactly the approved look)
uniform vec3  uRainbow[8];
uniform int   uRainbowN;
out vec4 fragColor;

vec3 rainbow(float t) {
    float x = fract(t) * float(uRainbowN);
    int   i = int(floor(x));
    return mix(uRainbow[i % uRainbowN], uRainbow[(i + 1) % uRainbowN], smoothstep(0.0, 1.0, x - float(i)));
}
float hash11(float p) {
    p = fract(p * 0.1031);
    p *= p + 33.33;
    p *= p + p;
    return fract(p);
}
float noise1(float x) {
    float i = floor(x), f = fract(x);
    float u = f * f * (3.0 - 2.0 * f);
    return mix(hash11(i), hash11(i + 1.0), u);
}

void main() {
    vec2  P    = vUV * uRes;
    float R    = uRes.y;
    vec2  a    = uSeg.xy, ab = uSeg.zw - uSeg.xy;
    float t    = clamp(dot(P - a, ab) / max(dot(ab, ab), 1e-3), 0.0, 1.0);
    float d    = length(P - (a + ab * t));
    // shafts are constant along a ray from the center and turn with the cube
    vec2  dc   = P - uCenter;
    float ang  = atan(dc.y, dc.x);
    // held still: light through moving haze - a few degrees of sway, shafts breathing out of phase, motes drifting
    // outward along them, the hue circulating a little faster (all * uAmbient: 0 while the cube turns)
    float angA = ang + uAmbient * 0.05 * sin(uTime * 0.37 + 1.3);
    float streaks = pow(noise1(angA * 26.0 + uSpin * 2.2 + uTime * 0.35), 3.0) * 0.75 + pow(noise1(angA * 71.0 - uTime * 0.6 + 4.0), 6.0) * 0.6;
    streaks    *= 1.0 + uAmbient * 0.28 * sin(uTime * 0.8 + ang * 9.0 + uInfo.y * 6.2832);
    float ends  = 0.75 + 0.5 * pow(abs(t - 0.5) * 2.0, 2.0); // reach further towards the corners
    float bloom = exp(-d / (R * 0.035));
    float shaft = exp(-d / (R * 0.20 * ends)) * streaks;
    float mote  = 0.0;
    if (uAmbient > 0.001) {
        float lanes  = angA * 64.0;
        float h      = hash11(floor(lanes) + 7.0);
        float across = fract(lanes) - 0.5;
        float phase  = fract(d / (R * 0.5) * 1.6 - uTime * (0.10 + 0.08 * h) + h);
        mote = uAmbient * step(0.72, h) * exp(-pow((phase - 0.5) * 22.0, 2.0)) * exp(-across * across * 40.0) * exp(-d / (R * 0.35)) * 0.9;
    }
    float scan  = hb_scan_tint(hb_scanline(uScanAxis == 1 ? gl_FragCoord.x : gl_FragCoord.y, uScale), 1.0);
    float light = (bloom * 0.55 * (1.0 - uMix) + (shaft + mote) * 0.65 * uMix) * uInfo.x * uRays * uK * scan;
    if (light < 0.002)
        discard;
    vec3  col   = rainbow(uInfo.y + t * 0.35 + uTime * (0.05 + 0.04 * uAmbient));
    // white-hot next to the edge, the deck's color further out
    fragColor   = vec4(mix(col, vec3(1.0), clamp(bloom * 0.35, 0.0, 0.6)) * light, 0.0); // additive
}
)GLSL";

    // ------------------------------------------------------------------------------------- backdrop
    inline constexpr const char* BACKDROP_VS = R"GLSL(#version 300 es
precision highp float;
layout(location = 0) in vec4 aClip;
layout(location = 1) in vec2 aUV; // logical px / screen size, top-left = (0,0)
out vec2 vUV;
void main() {
    vUV         = aUV;
    gl_Position = aClip;
}
)GLSL";

    inline constexpr const char* BLIT_FS = R"GLSL(#version 300 es
precision highp float;
in vec2 vUV;
uniform sampler2D uTex;
uniform vec2 uOffset;
uniform vec2 uScale;
out vec4 fragColor;
void main() {
    vec2 q = (vUV - 0.5) * uScale + 0.5 + uOffset;
    fragColor = vec4(texture(uTex, vec2(q.x, 1.0 - q.y)).rgb, 1.0);
}
)GLSL";

    // uMode: 0 starfield, 1 aurora, 2 grid, 3 wallpaper (dimmed uTex), 4 solid, 5 embers, 6 rain
    inline constexpr const char* BACKDROP_FS = R"GLSL(#version 300 es
precision highp float;
in vec2 vUV;
uniform int       uMode;
uniform vec2      uRes;     // px
uniform float     uTime;    // s
uniform float     uSpin;    // cube angle in faces (parallax)
uniform float     uK;       // presence
uniform vec3      uBg, uC1, uC2;
uniform vec3      uRainbow[8];
uniform int       uRainbowN;
uniform sampler2D uTex;     // wallpaper (mode 3)
out vec4 fragColor;

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1, 0)), u.x), mix(hash12(i + vec2(0, 1)), hash12(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    float s = 0.0, a = 0.5;
    for (int i = 0; i < 4; ++i) {
        s += a * vnoise(p);
        p = mat2(1.6, 1.2, -1.2, 1.6) * p + 7.1;
        a *= 0.5;
    }
    return s;
}
// fine static grain like the deck wallpapers (also dithers the 8-bit cache: no banding in the nebula)
vec4 finish(vec3 c) {
    return vec4(c + (hash12(gl_FragCoord.xy + 0.5) - 0.5) * 0.014, 1.0);
}
vec3 rainbow(float t) {
    float x = fract(t) * float(uRainbowN);
    int   i = int(floor(x));
    return mix(uRainbow[i % uRainbowN], uRainbow[(i + 1) % uRainbowN], smoothstep(0.0, 1.0, x - float(i)));
}

vec3 stars(vec2 p, float scale, float density, float seed) {
    vec2  g    = p * scale;
    vec2  cell = floor(g);
    vec2  f    = fract(g);
    vec3  acc  = vec3(0.0);
    for (int y = -1; y <= 1; ++y)
        for (int x = -1; x <= 1; ++x) {
            vec2  c = cell + vec2(x, y);
            float h = hash12(c + seed);
            if (h > density)
                continue;
            vec2  o   = hash22(c * 1.7 + seed) * 0.8 + 0.1;
            vec2  d   = (vec2(x, y) + o - f) / scale * uRes.y;  // px
            float r   = length(d);
            float big = hash12(c + seed + 3.7);
            float sz  = 0.7 + 1.5 * big * big;
            float tw  = 0.75 + 0.25 * sin(uTime * (1.5 + 3.0 * h) + h * 40.0);
            vec3  tint = mix(vec3(1.0), rainbow(h * 3.0 + seed), 0.35 * big);
            acc += tint * (exp(-r * r / (sz * sz)) * 1.2 + exp(-r / (sz * 6.0)) * 0.06 * big) * tw;
        }
    return acc;
}

void main() {
    vec2  uv     = vUV;
    float aspect = uRes.x / uRes.y;
    vec2  p      = vec2((uv.x - 0.5) * aspect, uv.y - 0.5);
    float vig    = 1.0 - 0.55 * dot(p, p);

    if (uMode == 3) {
        // wallpaper, far behind: pushed back, darkened, blurred via the mip chain
        vec2 q   = (uv - 0.5) * 0.92 + 0.5 + vec2(uSpin * -0.012, 0.0);
        vec3 w   = textureLod(uTex, q, 3.5).rgb;
        fragColor = finish(w * 0.34 * vig + uBg * 0.25);
        return;
    }
    if (uMode == 4) {
        fragColor = finish(uBg * (0.7 + 0.5 * vig));
        return;
    }

    vec3 col = uBg * (0.55 + 0.65 * vig);
    if (uMode == 2) {
        // synthwave: starry sky, glowing horizon, perspective grid floor (anti-aliased in screen space)
        float hz  = 0.66;
        vec3  sky = mix(uBg * 0.55, mix(uC2, uC1, 0.3) * 0.30, smoothstep(0.0, hz, uv.y));
        col       = sky + stars(p, 70.0, 0.10, 3.0) * 0.45 * (1.0 - smoothstep(hz - 0.25, hz, uv.y));
        // a striped rainbow sun peeking over the horizon on both sides of the cube
        for (int sIdx = 0; sIdx < 2; ++sIdx) {
            vec2  sc   = vec2((sIdx == 0 ? -0.62 : 0.62) * aspect * 0.5, 0.0);
            vec2  sp   = vec2((uv.x - 0.5) * aspect, uv.y - hz) - sc;
            float r    = length(sp);
            float disc = smoothstep(0.105, 0.1, r) * step(sp.y, 0.0);
            float cut  = step(0.0, sin(sp.y * 160.0 + 1.2)) + smoothstep(-0.045, -0.01, sp.y);
            col       += rainbow(0.08 - sp.y * 3.0) * disc * clamp(cut, 0.0, 1.0) * 0.85;
            col       += rainbow(0.1) * exp(-r * 9.0) * 0.12;
        }
        if (uv.y > hz) {
            float y    = uv.y - hz;
            float z    = 0.09 / y;                       // depth along the floor
            float x    = (uv.x - 0.5) * aspect * z;      // floor x
            vec2  g    = vec2(x * 1.6, z * 0.9);
            vec2  fw   = max(fwidth(g), vec2(1e-5));
            vec2  d    = abs(fract(g - 0.5) - 0.5) / fw;  // px to the nearest line
            float dl   = min(d.x, d.y);
            float line = (1.0 - clamp(dl, 0.0, 1.0)) + exp(-dl * 0.45) * 0.35;
            float fade = smoothstep(0.0, 0.10, y);
            vec3  lc   = mix(uC2, uC1, smoothstep(0.0, 0.34, y));
            col        = mix(uBg * 0.35, uBg * 0.6 + lc * 0.04, smoothstep(0.0, 0.3, y)) + lc * line * fade * 0.85;
        }
        col += mix(uC2, uC1, 0.5) * exp(-abs(uv.y - hz) * 55.0) * 0.55;  // horizon glow
        fragColor = finish(col * (0.75 + 0.25 * vig));
        return;
    }

    if (uMode == 5) {
        // embers (hellfire): a dark warm field, molten cracks glowing low in the scene, sparks rising
        vec3  ecol   = uBg * (0.55 + 0.6 * vig);
        float ridge  = 1.0 - abs(fbm(vec2(p.x * 3.2, uv.y * 1.6) + vec2(0.0, 2.0)) * 2.0 - 1.0);
        float cracks = pow(ridge, 10.0) * smoothstep(0.50, 1.0, uv.y);
        vec3  heat   = mix(uC1, uC2, smoothstep(0.35, 0.85, fbm(p * 4.0 + 1.7)));
        ecol        += heat * cracks * 1.25;
        ecol        += uC1 * 0.16 * smoothstep(0.35, 1.0, uv.y) * (0.55 + 0.45 * fbm(p * 2.0 + 3.0));
        for (int l = 0; l < 2; ++l) {
            float sc = l == 0 ? 55.0 : 110.0;
            vec2  g  = vec2(p.x, p.y * 0.55) * sc; // sparks are stretched upwards
            vec2  c0 = floor(g), f0 = fract(g);
            float h  = hash12(c0 + float(l) * 9.0);
            if (h < 0.10) {
                vec2  o  = hash22(c0 * 1.3) * 0.8 + 0.1;
                float d  = length((f0 - o) * vec2(1.0, 0.45)) / sc * uRes.y;
                float up = 1.0 - uv.y;
                vec3  tc = mix(uC1, uC2, step(0.7, hash12(c0 + 5.0)));
                ecol    += mix(tc, vec3(1.0, 0.85, 0.6), 0.35) * exp(-d * d / 2.2) * (0.6 + 0.8 * (1.0 - up)) * (l == 0 ? 1.0 : 0.6);
            }
        }
        fragColor = finish(ecol);
        return;
    }
    if (uMode == 6) {
        // rain (root-access): columns of phosphor glyphs falling, bright heads, fading trails
        vec3  rcol = uBg * (0.5 + 0.5 * vig);
        float CELL = max(uRes.y / 54.0, 6.0);
        vec2  cp   = uv * uRes / CELL;
        vec2  cell = floor(cp), f = fract(cp);
        float rows = uRes.y / CELL;
        float cs   = hash12(vec2(cell.x, 3.7));
        float head = floor(hash12(vec2(cell.x, 11.1)) * rows * 1.4);
        float len  = 6.0 + 22.0 * hash12(vec2(cell.x, 5.3));
        float dy   = head - cell.y;
        float trail = (dy >= 0.0 && dy < len) ? pow(1.0 - dy / len, 1.6) : 0.0;
        if (cs < 0.55)
            trail = 0.0; // some columns are dark
        vec2  gpx   = floor(f * vec2(4.0, 6.0));
        float bit   = step(0.42, hash12(cell * 3.1 + gpx + floor(dy * 0.5)));
        float inG   = bit * step(0.14, f.x) * step(f.x, 0.86) * step(0.08, f.y) * step(f.y, 0.92);
        vec3  glyph = mix(uC1, uC2, 0.25) * inG * trail * 0.62;
        if (dy == 0.0 && trail > 0.0)
            glyph = mix(uC2, vec3(1.0), 0.6) * inG * 0.95; // the head
        rcol += glyph + uC1 * trail * 0.035;
        fragColor = finish(rcol);
        return;
    }

    vec2 par = vec2(uSpin * 0.035, 0.0);
    if (uMode == 1) {
        // aurora: soft curtains in accent colors
        float t  = uTime * 0.05;
        float n1 = fbm(vec2(p.x * 1.4 + par.x * 2.0, t) + vec2(0.0, p.y * 0.4));
        float band = exp(-pow((p.y + 0.12 - 0.25 * (n1 - 0.5)) * 3.2, 2.0));
        float streak = 0.55 + 0.45 * sin(p.x * 22.0 + n1 * 9.0 + uTime * 0.3);
        col += mix(uC1, uC2, smoothstep(-0.4, 0.5, p.x + 0.3 * n1)) * band * streak * 0.55;
        col += stars(p + par * 0.5, 70.0, 0.10, 1.0) * (1.0 - band) * 0.6;
        fragColor = finish(col);
        return;
    }

    // starfield + nebula
    float n1 = fbm(p * 2.1 + par * 1.5 + vec2(0.0, uTime * 0.004));
    float n2 = fbm(p * 3.3 - par * 1.2 + vec2(13.0, 7.0));
    float neb1 = smoothstep(0.42, 0.95, n1);
    float neb2 = smoothstep(0.48, 1.0, n2);
    col += uC1 * neb1 * neb1 * 0.42 + uC2 * neb2 * neb2 * 0.40;
    col += mix(uC1, uC2, 0.5) * 0.05 * smoothstep(0.3, 0.8, n1 * n2 * 1.8);
    col += stars(p + par * 0.35, 38.0, 0.18, 2.0) * 0.55;
    col += stars(p + par * 0.65, 70.0, 0.12, 5.0) * 0.40;
    col += stars(p + par * 1.00, 120.0, 0.07, 9.0) * 0.30;
    fragColor = finish(col);
}
)GLSL";
}

#pragma GCC visibility pop

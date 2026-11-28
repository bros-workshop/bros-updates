// fx_common.glsl - helpers for the drop-in / alternative effects (stardust, scatter, portal, liquid, glitch).
// Included with #include "fx_common.glsl"; common.glsl (uniforms, noise, palette) is prepended as for the burn.
//
// Conventions (same as the burn): fb px with a top-left origin, uBox = the window rect in fb px,
// window uv = 0..1 inside uBox. Drop-ins get the LIVE window from Hyprland's window-transformer canvas, so
// uWindow also holds the decorations (border, shadow, glow) around uBox: sample it with canvasColor().
// Output is premultiplied; alpha 0 = pure additive light.

uniform float uRadius;     // window corner radius (fb px)
uniform float uRoundPower; // corner superellipse exponent (Hyprland rounding_power, 2 = circular)
uniform float uQuality;    // 1 full-send, ~0.5 chill
uniform float uScanlines;  // 1: house-style CRT scanlines where an effect uses them (hb_scanlines.glsl), 0: off
uniform int   uMatte;      // 1: this draw transforms Hyprland's blur alpha matte (write red = blur amount only)
uniform int   uReverse;    // 1: the closing variant (scatter, glitch-out): time runs the other way
uniform vec4  uOutRect;    // area being filled (fb px)
uniform sampler2D uBack;   // what is behind the window (premultiplied), only if uHasBack == 1
uniform mat3  uBackUV;     // fb px -> uBack coords
uniform int   uHasBack;

const float PI = 3.14159265;
const float TAU = 6.2831853;

// Premultiplied live-window canvas at window uv (may be outside 0..1: decorations). 0 outside the texture.
vec4 canvasColor(vec2 uv) {
    vec2 tc = (uTexUV * vec3(uv, 1.0)).xy;
    if (any(lessThan(tc, vec2(0.0))) || any(greaterThan(tc, vec2(1.0)))) return vec4(0.0);
    return texture(uWindow, tc) * uAlpha;
}
vec4 canvasColorPx(vec2 px) { return canvasColor(pxToUv(px)); }

vec4 backColorPx(vec2 px) {
    if (uHasBack == 0) return vec4(0.0);
    vec2 tc = (uBackUV * vec3(px, 1.0)).xy;
    return texture(uBack, clamp(tc, vec2(0.0), vec2(1.0)));
}

// Signed distance (fb px) to the window's rounded rect (Hyprland superellipse corners). < 0 inside.
float rrSDFp(vec2 p, vec2 halfSize, float r, float pw) {
    r = min(r, min(halfSize.x, halfSize.y));
    vec2 q = abs(p) - halfSize + r;
    vec2 m = max(q, 0.0);
    float corner;
    if (pw == 2.0) corner = length(m);
    else if (pw == 4.0) { vec2 m2 = m * m; corner = sqrt(sqrt(dot(m2, m2))); }
    else corner = pow(pow(m.x, pw) + pow(m.y, pw), 1.0 / pw);
    return corner + min(max(q.x, q.y), 0.0) - r;
}
float windowSDF(vec2 px) {
    vec2 c = uBox.xy + 0.5 * uBox.zw;
    return rrSDFp(px - c, 0.5 * uBox.zw, uRadius, max(uRoundPower, 1.0));
}
vec2 boxCenter() { return uBox.xy + 0.5 * uBox.zw; }
float boxDiag() { return length(uBox.zw); }

// Window-local "unit" space: height = 1, x scaled by the aspect, origin at the center.
vec2 unitPos(vec2 uv) { return (uv - 0.5) * vec2(boxAspect(), 1.0); }

float sat(float x) { return clamp(x, 0.0, 1.0); }
float ease3(float x) { x = sat(x); return x * x * (3.0 - 2.0 * x); }
float easeOut(float x, float k) { return 1.0 - pow(1.0 - sat(x), k); }
float bump(float x, float c, float w) { float d = (x - c) / w; return exp(-d * d); }

// Saturated deck color for an index-like value (pure palette hue, a little brighter).
vec3 deckColor(float x) { return paletteAt(x); }

// Soft "tone map" for additive light so stacked glows never clip flat.
vec3 softLight(vec3 l) { return 1.0 - exp(-l); }

// Cheap per-cell hash in [0,1)^3 for glitter/sparkle cells.
vec3 cellHash3(vec2 cell, float salt) { return hash31(dot(cell, vec2(127.1, 311.7)) + salt * 17.13 + uSeed * 91.7); }

// A small twinkling star with 4 diffraction spikes at offset d (px) from its center.
//   r = core radius (px), L = spike length (px), returns intensity
float starShape(vec2 d, float r, float L) {
    float core = exp(-dot(d, d) / (r * r));
    vec2 a = abs(d);
    float w = 0.55 * r;
    float spikes = exp(-a.y / w) * exp(-a.x / L) + exp(-a.x / w) * exp(-a.y / L);
    // faint diagonal spikes (the classic 8-point glint), shorter
    vec2 e = abs(vec2(d.x + d.y, d.x - d.y)) * 0.70710678;
    spikes += 0.35 * (exp(-e.y / w) * exp(-e.x / (0.45 * L)) + exp(-e.x / w) * exp(-e.y / (0.45 * L)));
    return core + 0.55 * spikes * smoothstep(0.0, r * 0.6, length(d) + 0.3 * r);
}

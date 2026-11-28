// HyprBro house-style CRT scanlines - from Bouncer's lock screen (CRT switch-off + warm-up).
// SPDX-License-Identifier: MIT. Self-contained GLSL ES 3.00 functions: copy this file whole.
// Bouncer compiles its CRT shaders FROM this file, so these numbers are exactly what the user approved.
//
//   y      fragment row in physical pixels (any origin; v_px.y / gl_FragCoord.y)
//   scale  output scale (physical px per logical px, e.g. 1.5): the pitch stays 3 LOGICAL px on every monitor
//
// Profile: a raised cosine, 1 on the lit row, 0 in the gap, pitch 3 logical px. No hard edges, so it never
// moires against the pixel grid at fractional scales.
float hb_scanline(float y, float scale) {
    return 0.5 + 0.5 * cos(y * 6.28318 / (3.0 * scale));
}

// Switch-off (lock): multiply the picture. `amount` 0..1 ramps the lines in; at 1 the gap rows keep 70 %.
//   picture *= hb_scan_tint(hb_scanline(y, scale), smoothstep(0.05, 0.6, k))   (k = squash progress 0..1)
float hb_scan_tint(float sl, float amount) {
    return mix(1.0, 0.70 + 0.30 * sl, amount);
}

// Warm-up (unlock): how much of the content behind a premultiplied overlay a scan row hides.
// `fx` fades the effect: fx = 1 - smoothstep(0.0, 0.75, t) with t = seconds since the picture began to open.
// At fx = 1 the gap rows lose 50 %; quadratic fade-out (fx*fx): noticed on the second look, then gone.
float hb_scan_dark(float sl, float fx) {
    return (1.0 - sl) * 0.5 * fx * fx;
}

// The bloom wash that goes with it (additive, premultiplied rgb with alpha 0): cool white, 0.34 at fx = 1,
// cubic fade. Multiplied by (1 - hide) so the dark scan rows stay dark while the picture blooms - that keeps
// the lines crisp. `hide` = max(hb_scan_dark(...), vignette); `edge` = how much of the pixel is open picture.
vec3 hb_scan_bloom(float edge, float fx, float hide) {
    return edge * vec3(0.88, 0.94, 1.0) * 0.34 * fx * fx * fx * (1.0 - hide);
}

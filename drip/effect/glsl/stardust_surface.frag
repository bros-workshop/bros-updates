// stardust_surface.frag - the window resolving out of star dust (open), or dissolving into it (scatter, uReverse).
//   ahead of the front: a faint deck-colored nebula takes the window's shape, fine glitter twinkles in it
//   at the front:       the content resolves through a soft noise threshold behind a thin glowing seam
//   at the end:         two rainbow highlights race around the border and settle into the real one
#include "fx_common.glsl"
#include "stardust_common.glsl"
in vec2 vPx;
in vec2 vUv;
flat in vec4 vConst;  // x: sdFrontMax()
flat in vec4 vBeads[7];  // [0..3]: nucleation sites (xy unit space, z weight)
out vec4 fragColor;

// Fine glitter: a few tiny twinkling points on a G px grid (the 2x2 nearest cells, so points near cell
// borders are not cut). density = fraction of lit cells.
vec3 glitter(vec2 px, float density, float t, float G) {
    vec3 acc = vec3(0.0);
    vec2 f = px / G;
    vec2 base = floor(f) + step(0.5, fract(f)) - 1.0;  // the 2x2 cells nearest to this pixel
    for (int j = 0; j <= 1; j++) {
        for (int i = 0; i <= 1; i++) {
            vec2 cell = base + vec2(float(i), float(j));
            vec3 h = cellHash3(cell, 3.0);
            if (h.z > density) continue;
            vec2 c = (cell + 0.15 + 0.7 * h.xy) * G;
            float tw = 0.5 + 0.5 * sin(t * (7.0 + 13.0 * h.x) + h.y * 40.0);
            tw = tw * tw * tw;
            vec2 d = px - c;
            float r = 0.55 * uScale * (0.6 + 0.8 * h.y);
            float I = exp(-dot(d, d) / (r * r)) + 0.12 * exp(-length(d) / (2.2 * r));
            // the brightest few get a tiny cross glint
            if (h.y > 0.8) I += 0.35 * starShape(d, r, 4.0 * uScale) * (h.y - 0.8) * 5.0;
            acc += mix(deckColor(h.x * 3.1 + uSeed), vec3(1.0), 0.55) * I * tw;
        }
    }
    return acc;
}

// open: a rainbow pulse races around the border and settles into it (p > 0.64). More than 96 px inside the edge it
// adds less than 1/500 of an 8-bit step: skipped there.
vec3 borderPulse(vec2 px, float sdf, float p, float t) {
    if (p <= 0.64 || sdf < -96.0 * uScale) return vec3(0.0);
    float bw = 2.0 * uScale;
    float ring = exp(-abs(sdf + 0.5 * bw) / (1.5 * uScale)) + 0.3 * exp(-abs(sdf) / (8.0 * uScale));
    vec2 rc = (px - boxCenter()) / max(uBox.zw, vec2(1.0));
    float ang = atan(rc.y, rc.x) / TAU;
    float run = ease3((p - 0.66) / 0.26);
    float d1 = abs(fract(ang - 0.5 * run + 0.25) - 0.5), d2 = abs(fract(-ang - 0.5 * run + 0.25) - 0.5);
    float hl = exp(-d1 * d1 / 0.003) + exp(-d2 * d2 / 0.003);
    float env = smoothstep(0.64, 0.72, p) * (1.0 - smoothstep(0.84, 1.0, p));
    return (deckColor(ang + t * 0.25) * (0.3 + 1.4 * hl) + vec3(0.6 * hl)) * ring * env;
}

void main() {
    vec2 px = vPx, uv = vUv;
    float p = uProgress;
    float t = uTime;
    bool rev = uReverse == 1;
    float sdf = windowSDF(px);
    vec4 win = canvasColor(uv);
    if (sdf > 26.0 * uScale && win.a < 0.002) {  // far outside the window and its decorations
        fragColor = uMatte == 1 ? vec4(0.0, 0.0, 0.0, 1.0) : vec4(0.0);
        return;
    }

    vec2 uvc = clamp(uv, 0.0, 1.0);  // decorations outside the box resolve with the nearest edge
    vec2 up = unitPos(uvc);
    float dClean = sdDistSites(up, vBeads[0], vBeads[1], vBeads[2], vBeads[3]);
    if (uMatte == 1) {  // Hyprland's blur alpha matte: blur where the window has resolved (a softer edge is fine)
        float x = max(dClean / vConst.x, 0.0);
        x = x < 0.85 ? x : 0.85 + 0.15 * tanh((x - 0.85) / 0.15);
        float rm = SD_T0 + (SD_T1 - SD_T0) * pow(x, 0.9);
        if (rev) rm = 0.03 + (rm - SD_T0) / (SD_T1 - SD_T0) * 0.55;
        float on = smoothstep(rm - 0.03, rm + 0.06, p);
        float m = win.r * (rev ? 1.0 - on : on);
        fragColor = vec4(m, m, m, 1.0);
        return;
    }
    // settled pixels (the vast majority in most frames) and those the front has not reached take the cheap way
    // out. The front's noisy distance is dClean + 0.10 g1 + 0.045 g2 (|g| <= SD_GN_MAX), so most pixels are decided
    // before paying for the noise: vConst.z / vConst.w are this frame's thresholds in distance (fx_quad.vert), with
    // a margin so a fast decision always agrees with the exact test below.
    bool borderTime = !rev && p > 0.62;
    float eps = 1e-3 * vConst.x;
    float dS = vConst.z - eps, dA = vConst.w + eps;
    // settled during the border run (open): the seam's skirt is < 1/100 of an 8-bit step there, only the border
    // light remains (the same function as below)
    #define SD_SETTLED { fragColor = rev ? vec4(0.0) : (borderTime ? vec4(win.rgb + softLight(borderPulse(px, sdf, p, t) * 1.1), win.a) : win); return; }
    #define SD_AHEAD { fragColor = rev ? win : vec4(0.0); return; }
    if (dClean + 0.145 * SD_GN_MAX < dS) SD_SETTLED
    if (dClean - 0.145 * SD_GN_MAX > dA) SD_AHEAD
    vec2 o = hash22(vec2(uSeed * 17.0, 5.0)) * 50.0;
    float d1 = dClean + 0.10 * gnoise(up * 3.1 + o);
    if (d1 + 0.045 * SD_GN_MAX < dS) SD_SETTLED
    if (d1 - 0.045 * SD_GN_MAX > dA) SD_AHEAD
    float d = d1 + 0.045 * gnoise(up * 7.7 - o);
    // = sdRevealFrom(up, dClean, vConst.x), with the noise above
    float x = max(d / vConst.x, 0.0);
    x = x < 0.85 ? x : 0.85 + 0.15 * tanh((x - 0.85) / 0.15);
    float rt = SD_T0 + (SD_T1 - SD_T0) * pow(x, 0.9);
    if (rev) rt = 0.03 + (rt - SD_T0) / (SD_T1 - SD_T0) * 0.55;  // scatter: same front, starts at once
    if (rev ? p > rt + 0.34 : p > rt + (borderTime ? 0.12 : 0.08)) SD_SETTLED
    if (rev ? p < rt - 0.06 : p < rt - 0.3) SD_AHEAD

    // soft, fine-grained threshold (no blocks): small-scale noise jitters each pixel's moment
    vec2 lp = px / uScale;
    float jit = 0.55 * vnoise(lp / 2.2 + uSeed * 31.0) + 0.45 * vnoise(lp / 6.5 - uSeed * 17.0) - 0.5;
    float rtj = rt + 0.05 * jit;
    float on = smoothstep(rtj - 0.012, rtj + 0.030, p);
    float cover = rev ? 1.0 - on : on;

    float shape = 1.0 - smoothstep(-1.0 * uScale, 2.0 * uScale, sdf);  // light lives on the window
    vec2 q = unitPos(uvc);
    float hue = atan(q.y, q.x) / TAU + 0.3 * length(q) + 0.1 * jit + uSeed + 0.15 * t;
    vec3 deck = deckColor(hue);

    // the seam: a thin glowing edge where the content resolves (white-hot core, deck-colored skirt)
    float age = p - rtj - (rev ? 0.028 : 0.0);  // scatter: the glow sits on the hole side of the edge
    float seam = exp(-pow(age / 0.011, 2.0));
    float skirt = exp(-pow(age / 0.032, 2.0)) * 0.28;
    vec3 seamL = (mix(deck, vec3(1.0), 0.5) * seam * 0.9 + deck * skirt) * (0.85 + 0.3 * fract(jit * 7.0 + t * 3.0));

    // the nebula: before (open) / after (scatter) the seam, a faint shimmering haze holds the window's shape
    float ahead = rev ? (p - rt) : (rt - p);
    float neb = rev ? smoothstep(0.0, 0.04, ahead) * (1.0 - smoothstep(0.05, 0.3, ahead))
                    : smoothstep(-0.03, 0.02, ahead) * (1.0 - smoothstep(0.03, 0.26, ahead));
    vec3 nebula = vec3(0.0), dust = vec3(0.0);
    if (neb > 0.002 && uQuality > 0.7) {
        float n1 = fbm(lp / 70.0 + vec2(t * 0.25, -t * 0.18) + uSeed * 5.0, 2);
        float n2 = vnoise(lp / 14.0 - vec2(t * 0.6, t * 0.3));
        nebula = mix(deck, deckColor(hue + 0.33), 0.5 + 0.5 * n1) * neb * (0.10 + 0.10 * n1 + 0.08 * n2);
        dust = glitter(px, 0.035 + 0.07 * neb, t, 6.0 * uScale) * neb;
    }

    vec3 border = rev ? vec3(0.0) : borderPulse(px, sdf, p, t);

    vec3 light = softLight(((seamL * (rev ? 1.3 : 1.0) + nebula + dust) * shape + border) * 1.1);
    vec4 c = win * cover;
    fragColor = vec4(c.rgb + light, c.a);
}

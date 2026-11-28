// glitch_surface.frag - OPT-IN ONLY (looks like breakage on purpose). Jailbreak-era glitch:
// RGB channel split, block displacement, scanline tears, datamosh-like smears, corrupted blocks, stutter.
//   open  (glitch):     the window boots in broken pieces, glitches hard, a few residual stutters, then SNAPS clean
//   close (glitch-out): the glitch ramps up, blocks drop out, then a CRT power-off: squeeze to a white-hot line,
//                       line to a dot, dot fades
#include "fx_common.glsl"
#include "hb_scanlines.glsl"
in vec2 vPx;
in vec2 vUv;
flat in vec4 vConst;
out vec4 fragColor;

vec4 sampleSplit(vec2 px, float split, float vsplit) {
    vec4 r = canvasColorPx(px + vec2(split, vsplit));
    vec4 g = canvasColorPx(px);
    vec4 b = canvasColorPx(px - vec2(split, vsplit));
    float a = max(max(r.a, g.a), b.a);
    return vec4(r.r, g.g, b.b, a);
}

void main() {
    vec2 px = vPx;
    float p = uProgress;
    bool rev = uReverse == 1;
    // stepped time: the glitch updates at ~20 fps, like a decoder catching up
    float T = floor(uTime * 20.0);
    float fr = hash11(T * 13.7 + uSeed * 91.0);  // per-frame random

    // glitch amount
    float g = rev ? smoothstep(0.0, 0.32, p) : 1.0 - smoothstep(0.60, 0.70, p);
    if (!rev && p > 0.62 && p < 0.86) g = max(g, step(0.82, fr) * 0.55);  // residual stutters after the snap
    if (!rev && p >= 0.86) g = 0.0;

    // CRT power-off for glitch-out: vertical squeeze, then horizontal, then fade
    vec2 C = boxCenter();
    float sy = 1.0, sx = 1.0, boost = 0.0;
    if (rev) {
        float a = smoothstep(0.48, 0.70, p);
        float b = smoothstep(0.68, 0.86, p);
        sy = mix(1.0, 0.006, a * a * (3.0 - 2.0 * a));
        sx = mix(1.0, 0.008, b);
        boost = a;
    }
    vec2 rel = px - C;
    vec2 q = C + rel / vec2(sx, sy);  // where this pixel samples the (squeezed) picture

    // ---- block displacement (wide blocks), re-rolled every stepped frame
    float bs = mix(14.0, 46.0, hash11(T * 7.1 + 3.0)) * uScale;
    vec2 blk = floor(q / vec2(bs * 4.0, bs));
    // ---- dropped blocks (gaps), and the window boots in pieces (open): blocks appear in a ragged order at first
    float dropRate = rev ? 0.08 * g + 0.5 * smoothstep(0.3, 0.55, p) : 0.25 * (1.0 - smoothstep(0.0, 0.25, p)) + 0.05 * g;
    float dropped = step(1.0 - dropRate, hash11(dot(blk, vec2(12.9, 78.2)) + T * 3.1 + 5.0));
    if (!rev) {
        float on = hash11(dot(floor(px / (bs * vec2(4.0, 1.0))), vec2(3.1, 17.7)) + uSeed);
        if (p < 0.18 && on > p / 0.18) dropped = 1.0;
    }
    if (uMatte == 1) {  // blur follows the visible picture (none while it is broken or collapsing); needs nothing below
        float v = canvasColor(vUv).r * (1.0 - dropped) * (rev ? 1.0 - smoothstep(0.45, 0.6, p) : smoothstep(0.1, 0.4, p));
        fragColor = vec4(v, v, v, 1.0);
        return;
    }
    vec3 bh = hash31(dot(blk, vec2(17.3, 91.7)) + T * 31.0 + uSeed * 7.0);
    float moved = step(1.0 - 0.32 * g, bh.x);
    vec2 disp = vec2((bh.y - 0.5) * 140.0, (bh.z - 0.5) * 8.0) * uScale * moved * g;
    // ---- scanline tears: thin bands of rows torn sideways
    float row = floor(q.y / (2.0 * uScale));
    float band = floor(q.y / (9.0 * uScale));
    float tear = step(0.975 - 0.07 * g, hash11(band * 0.37 + T * 5.3 + uSeed));
    disp.x += (hash11(band * 1.7 + T) - 0.5) * 260.0 * uScale * tear * g;
    // ---- datamosh smear: inside some blocks the picture is dragged along one vector (repeated pixels)
    float mosh = step(1.0 - 0.22 * g, hash11(dot(blk, vec2(5.1, 3.7)) + T * 0.5 + 11.0)) * g;
    vec2 sdir = normalize(vec2(hash11(dot(blk, vec2(2.3, 8.9)) + T), 0.35) - vec2(0.5, 0.0) + 1e-3);
    vec2 sp = q + disp;
    if (mosh > 0.0) {
        float along = dot(sp - blk * vec2(bs * 4.0, bs), sdir);
        sp -= sdir * fract(along / (36.0 * uScale)) * 36.0 * uScale;  // snap back -> streaks
    }
    // ---- RGB split (bigger on hard frames)
    float split = (2.0 + 16.0 * g * g * (0.4 + fr)) * uScale;
    vec4 c = sampleSplit(sp, split * (moved > 0.5 ? 1.8 : 1.0), (fr - 0.5) * 3.0 * uScale * g);

    // ---- corrupted blocks: garbage color / inverted / posterized, and dropped blocks (gaps)
    float corrupt = step(1.0 - 0.10 * g, bh.z);
    if (corrupt > 0.5) {
        vec3 garbage = vec3(step(0.5, hash11(bh.x * 37.0)), step(0.5, hash11(bh.y * 53.0)), step(0.5, hash11(bh.z * 71.0)));
        float mode = hash11(bh.x * 9.0 + T);
        if (mode < 0.4) c.rgb = mix(c.rgb, garbage * c.a, 0.85);
        else if (mode < 0.7) c.rgb = c.a - c.rgb;                                // inverted
        else c.rgb = floor(c.rgb * 3.0) / 3.0;                                    // posterized
    }
    c *= 1.0 - dropped;

    // ---- scanlines + bright noise lines + a little static
    float scan = 1.0 - 0.18 * g * step(0.5, fract(px.y / (2.0 * uScale)));
    c.rgb *= scan;
    float line = step(0.996 - 0.01 * g, hash11(row * 0.71 + T * 2.0 + uSeed)) * g;
    vec3 lineC = mix(vec3(1.0), deckColor(row * 0.013 + T), 0.4) * line * 0.7 * c.a;
    float stat = (hash12(px / uScale + T) - 0.5) * 0.12 * g * c.a;

    // ---- the snap (open): one bright frame-wide flash line sweeping once, then clean
    float snap = rev ? 0.0 : bump(p, 0.66, 0.018) * exp(-pow((px.y - mix(uBox.y, uBox.y + uBox.w, (p - 0.62) / 0.08)) / (6.0 * uScale), 2.0));

    // ---- CRT: the squeezed picture gets brighter (energy conserved), then a white-hot line / dot
    vec3 crt = vec3(0.0);
    if (rev && boost > 0.0) {
        c.rgb = mix(c.rgb, vec3(c.a), 0.6 * boost) * (1.0 + 2.5 * boost);
        float lineY = exp(-pow(rel.y / (1.5 * uScale + 6.0 * uScale * (1.0 - boost)), 2.0));
        float lineX = 1.0 - smoothstep(0.5 * uBox.z * sx, 0.5 * uBox.z * sx + 4.0 * uScale, abs(rel.x));
        float dotG = exp(-length(rel) / (3.0 * uScale)) * smoothstep(0.7, 0.86, p);
        float fade = 1.0 - smoothstep(0.86, 1.0, p);
        crt = (vec3(0.9, 0.95, 1.0) * lineY * lineX * boost * 1.2 + vec3(1.0) * dotG * 1.5) * fade;
        // house style: this is the lock screen's CRT switch-off, so it gets bouncer's switch-off scanlines too
        // (screen rows, ramping in with the squeeze: picture *= hb_scan_tint(sl, smoothstep(0.05, 0.6, k)))
        float tint = hb_scan_tint(hb_scanline(px.y, uScale), smoothstep(0.05, 0.6, boost) * uScanlines);
        c.rgb *= tint;
        crt *= tint;
        c *= fade;
    }

    vec3 add = lineC + crt + vec3(1.0) * snap * 0.9;
    fragColor = vec4(max(c.rgb + stat, 0.0) + add, c.a);
}

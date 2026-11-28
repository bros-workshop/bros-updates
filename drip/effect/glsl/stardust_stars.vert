// stardust_stars.vert - stateless instanced stars for stardust (open) and scatter (close, uReverse).
// Open: each star spirals in (one coherent vortex per window) from just outside the window and lands
// exactly where and when its pixel resolves (sdReveal), flaring into a 4-point glint that hands over to
// the pixel. Scatter: born where the window dissolves, carrying its color, spiraling out and twinkling away.
layout(location = 0) in vec2 aCorner;

#include "particles_common.glsl"
#include "fx_common.glsl"
#include "stardust_common.glsl"

out vec2 vLocal;
flat out vec4 vA;  // half streak length, core radius, halo radius, spike length
flat out vec4 vB;  // core color * intensity
flat out vec4 vC;  // halo color * intensity
flat out vec4 vD;  // spike intensity, tail brightness, -, -

// Spiral in box-normalized space: polar interpolation from (r0, a0) to (r1, a1).
vec2 spiralQ(float r0, float a0, float r1, float a1, float s) {
    float er = 1.0 - pow(1.0 - s, 2.4);  // radius: fast start, gentle arrival
    float ea = 1.0 - pow(1.0 - s, 1.6);  // angle: keeps turning until the end
    float r = mix(r0, r1, er), a = mix(a0, a1, ea);
    return vec2(cos(a), sin(a)) * r;
}

void main() {
    int i = gl_InstanceID;
    bool rev = uReverse == 1;
    vec2 corner = aCorner * 2.0 - 1.0;
    gl_Position = vec4(-4.0, -4.0, 0.0, 1.0);
    vLocal = vec2(0.0);
    vA = vB = vC = vD = vec4(0.0);
    if (i >= uCount) return;

    uint seed = pSeedU() ^ 0x51ed270bU;
    uint s = pHash(uint(i) * 0x9e3779b9U ^ seed);
    // target / origin inside the rounded window shape (R2 spread + jitter)
    vec2 tuv = pR2(uint(i), seed ^ 0x2545f491U);
    tuv += (vec2(pRand(s), pRand(s)) - 0.5) * (0.8 / sqrt(float(max(uCount, 1))));
    tuv = clamp(tuv, vec2(0.004), vec2(0.996));
    vec2 T = uvToPx(tuv);
    if (windowSDF(T) > -0.5 * uScale) return;  // rounded corners

    float fm = sdFrontMax();
    float rt = sdReveal(tuv, fm);
    if (rev) rt = 0.03 + (rt - SD_T0) / (SD_T1 - SD_T0) * 0.55;

    float hero = pRand(s) < 0.06 ? 1.0 : 0.0;           // a few big bright stars with long spikes
    float D = rev ? 0.32 + 0.32 * pRand(s) : 0.20 + 0.24 * pRand(s);  // flight time (progress units)
    float spin = sdSpin();
    vec2 q1 = sdToQ(T);
    float r1 = length(q1), a1 = atan(q1.y, q1.x);
    float r0 = 1.08 + (SD_REACH - 1.12) * pRand(s);     // start just outside the box (in box units)
    float swirl = (1.1 + 1.3 * pRand(s)) * spin;
    float a0 = a1 - swirl;
    float hue = float(i) * 0.6180339 + uSeed;
    vec3 deck = mix(deckColor(hue), vec3(1.0), 0.2);

    float p = uProgress;
    vec2 head, tail;
    float I, spikeI = 0.0, coreR, tailK = 0.35;
    float shutter = 0.006;
    coreR = uScale * (hero > 0.5 ? 1.6 + 0.7 * pRand(s) : 0.85 + 0.7 * pRand(s) * pRand(s));
    float glinty = hero > 0.5 || pRand(s) < 0.22 ? 1.0 : 0.0;
    float tw = 0.65 + 0.35 * sin(uTime * (10.0 + 16.0 * pRand(s)) + 30.0 * pRand(s));

    if (!rev) {
        float land = rt + 0.004;
        float born = land - D;
        float a = p - born;
        if (a <= 0.0) return;
        float s01 = a / D;
        if (s01 < 1.0) {
            head = sdFromQ(spiralQ(r0, a0, r1, a1, s01));
            tail = sdFromQ(spiralQ(r0, a0, r1, a1, max(s01 - shutter / D, 0.0)));
            I = smoothstep(0.0, 0.16, s01) * (0.55 + 0.45 * tw) * (0.8 + 0.6 * s01);
        } else {
            head = tail = T;
            float after = a - D;  // landed: a glint that hands over to the pixel
            float g = exp(-after / (hero > 0.5 ? 0.09 : 0.05));
            if (g < 0.02 || after > 0.3) return;
            I = 1.4 * g * (0.75 + 0.25 * tw);
            spikeI = g * glinty * (hero > 0.5 ? 1.0 : 0.6);
        }
        // the flare right at the landing moment
        I += 1.3 * bump(a, D, 0.018);
        spikeI += 0.9 * glinty * bump(a, D, 0.02);
    } else {
        float a = p - rt;  // scatter: born as its pixel dissolves, flies outward
        if (a <= 0.0 || a >= D) return;
        float s01 = a / D;
        float er = s01 * s01 * (1.6 - 0.6 * s01);
        head = sdFromQ(spiralQ(r1, a1, r0 * 1.12, a1 + swirl, er));
        tail = sdFromQ(spiralQ(r1, a1, r0 * 1.12, a1 + swirl, max(er - 0.05, 0.0)));
        vec4 wc = canvasColor(tuv);
        vec3 base = wc.a > 0.01 ? wc.rgb / wc.a : vec3(0.0);
        deck = mix(deck, max(base, vec3(0.05)) * 1.6, 0.45);
        I = (1.0 + 1.4 * bump(a, 0.0, 0.03)) * (0.5 + 0.5 * tw) * (1.0 - smoothstep(0.55, 1.0, s01));
        spikeI = 0.7 * bump(a, 0.01, 0.03) + (hero > 0.5 ? 0.4 * (1.0 - s01) : 0.0);
        tailK = 0.5;
    }
    I *= hero > 0.5 ? 1.8 : 1.25;
    I *= 0.75 + 0.25 * uQuality;
    if (I < 0.01) return;

    float rcEff = max(coreR, 0.7);
    float rh = rcEff * 6.0 + 3.0 * uScale;
    float spikeL = (hero > 0.5 ? 16.0 : 7.0) * uScale * clamp(spikeI, 0.0, 1.5);
    vec2 dv = head - tail;
    float L = length(dv);
    vec2 ax = L > 0.01 ? dv / L : vec2(1.0, 0.0);
    vec2 ay = vec2(-ax.y, ax.x);
    float smear = pow((2.0 * rcEff) / (2.0 * rcEff + L), 0.4);
    float hl = 0.5 * L;
    float ext = max(hl + rh, spikeL * 2.2 + rcEff);
    vLocal = corner * vec2(ext, max(rh, spikeL * 2.2 + rcEff));
    vec2 pos = 0.5 * (head + tail) + ax * vLocal.x + ay * vLocal.y;
    vA = vec4(hl, rcEff, rh, spikeL);
    vB = vec4(mix(deck, vec3(1.0), 0.72) * I * smear * 1.25, 0.0);
    vC = vec4(deck * I * 0.42, 0.0);
    vD = vec4(spikeI, tailK, ax);
    gl_Position = vec4(pxToClip(pos), 0.0, 1.0);
}

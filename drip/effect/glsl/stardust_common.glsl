// stardust_common.glsl - THE coalescing front, shared by the stardust surface and its stars (and by scatter,
// which runs it backwards). Include after fx_common.glsl.
//
// The window resolves out of a star field: a few nucleation sites (seeded) grow, merge and cover the window;
// every pixel resolves at sdReveal(uv) and every star lands exactly where and when its pixel resolves, so
// the landing stars "become" the pixels.

const float SD_T0 = 0.15;  // progress at which the first grains resolve
const float SD_T1 = 0.78;  // ... and the last ones (then the border flash)

// Nucleation sites in unit space (height 1, centered): the first near the center, the others spread out.
vec2 sdSite(int k) {
    vec2 h = hash22(vec2(uSeed * 37.1 + float(k) * 7.31, float(k) * 1.7 + 0.3));
    vec2 spread = k == 0 ? vec2(0.16 * boxAspect(), 0.14) : vec2(0.38 * boxAspect(), 0.34);
    return (h - 0.5) * 2.0 * spread;
}
// later sites start a little later and grow slower, so the patches merge organically
float sdSiteWeight(int k) { return k == 0 ? 1.0 : 1.22 + 0.4 * hash11(uSeed * 13.0 + float(k)); }

float sdDistClean(vec2 p) {
    float d = 1e9;
    for (int k = 0; k < 4; k++) d = min(d, length(p - sdSite(k)) * sdSiteWeight(k));
    return d;
}

// The noise-free distance of the last-reached points (corners / edge midpoints). Cheap; compute it per
// vertex and pass it flat to fragments.
float sdFrontMax() {
    float m = 0.0;
    for (int i = 0; i < 8; i++) {
        vec2 c = i < 4 ? vec2(float(i & 1), float(i >> 1)) : (i < 6 ? vec2(0.5, float(i - 4)) : vec2(float(i - 6), 0.5));
        m = max(m, sdDistClean(unitPos(c)));
    }
    return m + 0.08;
}

// Same with the sites precomputed (fx_quad.vert passes xy = site, z = weight, flat): per-pixel version.
float sdDistSites(vec2 p, vec4 s0, vec4 s1, vec4 s2, vec4 s3) {
    return min(min(length(p - s0.xy) * s0.z, length(p - s1.xy) * s1.z), min(length(p - s2.xy) * s2.z, length(p - s3.xy) * s3.z));
}

float sdRevealFrom(vec2 p, float dClean, float frontMax) {
    vec2 o = hash22(vec2(uSeed * 17.0, 5.0)) * 50.0;
    float d = dClean + 0.10 * gnoise(p * 3.1 + o) + 0.045 * gnoise(p * 7.7 - o);
    float x = max(d / frontMax, 0.0);
    x = x < 0.85 ? x : 0.85 + 0.15 * tanh((x - 0.85) / 0.15);
    return SD_T0 + (SD_T1 - SD_T0) * pow(x, 0.9);
}

// |gnoise| never exceeds this (theory: 1.4142 for its gradient range; 1.151 seen in 40M samples).
const float SD_GN_MAX = 1.5;

// Inverse of the reveal mapping (sdRevealFrom): the noisy front distance at which a pixel resolves at progress
// r. Pixels with a smaller distance resolve earlier. -1e9 / 1e9 outside [SD_T0, SD_T1) (nothing / everything).
float sdDistAt(float r, float frontMax) {
    float u = (r - SD_T0) / (SD_T1 - SD_T0);
    if (u <= 0.0) return -1e9;
    if (u >= 1.0) return 1e9;
    float xs = pow(u, 1.0 / 0.9);
    float x = xs < 0.85 ? xs : 0.85 + 0.15 * atanh(min((xs - 0.85) / 0.15, 0.999999));
    return x * frontMax;
}

// Progress at which window point uv (0..1) resolves, in [SD_T0, SD_T1].
float sdReveal(vec2 uv, float frontMax) {
    vec2 p = unitPos(uv);
    vec2 o = hash22(vec2(uSeed * 17.0, 5.0)) * 50.0;
    float d = sdDistClean(p) + 0.10 * gnoise(p * 3.1 + o) + 0.045 * gnoise(p * 7.7 - o);
    float x = max(d / frontMax, 0.0);
    x = x < 0.85 ? x : 0.85 + 0.15 * tanh((x - 0.85) / 0.15);  // outliers never plateau at the end
    return SD_T0 + (SD_T1 - SD_T0) * pow(x, 0.9);
}

// Vortex direction of the whole star field (+1 / -1 per window).
float sdSpin() { return hash11(uSeed * 3.3 + 0.7) < 0.5 ? -1.0 : 1.0; }

// Box-normalized space used for the star paths: q = (px - center) / half size (|q| <= 1 inside the box).
vec2 sdToQ(vec2 px) { return (px - boxCenter()) / (0.5 * uBox.zw); }
vec2 sdFromQ(vec2 q) { return boxCenter() + q * 0.5 * uBox.zw; }

// How far beyond the window box the star field reaches, in box-normalized units (see effectMargins).
const float SD_REACH = 1.34;

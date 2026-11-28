// particles_common.glsl - helpers shared by the particle vertex + fragment shaders.
// Owner: particles pass author. Pulled in by particles.vert / particles.frag via #include.
//
// Everything here is a pure function of (instance index, uSeed, uProgress, uTime): no state.

uniform int   uKind;     // 0 = embers + sparks (additive light), 1 = ash flakes (premultiplied)
uniform int   uLayer;    // embers: 0 = far layer (even indices), 1 = near layer (odd indices)
uniform int   uCount;    // total particles of this kind (both layers together)
uniform float uDensity;  // window-area factor computed on the CPU (1.0 ~ 1100x660 fb px at scale 1.5)

// ---------------------------------------------------------------- integer hashing (no float precision issues)
// pHash: "lowbias32" by Chris Wellons, hash-prospector (public domain / Unlicense)
uint pHash(uint x) {
    x ^= x >> 16;
    x *= 0x7feb352dU;
    x ^= x >> 15;
    x *= 0x846ca68bU;
    x ^= x >> 16;
    return x;
}
// Advance a random stream and return a float in [0,1).
float pRand(inout uint s) {
    s = pHash(s + 0x9e3779b9U);
    return float(s >> 8) * (1.0 / 16777216.0);
}
uint pSeedU() { return pHash(uint(uSeed * 16777216.0) ^ 0x632be5abU); }

// R2 low-discrepancy sequence (plastic-number lattice) in exact 32-bit fixed point, offset per salt.
// Gives an even spread of spawn points without a visible grid once jittered.
vec2 pR2(uint i, uint salt) {
    uvec2 v = uvec2(i * 3242174889U + pHash(salt), i * 2447445414U + pHash(salt ^ 0x5bd1e995U));
    return vec2(v >> 8U) * (1.0 / 16777216.0);
}

// ---------------------------------------------------------------- noise with analytic derivatives
// Gradient noise: returns (value, d/dx, d/dy). Value roughly in [-1,1].
vec3 pNoiseD(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    vec2 du = 30.0 * f * f * (f * (f - 2.0) + 1.0);
    vec2 ga = hash22(i) * 2.0 - 1.0;
    vec2 gb = hash22(i + vec2(1.0, 0.0)) * 2.0 - 1.0;
    vec2 gc = hash22(i + vec2(0.0, 1.0)) * 2.0 - 1.0;
    vec2 gd = hash22(i + vec2(1.0, 1.0)) * 2.0 - 1.0;
    float va = dot(ga, f);
    float vb = dot(gb, f - vec2(1.0, 0.0));
    float vc = dot(gc, f - vec2(0.0, 1.0));
    float vd = dot(gd, f - vec2(1.0, 1.0));
    float k = va - vb - vc + vd;
    float v = va + u.x * (vb - va) + u.y * (vc - va) + u.x * u.y * k;
    vec2 d = ga + u.x * (gb - ga) + u.y * (gc - ga) + u.x * u.y * (ga - gb - gc + gd)
           + du * (u.yx * k + vec2(vb, vc) - va);
    return vec3(v, d);
}

// Curl of a scalar noise potential: a divergence-free (swirly, incompressible-looking) 2D field.
vec2 pCurl(vec2 p) {
    vec3 n = pNoiseD(p);
    return vec2(n.z, -n.y);
}

// ---------------------------------------------------------------- the plume: shared turbulent flow field
// Characteristic eddy size in fb px (bigger windows -> bigger eddies).
float pEddy() { return 0.22 * uBox.w + 0.10 * uBox.z + 70.0 * uScale; }

// Speed unit in fb px per unit of progress (ties speeds to the window size and monitor scale).
float pSpeed() { return uBox.w + 260.0 * uScale; }
// Climb unit in fb px: how high the plume carries things (the effect bounds reach 0.85*h + 160*scale
// above the window, so the strongest embers leave the window and fade out near the top).
float pClimbUnit() { return uBox.w + 200.0 * uScale; }

// Turbulent velocity (unit-ish magnitude) at fb position x and absolute progress t. The eddies
// drift upward with the hot air, the fine layer churns faster. Both particle kinds sample the
// same field, so embers and ash ride the same gusts.
vec2 pFlow(vec2 x, float t) {
    float L = pEddy();
    vec2 so = vec2(uSeed * 41.3, uSeed * 73.9);
    vec2 v = pCurl(x / L + so + vec2(0.0, t * 3.0));
    v += 0.55 * pCurl(x / (0.38 * L) + so.yx + vec2(t * 1.3, t * 7.5));
    return v;
}

// Soft fade near the effect bounds so nothing gets clipped by the scissor (no hard edges/popping).
float pBoundsFade(vec2 p, float margin) {
    vec4 b = uBounds;
    float fx = smoothstep(b.x, b.x + margin, p.x) * smoothstep(b.x + b.z, b.x + b.z - margin, p.x);
    float fy = smoothstep(b.y, b.y + 2.5 * margin, p.y) * smoothstep(b.y + b.w, b.y + b.w - 0.5 * margin, p.y);
    return fx * fy;
}

// Window-local uv of the earliest-igniting point (where the fire starts). Coarse grid + 2 refinements
// of igniteTime() itself, so it follows whatever shape the surface author gives the front.
vec2 pIgnitionUV() {
    float best = 1e9;
    vec2 bu = vec2(0.5, 1.0);
    for (int j = 0; j < 5; j++) {
        for (int i = 0; i < 9; i++) {
            vec2 uv = vec2((float(i) + 0.5) / 9.0, (float(j) + 0.5) / 5.0);
            uv.y = j == 4 ? 0.995 : uv.y;  // the bottom edge is a common ignition spot
            float t = igniteTime(uv);
            if (t < best) { best = t; bu = uv; }
        }
    }
    vec2 st = vec2(0.5 / 9.0, 0.5 / 5.0);
    for (int r = 0; r < 2; r++) {
        vec2 c = bu;
        for (int j = -1; j <= 1; j++) {
            for (int i = -1; i <= 1; i++) {
                vec2 uv = clamp(c + vec2(float(i), float(j)) * st, vec2(0.0), vec2(1.0));
                float t = igniteTime(uv);
                if (t < best) { best = t; bu = uv; }
            }
        }
        st *= 0.5;
    }
    return bu;
}

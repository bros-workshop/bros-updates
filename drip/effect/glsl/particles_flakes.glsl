// particles_flakes.glsl - glowing ash flakes: closed-form motion (vertex stage only).
// Owner: particles pass author.
//
// A flake is a ragged piece of the window that breaks off just behind the burn front. At birth it
// sits exactly where it was in the window (same orientation, same pixels), then peels off: it
// rises with the hot air, flutters sideways, spins and tumbles (fake 3D flip = one axis scaled by
// cos(tumble)), chars from the edges in, glows at its burning rim, cools to gray ash, crumbles
// and fades.

struct Flake {
    vec2  uv0;     // birth uv (window-local)
    vec2  p0;      // birth position (fb px)
    float t0;      // birth progress
    float life;    // lifetime (progress units)
    float r0;      // radius (fb px)
    float climb;   // height gained from the plume lift (px)
    float tauR;    // time to reach peak lift speed
    float tauD;    // how long the lift lasts
    float drift;   // residual rise speed (px / progress)
    float swayA;   // flutter amplitude (px)
    float swayW;   // flutter angular rate (rad / progress)
    float swayPh;  // flutter phase
    float rotW;    // in-plane spin rate (rad / progress)
    float tumW;    // tumble (flip) rate (rad / progress)
    float turb;    // turbulence speed (px / progress)
    float heat0;   // how far behind the front it was born (0 = right at the front)
    vec2  shape;   // outline seed
};

// smooth ramp-up of a constant rate: integral of (1 - e^(-s/tau)) ds
float pRamp(float a, float tau) { return a - tau * (1.0 - exp(-a / tau)); }

vec2 flakeBase(Flake f, float a) {
    float up = f.climb * pLift(a, f.tauR, f.tauD) + f.drift * a;
    float sway = f.swayA * (sin(f.swayW * pRamp(a, 0.05) + f.swayPh) - sin(f.swayPh));
    return f.p0 + vec2(sway, -up);
}

vec2 flakePos(Flake f, float a) {
    vec2 d = vec2(0.0);
    for (int k = 0; k < 3; k++) {
        float s = a * (float(k) + 0.5) * (1.0 / 3.0);
        d += pFlow(flakeBase(f, s), f.t0 + s);
    }
    return flakeBase(f, a) + d * (a * (1.0 / 3.0)) * f.turb;
}

bool flakeSetup(int i, out Flake f) {
    uint seed = pSeedU() ^ 0x85ebca6bU;
    uint s = pHash(uint(i) * 0x9e3779b9U ^ seed);
    float S = pSpeed();
    float H = pClimbUnit();
    float sc = uScale;
    vec2 uv = pR2(uint(i), seed ^ 0xc2b2ae35U);
    uv += (vec2(pRand(s), pRand(s)) - 0.5) * (0.7 / sqrt(float(max(uCount, 1))));
    uv = clamp(uv, vec2(0.0), vec2(1.0));
    if (windowColor(uv).a < 0.2) return false;
    f.uv0 = uv;
    f.p0 = uvToPx(uv);
    f.heat0 = 0.004 + 0.03 * pRand(s);
    f.t0 = igniteTime(uv) + f.heat0;
    f.life = 0.32 + 0.3 * pRand(s);
    float rs = pRand(s);
    f.r0 = sc * (rs < 0.06 ? 11.0 + 7.0 * pRand(s) : 2.6 + 7.5 * pow(pRand(s), 2.2));
    float light = 1.0 - 0.5 * smoothstep(5.0 * sc, 16.0 * sc, f.r0);  // big flakes are lazier
    f.climb = H * (0.25 + 0.6 * pRand(s)) * light;
    f.tauR = 0.05 + 0.04 * pRand(s);
    f.tauD = 0.2 + 0.15 * pRand(s);
    f.drift = H * (0.08 + 0.2 * pRand(s)) * light;
    f.swayA = sc * (5.0 + 20.0 * pRand(s));
    f.swayW = 12.0 + 18.0 * pRand(s);
    f.swayPh = pRand(s) * 6.2831853;
    f.rotW = (pRand(s) * 2.0 - 1.0) * 12.0;
    f.tumW = (pRand(s) < 0.5 ? -1.0 : 1.0) * (6.0 + 26.0 * pRand(s)) * light;
    f.turb = S * 0.4;
    f.shape = vec2(pRand(s), pRand(s)) * 57.0;
    f.life = min(f.life, 0.985 - f.t0);
    return f.life > 0.03;
}

// Builds the flake quad for flake instance `id`. Returns false if not alive.
//   local = flake-space px (before spin/flip; the fragment rebuilds the shape from it)
//   A = (birth uv, radius, burn-in amount)   B = (shape seed, cos(tumble), char amount)
//   C = (rim glow intensity, rim temperature, ash amount, opacity)
bool flakeVertex(int id, vec2 corner, out vec2 pos, out vec2 local, out vec4 A, out vec4 B, out vec4 C) {
    if (id >= uCount) return false;
    Flake f;
    if (!flakeSetup(id, f)) return false;
    float a = uProgress - f.t0;
    if (a <= 0.0 || a >= f.life) return false;
    float x = a / f.life;

    vec2 c = flakePos(f, a);
    float rot = f.rotW * pRamp(a, 0.06);
    float tum = f.tumW * pRamp(a, 0.05);
    float cf = cos(tum);
    float shrink = 1.0 - 0.35 * smoothstep(0.3, 1.0, x);

    float pad = 1.35;  // room for the outer glow
    local = corner * f.r0 * pad;
    vec2 q = vec2(local.x * cf, local.y) * shrink;
    float cr = cos(rot), sr = sin(rot);
    pos = c + vec2(cr * q.x - sr * q.y, sr * q.x + cr * q.y);

    // burn timeline: window pixels char from the rim in within ~0.2 s, the burning rim eats the
    // flake while it glows (hot -> deep red), what is left cools to gray ash and crumbles away
    float charA = smoothstep(0.0, 0.2, x + f.heat0 * 4.0);
    float eat = 0.1 * smoothstep(0.0, 0.2, x) + 0.9 * pow(smoothstep(0.2, 1.0, x), 1.5);
    float glowI = 0.9 * (1.0 - smoothstep(0.08, 0.55, x)) + 0.25 * (1.0 - smoothstep(0.5, 0.85, x));
    float glowT = mix(0.62, 0.4, smoothstep(0.0, 0.6, x));
    float ash = smoothstep(0.25, 0.7, x);
    float op = (1.0 - smoothstep(0.78, 1.0, x)) * pBoundsFade(c, 30.0 * uScale);
    A = vec4(f.uv0, f.r0, eat);
    B = vec4(f.shape, cf, charA);
    C = vec4(glowI, glowT, ash, op);
    return op > 0.003;
}

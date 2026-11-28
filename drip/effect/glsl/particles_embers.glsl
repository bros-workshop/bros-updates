// particles_embers.glsl - embers & sparks: closed-form trajectories (vertex stage only).
// Owner: particles pass author.
//
// Index layout (uCount embers, split into far/near layers by index parity):
//   [0, nIgn)            ignition burst: a fountain of sparks + embers where the fire starts
//   [nIgn, nIgn + nPop)  "pops": groups of POP_N sparks sharing a birth point/time (crackling)
//   [nIgn + nPop, ..)    front embers (most) and lingering embers, born where the front passes
//
// Kinematics (a = age in progress units):
//   base(a) = p0 + ej * tauE * (1 - e^(-a/tauE))   ejection, killed by drag
//           + up * climb * lift(a)                 plume lift: accelerates (tauR), then the plume
//                                                  loses its push (tauD) and the ember hangs
//           + up * drift * a                       residual slow rise of the hot air
//           + 0.5 * grav * a^2                     heavy sparks arc down
//   pos(a)  = base(a) + turb * integral_0^a flow(base(s), t0 + s) ds   (3-point midpoint rule)

const int POP_N = 6;

struct Ember {
    vec2  p0;      // birth position (fb px)
    float t0;      // birth progress
    float life;    // lifetime (progress units)
    vec2  ej;      // ejection velocity (px / progress)
    float tauE;    // drag time constant of the ejection
    float climb;   // height gained from the plume lift (px)
    float tauR;    // time to reach peak lift speed
    float tauD;    // how long the lift lasts
    float drift;   // residual rise speed (px / progress)
    float grav;    // downward acceleration (px / progress^2)
    float turb;    // turbulence speed (px / progress)
    float size;    // core radius (fb px)
    float temp;    // birth temperature (blackbody t)
    float cool;    // how much it cools over its life
    float bright;  // intensity
    float flick;   // flicker depth
    float flickHz; // flicker rate (per second of uTime)
    float shutter; // motion-blur window (progress units)
    float tailK;   // brightness at the tail of the streak relative to the head
    float fadeIn;  // fade-in time (progress units)
    float phase;   // random phase
};

// Normalized plume lift (0 -> 1): velocity ~ e^(-a/tauD) - e^(-a/tm), i.e. zero at birth, peaks
// fast, then dies away so the particle decelerates and hangs in the air.
float pLift(float a, float tauR, float tauD) {
    float tm = tauD * tauR / (tauD + tauR);
    return (tauD * (1.0 - exp(-a / tauD)) - tm * (1.0 - exp(-a / tm))) / (tauD - tm);
}

vec2 emberBase(Ember e, float a) {
    float ke = e.tauE * (1.0 - exp(-a / e.tauE));
    float up = e.climb * pLift(a, e.tauR, e.tauD) + e.drift * a;
    return e.p0 + e.ej * ke + vec2(0.0, 0.5 * e.grav * a * a - up);
}

vec2 emberPos(Ember e, float a) {
    vec2 d = vec2(0.0);
    for (int k = 0; k < 3; k++) {
        float s = a * (float(k) + 0.5) * (1.0 / 3.0);
        d += pFlow(emberBase(e, s), e.t0 + s);
    }
    return emberBase(e, a) + d * (a * (1.0 / 3.0)) * e.turb;
}

// Direction within +-spread radians of straight up (fb y is down).
vec2 pUpDir(float r, float spread) {
    float ang = (r * 2.0 - 1.0) * spread;
    return vec2(sin(ang), -cos(ang));
}

// Fill `e` for global ember index i. Returns false if this particle never lives.
bool emberSetup(int i, out Ember e) {
    uint seed = pSeedU();
    uint s = pHash(uint(i) * 0x9e3779b9U ^ seed);
    float S = pSpeed();
    float H = pClimbUnit();
    float sc = uScale;
    int nIgn = int(float(uCount) * 0.07);
    int nPop = (int(float(uCount) * 0.22) / POP_N) * POP_N;

    e.phase = pRand(s);
    e.grav = 0.0;
    e.cool = 0.55;
    e.tailK = 0.45;
    e.fadeIn = 0.02;
    e.tauE = 0.05;
    vec2 uv;

    if (i < nIgn) {
        // ---- ignition burst: a fountain where the fire starts, right as it catches
        vec2 ig = pIgnitionUV();
        float r = pRand(s);
        float ang = pRand(s) * 6.2831853;
        uv = ig + vec2(cos(ang), sin(ang)) * r * vec2(26.0, 10.0) * sc / uBox.zw;
        uv.y = min(uv.y, 0.995);
        e.t0 = igniteTime(ig) + 0.004 + 0.06 * pow(pRand(s), 2.0);
        float spark = step(0.35, pRand(s));  // 65% fast sparks, 35% heavier embers
        e.ej = pUpDir(pRand(s), mix(1.2, 0.85, spark)) * S * mix(0.6 + 1.4 * pRand(s), 1.5 + 5.5 * pow(pRand(s), 2.0), spark);
        e.tauE = mix(0.05, 0.03, spark);
        e.climb = H * (0.7 + 1.1 * pRand(s));
        e.tauR = 0.035;
        e.tauD = 0.16 + 0.1 * pRand(s);
        e.drift = H * 0.25;
        e.grav = pRand(s) < 0.25 * spark ? S * 7.0 : 0.0;
        e.turb = S * 0.45;
        e.life = mix(0.3 + 0.3 * pRand(s), 0.14 + 0.24 * pRand(s), spark);
        e.size = sc * mix(0.9 + 1.1 * pRand(s), 0.45 + 0.6 * pRand(s), spark);
        e.temp = 0.72 + 0.25 * pRand(s);
        e.bright = 1.4;
        e.flick = mix(0.45, 0.25, spark);
        e.flickHz = 14.0;
        e.shutter = mix(0.008, 0.016, spark);
        e.tailK = mix(0.4, 0.12, spark);
        e.fadeIn = 0.006;
    } else if (i < nIgn + nPop) {
        // ---- pops: a cluster of sparks spat out of one point of the burning zone (crackle)
        int g = (i - nIgn) / POP_N;
        uint gs = pHash(uint(g) * 0x68e31da4U ^ seed ^ 0x1b873593U);
        uv = pR2(uint(g), seed ^ 0x2545f491U);
        uv += (vec2(pRand(gs), pRand(gs)) - 0.5) * 0.08;
        uv = clamp(uv, vec2(0.01), vec2(0.99));
        e.t0 = igniteTime(uv) + 0.012 + 0.09 * pow(pRand(gs), 1.5) + 0.025 * pow(pRand(s), 2.0);
        float popPower = 0.6 + 0.8 * pRand(gs);
        e.ej = pUpDir(pRand(s), 1.7) * S * popPower * (0.5 + 3.5 * pow(pRand(s), 2.0));
        e.tauE = 0.022 + 0.025 * pRand(s);
        e.climb = H * (0.1 + 0.4 * pRand(s));
        e.tauR = 0.04;
        e.tauD = 0.12;
        e.drift = H * 0.15;
        e.grav = pRand(s) < 0.3 ? S * 6.0 : 0.0;
        e.turb = S * 0.25;
        e.life = 0.06 + 0.16 * pRand(s);
        e.size = sc * (0.38 + 0.55 * pRand(s));
        e.temp = 0.78 + 0.2 * pRand(s);
        e.cool = 0.5;
        e.bright = 1.2;
        e.flick = 0.25;
        e.flickHz = 20.0;
        e.shutter = 0.011;
        e.tailK = 0.1;
        e.fadeIn = 0.004;
    } else {
        // ---- embers born where the front passes (most), or glowing motes lingering in the char
        int j = i - nIgn - nPop;
        int nRest = max(uCount - nIgn - nPop, 1);
        uv = pR2(uint(j), seed ^ 0x7f4a7c15U);
        uv += (vec2(pRand(s), pRand(s)) - 0.5) * (0.7 / sqrt(float(nRest)));
        uv = clamp(uv, vec2(0.005), vec2(0.995));
        bool linger = pRand(s) < 0.36;
        if (!linger) {
            e.t0 = igniteTime(uv) + 0.004 + 0.08 * pow(pRand(s), 2.0);
            e.ej = pUpDir(pRand(s), 1.0) * S * (0.1 + 0.8 * pRand(s));
            e.climb = H * (0.2 + 1.1 * pow(pRand(s), 1.7));
            e.tauR = 0.04 + 0.04 * pRand(s);
            e.tauD = 0.2 + 0.2 * pRand(s);
            e.drift = H * (0.1 + 0.2 * pRand(s));
            e.turb = S * 1.25;
            e.life = 0.28 + 0.32 * pRand(s);
            e.size = sc * (0.5 + 1.1 * pow(pRand(s), 3.0));
            e.temp = 0.56 + 0.26 * pRand(s);
            e.bright = 1.0;
            e.flick = 0.5;
            e.flickHz = 9.0 + 8.0 * pRand(s);
            e.shutter = 0.006;
        } else {
            e.t0 = igniteTime(uv) + 0.03 + 0.3 * pRand(s);
            e.ej = pUpDir(pRand(s), 1.5) * S * 0.2 * pRand(s);
            e.tauE = 0.06;
            e.climb = H * (0.1 + 0.35 * pRand(s));
            e.tauR = 0.06;
            e.tauD = 0.35;
            e.drift = H * (0.1 + 0.25 * pRand(s));
            e.turb = S * 1.4;
            e.life = 0.35 + 0.27 * pRand(s);
            e.size = sc * (0.8 + 1.4 * pow(pRand(s), 2.0));
            e.temp = 0.5 + 0.18 * pRand(s);
            e.cool = 0.35;
            e.bright = 1.1;
            e.flick = 0.7;
            e.flickHz = 3.0 + 4.0 * pRand(s);
            e.shutter = 0.005;
            e.fadeIn = 0.04;
        }
        if (windowColor(uv).a < 0.2) return false;
    }
    e.p0 = uvToPx(uv);
    // depth layers: far embers are smaller, dimmer and a bit slower (parallax)
    if (uLayer == 0) {
        e.size *= 0.75;
        e.bright *= 0.7;
        e.climb *= 0.88;
        e.ej *= 0.88;
    } else {
        e.size *= 1.12;
    }
    // everything has burned out before progress 1
    e.life = min(e.life, 0.985 - e.t0);
    return e.life > 0.015;
}

// Builds the streak quad for ember instance `id` of the current layer. Returns false if not alive.
//   local = quad coords in px (x along the motion streak, origin at the streak center)
//   A = (half streak length, core radius, halo radius, tail brightness)
//   B.rgb = core color * intensity, C.rgb = halo color * intensity
bool emberVertex(int id, vec2 corner, out vec2 pos, out vec2 local, out vec4 A, out vec4 B, out vec4 C) {
    int i = id * 2 + uLayer;
    if (i >= uCount) return false;
    Ember e;
    if (!emberSetup(i, e)) return false;
    float a = uProgress - e.t0;
    if (a <= 0.0 || a >= e.life) return false;
    float x = a / e.life;

    vec2 head = emberPos(e, a);
    vec2 tail = emberPos(e, max(a - e.shutter, 0.0));

    float T = e.temp * (1.0 - e.cool * pow(x, 0.8));
    float fl = vnoise(vec2(uTime * e.flickHz, e.phase * 131.0));
    float flick = mix(1.0 - e.flick, 1.0 + 0.4 * e.flick, fl * fl * (3.0 - 2.0 * fl));
    float I = e.bright * smoothstep(0.0, e.fadeIn, a) * (1.0 - smoothstep(0.5, 1.0, x)) * flick;
    I *= pBoundsFade(head, 26.0 * uScale);
    if (I < 0.004) return false;

    float rc = e.size * (1.0 - 0.35 * x);
    float rcEff = max(rc, 0.75);
    float coreI = I * (rc * rc) / (rcEff * rcEff);
    float rh = rcEff * 6.0 + 2.5 * uScale;

    vec2 dv = head - tail;
    float L = length(dv);
    vec2 ax = L > 0.01 ? dv / L : vec2(1.0, 0.0);
    vec2 ay = vec2(-ax.y, ax.x);
    // a moving light smears its energy along the streak: dim long streaks (partially, keep sparks punchy)
    float smear = pow((2.0 * rcEff) / (2.0 * rcEff + L), 0.45);
    coreI *= smear;
    float haloI = I * mix(1.0, smear, 0.7);

    float hl = 0.5 * L;
    local = corner * vec2(hl + rh, rh);
    pos = 0.5 * (head + tail) + ax * local.x + ay * local.y;
    A = vec4(hl, rcEff, rh, e.tailK);
#if DRIP_FIRE == 3
    gFireHue = (e.p0.x - uBox.x) / max(uBox.z, 1.0) * 0.55 + (e.p0.y - uBox.y) / max(uBox.w, 1.0) * 0.25 + uTime * 0.12 + uSeed + 0.15 * e.phase;
#endif
    B = vec4(blackbody(min(T + 0.14, 1.0)) * coreI * 1.3, 0.0);
    C = vec4(blackbody(T - 0.04) * haloI * 0.3, 0.0);
    return true;
}

// fluid/effects/dryice.c — Dry Ice: cold, heavy fog that pours off the cursor, sinks, curls and banks along the
// bottom of the screen, lit from inside by the deck's colors. See fluid/EFFECTS.md for the slot interface and
// fluid/effects/dryice.toml for the user-facing names.
//
// How it works (all GL ES 3.0, one translation unit with cursor-fluid.c):
//   1. velocity pass (sim grid, RG16F): self-advection, gravity that scales with density (heavier than air),
//      a density-gradient "pressure" that spreads the fog sideways (this is what banks it along the floor), curl
//      noise from a tileable noise texture (the rolling wisps), the pour at the cursor (billows outward and carries
//      some of the pointer's motion), drag, and a floor at the bottom edge.
//   2. density pass (sim grid, RG16F): semi-Lagrangian advection, decay (thin fog thins faster, so edges erode into
//      wisps and the bank clears in a few seconds), the source along the pointer's segment (a still cursor keeps a
//      gentle, puffy spill that tapers off).
//   3. shade pass (sim grid, RGBA16F): a fake light march toward a light above-left (transmittance = self-shadow),
//      a wide blur of the density (inner glow / scattering) and the lit-edge slope (rims), the trick drip's Smoke
//      plumes use, but on the simulated density.
//   4. reduce pass (1/8 of the sim grid, RGBA8): occupancy, read back asynchronously through a PBO + fence. It drives
//      the damage rectangles, where the display pass draws, and when the effect has settled (0 frames after that).
//   5. display pass (full resolution, only inside the occupied rectangles): bicubic upsampling of the shade field,
//      flow-advected detail noise at the edges (two phases, crossfaded), and the color: deck rainbow bands drifting
//      through the body like stage lights through haze, an aurora with vertical curtain shimmer, the deck palette,
//      or plain white dry ice. Dense cores are darker and more saturated, thin edges bright, pastel and translucent.

#define DI_NOISE 256
#define DI_GRID 8  // sim cells per occupancy cell
#define DI_GMAX (512 / DI_GRID + 2)

enum {
    DI_AMOUNT, DI_WEIGHT, DI_LINGER, DI_REACH, DI_DENSITY, DI_CURL, DI_GLOW, DI_COLOR, DI_DRIFT, DI_STRENGTH,
    DI_SPILL, DI_RAINBOW, DI_PALETTE, DI_NPARAMS
};
enum { DI_MODE_RAINBOW, DI_MODE_AURORA, DI_MODE_PALETTE, DI_MODE_WHITE };

static const struct fx_param dryice_params[] = {
    {"amount", FX_NUM, 0.6f, 0.1f, 1.0f, NULL},      // how much fog comes off the cursor
    {"weight", FX_NUM, 0.2f, 0.0f, 1.0f, NULL},      // how heavy the fog is (0 floats, 1 sinks)
    {"linger", FX_NUM, 3.5f, 1.0f, 8.0f, NULL},      // seconds the fog hangs around
    {"reach", FX_NUM, 0.6f, 0.0f, 1.0f, NULL},       // how far it radiates out from the cursor
    {"density", FX_NUM, 0.7f, 0.2f, 1.0f, NULL},     // how opaque the fog body is
    {"curl", FX_NUM, 0.55f, 0.0f, 1.0f, NULL},       // turbulence: rolling, curling wisps
    {"glow", FX_NUM, 0.5f, 0.0f, 1.0f, NULL},        // the light inside the fog
    {"color", FX_CHOICE, 0, 0, 0, "rainbow|aurora|palette|white"},
    {"drift", FX_NUM, 0.35f, 0.0f, 1.0f, NULL},      // how fast the colors drift through the fog
    {"strength", FX_NUM, 0.8f, 0.0f, 1.0f, NULL},    // color strength: how strongly the colored light tints the fog
    {"spill", FX_NUM, 0.35f, 0.0f, 1.0f, NULL},      // the breathing halo around a still cursor
    {"rainbow", FX_COLORS, 0, 0, 0, NULL},           // the deck's rainbow (fluid/lib/mouse.py fills it)
    {"accents", FX_COLORS, 0, 0, 0, NULL},           // the deck's accent colors (accent, accent2, fg, ...)
};

// ------------------------------------------------------------------------------------------------ shaders
#define DI_FRAG "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\n" \
                "in vec2 vUv; in vec2 vL; in vec2 vR; in vec2 vT; in vec2 vB;\nout vec4 fragColor;\n"

// Shared: the pour source (a capsule along the pointer's segment, sim cells) and curl noise.
#define DI_COMMON                                                                                           \
    "uniform vec2 uCells;      // sim grid size\n"                                                          \
    "uniform vec2 uSegA, uSegB; // pointer segment, sim cells (GL orientation)\n"                           \
    "uniform float uSrcR;       // source radius, cells\n"                                                  \
    "uniform float uQ;          // emanation strength, cells^2/s\n"                                       \
    "vec2 srcVec(vec2 c) {      // from the nearest point of the pointer's segment to c\n"                  \
    "    vec2 ab = uSegB - uSegA; float l = dot(ab, ab);\n"                                                 \
    "    float h = l > 1e-4 ? clamp(dot(c - uSegA, ab) / l, 0.0, 1.0) : 0.0;\n"                             \
    "    return c - uSegA - ab * h;\n"                                                                      \
    "}\n"                                                                                                   \
    "float srcDist(vec2 c) { return length(srcVec(c)); }\n"                                                 \
    /* a 2D source flow (speed ~ 1/r, divergence-free outside the core): the fog radiates outward and slows */ \
    /* as it goes; a little stronger sideways and lifted slightly at birth */                                \
    "vec2 srcFlow(vec2 c) {\n"                                                                              \
    "    vec2 q = srcVec(c); float r2 = dot(q, q), rc2 = uSrcR * uSrcR;\n"                                  \
    "    vec2 v = uQ * q / (r2 + rc2);\n"                                                                   \
    "    v.x *= 1.3;\n"                                                                                     \
    "    v.y += 0.45 * uQ * uSrcR / (r2 + rc2) * exp(-r2 / (rc2 * 6.0));\n"                                \
    "    return v;\n"                                                                                       \
    "}\n"

static const char *di_vel_src = DI_FRAG DI_COMMON
    "uniform sampler2D uVel, uDen, uNoise;\n"
    "uniform vec2 texelSize;\n"
    "uniform float dt, uTime, uG, uDrag, uP, uTurb, uSrc, uCurlScale;\n"
    "uniform vec2 uCurVel;     // pointer velocity, cells/s\n"
    "float psi(vec2 p) {\n"
    "    return textureLod(uNoise, p, 4.0).r + 0.45 * textureLod(uNoise, p * 2.13 + vec2(0.37, 0.71), 3.5).r;   // no grid-scale stirring\n"
    "}\n"
    "vec2 curlN(vec2 p) {\n"
    "    const float e = 6.0 / 256.0;\n"
    "    float a = psi(p + vec2(0.0, e)), b = psi(p - vec2(0.0, e));\n"
    "    float c = psi(p + vec2(e, 0.0)), d = psi(p - vec2(e, 0.0));\n"
    "    return vec2(a - b, -(c - d)) / (2.0 * e);\n"
    "}\n"
    "void main() {\n"
    "    vec2 cell = vUv * uCells;\n"
    "    vec2 v = texture(uVel, vUv - dt * texture(uVel, vUv).xy * texelSize).xy;\n"
    "    float d = texture(uDen, vUv).r;\n"
    "    float dl = texture(uDen, vL).r, dr = texture(uDen, vR).r;\n"
    // weight: the fog is a little heavier than the air (the user's 'weight'; light by default, so it drifts down
    // slowly as it thins; the pressure solve makes the air make way)
    "    v.y -= uG * (d / (d + 0.25)) * dt;\n"
    // spreading along the floor: the bank's own weight pushes it outward (the user's 'spread')
    "    float nearFloor = 1.0 - smoothstep(0.0, 0.3, cell.y / uCells.y);\n"
    "    v.x -= uP * nearFloor * 0.5 * (dr - dl) * dt;\n"
    // small-scale curl noise seeds the rolls and wisps at the edges
    "    float edge = 1.0 - smoothstep(0.04, 0.8, d);\n"
    "    vec2 np = cell / uCurlScale + vec2(0.013 * uTime, -0.021 * uTime);\n"
    "    v += uTurb * curlN(np) * (0.3 + edge) * smoothstep(0.0, 0.03, d + dl + dr) * dt;\n"
    // birth: a gentle outward push (the rotational part survives the projection and makes the cloud billow) plus
    // part of the pointer's motion
    "    float sd = srcDist(cell);\n"
    "    float s = uSrc * exp(-sd * sd / (uSrcR * uSrcR * 2.2));\n"
    "    vec2 ab = uSegB - uSegA; float l = dot(ab, ab);\n"
    "    vec2 out_ = cell - (uSegA + ab * (l > 1e-4 ? clamp(dot(cell - uSegA, ab) / l, 0.0, 1.0) : 0.0));\n"
    "    vec2 radial = sd > 1e-3 ? out_ / sd : vec2(0.0);\n"
    "    vec2 birth = uCurVel * 0.3 + radial * uSrcR * 1.5 * vec2(1.3, 1.0);\n"
    "    v = mix(v, birth, clamp(s * 0.35, 0.0, 0.5));\n"
    "    v *= exp(-uDrag * dt);\n"
    "    fragColor = vec4(v, 0.0, 1.0);\n"
    "}\n";

static const char *di_den_src = DI_FRAG DI_COMMON
    "uniform sampler2D uVel, uDen, uNoise;\n"
    "uniform vec2 texelSize;\n"
    "uniform float dt, uTime, uRate, uFloor, uSrc, uPour, uDiff;\n"
    "void main() {\n"
    "    vec2 cell = vUv * uCells;\n"
    "    vec2 v = texture(uVel, vUv).xy + srcFlow(cell);\n"
    "    vec2 at = vUv - dt * v * texelSize;\n"
    // r = density, g = density x age (so the age travels with the fog and survives mixing)
    "    vec2 dg = texture(uDen, at).rg;\n"
    // a little diffusion: the wake widens on both sides of the path and the edges feather
    "    vec2 nb = 0.25 * (texture(uDen, at + vec2(1.5, 0.0) * texelSize).rg + texture(uDen, at - vec2(1.5, 0.0) * texelSize).rg\n"
    "                    + texture(uDen, at + vec2(0.0, 1.5) * texelSize).rg + texture(uDen, at - vec2(0.0, 1.5) * texelSize).rg);\n"
    "    dg = mix(dg, nb, clamp(uDiff * dt, 0.0, 0.5));\n"
    "    float d = dg.r, age = dg.g / max(d, 1e-4);\n"
    "    float nearFloor = 1.0 - smoothstep(0.0, 0.12, cell.y / uCells.y);\n"
    "    d *= exp(-uRate * mix(1.0, 0.6, nearFloor) * dt);\n"
    "    d = max(d - uFloor * dt, 0.0);\n"
    // a breathing, puffy source: the rate swells and lumps slowly so the halo never looks like a stamp
    "    float sd = srcDist(cell);\n"
    "    float puff = 0.6 + 0.8 * textureLod(uNoise, cell / 160.0 + vec2(uTime * 0.05, uTime * 0.03), 3.0).r;\n"
    "    float ring = 0.25 + 0.75 * smoothstep(0.15 * uSrcR, 0.9 * uSrcR, sd);   // a pocket at the hotspot\n"
    "    float add = uSrc * uPour * puff * ring * (0.85 + 0.15 * sin(uTime * 1.7)) * exp(-sd * sd / (uSrcR * uSrcR)) * dt;\n"
    "    age = (age * d + 0.0 * add) / max(d + add, 1e-4) + dt;\n"
    "    d += add;\n"
    "    float side = smoothstep(0.0, 3.0, cell.x) * smoothstep(0.0, 3.0, uCells.x - cell.x) * smoothstep(0.0, 3.0, uCells.y - cell.y);\n"
    "    d = min(d * side, 4.0);\n"
    "    fragColor = vec4(d, d * min(age, 30.0), 0.0, 1.0);\n"
    "}\n";

static const char *di_shade_src = DI_FRAG
    "uniform sampler2D uDen;\n"
    "uniform vec2 texelSize;\n"
    "uniform float uK;\n"
    "float D(vec2 o) { return texture(uDen, vUv + o * texelSize).r; }\n"
    "void main() {\n"
    "    float d = D(vec2(0.0));\n"
    "    const vec2 L = vec2(-0.62, 0.78);   // toward the light: above-left\n"
    "    float acc = 0.5 * d;\n"
    "    for (int i = 1; i <= 8; i++) acc += D(L * (1.6 * float(i))) * (1.0 - 0.07 * float(i));\n"
    "    float T = exp(-uK * acc);\n"
    "    float g = d;\n"
    "    for (int i = 0; i < 6; i++) { float a = float(i) * 1.047198; g += D(vec2(cos(a), sin(a)) * 4.5) + D(vec2(cos(a + 0.52), sin(a + 0.52)) * 9.5); }\n"
    "    g /= 13.0;\n"
    "    float soft = 0.4 * d + 0.15 * (D(vec2(1.2, 0.0)) + D(vec2(-1.2, 0.0)) + D(vec2(0.0, 1.2)) + D(vec2(0.0, -1.2)));\n"
    "    vec2 dg = texture(uDen, vUv).rg;\n"
    "    fragColor = vec4(soft, T, g, dg.g / max(dg.r, 1e-4));\n"
    "}\n";

static const char *di_reduce_src =
    "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\nout vec4 fragColor;\n"
    "uniform sampler2D uShade;\n"
    "uniform vec2 uCells;\n"
    "void main() {\n"
    "    ivec2 base = ivec2(gl_FragCoord.xy) * " STR1(DI_GRID) ";\n"
    "    ivec2 lim = ivec2(uCells) - 1;\n"
    "    float m = 0.0, g = 0.0;\n"
    "    for (int y = 0; y < " STR1(DI_GRID) "; y += 2)\n"
    "        for (int x = 0; x < " STR1(DI_GRID) "; x += 2) {\n"
    "            vec4 s = texelFetch(uShade, min(base + ivec2(x, y), lim), 0);\n"
    "            m = max(m, s.r); g = max(g, s.b);\n"
    "        }\n"
    "    fragColor = vec4(m > 0.004 || g > 0.006 ? 1.0 : 0.0, clamp(m, 0.0, 1.0), clamp(g * 4.0, 0.0, 1.0), 1.0);\n"
    "}\n";

static const char *di_display_src =
    "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\nout vec4 fragColor;\n"
    DI_COMMON
    "uniform sampler2D uShade, uVel, uNoise;\n"
    "uniform vec2 uBuf;\n"
    "uniform float uTime, uScale, uThick, uGlow, uSat, uDrift, uDetail, uHue0;\n"
    "uniform int uMode, uPalN;\n"
    "uniform vec3 uPal[8];\n"
    // B-spline bicubic from 4 bilinear taps: smooth, no diamond artifacts at 6x magnification
    "vec4 bicubic(sampler2D t, vec2 uv, vec2 sz) {\n"
    "    vec2 p = uv * sz - 0.5; vec2 f = fract(p); p -= f;\n"
    "    vec2 f2 = f * f, f3 = f2 * f;\n"
    "    vec2 w0 = (1.0 - 3.0 * f + 3.0 * f2 - f3) / 6.0, w1 = (4.0 - 6.0 * f2 + 3.0 * f3) / 6.0;\n"
    "    vec2 w2 = (1.0 + 3.0 * f + 3.0 * f2 - 3.0 * f3) / 6.0, w3 = f3 / 6.0;\n"
    "    vec2 g0 = w0 + w1, g1 = w2 + w3;\n"
    "    vec2 h0 = (w1 / g0 - 1.0 + p + 0.5) / sz, h1 = (w3 / g1 + 1.0 + p + 0.5) / sz;\n"
    "    return g0.y * (g0.x * texture(t, h0) + g1.x * texture(t, vec2(h1.x, h0.y)))\n"
    "         + g1.y * (g0.x * texture(t, vec2(h0.x, h1.y)) + g1.x * texture(t, h1));\n"
    "}\n"
    "vec3 pal(float x) {\n"
    "    float f = fract(x) * float(uPalN); int i = int(f); float u = f - float(i);\n"
    "    return mix(uPal[i % uPalN], uPal[(i + 1) % uPalN], u);\n"
    "}\n"
    "vec3 ramp(float x) {   // 0..1 across the palette, no wrap\n"
    "    float f = clamp(x, 0.0, 0.999) * float(uPalN - 1); int i = int(f);\n"
    "    return mix(uPal[i], uPal[min(i + 1, uPalN - 1)], f - float(i));\n"
    "}\n"
    "float N(vec2 p, float lod) { return textureLod(uNoise, p, lod).r; }\n"
    "void main() {\n"
    "    vec2 uv = gl_FragCoord.xy / uBuf;\n"
    "    vec4 s = bicubic(uShade, uv, uCells);\n"
    "    float d = max(s.r, 0.0);\n"
    "    vec2 lp = gl_FragCoord.xy / uScale;                 // logical px\n"
    "    vec2 cell = uv * uCells;\n"
    // radiating detail: near the cursor, streamers in polar coordinates around it (seamless: the noise tile
    // repeats, the angle spans whole tiles) that slide outward at the local emanation speed; further out, plain
    // noise carried by the simulated flow. Two crossfaded phases keep both moving without stretching.
    "    float per = 1.8, ph0 = fract(uTime / per), ph1 = fract(uTime / per + 0.5), wph = abs(2.0 * ph0 - 1.0);\n"
    "    vec2 rel = cell - uSegB;\n"
    "    float r = length(rel);\n"
    "    float th = atan(rel.y, rel.x) / 6.2832;\n"
    "    float vr = length(srcFlow(cell));                    // outward speed, cells/s\n"
    "    vec2 pq = vec2(th * 5.0, r / 70.0);\n"
    "    float ar = vr / 70.0 * per;\n"
    "    vec2 vel = texture(uVel, uv).xy / 160.0 * per;\n"
    "    vec2 fq = cell / 160.0;\n"
    "    float f0 = N(fq - vel * ph0 + vec2(0.31, 0.17), 1.5) * 0.65 + N(fq * 2.3 - 2.3 * vel * ph0, 1.5) * 0.35;\n"
    "    float f1 = N(fq - vel * ph1 + vec2(0.73, 0.59), 1.5) * 0.65 + N(fq * 2.3 - 2.3 * vel * ph1 + 0.5, 1.5) * 0.35;\n"
    "    float fn = mix(f0, f1, wph);\n"
    // streamers where the emanation is lively, starting outside the pocket (skipped elsewhere: most of the screen)
    "    float sw = 0.5 * smoothstep(1.0, 6.0, vr) * smoothstep(2.2 * uSrcR, 4.5 * uSrcR, r);\n"
    "    float n = fn;\n"
    "    if (sw > 0.003) {\n"
    "        float s0 = N(pq - vec2(0.0, ar * ph0) + vec2(0.13, 0.41), 1.0) * 0.7 + N(pq * vec2(2.0, 1.7) - vec2(0.0, 1.7 * ar * ph0), 1.0) * 0.3;\n"
    "        float s1 = N(pq - vec2(0.0, ar * ph1) + vec2(0.57, 0.83), 1.0) * 0.7 + N(pq * vec2(2.0, 1.7) - vec2(0.0, 1.7 * ar * ph1) + 0.5, 1.0) * 0.3;\n"
    "        n = mix(fn, mix(s0, s1, wph), sw);\n"
    "    }\n"
    "    n = mix(0.5, n, uDetail);\n"
    // density -> opacity: wisps modulate density smoothly (no thresholds, so thin fog fades out, it never
    // speckles); peak opacity ~58% so the wallpaper always shows through
    "    float dd = d * (0.82 + 0.36 * n);   // soft variation in thickness, no holes\n"
    "    float a = (1.0 - exp(-uThick * 2.0 * dd * dd / (dd + 0.3))) * 0.62;\n"
    // a quiet pocket at the hotspot: the arrow never sits in the thickest part
    "    float hot = length((cell - uSegB) * vec2(1.0, 1.0));\n"
    "    a *= mix(0.4, 1.0, smoothstep(0.0, 3.2 * uSrcR, hot));   // a gentle thinning around the arrow\n"
    "    float glowA = 1.0 - exp(-s.b * 3.0);\n"
    "    if (a < 0.002 && glowA * uGlow < 0.004) { fragColor = vec4(0.0); return; }\n"
    // the light: a ring of deck-colored stage lights around the cursor (every halo shows the whole rainbow,
    // turning slowly), a gentle spatial drift on top; smooth everywhere (no side tests, no sign flips)
    "    float t = uTime * (0.02 + 0.16 * uDrift);\n"
    "    float warp = 0.22 * sin(lp.x * 0.0019 + 1.7 * sin(lp.y * 0.0023 + t * 0.6) + t * 0.4)\n"
    "               + 0.18 * sin(lp.y * 0.0031 - 1.3 * sin(lp.x * 0.0014 - t * 0.5));\n"
    "    vec2 fromC = cell - uSegB;\n"
    "    float ang = atan(fromC.y, fromC.x * 0.8) / 6.2832;   // whole turns only: the hue wraps seamlessly\n"
    "    vec3 C; float shimmer = 1.0, emissive = 0.0;\n"
    "    if (uMode == 1) {\n"
    // aurora: soft vertical-leaning curtains of green, teal and violet that drift sideways; a little emissive so
    // it brightens the aurora behind it instead of dulling it
    "        float hy = lp.y / max(uBuf.y / uScale, 1.0);\n"
    "        float band = 0.5 + 0.5 * sin(lp.x * 0.0115 + lp.y * 0.0026 + 3.0 * warp + t * 3.0);\n"
    "        float h = 0.02 + 0.8 * band + 0.15 * hy;\n"
    "        C = ramp(h);\n"
    "        float sx = lp.x * 0.0065 + 3.0 * warp + 0.35 * sin(lp.x * 0.0021 + uTime * 0.13);\n"
    "        float streak = N(vec2(sx, uTime * 0.018), 1.2) * 0.7 + N(vec2(sx * 1.9 + 0.3, uTime * 0.03), 1.2) * 0.3;\n"
    "        shimmer = 0.92 + 0.16 * smoothstep(0.28, 0.78, streak);\n"
    "        emissive = 0.15;\n"
    "    } else if (uMode == 3) {\n"
    "        C = vec3(0.86, 0.93, 1.0);\n"
    "    } else {\n"
    "        float swirl = 0.35 * warp + 0.28 * (fn - 0.5) + length(fromC) * 0.004 * sin(t * 1.3 + 1.0);\n"
    "        float h = uHue0 + t + ang + swirl + (lp.x * 0.75 + lp.y * 0.25) * 0.0019 + 0.16 * clamp(s.a, 0.0, 6.0);   // older fog (further back along a wake) takes the next colors\n"
    "        C = pal(h);\n"
    "    }\n"
    "    vec3 Cs = C * (1.0 / max(max(C.r, max(C.g, C.b)), 0.3));\n"
    "    Cs = mix(vec3(dot(Cs, vec3(0.2126, 0.7152, 0.0722))), Cs, 0.7 + 0.3 * uSat);\n"
    "    float core = smoothstep(0.08, 1.2, dd);\n"
    // the body is milky cool white lit by the colored light: strongly tinted, most of all in the thin parts
    "    const vec3 white = vec3(0.93, 0.955, 1.0);\n"
    "    float tint = uSat * mix(1.0, 0.72, core);\n"
    "    vec3 body = mix(white, Cs, tint);\n"
    "    body *= 0.97 / max(max(body.r, max(body.g, body.b)), 0.2);   // warm hues stay luminous (amber glows, never khaki)\n"
    // self-shadow: a cool gray-blue on the side away from the light, only where the fog is dense; mixed in (never
    // multiplied into the hue, which is what turned it brown)
    "    float T = clamp(s.g, 0.0, 1.0);\n"
    "    float shade = (1.0 - T) * smoothstep(0.2, 1.2, dd) * 0.35;\n"
    "    float bl = dot(body, vec3(0.2126, 0.7152, 0.0722));\n"
    "    body = mix(body, vec3(0.62, 0.69, 0.82) * max(bl, 0.75), shade * (1.0 - 2.5 * emissive));\n"
    // multiple scattering: dense parts brighter and milkier
    "    body *= (0.95 + 0.15 * core + 0.2 * uGlow * glowA) * shimmer;\n"
    // inner glow: colored light scattered through the cloud and a little past its edge
    "    vec3 emit = Cs * shimmer * uGlow * glowA * (0.5 - 0.5 * emissive);\n"
    "    vec3 rgb = body * a * (1.0 + emissive) + emit * (0.5 + 0.5 * a);\n"
    "    if (uMode != 1) rgb += Cs * a * 0.22 * uSat;   // the colored light glows a little through the haze\n"
    "    float A = a * (1.0 - 1.4 * emissive);\n"
    "    A = max(A, uGlow * glowA * 0.06);\n"
    "    fragColor = vec4(min(rgb, vec3(mix(1.0, 0.72, emissive / 0.15 * step(0.01, emissive)))), A);   // aurora never clips to white\n"
    "}\n";

static const char *di_up_src =
    "#version 300 es\nprecision highp float;\nprecision highp sampler2D;\nout vec4 fragColor;\n"
    "uniform sampler2D uHalf;\n"
    "uniform vec2 uMap;   // output px -> texture uv of the rendered region\n"
    "void main() { fragColor = texture(uHalf, gl_FragCoord.xy * uMap); }\n";

// ------------------------------------------------------------------------------------------------ state
struct dryice {
    int simW, simH, gw, gh;
    float cell;               // buffer px per sim cell
    bool lowres;
    struct dfbo vel, den;
    struct dfbo prs;
    struct fbo shade, red, curl, div;
    GLuint noise;
    GLuint p_vel, p_den, p_shade, p_red, p_disp, p_up;
    GLuint half_tex, half_fb;              // the display pass renders at half resolution (the fog is soft)
    int hw, hh;
    GLuint pbo[2];
    GLsync fence[2];
    long pbo_frame[2];
    int pbo_next;
    unsigned char occ[DI_GMAX * DI_GMAX];  // latest read occupancy, gw x gh, GL rows (bottom-up)
    long occ_frame;                        // the sim frame that occupancy describes (-1: none yet)
    long frame, last_src_frame;
    double spill_since;                    // pointer still: when the spill began
    float prev[FX_MAX_RECTS * 4];          // rects reported last frame (buffer px, top-left)
    int nprev;
    bool prev_full;
    float rects[FX_MAX_RECTS * 4];         // where to draw this frame
    int nrects;
    float segA[2], segB[2], curvel[2], src;  // this frame's source (cells, GL orientation)
    float srcR, Q, hue0;
    double t0;
};

static float smoothstep_f(float a, float b, float x) {
    float t = fminf(fmaxf((x - a) / (b - a), 0.0f), 1.0f);
    return t * t * (3 - 2 * t);
}

static GLuint di_noise_texture(void) {
    // Tileable value-noise fbm (4 octaves) in 0..1, mipmapped, repeat: the curl field and the edge detail.
    // Always the same picture: made once, kept for the daemon's life.
    static GLuint kept;
    if (kept) return kept;
    const int n = DI_NOISE;
    float *f = calloc((size_t)n * n, sizeof *f);
    unsigned char *px = malloc((size_t)n * n);
    unsigned seed = 0x9e3779b9u;
    static float lat[128 * 128];
    float amp = 0.5f, sum = 0;
    for (int o = 0, per = 8; o < 5; o++, per *= 2, amp *= 0.5f) {
        for (int i = 0; i < per * per; i++) {
            seed = seed * 1664525u + 1013904223u;
            lat[i] = (seed >> 8) / 16777216.0f;
        }
        for (int y = 0; y < n; y++)
            for (int x = 0; x < n; x++) {
                float fx = (float)x * per / n, fy = (float)y * per / n;
                int ix = (int)fx, iy = (int)fy;
                float ux = fx - ix, uy = fy - iy;
                ux = ux * ux * ux * (ux * (ux * 6 - 15) + 10);
                uy = uy * uy * uy * (uy * (uy * 6 - 15) + 10);
                int x1 = (ix + 1) % per, y1 = (iy + 1) % per;
                float a = lat[iy * per + ix], b = lat[iy * per + x1], c = lat[y1 * per + ix], d = lat[y1 * per + x1];
                f[y * n + x] += amp * ((a + (b - a) * ux) * (1 - uy) + (c + (d - c) * ux) * uy);
            }
        sum += amp;
    }
    float lo = 1e9f, hi = -1e9f;
    for (int i = 0; i < n * n; i++) { lo = fminf(lo, f[i]); hi = fmaxf(hi, f[i]); }
    for (int i = 0; i < n * n; i++) px[i] = (unsigned char)lroundf(255.0f * (f[i] - lo) / fmaxf(hi - lo, 1e-6f));
    (void)sum;
    GLuint t;
    glGenTextures(1, &t);
    glBindTexture(GL_TEXTURE_2D, t);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, n, n, 0, GL_RED, GL_UNSIGNED_BYTE, px);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
    free(f);
    free(px);
    return kept = t;
}

static void *dryice_create(const struct fx_input *in) {
    struct dryice *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    // Simulation grid: ~6 buffer px per cell at 1080p full-send (192 rows), 128 rows when chill or covered.
    s->lowres = in->chill || in->covered;
    s->simH = s->lowres ? 128 : 192;
    s->cell = (float)in->bh / s->simH;
    s->simW = (int)lroundf(in->bw / s->cell);
    if (s->simW > 512) { s->simW = 512; s->cell = (float)in->bw / 512; s->simH = (int)lroundf(in->bh / s->cell); }
    if (s->simW < 8) s->simW = 8;
    if (s->simH < 8) s->simH = 8;
    s->gw = (s->simW + DI_GRID - 1) / DI_GRID;
    s->gh = (s->simH + DI_GRID - 1) / DI_GRID;
    if (s->gw > DI_GMAX || s->gh > DI_GMAX) { free(s); return NULL; }

    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    s->vel = make_dfbo(s->simW, s->simH, GL_RG16F, GL_RG, GL_LINEAR);
    s->den = make_dfbo(s->simW, s->simH, GL_RG16F, GL_RG, GL_LINEAR);
    s->shade = make_fbo(s->simW, s->simH, GL_RGBA16F, GL_RGBA, GL_LINEAR);
    s->curl = make_fbo(s->simW, s->simH, GL_R16F, GL_RED, GL_NEAREST);
    // four neighboring cells per texel: the pressure solve writes a quarter of the pixels
    s->prs = make_dfbo((s->simW + 3) / 4, s->simH, GL_RGBA16F, GL_RGBA, GL_NEAREST);
    s->div = make_fbo((s->simW + 3) / 4, s->simH, GL_RGBA16F, GL_RGBA, GL_NEAREST);
    // occupancy: RGBA8 (make_fbo allocates half floats, so this one is built by hand)
    struct fbo r = {.w = s->gw, .h = s->gh};
    glGenTextures(1, &r.tex);
    glBindTexture(GL_TEXTURE_2D, r.tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, s->gw, s->gh, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &r.fb);
    glBindFramebuffer(GL_FRAMEBUFFER, r.fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, r.tex, 0);
    s->red = r;
    s->noise = di_noise_texture();
    s->p_vel = fx_program(vertex_src, di_vel_src);
    s->p_den = fx_program(vertex_src, di_den_src);
    s->p_shade = fx_program(vertex_src, di_shade_src);
    s->p_red = fx_program(vertex_src, di_reduce_src);
    s->p_disp = fx_program(vertex_src, di_display_src);
    s->p_up = fx_program(vertex_src, di_up_src);
    s->hw = (in->bw + 1) / 2;
    s->hh = (in->bh + 1) / 2;
    glGenTextures(1, &s->half_tex);
    glBindTexture(GL_TEXTURE_2D, s->half_tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, s->hw, s->hh, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &s->half_fb);
    glBindFramebuffer(GL_FRAMEBUFFER, s->half_fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, s->half_tex, 0);
    glGenBuffers(2, s->pbo);
    for (int i = 0; i < 2; i++) {
        glBindBuffer(GL_PIXEL_PACK_BUFFER, s->pbo[i]);
        glBufferData(GL_PIXEL_PACK_BUFFER, (GLsizeiptr)s->gw * s->gh * 4, NULL, GL_STREAM_READ);
        s->pbo_frame[i] = -1;
    }
    glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    s->occ_frame = -1;
    s->last_src_frame = -1;
    s->spill_since = -1;
    s->t0 = in->t;
    s->hue0 = frand();  // the deck colors start somewhere different each time (fixed by fxbook --seed)
    return s;
}

static void dryice_destroy(void *st) {
    struct dryice *s = st;
    free_dfbo(&s->vel);
    free_dfbo(&s->den);
    free_fbo(&s->shade);
    free_dfbo(&s->prs);
    free_fbo(&s->curl);
    free_fbo(&s->div);
    if (s->red.fb) glDeleteFramebuffers(1, &s->red.fb);
    if (s->red.tex) glDeleteTextures(1, &s->red.tex);
    glDeleteFramebuffers(1, &s->half_fb);
    glDeleteTextures(1, &s->half_tex);
    for (int i = 0; i < 2; i++)
        if (s->fence[i]) glDeleteSync(s->fence[i]);
    glDeleteBuffers(2, s->pbo);
    free(s);
}

static void di_pass(GLuint prog, struct fbo *target, int w, int h) {
    glUseProgram(prog);
    glUniform2f(glGetUniformLocation(prog, "texelSize"), 1.0f / w, 1.0f / h);
    glBindFramebuffer(GL_FRAMEBUFFER, target->fb);
    glViewport(0, 0, target->w, target->h);
    glBindVertexArray(quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

// Make the velocity incompressible (cursor-fluid's own programs: vorticity confinement, divergence, Jacobi pressure
// packed four cells to a texel, gradient subtraction). Walls on every edge: the floor turns falling fog sideways.
static void di_project(struct dryice *s, float dt, float curl, int iters) {
    float tx = 1.0f / s->simW, ty = 1.0f / s->simH;
    glViewport(0, 0, s->simW, s->simH);
    glBindVertexArray(quad_vao);
    use(P_CURL);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uVelocity"), attach(s->vel.read.tex, 0));
    blit(s->curl.fb);
    use(P_VORTICITY);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("uVelocity"), attach(s->vel.read.tex, 0));
    glUniform1i(U("uCurl"), attach(s->curl.tex, 1));
    glUniform1f(U("curl"), 2.0f + 10.0f * curl);
    glUniform1f(U("dt"), dt);
    blit(s->vel.write.fb);
    swap(&s->vel);
    glViewport(0, 0, s->div.w, s->simH);
    use(P_DIVERGENCE4);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("simW"), s->simW);
    glUniform1i(U("uVelocity"), attach(s->vel.read.tex, 0));
    blit(s->div.fb);
    use(P_PRESSURE4);
    glUniform2f(U("texelSize"), 1.0f / s->div.w, ty);
    glUniform1i(U("simW"), s->simW);
    glUniform1i(U("uDivergence"), attach(s->div.tex, 0));
    GLint up = U("uPressure"), us = U("scale");
    for (int i = 0; i < iters; i++) {
        glUniform1i(up, attach(s->prs.read.tex, 1));
        glUniform1f(us, i == 0 ? 0.8f : 1.0f);
        blit(s->prs.write.fb);
        swap(&s->prs);
    }
    glViewport(0, 0, s->simW, s->simH);
    use(P_GRADIENT4);
    glUniform2f(U("texelSize"), tx, ty);
    glUniform1i(U("simW"), s->simW);
    glUniform1i(U("simH"), s->simH);
    glUniform1i(U("uPressure"), attach(s->prs.read.tex, 0));
    glUniform1i(U("uVelocity"), attach(s->vel.read.tex, 1));
    blit(s->vel.write.fb);
    swap(&s->vel);
}

static void di_src_uniforms(struct dryice *s, GLuint p) {
    glUniform2f(glGetUniformLocation(p, "uCells"), (float)s->simW, (float)s->simH);
    glUniform2f(glGetUniformLocation(p, "uSegA"), s->segA[0], s->segA[1]);
    glUniform2f(glGetUniformLocation(p, "uSegB"), s->segB[0], s->segB[1]);
    glUniform1f(glGetUniformLocation(p, "uSrcR"), s->srcR);
    glUniform1f(glGetUniformLocation(p, "uQ"), s->Q);
}

// Pick up the newest finished occupancy readback (never waits).
static void di_poll(struct dryice *s) {
    for (int k = 0; k < 2; k++) {
        int i = (s->pbo_next + k) % 2;  // oldest first
        if (!s->fence[i]) continue;
        GLenum st = glClientWaitSync(s->fence[i], 0, 0);
        if (st != GL_ALREADY_SIGNALED && st != GL_CONDITION_SATISFIED) continue;
        glDeleteSync(s->fence[i]);
        s->fence[i] = 0;
        glBindBuffer(GL_PIXEL_PACK_BUFFER, s->pbo[i]);
        const unsigned char *m = glMapBufferRange(GL_PIXEL_PACK_BUFFER, 0, (GLsizeiptr)s->gw * s->gh * 4, GL_MAP_READ_BIT);
        if (m) {
            if (s->pbo_frame[i] > s->occ_frame) {
                for (int j = 0; j < s->gw * s->gh; j++) s->occ[j] = m[4 * j] > 127;
                s->occ_frame = s->pbo_frame[i];
            }
            glUnmapBuffer(GL_PIXEL_PACK_BUFFER);
        }
        glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
    }
}

static void di_add_rect(struct fx_result *r, float x, float y, float w, float h) {
    if (r->full) return;
    if (r->nrects >= FX_MAX_RECTS) { r->full = true; return; }
    int *d = &r->rects[4 * r->nrects++];
    d[0] = (int)floorf(x); d[1] = (int)floorf(y); d[2] = (int)ceilf(w); d[3] = (int)ceilf(h);
}

static void dryice_update(void *st, const struct fx_input *in, struct fx_result *r) {
    struct dryice *s = st;
    const float *p = in->p;
    float dt = (float)fmin(fmax(in->dt, 0.0), 0.05);
    float sc = in->scale > 0 ? in->scale : 1.0f;
    float linger = p[DI_LINGER] * (in->chill ? 0.6f : 1.0f);

    // ---- the source this frame
    float gx0 = in->x0 / s->cell, gy0 = (in->bh - in->y0) / s->cell;
    float gx1 = in->x1 / s->cell, gy1 = (in->bh - in->y1) / s->cell;
    // the fog radiates from around the arrow's body, just below and right of the hotspot
    float ox = 5.0f * sc / s->cell, oy = -7.0f * sc / s->cell;
    s->segA[0] = gx0 + ox; s->segA[1] = gy0 + oy;
    s->segB[0] = gx1 + ox; s->segB[1] = gy1 + oy;
    float seglen = hypotf((in->x1 - in->x0) / sc, (in->y1 - in->y0) / sc);  // logical px this frame
    s->curvel[0] = s->curvel[1] = 0;
    if (in->moved && in->dt > 0) {
        float k = 1.0f / (float)fmax(in->dt, 1.0 / 240);
        s->curvel[0] = (gx1 - gx0) * k;
        s->curvel[1] = (gy1 - gy0) * k;
        float m = hypotf(s->curvel[0], s->curvel[1]), cap = 120.0f;
        if (m > cap) { s->curvel[0] *= cap / m; s->curvel[1] *= cap / m; }
    }
    // the halo of a still pointer: it keeps breathing, then tapers off before the slot's idle limit
    float spill_end = fmaxf(in->idle_seconds - 1.5f, 2.0f);
    float spill = 0;  // 0..1
    if (in->has_pos) {
        float still = (float)in->still;
        spill = p[DI_SPILL] * (1.0f - smoothstep_f(spill_end - 2.0f, spill_end, still));
    }
    // moving: deposit per distance so a fast flick leaves an even wake, capped so it never floods
    float move = in->moved ? fminf(seglen / 8.0f, 3.0f) : 0.0f;
    s->src = in->has_pos ? (1.6f * spill + move * 0.9f + (in->moved ? 0.5f : 0.0f)) : 0.0f;
    if (s->src > 0.001f) s->last_src_frame = s->frame;

    // ---- simulate
    GLint prev_fb = 0, vp[4];
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glGetIntegerv(GL_VIEWPORT, vp);
    glDisable(GL_BLEND);
    glDisable(GL_SCISSOR_TEST);
    float srcR = 22.0f * sc / s->cell;  // 22 logical px
    if (srcR < 1.2f) srcR = 1.2f;
    float cellLog = s->cell / sc;      // logical px per cell
    s->srcR = srcR;
    // emanation strength: ~25..85 logical px/s at the edge of the source core, slowing as 1/r further out
    s->Q = 2.0f * srcR * (60.0f + 180.0f * p[DI_REACH]) / cellLog * sqrtf(fminf(s->src / 0.5f, 1.0f));
    if (dt > 0) {
        // velocity
        GLuint pv = s->p_vel;
        glUseProgram(pv);
        di_src_uniforms(s, pv);
        glUniform1i(glGetUniformLocation(pv, "uVel"), attach(s->vel.read.tex, 0));
        glUniform1i(glGetUniformLocation(pv, "uDen"), attach(s->den.read.tex, 1));
        glUniform1i(glGetUniformLocation(pv, "uNoise"), attach(s->noise, 2));
        glUniform1f(glGetUniformLocation(pv, "dt"), dt);
        glUniform1f(glGetUniformLocation(pv, "uTime"), (float)(in->t - s->t0));
        float drag = 0.9f;
        glUniform1f(glGetUniformLocation(pv, "uG"), 200.0f * p[DI_WEIGHT] / cellLog * 3.0f);
        glUniform1f(glGetUniformLocation(pv, "uDrag"), drag);
        glUniform1f(glGetUniformLocation(pv, "uP"), (60.0f + 700.0f * p[DI_REACH]) / cellLog * 3.0f);
        glUniform1f(glGetUniformLocation(pv, "uTurb"), (1.0f + 14.0f * p[DI_CURL]) / cellLog * 2.5f);
        glUniform1f(glGetUniformLocation(pv, "uCurlScale"), 110.0f / cellLog * 4.0f);
        glUniform1f(glGetUniformLocation(pv, "uSrc"), fminf(s->src, 1.0f));
        glUniform1f(glGetUniformLocation(pv, "uSrcR"), srcR);
        glUniform2f(glGetUniformLocation(pv, "uCurVel"), s->curvel[0], s->curvel[1]);
        di_pass(pv, &s->vel.write, s->simW, s->simH);
        swap(&s->vel);
        di_project(s, dt, p[DI_CURL], (in->chill || in->covered) ? 5 : 9);  // follows Send / coverage live
        // density
        GLuint pd = s->p_den;
        glUseProgram(pd);
        di_src_uniforms(s, pd);
        glUniform1i(glGetUniformLocation(pd, "uVel"), attach(s->vel.read.tex, 0));
        glUniform1i(glGetUniformLocation(pd, "uDen"), attach(s->den.read.tex, 1));
        glUniform1i(glGetUniformLocation(pd, "uNoise"), attach(s->noise, 2));
        glUniform1f(glGetUniformLocation(pd, "dt"), dt);
        glUniform1f(glGetUniformLocation(pd, "uTime"), (float)(in->t - s->t0));
        glUniform1f(glGetUniformLocation(pd, "uRate"), 2.4f / linger);
        glUniform1f(glGetUniformLocation(pd, "uFloor"), 0.012f / linger);
        glUniform1f(glGetUniformLocation(pd, "uSrc"), s->src);
        glUniform1f(glGetUniformLocation(pd, "uDiff"), 1.6f);
        glUniform1f(glGetUniformLocation(pd, "uPour"), 12.0f * p[DI_AMOUNT] * (in->chill ? 0.8f : 1.0f) * (cellLog / 3.75f));
        di_pass(pd, &s->den.write, s->simW, s->simH);
        swap(&s->den);
    }
    // shade (light march + glow + rim slope)
    GLuint ps = s->p_shade;
    glUseProgram(ps);
    glUniform1i(glGetUniformLocation(ps, "uDen"), attach(s->den.read.tex, 0));
    glUniform1f(glGetUniformLocation(ps, "uK"), 0.2f + 0.3f * p[DI_DENSITY]);
    di_pass(ps, &s->shade, s->simW, s->simH);
    // occupancy + async readback
    GLuint pr = s->p_red;
    glUseProgram(pr);
    glUniform1i(glGetUniformLocation(pr, "uShade"), attach(s->shade.tex, 0));
    glUniform2f(glGetUniformLocation(pr, "uCells"), (float)s->simW, (float)s->simH);
    di_pass(pr, &s->red, s->gw, s->gh);
    di_poll(s);
    int slot = s->pbo_next;
    if (s->fence[slot]) {  // still in flight: let it finish next time, use the other one
        slot = (slot + 1) % 2;
    }
    if (!s->fence[slot]) {
        glBindBuffer(GL_PIXEL_PACK_BUFFER, s->pbo[slot]);
        glReadPixels(0, 0, s->gw, s->gh, GL_RGBA, GL_UNSIGNED_BYTE, 0);
        glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
        s->fence[slot] = glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
        s->pbo_frame[slot] = s->frame;
        s->pbo_next = (slot + 1) % 2;
    }
    glActiveTexture(GL_TEXTURE0);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    glViewport(vp[0], vp[1], vp[2], vp[3]);

    // ---- where the fog is (occupancy from a frame or two ago, dilated by one cell, plus the source)
    unsigned char occ[DI_GMAX * DI_GMAX];
    memset(occ, 0, sizeof occ);
    bool any = false;
    if (s->occ_frame >= 0)
        for (int y = 0; y < s->gh; y++)
            for (int x = 0; x < s->gw; x++) {
                if (!s->occ[y * s->gw + x]) continue;
                any = true;
                for (int dy = -1; dy <= 1; dy++)
                    for (int dx = -1; dx <= 1; dx++) {
                        int xx = x + dx, yy = y + dy;
                        if (xx >= 0 && yy >= 0 && xx < s->gw && yy < s->gh) occ[yy * s->gw + xx] = 1;
                    }
            }
    if (s->src > 0.001f || s->frame - s->last_src_frame < 6) {
        float pad = srcR * 3 + 4;
        float minx = fminf(s->segA[0], s->segB[0]) - pad, maxx = fmaxf(s->segA[0], s->segB[0]) + pad;
        float miny = fminf(s->segA[1], s->segB[1]) - pad - 10, maxy = fmaxf(s->segA[1], s->segB[1]) + pad;
        for (int y = (int)fmaxf(0, floorf(miny / DI_GRID)); y <= (int)fminf(s->gh - 1, floorf(maxy / DI_GRID)); y++)
            for (int x = (int)fmaxf(0, floorf(minx / DI_GRID)); x <= (int)fminf(s->gw - 1, floorf(maxx / DI_GRID)); x++) {
                occ[y * s->gw + x] = 1;
                any = true;
            }
    }
    // settled: nothing visible in a readback taken after the last pour, and nothing pouring now
    bool pouring = s->src > 0.001f;
    if (!pouring && s->occ_frame > s->last_src_frame + 1 && !any) {
        r->settled = true;
        s->frame++;
        return;
    }
    // rectangles: runs per occupancy row (GL rows -> top-left buffer px), merged downward when they line up
    float gpx = DI_GRID * s->cell;
    s->nrects = 0;
    bool overflow = false;
    for (int y = s->gh - 1; y >= 0 && !overflow; y--) {
        for (int x = 0; x < s->gw;) {
            if (!occ[y * s->gw + x]) { x++; continue; }
            int x0 = x;
            while (x < s->gw && occ[y * s->gw + x]) x++;
            float rx = x0 * gpx, rw = (x - x0) * gpx;
            float ry = in->bh - (y + 1) * gpx, rh = gpx;
            // merge with a rect directly above that has the same horizontal extent and ends where this begins
            bool merged = false;
            for (int i = 0; i < s->nrects; i++) {
                float *q = &s->rects[4 * i];
                if (q[0] == rx && q[2] == rw && fabsf(q[1] + q[3] - ry) < 0.5f) { q[3] += rh; merged = true; break; }
            }
            if (merged) continue;
            if (s->nrects >= FX_MAX_RECTS) { overflow = true; break; }
            float *q = &s->rects[4 * s->nrects++];
            q[0] = rx; q[1] = ry; q[2] = rw; q[3] = rh;
        }
    }
    if (overflow) {
        s->nrects = 1;
        s->rects[0] = 0; s->rects[1] = 0; s->rects[2] = in->bw; s->rects[3] = in->bh;
    }
    // damage = this frame's rects + last frame's (what was drawn there must be cleared)
    r->full = overflow || s->prev_full;
    r->nrects = 0;
    for (int i = 0; i < s->nprev && !r->full; i++)
        di_add_rect(r, s->prev[4 * i], s->prev[4 * i + 1], s->prev[4 * i + 2], s->prev[4 * i + 3]);
    for (int i = 0; i < s->nrects && !r->full; i++)
        di_add_rect(r, s->rects[4 * i], s->rects[4 * i + 1], s->rects[4 * i + 2], s->rects[4 * i + 3]);
    memcpy(s->prev, s->rects, sizeof(float) * 4 * s->nrects);
    s->nprev = s->nrects;
    s->prev_full = overflow;
    // pacing: full rate while the pointer moves or right after; the still spill and the settling bank are slow
    // and soft, so they run at a lower rate (chill lower still)
    bool lively = in->moved || in->still < 0.6;
    r->fps = lively ? (in->chill ? 30 : 0) : (in->chill ? 20 : 30);
    s->frame++;
}

static void dryice_draw(void *st, const struct fx_input *in) {
    struct dryice *s = st;
    const float *p = in->p;
    GLuint pd = s->p_disp;
    glUseProgram(pd);
    glUniform1i(glGetUniformLocation(pd, "uShade"), attach(s->shade.tex, 0));
    glUniform1i(glGetUniformLocation(pd, "uVel"), attach(s->vel.read.tex, 1));
    glUniform1i(glGetUniformLocation(pd, "uNoise"), attach(s->noise, 2));
    glActiveTexture(GL_TEXTURE0);
    // display resolution: half (full-send), quarter when chill or seen only through window blur; re-chosen every
    // frame, so a Send level change applies at once
    int div = (in->chill || in->covered) ? 4 : 2;
    int rw = (in->bw + div - 1) / div, rh = (in->bh + div - 1) / div;
    if (rw > s->hw) rw = s->hw;
    if (rh > s->hh) rh = s->hh;
    glUniform2f(glGetUniformLocation(pd, "uBuf"), (float)rw, (float)rh);
    glUniform2f(glGetUniformLocation(pd, "uCells"), (float)s->simW, (float)s->simH);
    glUniform1f(glGetUniformLocation(pd, "uTime"), (float)(in->t - s->t0));
    glUniform1f(glGetUniformLocation(pd, "uScale"), (in->scale > 0 ? in->scale : 1.0f) * (float)rw / (float)in->bw);
    glUniform1f(glGetUniformLocation(pd, "uThick"), p[DI_DENSITY]);
    glUniform1f(glGetUniformLocation(pd, "uGlow"), p[DI_GLOW]);
    glUniform1f(glGetUniformLocation(pd, "uSat"), p[DI_STRENGTH]);
    glUniform1f(glGetUniformLocation(pd, "uDrift"), p[DI_DRIFT]);
    glUniform1f(glGetUniformLocation(pd, "uHue0"), s->hue0);
    di_src_uniforms(s, pd);
    glUniform1f(glGetUniformLocation(pd, "uDetail"), in->covered ? 0.5f : 1.0f);
    int mode = (int)p[DI_COLOR];
    glUniform1i(glGetUniformLocation(pd, "uMode"), mode);
    // palettes: the deck's (from mouse.py), else built-in fallbacks (Golden Era's rainbow; the aurora)
    static const unsigned golden[] = {0xff4545, 0xff922b, 0xffdf44, 0x45da72, 0x38d9de, 0x5185ff, 0xb669ff};
    static const unsigned aurora[] = {0x3dff9a, 0x2de2c4, 0x7fe0ff, 0x6f7dff, 0x9a6bff};  // low -> high
    float pal[8][3];
    int n = 0;
    const struct fx_colors *c = NULL;
    if (mode == DI_MODE_RAINBOW) c = &in->c[0];
    else if (mode == DI_MODE_PALETTE) c = in->c[1].n > 0 ? &in->c[1] : &in->c[0];
    if (c && c->n > 0) {
        for (; n < c->n && n < 8; n++) memcpy(pal[n], c->rgb[n], sizeof pal[n]);
    } else if (mode == DI_MODE_AURORA) {
        for (; n < 5; n++) fx_hex(aurora[n], pal[n]);
    } else {
        for (; n < 7; n++) fx_hex(golden[n], pal[n]);
    }
    if (n == 1) { memcpy(pal[1], pal[0], sizeof pal[0]); n = 2; }
    glUniform3fv(glGetUniformLocation(pd, "uPal"), 8, &pal[0][0]);
    glUniform1i(glGetUniformLocation(pd, "uPalN"), n);
    // 1. the fog at half resolution, only inside the occupied rectangles (+1 px for the upsampling filter)
    GLint out_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &out_fb);
    glBindFramebuffer(GL_FRAMEBUFFER, s->half_fb);
    glViewport(0, 0, rw, rh);
    glDisable(GL_BLEND);
    glEnable(GL_SCISSOR_TEST);
    glBindVertexArray(quad_vao);
    for (int i = 0; i < s->nrects; i++) {
        float *q = &s->rects[4 * i];
        float kx = (float)rw / in->bw, ky = (float)rh / in->bh;
        int x0 = (int)floorf(q[0] * kx) - 1, y0 = (int)floorf((in->bh - q[1] - q[3]) * ky) - 1;
        int x1 = (int)ceilf((q[0] + q[2]) * kx) + 1, y1 = (int)ceilf((in->bh - q[1]) * ky) + 1;
        glScissor(x0, y0, x1 - x0, y1 - y0);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    }
    // 2. upsample into the output (premultiplied, bilinear)
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)out_fb);
    glViewport(0, 0, in->bw, in->bh);
    GLuint pu = s->p_up;
    glUseProgram(pu);
    glUniform1i(glGetUniformLocation(pu, "uHalf"), attach(s->half_tex, 0));
    glUniform2f(glGetUniformLocation(pu, "uBuf"), (float)in->bw, (float)in->bh);
    glUniform2f(glGetUniformLocation(pu, "uMap"), (float)rw / ((float)s->hw * in->bw), (float)rh / ((float)s->hh * in->bh));
    glEnable(GL_SCISSOR_TEST);
    for (int i = 0; i < s->nrects; i++) {
        float *q = &s->rects[4 * i];
        int x0 = (int)floorf(q[0]), x1 = (int)ceilf(q[0] + q[2]);              // whole pixels, rounded outward:
        int y0 = (int)floorf(in->bh - q[1] - q[3]), y1 = (int)ceilf(in->bh - q[1]);  // no gap between stacked rects
        glScissor(x0, y0, x1 - x0, y1 - y0);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    }
    glDisable(GL_SCISSOR_TEST);
}

static const struct fx_effect fx_dryice = {
    .name = "dryice", .title = "Dry Ice", .tail_grace = 9.0f,
    .params = dryice_params, .nparams = DI_NPARAMS,
    .create = dryice_create, .update = dryice_update, .draw = dryice_draw, .destroy = dryice_destroy,
};

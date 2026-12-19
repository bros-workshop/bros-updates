// fluid/effects/adhd.c — ADHD, the Vaporwave deck's mouse effect (HyprBro). Read fluid/EFFECTS.md first.
//
// A sliced sunset sits behind the pointer like a presenter's highlight. Moving stretches it along the path:
// the sun's four slices become level slabs (they never tilt, like the wallpaper's own sun), the solid top half
// smears along behind them with a chrome glint sliding over it, and the screen in the gaps between the slabs
// slips sideways in rows. On a stop the far end slides home first, the sun settles and rises; just before the
// surface goes idle it sets under its own horizon line. Design history: fluid/shots/sunset-cruise-sketches/
// (phase 5 is the spec this follows; README "Spec of the top pick").
//
// Three styles: `ribbon` (default) — each slice is a level staircase of overlapping, slightly tapered steps, a new
// step every step_size x R of path (more steps with distance, never wider gaps); `slices` — the four slices as
// four long level slabs, each reaching its neighbor, joined by thin risers of light into one staircase;
// `freeway` — four rails of smoked glass, with neon vanishing lines and passing pools of light.
//
// Drawing (all in buffer px; R = sun radius):
//   1. FIELD (half res, R8, MAX blend): one continuous, tapered half-disc sweep per segment of the cap.
//      Read the silhouette here. Resolve its sunset gradient in screen space to avoid seams on vertical pulls.
//   2. GLOW (quarter res): every body (slabs, smear, disc) drawn once more, mipmapped: the soft dark edge
//      and the glow behind the effect are lookups into this, so overlapping slabs never add up.
//   3. The frame: halo + shadow + horizon flash (one quad), the gap tint, ripple, glow, bodies and rim reflection.
// draw_front(): the rim (or the full sun) while the pointer is over a window. draw_distort(): the row shift in
// the gaps between slabs (the bodies are written back to "no offset" so they are never shredded).

// ------------------------------------------------------------------------------------------------ parameters
enum {
    AD_STYLE, AD_SUN_SIZE, AD_STRETCH, AD_LAG, AD_STEP_SIZE, AD_SLAB_HEIGHT, AD_GHOST,
    AD_CAP, AD_TAPER, AD_GLINT,
    AD_SHIFT, AD_SHIFT_WINDOWS, AD_HALO, AD_GLOW, AD_SINK,
    AD_FOLD_BACK, AD_RISE, AD_SUNSET, AD_FRONT,
    AD_PALETTE, AD_COLORS, AD_RIM, AD_SPREAD, AD_RIPPLES, AD_GLIMMER, AD_MOTION,
    AD_NPARAMS
};
static const struct fx_param adhd_params[] = {
    {"style", FX_CHOICE, 0, 0, 0, "ribbon|slices|freeway"},       // ribbon: level staircases of steps; slices: four long linked slabs
    {"sun_size", FX_NUM, 170, 60, 400, NULL},            // the resting sun's diameter, logical px
    {"stretch", FX_NUM, 4, 0, 10, NULL},                 // the longest the sun stretches, in sun widths
    {"lag", FX_NUM, 0.34f, 0.05f, 1, NULL},              // seconds of your path the stretched sun covers (with speed)
    {"step_size", FX_NUM, 0.55f, 0.2f, 2, NULL},         // ribbon: path between steps, in sun radii
    {"slab_height", FX_NUM, 1, 0.5f, 2, NULL},           // the slabs' height, x the default
    {"ghost", FX_NUM, 0.6f, 0, 1, NULL},                 // slices: the thin lines of light joining the slabs into one staircase
    {"cap", FX_CHOICE, 0, 0, 0, "glint|scanlines|plain|skyline"},  // the solid top half: chrome glint + bright rim, fine scanlines, or plain
    {"taper", FX_NUM, 0.15f, 0, 0.6f, NULL},             // how much the stretched top half narrows toward its end (0 = full height)
    {"glint", FX_NUM, 0.8f, 0, 1, NULL},                 // the glint's strength (cap = glint)
    {"shift", FX_NUM, 6.5f, 0, 20, NULL},                // how far the screen slips in the gaps between slabs, logical px (0 = off)
    {"shift_windows", FX_NUM, 0, 0, 1, NULL},            // how much of that slip also bends windows and the bar (0 = desktop only)
    {"halo", FX_NUM, 0.3f, 0, 1, NULL},                  // the warm light around the resting sun
    {"glow", FX_NUM, 0.32f, 0, 1, NULL},                 // the glow off the sun and slabs
    {"sink", FX_NUM, 0.4f, 0, 1, NULL},                  // how far the sun sinks while you move fast, in sun radii
    {"fold_back", FX_NUM, 0.3f, 0.05f, 1.5f, NULL},      // seconds each slab takes to slide home after you stop
    {"rise", FX_NUM, 0.6f, 0.1f, 3, NULL},               // seconds the sun takes to rise back afterwards
    {"sunset", FX_NUM, 1, 0, 3, NULL},                   // seconds the sun takes to set before the effect goes idle (0 = it just goes)
    {"front", FX_NUM, 0.42f, 0, 1, NULL},                // the sun in front of a window while the pointer is over one (0 = never)
    {"palette", FX_CHOICE, 0, 0, 0, "deck|rainbow|midnight|lagoon"},     // deck: the Vaporwave sun (10 colors: sun + wake); rainbow: the ridden deck's rainbow
    {"colors", FX_COLORS, 0, 0, 0, NULL},                // resolved by fluid/lib/mouse.py from [palettes]: 10 = sun + wake ramps, fewer = spread
    {"rim", FX_NUM, 0.7f, 0, 1, NULL},                  // light-catching edges of the cut glass
    {"spread", FX_NUM, 0.35f, 0, 1, NULL},              // how far the bars open at speed
    {"ripples", FX_CHOICE, 0, 0, 0, "landings|clicks|both|off"},
    {"glimmer", FX_NUM, 0, 0, 5, NULL},                 // seconds of moving starlight before the frame stills
    {"motion", FX_CHOICE, 0, 0, 0, "full|steady"},      // steady: follow without animation, fade out at idle
};
_Static_assert(sizeof adhd_params / sizeof adhd_params[0] == AD_NPARAMS, "adhd params");

// slice layout in sun units (v = y offset / R): the solid top half, then four slices
static const float ad_bands[5][2] = {{-1.0f, -0.14f}, {0.0f, 0.27f}, {0.37f, 0.57f}, {0.67f, 0.82f}, {0.91f, 1.0f}};
static const float ad_slab_th[5] = {0, 0.30f, 0.25f, 0.20f, 0.15f};   // slab heights, x R
static const unsigned ad_sun_hex[5] = {0xffec8c, 0xffbc60, 0xff8a76, 0xff58b0, 0xb44ef0};
static const unsigned ad_wake_hex[5] = {0xffec8c, 0xffaa5a, 0xff60aa, 0xc454ec, 0x7846dc};

// ------------------------------------------------------------------------------------------------ shaders
static const char ad_common_src[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "precision highp int;\n"
    "uniform vec2 uFb;\n"
    "uniform vec3 uSun[5];\n"
    "uniform vec3 uWake[5];\n"
    "uniform float uR;\n"            // sun radius (buffer px), resting size
    "uniform vec3 uSunC;\n"          // current sun center x, y and radius
    "uniform float uHorizon;\n"      // the sun is clipped below this y
    "uniform int uMode;\n"           // 0 body, 1 front, 2 tint, 3 distort, 4 neutral (no offset)
    "uniform float uCapFx;\n"        // 0 glint, 1 scanlines, 2 plain, 3 skyline
    "uniform float uGlintX;\n"       // glint band center x at the sun's center row (buffer px)
    "uniform float uGlintA;\n"
    "uniform float uScale;\n"
    "uniform float uEdge;\n"
    "uniform float uRoad;\n"
    "uniform float uLean;\n"
    "uniform vec2 uPointer;\n"
    "uniform float uShiftPx;\n"
    "uniform float uDepth;\n"
    "float sunEdge(vec2 p) {\n"
    "    vec2 q = p - uSunC.xy;\n"
    "    if (q.y > 0.0) q.y /= uDepth;\n"
    "    return length(q) - uSunC.z;\n"
    "}\n"
    "vec2 pxToClip(vec2 px) { return vec2(px.x / uFb.x * 2.0 - 1.0, 1.0 - px.y / uFb.y * 2.0); }\n"
    "vec3 ramp5(vec3 c[5], float t) {\n"
    "    t = clamp(t, 0.0, 1.0) * 4.0; int i = min(int(floor(t)), 3); float f = t - float(i);\n"
    "    return mix(c[i], c[i + 1], f);\n"
    "}\n"
    "vec3 sunCol(float v) { return ramp5(uSun, (v + 1.0) * 0.5); }\n"
    "vec3 wakeCol(float u) { return ramp5(uWake, u); }\n"
    // A second horizon inside the solid cap. The nearer ridge moves more than the far skyline.
    "float tent(float x, float center, float width) { return max(0.0, 1.0 - abs(x - center) / width); }\n"
    "vec3 skyline(vec3 c, vec2 q) {\n"
    "    float aa = 0.8 / uSunC.z;\n"
    "    float x = q.x + 0.10 * uLean;\n"
    "    float i = floor(x * 6.0 + 0.1);\n"
    "    float cell = abs(fract(x * 6.0 + 0.1) - 0.5) / 6.0;\n"
    "    float roof = -0.24 - 0.19 * fract(i * (i * 0.175 + 0.43) + 0.32);\n"
    "    float tower = max(-q.y + roof, cell - 0.062);\n"
    "    float spire = max(-q.y + roof - 0.063, cell - 0.024);\n"
    "    float city = 1.0 - smoothstep(-aa, aa, min(tower, spire));\n"
    "    float y = (q.y - roof) * 17.0;\n"
    "    float win = 1.0 - smoothstep(0.006, 0.012 + aa, max(abs(cell - 0.027), abs(fract(y) - 0.5) / 17.0));\n"
    "    vec3 dusk = mix(uWake[3], vec3(0.13, 0.035, 0.28), 0.74);\n"
    "    vec3 lamp = mix(uSun[0], uWake[4], fract(i * 0.63 + floor(y) * 0.473));\n"
    "    c = mix(c, dusk + win * 0.49 * lamp * smoothstep(0.0, 0.4, y), 0.91 * city);\n"
    "    x += 0.17 * uLean;\n"
    "    float a = max(tent(x, -0.67, 0.43) * 0.29, tent(x, -0.83, 0.48) * 0.23);\n"
    "    float b = max(tent(x, -0.34, 0.22) * 0.17, tent(x, 0.70, 0.55) * 0.25);\n"
    "    float ridge = q.y + 0.19 + max(a, b);\n"
    "    float edge = 1.0 - smoothstep(aa, 2.5 * aa, abs(ridge));\n"
    "    c = mix(c, dusk * 0.46, smoothstep(-aa, aa, ridge));\n"
    "    return mix(c, mix(uSun[1], vec3(1.0), 0.28), 0.82 * edge);\n"
    "}\n"
    "vec3 capFx(vec3 c, vec2 p) {\n"
    "    vec2 q = (p - uSunC.xy) / uSunC.z;\n"
    "    if (uCapFx > 2.5) {\n"
    "        float space = smoothstep(0.13, 0.38, length(p - uPointer) / uSunC.z);\n"
    "        c = mix(c, skyline(c, q), space * (1.0 - smoothstep(0.88, 1.09, length(q))));\n"
    "    }\n"
    "    if (uGlintA > 0.0) {\n"
    "        float x = ((p.x - uGlintX) + 0.55 * (p.y - uSunC.y)) / uR;\n"
    "        x = mod(x + 1.2, 2.4) - 1.2;\n"
    "        float sheen = 0.40 * exp(-x * x * 16.0) + 0.44 * exp(-x * x * 240.0);\n"
    "        sheen += 0.30 * exp(-pow(abs(x - 0.18) * 30.0, 2.0));\n"
    "        c = mix(c, vec3(1.0, 0.99, 0.95), sheen * uGlintA);\n"
    "    } else if (uCapFx > 0.5 && uCapFx < 1.5) {\n"
    "        c *= 0.935 + 0.065 * cos((p.y - uSunC.y) * 6.2831853 / max(4.0, 5.0 * uScale));\n"
    "    }\n"
    "    return c;\n"
    "}\n"
    "vec3 road(vec3 c, vec2 p, float row) {\n"
    "    // Project a single grid into every bar and the disc. A shared vanishing point makes the\n"
    "    // perspective continuous where two pieces touch, including on a reversal.\n"
    "    vec2 q = (p - uSunC.xy) / uSunC.z;\n"
    "    float depth = 0.26 + 0.58 * abs(q.y) + 0.12 * abs(q.x);\n"
    "    float f = q.x / depth + uLean * 0.4;\n"
    "    float rail = 1.0 - smoothstep(0.02, 0.31, abs(abs(row) - 0.70));\n"
    "    float rung = 1.0 - smoothstep(0.012, 0.052, abs(fract(f + 0.5) - 0.5));\n"
    "    vec3 dark = c * vec3(0.34, 0.17, 0.47) + 0.025 * vec3(0.1, 0.4, 1.0);\n"
    "    vec3 glass = mix(dark, c, 0.32 * rung + 0.25 * exp(-dot(q, q)));\n"
    "    return mix(glass, mix(c, vec3(1.0), 0.35), rail);\n"
    "}\n"
    "vec4 neutral() { return vec4(128.0 / 255.0, 128.0 / 255.0, 0.0, 1.0); }\n";

// a quad over a rectangle (uniform), for the halo/shadow pass, the glow pass, the smear and the disc
static const char ad_rect_vs[] =
    "uniform vec4 uRect;\n"
    "out vec2 vP;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
    "    vP = mix(uRect.xy, uRect.zw, c);\n"
    "    gl_Position = vec4(pxToClip(vP), 0.0, 1.0);\n"
    "}\n";

// 1. Sweep one half-disc along each segment. Clip the valid part of the segment at
// the flat bottom of the cap, then find the nearest point on the tapered sweep.
static const char ad_stamp_vs[] =
    "layout(location = 1) in vec4 aS;\n"
    "layout(location = 2) in vec4 aE;\n"
    "out vec2 vP;\n"
    "flat out vec4 vS, vE;\n"
    "void main() {\n"
    "    vS = aS; vE = aE;\n"
    "    vec2 lo = min(aS.xy - aS.z, aE.xy - aE.z);\n"
    "    vec2 hi = max(aS.xy + vec2(1.0, -0.14) * aS.z, aE.xy + vec2(1.0, -0.14) * aE.z);\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
    "    vP = mix(lo - vec2(3.0), hi + vec2(3.0), c);\n"
    "    gl_Position = vec4(pxToClip(vP), 0.0, 1.0);\n"
    "}\n";
static const char ad_stamp_fs[] =
    "in vec2 vP;\n"
    "flat in vec4 vS, vE;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    vec4 d = vE - vS;\n"
    "    vec2 q = vP - vS.xy;\n"
    "    float start = -q.y - 0.14 * vS.z, change = d.y - 0.14 * d.z;\n"
    "    float h = start + max(change, 0.0);\n"
    "    float lo = 0.0, hi = 1.0;\n"
    "    if (change > 0.001) lo = clamp(-start / change, 0.0, 1.0);\n"
    "    if (change < -0.001) hi = clamp(-start / change, 0.0, 1.0);\n"
    "    float u = clamp((dot(q, d.xy) + vS.z * d.z) / max(0.001, dot(d.xy, d.xy) - d.z * d.z), lo, hi);\n"
    "    vec4 stamp = vS + u * d;\n"
    "    float outside = length(vP - stamp.xy) - stamp.z;\n"
    "    float dEdge = max(outside, -h);\n"
    "    float cov = clamp(0.5 - dEdge / max(2.0, fwidth(dEdge)), 0.0, 1.0);\n"
    "    o = vec4(cov, 0.0, 0.0, 1.0);\n"
    "}\n";

// 2. slabs: level rounded bars (instanced). aR = x0 y0 x1 y1; aCn/aCf = near/far color + alpha; aT = taper,
// near end (0 left, 1 right), gap margin, overlap share
static const char ad_bar_vs[] =
    "layout(location = 1) in vec4 aR;\n"
    "layout(location = 2) in vec4 aCn;\n"
    "layout(location = 3) in vec4 aCf;\n"
    "layout(location = 4) in vec4 aT;\n"
    "uniform float uMargin;\n"
    "out vec2 vP; flat out vec4 vR, vCn, vCf, vT;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
    "    vR = aR; vCn = aCn; vCf = aCf; vT = aT;\n"
    "    float m = (uMode == 2 || uMode == 3) ? max(uMargin, aT.z) : uMargin;\n"
    "    vP = mix(aR.xy - vec2(m), aR.zw + vec2(m), c);\n"
    "    gl_Position = vec4(pxToClip(vP), 0.0, 1.0);\n"
    "}\n";
static const char ad_bar_fs[] =
    "uniform float uAmp;\n"          // distort: offset at full mask, logical px (signed per row below)
    "uniform float uBlue;\n"
    "uniform float uRowH;\n"
    "uniform float uTint;\n"
    "uniform vec4 uReach;\n"         // pointer x, y, reach radius, soft edge (buffer px)
    "in vec2 vP; flat in vec4 vR, vCn, vCf, vT;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    float w = max(vR.z - vR.x, 1.0), cy = 0.5 * (vR.y + vR.w), hh0 = 0.5 * (vR.w - vR.y);\n"
    "    float ux = clamp((vP.x - vR.x) / w, 0.0, 1.0);\n"
    "    float uf = vT.y < 0.5 ? ux : 1.0 - ux;\n"                      // 0 at the near end, 1 at the far end
    "    float hh = hh0 * (1.0 - vT.x * uf);\n"                          // tapered toward the far end: shingles
    "    float cx = 0.5 * (vR.x + vR.z), hw = 0.5 * w, rr = min(hh, hw);\n"
    "    vec2 q = abs(vP - vec2(cx, cy)) - vec2(hw - rr, hh - rr);\n"
    "    if (uMode == 4) q.x -= uShiftPx;\n"
    "    float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - rr;\n"
    "    float ex = clamp(sunEdge(vP) + 1.0, 0.0, 1.0);\n"   // never inside the disc
    "    float cov = clamp(0.5 - d, 0.0, 1.0) * ex;\n"
    "    if (uMode == 0) {\n"
    "        vec4 c = mix(vCn, vCf, uf);\n"
    "        float ink = max(0.9, 1.25 * uScale);\n"
    "        float bevel = 1.0 - smoothstep(0.0, ink, -d);\n"
    "        float row = (vP.y - cy) / max(hh, 1.0);\n"
    "        float light = 1.0 - smoothstep(0.0, ink, abs(d + ink * 1.45));\n"
    "        float top = clamp(-row, 0.0, 1.0);\n"
    "        if (uRoad > 0.5 && vT.z > 0.0) {\n"
    "            c.rgb = road(c.rgb, vP, row);\n"
    "        } else {\n"
    "            c.rgb *= 1.0 - 0.16 * uEdge * clamp(row, 0.0, 1.0);\n"
    "        }\n"
    "        c.rgb = mix(c.rgb, vec3(1.0, 0.97, 0.95), uEdge * light * (0.06 + 0.48 * top));\n"
    "        c.rgb = mix(c.rgb, vec3(0.065, 0.02, 0.14), uEdge * bevel * (0.30 + 0.70 * smoothstep(0.0, 1.0, abs(row))));\n"
    "        float a = c.a * cov;\n"
    "        if (a < 0.002) discard;\n"
    "        o = vec4(c.rgb * a, a);\n"
    "    } else if (uMode == 4) {\n"
    "        if (cov < 0.02) discard;\n"
    "        o = neutral();\n"
    "    } else {\n"                                                      // the gap around the slab: tint / distort
    "        float g = vT.z;\n"
    "        float end = hw - abs(vP.x - cx);\n"
    "        float m = smoothstep(0.0, 2.0, d) * (1.0 - smoothstep(0.55 * g, g, d)) * ex * smoothstep(uShiftPx, uShiftPx + g, end);\n"
    "        m *= clamp((sunEdge(vP) - 0.08 * uR) / (0.2 * uR), 0.0, 1.0);\n"
    "        float rd = length(vP - uReach.xy);\n"
    "        m *= 1.0 - smoothstep(uReach.z - uReach.w, uReach.z, rd);\n"
    "        m *= mix(vCn.a, vCf.a, uf);\n"
    "        if (m < 0.01) discard;\n"
    "        float row = floor(vP.y / uRowH);\n"
    "        if (uMode == 2) {\n"
    "            float alt = mod(row, 2.0) < 0.5 ? 1.0 : 0.45;\n"
    "            float a = uTint * m * alt * vT.w;\n"
    "            o = vec4(wakeCol(0.25 + 0.6 * uf) * a, a);\n"
    "        } else {\n"
    "            float sg = (mod(row, 2.0) < 0.5 ? -1.0 : 1.0) * (0.55 + 0.45 * abs(sin(row * 2.37)));\n"
    "            float off = clamp(sg * uAmp * m / 24.0, -1.0, 1.0);\n"
    "            if (abs(off) * 127.0 < 1.0) discard;\n"
    "            o = vec4((128.0 + off * 127.0) / 255.0, 128.0 / 255.0, uBlue * smoothstep(0.0, 0.25, m), 1.0);\n"
    "        }\n"
    "    }\n"
    "}\n";

// 3. the disc: the slices and the solid top half, clipped at its horizon line
static const char ad_disc_fs[] =
    "uniform float uBands[10];\n"
    "uniform float uAlpha;\n"
    "uniform float uFill;\n"
    "uniform float uFade;\n"
    "uniform sampler2D uField;\n"
    "uniform float uHasField;\n"
    "uniform sampler2D uCursor;\n"
    "uniform vec4 uCursorBox;\n"
    "uniform int uGuard;\n"
    "float clearPointer(vec2 p) {\n"
    "    if (uGuard == 0) return 1.0;\n"
    "    vec2 local = p - uCursorBox.xy;\n"
    "    vec2 d = abs(local - uCursorBox.zw * 0.5) - uCursorBox.zw * 0.5;\n"
    "    float box = max(d.x, d.y);\n"
    "    if (uGuard == 1) return smoothstep(0.0, max(2.0, 5.0 * uScale), box);\n"
    "    if (box > 0.0) return 1.0;\n"
    "    vec2 uv = local / uCursorBox.zw;\n"
    "    return 1.0 - smoothstep(0.05, 0.42, textureLod(uCursor, uv, 0.0).a);\n"
    "}\n"
    "in vec2 vP;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    vec2 c = uSunC.xy; float R = uSunC.z;\n"
    "    float d = sunEdge(vP), dd = d + R;\n"
    "    float cov = clamp(0.5 - d, 0.0, 1.0);\n"
    "    float rows = 0.0, edge = -uR, row = 0.0;\n"
    "    for (int i = 0; i < 5; i++) {\n"
    "        float depth = i == 0 ? R : R * uDepth;\n"
    "        float a = c.y + uBands[2*i] * depth, b = c.y + uBands[2*i+1] * depth;\n"
    "        float height = smoothstep(0.0, max(2.0, 3.0 * uScale), uHorizon - a);\n"
    "        rows += clamp(min(vP.y + 0.5, b) - max(vP.y - 0.5, a), 0.0, 1.0) * height;\n"
    "        float inset = min(vP.y - a, b - vP.y);\n"
    "        if (inset > edge) row = (2.0 * vP.y - a - b) / (b - a);\n"
    "        edge = max(edge, inset);\n"
    "    }\n"
    "    cov *= clamp(rows, 0.0, 1.0) * clamp(uHorizon - vP.y + 0.5, 0.0, 1.0);\n"
    "    if (cov < 0.002) discard;\n"
    "    if (uMode == 4) { if (cov < 0.02) discard; o = neutral(); return; }\n"
    "    float v = (vP.y - c.y) / (vP.y > c.y ? R * uDepth : R);\n"
    "    vec3 col = sunCol(v);\n"
    "    float join = 0.0;\n"
    "    if (v < -0.14 && uHasField > 0.5) {\n"
    "        vec2 q = vP + (vP - c) / max(dd, 1.0) * max(1.5, 1.85 * uScale);\n"
    "        join = smoothstep(0.01, 0.65, texture(uField, vec2(q.x / uFb.x, 1.0 - q.y / uFb.y)).r);\n"
    "    }\n"
    "    if (uRoad > 0.5 && v > -0.08) col = mix(col, road(col, vP, row), 0.68);\n"
    "    if (v < -0.14) {\n"                                              // the top half: its treatment, and the rim
    "        col = capFx(col, vP);\n"
    "        if (uCapFx < 0.5 || uCapFx > 2.5) {\n"
    "            float ny = (vP.y - c.y) / max(dd, 1.0);\n"
    "            float rim = (1.0 - smoothstep(0.0, 1.6 * uScale, -d)) * clamp(-ny * 1.4, 0.0, 1.0);\n"
    "            rim *= 1.0 - join;\n"
    "            col = mix(col, vec3(1.0, 0.98, 0.91), rim * 0.7);\n"
    "        }\n"
    "    }\n"
    "    float ink = max(0.9, min(1.6 * uScale, R * 0.037));\n"
    "    float cut = min(mix(min(-d, edge), (-0.14 - v) * R, join), uHorizon - vP.y);\n"
    "    float line = 1.0 - smoothstep(0.0, ink, cut);\n"
    "    float bevel = 1.0 - smoothstep(0.0, ink, abs(cut - 1.45 * ink));\n"
    "    col = mix(col, vec3(1.0, 0.97, 0.93), uEdge * bevel * 0.68);\n"
    "    col = mix(col, vec3(0.07, 0.018, 0.13), uEdge * line);\n"
    "    float a = cov * uFade;\n"
    "    if (uMode == 1) {\n"
    "        // Leave the center clear over text. Only the upper part of the Front slider brings\n"
    "        // the whole sun forward. Preserve the actual cursor mask at every setting.\n"
    "        float width = min(0.16 * R, max(3.0, 5.5 * uScale));\n"
    "        float edgeLight = 1.0 - smoothstep(0.4, 1.0, -d / width);\n"
    "        float rim = 1.0 - smoothstep(0.0, 0.32, abs(d / width + 0.38));\n"
    "        float free = smoothstep(0.38, 0.66, length(vP - uPointer) / R);\n"
    "        vec3 accent = mix(sunCol(v), vec3(1.0), 0.65 * rim);\n"
    "        col = mix(accent, col, uFill);\n"
    "        float light = uAlpha + 0.9 * uAlpha * (1.0 - uAlpha) * rim;\n"
    "        a *= mix(light * edgeLight * free, uAlpha, uFill) * clearPointer(vP);\n"
    "    }\n"
    "    o = vec4(col * a, a);\n"
    "}\n";

// 4. the smear of the top half, resolved from the field
static const char ad_smear_fs[] =
    "uniform float uCapLength;\n"
    "uniform sampler2D uField;\n"
    "in vec2 vP;\n"
    "out vec4 o;\n"
    "vec4 fld(vec2 p) { return texture(uField, vec2(p.x / uFb.x, 1.0 - p.y / uFb.y)); }\n"
    "void main() {\n"
    "    vec4 f = fld(vP);\n"
    "    float cov = smoothstep(0.08, 0.92, f.r);\n"
    "    if (uMode == 4) {\n"
    "        vec2 offset = vec2(uShiftPx, 0.0);\n"
    "        cov = max(cov, max(fld(vP - offset).r, fld(vP + offset).r));\n"
    "        if (cov < 0.01) discard;\n"
    "        o = neutral(); return;\n"
    "    }\n"
    "    if (cov < 0.002) discard;\n"
    "    float u = smoothstep(0.0, 1.0, (length(vP - uSunC.xy) - uSunC.z) / uCapLength);\n"
    "    float v = (vP.y - uSunC.y) / uSunC.z;\n"
    "    vec3 col = mix(sunCol(v), wakeCol(0.35 + 0.60 * u), 0.94 * u);\n"
    "    col = capFx(col, vP);\n"
    "    if (uEdge > 0.0 || uCapFx < 0.5 || uCapFx > 2.5) {\n"                            // one continuous rim
    "        float e = 1.6 * uScale, lo = 1.0;\n"
    "        lo = min(lo, smoothstep(0.08, 0.92, fld(vP + vec2(0.0, -e)).r));\n"
    "        lo = min(lo, smoothstep(0.08, 0.92, fld(vP + vec2(-e, -e) * 0.71).r));\n"
    "        lo = min(lo, smoothstep(0.08, 0.92, fld(vP + vec2(e, -e) * 0.71).r));\n"
    "        lo = min(lo, smoothstep(0.08, 0.92, fld(vP + vec2(-e, 0.0)).r));\n"
    "        lo = min(lo, smoothstep(0.08, 0.92, fld(vP + vec2(e, 0.0)).r));\n"
    "        float rim = clamp(cov - lo, 0.0, 1.0);\n"
    "        if (uCapFx < 0.5 || uCapFx > 2.5)\n"
    "            col = mix(col, vec3(1.0, 0.98, 0.91), 0.70 * rim);\n"
    "        else\n"
    "            col = mix(col, vec3(0.07, 0.018, 0.13), uEdge * rim);\n"
    "    }\n"
    "    // Preserve the open slots inside the sun even on vertical strokes.\n"
    "    float inside = sunEdge(vP);\n"
    "    cov *= v < -0.14 ? smoothstep(-6.0, -3.0, inside) : smoothstep(-1.5, -0.25, inside);\n"
    "    float a = cov * 0.98;\n"
    "    o = vec4(col * a, a);\n"
    "}\n";

// 5. under everything: the halo, the soft dark edge under the bodies, the horizon line's flash at sunset
static const float ad_halo_cutoff = 1.35f / 255.0f;
static const char ad_under_fs[] =
    "uniform sampler2D uGlowT;\n"
    "uniform float uHalo;\n"
    "uniform vec4 uHaloC;\n"
    "uniform float uFlash;\n"
    "uniform float uShadow;\n"
    "in vec2 vP;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    vec2 uv = vec2(vP.x / uFb.x, 1.0 - (vP.y + 2.0 * uScale) / uFb.y);\n"
    "    float sh = uShadow * 0.27 * textureLod(uGlowT, uv, 0.7).a;\n"
    "    float r = length(vP - uSunC.xy) / (1.9 * uSunC.z);\n"
    "    float light = uHalo * exp(-r * r) * (1.0 - smoothstep(0.96, 1.45, r));\n"
    "    vec3 halo = uHaloC.rgb * light * smoothstep(uHaloC.a, 2.0 / 255.0, light);\n"
    "    float hl = exp(-pow(abs(vP.y - uHorizon) / (0.03 * uR), 2.0)) * clamp(1.0 - abs(vP.x - uSunC.x) / (1.7 * uR), 0.0, 1.0);\n"
    "    vec3 fl = mix(uWake[2], uSun[0], 0.20) * hl * uFlash;\n"
    "    vec3 add = halo + fl;\n"
    "    float ha = min(1.0, max(add.r, max(add.g, add.b)));\n"
    "    o = vec4(add * (1.0 - sh), ha + sh * (1.0 - ha));\n"
    "}\n";

// 6. The glow behind the bodies, from their quarter-resolution copy.
static const char ad_glow_fs[] =
    "uniform sampler2D uGlowT;\n"
    "uniform float uGlow;\n"
    "in vec2 vP;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    vec2 uv = vec2(vP.x / uFb.x, 1.0 - vP.y / uFb.y);\n"
    "    vec2 px = 6.0 * uScale / uFb;\n"
    "    vec3 g = textureLod(uGlowT, uv, 2.2).rgb * 0.4\n"
    "           + (textureLod(uGlowT, uv + vec2(px.x, 0.0), 2.6).rgb + textureLod(uGlowT, uv - vec2(px.x, 0.0), 2.6).rgb\n"
    "           +  textureLod(uGlowT, uv + vec2(0.0, px.y), 2.6).rgb + textureLod(uGlowT, uv - vec2(0.0, px.y), 2.6).rgb) * 0.15;\n"
    "    g *= uGlow;\n"
    "    if (max(g.r, max(g.g, g.b)) < 0.002) discard;\n"
    "    o = vec4(g, max(g.r, max(g.g, g.b)));\n"
    "}\n";

// The waterline catches a landing or a click. Only shade the small strip at its height.
static const char ad_water_fs[] =
    "uniform vec2 uRipple;\n"
    "in vec2 vP;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    vec2 q = (vP - vec2(uSunC.x, uHorizon)) / uR;\n"
    "    float t = uRipple.x, radius = 0.28 + 1.95 * (1.0 - (1.0 - t) * (1.0 - t));\n"
    "    float y = q.y * 6.0;\n"
    "    float r = length(vec2(q.x, y));\n"
    "    float dp = max(0.7 * fwidth(r), 0.012);\n"
    "    float rim = 1.0 - smoothstep(0.008, 0.021 + dp, abs(r - radius));\n"
    "    float echo = 1.0 - smoothstep(0.002, 0.010 + dp, abs(r - radius * 0.70));\n"
    "    float light = exp(-45.0 * abs(r - radius));\n"
    "    float ink = 1.0 - smoothstep(0.025, 0.053 + dp, abs(r - radius));\n"
    "    float a = min(1.0, rim + light * 0.26 + 0.54 * echo + 0.46 * ink) * uRipple.y;\n"
    "    vec3 c = mix(uWake[2], uSun[0], smoothstep(-0.4, 0.3, q.x));\n"
    "    c = mix(c, vec3(0.17, 0.035, 0.25), ink * (1.0 - rim));\n"
    "    o = vec4(mix(c, vec3(1.0), 0.58 * rim) * a, a);\n"
    "}\n";

// A four-point reflection travels once around the sun before coming to rest.
static const char ad_star_fs[] =
    "uniform vec3 uStar;\n"
    "in vec2 vP;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    vec2 q = abs(vP - uStar.xy) / max(4.0, 0.17 * uR);\n"
    "    float core = max(0.0, 1.0 - q.x - q.y - 18.0 * q.x * q.y);\n"
    "    float a = uStar.z * min(1.0, 2.8 * core + 0.45 * exp(-6.0 * dot(q, q)));\n"
    "    o = vec4(mix(uSun[0], vec3(1.0), 0.88) * a, a);\n"
    "}\n";

// ------------------------------------------------------------------------------------------------ state
#define AD_HIST 2048
#define AD_BARS 400  // four rows, up to 20 R / 0.2 R per row
#define AD_STAMPS 40  // longest cap is 0.45 x 20 R, sampled every 0.28 R
#define AD_BAR_F 16
struct adhd {
    GLuint p_stamp, p_bar, p_disc, p_smear, p_under, p_glow, p_water, p_star;
    GLuint cursor_tex;
    unsigned cursor_serial;
    bool cursor_ready;
    GLuint vao, vbo;
    GLuint field_tex, field_fbo, glow_tex, glow_fbo;
    int fw, fh, gw, gh, flevels, glevels, bw, bh;
    // the pointer's path, newest last
    float hx[AD_HIST], hy[AD_HIST];
    double ht[AD_HIST];
    int hn;
    double t_prev, born;
    float sp, f, L, front, trav, glint_a;
    float dip, lean, peak, fold, offset_x, offset_y, cap_length, shape_length;
    float ripple, ripple_a, star, star_a;
    double last_ripple, last_click, hidden_at;
    bool landing;
    unsigned prev_serial;
    double rest;   // seconds since the last real motion (jitter under the dead zone does not reset it)
    bool moving;
    // this frame's geometry
    float bars[AD_BARS * AD_BAR_F];
    int nbars, nbars_body;     // tint/distort use all; bodies the first nbars_body (ghosts come after)
    float stamps[AD_STAMPS * 4];
    int nstamps;
    float cx, cy, Rh, R, depth, horizon, ending, halo, flash;
    float box[4], glow_box[4], smear_box[4];
    struct fx_footprint prev_damage;
    bool have_prev, drew_once, settled;
    float sig[19];
    float last_params[AD_NPARAMS], last_sun[5][3], last_wake[5][3];
    float sun[5][3], wake[5][3];
    float shift_m;             // 0..1 row-shift strength now
};

static float ad_clampf(float v, float a, float b) { return v < a ? a : v > b ? b : v; }
static float ad_smooth(float v) { v = ad_clampf(v, 0, 1); return v * v * (3 - 2 * v); }

static GLuint ad_stage(GLenum type, const char *body) {
    size_t n = strlen(ad_common_src) + strlen(body) + 1;
    char *src = malloc(n);
    snprintf(src, n, "%s%s", ad_common_src, body);
    GLuint s = glCreateShader(type);
    const char *cs = src;
    glShaderSource(s, 1, &cs, NULL);
    glCompileShader(s);
    free(src);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetShaderInfoLog(s, sizeof log, NULL, log);
        fprintf(stderr, "cursor-fluid: adhd shader: %s\n", log);
        glDeleteShader(s);
        return 0;
    }
    return s;
}
static GLuint ad_link(const char *vs_body, const char *fs_body) {
    GLuint vs = ad_stage(GL_VERTEX_SHADER, vs_body), fs = vs ? ad_stage(GL_FRAGMENT_SHADER, fs_body) : 0;
    if (!vs || !fs) {
        if (vs) glDeleteShader(vs);
        return 0;
    }
    GLuint p = glCreateProgram();
    glAttachShader(p, vs);
    glAttachShader(p, fs);
    glLinkProgram(p);
    glDeleteShader(vs);
    glDeleteShader(fs);
    GLint ok = 0;
    glGetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetProgramInfoLog(p, sizeof log, NULL, log);
        fprintf(stderr, "cursor-fluid: adhd link: %s\n", log);
        glDeleteProgram(p);
        return 0;
    }
    glUseProgram(p);
    GLint l;
    if ((l = glGetUniformLocation(p, "uField")) >= 0) glUniform1i(l, 1);
    if ((l = glGetUniformLocation(p, "uGlowT")) >= 0) glUniform1i(l, 2);
    if ((l = glGetUniformLocation(p, "uCursor")) >= 0) glUniform1i(l, 3);
    return p;
}

static int ad_levels(int w, int h) { int n = 1; while ((w > 1 || h > 1) && n < 6) { w = w > 1 ? w / 2 : 1; h = h > 1 ? h / 2 : 1; n++; } return n; }
static void ad_target(GLuint *tex, GLuint *fbo, int w, int h, int levels, GLenum format) {
    glGenTextures(1, tex);
    glBindTexture(GL_TEXTURE_2D, *tex);
    glTexStorage2D(GL_TEXTURE_2D, levels, format, w, h);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, levels == 1 ? GL_LINEAR : GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glGenFramebuffers(1, fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, *fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, *tex, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
}

static void adhd_destroy(void *st) {
    struct adhd *s = st;
    if (!s) return;
    GLuint progs[] = {s->p_stamp, s->p_bar, s->p_disc, s->p_smear, s->p_under, s->p_glow, s->p_water, s->p_star};
    for (size_t i = 0; i < sizeof progs / sizeof progs[0]; i++)
        if (progs[i]) glDeleteProgram(progs[i]);
    if (s->cursor_tex) glDeleteTextures(1, &s->cursor_tex);
    if (s->field_tex) glDeleteTextures(1, &s->field_tex);
    if (s->glow_tex) glDeleteTextures(1, &s->glow_tex);
    if (s->field_fbo) glDeleteFramebuffers(1, &s->field_fbo);
    if (s->glow_fbo) glDeleteFramebuffers(1, &s->glow_fbo);
    if (s->vbo) glDeleteBuffers(1, &s->vbo);
    if (s->vao) glDeleteVertexArrays(1, &s->vao);
    free(s);
}

static void *adhd_create(const struct fx_input *in) {
    struct adhd *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->p_stamp = ad_link(ad_stamp_vs, ad_stamp_fs);
    s->p_bar = ad_link(ad_bar_vs, ad_bar_fs);
    s->p_disc = ad_link(ad_rect_vs, ad_disc_fs);
    s->p_smear = ad_link(ad_rect_vs, ad_smear_fs);
    s->p_under = ad_link(ad_rect_vs, ad_under_fs);
    s->p_glow = ad_link(ad_rect_vs, ad_glow_fs);
    s->p_water = ad_link(ad_rect_vs, ad_water_fs);
    s->p_star = ad_link(ad_rect_vs, ad_star_fs);
    if (!s->p_stamp || !s->p_bar || !s->p_disc || !s->p_smear || !s->p_under || !s->p_glow || !s->p_water || !s->p_star) {
        adhd_destroy(s);
        return NULL;
    }
    s->bw = in->bw;
    s->bh = in->bh;
    s->fw = (in->bw + 1) / 2; s->fh = (in->bh + 1) / 2;
    s->gw = (in->bw + 3) / 4; s->gh = (in->bh + 3) / 4;
    s->flevels = 1;  // the field is only sampled to resolve the silhouette
    s->glevels = ad_levels(s->gw, s->gh);
    ad_target(&s->field_tex, &s->field_fbo, s->fw, s->fh, s->flevels, GL_R8);
    ad_target(&s->glow_tex, &s->glow_fbo, s->gw, s->gh, s->glevels, GL_RGBA8);
    glGenVertexArrays(1, &s->vao);
    glGenBuffers(1, &s->vbo);
    glBindVertexArray(s->vao);
    glBindBuffer(GL_ARRAY_BUFFER, s->vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof s->bars, NULL, GL_STREAM_DRAW);
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    s->born = s->hidden_at = s->last_ripple = -1;
    return s;
}

// ------------------------------------------------------------------------------------------------ geometry
// the path walked back from the pointer: point at arc length s (buffer px)
struct ad_arc { float s[AD_HIST], x[AD_HIST], y[AD_HIST]; int n; };
static void ad_build_arc(const struct adhd *s, struct ad_arc *a, float smax) {
    a->n = 0;
    if (s->hn == 0) return;
    float acc = 0;
    a->s[0] = 0; a->x[0] = s->hx[s->hn - 1]; a->y[0] = s->hy[s->hn - 1]; a->n = 1;
    for (int i = s->hn - 1; i > 0 && acc < smax; i--) {
        float d = hypotf(s->hx[i] - s->hx[i - 1], s->hy[i] - s->hy[i - 1]);
        if (d <= 0) continue;
        acc += d;
        a->s[a->n] = acc; a->x[a->n] = s->hx[i - 1]; a->y[a->n] = s->hy[i - 1]; a->n++;
    }
}
static void ad_arc_at(const struct ad_arc *a, float s, float *x, float *y) {
    if (a->n == 0) { *x = *y = 0; return; }
    if (s <= 0 || a->n == 1) { *x = a->x[0]; *y = a->y[0]; return; }
    int lo = 0, hi = a->n - 1;
    if (s >= a->s[hi]) { *x = a->x[hi]; *y = a->y[hi]; return; }
    while (hi - lo > 1) { int m = (lo + hi) / 2; if (a->s[m] < s) lo = m; else hi = m; }
    float u = (s - a->s[lo]) / fmaxf(a->s[hi] - a->s[lo], 1e-4f);
    *x = a->x[lo] + (a->x[hi] - a->x[lo]) * u;
    *y = a->y[lo] + (a->y[hi] - a->y[lo]) * u;
}
// Preserve long straight swipes. Spend more of the available length as the path turns
// away from the hand, so the cap and its bars finish on the same side of a reversal.
static float ad_bend_limit(const struct ad_arc *arc, float R, float length, float *back_y) {
    float x, y;
    ad_arc_at(arc, fminf(length, 0.4f * R), &x, &y);
    float dx = x - arc->x[0], dy = y - arc->y[0];
    float n = fmaxf(hypotf(dx, dy), 0.01f);
    *back_y = dy / n;
    float left = length, dist = 0;
    x = arc->x[0]; y = arc->y[0];
    while (left > 0.01f) {
        float step = fminf(0.25f * R, left);
        float bx, by;
        ad_arc_at(arc, dist + step, &bx, &by);
        float alignment = ((bx - x) * dx + (by - y) * dy) / (step * n);
        float cost = 1 + 4 * ad_smooth((0.94f - alignment) / 0.48f)
                       + 18 * ad_smooth((0.66f - alignment) / 0.54f);
        if (cost * step >= left) return dist + left / cost;
        dist += step;
        left -= cost * step;
        x = bx; y = by;
    }
    return dist;
}
// Keep the upper glass on a single heading. Test smoothed tangents
// along the last two radii of travel, independent of the input rate.
// When the arrow doubles back, the bands take over until it pulls
// straight again. Even a faint second disc reads as another cursor.
static float ad_heading(const struct ad_arc *a, float length, float r) {
    float span = fminf(length, 2.25f * r);
    if (span <= r) return 0;
    float step = span * 0.25f, x = a->x[0], y = a->y[0];
    float ax = 0, ay = 0, agreement = 1;
    for (int i = 1; i <= 4; i++) {
        float bx, by;
        ad_arc_at(a, i * step, &bx, &by);
        float dx = (bx - x) / step, dy = (by - y) / step;
        if (i == 1) { ax = dx; ay = dy; }
        agreement = fminf(agreement, ax * dx + ay * dy);
        x = bx; y = by;
    }
    return ad_smooth((agreement - 0.84f) / 0.14f);
}

static float ad_band_mid(int k) { return 0.5f * (ad_bands[k][0] + ad_bands[k][1]); }
static float ad_chord(float v) { v = fminf(fabsf(v), 0.99f); return 2 * sqrtf(1 - v * v); }
static void ad_lerp3(const float a[3], const float b[3], float t, float o[3]) { for (int i = 0; i < 3; i++) o[i] = a[i] + (b[i] - a[i]) * t; }
static void ad_ramp(float c[5][3], float t, float o[3]) {
    t = ad_clampf(t, 0, 1) * 4; int i = (int)t; if (i > 3) i = 3;
    ad_lerp3(c[i], c[i + 1], t - i, o);
}
static void ad_slab_col(const struct adhd *s, int k, float u, float o[3]) {   // own slice color, blending into the wake
    float a[3], b[3];
    ad_ramp((float(*)[3])s->sun, (ad_band_mid(k) + 1) * 0.5f, a);
    ad_ramp((float(*)[3])s->wake, 0.35f + 0.65f * u, b);
    ad_lerp3(a, b, ad_smooth(u * 1.5f), o);
}
static void ad_box_add(float b[4], float x0, float y0, float x1, float y1) {
    if (b[2] < b[0]) { b[0] = x0; b[1] = y0; b[2] = x1; b[3] = y1; return; }
    b[0] = fminf(b[0], x0); b[1] = fminf(b[1], y0); b[2] = fmaxf(b[2], x1); b[3] = fmaxf(b[3], y1);
}

// The level-3 bilinear glow taps reach at most 16 base texels, including the downsample steps.
// Keep 24 quarter-resolution texels of padding, plus the 6 logical-pixel tap offsets.
static void ad_glow_box(struct adhd *s, const struct fx_input *in) {
    float sun = s->Rh + 3;
    float b[4] = {s->cx - sun, s->cy - sun, s->cx + sun, fminf(s->cy + sun, s->horizon + 2)};
    if (s->nstamps > 0)
        ad_box_add(b, s->smear_box[0], s->smear_box[1], s->smear_box[2], s->smear_box[3]);
    for (int i = 0; i < s->nbars; i++) {
        const float *q = &s->bars[AD_BAR_F * i];
        ad_box_add(b, q[0] - 2, q[1] - 2, q[2] + 2, q[3] + 2);
    }
    float pad = 24 * 4 + 6 * in->scale;
    for (int i = 0; i < 2; i++) {
        s->glow_box[i] = b[i] - pad;
        s->glow_box[i + 2] = b[i + 2] + pad;
    }
}

static void ad_damage_rect(struct fx_footprint *damage, const float clip[4], const float box[4]) {
    float x0 = fmaxf(clip[0], box[0]), y0 = fmaxf(clip[1], box[1]);
    float x1 = fminf(clip[2], box[2]), y1 = fminf(clip[3], box[3]);
    if (x1 <= x0 || y1 <= y0) return;
    int x = (int)floorf(x0), y = (int)floorf(y0);
    fx_footprint_add(damage, x, y, (int)ceilf(x1) - x, (int)ceilf(y1) - y);
}

static void ad_frame_damage(const struct adhd *s, struct fx_footprint *damage) {
    // The final sunset also lights the horizon outside the shrinking disc.
    if (s->flash > 0) {
        ad_damage_rect(damage, s->box, s->box);
        return;
    }
    // The padded glow box also covers the shadow taps (LOD 0.7 plus a 2-logical-pixel offset).
    float bodies[4];
    memcpy(bodies, s->glow_box, sizeof bodies);
    if (s->ripple_a > 0)
        ad_box_add(bodies, s->cx - 2.4f * s->R, s->horizon - 0.48f * s->R,
                   s->cx + 2.4f * s->R, s->horizon + 0.48f * s->R);
    if (s->star_a > 0) {
        float rad = 1.4f * s->R + 6;
        ad_box_add(bodies, s->cx - rad, s->cy - rad, s->cx + rad, s->cy + rad);
    }
    for (int i = 0; i < s->nbars_body; i++) {
        const float *q = &s->bars[AD_BAR_F * i];
        float gap = q[14];
        ad_box_add(bodies, q[0] - gap, q[1] - gap, q[2] + gap, q[3] + gap);
    }
    if (s->halo <= ad_halo_cutoff) {
        ad_damage_rect(damage, s->box, bodies);
        return;
    }
    float radius = 1.9f * s->Rh * fminf(1.46f, sqrtf(logf(s->halo / ad_halo_cutoff))) + 2;
    if (s->nbars || s->nstamps) {
        // The wake and distortion already add rectangles. Keep the visible strip compact during swipes
        // so the compositor can retain its region instead of collapsing it to the monitor damage extents.
        ad_box_add(bodies, s->cx - radius, s->cy - radius, s->cx + radius, s->cy + radius);
        ad_damage_rect(damage, s->box, bodies);
        return;
    }
    ad_damage_rect(damage, s->box, bodies);

    // Enclose the nonzero halo in horizontal bands inside the original draw quad.
    enum { bands = 16 };
    _Static_assert(2 * (bands + 1) <= FX_MAX_RECTS, "ADHD current and previous damage fit the slot");
    float y0 = fmaxf(s->box[1], s->cy - radius), y1 = fminf(s->box[3], s->cy + radius);
    for (int i = 0; i < bands && y0 < y1; i++) {
        float top = y0 + (y1 - y0) * i / bands, bottom = y0 + (y1 - y0) * (i + 1) / bands;
        float dy = s->cy - ad_clampf(s->cy, top, bottom);
        float dx = sqrtf(fmaxf(0, radius * radius - dy * dy));
        ad_damage_rect(damage, s->box, (float[4]){s->cx - dx, top, s->cx + dx, bottom});
    }
}

static void ad_bar(struct adhd *s, float x0, float y0, float x1, float y1, const float cn[3], float an, const float cf[3], float af,
                   float taper, bool near_right, float gap, float overlap) {
    if (s->nbars >= AD_BARS || x1 - x0 < 1 || y1 - y0 < 0.5f) return;
    float *b = &s->bars[AD_BAR_F * s->nbars++];
    b[0] = x0; b[1] = y0; b[2] = x1; b[3] = y1;
    b[4] = cn[0]; b[5] = cn[1]; b[6] = cn[2]; b[7] = an;
    b[8] = cf[0]; b[9] = cf[1]; b[10] = cf[2]; b[11] = af;
    b[12] = taper; b[13] = near_right ? 1 : 0; b[14] = gap; b[15] = overlap;
    ad_box_add(s->box, x0 - gap, y0 - gap, x1 + gap, y1 + gap);
}

static float ad_retract(const struct adhd *s, const float *P, double still, float rank) {
    if (s->moving) return 0;
    float fb = P[AD_FOLD_BACK], spread = 0.8f * fb;
    return ad_smooth(((float)still - 0.08f - spread * (1 - rank)) / fb);
}

static void adhd_update(void *st, const struct fx_input *in, struct fx_result *r) {
    struct adhd *s = st;
    const float *P = in->p;
    float sc = in->scale;
    double t = in->t;
    double elapsed = s->drew_once ? fmax(t - s->t_prev, 0.0) : 0;
    float dt = (float)fmin(elapsed, 0.20);
    s->t_prev = t;
    float R = P[AD_SUN_SIZE] * 0.5f * sc;
    s->R = R;

    // colors: 10 given = the sun's and the wake's ramps; 2-9 (a deck rainbow) = spread over both; none = built in
    const struct fx_colors *cc = &in->c[0];
    for (int i = 0; i < 5; i++) { fx_hex(ad_sun_hex[i], s->sun[i]); fx_hex(ad_wake_hex[i], s->wake[i]); }
    if (cc->n >= 10) {
        for (int i = 0; i < 5; i++) { memcpy(s->sun[i], cc->rgb[i], sizeof s->sun[i]); memcpy(s->wake[i], cc->rgb[5 + i], sizeof s->wake[i]); }
    } else if (cc->n >= 2) {
        for (int i = 0; i < 5; i++) {
            float x = (float)i / 4 * (cc->n - 1); int a = (int)x; if (a >= cc->n - 1) a = cc->n - 2;
            ad_lerp3(cc->rgb[a], cc->rgb[a + 1], x - a, s->sun[i]);
            float y = fminf((float)i / 4 * 1.25f, 1.0f) * (cc->n - 1); int b = (int)y; if (b >= cc->n - 1) b = cc->n - 2;
            ad_lerp3(cc->rgb[b], cc->rgb[b + 1], y - b, s->wake[i]);
        }
    }

    // Measure speed across a short window of input. This rejects hand tremor and handles
    // low-rate pointer samples interleaved with repeated display frames.
    bool visible = !in->cursor || in->cursor->visible;
    bool steady = P[AD_MOTION] > 0.5f;
    float d = 0, dx = 0, inst = 0;
    if (in->has_pos && s->hn == 0) {
        s->hx[0] = in->x0; s->hy[0] = in->y0; s->ht[0] = t - in->dt; s->hn = 1;
    }
    if (in->moved && in->has_pos && visible) {
        if (s->hn == AD_HIST) {
            memmove(s->hx, s->hx + AD_HIST / 2, sizeof(float) * AD_HIST / 2);
            memmove(s->hy, s->hy + AD_HIST / 2, sizeof(float) * AD_HIST / 2);
            memmove(s->ht, s->ht + AD_HIST / 2, sizeof(double) * AD_HIST / 2);
            s->hn = AD_HIST / 2;
        }
        int j = s->hn - 1;
        if (t - s->ht[j] > 0.125) s->ht[j] = t - in->dt;
        while (j > 0 && t - s->ht[j] < 0.048 && t - s->ht[j - 1] < 0.11) j--;
        dx = in->x1 - s->hx[j];
        float dist = hypotf(dx, in->y1 - s->hy[j]);
        if (dist > 4.0f * sc)
            inst = dist / (float)fmax(t - s->ht[j], 1.0 / 240);
        d = hypotf(in->x1 - in->x0, in->y1 - in->y0);
        s->hx[s->hn] = in->x1; s->hy[s->hn] = in->y1; s->ht[s->hn] = t; s->hn++;
    }
    float fb = P[AD_FOLD_BACK], home = 0.08f + 1.8f * fb;
    float Lmax = P[AD_STRETCH] * 2 * R * (in->chill ? 0.6f : 1.0f);
    // Keep the last driven speed and dip through a gap, then fold from that precise pose.
    bool drive = visible && !steady && inst > 0;
    if (drive && s->rest > 0) {
        // Re-grab the sun at its actual height, even halfway through the rise.
        s->dip *= 1 - ad_smooth(((float)s->rest - home) / P[AD_RISE]);
        s->sp *= 1 - s->fold;
        s->peak *= 1 - s->fold;
        s->f *= 1 - s->fold;
    }
    s->moving = drive;
    s->rest = drive ? 0.0 : s->rest + elapsed;
    double still = s->rest;
    if (drive) {
        float attack = fminf(0.11f, fmaxf(dt, (float)(t - s->ht[s->hn - 2])));
        float tau = inst > s->sp ? 0.05f : 0.22f;
        s->sp += (inst - s->sp) * (1 - expf(-attack / tau));
        s->f = fminf(1, s->f + attack / 0.15f);
        float build = 0.56f + 0.44f * ad_smooth((s->sp / R - 1) / 9);
        float target = build * s->f * fminf(Lmax, s->sp * P[AD_LAG]);
        s->L = fminf(target, s->shape_length * (1 - s->fold) + d + attack * 8 * R);
        s->dip += (s->f * ad_smooth(s->sp / (25 * R)) - s->dip) * (1 - expf(-attack / 0.06f));
        s->lean += (ad_clampf(dx / (0.95f * R), -1, 1) - s->lean) * (1 - expf(-attack / 0.11f));
        s->peak = fmaxf(s->peak * expf(-attack / 0.75f), s->sp / R);
        s->landing = s->peak >= 7.0f;
        // Bound the specular sweep even for a skipped input sample. The repeating bands meet seamlessly.
        s->trav = fmodf(s->trav + fminf(d * 0.55f, 4.6f * R * attack), 2.4f * R);
    } else if (still > home || steady) {
        s->f = s->L = s->sp = 0;
        // Retain the sparse input samples used by the speed estimator, not a previous wake.
        if (s->hn > 1 && t - s->ht[0] > 0.12) {
            int drop = 1;
            while (drop + 1 < s->hn && t - s->ht[drop] > 0.12) drop++;
            s->hn -= drop;
            memmove(s->hx, s->hx + drop, sizeof(float) * s->hn);
            memmove(s->hy, s->hy + drop, sizeof(float) * s->hn);
            memmove(s->ht, s->ht + drop, sizeof(double) * s->hn);
        }
    }
    s->fold = ad_smooth(((float)still - 0.08f) / (1.8f * fb));
    float L = s->L;

    // over a window: the sun comes forward
    bool over = in->over_window;
    float ftarget = over && visible ? 1.0f : 0.0f;
    s->front += (ftarget - s->front) * (1 - expf(-dt / 0.06f));
    if (fabsf(s->front - ftarget) < 0.004f) s->front = ftarget;
    // Pull the trailing bands in behind the client as the rim takes
    // over. Keep the full row mask if window slip was requested.
    if (P[AD_SHIFT_WINDOWS] <= 0)
        L *= 1 - ad_smooth((s->front - 0.35f) / 0.65f);

    // the sunset: in the last `sunset` seconds before the slot removes the surface (or quickly when the cursor hides)
    float ss = P[AD_SUNSET], idle = in->idle_seconds;
    float e = 0;
    if (!s->moving && idle > 0) {
        if (ss > 0.01f) e = ad_smooth(((float)in->still - (idle - ss)) / ss);
        else e = in->still >= idle ? 1.0f : 0.0f;
    }
    if (visible) s->hidden_at = -1;
    else {
        if (s->hidden_at < 0) s->hidden_at = t;
        e = fmaxf(e, ad_smooth((float)(t - s->hidden_at) / 0.4f));
    }
    if (s->born < 0 && in->has_pos) s->born = t;   // a fresh surface: the sun rises into place (0.35 s)
    float sunrise = s->born < 0 ? 0.75f : 0.75f * (1 - ad_smooth((float)(t - s->born) / 0.3f));
    s->ending = e;

    // Rise only after the last bar is home. The disc stays attached to its slices through the stop.
    float tau_s = (float)still - home;
    float rise = ad_smooth(tau_s / P[AD_RISE]);
    float settle = 0;
    if (!steady && s->peak > 4 && tau_s > 0 && tau_s < P[AD_RISE])
        settle = 0.045f * sinf(2 * (float)M_PI * tau_s / 0.26f) * expf(-tau_s / 0.13f) * (1 - rise);
    float drive_dip = steady ? 0 : s->dip * (1 - rise);
    if (rise == 1 || steady) s->dip = 0;
    float sink = P[AD_SINK] * drive_dip;
    float Rh = R * (1 - 0.08f * drive_dip) * (1 + settle);
    // Foreshorten the lower bars as the sun approaches the horizon. Keep all four
    // readable on ordinary pulls. Deep Sink settings and sunset still submerge them.
    s->depth = ad_clampf((R * (1 - sink) + 0.5f) / Rh, 0.62f, 1);
    float tipx = in->x1, tipy = in->y1;
    float ox = 0.22f * 48 * sc, oy = 0.39f * 48 * sc;
    const struct fx_cursor *cur = in->cursor;
    if (cur && cur->visible && cur->logical_w > 0 && cur->logical_h > 0) {
        // Keep mirrored arrows, hands and centered text carets inside the sun, even at minimum size.
        ox = ad_clampf((cur->logical_w * 0.5f - cur->hot_x) * sc * 0.68f, -0.40f * R, 0.40f * R);
        oy = ad_clampf((cur->logical_h * 0.5f - cur->hot_y) * sc * 0.87f, -0.50f * R, 0.50f * R);
    }
    float follow = !s->drew_once || steady ? 1 : 1 - expf(-dt / 0.08f);
    s->offset_x += (ox - s->offset_x) * follow;
    s->offset_y += (oy - s->offset_y) * follow;
    if (fabsf(ox - s->offset_x) < 0.02f) s->offset_x = ox;
    if (fabsf(oy - s->offset_y) < 0.02f) s->offset_y = oy;
    ox = s->offset_x; oy = s->offset_y;
    if (steady) sunrise = 0;
    else sink += 2.0f * fmaxf(e, sunrise);
    s->cx = tipx + ox; s->cy = tipy + oy + sink * R; s->Rh = Rh;
    s->horizon = tipy + oy + R + 0.5f;
    s->halo = 0.59f * P[AD_HALO] * (1 - 0.5f * (1 - s->fold) * s->f * ad_smooth(s->sp / (9.4f * R))) * (1 - e);
    s->flash = !steady && e > 0 && e < 1 ? 0.9f * sinf((float)M_PI * e) : 0;
    s->glint_a = !steady && (P[AD_CAP] < 0.5f || P[AD_CAP] > 2.5f) && !in->chill ?
                 P[AD_GLINT] * s->f * (1 - ad_smooth((float)still / 0.6f)) : 0;
    if (!drive) s->lean *= expf(-dt / 0.22f);
    if (fabsf(s->lean) < 0.001f || steady) s->lean = 0;

    // A ripple belongs to a single fast landing or a real button press. A future scripted press
    // is pending until its timestamp. Never replay stale input on creating an output.
    int mode = (int)P[AD_RIPPLES];
    bool accents = !steady && visible && !in->chill && !in->covered && e == 0;
    bool click = in->last_click > s->last_click && in->last_click <= t && t - in->last_click < 0.18;
    if (click) s->last_click = in->last_click;
    bool land = s->landing && still >= 0.08;
    if (land) s->landing = false;
    if (accents && t - s->last_ripple > 0.28 && ((click && (mode == 1 || mode == 2)) || (land && (mode == 0 || mode == 2))))
        s->last_ripple = t;
    s->ripple = ad_clampf((float)(t - s->last_ripple) / 0.62f, 0, 1);
    s->ripple_a = accents && mode != 3 ? ad_smooth(s->ripple * 5) * (1 - ad_smooth((s->ripple - 0.20f) / 0.80f)) : 0;
    float start = s->peak > 0 ? home + P[AD_RISE] * 0.6f : 0.30f;
    s->star = P[AD_GLIMMER] > 0 ? ad_clampf(((float)still - start) / P[AD_GLIMMER], 0, 1) : 0;
    s->star_a = accents ? ad_smooth(s->star * 5) * ad_smooth((1 - s->star) * 4) : 0;

    // geometry
    s->nbars = s->nbars_body = s->nstamps = 0;
    s->box[0] = s->box[1] = 1e9f; s->box[2] = s->box[3] = -1e9f;
    float hr = 1.9f * Rh * 1.5f;
    ad_box_add(s->box, s->cx - hr, s->cy - hr, s->cx + hr, s->cy + hr);
    ad_box_add(s->box, s->cx - 1.8f * R, s->horizon - 0.1f * R, s->cx + 1.8f * R, s->horizon + 0.1f * R);
    s->smear_box[0] = s->smear_box[1] = 1e9f; s->smear_box[2] = s->smear_box[3] = -1e9f;
    bool hidden = !visible && e >= 1;
    s->shape_length = L;
    if (L > 0.18f * R && s->hn > 1 && !hidden && e < 1) {
        static struct ad_arc arc;
        ad_build_arc(s, &arc, L + 4);
        L = fmaxf(0.01f, fminf(L, arc.s[arc.n - 1]));
        float back_y;
        L = s->shape_length = ad_bend_limit(&arc, R, L, &back_y);
        float vertical = ad_smooth((fabsf(back_y) - 0.68f) / 0.32f);
        float down = back_y < 0 ? vertical : 0;
        float gap = 0.12f * R, sh = P[AD_SLAB_HEIGHT];
        float spread = P[AD_SPREAD] * ad_smooth(s->sp / (9.4f * R)) * (1 - s->fold);
        float show = ad_smooth((L / R - 0.18f) / 0.6f) * (1 - e);
        float dy0 = oy + sink * R, dx0 = ox;
        if (P[AD_STYLE] != 1) {   // ribbon and freeway: level staircases of overlapping steps
            float step = fmaxf(P[AD_STEP_SIZE] * R, 4.0f);
            int G = (int)ceilf(L / step);
            if (G > AD_BARS / 4) G = AD_BARS / 4;
            float overlap = fminf(1.0f, step / (step + ad_chord(0.5f) * R));
            for (int g = G - 1; g >= 0; g--) {
                for (int k = 4; k >= 1; k--) {
                    float mid = ad_band_mid(k), th = ad_slab_th[k] * Rh * sh;
                    float s0 = g * step, s1 = fminf(L, (g + 1) * step);
                    float p = ad_retract(s, P, still, s1 / L);
                    if (p > 0.995f) continue;
                    s0 *= 1 - p; s1 *= 1 - p;
                    float u0 = s0 / L, u1 = s1 / L, x0, y0_, x1, y1_;
                    ad_arc_at(&arc, s0, &x0, &y0_); ad_arc_at(&arc, s1, &x1, &y1_);
                    x0 += dx0; x1 += dx0; y0_ += dy0;
                    float hw = ad_chord(mid) * Rh * 0.5f * (1 - 0.40f * u0);
                    float opening = spread * ad_smooth(3 * u0) * 0.65f;
                    float depth = 1 - (1 - s->depth) * (1 - ad_smooth(3 * u0)) * (1 - down);
                    float yc = y0_ + Rh * (mid * (depth - 0.15f * u0 + opening) - down * (0.9f + 1.4f * mid));
                    bool near_left = x0 <= x1;
                    float side = ad_clampf((x1 - x0) / (0.6f * step), -1, 1);
                    float xa = fminf(x0, x1) - hw * (0.8f + 0.2f * side);
                    float xb = fmaxf(x0, x1) + hw * (0.8f - 0.2f * side);
                    // Keep the first bar inside the sun on its leading side. Otherwise the
                    // corners peek out as isolated flecks below the horizon when the sun dips.
                    if (!g) {
                        xa = fmaxf(xa, x0 - hw * (1 - 0.94f * fmaxf(side, 0)));
                        xb = fminf(xb, x0 + hw * (1 + 0.94f * fminf(side, 0)));
                    }
                    float cn[3], cf[3];
                    ad_slab_col(s, k, u0, cn); ad_slab_col(s, k, u1, cf);
                    float an = 0.97f * (1 - ad_smooth((u0 - 0.6f) / 0.4f)), af = 0.97f * (1 - ad_smooth((u1 - 0.6f) / 0.4f));
                    float expose = show * (1 - ad_smooth(p)) * ad_smooth((s1 - s0) / step * 2.2f);
                    an *= expose; af *= expose;
                    float tg = th * depth * (1 - 0.25f * u0) * 0.5f;
                    ad_bar(s, xa, yc - tg, xb, yc + tg, cn, an, cf, af, 0.18f * fabsf(side), !near_left, gap, overlap);
                }
            }
            s->nbars_body = s->nbars;
        } else {   // slices: four level slabs, each from its neighbor's point to its own, joined by risers of light
            // A short wake can leave a broken copy of the bottom bands
            // peeking around the disc. Settle all four inside the rim
            // together as the hand slows, even at low input rates.
            // Scale the threshold down with a short user-set stretch.
            float span = fmaxf(1, fminf(2.50f * Rh, Lmax));
            show *= ad_smooth((L / span - 0.66f) / 0.34f);
            if (!drive) show *= 1 - ad_smooth(((float)still - 0.08f) / fb);
            float px[5], py[5];
            float pr[5] = {0};
            for (int k = 0; k <= 4; k++) {
                float frac = powf(k / 4.0f, 0.9f);
                pr[k] = k ? ad_retract(s, P, still, frac) : 0;
                ad_arc_at(&arc, L * frac * (1 - pr[k]), &px[k], &py[k]);
                // On a downward pull, stack the level bars above the cap. Leaving them
                // below the center cancels the vertical motion and splits the outer rim.
                float fan = spread * frac * 0.65f * (1 - pr[k]) * (1 - 2 * down);
                float lift = k ? down * (0.64f + 1.16f * ad_band_mid(k)) : 0;
                // Gather a near-vertical stack on its own axis as it folds in.
                float stack = ad_smooth((fabsf(back_y) - 0.48f) / 0.34f);
                float gather = stack * (1 - ad_smooth((L / Rh - 0.65f) / 1.65f));
                px[k] += (arc.x[0] - px[k]) * gather + dx0;
                py[k] += dy0 + (fan - lift) * Rh;
            }
            float gk = P[AD_GHOST];
            for (int k = 4; k >= 1; k--) {
                if (show < 0.004f || pr[k] > 0.995f) continue;
                float mid = ad_band_mid(k), th = ad_slab_th[k] * R * sh * 1.15f, hw = ad_chord(mid) * Rh * 0.5f;
                float yc = py[k] + mid * Rh;
                bool near_left = px[k - 1] <= px[k];
                float uf = L * powf(k / 4.0f, 0.9f) * (1 - pr[k]) / fmaxf(L, 1), un = L * powf((k - 1) / 4.0f, 0.9f) * (1 - pr[k]) / fmaxf(L, 1);
                float cn[3], cf[3];
                ad_slab_col(s, k, un, cn); ad_slab_col(s, k, uf, cf);
                float xa = fminf(px[k], px[k - 1]) - hw, xb = fmaxf(px[k], px[k - 1]) + hw;
                float a = show * (1 - ad_smooth(pr[k])) * 0.97f;
                ad_bar(s, xa, yc - th * 0.5f, xb, yc + th * 0.5f, cn, a, cf, a * (1 - 0.4f * ad_smooth((uf - 0.6f) / 0.4f)),
                       0.0f, !near_left, gap, 1.0f);
            }
            s->nbars_body = s->nbars;
            // risers: where slab k meets slab k-1 (at point k-1's x, on the far side of the near slab), a thin line of
            // light from one slab's row to the other's, so the four read as one staircase at any speed
            if (gk > 0.01f)
                for (int k = 4; k >= 2; k--) {
                    if (show < 0.004f || pr[k] > 0.995f) continue;
                    float ya = py[k] + ad_band_mid(k) * Rh, yb = py[k - 1] + ad_band_mid(k - 1) * Rh;
                    float hwk = ad_chord(ad_band_mid(k - 1)) * Rh * 0.5f;
                    float side = ad_clampf((px[k] - px[k - 1]) / (0.45f * R), -1, 1);
                    float jx = px[k - 1] + hwk * 0.45f * side;
                    float w = fmaxf(1.5f * sc, 0.036f * R), c1[3], c2[3];
                    ad_slab_col(s, k, 0.5f, c1); ad_slab_col(s, k - 1, 0.5f, c2);
                    float y0 = fminf(ya, yb), y1 = fmaxf(ya, yb);
                    if (y1 - y0 < 0.3f * R) continue;   // the slabs touch: nothing to join
                    float mix[3] = {0.5f * (c1[0] + c2[0]) * 0.35f + 0.65f, 0.5f * (c1[1] + c2[1]) * 0.35f + 0.65f, 0.5f * (c1[2] + c2[2]) * 0.35f + 0.65f};   // white-hot
                    float a = gk * show * (1 - ad_smooth(pr[k])) * (0.72f + 0.28f * fabsf(side));
                    ad_bar(s, jx - w * 0.5f, y0, jx + w * 0.5f, y1, mix, a, mix, a, 0, false, 0, 0);
                }
        }
        // the top half's smear: a tapered sweep along the first part of the path
        float capL = 0.45f * L * show * (1 - ad_retract(s, P, still, 0.15f));
        float short_cap = (back_y < 0 ? 0.28f : 0.12f) * R;
        capL += vertical * (fminf(short_cap, capL) - capL);
        // Short sweeps make the sun look dented at a turn. Let the rim
        // return before the stretch changes sides. On a vertical pull
        // the level bars carry the motion without a diagonal cap.
        // Slices keeps its scanlined disc intact. Its light bridges
        // already trace the entire path, even on a vertical sweep.
        // Pull the glass back inside the rim instead of fading a
        // full-sized duplicate over the bands for a frame at the turn.
        float straight = P[AD_STYLE] == 1 ? 0 : ad_heading(&arc, L, Rh) *
                         ad_smooth((capL / Rh - 0.68f) / 0.50f) *
                         (1 - ad_smooth((fabsf(back_y) - 0.60f) / 0.21f));
        capL *= straight;
        float taper = fmaxf(P[AD_TAPER], 0.92f * (1 - straight));
        if (capL > 2 && capL > Rh * taper) {
            s->cap_length = capL;
            float ds = fmaxf((in->chill || in->covered ? 0.52f : 0.28f) * R, 2.0f);
            int segments = (int)ceilf(capL / ds);
            if (segments >= AD_STAMPS) segments = AD_STAMPS - 1;
            for (int i = 0; i <= segments; i++) {
                float sq = capL * i / segments;
                float qx, qy, u = sq / capL;
                ad_arc_at(&arc, sq, &qx, &qy);
                float *v = &s->stamps[4 * s->nstamps++];
                v[0] = qx + dx0; v[1] = qy + dy0; v[2] = Rh * (1 - taper * u); v[3] = 1 - u;
                if (sq == 0) { v[0] = s->cx; v[1] = s->cy; }
                ad_box_add(s->smear_box, v[0] - v[2] - 4, v[1] - v[2] - 4, v[0] + v[2] + 4, v[1] + 4);
            }
            ad_box_add(s->box, s->smear_box[0], s->smear_box[1], s->smear_box[2], s->smear_box[3]);
        }
    }
    // glow reaches past the bodies
    float gm = 0.35f * R;
    s->box[0] = fmaxf(0, s->box[0] - gm); s->box[1] = fmaxf(0, s->box[1] - gm);
    s->box[2] = fminf((float)in->bw, s->box[2] + gm); s->box[3] = fminf((float)in->bh, s->box[3] + gm);

    // the row shift's strength now
    s->shift_m = in->chill || in->covered || steady ? 0 :
                 (1 - ad_retract(s, P, still, 0.3f)) * ad_smooth(s->sp / (7.8f * R));

    // The image can change without motion, for example an arrow becoming a text caret, or a live
    // palette edit. Compare bounded, settled values only. While a wake is folding the geometry changes.
    s->settled = e >= 1 || !in->has_pos;
    float sig[19] = {s->cx, s->cy, Rh, L, s->front, e, sunrise, s->glint_a, s->halo, s->ripple_a,
                     s->star_a, s->star_a > 0 ? s->star : 0, P[AD_CAP] == 3 ? s->lean : 0, s->ripple_a > 0 ? s->ripple : 0,
                     in->covered, in->chill, (float)s->nbars, (float)s->nstamps, s->depth};
    unsigned serial = cur ? cur->serial : 0;
    bool same = s->drew_once && !s->nbars && !s->nstamps && !drive && serial == s->prev_serial &&
                !memcmp(sig, s->sig, sizeof sig) && !memcmp(P, s->last_params, sizeof s->last_params) &&
                !memcmp(s->sun, s->last_sun, sizeof s->sun) && !memcmp(s->wake, s->last_wake, sizeof s->wake);
    s->prev_serial = serial;
    memcpy(s->sig, sig, sizeof sig);
    memcpy(s->last_params, P, sizeof s->last_params);
    memcpy(s->last_sun, s->sun, sizeof s->sun);
    memcpy(s->last_wake, s->wake, sizeof s->wake);
    r->settled = s->settled && (in->still > 0.1 || !visible);
    r->unchanged = same || r->settled;
    r->nrects = 0;
    if (!r->unchanged) {
        ad_glow_box(s, in);
        struct fx_footprint damage = {0};
        ad_frame_damage(s, &damage);
        if (s->have_prev) {
            memcpy(r->rects, damage.rects, damage.nrects * sizeof damage.rects[0]);
            memcpy(r->rects + 4 * damage.nrects, s->prev_damage.rects,
                   s->prev_damage.nrects * sizeof damage.rects[0]);
            r->nrects = damage.nrects + s->prev_damage.nrects;
        } else {
            r->full = true;
        }
        s->prev_damage = damage;
        s->have_prev = true;
        s->drew_once = true;
    }
    // pacing: the top rate while anything moves; 30 fps while the sun sets; nothing at rest
    bool anim = sunrise > 0 || (visible && in->moved) || s->nbars || s->nstamps || (s->peak > 0 && rise < 1) ||
                s->front != ftarget || s->glint_a > 0 || s->ripple_a > 0;
    r->fps = anim ? (in->chill ? 30 : 0) : (s->star_a > 0 ? 24 : 30);

    // the pass: honest reach (logical px). The pass shows the row shift (around the slabs) and the sun in front of a
    // window, so at rest it is only the sun; while the slabs are out and slipping, as far as they reach.
    struct fx_pass ps;
    fx_pass_defaults(&ps);
    if (!anim && s->star_a > 0) ps.idle_glass_fps = 2;
    // The row mask only attenuates this configured horizontal amplitude.
    ps.bleed = P[AD_SHIFT] > 0 ? ceilf(P[AD_SHIFT] + 0.1f) : 0;
    float far = hypotf(s->cx - tipx, s->cy - tipy) + Rh + 4;
    if (P[AD_SHIFT] > 0 && s->shift_m > 0.01f && s->nbars_body > 0)
        for (int i = 0; i < s->nbars_body; i++) {
            const float *q = &s->bars[AD_BAR_F * i];
            for (int c = 0; c < 4; c++)
                far = fmaxf(far, hypotf(q[(c & 1) ? 2 : 0] - tipx, q[(c & 2) ? 3 : 1] - tipy) + q[14]);
        }
    ps.reach = fminf(FX_REACH_MAX, fminf(far, 500 * sc) / sc + 8);
    fx_pass_describe(&ps);
}

// ------------------------------------------------------------------------------------------------ drawing
static void ad_uniforms(GLuint p, const struct adhd *s, const struct fx_input *in, int mode) {
    const float *P = in->p;
    glUseProgram(p);
    GLint l;
    if ((l = glGetUniformLocation(p, "uFb")) >= 0) glUniform2f(l, (float)in->bw, (float)in->bh);
    if ((l = glGetUniformLocation(p, "uSun")) >= 0) glUniform3fv(l, 5, &s->sun[0][0]);
    if ((l = glGetUniformLocation(p, "uWake")) >= 0) glUniform3fv(l, 5, &s->wake[0][0]);
    if ((l = glGetUniformLocation(p, "uR")) >= 0) glUniform1f(l, s->R);
    if ((l = glGetUniformLocation(p, "uSunC")) >= 0) glUniform3f(l, s->cx, s->cy, s->Rh);
    if ((l = glGetUniformLocation(p, "uHorizon")) >= 0) glUniform1f(l, s->horizon);
    if ((l = glGetUniformLocation(p, "uMode")) >= 0) glUniform1i(l, mode);
    if ((l = glGetUniformLocation(p, "uCapFx")) >= 0) glUniform1f(l, P[AD_CAP]);
    if ((l = glGetUniformLocation(p, "uScale")) >= 0) glUniform1f(l, in->scale);
    if ((l = glGetUniformLocation(p, "uEdge")) >= 0) glUniform1f(l, P[AD_RIM]);
    if ((l = glGetUniformLocation(p, "uRoad")) >= 0) glUniform1f(l, P[AD_STYLE] == 2);
    if ((l = glGetUniformLocation(p, "uLean")) >= 0) glUniform1f(l, s->lean);
    if ((l = glGetUniformLocation(p, "uDepth")) >= 0) glUniform1f(l, s->depth);
    if ((l = glGetUniformLocation(p, "uPointer")) >= 0) glUniform2f(l, in->x1, in->y1);
    if ((l = glGetUniformLocation(p, "uShiftPx")) >= 0) glUniform1f(l, P[AD_SHIFT] * s->shift_m * in->scale);
    if ((l = glGetUniformLocation(p, "uGlintA")) >= 0) glUniform1f(l, s->glint_a);
    if ((l = glGetUniformLocation(p, "uGlintX")) >= 0) glUniform1f(l, s->cx + s->R - s->trav);
}
static void ad_rect(GLuint p, float x0, float y0, float x1, float y1) {
    glUniform4f(glGetUniformLocation(p, "uRect"), x0, y0, x1, y1);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}
static void ad_bars_setup(struct adhd *s) {
    glBindVertexArray(s->vao);
    glBindBuffer(GL_ARRAY_BUFFER, s->vbo);
    glBufferSubData(GL_ARRAY_BUFFER, 0, sizeof(float) * AD_BAR_F * s->nbars, s->bars);
    for (int i = 0; i < 4; i++) {
        glEnableVertexAttribArray(1 + i);
        glVertexAttribPointer(1 + i, 4, GL_FLOAT, GL_FALSE, sizeof(float) * AD_BAR_F, (void *)(sizeof(float) * 4 * i));
        glVertexAttribDivisor(1 + i, 1);
    }
}
static void ad_bars_draw(struct adhd *s, const struct fx_input *in, int mode, int n, float margin) {
    if (n <= 0) return;
    ad_uniforms(s->p_bar, s, in, mode);
    glUniform1f(glGetUniformLocation(s->p_bar, "uMargin"), margin);
    glUniform1f(glGetUniformLocation(s->p_bar, "uRowH"), fmaxf(2.0f, 4.0f * in->scale));
    glUniform1f(glGetUniformLocation(s->p_bar, "uTint"), 0.18f * s->shift_m);
    glUniform1f(glGetUniformLocation(s->p_bar, "uAmp"), in->p[AD_SHIFT] * s->shift_m);
    glUniform1f(glGetUniformLocation(s->p_bar, "uBlue"), 0.5f * in->p[AD_SHIFT_WINDOWS]);
    float reach = 500 * in->scale;
    glUniform4f(glGetUniformLocation(s->p_bar, "uReach"), s->hn ? s->hx[s->hn - 1] : in->x1, s->hn ? s->hy[s->hn - 1] : in->y1, reach, 40 * in->scale);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n);
}
// Outline composites this layer above the real pointer. Preserve opaque cursor pixels, including
// hand, text and tilted shapes. The feed uses logical hotspots and top-down physical image rows.
static void ad_protect_cursor(struct adhd *s, const struct fx_input *in) {
    const struct fx_cursor *cur = in->cursor;
    if (!cur || !cur->visible || cur->logical_w <= 0 || cur->logical_h <= 0) return;
    bool image = cur->has_pixels && cur->rgba && cur->w > 0 && cur->h > 0;
    float sc = in->scale;
    glUniform4f(glGetUniformLocation(s->p_disc, "uCursorBox"),
                roundf(in->x1 - cur->hot_x * sc), roundf(in->y1 - cur->hot_y * sc),
                fmaxf(1, roundf(cur->logical_w * sc)), fmaxf(1, roundf(cur->logical_h * sc)));
    glUniform1i(glGetUniformLocation(s->p_disc, "uGuard"), image ? 2 : 1);
    if (!image) return;
    glActiveTexture(GL_TEXTURE3);
    if (!s->cursor_tex) glGenTextures(1, &s->cursor_tex);
    glBindTexture(GL_TEXTURE_2D, s->cursor_tex);
    if (!s->cursor_ready || s->cursor_serial != cur->serial) {
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, cur->w, cur->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, cur->rgba);
        s->cursor_ready = true;
        s->cursor_serial = cur->serial;
    }
    glActiveTexture(GL_TEXTURE0);
}
static void ad_disc_draw(struct adhd *s, const struct fx_input *in, int mode, float alpha) {
    ad_uniforms(s->p_disc, s, in, mode);
    float b[10];
    for (int i = 0; i < 5; i++) { b[2 * i] = ad_bands[i][0]; b[2 * i + 1] = ad_bands[i][1]; }
    glUniform1fv(glGetUniformLocation(s->p_disc, "uBands"), 10, b);
    glUniform1f(glGetUniformLocation(s->p_disc, "uAlpha"), alpha);
    glUniform1f(glGetUniformLocation(s->p_disc, "uFill"), ad_smooth((in->p[AD_FRONT] - 0.55f) / 0.45f));
    glUniform1f(glGetUniformLocation(s->p_disc, "uFade"), mode == 0 && in->p[AD_MOTION] ? 1 - s->ending : 1);
    glUniform1i(glGetUniformLocation(s->p_disc, "uGuard"), 0);
    if (mode == 1) ad_protect_cursor(s, in);
    glUniform1f(glGetUniformLocation(s->p_disc, "uHasField"), mode != 1 && s->nstamps > 0 ? 1.0f : 0.0f);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, s->field_tex);
    glActiveTexture(GL_TEXTURE0);
    float m = s->Rh + 3;
    ad_rect(s->p_disc, s->cx - m, s->cy - m, s->cx + m, fminf(s->cy + m, s->horizon + 2));
}
static void ad_smear_draw(struct adhd *s, const struct fx_input *in, int mode) {
    if (s->nstamps == 0) return;
    ad_uniforms(s->p_smear, s, in, mode);
    glUniform1f(glGetUniformLocation(s->p_smear, "uCapLength"), s->cap_length);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, s->field_tex);
    glActiveTexture(GL_TEXTURE0);
    float m = mode == 4 ? in->p[AD_SHIFT] * s->shift_m * in->scale : 0;
    ad_rect(s->p_smear, s->smear_box[0] - m, s->smear_box[1], s->smear_box[2] + m, s->smear_box[3]);
}
static void ad_bars_offset(int first) {   // point the instance attributes at bar `first`
    for (int i = 0; i < 4; i++)
        glVertexAttribPointer(1 + i, 4, GL_FLOAT, GL_FALSE, sizeof(float) * AD_BAR_F, (void *)(sizeof(float) * (AD_BAR_F * first + 4 * i)));
}
static void ad_bodies(struct adhd *s, const struct fx_input *in, int mode) {
    ad_bars_setup(s);
    if (s->nbars > s->nbars_body) {   // the ghosts (slices style) sit after the slabs in the buffer and draw under them
        ad_bars_offset(s->nbars_body);
        ad_bars_draw(s, in, mode, s->nbars - s->nbars_body, 2);
        ad_bars_offset(0);
    }
    ad_bars_draw(s, in, mode, s->nbars_body, 2);
    glBindVertexArray(0);
    glBindVertexArray(s->vao);
    ad_smear_draw(s, in, mode);
    ad_disc_draw(s, in, mode, 1.0f);
}

static void ad_scissor_glow(const struct adhd *s, const struct fx_input *in) {
    const float *b = s->glow_box;
    int x0 = (int)fmaxf(0, floorf(b[0])), x1 = (int)fminf(in->bw, ceilf(b[2]));
    int y0 = (int)fmaxf(0, floorf(b[1])), y1 = (int)fminf(in->bh, ceilf(b[3]));
    glScissor(x0, in->bh - y1, x1 > x0 ? x1 - x0 : 0, y1 > y0 ? y1 - y0 : 0);
    glEnable(GL_SCISSOR_TEST);
}

static void adhd_draw(void *st, const struct fx_input *in) {
    struct adhd *s = st;
    if (s->settled || !in->has_pos) return;
    const float *P = in->p;
    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glBindVertexArray(s->vao);
    // 1. the field of the top half's smear
    if (s->nstamps > 0) {
        glBindFramebuffer(GL_FRAMEBUFFER, s->field_fbo);
        glViewport(0, 0, s->fw, s->fh);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        glEnable(GL_BLEND);
        glBlendEquation(GL_MAX);
        ad_uniforms(s->p_stamp, s, in, 0);
        glBindBuffer(GL_ARRAY_BUFFER, s->vbo);
        glBufferSubData(GL_ARRAY_BUFFER, 0, sizeof(float) * 4 * s->nstamps, s->stamps);
        glEnableVertexAttribArray(1);
        glVertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, sizeof(float) * 4, (void *)0);
        glVertexAttribDivisor(1, 1);
        glEnableVertexAttribArray(2);
        glVertexAttribPointer(2, 4, GL_FLOAT, GL_FALSE, sizeof(float) * 4, (void *)(sizeof(float) * 4));
        glVertexAttribDivisor(2, 1);
        for (int i = 3; i <= 4; i++) glDisableVertexAttribArray(i);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, s->nstamps - 1);
        glBlendEquation(GL_FUNC_ADD);
    }
    // 2. the quarter-res copy of the bodies (shadow and glow are lookups into it)
    glBindFramebuffer(GL_FRAMEBUFFER, s->glow_fbo);
    glViewport(0, 0, s->gw, s->gh);
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    ad_bodies(s, in, 0);
    glBindTexture(GL_TEXTURE_2D, s->glow_tex);
    glGenerateMipmap(GL_TEXTURE_2D);
    // 3. the frame
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    glViewport(0, 0, in->bw, in->bh);
    glActiveTexture(GL_TEXTURE2);
    glBindTexture(GL_TEXTURE_2D, s->glow_tex);
    glActiveTexture(GL_TEXTURE0);
    glBindVertexArray(s->vao);
    ad_uniforms(s->p_under, s, in, 0);
    glUniform1f(glGetUniformLocation(s->p_under, "uHalo"), s->halo);
    float halo[3];
    ad_lerp3(s->sun[2], s->wake[2], 0.65f, halo);
    glUniform4f(glGetUniformLocation(s->p_under, "uHaloC"), halo[0], halo[1], halo[2], ad_halo_cutoff);
    glUniform1f(glGetUniformLocation(s->p_under, "uFlash"), s->flash);
    glUniform1f(glGetUniformLocation(s->p_under, "uShadow"), 1.0f);
    ad_rect(s->p_under, s->box[0], s->box[1], s->box[2], s->box[3]);
    if (s->shift_m > 0.01f && P[AD_SHIFT] > 0) {   // the tint on the slipping rows, behind the slabs
        ad_bars_setup(s);
        ad_bars_draw(s, in, 2, s->nbars_body, 0);
        glBindVertexArray(s->vao);
    }
    if (s->ripple_a > 0) {
        float rx = 2.4f * s->R, ry = 0.48f * s->R;
        ad_uniforms(s->p_water, s, in, 0);
        glUniform2f(glGetUniformLocation(s->p_water, "uRipple"), s->ripple, s->ripple_a);
        ad_rect(s->p_water, s->cx - rx, s->horizon - ry, s->cx + rx, s->horizon + ry);
    }
    // Spread light onto the background before drawing the bodies so their gradients stay saturated.
    if (P[AD_GLOW] > 0.001f && !in->covered) {
        ad_uniforms(s->p_glow, s, in, 0);
        glUniform1f(glGetUniformLocation(s->p_glow, "uGlow"), P[AD_GLOW] * 0.9f);
        ad_scissor_glow(s, in);
        ad_rect(s->p_glow, s->box[0], s->box[1], s->box[2], s->box[3]);
        glDisable(GL_SCISSOR_TEST);
    }
    ad_bodies(s, in, 0);
    if (s->star_a > 0) {
        float theta = (float)M_PI * (1.05f + 0.9f * ad_smooth(s->star));
        float x = s->cx + s->Rh * cosf(theta), y = s->cy + s->Rh * sinf(theta);
        float rad = fmaxf(5, 0.19f * s->R);
        ad_uniforms(s->p_star, s, in, 0);
        glUniform3f(glGetUniformLocation(s->p_star, "uStar"), x, y, s->star_a);
        ad_rect(s->p_star, x - rad, y - rad, x + rad, y + rad);
    }
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDisable(GL_BLEND);
}

static void adhd_draw_distort(void *st, const struct fx_input *in);
// The outer rim stays clear of the cursor. Higher Front settings also show the inside of the sun.
static void adhd_draw_front(void *st, const struct fx_input *in) {
    struct adhd *s = st;
    const char *dv = getenv("ADHD_DISTORT_VIEW");
    if (dv && *dv) {   // review tooling: `fxbook adhd OUT --front --rgba` writes the offset buffer
        glClearColor(128 / 255.0f, 128 / 255.0f, 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        adhd_draw_distort(st, in);
        return;
    }
    float fa = in->p[AD_FRONT] * s->front * (1 - s->ending);
    if (s->settled || !in->has_pos || fa < 0.004f) return;
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glBindVertexArray(s->vao);
    ad_disc_draw(s, in, 1, fa);
    glBindVertexArray(0);
    glDisable(GL_BLEND);
}

// The row shift: in the gaps between the slabs the screen slips sideways in rows (alternating left and right);
// the slabs, the smear and the sun themselves are written back to "no offset", so they are never shredded.
static void adhd_draw_distort(void *st, const struct fx_input *in) {
    struct adhd *s = st;
    if (s->settled || !in->has_pos || s->shift_m < 0.01f || in->p[AD_SHIFT] <= 0 || s->nbars_body == 0) return;
    glDisable(GL_BLEND);
    ad_bars_setup(s);
    ad_bars_draw(s, in, 3, s->nbars_body, 0);
    ad_bars_draw(s, in, 4, s->nbars, 2 + in->p[AD_SHIFT] * s->shift_m * in->scale);
    glBindVertexArray(s->vao);
    ad_smear_draw(s, in, 4);
    ad_disc_draw(s, in, 4, 1.0f);
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
}

static void ad_footprint_box(struct fx_footprint *region, const float box[4]) {
    int x = (int)floorf(box[0]), y = (int)floorf(box[1]);
    fx_footprint_add(region, x, y, (int)ceilf(box[2]) - x, (int)ceilf(box[3]) - y);
}

static bool adhd_extra_footprint(void *st, const struct fx_input *in, struct fx_footprint *front, struct fx_footprint *pass) {
    const struct adhd *s = st;
    const char *view = getenv("ADHD_DISTORT_VIEW");
    if (view && *view) return false;
    if (s->settled || !in->has_pos) return true;
    if (in->p[AD_FRONT] * s->front * (1 - s->ending) >= 0.004f) {
        float margin = s->Rh + 3;
        ad_footprint_box(front, (float[4]){s->cx - margin, s->cy - margin, s->cx + margin,
                                         fminf(s->cy + margin, s->horizon + 2)});
    }
    if (s->shift_m < 0.01f || in->p[AD_SHIFT] <= 0 || !s->nbars_body) return true;
    // Mode 3 can write offsets in the gaps. The other distortion draws only restore the neutral value.
    float box[4] = {INFINITY, INFINITY, -INFINITY, -INFINITY};
    for (int i = 0; i < s->nbars_body; i++) {
        const float *bar = &s->bars[AD_BAR_F * i];
        float margin = fmaxf(0, bar[14]);
        ad_box_add(box, bar[0] - margin, bar[1] - margin, bar[2] + margin, bar[3] + margin);
    }
    ad_footprint_box(pass, box);
    return true;
}

static const struct fx_effect fx_adhd = {
    .name = "adhd", .title = "ADHD", .hidden = false,
    .tail_grace = 0.2f,   // the sunset runs in the last `sunset` seconds of idle_seconds; then it settles itself
    .params = adhd_params, .nparams = AD_NPARAMS,
    .create = adhd_create, .update = adhd_update, .draw = adhd_draw, .destroy = adhd_destroy,
    .draw_front = adhd_draw_front,
    .draw_distort = adhd_draw_distort,
    .extra_footprint = adhd_extra_footprint,
};

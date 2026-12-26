// fluid/effects/hellfire.c — HELLFIRE, the Hellfire deck's mouse effect (HyprBro). Read fluid/EFFECTS.md first.
//
// Two parts that read as one fire, both in Drip's Burn language (drip/effect: the same tileable noise, blackbody
// ramp, fire-color remaps, flame-tongue carving and tone map, so it is visibly the same fire):
//   TORCH   a small flame carried by the cursor: warm amber core, gentle flicker, slow breathing, a warm light
//           pooled on the wallpaper, a few lazy embers. It leans and streams back along the direction of travel
//           (a damped spring, so it sways upright again when you stop). Cheap at rest: one small quad at 30 fps.
//   SCORCH  on fast moves the cursor drags a burning line: a white-hot front that roars along the path, flame
//           tongues rising off it, ember sparks, then a charred, cracked band with a glowing ember rim that
//           smolders (orange -> dull red -> ash) and heals away. Speed and acceleration feed the intensity.
//
// How the trail is drawn (all cost ends when it has healed):
//   1. path points (buffer px, birth time, intensity) are splatted as discs into a quarter-resolution FIELD with
//      MAX blending: r = flame fuel, g = white-hot front, b = ember temperature, a = char.
//   2. GROUND: full-res, only on 64 px tiles the trail touches: ragged char from the field + noise, cracks with
//      ember light in them, the ember rim, ash, and the light the flames spill on the wallpaper.
//   3. FLAMES: Burn's grid technique. A coarse grid over the burning area; each vertex marches taps down a
//      turbulent streamline through the field to find the fuel that feeds it; the fragment shader carves tongues
//      with buoyant noise and shades them as emissive gas. Optional smoke uses the same grid.
//   4. PARTICLES: sparks (fast, streaked, some arc down) and the torch's embers (slow, wobbling), CPU-simulated.
//   5. TORCH last, on top: flame + glow pool in one quad around the cursor.
// Damage: the union of this frame's and the previous frame's tiles, reported as one span per tile row.

// ------------------------------------------------------------------------------------------------ parameters
enum {
    HF_TORCH, HF_TORCH_SIZE, HF_POINTER_SIZE, HF_WARMTH, HF_FLICKER, HF_FRONT, HF_GLOW_RADIUS, HF_GLOW, HF_EMBERS,
    HF_PILOT, HF_PLUME, HF_FEATHERS, HF_RUFFLE, HF_LAG, HF_WAKE,
    HF_SCORCH, HF_THRESHOLD, HF_FLAME_HEIGHT, HF_FLAME_INTENSITY, HF_HEAT, HF_SPARKS, HF_SPARK_LIFE, HF_HEAT_RADIUS,
    HF_CHAR_DARKNESS, HF_CHAR_WIDTH, HF_SMOLDER, HF_HEAL, HF_CRACKS,
    HF_FIRE, HF_RESOLVED, HF_INTENSITY, HF_SMOKE, HF_HEAT_WINDOWS, HF_HEAT_REDRAW, HF_COLORS,
    HF_NPARAMS
};
static const struct fx_param hellfire_params[] = {
    // torch
    {"torch", FX_CHOICE, 0, 0, 0, "on|off"},
    {"torch_size", FX_NUM, 104, 20, 240, NULL},           // fire height at rest, logical px (about 2.3x the arrow)
    {"pointer_size", FX_NUM, 48, 16, 128, NULL},         // your cursor size (logical px): the fire wraps its shape
    {"warmth", FX_NUM, 0.45f, 0, 1, NULL},               // 0 = pale candle gold .. 1 = deep ember orange
    {"flicker", FX_NUM, 0.35f, 0, 1, NULL},              // how much the flame wavers
    {"front", FX_NUM, 0.6f, 0, 1, NULL},                 // how much fire passes in front of the cursor (0 = behind only)
    {"glow_radius", FX_NUM, 200, 0, 400, NULL},           // warm light pooled on the wallpaper, logical px
    {"glow", FX_NUM, 0.55f, 0, 1, NULL},                 // strength of that light
    {"embers", FX_NUM, 6, 0, 16, NULL},                  // lazy embers drifting up (about this many at once)
    {"pilot", FX_NUM, 45, 0, 600, NULL},                 // seconds still before the torch sinks to a pilot light (0 = never)
    // plume: the torch in motion
    {"plume", FX_NUM, 0.7f, 0, 1, NULL},                 // the body of fire left along your path: how full and how long it burns
    {"feathers", FX_NUM, 0.55f, 0, 1, NULL},             // fineness of the feathery barbs along the flame
    {"ruffle", FX_NUM, 0.6f, 0, 1, NULL},                // how much the feathers ruffle in motion and on turns
    {"lag", FX_NUM, 1.6f, 0.3f, 3, NULL},                   // how far the fire leans and streams back behind a moving pointer
    {"wake", FX_NUM, 0.6f, 0, 1, NULL},                  // small flames left behind slower moves (no scorch)
    // scorch trail
    {"scorch", FX_CHOICE, 0, 0, 0, "on|off"},
    {"threshold", FX_NUM, 1400, 300, 6000, NULL},        // speed that lights the trail, logical px/s
    {"flame_height", FX_NUM, 72, 10, 200, NULL},         // trail flame length, logical px
    {"flame_intensity", FX_NUM, 1, 0, 2, NULL},          // how hard the trail flames roar
    {"heat", FX_NUM, 0.4f, 0, 1, NULL},                  // heat haze: how much the hot air bends what is behind the fire (0 = off)
    {"sparks", FX_NUM, 10, 0, 40, NULL},                  // sparks thrown per 100 px of blazing trail
    {"spark_life", FX_NUM, 0.7f, 0.1f, 3, NULL},         // seconds a spark glows
    {"heat_radius", FX_NUM, 140, 0, 320, NULL},          // the aura of heat shimmer around the pointer, logical px (0 = only the column above)
    {"char_darkness", FX_NUM, 0.8f, 0, 1, NULL},         // how black the scorch mark is
    {"char_width", FX_NUM, 20, 2, 60, NULL},             // scorch mark width at full blaze, logical px
    {"smolder", FX_NUM, 2.4f, 0.2f, 8, NULL},            // seconds the ember rim glows (orange -> dull red)
    {"heal", FX_NUM, 1.6f, 0.2f, 10, NULL},              // seconds the char takes to heal away
    {"cracks", FX_NUM, 0.6f, 0, 1, NULL},                // crack detail in the char
    // shared
    {"fire", FX_CHOICE, 0, 0, 0, "deck|match|inferno|spirit|hellfire|palette"},
    {"resolved", FX_CHOICE, 0, 0, 0, "inferno|spirit|hellfire|palette"},  // what deck/match mean now (bro writes it)
    {"intensity", FX_NUM, 1, 0, 2, NULL},                // everything at once
    {"smoke", FX_NUM, 0.3f, 0, 1, NULL},                 // smoke off the smoldering trail
    {"heat_windows", FX_NUM, 0.7f, 0, 1, NULL},          // how much of the heat also bends windows and the bar (0 = desktop only); never the cursor
    {"heat_redraw", FX_NUM, 0, 0, 1000, NULL},         // px around the pointer redrawn with every frame while heat shows (1000 = whole screen)
    {"colors", FX_COLORS, 0, 0, 0, NULL},                // deck palette (palette fire), resolved by fluid/lib/mouse.py
};
_Static_assert(sizeof hellfire_params / sizeof hellfire_params[0] == HF_NPARAMS, "hellfire params");

// ------------------------------------------------------------------------------------------------ shaders
static const char hf_common_src[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "precision highp int;\n"
    "uniform vec2 uFb;\n"            // buffer size, px
    "uniform float uTime;\n"
    "uniform float uScale;\n"        // buffer px per logical px
    "uniform int uFire;\n"           // 0 inferno, 1 spirit, 2 hellfire, 3 palette (drip's DRIP_FIRE, as a uniform)
    "uniform vec3 uPalette[8];\n"
    "uniform int uPaletteN;\n"
    "uniform float uWarmth;\n"
    "uniform sampler2D uNoise;\n"    // drip's 256x256 tileable fbm, 4 channels
    "float gFireHue = 0.0;\n"
    "vec2 pxToClip(vec2 px) { return vec2(px.x / uFb.x * 2.0 - 1.0, 1.0 - px.y / uFb.y * 2.0); }\n"
    // drip/effect/glsl/common.glsl: blackbodyInferno, paletteAt, fireRemap (verbatim, with DRIP_FIRE as uFire)
    "vec3 blackbodyInferno(float t) {\n"
    "    t = clamp(t, 0.0, 1.0);\n"
    "    vec3 c = vec3(smoothstep(0.05, 0.45, t), smoothstep(0.30, 0.80, t), smoothstep(0.62, 1.0, t));\n"
    "    return c * c * (1.0 + 2.5 * t * t);\n"
    "}\n"
    "vec3 paletteAt(float x) {\n"
    "    int n = clamp(uPaletteN, 2, 8);\n"
    "    float f = fract(x) * float(n);\n"
    "    int i = int(floor(f));\n"
    "    vec3 a = uPalette[i % n], b = uPalette[(i + 1) % n];\n"
    "    float u = f - float(i);\n"
    "    return mix(a, b, u * u * (3.0 - 2.0 * u));\n"
    "}\n"
    "vec3 fireRemap(vec3 c, float t) {\n"
    "    if (uFire == 1) return vec3(0.55 * c.g * c.g / (1.0 + c.g) + 0.08 * c.b, 0.25 * c.r + 0.75 * c.g, c.r * 1.05);\n"
    "    if (uFire == 2) return vec3(0.45 * c.g, c.r * 0.95, 0.25 * c.g + 0.6 * c.b);\n"
    "    float lum = dot(c, vec3(0.3, 0.55, 0.15));\n"
    "    vec3 hue = paletteAt(gFireHue);\n"
    "    return mix(hue * hue * lum * 1.9, vec3(lum), smoothstep(0.72, 1.0, t));\n"
    "}\n"
    // warmth: 0 a paler, golder flame .. 1 deeper orange-red (a temperature shift on the same ramp)
    "float warm(float t) { return t * (1.06 - 0.16 * uWarmth) - 0.04 * uWarmth; }\n"
    "vec3 blackbody(float t) {\n"
    "    vec3 c = blackbodyInferno(warm(t));\n"
    "    return uFire == 0 ? c : fireRemap(c, clamp(t, 0.0, 1.0));\n"
    "}\n"
    "vec3 fireTint(vec3 c) { return uFire == 0 ? c : fireRemap(c, 0.55); }\n"
    // Burn's filmic-ish tone map (keeps fire orange instead of clipping to white)
    "vec3 tone(vec3 hdr) { vec3 c = hdr / (1.0 + hdr * 0.55); return 1.0 - exp(-c * 1.35); }\n"
    "vec4 nz(vec2 c) { return texture(uNoise, c * 0.125); }\n"
    "vec4 nzv(vec2 c) { return textureLod(uNoise, c * 0.125, 0.0); }\n";

// 1. FIELD: one disc per path point, MAX-blended into the quarter-res field.
static const char hf_field_vs[] =
    "layout(location = 1) in vec4 aA;\n"   // x, y, radius (buffer px), -
    "layout(location = 2) in vec4 aB;\n"   // fuel, hot, ember, char
    "out vec2 vD;\n"
    "out vec4 vV;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)) * 2.0 - 1.0;\n"
    "    vD = c;\n"
    "    vV = aB;\n"
    "    gl_Position = vec4(pxToClip(aA.xy + c * aA.z), 0.0, 1.0);\n"
    "}\n";
static const char hf_field_fs[] =
    "in vec2 vD;\n"
    "in vec4 vV;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    float d2 = dot(vD, vD);\n"
    "    if (d2 > 1.0) discard;\n"
    "    float p = 1.0 - d2;\n"
    "    o = vec4(vV.r * p, vV.g > 0.5 ? vV.g : vV.g * p * p, vV.b * p, vV.a * p);\n"   // g: hot front (<= 0.5, narrowest) or heal progress (0.5..1)
    "}\n";

// Shared by the tile and particle programs: an instanced quad (corner from gl_VertexID).
static const char hf_tile_vs[] =
    "layout(location = 1) in vec4 aA;\n"   // x, y, w, h (buffer px)
    "out vec2 vPx;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
    "    vPx = aA.xy + c * aA.zw;\n"
    "    gl_Position = vec4(pxToClip(vPx), 0.0, 1.0);\n"
    "}\n";

// 2. GROUND: char, cracks, ember rim, ash, flame light on the wallpaper. Light terms have alpha 0 (additive).
static const char hf_ground_fs[] =
    "uniform sampler2D uField;\n"
    "uniform float uCharDark;\n"
    "uniform float uCracks;\n"
    "uniform float uSeed;\n"
    "in vec2 vPx;\n"
    "out vec4 o;\n"
    // hash22: David Hoskins, "Hash without Sine" (MIT), as in drip/effect/glsl/common.glsl
    "vec2 hash22(vec2 p) { vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973)); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.xx + p3.yz) * p3.zy); }\n"
    // crust plates: distance to the nearest Voronoi seam (F2 - F1) and the plate's own random id; the wallpaper's
    // cracked-lava language
    "vec2 seam(vec2 x) {\n"
    "    vec2 n = floor(x), f = fract(x);\n"
    "    float d1 = 8.0, d2 = 8.0, id = 0.0;\n"
    "    for (int j = -1; j <= 1; j++)\n"
    "        for (int i = -1; i <= 1; i++) {\n"
    "            vec2 g = vec2(float(i), float(j));\n"
    "            vec2 h = hash22(n + g);\n"
    "            vec2 r = g + 0.15 + 0.7 * h - f;\n"
    "            float d = dot(r, r);\n"
    "            if (d < d1) { d2 = d1; d1 = d; id = fract(h.x * 7.31 + h.y); } else if (d < d2) d2 = d;\n"
    "        }\n"
    "    return vec2(sqrt(d2) - sqrt(d1), id);\n"
    "}\n"
    "void main() {\n"
    "    vec4 f = texture(uField, vec2(vPx.x, uFb.y - vPx.y) / uFb);\n"
    "    if (max(max(f.r, f.g), max(f.b, f.a)) < 0.004) discard;\n"
    "    vec2 cp = vPx / uScale + uSeed * 97.0;\n"   // logical px: same feature size on every monitor scale
    "    vec4 n1 = nz(cp / 46.0);\n"
    "    vec4 n2 = nz(cp / 13.0 + 3.7);\n"
    "    float t = uTime;\n"
    "    if (uFire == 3) gFireHue = vPx.x / uFb.x * 0.6 + vPx.y / uFb.y * 0.3 + t * 0.05;\n"
    "    float hot = f.g < 0.5 ? f.g * 2.0 * step(0.02, f.r) : 0.0;\n"   // the white-hot front (only while fuel burns)
    "    float hp = clamp((f.g - 0.5) * 2.0, 0.0, 1.0);\n"               // heal progress: the ash blowing off
    // ragged char band: the field's soft profile pushed around by two octaves of noise
    "    float rag = (n1.x - 0.5) * 0.55 + (n2.y - 0.5) * 0.26 + (nz(cp / 4.5 + 2.2).x - 0.5) * 0.16;\n"
    "    float cv = f.a + rag * smoothstep(0.0, 0.25, f.a);\n"
    "    const float TH = 0.42;\n"
    "    float charM = smoothstep(TH - 0.035, TH + 0.04, cv);\n"
    "    float deep = smoothstep(TH, 0.8, cv);\n"
    // ember temperature of the material here (the field stores it under the same profile as the char)
    "    float e = clamp(f.b / max(f.a, 0.06), 0.0, 1.0) * smoothstep(0.02, 0.12, f.a);\n"
    // cracked crust: Voronoi seams (finer with more crack detail), wobbled so they are not polygons
    "    float cell = mix(22.0, 9.0, uCracks);\n"
    "    vec2 cq = cp / cell + (vec2(n1.y, n1.w) - 0.5) * 1.4 + (vec2(n2.x, n2.w) - 0.5) * 0.6;\n"
    "    vec2 sv = seam(cq);\n"
    // the heal: each plate turns pale ash, drifts a little on a draft and lets go at its own moment
    "    float go = 0.08 + 0.8 * sv.y;\n"
    "    float ashy = smoothstep(go - 0.30, go, hp);\n"
    "    if (ashy > 0.0) sv = seam(cq - vec2(0.55, -0.30) * ashy * ashy);\n"
    "    float gone = smoothstep(go - 0.03, go + 0.03, hp);\n"
    "    float cracks = (1.0 - smoothstep(0.03, 0.10 + 0.05 * n1.z, sv.x)) * step(0.01, uCracks);\n"
    "    float bloom = (1.0 - smoothstep(0.0, 0.32, sv.x)) * step(0.01, uCracks);\n"
    "    float intact = smoothstep(0.26, 0.42, nz(cp / 34.0 + 9.1).y);\n"   // some plates never crack
    "    cracks *= intact * smoothstep(TH + 0.01, TH + 0.10, cv);\n"
    "    bloom *= intact * smoothstep(TH + 0.01, TH + 0.10, cv);\n"
    "    float soot = smoothstep(0.06, TH, cv) * (1.0 - charM) * (1.0 - smoothstep(0.5, 1.0, hp));\n"   // soot beyond the crust
    "    charM *= 1.0 - gone;\n"
    "    cracks *= 1.0 - gone;\n"
    "    bloom *= 1.0 - gone;\n"
    // ember rim: a glowing lip along the char edge, broken up by noise
    "    float rimD = (cv - TH) / 0.07;\n"
    "    float rim = exp(-rimD * rimD * 1.2) * smoothstep(-0.6, 0.1, rimD) * smoothstep(0.6, 0.9, n2.x * 0.6 + nz(cp / 5.0).y * 0.6) * (1.0 - gone);\n"
    // smolder: ember light breathing through the seams, a slow pulse that travels along the crust
    "    float pulse = 0.60 + 0.40 * sin(t * 2.3 - (cp.x * 0.9 + cp.y * 0.5) * 0.045 + n1.w * 7.0);\n"
    "    float heat = pow(e, 0.6) * (0.5 + 0.5 * e);\n"
    "    float hotSeam = smoothstep(0.2, 0.7, n1.z + 0.3 * n2.w);\n"
    "    vec3 light = blackbody(0.18 + 0.64 * e) * (rim * 1.4 + cracks * hotSeam * 1.5 * (0.5 + 0.5 * deep) + bloom * hotSeam * 0.3 * e) * heat * pulse * 2.2;\n"
    // the burning front: flame light spilled on the wallpaper, and a white-hot line right at the front
    "    light += fireTint(vec3(1.0, 0.34, 0.07)) * f.r * 0.45;\n"
    "    float coal = smoothstep(0.3, 0.85, nz(cp / 6.5 + vec2(0.0, t * 0.7)).x * 0.7 + n2.y * 0.3);\n"   // a bed of coals, not a line
    "    light += blackbody(0.80 + 0.18 * coal) * smoothstep(0.25, 0.85, hot) * (0.25 + 1.1 * coal);\n"
    "    light += blackbody(0.70) * smoothstep(0.02, 0.4, hot) * 0.30 * (0.4 + 0.8 * coal);\n"
    // heat ripple along a hard whip (fuel beyond what a plain fast move gives): rising bands of light and shade
    "    float rip = sin(cp.y * 0.30 + cp.x * 0.07 + t * 9.0 + n1.x * 9.0) * smoothstep(0.62, 0.95, f.r) * 0.8;\n"   // <= 1.5 Hz: never a flicker

    "    light += fireTint(vec3(1.0, 0.5, 0.2)) * max(rip, 0.0) * 0.16;\n"
    // ash: as the ember dies the crust plates go gray in patches (seams stay black), then pale before they lift
    "    float ash = max((1.0 - smoothstep(0.0, 0.4, e)) * smoothstep(0.45, 0.8, n1.z) * (1.0 - cracks) * 0.7, ashy * 0.85);\n"
    "    vec3 charC = mix(vec3(0.036, 0.025, 0.020), vec3(0.20, 0.188, 0.175), ash);\n"
    "    charC *= 0.8 + 0.35 * n1.y;\n"
    "    float a = uCharDark * charM * (0.70 + 0.30 * deep);\n"
    "    a = min(1.0, a + cracks * charM * (1.0 - e) * 0.3 * uCharDark);\n"
    "    a = max(a, soot * 0.30 * uCharDark);\n"   // cold seams: darker lines
    "    float shade = max(-rip, 0.0) * 0.10;\n"
    "    o = vec4(charC * a + tone(light), min(1.0, a + shade));\n"
    "}\n";

// 3. FLAMES: Burn's grid vertex shader, marching the field instead of igniteTime().
static const char hf_grid_vs[] =
    "uniform vec4 uRect;\n"     // grid area, buffer px
    "uniform vec2 uGrid;\n"     // cells
    "uniform sampler2D uField;\n"
    "uniform float uL;\n"       // flame length, buffer px
    "uniform vec2 uCursor;\n"
    "uniform vec2 uWind;\n"     // lean near the cursor: lateral px per px of height
    "uniform float uSeed;\n"
    "uniform int uNT;\n"       // taps per vertex (fewer on chill / covered)
    "out vec2 vPx;\n"
    "out vec4 vFire;\n"         // E flame density, Eh white-hot, G light spill, S smoke
    "out float vM;\n"           // mean height above the fuel, flame lengths
    "vec4 fieldAt(vec2 p) { return textureLod(uField, vec2(p.x, uFb.y - p.y) / uFb, 0.0); }\n"
    "void main() {\n"
    "    float col = float(gl_VertexID >> 1);\n"
    "    float row = float(gl_InstanceID + (gl_VertexID & 1));\n"
    "    vec2 px = uRect.xy + vec2(col, row) / uGrid * uRect.zw;\n"
    "    vPx = px;\n"
    "    gl_Position = vec4(pxToClip(px), 0.0, 1.0);\n"
    "    float L = uL;\n"
    "    float t = uTime;\n"
    "    vec2 so = vec2(uSeed * 7.3, uSeed * 3.1);\n"
    "    float lam = 1.25 * L, A = 0.42 * L;\n"
    "    float near = exp(-length(px - uCursor) / (5.0 * L));\n"
    "    float lean = 0.30 * (nzv(vec2(t * 0.16, 1.7) + so).y - 0.5);\n"
    "    vec2 wind = uWind * near;\n"
    "    float U0 = A * nzv(vec2(px.x, px.y + 0.9 * L * t) / lam + so).x;\n"
    "    int NT = uNT;\n"
    "    float smax = 3.6 * L;\n"
    "    float E = 0.0, Eh = 0.0, G = 0.0, S = 0.0, M = 0.0, W = 0.0;\n"
    "    float Lh = 0.22 * L, Lg = 1.3 * L;\n"
    "    for (int k = 0; k < NT; k++) {\n"
    "        float u = (float(k) + 0.5) / float(NT);\n"
    "        float s = smax * u * sqrt(u);\n"
    "        float ds = smax * 1.5 * sqrt(u) / float(NT);\n"
    "        vec2 tp = px + vec2(0.0, s);\n"
    "        float U = A * nzv(vec2(tp.x, tp.y + 0.9 * L * t) / lam + so).x;\n"
    "        tp.x += U - U0 + lean * s - wind.x * s * (1.0 + 0.7 * s / L);\n"
    "        tp.y += wind.y * s;\n"
    "        vec4 f = fieldAt(tp);\n"
    "        float w = f.r * exp(-s / L) * ds / L;\n"
    "        E += w * 3.4;\n"
    "        M += w * s;\n"
    "        W += w;\n"
    "        Eh += (f.g < 0.5 ? f.g * 2.0 : 0.0) * step(0.01, f.r) * exp(-s / Lh) * ds / Lh;\n"
    "        G += f.r * exp(-s / Lg) * ds / Lg;\n"
    "        float ks = smoothstep(0.1 * L, 1.0 * L, s) * exp(-s / (2.2 * L));\n"
    "        S += f.b * f.a * ks * ds / L;\n"
    "    }\n"
    "    vFire = vec4(E, Eh, G, S);\n"
    "    vM = W > 1e-5 ? M / W / L : 2.0;\n"
    "}\n";
// drip/effect/glsl/flames_front.frag, the trail's flames (same carving, temperature and tone map)
static const char hf_flames_fs[] =
    "uniform float uL;\n"
    "uniform float uSeed;\n"
    "uniform float uFlameI;\n"
    "uniform float uSmoke;\n"
    "in vec2 vPx;\n"
    "in vec4 vFire;\n"
    "in float vM;\n"
    "out vec4 o;\n"
    "float flameNoise(vec2 q, float hg, float t, float sc, float spd, vec2 so) {\n"
    "    q /= sc;\n"
    "    float y = max(q.y, -0.5);\n"
    "    float Y = 2.0 * (sqrt(1.0 + y) - 1.0);\n"
    "    vec4 w = nz(vec2(q.x * 0.6, Y * 0.5 - t * 0.9 * spd) + so);\n"
    "    float x = q.x + (w.x - 0.5) * (0.18 + 0.9 * hg);\n"
    "    vec4 a = nz(vec2(x * 2.1, Y * 0.95 - t * 2.6 * spd) + so.yx);\n"
    "    vec4 b = nz(vec2(x * 6.0, Y * 3.4 - t * 7.0 * spd) + so * 1.7);\n"
    "    float ridge = 1.0 - abs(2.0 * a.w - 1.0);\n"
    "    return clamp(0.5 * a.z + 0.3 * ridge * ridge + 0.2 * b.y, 0.0, 1.0);\n"
    "}\n"
    "void main() {\n"
    "    float E = vFire.x * uFlameI, Eh = vFire.y, G = vFire.z;\n"
    "    float S = vFire.w * uSmoke;\n"
    "    if (E + G + Eh + S < 0.002) discard;\n"
    "    float L = uL;\n"
    "    if (uFire == 3) gFireHue = vPx.x / uFb.x * 0.6 + vPx.y / uFb.y * 0.3 + uTime * 0.12;\n"
    "    vec2 q = vec2(vPx.x, uFb.y - vPx.y) / L;\n"
    "    float t = uTime;\n"
    "    float pulse = 1.0 + 0.10 * sin(t * 9.1 + uSeed) * sin(t * 3.3 + 1.7 * uSeed) + 0.06 * sin(t * 16.7 + 2.3 * uSeed);\n"
    "    float e = 1.0 - exp(-5.5 * E * pulse);\n"
    "    float hvar = 0.55 + 0.9 * nz(vec2(vPx.x / (2.4 * L), uTime * 0.25) + vec2(uSeed, 5.0)).y;\n"   // varied heights along the trail
    "    float hs = (0.22 + 1.9 * min(E, 3.0) / 3.0) * hvar;\n"   // taller where it burns hardest (right behind the head)
    "    float hg = smoothstep(0.0, 1.4 * hs, vM);\n"
    "    vec2 s1 = vec2(uSeed * 5.1, 2.3), s2 = vec2(1.9, uSeed * 4.7);\n"
    "    float n1 = flameNoise(q, hg, t, 1.6, 0.8, s1);\n"
    "    float n2 = flameNoise(q, hg, t, 0.75, 1.3, s2);\n"
    "    float n = 0.62 * n1 + 0.38 * n2;\n"
    "    float need = mix(0.22, 0.80, hg) + (nz(vec2(vPx.x / (0.9 * L), (uFb.y - vPx.y) / (0.7 * L) - uTime * 1.8)).z - 0.5) * 0.34 * hg;\n"
    "    float body = e * (0.22 + 1.45 * n * n * 1.3) - need;\n"
    "    float D = smoothstep(0.0, 0.42, body);\n"
    "    float edge = smoothstep(0.0, 0.08, body) - D;\n"
    "    float hot = min(Eh, 1.2);\n"
    "    float temp = 0.24 + 0.30 * D * (1.0 - 0.7 * hg) + 0.12 * n2 * (1.0 - hg) + 0.32 * hot * (1.0 - hg) * D;\n"
    "    temp = clamp(temp, 0.0, 1.0);\n"
    "    float lum = D * (0.55 + 0.6 * n) + 0.25 * edge;\n"
    "    vec3 hdr = blackbody(temp) * lum * 0.85;\n"
    "    hdr += fireTint(vec3(1.0, 0.32, 0.06)) * G * 0.22 * pulse;\n"
    "    vec3 col = tone(hdr);\n"
    "    float a = D * mix(0.5, 0.06, hg);\n"
    // smoke off the smoldering crust (drip's flames_back.frag), composited under the flame in the same pass
    "    if (S > 0.002) {\n"
    "        vec2 fp = vec2(vPx.x, uFb.y - vPx.y) / (0.7 * L);\n"
    "        vec2 so = vec2(uSeed * 3.3, 1.1);\n"
    "        vec4 w = nz(fp * 0.3 + vec2(0.0, -t * 0.25) + so);\n"
    "        vec2 qq = fp + (w.xy - 0.5) * 2.0;\n"
    "        float sn = nz(qq * 0.5 + vec2(0.0, -t * 0.5)).z * 0.6 + nz(qq * 1.2 + vec2(0.0, -t * 0.8) + so.yx).w * 0.4;\n"
    "        float sa = smoothstep(0.30, 0.8, S * (0.4 + 1.2 * sn)) * 0.40;\n"
    "        col += vec3(0.075, 0.06, 0.052) * sa * (1.0 - a);\n"
    "        a += sa * (1.0 - a);\n"
    "    }\n"
    "    o = vec4(col, a);\n"
    "}\n";
// 4. PARTICLES: sparks and embers, streaked along their velocity (motion blur), additive.
static const char hf_part_vs[] =
    "layout(location = 1) in vec4 aA;\n"   // x, y, vx, vy (buffer px, px/s)
    "layout(location = 2) in vec4 aB;\n"   // radius (buffer px), temperature, brightness, streak seconds
    "out vec2 vL;\n"                       // local: along (px, 0 = head, + = back along the streak), across (px)
    "out vec4 vB;\n"
    "out float vLen;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
    "    float sp = length(aA.zw);\n"
    "    vec2 dir = sp > 1e-3 ? aA.zw / sp : vec2(0.0, -1.0);\n"
    "    vec2 nrm = vec2(-dir.y, dir.x);\n"
    "    float len = min(sp * aB.w, (aB.y >= 2.0 ? 60.0 : 16.0) * uScale);\n"
    "    float r = aB.x * 3.0;\n"               // halo
    "    float along = mix(-r, len + r, c.x);\n"
    "    float across = mix(-r, r, c.y);\n"
    "    vL = vec2(along, across);\n"
    "    vB = aB;\n"
    "    vLen = len;\n"
    "    gl_Position = vec4(pxToClip(aA.xy - dir * along + nrm * across), 0.0, 1.0);\n"
    "}\n";
static const char hf_part_fs[] =
    "in vec2 vL;\n"
    "in vec4 vB;\n"
    "in float vLen;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    float k = clamp(vL.x / max(vLen, 1e-3), 0.0, 1.0);\n"
    "    float d = length(vec2(vL.x - clamp(vL.x, 0.0, vLen), vL.y));\n"
    "    float r = vB.x;\n"
    "    float core = exp(-d * d / (r * r) * 1.3);\n"
    "    float halo = exp(-d / r * 1.1) * 0.22;\n"
    "    float tail = mix(1.0, 0.25, k);\n"     // brighter head
    "    if (vB.y < 0.0) { float a = core * vB.z * 0.75; o = vec4(vec3(0.30, 0.285, 0.27) * a, a); return; }\n"
    // a wisp: a small soft tuft of flame peeled off the plume, a little taller than wide along its drift
    "    if (vB.y >= 2.0) {\n"
    "        vec2 q = vec2(vL.x / (1.7 * r), vL.y / r);\n"
    "        float dn = exp(-dot(q, q) * 1.3);\n"
    "        vec4 nn = nz(vec2(vL.y / (2.2 * r), vL.x / (2.2 * r) + uTime * 1.6) + vB.w * 97.0);\n"
    "        dn = clamp(dn * (0.45 + 0.9 * nn.z) - 0.06, 0.0, 1.0);\n"
    "        float tp = vB.y - 2.0;\n"
    "        vec3 hw = blackbody(tp * (0.8 + 0.25 * dn)) * dn * vB.z * 1.1;\n"
    "        o = vec4(tone(hw), dn * vB.z * 0.10);\n"
    "        return;\n"
    "    }\n"
    "    vec3 hdr = blackbody(vB.y) * (core * 2.2 + halo) * vB.z * tail;\n"
    "    o = vec4(tone(hdr), 0.0);\n"
    "}\n";

// 5. FIRE: the whole arrow burns. Flame gas is emitted from an approximate arrow silhouette and carried by the air
// (buoyancy, turbulence, barely any of the pointer's own velocity): moving shears it back by age and height, a stop
// lets the old gas burn out where it is while new gas rises straight up. No hinge, no spring.
// 5a. GAS: each parcel is a soft elongated puff added into a half-resolution density buffer (r: density, g: heat).
static const char hf_gas_vs[] =
    "layout(location = 1) in vec4 aA;\n"   // x, y, dir x, dir y (buffer px)
    "layout(location = 2) in vec4 aB;\n"   // length, width (px), density, heat
    "out vec2 vQ;\n"
    "out vec2 vDH;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)) * 2.0 - 1.0;\n"
    "    vec2 d = aA.zw, n = vec2(-d.y, d.x);\n"
    "    vQ = c * 1.6;\n"
    "    vDH = aB.zw;\n"
    "    gl_Position = vec4(pxToClip(aA.xy + d * c.y * aB.x * 1.6 + n * c.x * aB.y * 1.6), 0.0, 1.0);\n"
    "}\n";
static const char hf_gas_fs[] =
    "in vec2 vQ;\n"
    "in vec2 vDH;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    float g = exp(-dot(vQ, vQ) * 1.6);\n"
    "    o = vec4(vDH.x * g, vDH.y * g, 0.0, 0.0);\n"
    "}\n";
// 5b. FIRE composite (full res over the fire's box): density -> light and temperature (white-yellow where it stacks
// and is young, orange body, see-through red where it thins), turbulence rising through it (the feathers' ruffle and
// the ripples running base to tip), the hot heart behind the arrow's body, and the pilot ember along its outline.
static const char hf_fire_fs[] =
    "uniform sampler2D uGas;\n"
    "uniform sampler2D uShape;\n"  // the cursor's shape, 64x64: r = alpha mask, g = signed distance (0.5 = edge, 1/32 per texel)
    "uniform vec2 uShapeO;\n"     // hotspot, buffer px
    "uniform vec2 uShapeHot;\n"   // hotspot, texels
    "uniform float uBpt;\n"       // buffer px per texel
    "uniform vec3 uHeart;\n"      // the shape's center of mass (buffer px) and size (px): the fire's heart
    "uniform float uFlicker;\n"
    "uniform float uFeather;\n"
    "uniform float uRuffle;\n"
    "uniform float uFlare;\n"
    "uniform float uPilot;\n"
    "uniform float uAlpha;\n"
    "uniform float uSeed;\n"
    "uniform float uFront;\n"    // 0: the back share; > 0: the front share at this opacity
    "uniform float uClear;\n"    // 0..1: moving clears the front fire off the cursor and its leading edge
    "uniform float uHaze;\n"     // the drawn shimmer (small once real heat distortion is on)
    "in vec2 vPx;\n"
    "out vec4 o;\n"
    // signed distance to the cursor's silhouette in buffer px (positive outside), from the shape's distance field
    "float sdShape(vec2 px) {\n"
    "    vec2 tc = (px - uShapeO) / uBpt + uShapeHot;\n"
    "    vec2 q = clamp(tc, vec2(0.5), vec2(63.5));\n"
    "    float d = (texture(uShape, q / 64.0).g - 0.5) * 32.0;\n"
    "    return (d + length(tc - q)) * uBpt;\n"
    "}\n"
    "void main() {\n"
    "    vec4 gs = texture(uGas, vec2(vPx.x, uFb.y - vPx.y) / uFb);\n"
    "    if (uFire == 3) gFireHue = 0.15 + uTime * 0.04;\n"
    "    float D = gs.r, heat = gs.g;\n"
    "    vec2 cp = vPx / uScale + uSeed * 57.0;\n"
    "    float fq = mix(0.75, 1.5, uFeather);\n"
    "    float sp = 1.0 + 1.2 * uRuffle;\n"
    // turbulence rising through the gas: broad tongues, fine barbs, ripples traveling base to tip
    "    vec4 n1 = nz(vec2(cp.x / 11.0 * fq, cp.y / 26.0 * fq + uTime * 1.9 * sp));\n"
    "    vec4 n2 = nz(vec2(cp.x / 4.5 * fq + (n1.x - 0.5) * 1.4, cp.y / 11.0 * fq + uTime * 3.4 * sp) + 3.1);\n"
    "    float ridge = 1.0 - abs(2.0 * n1.w - 1.0);\n"
    "    float tex = 0.22 + 0.70 * n1.z + 0.55 * ridge * ridge + 0.45 * (n2.y - 0.5) * (0.7 + uRuffle);\n"
    "    D *= mix(1.0, max(tex, 0.0), (0.72 + 0.25 * uFlicker) * (1.0 - 0.55 * uClear));\n"   // moving: continuous tongues, not spots
    // the hot heart behind the arrow's body (not at the tip)
    "    vec2 hq = (vPx - uHeart.xy) / (uHeart.z * vec2(0.85, 1.0));\n"
    "    float heart = exp(-dot(hq, hq)) * (1.0 - uPilot) * uAlpha * step(uFront, 0.0);\n"
    "    D += heart * 0.9;\n"
    "    float sdw = sdShape(vPx) / uScale;\n"
    "    D += exp(-max(sdw, 0.0) / 3.0) * smoothstep(-6.0, 0.0, sdw) * 0.35 * (0.5 + n1.y) * (1.0 - uPilot) * uAlpha * step(uFront, 0.0);\n"   // the outline burns
    "    float dens = 1.0 - exp(-D * 0.95);\n"
    "    float temp = 0.15 + 0.58 * dens + 0.14 * min(heat, 1.2) + 0.12 * heart + 0.05 * uFlare;\n"
    "    vec3 hdr = blackbody(temp) * dens * (0.9 + 0.6 * dens) * 1.4;\n"
    // pilot: the arrow's outline smolders
    "    float sd = sdShape(vPx) / uScale;\n"   // logical px from the silhouette
    "    float rim = (exp(-abs(sd - 2.5) / 2.5) + 0.6 * exp(-max(sd, 0.0) / 7.0)) * step(-1.0, sd);\n"   // just outside the arrow (its own outline covers the edge)

    "    float pulse = 0.75 + 0.25 * sin(uTime * 1.4 + (cp.x + cp.y) * 0.12 + n1.x * 3.0);\n"
    "    hdr += blackbody(0.46 + 0.10 * n1.x) * rim * pulse * uPilot * 0.9 * step(uFront, 0.0);\n"
    "    if (uFront > 0.0) {\n"   // in front of the cursor: legible by structure (tongues with gaps), not by dimness
    "        float dh = length(vPx - uShapeO) / uScale;\n"                        // logical px from the hotspot
    "        float hot = mix(0.25, 1.0, smoothstep(3.0, 11.0, dh));\n"             // a pocket kept clear at the hotspot
    "        float clear = 1.0 - uClear * exp(-max(sdw, 0.0) / 16.0);\n"           // moving: the cursor and its edge clear
    "        float over = smoothstep(2.0, -2.0, sdw);\n"                           // over the cursor's body
    // rising tongues: about half the body shows through at any instant, always changing
    "        float tn = nz(vec2(cp.x / 8.0 + (n1.x - 0.5) * 0.8, cp.y / 34.0 + uTime * 1.1)).z;\n"
    "        float tongue = smoothstep(0.44, 0.56, tn + (n2.y - 0.5) * 0.25);\n"
    "        float edge = smoothstep(3.5, 1.0, abs(sdw));\n"                       // its bright outline stays traceable
    "        float amt = min(uFront * 1.7, 1.0);\n"
    "        float gate = mix(1.0, mix(0.72 + 0.28 * tongue, 1.0, max(uFront - 0.75, 0.0) * 3.2), over) * (1.0 - 0.55 * edge * over);\n"
    "        float k = amt * hot * clear * gate;\n"
    "        float fd = 1.0 - exp(-D * 1.5);\n"                                    // front gas reads hotter: yellow-orange tongues
    "        vec3 fh = blackbody(0.20 + 0.60 * fd + 0.12 * min(heat, 1.2)) * fd * (0.9 + 0.6 * fd) * 1.4;\n"
    "        o = vec4(tone(fh) * k * mix(1.0, 0.85, over), min(fd * 0.9, mix(0.72, 0.58, over)) * k);\n"   // a little lighter over the body: any cursor stays readable
    "        return;\n"
    "    }\n"
    // heat haze in the hot air around the fire: faint rising bands of light and shade (a layer cannot refract what it
    // does not see; real refraction needs the compositor, see fluid/REQUESTS.md)
    "    float haze = smoothstep(0.004, 0.10, gs.r) * (1.0 - smoothstep(0.25, 0.9, gs.r)) * uAlpha * uHaze;\n"
    "    float rip = sin(cp.y * 0.30 + uTime * 4.0 + (n1.x - 0.5) * 5.0 + cp.x * 0.05) * haze;\n"
    "    hdr += fireTint(vec3(1.0, 0.55, 0.2)) * max(rip, 0.0) * 0.07;\n"
    "    o = vec4(tone(hdr), dens * 0.18 + max(-rip, 0.0) * 0.05);\n"
    "}\n";

// 7. HEAT: the offsets for draw_distort (fluid/EFFECTS.md). uGas.r holds a blurred heat field (the hot air above and
// around the fire, built from the gas); the offset is that heat times a smooth, slowly rising noise vector. Written
// absolutely (no blending), exactly neutral where there is no heat.
static const char hf_heat_fs[] =
    "uniform sampler2D uGas;\n"
    "uniform float uAmp;\n"     // logical px at full heat
    "uniform vec2 uCenter;\n"   // the fire's heart, buffer px
    "uniform float uRadius;\n"  // the aura's radius, buffer px (0 = none)
    "uniform float uAura;\n"    // the aura's strength against the column (fades with the fire)
    "uniform float uOver;\n"    // blue: 0 = only under the windows .. 0.5 = everything but the cursor (never more: 1 bends the cursor)
    "uniform float uSeed;\n"
    "in vec2 vPx;\n"
    "out vec4 o;\n"
    "vec2 lo(vec2 c) { return textureLod(uNoise, c * 0.125, 3.0).xy - 0.5; }\n"   // the blurred mip: no fine octaves (static)
    "void main() {\n"
    "    float h = texture(uGas, vec2(vPx.x, uFb.y - vPx.y) / uFb).r;\n"
    "    h = 1.0 - exp(-h * 1.2);\n"
    "    h = h * h * (3.0 - 2.0 * h);\n"
    "    vec2 cp = vPx / uScale + uSeed * 41.0;\n"
    // the column: ripples rising at about 50 px/s with a 50 px wavelength (about 1 Hz), a slower broad wobble under them
    "    vec2 n = lo(vec2(cp.x / 70.0, cp.y / 50.0 + uTime * 1.0)) * 1.3 + lo(vec2(cp.x / 150.0 + 3.0, cp.y / 120.0 + uTime * 0.45)) * 0.7;\n"   // within about +-1
    "    vec2 off = vec2(n.x, n.y * 0.55) * h;\n"                              // mostly sideways: rising air wavers
    // the aura: shimmer in every direction, like air over hot ground, rippling slowly outward; strongest near the
    // fire, exactly nothing at the radius
    "    vec2 d = vPx - uCenter;\n"
    "    float r = length(d);\n"
    "    if (uRadius > 1.0 && r < uRadius) {\n"
    "        float fall = 1.0 - smoothstep(0.15, 1.0, r / uRadius);\n"
    "        vec2 dir = d / max(r, 1.0);\n"
    "        float rl = r / uScale;\n"
    // drifting outward along the radius only (about 30 px/s). The direction enters as a bounded coordinate, never
    // multiplied by time: direction * time decorrelates neighboring pixels near the center and reads as static.
    "        float adv = rl / 80.0 - uTime * 0.38;\n"
    "        vec2 m = vec2(lo(vec2(dir.x * 1.1 + 3.0, adv)).x + lo(vec2(dir.y * 1.1 - 5.0, adv + 0.37)).y,\n"
    "                      lo(vec2(dir.y * 1.1 + 9.0, adv + 0.71)).x + lo(vec2(dir.x * 1.1 - 2.0, adv + 0.19)).y) * 1.5;\n"
    "        fall *= smoothstep(8.0, 34.0, rl);\n"                             // nothing right at the center
    "        float ring = 0.75 + 0.25 * sin(rl / 26.0 * 6.2832 - uTime * 4.2);\n"   // slow rings moving out, about 0.7 Hz
    "        off += (m + dir * m.x * 0.5) * fall * ring * uAura * (1.0 - 0.6 * h);\n"
    "    }\n"
    "    off *= uAmp;\n"
    "    vec2 enc = clamp(vec2(128.0) + off / 24.0 * 127.0, 0.0, 255.0) / 255.0;\n"
    "    if (dot(off, off) < 0.01) enc = vec2(128.0 / 255.0);\n"
    // blue follows the offset: nothing where nothing is bent, ramping in over the first px, so the strip has no hard
    // edge of its own (it used to be constant over whole 64 px tiles)
    "    o = vec4(enc, uOver * smoothstep(0.1, 1.2, length(off)), 1.0);\n"
    "}\n";

// 6. GLOW: the warm light the flame throws on the wallpaper: amber, bright at the center, a long soft falloff to
// about three flame heights, breathing with the flicker. Its own cheap quad (the flame's quad stays small).
static const char hf_glow_fs[] =
    "uniform vec2 uBase;\n"
    "uniform float uH;\n"
    "uniform float uGlowR;\n"
    "uniform float uGlow;\n"
    "uniform float uFlare;\n"
    "uniform float uPilot;\n"
    "uniform float uFlicker;\n"
    "uniform float uSpeed;\n"
    "uniform float uStretch;\n"
    "uniform float uAlpha;\n"
    "uniform float uSeed;\n"
    "in vec2 vPx;\n"
    "out vec4 o;\n"
    "void main() {\n"
    "    float t = uTime * uSpeed;\n"
    "    if (uFire == 3) gFireHue = 0.15 + uTime * 0.04;\n"
    "    float breathe = 1.0 + 0.05 * sin(t * 1.3 + uSeed * 6.0);\n"
    "    float fl = nzv(vec2(t * 0.16, 0.3) + vec2(uSeed * 9.1, 4.2)).x;\n"
    "    vec3 warmC = mix(vec3(1.0, 0.60, 0.17), vec3(1.0, 0.44, 0.08), uWarmth);\n"
    "    vec2 g = vPx - (uBase - vec2(0.0, 0.45 * uH * (1.0 - uPilot)));\n"
    "    float gr = length(g) / max(uGlowR, 1.0);\n"
    "    float pool = (0.55 * exp(-gr * 3.4) + 0.65 * exp(-gr * gr * 14.0)) * (1.0 - smoothstep(0.75, 1.0, gr));\n"
    "    float gl = uGlow * mix(1.0, 0.30, uPilot) * breathe * (1.0 + 0.12 * uFlicker * (fl - 0.5) * 2.0) * (1.0 + 0.35 * uFlare) / (1.0 + 0.5 * uStretch);\n"
    "    o = vec4(1.0 - exp(-fireTint(warmC) * pool * gl * 1.05), 0.0) * uAlpha;\n"
    "}\n";

// ------------------------------------------------------------------------------------------------ state
#define HF_PTS 4096
#define HF_PARTS 1536
#define HF_TILE 64

struct hf_bounds {
    float x0, y0, x1, y1;
    bool valid;
};

static void hf_bound(struct hf_bounds *b, float x0, float y0, float x1, float y1) {
    if (b->valid) {
        b->x0 = fminf(b->x0, x0);
        b->y0 = fminf(b->y0, y0);
        b->x1 = fmaxf(b->x1, x1);
        b->y1 = fmaxf(b->y1, y1);
    } else
        *b = (struct hf_bounds){x0, y0, x1, y1, true};
}

static void hf_bound_gas(struct hf_bounds *b, const float *v) {
    // hf_gas_vs expands the rotated puff by 1.6. The composite samples its half-resolution target linearly.
    float x = 1.6f * (fabsf(v[2]) * v[4] + fabsf(v[3]) * v[5]) + 3;
    float y = 1.6f * (fabsf(v[3]) * v[4] + fabsf(v[2]) * v[5]) + 3;
    hf_bound(b, v[0] - x, v[1] - y, v[0] + x, v[1] + y);
}

static bool hf_bound_pixels(const struct hf_bounds *b, const struct fx_input *in, int rect[4]) {
    if (!b->valid) return false;
    int x0 = (int)fmaxf(0, floorf(b->x0)), y0 = (int)fmaxf(0, floorf(b->y0));
    int x1 = (int)fminf(in->bw, ceilf(b->x1)), y1 = (int)fminf(in->bh, ceilf(b->y1));
    if (x1 <= x0 || y1 <= y0) return false;
    rect[0] = x0; rect[1] = y0; rect[2] = x1 - x0; rect[3] = y1 - y0;
    return true;
}

static unsigned hf_live_outputs;

#include "hellfire_cursor.h"
#define HF_SHAPE 64
#define HF_EDGE_MAX 600
#define HF_IN_MAX 1200
struct hf_shape {
    float img_h, tex_img;        // the image's height (px) and image px per texel
    float hot_x, hot_y;          // hotspot, texels
    float cx, cy, rad;           // center of mass and size (texels)
    float bx0, by0, bx1, by1;    // mask bounds (texels)
    int ne, ni;
    unsigned char ex[HF_EDGE_MAX], ey[HF_EDGE_MAX], ix[HF_IN_MAX], iy[HF_IN_MAX];
    float enx[HF_EDGE_MAX], eny[HF_EDGE_MAX], ew[HF_EDGE_MAX], ewsum;
};


struct hf_pt { float x, y; double t; float I, W, r, gust; };
enum { HF_SPARK, HF_EMBER, HF_FLASH, HF_ASH, HF_WISP, HF_GAS };
struct hf_part { double t0; float x, y, vx, vy, life, size, temp, cool, grav, drag, wob, seed, spin, tilt, tiltv, drift, asp, grow, curlv; bool ember, front, rag; int kind; };
// The fill: a ribbon of soft round blobs laid along the recent path (one every few px), rising and swelling as they
// burn out. It carries the mass of the fire in motion; the puffs carry the detail.
#define HF_FILL 640
struct hf_fill { float x, y, r; double t; float life; };

struct hellfire {
    GLuint noise, field_tex, field_fbo, grid_vao, inst_vao, inst_vbo;
    GLuint p_field, p_ground, p_flames, p_part, p_gas, p_fire, p_glow, p_heat;
    int fw, fh, bw, bh;
    float seed;
    unsigned rng;
    // path
    struct hf_pt pts[HF_PTS];
    int head, count;               // ring: newest at head - 1
    float hx[3], hy[3];            // last pointer samples (spline), buffer px
    int nh;
    float I_last, W_last;          // scorch / wake intensity at the last emitted point
    float arc;                     // path length so far (logical px): gusts along the trail
    double last_emit_t, last_flash;
    // pointer dynamics (buffer px/s)
    float vx, vy, speed, accel;
    double t_prev;
    // torch
    float gas_acc;                       // fire gas parcels owed
    struct hf_fill fill[HF_FILL];
    int fill_head, fill_n;
    float fill_x, fill_y, fill_left;     // where the ribbon last laid a blob, px of path owed
    bool fill_on;
    float turn_rate, turn_sign, spark_acc;          // how fast the direction of travel turns (rad/s, smoothed)
    struct hf_shape shape, shape_old;    // the cursor the fire wraps (and the one before, while emission crossfades)
    GLuint shape_tex;
    float cur_lh, old_lh;                // the cursor image's height on screen, logical px (0 = the pointer_size setting)
    float xfade;                         // 0..1: emission moves from the old shape to the new one over 0.15 s
    unsigned cur_serial;                 // the feed record the shape was built from (0 = the baked arrow)
    bool feed_shape, was_visible, front_on;
    float tilt_target;                   // the lean of fresh gas now (radians, + = tips toward +x)
    GLuint gas_tex, gas_fbo;             // half-resolution density buffer
    int gw, gh;
    bool gas_empty;                     // the shared density target is already clear
    float ang, ruffle;                   // direction of travel, current ruffle (0..1)
    float wisp_acc;
    float flare, alpha, pilot, puff;
    bool pilot_on;
    struct fx_pass pass;
    float ember_acc;
    // particles
    struct hf_part parts[HF_PARTS];
    int nparts;
    // damage
    int tw, th;
    unsigned char *tiles, *prev_tiles, *fire_tiles;
    struct hf_bounds frame, previous_frame, trail, previous_trail, front, heat;
    bool live;
    float *inst;                   // instance scratch (8 floats per instance)
    int inst_cap;
};
static void hf_set_cursor_shape(struct hellfire *s, const unsigned char *rgba, int w, int h, int hot_x, int hot_y);
static void hf_set_baked_shape(struct hellfire *s);

static float hf_rand(struct hellfire *s) {
    s->rng ^= s->rng << 13;
    s->rng ^= s->rng >> 17;
    s->rng ^= s->rng << 5;
    return (s->rng & 0xffffff) / (float)0x1000000;
}

// ---- drip/effect/passes/flames.cpp makeNoiseTexture(), in C (same hash, octaves and normalization)
static uint32_t hf_hashU(uint32_t x, uint32_t y, uint32_t s) {
    uint32_t h = x * 0x8da6b343u ^ y * 0xd8163841u ^ s * 0xcb1ab31fu;
    h ^= h >> 15;
    h *= 0x2c1b3c6du;
    h ^= h >> 12;
    h *= 0x297a2d39u;
    h ^= h >> 15;
    return h;
}
#define HF_NOISE 256
static void hf_perlin_octave(float *dst, int period, uint32_t seed, float amp) {
    float *gx = malloc(sizeof(float) * period * period), *gy = malloc(sizeof(float) * period * period);
    for (int j = 0; j < period; j++)
        for (int i = 0; i < period; i++) {
            float a = (hf_hashU(i, j, seed) & 0xffffu) * (6.2831853f / 65536.f);
            gx[j * period + i] = cosf(a);
            gy[j * period + i] = sinf(a);
        }
    const float cell = (float)HF_NOISE / period;
    for (int y = 0; y < HF_NOISE; y++) {
        float fy = (y + 0.5f) / cell;
        int y0 = (int)fy;
        float ty = fy - y0;
        int y1 = (y0 + 1) % period;
        y0 %= period;
        float v = ty * ty * ty * (ty * (ty * 6.f - 15.f) + 10.f);
        for (int x = 0; x < HF_NOISE; x++) {
            float fx = (x + 0.5f) / cell;
            int x0 = (int)fx;
            float tx = fx - x0;
            int x1 = (x0 + 1) % period;
            x0 %= period;
            float u = tx * tx * tx * (tx * (tx * 6.f - 15.f) + 10.f);
            float n00 = gx[y0 * period + x0] * tx + gy[y0 * period + x0] * ty;
            float n10 = gx[y0 * period + x1] * (tx - 1.f) + gy[y0 * period + x1] * ty;
            float n01 = gx[y1 * period + x0] * tx + gy[y1 * period + x0] * (ty - 1.f);
            float n11 = gx[y1 * period + x1] * (tx - 1.f) + gy[y1 * period + x1] * (ty - 1.f);
            float a = n00 + (n10 - n00) * u, b = n01 + (n11 - n01) * u;
            dst[y * HF_NOISE + x] += amp * (a + (b - a) * v);
        }
    }
    free(gx);
    free(gy);
}
static GLuint hf_noise_texture(void) {  // always the same picture: made once, kept for the daemon's life
    static GLuint kept;
    if (kept) return kept;
    unsigned char *rgba = malloc(HF_NOISE * HF_NOISE * 4);
    float *ch = malloc(sizeof(float) * HF_NOISE * HF_NOISE);
    for (int c = 0; c < 4; c++) {
        memset(ch, 0, sizeof(float) * HF_NOISE * HF_NOISE);
        hf_perlin_octave(ch, 8, 101u + 7919u * c, 1.0f);
        hf_perlin_octave(ch, 16, 202u + 7919u * c, 0.5f);
        hf_perlin_octave(ch, 32, 303u + 7919u * c, 0.25f);
        double mean = 0, var = 0;
        for (int i = 0; i < HF_NOISE * HF_NOISE; i++) mean += ch[i];
        mean /= HF_NOISE * HF_NOISE;
        for (int i = 0; i < HF_NOISE * HF_NOISE; i++) var += (ch[i] - mean) * (ch[i] - mean);
        float sd = (float)sqrt(var / (HF_NOISE * HF_NOISE));
        for (int i = 0; i < HF_NOISE * HF_NOISE; i++) {
            float v = 0.5f + (ch[i] - (float)mean) / (5.f * sd);
            v = v < 0.f ? 0.f : (v > 1.f ? 1.f : v);
            rgba[i * 4 + c] = (unsigned char)(v * 255.f + 0.5f);
        }
    }
    GLuint t = 0;
    glGenTextures(1, &t);
    glBindTexture(GL_TEXTURE_2D, t);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, HF_NOISE, HF_NOISE, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glGenerateMipmap(GL_TEXTURE_2D);
    glBindTexture(GL_TEXTURE_2D, 0);
    free(rgba);
    free(ch);
    return kept = t;
}

// Compile without exiting on error (create() returns NULL and the plasma takes over).
static GLuint hf_stage(GLenum type, const char *body) {
    size_t n = strlen(hf_common_src) + strlen(body) + 1;
    char *src = malloc(n);
    snprintf(src, n, "%s%s", hf_common_src, body);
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
        fprintf(stderr, "cursor-fluid: hellfire shader: %s\n", log);
        glDeleteShader(s);
        return 0;
    }
    return s;
}
static GLuint hf_link(const char *vs_body, const char *fs_body) {
    GLuint kept = fx_program_kept(vs_body, fs_body);
    if (kept) return kept;
    GLuint vs = hf_stage(GL_VERTEX_SHADER, vs_body), fs = vs ? hf_stage(GL_FRAGMENT_SHADER, fs_body) : 0;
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
        fprintf(stderr, "cursor-fluid: hellfire link: %s\n", log);
        glDeleteProgram(p);
        return 0;
    }
    glUseProgram(p);
    GLint l;
    if ((l = glGetUniformLocation(p, "uNoise")) >= 0) glUniform1i(l, 0);
    if ((l = glGetUniformLocation(p, "uField")) >= 0) glUniform1i(l, 1);
    if ((l = glGetUniformLocation(p, "uGas")) >= 0) glUniform1i(l, 2);
    if ((l = glGetUniformLocation(p, "uShape")) >= 0) glUniform1i(l, 3);
    return fx_program_keep(vs_body, fs_body, p);
}

static void hellfire_destroy(void *st) {
    struct hellfire *s = st;
    if (!s) return;
    if (s->live) hf_live_outputs--;
    if (s->gas_tex) glDeleteTextures(1, &s->gas_tex);
    if (s->shape_tex) glDeleteTextures(1, &s->shape_tex);
    if (s->gas_fbo) glDeleteFramebuffers(1, &s->gas_fbo);
    if (s->field_tex) glDeleteTextures(1, &s->field_tex);
    if (s->field_fbo) glDeleteFramebuffers(1, &s->field_fbo);
    if (s->inst_vbo) glDeleteBuffers(1, &s->inst_vbo);
    if (s->inst_vao) glDeleteVertexArrays(1, &s->inst_vao);
    if (s->grid_vao) glDeleteVertexArrays(1, &s->grid_vao);
    free(s->tiles);
    free(s->fire_tiles);
    free(s->prev_tiles);
    free(s->inst);
    free(s);
}

static void *hellfire_create(const struct fx_input *in) {
    struct hellfire *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->bw = in->bw;
    s->bh = in->bh;
    s->rng = 0x9e3779b9u ^ (unsigned)rand();
    if (!s->rng) s->rng = 1;
    s->seed = hf_rand(s);
    s->p_field = hf_link(hf_field_vs, hf_field_fs);
    s->p_ground = hf_link(hf_tile_vs, hf_ground_fs);
    s->p_flames = hf_link(hf_grid_vs, hf_flames_fs);
    s->p_part = hf_link(hf_part_vs, hf_part_fs);
    s->p_gas = hf_link(hf_gas_vs, hf_gas_fs);
    s->p_fire = hf_link(hf_tile_vs, hf_fire_fs);
    s->p_heat = hf_link(hf_tile_vs, hf_heat_fs);
    s->p_glow = hf_link(hf_tile_vs, hf_glow_fs);
    if (!s->p_field || !s->p_ground || !s->p_flames || !s->p_part || !s->p_gas || !s->p_fire || !s->p_glow || !s->p_heat) {
        hellfire_destroy(s);
        return NULL;
    }
    s->noise = hf_noise_texture();
    s->fw = (in->bw + 3) / 4;
    s->fh = (in->bh + 3) / 4;
    glGenTextures(1, &s->field_tex);
    glBindTexture(GL_TEXTURE_2D, s->field_tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, s->fw, s->fh, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glBindTexture(GL_TEXTURE_2D, 0);
    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glGenFramebuffers(1, &s->field_fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, s->field_fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, s->field_tex, 0);
    bool ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    if (ok) {
        glViewport(0, 0, s->fw, s->fh);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
    }
    if (ok) {   // the fire's gas buffer: half resolution, half float (additive density)
        s->gw = (in->bw + 1) / 2;
        s->gh = (in->bh + 1) / 2;
        glGenTextures(1, &s->gas_tex);
        glBindTexture(GL_TEXTURE_2D, s->gas_tex);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA16F, s->gw, s->gh, 0, GL_RGBA, GL_HALF_FLOAT, NULL);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glBindTexture(GL_TEXTURE_2D, 0);
        glGenFramebuffers(1, &s->gas_fbo);
        glBindFramebuffer(GL_FRAMEBUFFER, s->gas_fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, s->gas_tex, 0);
        ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
        if (ok) {
            glViewport(0, 0, s->gw, s->gh);
            glClear(GL_COLOR_BUFFER_BIT);
        }
    }
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    glViewport(0, in->viewport_y, in->bw, in->bh);
    if (!ok) {
        hellfire_destroy(s);
        return NULL;
    }
    glGenVertexArrays(1, &s->grid_vao);
    glGenVertexArrays(1, &s->inst_vao);
    glGenBuffers(1, &s->inst_vbo);
    glBindVertexArray(s->inst_vao);
    glBindBuffer(GL_ARRAY_BUFFER, s->inst_vbo);
    glEnableVertexAttribArray(1);
    glVertexAttribPointer(1, 4, GL_FLOAT, GL_FALSE, 8 * sizeof(float), (void *)0);
    glVertexAttribDivisor(1, 1);
    glEnableVertexAttribArray(2);
    glVertexAttribPointer(2, 4, GL_FLOAT, GL_FALSE, 8 * sizeof(float), (void *)(4 * sizeof(float)));
    glVertexAttribDivisor(2, 1);
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    s->tw = (in->bw + HF_TILE - 1) / HF_TILE;
    s->th = (in->bh + HF_TILE - 1) / HF_TILE;
    s->tiles = calloc((size_t)s->tw * s->th, 1);
    s->prev_tiles = calloc((size_t)s->tw * s->th, 1);
    s->fire_tiles = calloc((size_t)s->tw * s->th, 1);
    s->inst_cap = HF_PTS > s->tw * s->th ? HF_PTS : s->tw * s->th;
    if (s->inst_cap < HF_PARTS) s->inst_cap = HF_PARTS;
    s->inst = malloc(sizeof(float) * 8 * s->inst_cap);
    if (!s->tiles || !s->prev_tiles || !s->fire_tiles || !s->inst) {
        hellfire_destroy(s);
        return NULL;
    }
    s->t_prev = in->t;
    hf_set_baked_shape(s);   // the live cursor (in->cursor) replaces it on the first update that has one
    s->xfade = 1;
    s->was_visible = true;
    fx_pass_defaults(&s->pass);
    s->live = true;
    hf_live_outputs++;
    return s;
}

// Build the shape the fire wraps from a cursor image (RGBA8, row-major, top-left origin, straight or premultiplied
// alpha) and its hotspot: a 64x64 alpha mask (solid body: alpha >= 50%) resampled to fit, its signed distance field,
// the emission points (edge texels with outward normals and weights, interior texels), center of mass and bounds.
// tex: HF_SHAPE x HF_SHAPE RGBA8, the mask and the distance for the shaders.
static void hf_build_shape(struct hf_shape *S, unsigned char *tex, const unsigned char *rgba, int w, int h, int hot_x, int hot_y) {
    const int N = HF_SHAPE;
    float side = (float)(w > h ? w : h);
    S->img_h = (float)h;
    S->tex_img = side / N;
    S->hot_x = hot_x / S->tex_img;
    S->hot_y = hot_y / S->tex_img;
    static float m[HF_SHAPE * HF_SHAPE], d[HF_SHAPE * HF_SHAPE];
    for (int y = 0; y < N; y++)   // box-filter the alpha into the grid
        for (int x = 0; x < N; x++) {
            float acc = 0, cnt = 0;
            int x0 = (int)floorf(x * S->tex_img), x1 = (int)ceilf((x + 1) * S->tex_img), y0 = (int)floorf(y * S->tex_img), y1 = (int)ceilf((y + 1) * S->tex_img);
            for (int yy = y0; yy < y1; yy++)
                for (int xx = x0; xx < x1; xx++) {
                    cnt += 1;
                    if (xx < w && yy < h) acc += rgba[4 * (yy * w + xx) + 3] / 255.0f;
                }
            m[y * N + x] = cnt > 0 ? acc / cnt : 0;
        }
    // signed distance (texels, positive outside) to the nearest boundary texel: down each column, then across. A floppy
    // pointer brings a new shape many times a second.
    static float far2[HF_SHAPE * HF_SHAPE];   // squared, to the nearest boundary texel in the same column
    bool any = false;
    for (int x = 0; x < N; x++) {
        float near = 1e4f;
        for (int y = 0; y < N; y++) {
            bool in = m[y * N + x] >= 0.5f, edge = false;
            for (int k = 0; in && k < 4 && !edge; k++) {
                int xx = x + (k == 0) - (k == 1), yy = y + (k == 2) - (k == 3);
                edge = !(xx >= 0 && yy >= 0 && xx < N && yy < N && m[yy * N + xx] >= 0.5f);
            }
            near = edge ? 0 : near + 1;
            any |= edge;
            far2[y * N + x] = near;
        }
        near = 1e4f;
        for (int y = N - 1; y >= 0; y--) {
            near = fminf(near + 1, far2[y * N + x]);
            far2[y * N + x] = near * near;
        }
    }
    for (int y = 0; y < N; y++)
        for (int x = 0; x < N; x++) {
            float best = 1e9f;
            for (int i = 0; i < N; i++) {
                float dx = (float)(x - i), at = dx * dx + far2[y * N + i];
                best = at < best ? at : best;
            }
            float dd = any ? sqrtf(best) : 32;
            d[y * N + x] = m[y * N + x] >= 0.5f ? -dd : dd + 0.5f;
        }
    for (int i = 0; i < N * N; i++) {
        float g = 0.5f + d[i] / 32.0f;
        tex[4 * i] = (unsigned char)(fminf(fmaxf(m[i], 0), 1) * 255);
        tex[4 * i + 1] = (unsigned char)(fminf(fmaxf(g, 0), 1) * 255);
        tex[4 * i + 2] = tex[4 * i + 3] = 0;
    }
    // emission points, center of mass, bounds
    S->ne = S->ni = 0;
    S->ewsum = 0;
    double sx = 0, sy = 0;
    int cnt = 0;
    S->bx0 = S->by0 = 1e9f;
    S->bx1 = S->by1 = -1e9f;
    for (int y = 1; y < N - 1; y++)
        for (int x = 1; x < N - 1; x++) {
            if (m[y * N + x] < 0.5f) continue;
            sx += x; sy += y; cnt++;
            S->bx0 = fminf(S->bx0, (float)x); S->bx1 = fmaxf(S->bx1, (float)x + 1);
            S->by0 = fminf(S->by0, (float)y); S->by1 = fmaxf(S->by1, (float)y + 1);
            float gx = d[y * N + x + 1] - d[y * N + x - 1], gy = d[(y + 1) * N + x] - d[(y - 1) * N + x], gl = hypotf(gx, gy);
            bool edge = d[y * N + x] > -1.01f;
            if (edge && S->ne < HF_EDGE_MAX && gl > 1e-3f) {
                int k = S->ne++;
                S->ex[k] = (unsigned char)x; S->ey[k] = (unsigned char)y;
                S->enx[k] = gx / gl; S->eny[k] = gy / gl;   // outward (y down)
                S->ew[k] = 0.35f + 1.1f * fmaxf(-S->eny[k], 0.0f) + 0.5f * fabsf(S->enx[k]);
                S->ewsum += S->ew[k];
            } else if (!edge && S->ni < HF_IN_MAX) {
                S->ix[S->ni] = (unsigned char)x; S->iy[S->ni] = (unsigned char)y; S->ni++;
            }
        }
    if (cnt == 0) {   // an empty cursor: a small disc at the hotspot
        S->cx = S->hot_x; S->cy = S->hot_y; S->rad = 4;
        S->bx0 = S->hot_x - 4; S->bx1 = S->hot_x + 4; S->by0 = S->hot_y - 4; S->by1 = S->hot_y + 4;
        return;
    }
    S->cx = (float)(sx / cnt) + 0.5f;
    S->cy = (float)(sy / cnt) + 0.5f;
    S->rad = sqrtf((float)cnt / 3.14159f);
}

// GL context current. Called again whenever the cursor image changes. The last two shapes are remembered: every
// wake asks for the baked arrow and then for the live cursor, and both are usually the ones it had before.
static void hf_set_cursor_shape(struct hellfire *s, const unsigned char *rgba, int w, int h, int hot_x, int hot_y) {
    static struct { uint64_t key; struct hf_shape shape; unsigned char tex[HF_SHAPE * HF_SHAPE * 4]; } kept[2];
    static int oldest;
    uint64_t key = 1469598103934665603ull;
    const int head[4] = {w, h, hot_x, hot_y};
    for (int i = 0; i < 4; i++) key = (key ^ (unsigned)head[i]) * 1099511628211ull;
    for (size_t i = 0, n = (size_t)w * h * 4; i < n; i++) key = (key ^ rgba[i]) * 1099511628211ull;
    if (!key) key = 1;
    int k = kept[0].key == key ? 0 : kept[1].key == key ? 1 : -1;
    if (k < 0) {
        k = oldest;
        hf_build_shape(&kept[k].shape, kept[k].tex, rgba, w, h, hot_x, hot_y);
        kept[k].key = key;
    }
    oldest = !k;
    s->shape = kept[k].shape;
    if (!s->shape_tex) glGenTextures(1, &s->shape_tex);
    glBindTexture(GL_TEXTURE_2D, s->shape_tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, HF_SHAPE, HF_SHAPE, 0, GL_RGBA, GL_UNSIGNED_BYTE, kept[k].tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glBindTexture(GL_TEXTURE_2D, 0);
}

// The stand-in until the compositor feeds the real cursor (or when it cannot read the cursor's pixels): the Hellfire
// deck's Brimstone arrow, baked into hellfire_cursor.h.
static void hf_set_baked_shape(struct hellfire *s) {
    unsigned char *px = malloc((size_t)hf_cursor_w * hf_cursor_h * 4);
    if (!px) return;
    for (int i = 0; i < hf_cursor_w * hf_cursor_h; i++) px[4 * i] = px[4 * i + 1] = px[4 * i + 2] = 255, px[4 * i + 3] = hf_cursor_alpha[i];
    hf_set_cursor_shape(s, px, hf_cursor_w, hf_cursor_h, hf_cursor_hot_x, hf_cursor_hot_y);
    free(px);
    s->feed_shape = false;
}

// ------------------------------------------------------------------------------------------------ the model
// Everything a path point shows at age a (seconds), from the params. Returns false once it has healed.
struct hf_look { float fuel, hot, ember, charv, heal; };
static float hf_max_life(const float *P, bool chill) {
    return fmaxf((P[HF_SMOLDER] + P[HF_HEAL]) * (chill ? 0.6f : 1.0f), 1.2f) + 0.05f;
}
static bool hf_point_look(const float *P, bool chill, const struct hf_pt *q, double t, struct hf_look *L) {
    float a = (float)(t - q->t);
    float I = q->I, W = q->W;
    float sk = fminf(I / 0.35f, 1.0f);   // how much of a scorch this point is (0 = wake flames only)
    float smolder = P[HF_SMOLDER] * (chill ? 0.6f : 1.0f), heal = P[HF_HEAL] * (chill ? 0.6f : 1.0f);
    float life = sk > 0.01f ? smolder + heal : 1.2f;   // embers cool over the smolder time, then the crust blows off
    if (a > life || a < -0.05f) return false;
    if (a < 0) a = 0;
    float tau = 0.14f + 0.22f * fminf(I, 1.4f) + 0.35f * W;
    L->fuel = fminf(1.0f, I * 0.7f + W * 1.2f) * q->gust * (a < 0.025f ? a / 0.025f : 1.0f) * expf(-fmaxf(a - 0.03f, 0.0f) / tau);
    float th = 0.04f * (0.5f + 0.5f * P[HF_FLAME_INTENSITY]);   // a harder blaze drags a longer white-hot front
    L->hot = fminf(1.0f, I * 0.9f) * sk * (a < 0.008f ? a / 0.008f : 1.0f) * expf(-a / th);
    float ef = a < 0.03f ? 0 : (a < 0.18f ? (a - 0.03f) / 0.15f : 1.0f);
    float ec = a < smolder ? 1.0f - a / smolder : 0.0f;
    L->ember = (0.7f + 0.3f * fminf(I, 1.0f)) * sk * ef * powf(ec, 0.8f);
    L->heal = a > smolder ? (a - smolder) / heal : 0.0f;
    float cf = a < 0.12f ? a / 0.12f : 1.0f;
    float hk = L->heal < 0.82f ? 1.0f : 1.0f - (L->heal - 0.82f) / 0.18f;
    L->charv = fminf(1.0f, 0.55f + 0.5f * I) * sk * cf * hk;
    return true;
}

static void hf_mark_into(const struct hellfire *s, unsigned char *tiles, float x0, float y0, float x1, float y1) {
    int a = (int)floorf(x0 / HF_TILE), b = (int)floorf(y0 / HF_TILE), c = (int)floorf(x1 / HF_TILE), d = (int)floorf(y1 / HF_TILE);
    if (a < 0) a = 0;
    if (b < 0) b = 0;
    if (c >= s->tw) c = s->tw - 1;
    if (d >= s->th) d = s->th - 1;
    for (int y = b; y <= d; y++)
        for (int x = a; x <= c; x++) tiles[y * s->tw + x] = 1;
}
static void hf_mark(struct hellfire *s, float x0, float y0, float x1, float y1) {
    int a = (int)floorf(x0 / HF_TILE), b = (int)floorf(y0 / HF_TILE), c = (int)floorf(x1 / HF_TILE), d = (int)floorf(y1 / HF_TILE);
    if (a < 0) a = 0;
    if (b < 0) b = 0;
    if (c >= s->tw) c = s->tw - 1;
    if (d >= s->th) d = s->th - 1;
    for (int y = b; y <= d; y++)
        for (int x = a; x <= c; x++) s->tiles[y * s->tw + x] |= 1;
}

static float hf_rand(struct hellfire *s);
static void hf_spawn(struct hellfire *s, struct hf_part *p) {
    // sparks, embers and wisps: about a third pass in front of the cursor when the fire wraps it (gas picks its own)
    if (p->kind != HF_GAS) p->front = s->front_on && hf_rand(s) < 0.35f;
    if (s->nparts < HF_PARTS) s->parts[s->nparts++] = *p;
}

// A new path point: emits sparks proportional to the distance it covers.
static void hf_add_point(struct hellfire *s, const float *P, const struct fx_input *in, float x, float y, double t, float I,
                         float W, float seglen) {
    float sc = in->scale;
    struct hf_pt *q = &s->pts[s->head];
    q->x = x;
    q->y = y;
    q->t = t;
    q->I = I;
    q->W = W;
    s->arc += seglen / sc;
    {   // gusts: smooth value noise along the path, so the flames rise in clumps of tongues
        float g = s->arc / 55.0f;
        int gi = (int)floorf(g);
        float gf = g - gi, h0 = (hf_hashU((uint32_t)gi, 7u, 11u) & 0xffff) / 65535.0f, h1 = (hf_hashU((uint32_t)gi + 1, 7u, 11u) & 0xffff) / 65535.0f;
        gf = gf * gf * (3 - 2 * gf);
        q->gust = 0.45f + 0.85f * (h0 + (h1 - h0) * gf);
    }
    float ri = fminf(I / 0.35f, 1.0f);   // the scorch widens in smoothly; wider still on the fastest stretch
    q->r = fmaxf(P[HF_CHAR_WIDTH] * sc * 0.78f * (0.5f + 0.55f * fminf(I, 2.0f)) * ri + 3.0f * sc, (8.0f + 16.0f * W) * sc);
    s->head = (s->head + 1) % HF_PTS;
    if (s->count < HF_PTS) s->count++;
    // sparks: per 100 logical px of blazing trail; thrown forward with the cursor's momentum, then drag
    float rate = P[HF_SPARKS] * (in->chill ? 0.5f : 1.0f) * I * I * (seglen / sc) / 100.0f;
    while (rate > 0) {
        if (rate < 1 && hf_rand(s) > rate) break;
        rate -= 1;
        float ang = hf_rand(s) * 6.2831853f;
        float sp = (120 + 520 * hf_rand(s) * hf_rand(s)) * fminf(I, 1.4f) * sc;
        struct hf_part p = {0};
        p.x = x + (hf_rand(s) - 0.5f) * q->r;
        p.y = y + (hf_rand(s) - 0.5f) * q->r;
        p.vx = cosf(ang) * sp + s->vx * (0.04f + 0.16f * hf_rand(s));
        p.vy = sinf(ang) * sp * 0.8f + s->vy * (0.04f + 0.16f * hf_rand(s)) - 170 * sc;
        p.t0 = t;
        p.life = P[HF_SPARK_LIFE] * (0.35f + 0.9f * hf_rand(s));
        p.size = (0.45f + 0.6f * hf_rand(s) * hf_rand(s)) * sc;
        p.temp = 0.78f + 0.22f * hf_rand(s);
        p.cool = 0.45f;
        bool heavy = hf_rand(s) < 0.3f;
        p.grav = heavy ? 900 * sc : -110 * sc;
        p.drag = heavy ? 1.2f : 2.6f;
        p.wob = 0;
        p.seed = hf_rand(s) * 100;
        hf_spawn(s, &p);
    }
}

// Torch flame height (buffer px) and the quad that holds the flame, its shimmer and the visible glow pool.
static float hf_torch_h(const struct hellfire *s, const float *P, float sc) {
    return P[HF_TORCH_SIZE] * sc * (1.0f + 0.35f * s->flare + 0.3f * s->puff) * (1.0f - 0.78f * s->pilot);
}
// The cursor the fire wraps: an alpha mask + signed distance field (64x64) with the hotspot, built from any cursor
// image by hf_set_cursor_shape() (today the baked Brimstone arrow; later the live cursor from the compositor).
// Emission comes from the mask's edge (up-facing edges and flanks weighted), heat sits inside it.

// Buffer px per shape texel at the current cursor size (pointer_size = the image's height in logical px).
static float hf_bpt_of(const struct hf_shape *S, float lh, const struct fx_input *in) {
    return S->tex_img * lh * in->scale / fmaxf(S->img_h, 1);
}
static float hf_lh(const struct hellfire *s, const struct fx_input *in) {   // the cursor image's height, logical px
    return s->cur_lh > 0 ? s->cur_lh : in->p[HF_POINTER_SIZE];
}
static float hf_bpt(const struct hellfire *s, const struct fx_input *in) { return hf_bpt_of(&s->shape, hf_lh(s, in), in); }
static void hf_shape_px_of(const struct hf_shape *S, float k, const struct fx_input *in, float tx, float ty, float *x, float *y) {
    *x = in->x1 + (tx - S->hot_x) * k;
    *y = in->y1 + (ty - S->hot_y) * k;
}
static void hf_shape_px(const struct hellfire *s, const struct fx_input *in, float tx, float ty, float *x, float *y) {
    hf_shape_px_of(&s->shape, hf_bpt(s, in), in, tx, ty, x, y);
}
// The fire's heart (and the glow's center): the shape's center of mass, gliding from the old shape's during a crossfade.
static void hf_heart_px(const struct hellfire *s, const struct fx_input *in, float *x, float *y) {
    hf_shape_px(s, in, s->shape.cx, s->shape.cy, x, y);
    if (s->xfade < 1) {
        float ox, oy, u = s->xfade * s->xfade * (3 - 2 * s->xfade);
        hf_shape_px_of(&s->shape_old, hf_bpt_of(&s->shape_old, s->old_lh, in), in, s->shape_old.cx, s->shape_old.cy, &ox, &oy);
        *x = ox + (*x - ox) * u;
        *y = oy + (*y - oy) * u;
    }
}
// A fill blob now: where it has risen to, how far it has swollen, how much of it is left (false = burned out).
static bool hf_fill_now(const struct hellfire *s, const struct fx_input *in, const struct hf_fill *f, float *x, float *y, float *r, float *k) {
    float a = (float)(in->t - f->t), u = a / f->life;
    if (u < 0 || u >= 1) return false;
    float rise = hf_torch_h(s, in->p, in->scale) * 1.1f;   // px per second
    *x = f->x + sinf(a * 5.0f + f->r) * 0.08f * f->r;
    *y = f->y - rise * a * (0.6f + 0.4f * u);
    *r = f->r * (1.0f + 0.9f * u);
    *k = fminf(u / 0.06f, 1.0f) * powf(1.0f - u, 1.4f);
    return true;
}
// The fire's box: every gas parcel, the cursor (its smoldering outline), plus margins.
static void hf_fire_rect(const struct hellfire *s, const struct fx_input *in, float r[4]) {
    float x0, y0, x1, y1, m = 8 * hf_bpt(s, in);
    hf_shape_px(s, in, s->shape.bx0, s->shape.by0, &x0, &y0);
    hf_shape_px(s, in, s->shape.bx1, s->shape.by1, &x1, &y1);
    x0 -= m; y0 -= m; x1 += m; y1 += m;
    for (int i = 0; i < s->nparts; i++) {
        const struct hf_part *p = &s->parts[i];
        if (p->kind != HF_GAS) continue;
        float g = p->size * 8.5f;
        x0 = fminf(x0, p->x - g); x1 = fmaxf(x1, p->x + g);
        y0 = fminf(y0, p->y - g); y1 = fmaxf(y1, p->y + g);
    }
    r[0] = x0; r[1] = y0; r[2] = x1 - x0; r[3] = y1 - y0;
}
static void hf_glow_rect(const struct hellfire *s, const float *P, const struct fx_input *in, float r[4]) {
    float g = P[HF_GLOW_RADIUS] * in->scale, cx, cy;
    hf_heart_px(s, in, &cx, &cy);
    r[0] = cx - g;
    r[1] = cy - g;
    r[2] = r[3] = 2 * g;
}

// A random gas parcel older than `frac` of its life (where wisps and embers leave the fire), or NULL.
static const struct hf_part *hf_old_gas(struct hellfire *s, double t, float frac) {
    for (int k = 0; k < 12 && s->nparts > 0; k++) {
        const struct hf_part *p = &s->parts[(int)(hf_rand(s) * (s->nparts - 0.01f))];
        if (p->kind == HF_GAS && (t - p->t0) > frac * p->life) return p;
    }
    return NULL;
}

static void hellfire_update(void *st, const struct fx_input *in, struct fx_result *r) {
    struct hellfire *s = st;
    const float *P = in->p;
    fx_heat_redraw(P[HF_HEAT_REDRAW]);
    bool torch_on = P[HF_TORCH] < 0.5f, scorch_on = P[HF_SCORCH] < 0.5f;
    float sc = in->scale, inten = P[HF_INTENSITY];
    double t = in->t;
    float dt = (float)fmin(fmax(t - s->t_prev, 0.0), 0.1);
    s->t_prev = t;

    // ---- the real cursor (in->cursor, fluid/EFFECTS.md): rebuild the shape when the record changes
    const struct fx_cursor *cu = in->cursor;
    bool visible = !cu || cu->visible;
    if (cu && cu->serial != s->cur_serial) {
        s->cur_serial = cu->serial;
        if (cu->visible) {
            s->shape_old = s->shape;   // emission crossfades from the shape on screen now
            s->old_lh = hf_lh(s, in);
            s->xfade = 0;
            if (cu->has_pixels && cu->rgba && cu->w > 0 && cu->h > 0 && cu->scale > 0) {
                hf_set_cursor_shape(s, cu->rgba, cu->w, cu->h, (int)lroundf(cu->hot_x * cu->scale), (int)lroundf(cu->hot_y * cu->scale));
                s->feed_shape = true;
                s->cur_lh = cu->h / cu->scale;
            } else {   // only the size is known: the baked arrow at that size
                if (s->feed_shape) hf_set_baked_shape(s);
                s->cur_lh = cu->logical_h > 0 ? cu->logical_h : 0;
            }
        }
    } else if (!cu && s->cur_serial) {   // the feed went away: back to the stand-in and the setting
        s->shape_old = s->shape;
        s->old_lh = hf_lh(s, in);
        s->xfade = 0;
        if (s->feed_shape) hf_set_baked_shape(s);
        s->cur_lh = 0;
        s->cur_serial = 0;
    }
    s->xfade = fminf(1.0f, s->xfade + dt / 0.15f);
    if (visible && !s->was_visible) s->puff = fmaxf(s->puff, 0.5f);   // it relights softly when the cursor returns
    s->was_visible = visible;

    // ---- pointer dynamics: smoothed velocity (buffer px/s) and acceleration (logical px/s^2)
    if (in->moved && in->dt > 0) {
        float d = (float)fmax(in->dt, 1.0 / 240);
        float ivx = (in->x1 - in->x0) / d, ivy = (in->y1 - in->y0) / d;
        float k = 1.0f - expf(-d / 0.035f);
        float ospeed = s->speed;
        s->vx += (ivx - s->vx) * k;
        s->vy += (ivy - s->vy) * k;
        s->speed = hypotf(s->vx, s->vy);
        s->accel = (s->speed - ospeed) / d / sc;
    } else if (!in->moved) {
        float k = expf(-dt / 0.05f);
        s->vx *= k;
        s->vy *= k;
        s->speed = hypotf(s->vx, s->vy);
        s->accel = 0;
    }

    // ---- scorch: intensity from speed (+ acceleration), points along a spline through the pointer samples
    float vlog = s->speed / sc, th = P[HF_THRESHOLD];
    float I = 0, Wk = 0;
    if (in->has_pos && torch_on) {   // the wake: small flames peel off slower moves (no scorch)
        float uw = fminf(fmaxf((vlog / th - 0.04f) / 0.8f, 0.0f), 1.0f);
        Wk = P[HF_WAKE] * 0.55f * sqrtf(uw);
    }
    if (scorch_on && in->has_pos && visible) {
        float u = (vlog - th) / (th * 1.1f);
        I = u <= 0 ? 0 : (u >= 1 ? 1 : u * u * (3 - 2 * u));
        I += 0.45f * fminf(fmaxf(u - 1, 0.0f), 1.5f);                     // a whip keeps climbing past the ramp
        I *= 1.0f + 0.35f * fminf(fmaxf(s->accel / (th * 10), 0), 1);
        I = fminf(I * inten, 2.0f);
    }
    if (I > 0.3f && s->I_last < 0.3f && t - s->last_flash > 0.5) {   // ignition: a local flash where it catches
        struct hf_part p = {0};
        p.x = in->x1; p.y = in->y1;
        p.t0 = t; p.life = 0.16f;
        p.size = 14 * sc * fminf(0.6f + 0.4f * I, 1.4f);
        p.temp = 0.93f; p.kind = HF_FLASH;
        hf_spawn(s, &p);
        s->last_flash = t;
    }
    if (in->moved && in->has_pos) {
        if (s->nh == 0) {
            s->hx[0] = s->hx[1] = s->hx[2] = in->x0;
            s->hy[0] = s->hy[1] = s->hy[2] = in->y0;
            s->nh = 1;
        }
        // shift: p0 p1 p2 <- new
        float p0x = s->hx[1], p0y = s->hy[1], p1x = s->hx[2], p1y = s->hy[2], p2x = in->x1, p2y = in->y1;
        float p3x = 2 * p2x - p1x, p3y = 2 * p2y - p1y;
        float seg = hypotf(p2x - p1x, p2y - p1y);
        if ((I > 0.02f || s->I_last > 0.02f) && seg > 0.5f) {   // the wake lives in the fire's gas and wisps now
            float step = fmaxf(2.5f * sc, P[HF_CHAR_WIDTH] * sc * 0.22f);
            int n = (int)ceilf(seg / step);
            if (n > 400) n = 400;
            double t0 = s->last_emit_t > 0 && t - s->last_emit_t < 0.1 ? s->last_emit_t : t - in->dt;
            for (int i = 1; i <= n; i++) {
                float u = (float)i / n, u2 = u * u, u3 = u2 * u;
                // Catmull-Rom (uniform) between p1 and p2
                float x = 0.5f * ((2 * p1x) + (-p0x + p2x) * u + (2 * p0x - 5 * p1x + 4 * p2x - p3x) * u2 + (-p0x + 3 * p1x - 3 * p2x + p3x) * u3);
                float y = 0.5f * ((2 * p1y) + (-p0y + p2y) * u + (2 * p0y - 5 * p1y + 4 * p2y - p3y) * u2 + (-p0y + 3 * p1y - 3 * p2y + p3y) * u3);
                float Ii = s->I_last + (I - s->I_last) * u, Wi = s->W_last + (Wk - s->W_last) * u;
                if (Ii > 0.02f) hf_add_point(s, P, in, x, y, t0 + (t - t0) * u, Ii, Wi * 0, seg / n);
            }
            s->last_emit_t = t;
        }
        s->I_last = I;
        s->W_last = Wk;
        s->hx[0] = s->hx[1]; s->hy[0] = s->hy[1];
        s->hx[1] = s->hx[2]; s->hy[1] = s->hy[2];
        s->hx[2] = in->x1; s->hy[2] = in->y1;
    } else if (!in->moved) {
        s->I_last = 0;
        s->W_last = 0;
        s->nh = in->has_pos ? s->nh : 0;
        if (in->has_pos) {
            s->hx[0] = s->hx[1] = s->hx[2] = in->x1;
            s->hy[0] = s->hy[1] = s->hy[2] = in->y1;
        }
    }

    // ---- the fire: gas parcels emitted from the arrow's silhouette (top edges and flanks weighted, a share from
    // inside its body), rising on buoyancy, carried by turbulence and only a little of the pointer's velocity (lag)
    {
        float ap = (s->shape.by1 - s->shape.by0) * hf_bpt(s, in), Hf = hf_torch_h(s, P, sc);   // ap: the shape's height, buffer px
        float speedk = fminf(vlog / fmaxf(th * 0.7f, 1), 1.3f);
        float life0 = 0.46f * (1.0f + P[HF_PLUME] * 0.5f * speedk) / (1.0f + 1.3f * speedk);   // moving: shorter-lived gas,
        float U0 = Hf / 0.46f * 1.2f * (1.0f + 0.7f * speedk);                                // rising faster: a steep lean, a short wake
        float bulk = P[HF_TORCH_SIZE] / 74.0f;   // the body's size (1.4 at the default): flame height, width, hand
        float cm = (in->chill ? 0.5f : 1.0f) * (in->covered ? 0.6f : 1.0f) * s->alpha * (1.0f - s->pilot);
        float rate = 300.0f * cm;                // at rest: by time
        if (!in->has_pos || !torch_on) rate = 0, cm = 0;
        float dist = in->moved ? hypotf(in->x1 - in->x0, in->y1 - in->y0) / sc : 0;   // logical px this frame
        float turnk = fminf(s->turn_rate / 6.0f, 1.5f);
        // in motion: by distance traveled, more when turning, so fast or circling motion gets denser, never sparser
        s->gas_acc += dt * rate + dist * (0.30f + 0.30f * turnk) * cm;
        int ngas = 0;
        for (int i = 0; i < s->nparts; i++) ngas += s->parts[i].kind == HF_GAS;
        int budget = in->chill ? 260 : 520;      // past the budget the fill carries the mass
        if (ngas > budget) s->gas_acc = fminf(s->gas_acc, 2);
        if (s->gas_acc > 60) s->gas_acc = 60;
        // the fill ribbon: one blob every few px of path, centered on the cursor's body
        {
            float hx, hy;
            hf_heart_px(s, in, &hx, &hy);
            if (!s->fill_on || !in->has_pos) { s->fill_x = hx; s->fill_y = hy; s->fill_on = in->has_pos; s->fill_left = 0; }
            float fdx = hx - s->fill_x, fdy = hy - s->fill_y, fd = hypotf(fdx, fdy), step = 5.0f * sc;
            if (fd > 400 * sc) { s->fill_x = hx; s->fill_y = hy; fd = 0; }
            float swf = fmaxf((s->shape.bx1 - s->shape.bx0) * hf_bpt(s, in), 8 * sc);
            int laid = 0;
            while (cm > 0 && P[HF_PLUME] > 0 && fd >= step && laid < 80) {
                s->fill_x += fdx / fd * step; s->fill_y += fdy / fd * step;
                float back = hypotf(hx - s->fill_x, hy - s->fill_y) / fmaxf(s->speed, 1.0f);
                struct hf_fill *f = &s->fill[s->fill_head];
                f->x = s->fill_x + (hf_rand(s) - 0.5f) * 0.25f * swf; f->y = s->fill_y + (hf_rand(s) - 0.5f) * 0.25f * swf;
                f->r = swf * 0.55f * bulk * (0.75f + 0.5f * hf_rand(s));
                f->t = t - fminf(back, dt);
                f->life = (0.42f + 0.38f * P[HF_PLUME]) * (0.75f + 0.5f * hf_rand(s));
                s->fill_head = (s->fill_head + 1) % HF_FILL;
                if (s->fill_n < HF_FILL) s->fill_n++;
                fdx = hx - s->fill_x; fdy = hy - s->fill_y; fd = hypotf(fdx, fdy);
                laid++;
            }
        }
        float inh = 1.1f / (1.0f + P[HF_LAG]);
        s->front_on = P[HF_FRONT] > 0.001f;
        // lean: fresh gas tips back by the angle of the air streaming past it (the pointer's speed relative to the gas,
        // against its rise), about 30 deg slow and 50 deg medium at the default; shed gas keeps rotating back
        {
            float vrel = s->vx * (1.0f - inh) * 0.5f * P[HF_LAG];
            float tt = -atanf(vrel / fmaxf(U0, 1.0f));
            tt = fminf(fmaxf(tt, -1.2f), 1.2f);
            s->tilt_target += (tt - s->tilt_target) * (1.0f - expf(-dt / 0.15f));   // eased: a stop never swings the fire
        }   // the share of the pointer's motion the gas keeps (more lag = streams back further)
        while (s->gas_acc >= 1 && (s->shape.ne > 0 || s->shape.ni > 0)) {
            s->gas_acc -= 1;
            bool old = s->xfade < 1 && hf_rand(s) > s->xfade && (s->shape_old.ne > 0 || s->shape_old.ni > 0);
            bool fr = s->front_on && hf_rand(s) < 0.5f;   // its depth: in front of the cursor or behind
            const struct hf_shape *S = old ? &s->shape_old : &s->shape;
            float bpt = old ? hf_bpt_of(S, s->old_lh, in) : hf_bpt(s, in);
            float tx, ty, nxo = 0, nyo = -1;
            if (S->ni > 0 && (hf_rand(s) < (fr ? 0.6f : 0.28f) || S->ne == 0)) {   // from inside the body (front gas: often, so it crosses it)
                int k = (int)(hf_rand(s) * (S->ni - 0.01f));
                tx = S->ix[k] + hf_rand(s); ty = S->iy[k] + hf_rand(s);
            } else {   // from the silhouette's edge, weighted to the top and flanks
                float pick = hf_rand(s) * S->ewsum;
                int k = 0;
                while (k < S->ne - 1 && pick > S->ew[k]) { pick -= S->ew[k]; k++; }
                tx = S->ex[k] + hf_rand(s); ty = S->ey[k] + hf_rand(s);
                nxo = S->enx[k]; nyo = S->eny[k];
            }
            float ux, uy;
            hf_shape_px_of(S, bpt, in, tx, ty, &ux, &uy);
            // the hand cradling the cursor: a palm of flame below its lowest edge, wider than it, and five fingers
            // rising from the palm's cupped rim that curl up and inward around its sides and over it (uneven, slowly
            // opening and closing). Alternate fingers pass in front of the cursor.
            float bx0p, by0p, bx1p, by1p, curl_to = 0, curl = 0, lenk = 1, sizek = 1;
            hf_shape_px_of(S, bpt, in, S->bx0, S->by0, &bx0p, &by0p);
            hf_shape_px_of(S, bpt, in, S->bx1, S->by1, &bx1p, &by1p);
            float sw = (bx1p - bx0p) * powf(bulk, 0.8f), sh = by1p - by0p, pcx = 0.5f * (bx0p + bx1p), palm_y = by1p + 0.16f * sh * bulk;   // the hand grows with the body
            float part = hf_rand(s);
            if (part < 0.52f) {   // a finger
                int fi = (int)(hf_rand(s) * 4.99f);
                float c = fi / 2.0f - 1.0f;   // -1 .. 1 across the hand
                float open = 1.0f + 0.10f * sinf((float)t * 0.7f + s->seed * 6.0f) + 0.05f * sinf((float)t * 1.3f + fi * 2.1f);
                ux = pcx + c * 0.80f * sw * open + (hf_rand(s) - 0.5f) * 0.10f * sw;
                uy = palm_y - 0.30f * sh * c * c + (hf_rand(s) - 0.5f) * 0.06f * sh;   // cupped: the outer fingers start higher
                nxo = 0; nyo = -1;
                curl_to = pcx + c * ((fi & 1) ? 0.05f : 0.16f) * sw;   // they close in over the cursor (the front two right across it)
                curl = 34.0f + 14.0f * fabsf(c);
                lenk = 0.78f + 0.34f * ((hf_hashU((uint32_t)fi, 3u, (uint32_t)(s->seed * 1000)) & 255) / 255.0f) + 0.12f * sinf((float)t * 0.9f + fi * 2.1f);
                sizek = 0.8f;
                fr = s->front_on && (fi & 1);   // fingers 1 and 3 close over the front
            } else if (part < 0.78f) {   // the palm: a low bed of flame under the cursor
                float c = hf_rand(s) * 2 - 1;
                ux = pcx + c * 0.85f * sw;
                uy = palm_y - 0.22f * sh * c * c + (hf_rand(s) - 0.3f) * 0.10f * sh;
                nxo = 0; nyo = -1;
                lenk = 0.42f;
                sizek = 1.15f;
                fr = s->front_on && hf_rand(s) < 0.3f;
            }
            // sub-frame emission: born somewhere along this frame's pointer segment (one stream, not beads)
            float sub = hf_rand(s), back = (1.0f - sub) * dt;
            ux += (in->x0 - in->x1) * (1.0f - sub);
            uy += (in->y0 - in->y1) * (1.0f - sub);
            struct hf_part p = {0};
            p.x = ux + nxo * bpt * 1.5f;
            p.y = uy + nyo * bpt * 1.5f;
            float up = U0 * (0.6f + 0.6f * hf_rand(s));
            p.vx = nxo * 45 * sc + s->vx * inh + (hf_rand(s) - 0.5f) * 50 * sc;
            p.vy = nyo * 25 * sc + s->vy * inh - up;
            float rl = hf_rand(s), rs = hf_rand(s);
            p.t0 = t - back;
            p.life = life0 * (0.45f + 1.05f * rl * rl) * (curl > 0 ? 1.0f + 0.55f * rl : 1.0f) * lenk;   // varied: the wake breaks up irregularly
            p.wob = curl_to; p.spin = curl;
            p.size = ap * (0.09f + 0.12f * rs * rs) * (1.0f + 0.25f * s->flare + 0.3f * s->puff) * sizek * sqrtf(bulk);
            // shapes for movement (speed shows as more shapes and more curl, never as longer ones; stretch is capped 3:1):
            // billows roll and swell (the bulk), tongues taper along the flow, rags tear off and rise, curls roll where it turns
            float movef = fminf(speedk, 1.0f), shp = hf_rand(s);
            float pb = 0.10f + 0.45f * movef, pc = 0.04f + 0.22f * fminf(turnk, 1.0f) + 0.08f * movef, pr = 0.10f + 0.08f * movef;
            float sgn = s->turn_sign != 0 ? s->turn_sign : (hf_rand(s) < 0.5f ? -1.0f : 1.0f);
            p.asp = 1.5f + 1.3f * hf_rand(s);   // a tongue
            p.grow = 0.2f;
            if (curl > 0 || lenk < 0.5f) shp = 2;   // the hand's fingers stay tongues, the palm stays a low bed
            if (shp < pb) { p.asp = 1.05f + 0.25f * hf_rand(s); p.size *= 1.35f; p.grow = 0.8f; }                          // billow
            else if (shp < pb + pc) { p.asp = 1.0f + 0.3f * hf_rand(s); p.size *= 0.8f; p.grow = 0.5f; p.curlv = sgn * (5.0f + 6.0f * hf_rand(s)); }   // curl
            else if (shp < pb + pc + pr) { p.asp = 1.3f + 0.5f * hf_rand(s); p.size *= 0.75f; p.grow = 0.1f; p.rag = 1; }  // rag
            p.front = fr;
            p.tilt = s->tilt_target * (0.7f + 0.5f * hf_rand(s));
            p.tiltv = s->tilt_target * (0.35f + 0.4f * hf_rand(s));           // it keeps rotating back as it dies
            p.drift = -s->vx * 0.06f * P[HF_LAG];                             // the air it is left in drifts back
            p.x += p.vx * back; p.y += p.vy * back;
            p.temp = 0.9f + 0.2f * hf_rand(s);   // heat at birth
            p.grav = -U0 * 0.6f;                 // buoyancy keeps accelerating it
            if (p.rag) { p.vy -= U0 * 0.5f; p.life *= 0.7f; }
            if (p.curlv != 0) p.tiltv = p.curlv;
            p.drag = 3.0f;                       // the air takes back what it kept of the pointer's motion
            p.seed = hf_rand(s) * 100;
            p.kind = HF_GAS;
            hf_spawn(s, &p);
        }
        // ruffle: gentle motion stirs the feathers, a change of direction flares them
        float turn = 0;
        if (s->speed > 60 * sc) {
            float ang = atan2f(s->vy, s->vx), da = ang - s->ang;
            while (da > (float)M_PI) da -= 2 * (float)M_PI;
            while (da < -(float)M_PI) da += 2 * (float)M_PI;
            turn = dt > 0 ? fabsf(da) / dt : 0;
            s->turn_sign = da > 0 ? 1.0f : (da < 0 ? -1.0f : s->turn_sign);
            s->ang = ang;
        }
        s->turn_rate += (turn - s->turn_rate) * (1.0f - expf(-dt / 0.12f));
        float rt = P[HF_RUFFLE] * fminf(1.0f, 0.3f * fminf(vlog / 400, 1) + fminf(turn / 7, 1) * fminf(vlog / 150, 1));
        s->ruffle += (rt - s->ruffle) * (1.0f - expf(-dt / (rt > s->ruffle ? 0.06f : 0.6f)));
        (void)ap;
    }
    // wake wisps: small tongues peel off the plume on slower moves, hang, flutter and die (no scorch)
    if (Wk > 0.01f && s->alpha > 0.5f && s->pilot < 0.2f) {
        float rate = 110.0f * Wk * (in->chill ? 0.5f : 1.0f);
        s->wisp_acc += dt * rate;
        float H0 = hf_torch_h(s, P, sc);
        while (s->wisp_acc >= 1) {
            s->wisp_acc -= 1;
            const struct hf_part *g = hf_old_gas(s, t, 0.55f);   // peel from the tips of the fire
            if (!g) break;
            struct hf_part p = {0};
            p.x = g->x + (hf_rand(s) - 0.5f) * 0.1f * H0;
            p.y = g->y + (hf_rand(s) - 0.5f) * 0.1f * H0;
            p.vx = -s->vx * 0.12f + g->vx * 0.4f + (hf_rand(s) - 0.5f) * 24 * sc;   // up and back
            p.vy = -s->vy * 0.12f + g->vy * 0.4f - (25 + 35 * hf_rand(s)) * sc;
            p.spin = (hf_rand(s) < 0.5f ? -1.0f : 1.0f) * (1.5f + 2.0f * hf_rand(s));   // it curls
            p.t0 = t; p.life = 0.4f + 0.4f * hf_rand(s);
            p.size = (2.2f + 3.0f * hf_rand(s) * hf_rand(s)) * sc * (0.7f + 0.6f * fminf(Wk * 2, 1.0f)) * H0 / (56 * sc);
            p.tilt = g->tilt; p.tiltv = g->tiltv * 1.3f;   // it leans like the gas it peeled from, and keeps rotating back
            p.temp = 0.52f + 0.12f * hf_rand(s);
            p.grav = -40 * sc; p.drag = 1.6f;
            p.wob = (25 + 25 * hf_rand(s)) * sc * (0.5f + P[HF_RUFFLE]);
            p.seed = hf_rand(s) * 100;
            p.kind = HF_WISP;
            hf_spawn(s, &p);
        }
    } else s->wisp_acc = 0;
    // pilot light: after a while still the flame sinks into a small ember on the cursor tip (nearly free) and
    // relights with a soft puff on the next move
    float pa = P[HF_PILOT];
    if (in->chill && (pa <= 0 || pa > 15)) pa = 15;
    bool awake = torch_on && in->has_pos && visible;   // a hidden cursor: no new flame, the glow fades out
    bool pilot = pa > 0 && in->still > pa;
    if (s->pilot_on && !pilot && s->pilot > 0.3f) s->puff = 1;
    s->pilot_on = pilot;
    s->pilot += ((pilot ? 1.0f : 0.0f) - s->pilot) * (1.0f - expf(-dt / (pilot ? 1.2f : 0.10f)));
    if (s->pilot > 0.995f) s->pilot = 1;
    s->puff *= expf(-dt / 0.35f);
    s->alpha += ((awake ? 1.0f : 0.0f) - s->alpha) * (1.0f - expf(-dt / (awake ? 0.12f : (visible ? 0.6f : 0.1f))));
    if (!awake && s->alpha < 0.004f) s->alpha = 0;
    float blaze = I > 0 ? fminf(I, 1.2f) : 0;
    s->flare += (blaze - s->flare) * (1.0f - expf(-dt / (blaze > s->flare ? 0.06f : 0.7f)));

    // ---- particles
    if (s->alpha > 0.3f && s->pilot < 0.5f && in->moved && P[HF_EMBERS] > 0) {   // moving stirs the fire: a few bright fast sparks
        s->spark_acc += hypotf(in->x1 - in->x0, in->y1 - in->y0) / sc * 0.012f * P[HF_EMBERS] / 6 * fminf(inten, 1.5f) * (in->chill ? 0.5f : 1.0f);
        while (s->spark_acc >= 1) {
            s->spark_acc -= 1;
            const struct hf_part *g = hf_old_gas(s, t, 0.2f);
            if (!g) break;
            struct hf_part p = {0};
            float ang = -1.5708f + (hf_rand(s) - 0.5f) * 2.6f, sp = (140 + 260 * hf_rand(s)) * sc;
            p.x = g->x; p.y = g->y;
            p.vx = cosf(ang) * sp - s->vx * 0.1f; p.vy = sinf(ang) * sp;
            p.t0 = t; p.life = 0.25f + 0.35f * hf_rand(s);
            p.size = (0.45f + 0.4f * hf_rand(s)) * sc;
            p.temp = 0.85f + 0.15f * hf_rand(s); p.cool = 0.5f;   // yellow-white, cooling to red
            p.grav = 300 * sc; p.drag = 2.2f; p.seed = hf_rand(s) * 100;
            p.kind = HF_SPARK;
            hf_spawn(s, &p);
        }
    }
    float H = hf_torch_h(s, P, sc);
    if (s->alpha > 0.05f && s->pilot < 0.5f && P[HF_EMBERS] > 0) {   // torch embers: lazy, from the upper flame
        float life_mean = 2.4f;
        s->ember_acc += dt * P[HF_EMBERS] * (in->chill ? 0.5f : 1.0f) / life_mean * (1.0f + 1.5f * s->flare);
        while (s->ember_acc >= 1) {
            s->ember_acc -= 1;
            struct hf_part p = {0};
            const struct hf_part *g = hf_old_gas(s, t, 0.45f);
            if (!g) break;
            p.x = g->x + (hf_rand(s) - 0.5f) * 0.1f * H;
            p.y = g->y;
            p.vx = (hf_rand(s) - 0.5f) * 14 * sc + s->vx * 0.15f;
            p.vy = -(22 + 26 * hf_rand(s)) * sc + s->vy * 0.15f;
            p.t0 = t;
            p.life = life_mean * (0.6f + 0.8f * hf_rand(s));
            p.size = (0.55f + 0.45f * hf_rand(s)) * sc;
            p.temp = 0.62f + 0.12f * hf_rand(s);
            p.cool = 0.32f;
            p.grav = -6 * sc;
            p.drag = 0.6f;
            p.wob = (10 + 10 * hf_rand(s)) * sc;
            p.seed = hf_rand(s) * 100;
            p.ember = true;
            hf_spawn(s, &p);
        }
    } else s->ember_acc = 0;
    int live = 0;
    for (int i = 0; i < s->nparts; i++) {
        struct hf_part *p = &s->parts[i];
        float age = (float)(t - p->t0);
        if (age > p->life) continue;
        float kd = expf(-p->drag * dt);
        p->vx *= kd;
        p->vy = p->vy * kd + p->grav * dt;
        if (p->kind == HF_GAS) {   // turbulence in the gas: ruffled by motion and turns, a small idle breeze otherwise
            float A = (70 + 260 * s->ruffle) * sc;
            p->vx += A * dt * (sinf(p->y * 0.045f / sc + (float)t * 3.1f + p->seed) + 0.6f * sinf(p->y * 0.11f / sc - (float)t * 5.3f + p->seed * 1.7f));
            float kx = expf(-p->drag * dt);
            p->vx *= kx;   // horizontal air drag only (buoyancy keeps it rising)
            p->vy = p->vy * expf(-0.8f * dt) + p->grav * dt;
            if (p->spin > 0) p->vx += (p->wob - p->x) * p->spin * dt * fminf(age / (0.45f * p->life), 1.0f);   // a finger curls inward
            if (p->curlv != 0) {   // a curl rolls: its velocity turns with it
                float ca = cosf(p->curlv * 0.5f * dt), sa = sinf(p->curlv * 0.5f * dt), vx = p->vx;
                p->vx = vx * ca - p->vy * sa; p->vy = vx * sa + p->vy * ca;
            }
            if (age < 0.12f) p->tilt += (s->tilt_target - p->tilt) * fminf(1.0f, dt * 10.0f);   // fresh: follows the lean
            p->tilt += p->tiltv * dt;
            if (p->curlv == 0) p->tilt = fminf(fmaxf(p->tilt, -1.35f), 1.35f);
            p->x += (p->vx + p->drift) * dt;
            p->y += p->vy * dt;
            s->parts[live++] = *p;
            continue;
        }
        if (p->kind == HF_WISP) p->tilt = fminf(fmaxf(p->tilt + p->tiltv * dt, -1.4f), 1.4f);
        if (p->spin != 0) {   // wisps curl as they drift
            float ca = cosf(p->spin * dt), sa = sinf(p->spin * dt), vx = p->vx;
            p->vx = vx * ca - p->vy * sa;
            p->vy = vx * sa + p->vy * ca;
        }
        float wx = p->wob > 0 ? sinf(age * 2.1f + p->seed) * p->wob : 0;
        p->x += (p->vx + wx) * dt;
        p->y += p->vy * dt;
        s->parts[live++] = *p;
    }
    s->nparts = live;

    // ---- damage tiles: torch, path points, flames above them, particles
    memset(s->tiles, 0, (size_t)s->tw * s->th);
    bool any_pts = false, any_fuel = false;
    float L = P[HF_FLAME_HEIGHT] * sc;
    for (int i = 0; i < s->count; i++) {
        const struct hf_pt *q = &s->pts[(s->head - 1 - i + HF_PTS) % HF_PTS];
        struct hf_look lk;
        if (!hf_point_look(P, in->chill, q, t, &lk)) {   // wake points die sooner than scorch points: skip them, and stop
            if (t - q->t > hf_max_life(P, in->chill)) { s->count = i; break; }   // only where everything older has healed
            continue;
        }
        any_pts = true;
        float m = q->r * 1.25f;
        float cm = in->chill ? 0.5f : 1.0f;
        if (lk.ember > 0.12f && lk.fuel < 0.02f && hf_rand(s) < dt * 0.03f * lk.ember * P[HF_EMBERS] / 3 * cm) {
            struct hf_part p = {0};   // an ember lifting off the smoldering crust
            p.x = q->x + (hf_rand(s) - 0.5f) * q->r; p.y = q->y + (hf_rand(s) - 0.5f) * q->r * 0.6f;
            p.vx = (hf_rand(s) - 0.5f) * 16 * sc; p.vy = -(18 + 26 * hf_rand(s)) * sc;
            p.t0 = t; p.life = 1.2f + hf_rand(s);
            p.size = (0.5f + 0.4f * hf_rand(s)) * sc;
            p.temp = 0.48f + 0.2f * lk.ember; p.cool = 0.25f;
            p.grav = -5 * sc; p.drag = 0.6f; p.wob = (8 + 8 * hf_rand(s)) * sc; p.seed = hf_rand(s) * 100;
            p.ember = true; p.kind = HF_EMBER;
            hf_spawn(s, &p);
        }
        if (lk.heal > 0.04f && lk.heal < 0.9f && hf_rand(s) < dt * 0.10f * cm) {
            struct hf_part p = {0};   // ash blowing off as the crust heals
            p.x = q->x + (hf_rand(s) - 0.5f) * q->r * 1.2f; p.y = q->y + (hf_rand(s) - 0.5f) * q->r * 0.8f;
            p.vx = (25 + 50 * hf_rand(s)) * sc; p.vy = -(20 + 45 * hf_rand(s)) * sc;
            p.t0 = t; p.life = 0.9f + 0.9f * hf_rand(s);
            p.size = (0.6f + 0.8f * hf_rand(s)) * sc;
            p.grav = -12 * sc; p.drag = 0.9f; p.wob = (10 + 10 * hf_rand(s)) * sc; p.seed = hf_rand(s) * 100;
            p.kind = HF_ASH;
            hf_spawn(s, &p);
        }
        if (lk.fuel > 0.01f || lk.hot > 0.01f) {
            any_fuel = true;
            float up = L * 3.6f;
            hf_mark(s, q->x - m - L * 1.2f, q->y - m - up, q->x + m + L * 1.2f, q->y + m);
        } else
            hf_mark(s, q->x - m, q->y - m - (P[HF_SMOKE] > 0 && lk.ember > 0.05f ? L * 2.4f : 0), q->x + m, q->y + m);
    }
    for (int i = 0; i < s->nparts; i++) {
        const struct hf_part *p = &s->parts[i];
        float rr = p->size * 3 + 4, len = fminf(hypotf(p->vx, p->vy) * (p->ember ? 0.02f : 0.012f), 16 * sc);
        if (p->kind == HF_WISP) { rr += p->wob * 0.2f + p->size * 3; len = 0; }
        if (p->kind == HF_GAS) { rr = p->size * 8.5f; len = 0; }
        float ex = p->x - p->vx / fmaxf(hypotf(p->vx, p->vy), 1e-3f) * len, ey = p->y - p->vy / fmaxf(hypotf(p->vx, p->vy), 1e-3f) * len;
        hf_mark(s, fminf(p->x, ex) - rr, fminf(p->y, ey) - rr, fmaxf(p->x, ex) + rr, fmaxf(p->y, ey) + rr);
    }
    bool torch_vis = s->alpha > 0 && in->has_pos;
    if (torch_vis) {
        float tr[4];
        hf_fire_rect(s, in, tr);
        hf_mark(s, tr[0], tr[1], tr[0] + tr[2], tr[1] + tr[3]);
    }
    {   // the fill ribbon (it outlives a hidden or pilot torch for a moment, like the gas)
        int alive = 0;
        for (int i = 0; i < s->fill_n; i++) {
            const struct hf_fill *f = &s->fill[(s->fill_head - 1 - i + HF_FILL) % HF_FILL];
            float fx, fy, fr, fk;
            if (!hf_fill_now(s, in, f, &fx, &fy, &fr, &fk)) continue;
            alive = i + 1;
            hf_mark(s, fx - fr * 1.9f, fy - fr * 2.1f, fx + fr * 1.9f, fy + fr * 2.1f);
        }
        s->fill_n = alive;
        any_pts = any_pts || alive > 0;
        if (torch_vis && P[HF_GLOW] > 0 && P[HF_GLOW_RADIUS] > 0) {
            float tr[4];
            hf_glow_rect(s, P, in, tr);
            hf_mark(s, tr[0], tr[1], tr[0] + tr[2], tr[1] + tr[3]);
        }
    }

    // ---- report
    bool anything = any_pts || s->nparts > 0 || torch_vis;
    r->settled = !anything && in->still > 0.1;
    // Keep normal glass during a wake or the visible transition down to the pilot.
    s->pass.idle_glass_fps = in->has_pos && !r->settled && in->still >= 0.6 && !any_pts && (!pilot || s->pilot >= 1) ? 5 : 0;
    fx_pass_describe(&s->pass);
    unsigned char *sw = s->prev_tiles;
    s->prev_tiles = s->tiles;
    s->tiles = sw;   // s->prev_tiles now holds this frame's tiles (draw() reads them)
    r->unchanged = !anything && !s->previous_frame.valid && !s->previous_trail.valid;
    // rate: full while moving, flames or sparks; the torch at rest and a smoldering trail are fine at 30 fps
    bool busy = in->still < 0.3 || any_fuel || s->flare > 0.05f;
    for (int i = 0; i < s->nparts && !busy; i++) {
        int k = s->parts[i].kind;
        busy = !s->parts[i].ember && (k == HF_SPARK || k == HF_FLASH || k == HF_ASH || k == HF_WISP);
    }
    r->fps = busy ? 0 : (in->chill ? 20 : 30);
    if (!busy && s->pilot >= 1 && !any_pts) {   // the pilot ember only breathes (once the last gas has burned out)
        bool gas = false;
        for (int i = 0; i < s->nparts; i++) gas |= s->parts[i].kind == HF_GAS;
        if (!gas) r->fps = 8;
    }
    (void)L;
}

// ------------------------------------------------------------------------------------------------ drawing
static void hf_common_uniforms(GLuint p, const struct hellfire *s, const struct fx_input *in) {
    const float *P = in->p;
    glUseProgram(p);
    GLint l;
    if ((l = glGetUniformLocation(p, "uFb")) >= 0) glUniform2f(l, (float)in->bw, (float)in->bh);
    if ((l = glGetUniformLocation(p, "uTime")) >= 0) glUniform1f(l, (float)fmod(in->t, 3600.0));
    if ((l = glGetUniformLocation(p, "uScale")) >= 0) glUniform1f(l, in->scale);
    if ((l = glGetUniformLocation(p, "uWarmth")) >= 0) glUniform1f(l, P[HF_WARMTH]);
    if ((l = glGetUniformLocation(p, "uSeed")) >= 0) glUniform1f(l, s->seed);
    int fire = (int)P[HF_FIRE];                    // deck|match|inferno|spirit|hellfire|palette
    int f = fire <= 1 ? (int)P[HF_RESOLVED] : fire - 2;
    const struct fx_colors *c = &in->c[0];
    if (f == 3 && c->n < 2) f = 0;                 // palette without colors: inferno
    if ((l = glGetUniformLocation(p, "uFire")) >= 0) glUniform1i(l, f);
    float pal[8][3] = {{1, 0.3f, 0.1f}, {1, 0.6f, 0.1f}};
    int n = c->n > 8 ? 8 : c->n;
    for (int i = 0; i < n; i++) memcpy(pal[i], c->rgb[i], sizeof pal[i]);
    if ((l = glGetUniformLocation(p, "uPalette")) >= 0) glUniform3fv(l, 8, &pal[0][0]);
    if ((l = glGetUniformLocation(p, "uPaletteN")) >= 0) glUniform1i(l, n < 2 ? 2 : n);
}

static void hf_upload(struct hellfire *s, int n) {
    glBindBuffer(GL_ARRAY_BUFFER, s->inst_vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof(float) * 8 * n, s->inst, GL_STREAM_DRAW);
}

static void hf_draw_particles(struct hellfire *s, const struct fx_input *in, bool front) {
    const float *P = in->p;
    double t = in->t;
    if (s->nparts > 0) {
        int n = 0;
        for (int i = 0; i < s->nparts && n < s->inst_cap; i++) {
            const struct hf_part *p = &s->parts[i];
            if (p->kind == HF_GAS || p->front != front) continue;
            float age = (float)(t - p->t0), u = age / p->life;
            float *v = &s->inst[8 * n++];
            v[0] = p->x; v[1] = p->y; v[2] = p->vx; v[3] = p->vy;
            float fl = p->ember ? 0.75f + 0.25f * sinf(age * 5.0f + p->seed) : 1.0f;
            float fade = (u < 0.08f ? u / 0.08f : 1.0f) * (1.0f - u * u);
            v[4] = p->size;
            v[5] = p->temp - p->cool * u;
            v[6] = fade * fl * (p->ember ? 0.9f : 1.3f) * fminf(P[HF_INTENSITY], 1.5f);
            v[7] = p->ember ? 0.015f : 0.005f;
            if (p->kind == HF_FLASH) { v[6] = (1.0f - u) * (1.0f - u) * 1.1f; v[7] = 0; }
            if (p->kind == HF_ASH) { v[5] = -1; v[6] = (u < 0.15f ? u / 0.15f : 1.0f) * (1.0f - u); v[7] = 0; }
            if (p->kind == HF_WISP) {   // grows, flutters, shrinks and dies; streak seconds set its length
                v[4] = p->size * (u < 0.2f ? 0.5f + 2.5f * u : 1.0f - 0.6f * (u - 0.2f));
                v[5] = 2.0f + p->temp - 0.25f * u;
                v[6] = (u < 0.12f ? u / 0.12f : 1.0f) * (1.0f - u * u);
                v[7] = 0;   // no streak: a tuft, oriented along its lean
                v[2] = sinf(p->tilt) * 100.0f;
                v[3] = -cosf(p->tilt) * 100.0f;
                v[6] *= 0.7f;
            }
            float speed = hypotf(v[2], v[3]);
            float len = fminf(speed * v[7], (v[5] >= 2.0f ? 60.0f : 16.0f) * in->scale);
            float tx = v[0] - v[2] / fmaxf(speed, 0.001f) * len;
            float ty = v[1] - v[3] / fmaxf(speed, 0.001f) * len;
            // The rotated particle quad extends three radii on both axes around the streak.
            float margin = v[4] * 4.25f + 1;
            hf_bound(front ? &s->front : &s->frame, fminf(v[0], tx) - margin, fminf(v[1], ty) - margin,
                     fmaxf(v[0], tx) + margin, fmaxf(v[1], ty) + margin);
        }
        if (n == 0) return;
        hf_common_uniforms(s->p_part, s, in);
        hf_upload(s, n);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n);
    }

}

static void hf_draw_glow(struct hellfire *s, const struct fx_input *in) {
    const float *P = in->p;
    float sc = in->scale, flare = fminf(s->flare + 0.6f * s->puff, 1.0f);
        if (P[HF_GLOW] > 0 && P[HF_GLOW_RADIUS] > 0) {
            GLuint p = s->p_glow;
            hf_glow_rect(s, P, in, s->inst);
            hf_bound(&s->frame, s->inst[0], s->inst[1], s->inst[0] + s->inst[2], s->inst[1] + s->inst[3]);
            hf_common_uniforms(p, s, in);
            float gcx, gcy;
            hf_heart_px(s, in, &gcx, &gcy);
            glUniform2f(glGetUniformLocation(p, "uBase"), gcx, gcy);
            glUniform1f(glGetUniformLocation(p, "uH"), 0.0f);   // the glow centers on the arrow body
            glUniform1f(glGetUniformLocation(p, "uGlowR"), P[HF_GLOW_RADIUS] * sc);
            glUniform1f(glGetUniformLocation(p, "uGlow"), P[HF_GLOW] * fminf(P[HF_INTENSITY], 1.5f));
            glUniform1f(glGetUniformLocation(p, "uFlare"), flare);
            glUniform1f(glGetUniformLocation(p, "uPilot"), s->pilot);
            glUniform1f(glGetUniformLocation(p, "uFlicker"), P[HF_FLICKER]);
            glUniform1f(glGetUniformLocation(p, "uSpeed"), 0.7f + 0.6f * P[HF_FLICKER]);   // a livelier flame flickers faster
            glUniform1f(glGetUniformLocation(p, "uStretch"), fminf(s->speed / sc / 900.0f, 1.5f));
            glUniform1f(glGetUniformLocation(p, "uAlpha"), s->alpha);
            hf_upload(s, 1);
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, 1);
        }
}

// The fire's gas through the half-resolution density buffer, then the composite: the back share (heart, burning
// outline, pilot) or the front share (translucent, gapped, thinner at the hotspot, clearing as you move).
static void hf_clear_gas(struct hellfire *s, int instances) {
    if (instances || !s->gas_empty) {
        glBindFramebuffer(GL_FRAMEBUFFER, s->gas_fbo);
        glViewport(0, 0, s->gw, s->gh);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        s->gas_empty = !instances;
    }
}

static void hf_draw_fire(struct hellfire *s, const struct fx_input *in, bool front, GLint prev_fb) {
    const float *P = in->p;
    double t = in->t;
    float sc = in->scale, flare = fminf(s->flare + 0.6f * s->puff, 1.0f);
        // the gas into the half-resolution density buffer
        int ng = 0;
        for (int i = 0; i < s->nparts && ng < s->inst_cap; i++) {
            const struct hf_part *p = &s->parts[i];
            if (p->kind != HF_GAS || p->front != front) continue;
            float u = (float)(t - p->t0) / p->life;
            if (u < 0 || u > 1) continue;
            float *v = &s->inst[8 * ng++];
            v[0] = p->x; v[1] = p->y;
            float ang = p->tilt + (p->spin > 0 ? atanf(p->vx / fmaxf(-p->vy, 40.0f * sc)) * 0.7f : 0.0f);   // fingers bend as they curl
            v[2] = sinf(ang); v[3] = -cosf(ang);                          // stretched along its lean (tips away from travel)
            float asp = p->asp > 0 ? p->asp : 2.0f;
            if (p->spin > 0) asp = 2.2f + 0.8f * u;                              // a finger: the longest shape there is
            v[5] = p->size * (1.0f + p->grow * u) * (p->rag ? 1.0f - 0.5f * u : 1.0f) * 1.25f;   // billows swell, rags thin
            v[4] = v[5] * fminf(asp * (1.0f + 0.25f * u), 3.0f);                 // never more than 3:1: nothing reads as a line
            v[6] = 0.36f * fminf(u / 0.08f, 1.0f) * powf(1.0f - u, 1.1f) * (s->front_on ? (front ? 1.9f : 1.75f) : 1.0f);   // split in two depths: each as full
            v[6] *= (1.0f + 0.25f * fminf(s->speed / sc / 700.0f, 1.0f) * (1.0f - u)) / (1.0f + 0.9f * fminf(fmaxf(s->speed / sc - 1400.0f, 0.0f) / 1400.0f, 1.0f));   // fast: the scorch carries the look, the gas calms (no bright streaks strobing tiles)
            v[7] = p->temp * (1.0f - u) * (1.0f - u);
            if (front && (v[6] > 0 || v[7] > 0)) hf_bound_gas(&s->front, v);
        }
        if (front && ng == 0) return;  // the front shader has no heart or pilot rim
        for (int i = 0; !front && i < s->fill_n && ng < s->inst_cap; i++) {   // the fill body, under the puffs
            const struct hf_fill *f = &s->fill[(s->fill_head - 1 - i + HF_FILL) % HF_FILL];
            float fx, fy, fr, fk;
            if (!hf_fill_now(s, in, f, &fx, &fy, &fr, &fk)) continue;
            float *v = &s->inst[8 * ng++];
            v[0] = fx; v[1] = fy; v[2] = 0; v[3] = -1;
            v[4] = fr * 1.2f; v[5] = fr;
            v[6] = 0.034f * (0.4f + P[HF_PLUME]) * fk; v[7] = 0.02f * fk;
        }
        hf_clear_gas(s, ng);
        if (ng) {
            glBlendFunc(GL_ONE, GL_ONE);
            hf_common_uniforms(s->p_gas, s, in);
            hf_upload(s, ng);
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, ng);
            glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        }
        glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
        glViewport(0, in->viewport_y, in->bw, in->bh);
        glActiveTexture(GL_TEXTURE2);
        glBindTexture(GL_TEXTURE_2D, s->gas_tex);
        glActiveTexture(GL_TEXTURE0);
        // the composite only on the 64 px tiles the gas (and, behind, the cursor itself) covers: a whip's long wake is
        // a thin diagonal, not its bounding box
        memset(s->fire_tiles, 0, (size_t)s->tw * s->th);
        float kb = 8 * hf_bpt(s, in), sx0, sy0, sx1, sy1;
        hf_shape_px(s, in, s->shape.bx0, s->shape.by0, &sx0, &sy0);
        hf_shape_px(s, in, s->shape.bx1, s->shape.by1, &sx1, &sy1);
        hf_mark_into(s, s->fire_tiles, sx0 - kb, sy0 - kb, sx1 + kb, sy1 + kb);
        for (int i = 0; i < s->nparts; i++) {
            const struct hf_part *q = &s->parts[i];
            if (q->kind != HF_GAS || q->front != front) continue;
            float g = q->size * 8.5f;   // generous: never clip a puff
            hf_mark_into(s, s->fire_tiles, q->x - g, q->y - g, q->x + g, q->y + g);
        }
        for (int i = 0; !front && i < s->fill_n; i++) {
            float fx, fy, fr, fk;
            if (hf_fill_now(s, in, &s->fill[(s->fill_head - 1 - i + HF_FILL) % HF_FILL], &fx, &fy, &fr, &fk))
                hf_mark_into(s, s->fire_tiles, fx - fr * 1.9f, fy - fr * 2.1f, fx + fr * 1.9f, fy + fr * 2.1f);
        }
        int nt = 0;
        for (int y = 0; y < s->th; y++)
            for (int x = 0; x < s->tw; x++)
                if (s->fire_tiles[y * s->tw + x] && nt < s->inst_cap) {
                    // The back composite adds the cursor's heart and rim even outside the gas.
                    if (!front) hf_bound(&s->frame, x * HF_TILE, y * HF_TILE, (x + 1) * HF_TILE, (y + 1) * HF_TILE);
                    float *v = &s->inst[8 * nt++];
                    v[0] = (float)(x * HF_TILE); v[1] = (float)(y * HF_TILE); v[2] = HF_TILE; v[3] = HF_TILE;
                }
        GLuint p = s->p_fire;
        hf_common_uniforms(p, s, in);
        glActiveTexture(GL_TEXTURE3);
        glBindTexture(GL_TEXTURE_2D, s->shape_tex);
        glActiveTexture(GL_TEXTURE0);
        float hcx, hcy, bpt = hf_bpt(s, in);
        hf_heart_px(s, in, &hcx, &hcy);
        glUniform2f(glGetUniformLocation(p, "uShapeO"), in->x1, in->y1);
        glUniform2f(glGetUniformLocation(p, "uShapeHot"), s->shape.hot_x, s->shape.hot_y);
        glUniform1f(glGetUniformLocation(p, "uBpt"), bpt);
        glUniform3f(glGetUniformLocation(p, "uHeart"), hcx, hcy, s->shape.rad * bpt * 0.75f);
        glUniform1f(glGetUniformLocation(p, "uFlicker"), P[HF_FLICKER]);
        glUniform1f(glGetUniformLocation(p, "uFeather"), P[HF_FEATHERS]);
        glUniform1f(glGetUniformLocation(p, "uRuffle"), s->ruffle);
        glUniform1f(glGetUniformLocation(p, "uFlare"), flare);
        glUniform1f(glGetUniformLocation(p, "uPilot"), s->pilot);
        glUniform1f(glGetUniformLocation(p, "uAlpha"), s->alpha);
        glUniform1f(glGetUniformLocation(p, "uFront"), front ? P[HF_FRONT] : 0.0f);
        glUniform1f(glGetUniformLocation(p, "uClear"), fminf(s->speed / sc / 700.0f, 1.0f) * 0.85f);   // moving: the cursor clears
        glUniform1f(glGetUniformLocation(p, "uHaze"), P[HF_HEAT] > 0.001f ? 0.3f : 1.0f);
        hf_upload(s, nt);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, nt);
}

static void hellfire_draw(void *st, const struct fx_input *in) {
    struct hellfire *s = st;
    s->frame.valid = false;
    s->trail.valid = false;
    const float *P = in->p;
    float sc = in->scale;
    double t = in->t;
    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, s->noise);

    // ---- 1. field (only when there is a trail)
    int np = 0;
    float bx0 = 1e9f, by0 = 1e9f, bx1 = -1e9f, by1 = -1e9f;   // bbox of burning points
    for (int i = 0; i < s->count && np < s->inst_cap; i++) {
        const struct hf_pt *q = &s->pts[(s->head - 1 - i + HF_PTS) % HF_PTS];
        struct hf_look lk;
        if (!hf_point_look(P, in->chill, q, t, &lk)) continue;
        float *v = &s->inst[8 * np++];
        v[0] = q->x; v[1] = q->y; v[2] = q->r; v[3] = 0;
        v[4] = lk.fuel; v[5] = lk.heal > 0 ? 0.5f + 0.5f * fminf(lk.heal, 1.0f) : 0.5f * lk.hot; v[6] = lk.ember; v[7] = lk.charv;
        // Ground can only sample the point's quad plus linear filtering in the quarter-resolution field.
        float radius = q->r + 5;
        hf_bound(&s->trail, q->x - radius, q->y - radius, q->x + radius, q->y + radius);
        if (lk.fuel > 0.01f || lk.hot > 0.01f || (P[HF_SMOKE] > 0 && lk.ember * lk.charv > 0.03f)) {
            bx0 = fminf(bx0, q->x - q->r); by0 = fminf(by0, q->y - q->r);
            bx1 = fmaxf(bx1, q->x + q->r); by1 = fmaxf(by1, q->y + q->r);
        }
    }
    glBindVertexArray(s->inst_vao);
    if (np > 0) {
        glBindFramebuffer(GL_FRAMEBUFFER, s->field_fbo);
        glViewport(0, 0, s->fw, s->fh);
        glDisable(GL_SCISSOR_TEST);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        glEnable(GL_BLEND);
        glBlendEquation(GL_MAX);
        hf_common_uniforms(s->p_field, s, in);
        hf_upload(s, np);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, np);
        glBlendEquation(GL_FUNC_ADD);
        glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
        glViewport(0, in->viewport_y, in->bw, in->bh);
    }
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);   // premultiplied; alpha 0 = additive light
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, s->field_tex);
    glActiveTexture(GL_TEXTURE0);

    // ---- 2. ground on the tiles the trail touches (this frame's tiles = s->prev_tiles after update's swap)
    if (np > 0) {
        int nt = 0;
        for (int y = 0; y < s->th; y++)
            for (int x = 0; x < s->tw; x++)
                if (s->prev_tiles[y * s->tw + x] && nt < s->inst_cap) {
                    float *v = &s->inst[8 * nt++];
                    v[0] = (float)(x * HF_TILE); v[1] = (float)(y * HF_TILE); v[2] = HF_TILE; v[3] = HF_TILE;
                }
        if (nt) {
            hf_common_uniforms(s->p_ground, s, in);
            glUniform1f(glGetUniformLocation(s->p_ground, "uCharDark"), P[HF_CHAR_DARKNESS]);
            glUniform1f(glGetUniformLocation(s->p_ground, "uCracks"), P[HF_CRACKS]);
            hf_upload(s, nt);
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, nt);
        }
    }

    // ---- 3. smoke + flames over the burning area (Burn's grid)
    float L = P[HF_FLAME_HEIGHT] * sc;
    if (np > 0 && bx1 > bx0) {
        float rx0 = bx0 - 1.2f * L, rx1 = bx1 + 1.2f * L, ry0 = by0 - 3.6f * L, ry1 = by1 + 0.3f * L;
        rx0 = fmaxf(rx0, 0); ry0 = fmaxf(ry0, 0); rx1 = fminf(rx1, (float)in->bw); ry1 = fminf(ry1, (float)in->bh);
        if (rx1 > rx0 && ry1 > ry0) {
            bool cheap = in->covered || in->chill;
            float cell = (cheap ? 19.0f : 13.0f) * sc;
            int cols = (int)ceilf((rx1 - rx0) / cell), rows = (int)ceilf((ry1 - ry0) / cell);
            if (cols < 1) cols = 1;
            if (rows < 1) rows = 1;
            hf_bound(&s->trail, rx0, ry0, rx0 + cols * cell, ry0 + rows * cell);
            float wind_x = s->vx / (900.0f * sc) * 0.21f, wind_y = s->vy / (900.0f * sc) * 0.12f;   // the trail flames lean too
            float wm = hypotf(wind_x, wind_y);
            if (wm > 0.9f) { wind_x *= 0.9f / wm; wind_y *= 0.9f / wm; }
            glBindVertexArray(s->grid_vao);
            for (int pass = 1; pass < 2; pass++) {   // smoke is drawn inside the flames pass now
                GLuint p = s->p_flames;
                hf_common_uniforms(p, s, in);
                glUniform4f(glGetUniformLocation(p, "uRect"), rx0, ry0, cols * cell, rows * cell);
                glUniform2f(glGetUniformLocation(p, "uGrid"), (float)cols, (float)rows);
                glUniform1f(glGetUniformLocation(p, "uL"), L);
                glUniform1i(glGetUniformLocation(p, "uNT"), cheap ? 9 : 13);
                GLint l;
                if ((l = glGetUniformLocation(p, "uCursor")) >= 0) glUniform2f(l, in->x1, in->y1);
                if ((l = glGetUniformLocation(p, "uWind")) >= 0) glUniform2f(l, wind_x, wind_y);
                if ((l = glGetUniformLocation(p, "uFlameI")) >= 0) glUniform1f(l, P[HF_FLAME_INTENSITY] * fminf(P[HF_INTENSITY], 1.4f));
                if ((l = glGetUniformLocation(p, "uSmoke")) >= 0) glUniform1f(l, cheap ? 0.0f : P[HF_SMOKE]);
                glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (cols + 1), rows);
            }
            glBindVertexArray(s->inst_vao);
        }
    }

    hf_draw_particles(s, in, false);
    if (s->alpha > 0 && in->has_pos) {
        hf_draw_glow(s, in);
        hf_draw_fire(s, in, false, prev_fb);
    }
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDisable(GL_BLEND);
}

static void hellfire_draw_distort(void *st, const struct fx_input *in);
// The part of the fire in front of the cursor (drawn after the cursor once the compositor presents it; fxbook --front
// renders it for stills and clips): the front share of the gas, translucent and gapped so the cursor stays readable,
// and the sparks, embers and wisps that pass in front.
static void hellfire_draw_front(void *st, const struct fx_input *in) {
    struct hellfire *s = st;
    s->front.valid = false;
    const char *dv = getenv("HF_DISTORT_VIEW");
    if (dv && *dv) {   // review tooling: `fxbook hellfire OUT --front --rgba` writes the offset buffer
        glEnable(GL_SCISSOR_TEST);
        glScissor(0, in->viewport_y, in->bw, in->bh);
        glClearColor(128 / 255.0f, 128 / 255.0f, 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        glDisable(GL_SCISSOR_TEST);
        hellfire_draw_distort(st, in);
        return;
    }
    if (!s->front_on) return;
    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, s->noise);
    glBindVertexArray(s->inst_vao);
    glEnable(GL_BLEND);
    glBlendEquation(GL_FUNC_ADD);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    if (s->alpha > 0 && in->has_pos) hf_draw_fire(s, in, true, prev_fb);
    hf_draw_particles(s, in, true);
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDisable(GL_BLEND);
}

// Heat haze: how the hot air above and around the fire bends what is under the effect (fluid/EFFECTS.md "Heat
// distortion"). The heat field is accumulated in the half-float gas buffer: every third gas parcel throws a long soft
// plume up its own lean (so the haze follows the fire when it streams back), fresh scorch adds a ripple along the
// trail. One pass then writes absolute offsets on the tiles the heat covers; everything else stays neutral.
static void hellfire_draw_distort(void *st, const struct fx_input *in) {
    struct hellfire *s = st;
    const float *P = in->p;
    float sc = in->scale;
    double t = in->t;
    memset(s->fire_tiles, 0, (size_t)s->tw * s->th);
    s->heat.valid = false;
    struct fx_pass pass = s->pass;
    pass.reach = 16;
    pass.bleed = 0;
    if (P[HF_HEAT] <= 0.001f) {
        s->pass = pass;
        fx_pass_describe(&pass);
        return;
    }
    float Hf = hf_torch_h(s, P, sc), swp = fmaxf((s->shape.bx1 - s->shape.bx0) * hf_bpt(s, in), 8 * sc);
    int n = 0;
    for (int i = 0; i < s->nparts && n < s->inst_cap; i += 3) {
        const struct hf_part *p = &s->parts[i];
        if (p->kind != HF_GAS) continue;
        float u = (float)(t - p->t0) / p->life;
        if (u < 0 || u > 1) continue;
        float dx = sinf(p->tilt), dy = -cosf(p->tilt), len = 1.25f * Hf, wid = 0.75f * swp;
        float *v = &s->inst[8 * n++];
        v[0] = p->x + dx * len * 0.75f; v[1] = p->y + dy * len * 0.75f;   // centered above the puff: strongest over the tips
        v[2] = dx; v[3] = dy;
        v[4] = len; v[5] = wid;
        v[6] = 0.22f * (1.0f - 0.5f * u) * s->alpha; v[7] = 0;
        if (v[6] > 0) hf_bound_gas(&s->heat, v);
        float m = (len + wid) * 1.7f;
        hf_mark_into(s, s->fire_tiles, v[0] - m, v[1] - m, v[0] + m, v[1] + m);
    }
    for (int i = 0; i < s->fill_n && n < s->inst_cap; i += 3) {   // the fill body: haze all along the trail
        float fx, fy, fr, fk;
        if (!hf_fill_now(s, in, &s->fill[(s->fill_head - 1 - i + HF_FILL) % HF_FILL], &fx, &fy, &fr, &fk)) continue;
        float *v = &s->inst[8 * n++];
        v[0] = fx; v[1] = fy - 0.8f * Hf; v[2] = 0; v[3] = -1;
        v[4] = 1.1f * Hf; v[5] = fr * 1.1f;
        v[6] = 0.16f * fk; v[7] = 0;
        if (v[6] > 0) hf_bound_gas(&s->heat, v);
        float m = (v[4] + v[5]) * 1.7f;
        hf_mark_into(s, s->fire_tiles, v[0] - m, v[1] - m, v[0] + m, v[1] + m);
    }
    float L = P[HF_FLAME_HEIGHT] * sc;
    for (int i = 0; i < s->count && n < s->inst_cap; i += 4) {   // a ripple along a fresh scorch
        const struct hf_pt *q = &s->pts[(s->head - 1 - i + HF_PTS) % HF_PTS];
        struct hf_look lk;
        if (!hf_point_look(P, in->chill, q, t, &lk) || lk.fuel < 0.03f) continue;
        float *v = &s->inst[8 * n++];
        v[0] = q->x; v[1] = q->y - 0.6f * L;
        v[2] = 0; v[3] = -1;
        v[4] = 0.7f * L; v[5] = q->r * 1.6f;
        v[6] = 0.35f * lk.fuel; v[7] = 0;
        hf_bound_gas(&s->heat, v);
        float m = (v[4] + v[5]) * 1.7f;
        hf_mark_into(s, s->fire_tiles, v[0] - m, v[1] - m, v[0] + m, v[1] + m);
    }
    float hcx = in->x1, hcy = in->y1, rad = P[HF_HEAT_RADIUS] * sc, aura = s->alpha * (1.0f - 0.6f * s->pilot);
    if (in->has_pos) hf_heart_px(s, in, &hcx, &hcy);
    if (!in->has_pos || aura < 0.01f) rad = 0;
    if (rad > 1) {
        hf_mark_into(s, s->fire_tiles, hcx - rad, hcy - rad, hcx + rad, hcy + rad);
        hf_bound(&s->heat, hcx - rad, hcy - rad, hcx + rad, hcy + rad);
    }
    const float amp = P[HF_HEAT] * (18.0f + 8.0f * fminf(s->flare, 1.0f));
    int bounds[4];
    if (hf_bound_pixels(&s->heat, in, bounds)) {
        float far = fmaxf(fmaxf(in->x1 - bounds[0], bounds[0] + bounds[2] - in->x1),
                          fmaxf(in->y1 - bounds[1], bounds[1] + bounds[3] - in->y1));
        // Stay within the old clip for long wakes. Outline centers it at the compositor's pointer.
        pass.reach = fminf(512, ceilf(far / sc) + 8);
        // The column contributes h. The aura contributes at most 2.25 * 0.55 * aura * (1 - 0.6 * h).
        float a = rad > 1 ? 2.25f * 0.55f * aura : 0;
        float off = n ? fmaxf(a, 1 + 0.4f * a) : a;
        pass.bleed = fminf(FX_DISTORT_MAX, ceilf(amp * off + 0.1f));
    }
    if (hf_live_outputs > 1) {
        // The pass record is shared while a wake can still be visible on a previous output.
        pass.reach = 512;
        pass.bleed = fminf(FX_DISTORT_MAX, ceilf(26 * 1.495f * P[HF_HEAT] + 0.1f));
    }
    s->pass = pass;
    fx_pass_describe(&pass);
    if (n == 0 && rad <= 1) return;
    GLint prev_fb = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev_fb);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, s->noise);
    glBindVertexArray(s->inst_vao);
    hf_clear_gas(s, n);
    glEnable(GL_BLEND);
    glBlendEquation(GL_FUNC_ADD);
    glBlendFunc(GL_ONE, GL_ONE);   // offsets never wrap: heat adds up in float, and is encoded once below
    hf_common_uniforms(s->p_gas, s, in);
    if (n) {
        hf_upload(s, n);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n);
    }
    glDisable(GL_BLEND);
    glBindFramebuffer(GL_FRAMEBUFFER, (GLuint)prev_fb);
    glViewport(0, in->viewport_y, in->bw, in->bh);
    glActiveTexture(GL_TEXTURE2);
    glBindTexture(GL_TEXTURE_2D, s->gas_tex);
    glActiveTexture(GL_TEXTURE0);
    int nt = 0;
    for (int y = 0; y < s->th; y++)
        for (int x = 0; x < s->tw; x++)
            if (s->fire_tiles[y * s->tw + x] && nt < s->inst_cap) {
                float *v = &s->inst[8 * nt++];
                v[0] = (float)(x * HF_TILE); v[1] = (float)(y * HF_TILE); v[2] = HF_TILE; v[3] = HF_TILE;
            }
    GLuint p = s->p_heat;
    hf_common_uniforms(p, s, in);
    // strength: heat 1 is deliberately too much (about 12 px at rest, the 24 px ceiling over a blaze); the default 0.4
    // gives about 5 px over the bare desktop, and heat_windows scales what windows, the bar and the cursor get of it
    glUniform1f(glGetUniformLocation(p, "uAmp"), amp);
    glUniform2f(glGetUniformLocation(p, "uCenter"), hcx, hcy);
    glUniform1f(glGetUniformLocation(p, "uRadius"), rad);
    glUniform1f(glGetUniformLocation(p, "uAura"), 0.55f * aura);
    glUniform1f(glGetUniformLocation(p, "uOver"), 0.5f * fminf(P[HF_HEAT_WINDOWS], 1.0f));   // the plugin keeps the cursor crisp at <= 0.5
    hf_upload(s, nt);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, nt);
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
}

static void hellfire_frame_damage(void *st, const struct fx_input *in, struct fx_result *out) {
    struct hellfire *s = st;
    struct hf_bounds frame = s->frame, trail = s->trail;
    const struct hf_bounds old_frame = s->previous_frame, old_trail = s->previous_trail;
    if (old_frame.valid) hf_bound(&frame, old_frame.x0, old_frame.y0, old_frame.x1, old_frame.y1);
    if (old_trail.valid) hf_bound(&trail, old_trail.x0, old_trail.y0, old_trail.x1, old_trail.y1);
    s->previous_frame = s->frame;
    s->previous_trail = s->trail;
    // The torch can sit well below or beyond an old scorch. Keep that gap out of the damage.
    out->nrects = hf_bound_pixels(&frame, in, out->rects);
    out->nrects += hf_bound_pixels(&trail, in, out->rects + 4 * out->nrects);
}

static bool hellfire_extra_footprint(void *st, const struct fx_input *in, struct fx_footprint *front, struct fx_footprint *pass) {
    const struct hellfire *s = st;
    const char *view = getenv("HF_DISTORT_VIEW");
    if (view && *view) return false;
    front->nrects = hf_bound_pixels(&s->front, in, front->rects[0]);
    pass->nrects = hf_bound_pixels(&s->heat, in, pass->rects[0]);
    return true;
}

static const struct fx_effect fx_hellfire = {
    .name = "hellfire", .title = "Hellfire", .hidden = false,
    .tail_grace = 1e7f,   // the torch stays while the pointer is visible; the effect settles itself (torch off / nap)
    .params = hellfire_params, .nparams = HF_NPARAMS,
    .create = hellfire_create, .update = hellfire_update, .draw = hellfire_draw, .destroy = hellfire_destroy,
    .draw_front = hellfire_draw_front,
    .draw_distort = hellfire_draw_distort,
    .direct_strips = true,
    .extra_footprint = hellfire_extra_footprint,
    .frame_damage = hellfire_frame_damage,
};

// fluid/effects/zalgo.c — ZALGO, the Zalgo deck's mouse effect (HyprBro, opt-in glitch). Read fluid/EFFECTS.md first.
//
// The effect IS glitch applied to what is on screen around the pointer: it bends, splits and corrupts the live
// frame through Outline's pass (fx.h "The pass": draw_distort() + draw_glitch()), and draws only a few pixels of its
// own (dust, ghost cursors, the resting ring) in front of the cursor. Design and timing: fluid/shots/zalgo-sketches/
// (p2-README.md, p3-README.md); the Python model there is the reference these shaders follow.
//
// Layers, all scaled by one `glitch` value (elegant 0.2, default 0.55, max 1.0):
//   BASE       always: a precise cyan/magenta split (the deck's own colors as the two planes) inside a faint rising
//              digital haze; as energy rises the haze's sampling grid coarsens, so bends become hard steps, and the
//              split widens; thin tears flick through it.
//   REST       after the pointer stops: a turning cyan/magenta border (ring and/or orbit, rim optional) for `spin`
//              seconds, a wind-down, then a quiet shimmer for `shimmer` minutes, a fade, then nothing (0 frames).
//   BURSTS     (stage B) band slips with a few rotten blocks, combing, a roll on landings; short, with quiet between.
//   PARTICLES  dust (stage A); shards and ghost cursors (stage B).
//   DRAG       (stage C) datamosh: blocks the pointer crosses keep pushing the previous frame along the motion.
//   MAX        (stage D) each layer's own extreme.
//
// Energy E = speed / 2400 logical px/s + 0.8 x burst amplitude (0..1). Every per-frame constant is written against
// dt (x ** (dt * 30)), so 30 and 60 fps look the same.
//
// How the pass buffers are drawn: one program computes, per pixel, the offset, the split, the mode, the op and its
// argument; it runs over the reach box (BASE) and then over small instanced rectangles that override it (tears,
// bands, blocks, shards, drag blocks), once into draw_distort() and once into draw_glitch() (uOut selects which
// half is written). Everything outside what the effect touches is written as exactly neutral.

// ------------------------------------------------------------------------------------------------ parameters
enum {
    ZG_GLITCH, ZG_SPLIT, ZG_PLANES, ZG_BEND, ZG_STEPS, ZG_TEARS,
    ZG_DRAG, ZG_WAKE_HEAL, ZG_BURSTS, ZG_BURST_SIZE, ZG_BLOCKS,
    ZG_DUST, ZG_SHARDS, ZG_GHOSTS,
    ZG_RING, ZG_ORBIT, ZG_RIM, ZG_TURN, ZG_SPIN, ZG_WIND_DOWN, ZG_IDLE, ZG_SHIMMER,
    ZG_REDUCE_FLASHING, ZG_GLITCH_CURSOR, ZG_CURSOR_SIZE, ZG_COLORS,
    ZG_NPARAMS
};
static const struct fx_param zalgo_params[] = {
    {"glitch", FX_NUM, 0.55f, 0, 1, NULL},           // how glitchy, everything at once: 0.2 elegant, 0.55 the BrOS pick, 1 max
    {"split", FX_NUM, 1, 0, 2, NULL},                // chromatic aberration, x the glitch level's own
    {"planes", FX_CHOICE, 0, 0, 0, "deck|rgb"},      // the split's two colors: the deck's cyan and magenta, or classic RGB
    {"bend", FX_NUM, 1, 0, 2, NULL},                 // the digital heat haze, x
    {"steps", FX_NUM, 1, 0, 2, NULL},                // how readily the haze breaks into hard steps, x
    {"tears", FX_NUM, 1, 0, 2, NULL},                // thin tears flicking through the field, x (0 = none)
    {"drag", FX_NUM, 1, 0, 2, NULL},                 // the datamosh wake behind motion, x (0 = none)
    {"wake_heal", FX_NUM, 1, 0.25f, 3, NULL},        // how long the wake takes to heal, x
    {"bursts", FX_NUM, 1, 0, 2, NULL},               // how often bursts come, x (0 = never)
    {"burst_size", FX_NUM, 1, 0, 2, NULL},           // how hard a burst shoves, x
    {"blocks", FX_NUM, 1, 0, 2, NULL},               // rotten blocks riding in bursts, x
    {"dust", FX_NUM, 1, 0, 2, NULL},                 // glitch dust shed by the pointer, x (0 = none)
    {"shards", FX_NUM, 1, 0, 2, NULL},               // corrupted shards shed by the pointer, x (0 = none)
    {"ghosts", FX_NUM, 1, 0, 2, NULL},               // ghost cursors peeling off, x (0 = none)
    {"ring", FX_CHOICE, 0, 0, 0, "on|off"},          // at rest: a cyan and magenta ring turning around the cursor
    {"orbit", FX_CHOICE, 0, 0, 0, "on|off"},         // at rest: the split's direction turns, so every fringe orbits
    {"rim", FX_CHOICE, 1, 0, 0, "on|off"},           // at rest: a lens-edge rim on the field, its colors swapping round
    {"turn", FX_NUM, 6, 2, 20, NULL},                // seconds per turn
    {"spin", FX_NUM, 60, 0, 300, NULL},              // seconds the border turns after you stop
    {"wind_down", FX_NUM, 8, 0, 30, NULL},           // seconds the turning takes to wind down
    {"idle", FX_CHOICE, 2, 0, 0, "barely|alive|restless"},  // the resting shimmer after the turning
    {"shimmer", FX_CHOICE, 2, 0, 0, "one|two|five|fifteen|lock"},  // minutes the shimmer lasts (lock = until the screen locks)
    {"reduce_flashing", FX_CHOICE, 1, 0, 0, "on|off"},  // accessibility: holds and fades instead of flicker and snaps
    {"glitch_cursor", FX_CHOICE, 0, 0, 0, "on|off"},    // the cursor glitches with everything (off: it stays crisp)
    {"cursor_size", FX_NUM, 48, 16, 128, NULL},      // your cursor size (logical px), when the real cursor is not known
    {"colors", FX_COLORS, 0, 0, 0, NULL},            // cyan, magenta, indigo, fg, red, bg from the deck (fluid/lib/mouse.py)
};
_Static_assert(sizeof zalgo_params / sizeof zalgo_params[0] == ZG_NPARAMS, "zalgo params");

// The glitch level's own values at elegant (0.2), default (0.55) and max (1.0); linear in between (p2.py TABLE).
struct zg_lvl { float v[3]; };
static float zg_at(struct zg_lvl l, float S) {
    if (S <= 0.55f) return fmaxf(0, l.v[0] + (l.v[1] - l.v[0]) * (S - 0.2f) / 0.35f);
    return fmaxf(0, l.v[1] + (l.v[2] - l.v[1]) * (S - 0.55f) / 0.45f);
}
static const struct zg_lvl ZL_REACH = {{320, 400, 560}}, ZL_FIELD = {{320, 320, 400}},
    ZL_HAZE0 = {{0.7f, 1.5f, 2.6f}}, ZL_HAZE1 = {{1.6f, 6, 14}}, ZL_STEPK = {{0, 9, 22}},
    ZL_PR0 = {{1.6f, 2.6f, 3.5f}}, ZL_PR1 = {{4, 8, 14}},
    ZL_TEAR0 = {{0.10f, 0.30f, 0.8f}}, ZL_TEAR1 = {{1.2f, 3.5f, 7}}, ZL_TEARPX = {{5, 12, 22}},
    ZL_FLECK0 = {{1, 3, 8}}, ZL_FLECK1 = {{5, 16, 34}}, ZL_SHARD = {{0.15f, 0.30f, 0.40f}},
    ZL_REST = {{0.75f, 1, 1.35f}},
    // bursts (p2-README "Timing"): amplitude and duration per trigger, idle gaps, the look of a burst
    ZL_LAND_A = {{0.3f, 0.85f, 1}}, ZL_LAND_D = {{0.12f, 0.22f, 0.30f}}, ZL_STUT_A = {{0, 0.5f, 0.7f}}, ZL_STUT_D = {{0.04f, 0.05f, 0.07f}},
    ZL_CLICK_A = {{0.2f, 0.5f, 0.9f}}, ZL_CLICK_D = {{0.08f, 0.09f, 0.10f}}, ZL_SETTLE_A = {{0.25f, 0.55f, 0.85f}},
    ZL_SETTLE_D = {{0.10f, 0.14f, 0.20f}}, ZL_IDLE_A = {{0.25f, 0.6f, 0.9f}}, ZL_IDLE_MEAN = {{12, 3.5f, 1.2f}},
    ZL_IDLE_MIN = {{6, 1.2f, 0.35f}}, ZL_DOUBLE = {{0, 0.3f, 0.5f}},
    ZL_BAND_P = {{0.2f, 0.45f, 0.7f}}, ZL_BS0 = {{2, 5, 10}}, ZL_BS1 = {{5, 20, 40}}, ZL_MACRO = {{0, 0.22f, 0.45f}},
    ZL_ROLL = {{0, 0.5f, 1}},
    // the drag (p2 drag, p3 caps): share of crossed blocks that mosh, wake radius per px/s and its cap, the vector cap
    // (px per 1/30 s), heal time and its random extra
    ZL_DRAG_P = {{0.30f, 0.9f, 1}}, ZL_DRAG_R = {{0.015f, 0.05f, 0.08f}}, ZL_DRAG_RMAX = {{24, 110, 170}}, ZL_MVCAP = {{2, 8, 16}},
    ZL_HEAL0 = {{0.10f, 0.30f, 0.90f}}, ZL_HEAL1 = {{0.20f, 0.60f, 1.60f}}, ZL_GH_FAST = {{0, 2.5f, 7}}, ZL_GH_CLICK = {{1, 1, 2}}, ZL_GH_LAND = {{1, 2, 4}};
// resting shimmer amounts (p3-README.md): radius, bend, split per plane, tears per s, slips per s
static const float ZG_AMOUNT[3][5] = {{110, 0.5f, 1.0f, 1 / 12.0f, 0}, {150, 1.2f, 1.6f, 1 / 5.0f, 0}, {200, 2.4f, 2.4f, 1 / 2.0f, 0.6f}};
static const float ZG_SHIMMER_MIN[5] = {1, 2, 5, 15, 1e6f};
#define ZG_FADE 4.0f

// ------------------------------------------------------------------------------------------------ shaders
static const char zg_common_src[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "precision highp int;\n"
    "uniform vec2 uFb;\n"
    "uniform float uScale;\n"
    "uniform float uTime;\n";

static const char zg_quad_vs[] =
    "layout(location = 0) in vec4 aRect;\n"   // x, y, w, h: buffer px, top-left origin
    "layout(location = 1) in vec4 aA;\n"
    "layout(location = 2) in vec4 aB;\n"
    "out vec2 vPx;\n"
    "out vec2 vUv;\n"
    "flat out vec4 vA;\n"
    "flat out vec4 vB;\n"
    "flat out vec4 vR;\n"
    "void main() {\n"
    "    vec2 c = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1));\n"
    "    vec2 px = aRect.xy + c * aRect.zw;\n"
    "    vPx = px; vUv = c; vA = aA; vB = aB; vR = aRect;\n"
    "    gl_Position = vec4(px.x / uFb.x * 2.0 - 1.0, 1.0 - px.y / uFb.y * 2.0, 0.0, 1.0);\n"
    "}\n";

// The pass buffers. Everything in logical px except vPx and rectangles (buffer px).
static const char zg_field_fs[] =
    "uniform sampler2D uNoise;\n"   // 128x128 random RG, bilinear, repeating
    "uniform int uOut;\n"           // 0 = draw_distort (offset, who), 1 = draw_glitch (split, mode/op/planes/arg)
    "uniform int uKind;\n"
    "uniform vec2 uPtr;\n"          // buffer px
    "uniform float uFieldR;\n"      // active field's outer radius
    "uniform float uActW;\n"        // active weight (1 - rest crossfade) x visibility
    "uniform float uHaze;\n"
    "uniform float uCell;\n"        // haze sampling cell (1 = smooth)
    "uniform vec2 uMdir;\n"
    "uniform float uK;\n"           // 0 radial split .. 1 along the motion
    "uniform float uSplit;\n"
    "uniform vec2 uPlane;\n"        // max: an extra split vector (pure planes)
    "uniform float uRestW;\n"
    "uniform float uRestR;\n"
    "uniform float uRestHaze;\n"
    "uniform float uRestSplit;\n"
    "uniform float uRotAmt;\n"
    "uniform float uRotAng;\n"
    "uniform int uOrbit;\n"
    "uniform int uRim;\n"
    "uniform int uRgb;\n"           // planes: 0 theme (deck cyan/magenta), 1 rgb
    "uniform float uWho;\n"         // draw_distort blue: 1 the cursor glitches too, 0.5 it stays crisp
    "uniform vec4 uRange;\n"        // offset smooth, offset hard, split smooth, split hard
    "uniform float uReach;\n"       // logical px
    "in vec2 vPx;\n"
    "in vec2 vUv;\n"
    "flat in vec4 vA;\n"
    "flat in vec4 vB;\n"
    "flat in vec4 vR;\n"
    "out vec4 o;\n"
    "const float PI = 3.14159265;\n"
    "vec2 vnoise(vec2 p) { return texture(uNoise, (p + 0.5) / 128.0).rg * 2.0 - 1.0; }\n"   // hardware bilinear, repeating
    // a broad, slowly rising wobble with a finer octave under it (p2's haze: features hundreds of px wide)
    "vec2 haze(vec2 q, float rise, float lat) {\n"
    "    return (vnoise(q / lat + vec2(0.0, rise / lat)) + 0.35 * vnoise(q / (lat * 0.3) + vec2(7.3, rise / (lat * 0.3)))) * 0.55;\n"
    "}\n"
    "void base(vec2 q, out vec2 off, out vec2 spl, out bool hard, out float m) {\n"
    "    vec2 P = uPtr / uScale, dv = q - P;\n"
    "    float d = length(dv);\n"
    "    vec2 r = dv / (d + 1.0);\n"
    "    off = vec2(0.0); spl = vec2(0.0); hard = false; m = 0.0;\n"
    "    if (uActW > 0.001) {\n"
    "        m = 1.0 - smoothstep(36.0, uFieldR, d);\n"
    "        vec2 qq = q;\n"
    "        if (uCell > 1.5) { qq = vec2(floor(q.x / (2.0 * uCell)) * 2.0 * uCell, floor(q.y / uCell) * uCell); hard = m > 0.05; }\n"
    "        vec2 n = haze(qq, uTime * 98.0, 420.0);\n"
    "        off += vec2(n.x, n.y * 0.6) * m * uHaze * uActW;\n"
    "        float c = m * uSplit * uActW;\n"
    "        spl += c * vec2((1.0 - uK) * r.x + uK * uMdir.x, ((1.0 - uK) * r.y + uK * uMdir.y) * 0.7);\n"
    "        spl += m * uPlane * uActW;\n"
    "        if (dot(uPlane, uPlane) > 0.0 && m > 0.05) hard = true;\n"   // pure planes: the coarse split range
    "    }\n"
    "    if (uRestW > 0.001) {\n"
    "        float m2 = 1.0 - smoothstep(18.0, uRestR, d);\n"
    "        m = max(m, m2);\n"
    "        vec2 n = haze(q, uTime * 54.0, 360.0);\n"
    "        off += vec2(n.x, n.y * 0.6) * m2 * uRestHaze * uRestW;\n"
    "        float s = m2 * uRestSplit * uRestW;\n"
    // orbit: the split's direction turns (+pi: the magenta fringes sit on the ring's magenta side)
    "        if (uOrbit == 1) spl += s * (1.0 + 0.3 * uRotAmt) * vec2(cos(uRotAng + PI), sin(uRotAng + PI));\n"
    "        else spl += s * vec2(r.x, r.y * 0.8);\n"
    "        if (uRim == 1 && uRotAmt > 0.01) {\n"   // a lens-edge band whose split flips side with the angle, turning
    "            float r0 = uRestR * 0.78;\n"
    "            float band = pow(clamp(1.0 - abs(d - r0) / 16.0, 0.0, 1.0), 1.5) * uRotAmt * uRestW;\n"
    "            float k = cos(atan(dv.y, dv.x) - uRotAng);\n"
    "            off += r * band * 3.0 * sign(d - r0);\n"
    "            spl += r * band * 4.5 * k;\n"
    "        }\n"
    "    }\n"
    "}\n"
    "void main() {\n"
    "    vec2 q = vPx / uScale;\n"
    "    if (uKind == 2 && (mod(floor(vPx.y), 2.0) < 0.5 || length(vPx - uPtr) > uFieldR * 0.9 * uScale)) discard;\n"
    "    if ((uKind == 8 || uKind == 9) && length(vPx - uPtr) > uReach * uScale) discard;\n"
    "    vec2 off, spl; bool hard; float m;\n"
    "    base(q, off, spl, hard, m);\n"
    "    int mode = hard ? 1 : 0, op = 0, arg = 0;\n"
    "    float who = uWho;\n"
    "    if (uKind == 1) {\n"            // SHOVE (tears, band slips): a hard sideways shove, its own split
    "        off.x += vA.x; spl.x += vA.y; mode = 1;\n"
    "    } else if (uKind == 2) {\n"     // COMB: odd lines lag half a frame of motion, inside the field
    "        off.x -= vA.x; mode = 1;\n"
    "    } else if (uKind == 3) {\n"     // ROLL: the band's rows scroll with wrap (vA: top, height, roll; buffer px)
    "        float local = vPx.y - vA.x;\n"
    "        off.y += (mod(local + vA.z, vA.y) - local) / uScale; mode = 1;\n"
    "    } else if (uKind == 5) {\n"     // BLOCK: 0 from the wrong place, 1 its top row bled down, 2 flat, 3 channels swapped
    "        int bk = int(vA.x + 0.5); mode = 1;\n"
    "        if (bk == 0) off += vA.yz;\n"
    "        else if (bk == 1) off = vec2(0.0, (vR.y + 0.5 - vPx.y) / uScale);\n"
    "        else if (bk == 2) op = 4;\n"
    "        else { op = 1; arg = int(vA.w + 0.5); }\n"
    "    } else if (uKind == 4) {\n"     // SLAB: a slanted slab (vA: shove, shear per px down the slab)
    "        off.x = vA.x + vA.y * (vPx.y - vR.y) / uScale; mode = 1;\n"
    "    } else if (uKind == 8) {\n"     // HOLD: the reach loses horizontal hold (a sawtooth row offset) and rolls
    "        float row = (vPx.y - uPtr.y) / uScale;\n"
    "        off.x += mod(row * vA.x + vA.y, 260.0) - 130.0; off.y += vA.z; spl.x += vA.w; mode = 1;\n"
    "    } else if (uKind == 9) {\n"     // ADD: a white-hot sync line
    "        op = 5; arg = int(vA.x + 0.5); mode = 1;\n"
    "    } else if (uKind == 7) {\n"     // MOSH: the pass's previous output, pushed along the block's vector; the cursor stays live
    "        ivec2 b4 = ivec2(mod(vPx, 4.0));\n"
    "        int bay[16] = int[16](0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5);\n"
    "        if (vA.z < 1.0 && (float(bay[b4.y * 4 + b4.x]) + 0.5) / 16.0 >= vA.z) discard;\n"   // healing by dither
    "        off = vA.xy; spl = vec2(0.0); mode = 2; op = 0; who = 0.5;\n"
    "    } else if (uKind == 6) {\n"     // SHARD: a corrupted copy of where it broke off (offset back there, an op)
    "        off = vA.xy; spl = vec2(0.0); mode = 1; op = int(vA.z + 0.5); arg = int(vA.w + 0.5);\n"
    "    }\n"
    "    bool nothing = dot(off, off) < 4e-4 && dot(spl, spl) < 4e-4 && op == 0 && mode != 2;\n"
    "    float ro = mode == 0 ? uRange.x : uRange.y, rs = mode == 0 ? uRange.z : uRange.w;\n"
    "    if (uOut == 0) {\n"
    "        vec2 e = clamp(vec2(128.0) + off / ro * 127.0, 1.0, 255.0);\n"
    "        o = nothing ? vec4(128.0 / 255.0, 128.0 / 255.0, 0.0, 1.0) : vec4(e / 255.0, who, 1.0);\n"
    "    } else {\n"
    "        vec2 e = clamp(vec2(128.0) + spl / rs * 127.0, 1.0, 255.0);\n"
    // RGBA8 rounds on store. A half-step bias can turn a hard slip (1)
    // into a stale block (2), or change the packed operation and argument.
    "        int byte = mode | (op << 2) | (uRgb << 5) | (arg << 6);\n"
    "        o = nothing ? vec4(128.0 / 255.0, 128.0 / 255.0, 0.0, 1.0) : vec4(e / 255.0, float(byte) / 255.0, 1.0);\n"
    "    }\n"
    "}\n";

// The pixels the effect draws itself (in front of the cursor): dust, the resting ring, ghost cursors.
static const char zg_front_fs[] =
    "uniform vec4 uKeep;\n"   // origin and size, in buffer pixels. Zero width allows cursor effects.
    "uniform sampler2D uCur;\n"     // the cursor image (premultiplied)
    "uniform vec3 uCyan;\n"
    "uniform vec3 uPink;\n"
    "uniform vec3 uIndigo;\n"
    "in vec2 vPx;\n"
    "in vec2 vUv;\n"
    "flat in vec4 vA;\n"
    "flat in vec4 vB;\n"
    "flat in vec4 vR;\n"
    "out vec4 o;\n"
    "void main() {\n"
    // The distortion pass already spares a protected cursor. Dust and the first
    // ghost at a landing are in a later pass, so spare the real silhouette here too.
    "    if (uKeep.z > 0.0) {\n"
    "        vec2 uv = (vPx - uKeep.xy) / uKeep.zw;\n"
    "        if (all(greaterThanEqual(uv, vec2(0))) && all(lessThan(uv, vec2(1))) && texture(uCur, uv).a >= 0.25) discard;\n"
    "    }\n"
    "    int kind = int(vB.x + 0.5);\n"
    "    if (kind == 0) { o = vA; return; }\n"            // dust: premultiplied color
    "    if (kind == 1) {\n"                               // ring: radius vB.y (buffer px), angle vB.z, alpha vB.w
    "        vec2 p = vPx - (vR.xy + vR.zw * 0.5);\n"
    "        float d = length(p), R = vB.y;\n"
    "        float core = clamp(1.2 - abs(d - R) / uScale, 0.0, 1.0);\n"
    "        float glow = exp(-pow((d - R) / (3.5 * uScale), 2.0)) * 0.35;\n"
    "        float ang = atan(p.y, p.x) - vB.z;\n"
    "        vec3 col = cos(ang) > 0.0 ? uPink : uCyan;\n"
    "        float seam = clamp(abs(sin(ang)) * 6.0, 0.0, 1.0);\n"   // gaps between the arcs: two arcs chasing
    "        float a = clamp(core + glow, 0.0, 1.0) * seam * vB.w;\n"
    "        o = vec4(col * a, a);\n"
    "        return;\n"
    "    }\n"
    "    vec4 c = texture(uCur, vec2(vUv.x * vA.z + vA.x, vUv.y * vA.w + vA.y));\n"   // ghost: a one-color copy
    "    float lum = c.a > 0.0 ? dot(c.rgb / c.a, vec3(0.3, 0.55, 0.15)) : 0.0;\n"
    "    float a = c.a * vB.w;\n"
    "    vec3 tc = vB.y < 0.5 ? uCyan : vB.y < 1.5 ? uPink : uIndigo;\n"
    "    o = vec4(tc * (0.35 + 0.65 * lum) * a, a);\n"
    "}\n";

// ------------------------------------------------------------------------------------------------ state
// Field rectangles by kind, drawn in zg_order (later kinds override earlier ones; no blending).
enum { ZK_BASE, ZK_SHOVE, ZK_COMB, ZK_ROLL, ZK_SLAB, ZK_BLOCK, ZK_SHARD, ZK_MOSH, ZK_HOLD, ZK_ADD, ZK_N };
static const int zg_order[ZK_N] = {ZK_BASE, ZK_MOSH, ZK_SHOVE, ZK_COMB, ZK_ROLL, ZK_SLAB, ZK_HOLD, ZK_BLOCK, ZK_ADD, ZK_SHARD};
#define ZG_LIST 1024
#define ZG_INST_MAX 1024
#define ZG_PART_MAX 512
#define ZG_SHARD_MAX 128
#define ZG_GHOST_MAX 64
#define ZG_BURSTS 8
enum { ZB_IDLE, ZB_CLICK, ZB_LAND, ZB_STUTTER, ZB_SETTLE, ZB_WINDOW };
struct zg_inst { float r[4], a[4], b[4]; };
struct zg_dust { float x, y, vx, vy; double t0; float life, size, col[3]; uint32_t seed; };
struct zg_burst { double t0; float dur, amp; int kind; };
struct zg_shard { float bx, by, x, y, vx, vy, w, h; double t0; float life; int op, arg; uint32_t seed; };
struct zg_ghost { float x, y, vx, vy; double t0; float life, tint; uint32_t seed; bool split; };
struct zalgo {
    GLuint p_field, p_front, noise, cur_tex, vao, vbo;
    unsigned cur_serial;
    int cur_w, cur_h;
    float cur_hot_x, cur_hot_y, cur_lw, cur_lh;     // logical px
    bool cur_feed;
    double t_prev;
    float vx, vy, speed;                            // logical px/s (speed decays)
    float vis;                                      // 0..1: the cursor is visible (the field fades when hidden)
    double rest_t0;                                 // when the current stillness began (-1 while moving)
    // this frame, computed in update() and used by the draws
    float S, E, rest_age, rest_w, rot_amt, rot_ang, shim, reach, field_r, cell, haze, split, k, mdx, mdy;
    float rest_r, rest_haze, rest_split;
    float pal[6][3];
    struct zg_inst fl[ZK_N][ZG_LIST];
    int fn[ZK_N];
    // bursts and their scheduler
    struct zg_burst bursts[ZG_BURSTS];
    int nbursts;
    float burst, bt;                                // this frame: amplitude, seconds into it
    int bkind;
    double b0, fast_t, last_end, next_idle, click_seen, window_seen, window_due;
    bool landed, settle_done, moved_once;
    struct zg_shard shards[ZG_SHARD_MAX];
    int nshards;
    struct zg_ghost ghosts[ZG_GHOST_MAX];
    int nghosts;
    // the drag: a grid of 16 logical px blocks over the buffer (vector in logical px per 1/30 s, heal time, heal length)
    int gw, gh;
    float gsz;                                      // block size, buffer px
    float *mv;
    double *heal;
    float *hdur;
    unsigned char *act;
    int nmosh;
    double hold_until, bloom_until;                 // max: the wake holds still, then blooms outward
    float plane_x, plane_y;                         // max: the pure-planes split this frame (logical px)
    bool planes_rgb;
    struct zg_inst front[ZG_INST_MAX];
    int nfront;
    struct zg_dust dust[ZG_PART_MAX];
    int ndust;
    float box[4], prev_box[4];                      // buffer px: what changed (current, previous)
    struct fx_footprint fp_front, fp_pass;          // this frame's support of the front and pass strips
    struct fx_pass pass;
};

// ------------------------------------------------------------------------------------------------ helpers
static uint32_t zg_hash(uint32_t a, uint32_t b, uint32_t c) {
    uint32_t h = a * 0x9E3779B1u ^ (b + 0x7F4A7C15u) * 0x85EBCA77u ^ (c + 0x165667B1u) * 0xC2B2AE3Du;
    h ^= h >> 15; h *= 0x2C1B3C6Du; h ^= h >> 12; h *= 0x297A2D39u; h ^= h >> 15;
    return h ? h : 1;
}
struct zg_rng { uint32_t s; };
static struct zg_rng zg_rng_at(uint32_t a, uint32_t b, uint32_t c) { return (struct zg_rng){zg_hash(a, b, c)}; }
static float zr(struct zg_rng *r) {
    r->s ^= r->s << 13; r->s ^= r->s >> 17; r->s ^= r->s << 5;
    return (r->s >> 8) * (1.0f / 16777216.0f);
}
static float zn(struct zg_rng *r) {
    float u = fmaxf(zr(r), 1e-7f), v = zr(r);
    return sqrtf(-2.0f * logf(u)) * cosf(6.2831853f * v);
}
static int zpois(struct zg_rng *r, float lam) {
    if (lam <= 0) return 0;
    if (lam > 30) return (int)lroundf(lam + sqrtf(lam) * zn(r));
    float L = expf(-lam), p = 1;
    int k = 0;
    do { k++; p *= zr(r); } while (p > L && k < 64);
    return k - 1;
}
static float zg_smooth(float a, float b, float x) {
    float t = fminf(fmaxf((x - a) / (b - a), 0.0f), 1.0f);
    return t * t * (3 - 2 * t);
}
static struct zg_inst *zg_push(struct zg_inst *list, int *n) {
    if (*n >= ZG_INST_MAX) return NULL;
    struct zg_inst *q = &list[(*n)++];
    memset(q, 0, sizeof *q);
    return q;
}
static struct zg_inst *zg_add(struct zalgo *s, int kind) {
    if (s->fn[kind] >= ZG_LIST) return NULL;
    struct zg_inst *q = &s->fl[kind][s->fn[kind]++];
    memset(q, 0, sizeof *q);
    return q;
}
static void zg_burst(struct zalgo *s, double t0, float dur, float amp, int kind) {
    if (s->nbursts >= ZG_BURSTS || amp <= 0.01f || dur <= 0) return;
    s->bursts[s->nbursts++] = (struct zg_burst){t0, dur, amp, kind};
    if (t0 + dur > s->last_end) s->last_end = t0 + dur;
}
static void zg_grow(float b[4], float x0, float y0, float x1, float y1) {
    if (b[2] <= b[0]) { b[0] = x0; b[1] = y0; b[2] = x1; b[3] = y1; return; }
    b[0] = fminf(b[0], x0); b[1] = fminf(b[1], y0); b[2] = fmaxf(b[2], x1); b[3] = fmaxf(b[3], y1);
}

// Compile without exiting on error (create() returns NULL and the plasma takes over).
static GLuint zg_stage(GLenum type, const char *body) {
    size_t n = strlen(zg_common_src) + strlen(body) + 1;
    char *src = malloc(n);
    snprintf(src, n, "%s%s", zg_common_src, body);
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
        fprintf(stderr, "cursor-fluid: zalgo shader: %s\n", log);
        glDeleteShader(s);
        return 0;
    }
    return s;
}
static GLuint zg_link(const char *fs_body) {
    GLuint kept = fx_program_kept(zg_quad_vs, fs_body);
    if (kept) return kept;
    GLuint vs = zg_stage(GL_VERTEX_SHADER, zg_quad_vs), fs = vs ? zg_stage(GL_FRAGMENT_SHADER, fs_body) : 0;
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
        fprintf(stderr, "cursor-fluid: zalgo link: %s\n", log);
        glDeleteProgram(p);
        return 0;
    }
    glUseProgram(p);
    GLint l;
    if ((l = glGetUniformLocation(p, "uNoise")) >= 0) glUniform1i(l, 0);
    if ((l = glGetUniformLocation(p, "uCur")) >= 0) glUniform1i(l, 1);
    return fx_program_keep(zg_quad_vs, fs_body, p);
}

// The stand-in cursor until Outline feeds the real one: a plain arrow (white body, dark outline), 64 px tall,
// supersampled. Only its silhouette and brightness matter (ghosts are one-color copies; the ring centers on it).
static void zg_standin_cursor(struct zalgo *s, float lh) {
    static const float P[7][2] = {{0, 0}, {0, 36}, {9, 28}, {15, 42}, {22, 39}, {16, 26}, {28, 26}};
    int W = 48, Hh = 64;
    static unsigned char px[48 * 64 * 4];
    static bool made;
    for (int y = 0; y < Hh && !made; y++)
        for (int x = 0; x < W; x++) {
            int in = 0, edge = 0;
            for (int sy = 0; sy < 4; sy++)
                for (int sx = 0; sx < 4; sx++) {
                    float qx = (x + (sx + 0.5f) / 4) / 1.45f - 1.0f, qy = (y + (sy + 0.5f) / 4) / 1.45f - 1.0f;
                    bool inside = false;
                    float dmin = 1e9f;
                    for (int i = 0, j = 6; i < 7; j = i++) {
                        float xi = P[i][0], yi = P[i][1], xj = P[j][0], yj = P[j][1];
                        if (((yi > qy) != (yj > qy)) && qx < (xj - xi) * (qy - yi) / (yj - yi) + xi) inside = !inside;
                        float ex = xj - xi, ey = yj - yi, t = fminf(fmaxf(((qx - xi) * ex + (qy - yi) * ey) / (ex * ex + ey * ey), 0), 1);
                        dmin = fminf(dmin, hypotf(qx - xi - t * ex, qy - yi - t * ey));
                    }
                    if (inside) { in++; if (dmin < 1.6f) edge++; }
                }
            float a = in / 16.0f, e = edge / 16.0f, w = a - e;   // body white, edge dark
            unsigned char *p = &px[4 * (y * W + x)];
            p[0] = p[1] = p[2] = (unsigned char)lroundf(fminf(w * 245 + e * 10, 255));
            p[3] = (unsigned char)lroundf(a * 255);
        }
    glBindTexture(GL_TEXTURE_2D, s->cur_tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, W, Hh, 0, GL_RGBA, GL_UNSIGNED_BYTE, px);
    made = true;
    float k = lh / 64.0f;
    s->cur_w = W; s->cur_h = Hh;
    s->cur_lw = W * k; s->cur_lh = lh;
    s->cur_hot_x = 1.45f * k; s->cur_hot_y = 1.45f * k;
    s->cur_feed = false;
}

static void zalgo_destroy(void *st) {
    struct zalgo *s = st;
    if (!s) return;
    if (s->cur_tex) glDeleteTextures(1, &s->cur_tex);
    if (s->vbo) glDeleteBuffers(1, &s->vbo);
    free(s->mv);
    free(s->heal);
    free(s->hdur);
    free(s->act);
    if (s->vao) glDeleteVertexArrays(1, &s->vao);
    free(s);
}

static GLuint zg_noise_texture(void) {  // always the same picture: made once, kept for the daemon's life
    static GLuint kept;
    if (kept) return kept;
    unsigned char *nz = malloc(128 * 128 * 4);
    struct zg_rng r = zg_rng_at(7, 11, 13);
    for (int i = 0; i < 128 * 128 * 4; i++) nz[i] = (unsigned char)(zr(&r) * 255.999f);
    glGenTextures(1, &kept);
    glBindTexture(GL_TEXTURE_2D, kept);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 128, 128, 0, GL_RGBA, GL_UNSIGNED_BYTE, nz);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
    free(nz);
    return kept;
}

static void *zalgo_create(const struct fx_input *in) {
    struct zalgo *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    s->p_field = zg_link(zg_field_fs);
    s->p_front = zg_link(zg_front_fs);
    if (!s->p_field || !s->p_front) {
        zalgo_destroy(s);
        return NULL;
    }
    s->noise = zg_noise_texture();
    glGenTextures(1, &s->cur_tex);
    glBindTexture(GL_TEXTURE_2D, s->cur_tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    zg_standin_cursor(s, in->p[ZG_CURSOR_SIZE]);
    glGenVertexArrays(1, &s->vao);
    glGenBuffers(1, &s->vbo);
    glBindVertexArray(s->vao);
    glBindBuffer(GL_ARRAY_BUFFER, s->vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof(struct zg_inst) * ZG_INST_MAX, NULL, GL_DYNAMIC_DRAW);
    for (int i = 0; i < 3; i++) {
        glEnableVertexAttribArray(i);
        glVertexAttribPointer(i, 4, GL_FLOAT, GL_FALSE, sizeof(struct zg_inst), (void *)(sizeof(float) * 4 * i));
        glVertexAttribDivisor(i, 1);
    }
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    s->gsz = 16 * in->scale;
    s->gw = (int)ceilf(in->bw / s->gsz) + 1;
    s->gh = (int)ceilf(in->bh / s->gsz) + 1;
    s->mv = calloc((size_t)s->gw * s->gh * 2, sizeof *s->mv);
    s->heal = calloc((size_t)s->gw * s->gh, sizeof *s->heal);
    s->hdur = calloc((size_t)s->gw * s->gh, sizeof *s->hdur);
    s->act = calloc((size_t)s->gw * s->gh, 1);
    if (!s->mv || !s->heal || !s->hdur || !s->act) {
        zalgo_destroy(s);
        return NULL;
    }
    s->rest_t0 = -1;
    s->vis = 1;
    s->t_prev = in->t;
    return s;
}

// ------------------------------------------------------------------------------------------------ the model
// The turning: 1 while it spins, easing to 0 over the wind-down; its angle integrates the slowing speed.
static float zg_rot_amount(const float *P, float age) {
    float spin = P[ZG_SPIN], wd = P[ZG_WIND_DOWN];
    if (age < spin) return 1;
    if (wd <= 0) return 0;
    return 1 - zg_smooth(spin, spin + wd, age);
}
static float zg_rot_angle(const float *P, float age) {
    float w = 6.2831853f / P[ZG_TURN], spin = P[ZG_SPIN], wd = P[ZG_WIND_DOWN];
    if (age <= spin) return w * age;
    float k = wd > 0 ? fminf(1, (age - spin) / wd) : 1;
    return w * spin + w * wd * (k - k * k * k + 0.5f * k * k * k * k);   // integral of w (1 - smoothstep)
}
static float zg_rest_end(const float *P, bool chill) {   // seconds after the stop when the shimmer has faded
    float sh = ZG_SHIMMER_MIN[(int)P[ZG_SHIMMER]] * 60;
    if (chill) sh = fminf(sh, 60);
    return sh + ZG_FADE;
}

static float zg_bleed(const struct zalgo *s, const float *P, float sc);
static void zalgo_update(void *st, const struct fx_input *in, struct fx_result *r) {
    struct zalgo *s = st;
    const float *P = in->p;
    float sc = in->scale;
    double t = in->t;
    float dt = (float)fmin(fmax(t - s->t_prev, 0.0), 0.25);
    s->t_prev = t;
    float S = P[ZG_GLITCH];
    s->S = S;
    bool reduce = P[ZG_REDUCE_FLASHING] < 0.5f;

    // ---- the cursor: its image for ghosts, its size and body for the ring
    const struct fx_cursor *cu = in->cursor;
    bool visible = !cu || cu->visible;
    if (cu && cu->serial != s->cur_serial) {
        s->cur_serial = cu->serial;
        if (cu->visible && cu->has_pixels && cu->rgba && cu->w > 0 && cu->h > 0 && cu->scale > 0) {
            glBindTexture(GL_TEXTURE_2D, s->cur_tex);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, cu->w, cu->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, cu->rgba);
            s->cur_w = cu->w; s->cur_h = cu->h;
            s->cur_lw = cu->w / cu->scale; s->cur_lh = cu->h / cu->scale;
            s->cur_hot_x = cu->hot_x; s->cur_hot_y = cu->hot_y;
            s->cur_feed = true;
        } else if (cu->visible && !cu->has_pixels)
            zg_standin_cursor(s, cu->logical_h > 0 ? cu->logical_h : P[ZG_CURSOR_SIZE]);
    } else if (!cu && (s->cur_feed || fabsf(s->cur_lh - P[ZG_CURSOR_SIZE]) > 0.5f)) {
        zg_standin_cursor(s, P[ZG_CURSOR_SIZE]);
        s->cur_serial = 0;
    }
    s->vis = visible ? fminf(1, s->vis + dt / 0.25f) : fmaxf(0, s->vis - dt / 0.5f);

    // ---- pointer dynamics (logical px/s)
    if (in->moved && in->dt > 0) {
        float d = (float)fmax(in->dt, 1.0 / 240);
        s->vx = (in->x1 - in->x0) / sc / d;
        s->vy = (in->y1 - in->y0) / sc / d;
    } else if (!in->moved) { s->vx *= powf(0.5f, dt * 30); s->vy *= powf(0.5f, dt * 30); }
    float sp = in->moved ? hypotf(s->vx, s->vy) : 0;
    s->speed = fmaxf(sp, s->speed * powf(0.82f, dt * 30));
    if (in->moved) s->rest_t0 = -1;
    else if (s->rest_t0 < 0) s->rest_t0 = t - fmin(in->still, 0.0);
    float age = in->moved ? 0 : (float)fmax(in->still, 0.0);
    s->rest_age = age;
    // ---- bursts (p2-README.md "Timing"): landings, clicks, settling, idle gaps, a new window; typing holds idle off
    {
        float BR = P[ZG_BURSTS];
        bool typing = in->last_key > 0 && t - in->last_key < 1.0;
        float rot0 = zg_rot_amount(P, age), end0 = zg_rest_end(P, in->chill);
        if (sp > 1500) { s->fast_t = t; s->landed = false; }
        if (in->moved) { s->settle_done = false; s->moved_once = true; }
        int nb = 0;
        for (int i = 0; i < s->nbursts; i++)
            if (t < s->bursts[i].t0 + s->bursts[i].dur) s->bursts[nb++] = s->bursts[i];
        s->nbursts = nb;
        if (BR > 0 && in->has_pos && visible) {
            struct zg_rng br = zg_rng_at((uint32_t)floor(t * 1000), 9, 0xB5);
            if (!s->landed && s->fast_t > 0 && sp < 300 && t - s->fast_t < 0.12) {   // a fast swipe just landed
                s->landed = true;
                zg_burst(s, t, zg_at(ZL_LAND_D, S), zg_at(ZL_LAND_A, S), ZB_LAND);
                zg_burst(s, t + 0.35, zg_at(ZL_STUT_D, S), zg_at(ZL_STUT_A, S), ZB_STUTTER);   // the residual stutter
            }
            if (in->last_click > s->click_seen && t >= in->last_click) {
                s->click_seen = in->last_click;
                if (t - in->last_click < 0.5) zg_burst(s, t, zg_at(ZL_CLICK_D, S), zg_at(ZL_CLICK_A, S), ZB_CLICK);
            }
            if (in->last_window > s->window_seen && t >= in->last_window) { s->window_seen = in->last_window; s->window_due = in->last_window + 0.06; }
            float mingap = zg_at(ZL_IDLE_MIN, S) / BR;
            bool free_ = t > s->last_end + mingap;
            if (s->window_due > 0 && t >= s->window_due) {   // as if the window's glitch were contagious
                s->window_due = 0;
                if (free_) zg_burst(s, t, 0.10f + 0.12f * zr(&br), zg_at(ZL_IDLE_A, S), ZB_WINDOW);
            }
            if (!in->moved && s->moved_once && !s->settle_done && age >= 1.0f && !typing) {   // one hiccup as it settles
                s->settle_done = true;
                if (free_) {
                    zg_burst(s, t, zg_at(ZL_SETTLE_D, S), zg_at(ZL_SETTLE_A, S), ZB_SETTLE);
                    if (S > 0.775f) zg_burst(s, t + 0.2, 0.08f, 0.6f, ZB_STUTTER);
                }
            }
            if (!in->moved && age > 1.5f && !typing && age < end0 - ZG_FADE) {   // now and then at rest; rarer once it stops turning
                float mean = zg_at(ZL_IDLE_MEAN, S) / BR * (rot0 > 0.01f ? 1 : 4);
                if (s->next_idle <= 0)
                    s->next_idle = t + mingap + (mean > mingap ? -logf(fmaxf(zr(&br), 1e-4f)) * (mean - mingap) : 0);
                else if (t >= s->next_idle) {
                    if (free_) {
                        float a = zg_at(ZL_IDLE_A, S);
                        zg_burst(s, t, 0.10f + 0.12f * zr(&br), a, ZB_IDLE);
                        if (zr(&br) < zg_at(ZL_DOUBLE, S)) zg_burst(s, t + 0.2 + 0.15 * zr(&br), 0.06f + 0.04f * zr(&br), a * 0.7f, ZB_IDLE);
                    }
                    s->next_idle = 0;
                }
            } else if (in->moved) s->next_idle = 0;
        }
        s->burst = 0; s->bt = 0; s->bkind = -1; s->b0 = 0;
        for (int i = 0; i < s->nbursts; i++) {
            const struct zg_burst *q = &s->bursts[i];
            if (t >= q->t0 && t < q->t0 + q->dur && q->amp > s->burst) {
                s->burst = q->amp; s->bt = (float)(t - q->t0); s->bkind = q->kind; s->b0 = q->t0;
            }
        }
    }
    float burst = s->burst;
    float E = fminf(1, s->speed / 2400 + 0.8f * burst);
    s->E = E;

    // ---- base field (p2 base): haze, steps, split
    s->field_r = zg_at(ZL_FIELD, S) * (0.55f + 0.45f * E);
    s->haze = (zg_at(ZL_HAZE0, S) + zg_at(ZL_HAZE1, S) * E) * P[ZG_BEND];
    float stepE = fmaxf(0, E - 0.18f) * zg_at(ZL_STEPK, S) * P[ZG_STEPS];
    s->cell = 1;
    const float cells[5] = {2, 4, 8, 16, 24};
    for (int i = 0; i < 5; i++)
        if (stepE >= cells[i] * 0.5f) s->cell = cells[i];
    s->split = (zg_at(ZL_PR0, S) + zg_at(ZL_PR1, S) * E) * P[ZG_SPLIT];
    float vl = hypotf(s->vx, s->vy);
    s->mdx = vl > 1 ? s->vx / vl : 1; s->mdy = vl > 1 ? s->vy / vl : 0;
    s->k = fminf(1, s->speed / 1400);

    // ---- the resting sequence
    s->rest_w = E < 0.08f ? zg_smooth(0.2f, 1.2f, age) : 0;
    s->rot_amt = zg_rot_amount(P, age) * (in->chill ? (age < 20 ? 1 : 0) : 1);
    s->rot_ang = zg_rot_angle(P, age);
    float end = zg_rest_end(P, in->chill);
    s->shim = age < end - ZG_FADE ? 1 : 1 - zg_smooth(end - ZG_FADE, end, age);
    int am = (int)P[ZG_IDLE];
    float L = zg_at(ZL_REST, S);
    s->rest_r = ZG_AMOUNT[am][0] * L;
    s->rest_haze = ZG_AMOUNT[am][1] * L * s->shim * P[ZG_BEND];
    s->rest_split = ZG_AMOUNT[am][2] * L * s->shim * P[ZG_SPLIT];

    // ---- tears and slips (12 Hz ticks; none with reduce flashing): SHOVE instances
    memset(s->fn, 0, sizeof s->fn);
    struct zg_inst *b = zg_add(s, ZK_BASE);   // the reach box
    s->reach = zg_at(ZL_REACH, S);
    bool rest_only = s->rest_w >= 0.999f;
    float rest_reach = fminf(FX_REACH_MAX, s->rest_r + 24);
    float reach_now = rest_only ? rest_reach : fminf(FX_REACH_MAX, s->reach);
    // the base quad covers only the field itself (bursts and shards reach further with their own rectangles)
    float R = fminf(reach_now, fmaxf(s->rest_w < 0.999f ? s->field_r : 0, s->rest_w > 0.001f ? s->rest_r : 0) + 4) * sc;
    b->r[0] = floorf(in->x1 - R); b->r[1] = floorf(in->y1 - R); b->r[2] = ceilf(2 * R); b->r[3] = ceilf(2 * R);
    if (in->has_pos && s->vis > 0.01f && !reduce) {
        uint32_t tick = (uint32_t)floor(t * 12);
        struct zg_rng rr = zg_rng_at(tick, 1, 0x7EA2);
        float aw = 1 - s->rest_w;   // active tears
        int n = aw > 0.01f ? zpois(&rr, (zg_at(ZL_TEAR0, S) + zg_at(ZL_TEAR1, S) * E) * P[ZG_TEARS] * aw) : 0;
        for (int i = 0; i < n; i++) {
            float y = in->y1 / sc + zn(&rr) * 80, h = 1 + floorf(zr(&rr) * 3);
            float sh = (zr(&rr) < 0.5f ? -1 : 1) * (2 + zg_at(ZL_TEARPX, S) * zr(&rr) * (0.4f + E));
            float dy = fabsf(y - in->y1 / sc), fr = s->field_r * 0.82f;   // where the field's mask is above ~0.3
            if (dy >= fr) continue;
            float hx = sqrtf(fr * fr - dy * dy);
            struct zg_inst *q = zg_add(s, ZK_SHOVE);
            if (!q) break;
            q->r[0] = floorf(in->x1 - hx * sc); q->r[1] = floorf(y * sc); q->r[2] = ceilf(2 * hx * sc); q->r[3] = ceilf(h * sc);
            q->a[0] = sh;
        }
        if (s->rest_w > 0.01f && s->shim > 0.001f) {   // resting: the occasional tiny tear (restless: small slips)
            float rr0 = s->rest_r;
            if (zr(&rr) < ZG_AMOUNT[am][3] / 12 * s->shim * P[ZG_TEARS]) {
                float y = in->y1 / sc + zn(&rr) * rr0 * 0.35f, h = 1 + floorf(zr(&rr) * 2);
                float dy = fabsf(y - in->y1 / sc), fr = rr0 * 0.75f;
                if (dy < fr) {
                    float hx = sqrtf(fr * fr - dy * dy);
                    struct zg_inst *q = zg_add(s, ZK_SHOVE);
                    if (q) {
                        q->r[0] = floorf(in->x1 - hx * sc); q->r[1] = floorf(y * sc); q->r[2] = ceilf(2 * hx * sc); q->r[3] = ceilf(h * sc);
                        q->a[0] = (zr(&rr) < 0.5f ? -1 : 1) * (3 + 5 * zr(&rr));
                    }
                }
            }
            if (ZG_AMOUNT[am][4] > 0 && zr(&rr) < ZG_AMOUNT[am][4] / 12 * s->shim * P[ZG_TEARS]) {
                float y = in->y1 / sc + zn(&rr) * rr0 * 0.3f, h = 4 + floorf(zr(&rr) * 10);
                float dy = fabsf(y - in->y1 / sc), fr = rr0 * 0.8f;
                if (dy < fr) {
                    float hx = sqrtf(fr * fr - dy * dy);
                    struct zg_inst *q = zg_add(s, ZK_SHOVE);
                    if (q) {
                        q->r[0] = floorf(in->x1 - hx * sc); q->r[1] = floorf(y * sc); q->r[2] = ceilf(2 * hx * sc); q->r[3] = ceilf(h * sc);
                        q->a[0] = (zr(&rr) < 0.5f ? -1 : 1) * (2 + 3 * zr(&rr));
                    }
                }
            }
        }
    }

    // ---- colors (the deck's, resolved by fluid/lib/mouse.py): cyan, magenta, indigo, fg, red, bg
    static const unsigned zg_deck[6] = {0x00e8ff, 0xff2bd6, 0x5f6bff, 0xeeedff, 0xff3b5c, 0x07060b};
    for (int i = 0; i < 6; i++) {
        if (in->c[0].n > i) memcpy(s->pal[i], in->c[0].rgb[i], sizeof s->pal[i]);
        else fx_hex(zg_deck[i], s->pal[i]);
    }

    // ---- dust (p2 emit): shed by the pointer, drifting out and up on a 2 px grid, dying with a flicker
    {
        struct zg_rng er = zg_rng_at((uint32_t)floor(t * 60), 2, 0xD057);
        float rate = (zg_at(ZL_FLECK0, S) + zg_at(ZL_FLECK1, S) * fminf(1, s->speed / 1800)) * (1 - zg_at(ZL_SHARD, S)) * P[ZG_DUST];
        if (in->chill) rate *= 0.5f;
        if (!in->has_pos || !visible || s->rest_w > 0.5f) rate = 0;   // none at rest: the resting sequence runs at 12-20 fps
        int n = zpois(&er, rate * dt);
        for (int i = 0; i < n && s->ndust < ZG_PART_MAX; i++) {
            struct zg_dust *d = &s->dust[s->ndust++];
            float ang = zr(&er) * 6.2831853f, rad = 8 + 30 * zr(&er), v = 10 + 35 * zr(&er);
            d->x = in->x1 / sc + cosf(ang) * rad; d->y = in->y1 / sc + sinf(ang) * rad;
            d->vx = -s->vx * 0.06f + cosf(ang) * v; d->vy = -s->vy * 0.06f + sinf(ang) * v - 18;
            d->t0 = t; d->life = 0.5f + 1.0f * zr(&er);
            float sz[4] = {2, 3, 3, 4};
            d->size = sz[(int)(zr(&er) * 3.999f)];
            int ci[5] = {0, 1, 3, 4, 2};
            memcpy(d->col, s->pal[ci[(int)(zr(&er) * 4.999f)]], sizeof d->col);
            d->seed = er.s;
        }
        int k = 0;
        for (int i = 0; i < s->ndust; i++) {
            struct zg_dust *d = &s->dust[i];
            if (t - d->t0 > d->life) continue;
            float f = powf(0.97f, dt * 30);
            d->vx *= f; d->vy *= f;
            d->x += d->vx * dt; d->y += d->vy * dt;
            s->dust[k++] = *d;
        }
        s->ndust = k;
    }

    // ---- a burst's look (re-rolled at 20 Hz; reduce flashing holds one pattern per burst): band slips with a few
    // rotten blocks riding in them, combing on motion, a roll band on landings and settles
    if (s->burst > 0 && in->has_pos && s->vis > 0.01f) {
        float amp = s->burst, px = in->x1 / sc, py = in->y1 / sc;
        uint32_t tick = reduce ? 0 : (uint32_t)floor(t * 20);
        struct zg_rng gr = zg_rng_at(tick, (uint32_t)(s->b0 * 1000), 0x51C0u ^ (uint32_t)s->bkind);
        for (float y = py - 260; y < py + 260;) {
            float bh = 3 + floorf(zr(&gr) * 27);
            float dyb = fmaxf(fabsf(y - py), fabsf(y + bh - py)), Rb = reach_now - 4;
            float hx = dyb < Rb ? sqrtf(Rb * Rb - dyb * dyb) : 0;   // bands stay inside the reach
            if (zr(&gr) < zg_at(ZL_BAND_P, S) + 0.3f * amp && hx > 8) {
                float xw = 80 + 200 * zr(&gr), xc = px + zn(&gr) * 60;
                float xa = fmaxf(xc - xw, px - hx), xb = fminf(xc + xw, px + hx);
                if (xb - xa < 8) { y += bh; continue; }
                xc = (xa + xb) / 2; xw = (xb - xa) / 2;
                float sh = zn(&gr) * (zg_at(ZL_BS0, S) + zg_at(ZL_BS1, S) * amp) * P[ZG_BURST_SIZE];
                struct zg_inst *q = zg_add(s, ZK_SHOVE);
                if (q) {
                    q->r[0] = floorf((xc - xw) * sc); q->r[1] = floorf(y * sc); q->r[2] = ceilf(2 * xw * sc); q->r[3] = ceilf(bh * sc);
                    q->a[0] = sh; q->a[1] = (1.5f + 4 * amp) * (sh < 0 ? -1 : 1);
                }
                if (!reduce && zr(&gr) < zg_at(ZL_MACRO, S) * 2 * P[ZG_BLOCKS]) {
                    int nbk = 1 + (int)(zr(&gr) * 2.999f);
                    for (int k = 0; k < nbk; k++) {
                        float bx = floorf((xc - xw + zr(&gr) * 2 * xw) / 16) * 16, by = floorf(y / 16) * 16;
                        struct zg_inst *q2 = zg_add(s, ZK_BLOCK);
                        if (!q2) break;
                        q2->r[0] = floorf(bx * sc); q2->r[1] = floorf(by * sc); q2->r[2] = ceilf(16 * sc); q2->r[3] = ceilf(16 * sc);
                        float u = zr(&gr);
                        q2->a[0] = u < 0.35f ? 0 : u < 0.6f ? 1 : u < 0.8f ? 2 : 3;   // wrong place, bleed, flat, swapped
                        q2->a[1] = floorf(zr(&gr) * 7 - 3) * 16; q2->a[2] = floorf(zr(&gr) * 3 - 1) * 16;
                        q2->a[3] = floorf(zr(&gr) * 2.999f);
                    }
                }
            }
            y += bh;
        }
        float comb = fmaxf(-20, fminf(20, s->vx * (float)fmax(in->dt, 1 / 60.0) * 0.5f));   // odd lines lag half a frame
        if (!reduce && fabsf(comb) > 0.5f) {
            struct zg_inst *q = zg_add(s, ZK_COMB);
            if (q) { memcpy(q->r, b->r, sizeof q->r); q->a[0] = comb; }
        }
        if (!reduce && (s->bkind == ZB_LAND || s->bkind == ZB_SETTLE)) {
            struct zg_rng rr2 = zg_rng_at((uint32_t)(s->b0 * 1000), 77, 3);
            if (zr(&rr2) < zg_at(ZL_ROLL, S)) {
                float y0 = py + zn(&rr2) * 50, h = 40 + 60 * zr(&rr2), roll = fmodf((float)fmod(t * 500, 10000), h);
                float dyb = fmaxf(fabsf(y0 - py), fabsf(y0 + h - py)), Rb = reach_now - 4;
                float hx = fminf(260, dyb < Rb ? sqrtf(Rb * Rb - dyb * dyb) : 0);
                struct zg_inst *q = hx > 8 ? zg_add(s, ZK_ROLL) : NULL;
                if (q) {
                    q->r[0] = floorf((px - hx) * sc); q->r[1] = floorf(y0 * sc); q->r[2] = ceilf(2 * hx * sc); q->r[3] = ceilf(h * sc);
                    q->a[0] = q->r[1]; q->a[1] = h * sc; q->a[2] = roll * sc;
                }
            }
        }
    }

    // ---- max (glitch above 0.775): each layer's own extreme (p2-README.md "Max"). Planes and slabs re-roll at 20 Hz (held
    // per burst with reduce flashing); loss of hold is left out with reduce flashing
    bool gloves = S > 0.775f;
    s->plane_x = s->plane_y = 0;
    s->planes_rgb = false;
    if (gloves && in->has_pos && s->vis > 0.01f) {
        float px = in->x1 / sc, py = in->y1 / sc;
        uint32_t tk = reduce ? (uint32_t)(s->b0 * 1000) : (uint32_t)floor(t * 20);
        if (s->burst > 0.5f || s->speed > 1500) {   // prism: the split blows out into pure RGB planes
            struct zg_rng pr = zg_rng_at(tk, 6, 0x9A7E);
            float ang = s->burst > 0.5f ? zr(&pr) * 6.2831853f : atan2f(s->mdy, s->mdx), mag = (16 + 26 * zr(&pr)) * P[ZG_SPLIT];
            s->plane_x = mag * cosf(ang); s->plane_y = mag * sinf(ang) * 0.5f;
            s->planes_rgb = true;
        }
        if (s->burst > 0.4f) {   // heat: the steps shear into slanted slabs
            struct zg_rng sr2 = zg_rng_at(tk, 7, 0x51AB);
            int ns = 2 + (int)(zr(&sr2) * 2.999f);
            for (int i = 0; i < ns; i++) {
                float y0 = py + zn(&sr2) * 100, h = 24 + 52 * zr(&sr2), base = zn(&sr2) * 50, shear = zn(&sr2) * 0.9f;
                float xw = 140 + 180 * zr(&sr2), xc = px + zn(&sr2) * 40;
                float dyb = fmaxf(fabsf(y0 - py), fabsf(y0 + h - py)), Rb = reach_now - 4, hx = dyb < Rb ? sqrtf(Rb * Rb - dyb * dyb) : 0;
                float xa = fmaxf(xc - xw, px - hx), xb = fminf(xc + xw, px + hx);
                if (xb - xa < 8) continue;
                struct zg_inst *q = zg_add(s, ZK_SLAB);
                if (!q) break;
                q->r[0] = floorf(xa * sc); q->r[1] = floorf(y0 * sc); q->r[2] = ceilf((xb - xa) * sc); q->r[3] = ceilf(h * sc);
                q->a[0] = base; q->a[1] = shear;
            }
        }
        if (!reduce && s->bkind == ZB_LAND && s->bt < 0.17f) {   // sync slip: the whole reach loses hold for a few frames
            struct zg_rng lr = zg_rng_at((uint32_t)(s->b0 * 1000), 8, 0x10F7);
            float R2 = reach_now * sc;
            struct zg_inst *q = zg_add(s, ZK_HOLD);
            if (q) {
                q->r[0] = floorf(in->x1 - R2); q->r[1] = floorf(in->y1 - R2); q->r[2] = ceilf(2 * R2); q->r[3] = ceilf(2 * R2);
                q->a[0] = 0.6f + 0.8f * zr(&lr); q->a[1] = fmodf((float)fmod(t * 1400, 10000), 260);
                q->a[2] = fmodf((float)fmod(t * 900, 10000), 180) - 90; q->a[3] = 10 * (zr(&lr) < 0.5f ? -1 : 1);
            }
            struct zg_rng yr = zg_rng_at((uint32_t)floor(t * 60), 9, 0x5E1);
            int nl = 2 + (int)(zr(&yr) * 2.999f);
            for (int i = 0; i < nl; i++) {   // white-hot sync lines
                struct zg_inst *z = zg_add(s, ZK_ADD);
                if (!z) break;
                float y = in->y1 + (zr(&yr) * 2 - 1) * R2 * 0.8f;
                z->r[0] = floorf(in->x1 - R2); z->r[1] = floorf(y); z->r[2] = ceilf(2 * R2); z->r[3] = ceilf(2 * sc);
                z->a[0] = floorf(zr(&yr) * 2.999f);
            }
        }
    }

    // ---- shards: little rectangles carrying a palette-faulted copy of where they broke off, drifting away (a hard
    // offset back to the birthplace plus an op); they live inside the reach
    {
        uint32_t tick15s = (uint32_t)floor(t * 15);
        struct zg_rng sr = zg_rng_at((uint32_t)floor(t * 60), 3, 0x5A4D);
        float rate = (zg_at(ZL_FLECK0, S) + zg_at(ZL_FLECK1, S) * fminf(1, s->speed / 1800)) * zg_at(ZL_SHARD, S) * P[ZG_SHARDS];
        if (in->chill) rate *= 0.5f;
        if (!in->has_pos || !visible || s->rest_w > 0.5f) rate = 0;
        int n = zpois(&sr, rate * dt);
        if (s->burst > 0 && s->bt < dt * 1.5f && P[ZG_SHARDS] > 0 && in->has_pos && visible) n += zpois(&sr, 2 * s->burst * P[ZG_SHARDS]);
        for (int i = 0; i < n && s->nshards < ZG_SHARD_MAX; i++) {
            struct zg_shard *q = &s->shards[s->nshards++];
            float ang = zr(&sr) * 6.2831853f, rad = 8 + 30 * zr(&sr), v = 10 + 35 * zr(&sr);
            q->bx = q->x = in->x1 / sc + cosf(ang) * rad; q->by = q->y = in->y1 / sc + sinf(ang) * rad;
            q->vx = (-s->vx * 0.04f + cosf(ang) * v) * 0.7f; q->vy = (-s->vy * 0.04f + sinf(ang) * v - 18) * 0.7f;
            q->w = (1 + floorf(zr(&sr) * 2)) * 8; q->h = (1 + floorf(zr(&sr) * 2)) * 4;
            q->t0 = t; q->life = 0.3f + 0.5f * zr(&sr);
            float u = zr(&sr);
            q->op = u < 0.5f ? FX_OP_RAMP : u < 0.75f ? FX_OP_POSTERIZE : FX_OP_PERMUTE;
            q->arg = q->op == FX_OP_PERMUTE ? (int)(zr(&sr) * 2.999f) : 0;
            q->seed = sr.s;
        }
        int k = 0;
        float lim = (in->has_pos ? reach_now : 0) - 40;
        for (int i = 0; i < s->nshards; i++) {
            struct zg_shard *q = &s->shards[i];
            if (t - q->t0 > q->life) continue;
            float f = powf(0.97f, dt * 30);
            q->vx *= f; q->vy *= f; q->x += q->vx * dt; q->y += q->vy * dt;
            if (hypotf(q->x - in->x1 / sc, q->y - in->y1 / sc) > lim || hypotf(q->x - q->bx, q->y - q->by) > 60) continue;
            s->shards[k++] = *q;
            float fade = (float)(t - q->t0) / q->life;
            if (!reduce && fade > 0.7f && (tick15s + (q->seed % 3)) % 2) continue;   // dying: a 7.5 Hz flicker
            struct zg_inst *z = zg_add(s, ZK_SHARD);
            if (!z) continue;
            float x = floorf(q->x / 2) * 2, y = floorf(q->y / 2) * 2;
            z->r[0] = floorf(x * sc); z->r[1] = floorf(y * sc); z->r[2] = ceilf(q->w * sc); z->r[3] = ceilf(q->h * sc);
            z->a[0] = q->bx - x; z->a[1] = q->by - y; z->a[2] = (float)q->op; z->a[3] = (float)q->arg;
        }
        s->nshards = k;
    }

    // ---- ghost cursors: one-color copies of the real cursor peeling off on clicks, landings and fast moves; they hang,
    // flicker, slice and die (reduce flashing: they fade)
    {
        struct zg_rng gr = zg_rng_at((uint32_t)floor(t * 60), 4, 0x6057);
        int g = 0;
        float GM = P[ZG_GHOSTS];
        if (GM > 0 && in->has_pos && visible) {
            if (s->speed > 1100) g += zpois(&gr, zg_at(ZL_GH_FAST, S) * GM * dt);
            if (s->burst > 0 && s->bt < dt * 1.5f) {
                if (s->bkind == ZB_CLICK) g += (int)lroundf(zg_at(ZL_GH_CLICK, S) * GM);
                else if (s->bkind == ZB_LAND) g += (int)lroundf(zg_at(ZL_GH_LAND, S) * GM);
                else if (s->bkind == ZB_IDLE && zr(&gr) < 0.5f * S * GM) g += 1;
            }
        }
        for (int i = 0; i < g && s->nghosts < ZG_GHOST_MAX; i++) {
            struct zg_ghost *q = &s->ghosts[s->nghosts++];
            q->x = in->x1 / sc - s->vx * dt * i * 1.5f; q->y = in->y1 / sc - s->vy * dt * i * 1.5f;
            float k = 0.04f + 0.08f * zr(&gr);
            q->vx = s->vx * k + zn(&gr) * 25; q->vy = s->vy * k + zn(&gr) * 25;
            q->t0 = t; q->life = 0.45f + 0.8f * zr(&gr); q->tint = zr(&gr) < 0.5f ? 0 : 1; q->seed = gr.s; q->split = false;
        }
        int k = 0, n0 = s->nghosts;
        for (int i = 0; i < n0; i++) {   // max: each ghost splits in two partway through its life (one turns indigo)
            struct zg_ghost *q = &s->ghosts[i];
            if (S > 0.775f && !q->split && t - q->t0 > q->life * 0.35f && s->nghosts + 2 <= ZG_GHOST_MAX) {
                q->split = true;
                for (int sg = -1; sg <= 1; sg += 2) {
                    struct zg_ghost *c = &s->ghosts[s->nghosts++];
                    *c = *q;
                    c->x += sg * 9; c->y += 4; c->vx += sg * 40; c->vy += 10;
                    c->t0 = t; c->life = q->life * 0.7f; c->tint = sg < 0 ? 2 : q->tint; c->seed = q->seed + (uint32_t)(sg + 2);
                    c->split = t - q->t0 > 0.5f;
                }
            }
        }
        for (int i = 0; i < s->nghosts; i++) {
            struct zg_ghost *q = &s->ghosts[i];
            if (t - q->t0 > q->life) continue;
            float f = powf(0.9f, dt * 30);
            q->vx *= f; q->vy *= f; q->x += q->vx * dt; q->y += q->vy * dt;
            s->ghosts[k++] = *q;
        }
        s->nghosts = k;
    }

    // ---- the drag (datamosh): blocks the pointer crosses become P-frames without a keyframe; they keep pushing the pass's
    // previous output along the motion (mode 2, stale), each block's vector wobbling with the haze, the live cursor
    // crisp over them (who 0.5); they heal block by block (a dither over the last 30 % of their life at elegant and with
    // reduce flashing, a snap otherwise)
    s->nmosh = 0;
    {
        float DM = P[ZG_DRAG], G = s->gsz, px = in->x1, py = in->y1;
        float rad = (10 + fminf(zg_at(ZL_DRAG_RMAX, S), s->speed * zg_at(ZL_DRAG_R, S))) * sc * fminf(1.5f, sqrtf(DM));
        float x0 = (in->x1 - (in->moved ? (in->x1 - in->x0) : 0)), y0 = (in->y1 - (in->moved ? (in->y1 - in->y0) : 0));
        float segx = x0 - px, segy = y0 - py, L2 = segx * segx + segy * segy + 1e-3f;
        bool hitting = DM > 0 && in->has_pos && visible && s->speed > 80 && in->moved;
        struct zg_rng mr = zg_rng_at((uint32_t)floor(t * 60), 5, 0xD4A6);
        float cap = zg_at(ZL_MVCAP, S) * dt * 30 * (reduce ? 0.5f : 1) * fminf(2, DM);
        float vx = s->vx * dt * 0.3f, vy = s->vy * dt * 0.3f, vn = hypotf(vx, vy);
        if (vn > cap && vn > 0) { vx *= cap / vn; vy *= cap / vn; }
        float lim2 = powf((reach_now - 8) * sc, 2);
        int ix0 = (int)floorf((fminf(px, x0) - rad) / G), ix1 = (int)floorf((fmaxf(px, x0) + rad) / G);
        int iy0 = (int)floorf((fminf(py, y0) - rad) / G), iy1 = (int)floorf((fmaxf(py, y0) + rad) / G);
        if (hitting)
            for (int j = iy0 < 0 ? 0 : iy0; j <= iy1 && j < s->gh; j++)
                for (int i = ix0 < 0 ? 0 : ix0; i <= ix1 && i < s->gw; i++) {
                    float cx = (i + 0.5f) * G, cy = (j + 0.5f) * G;
                    float u = fminf(1, fmaxf(0, ((cx - px) * segx + (cy - py) * segy) / L2));
                    float dx = cx - (px + u * segx), dy = cy - (py + u * segy);
                    if (dx * dx + dy * dy >= rad * rad || zr(&mr) >= zg_at(ZL_DRAG_P, S) * fminf(1, DM)) continue;
                    int k = j * s->gw + i;
                    float f = 0.6f + 0.6f * zr(&mr);
                    s->mv[2 * k] = vx * f; s->mv[2 * k + 1] = vy * f;
                    float dur = (zg_at(ZL_HEAL0, S) + zg_at(ZL_HEAL1, S) * zr(&mr) * fminf(1, 0.3f + s->speed / 2000)) * P[ZG_WAKE_HEAL];
                    s->heal[k] = t + dur; s->hdur[k] = dur;
                }
        bool dither = reduce || S < 0.3f;
        float decay = powf(0.88f, dt * 30);
        if (S > 0.775f && s->bkind == ZB_LAND && s->bt < dt * 1.5f) {   // max: on landing the wake holds, then blooms
            s->hold_until = t + 0.35; s->bloom_until = t + 1.25;
            for (int k = 0; k < s->gw * s->gh; k++)
                if (s->heal[k] > t && s->heal[k] < t + 1.2) s->heal[k] = t + 1.2;
        }
        bool hold = t < s->hold_until, bloom = !hold && t <= s->bloom_until;
        if (bloom) {   // blocks spread to their neighbors with vectors pointing away from the pointer
            float pg = 1 - powf(0.5f, dt * 30), pn = 1 - powf(0.65f, dt * 30);
            for (int k = 0; k < s->gw * s->gh; k++) s->act[k] = s->heal[k] > t && zr(&mr) < pg;
            for (int j = 0; j < s->gh; j++)
                for (int i = 0; i < s->gw; i++) {
                    int k = j * s->gw + i;
                    if (s->heal[k] > t) continue;
                    bool nb = (i > 0 && s->act[k - 1]) || (i + 1 < s->gw && s->act[k + 1]) || (j > 0 && s->act[k - s->gw]) ||
                              (j + 1 < s->gh && s->act[k + s->gw]);
                    if (!nb || zr(&mr) >= pn) continue;
                    float cx = (i + 0.5f) * G - px, cy = (j + 0.5f) * G - py, nn = hypotf(cx, cy) + 1;
                    if (cx * cx + cy * cy > lim2) continue;
                    s->mv[2 * k] = cx / nn * 3 * dt * 30; s->mv[2 * k + 1] = cy / nn * 3 * dt * 30;
                    s->heal[k] = t + 0.6 + 0.9 * zr(&mr); s->hdur[k] = 1.2f;
                }
        }
        for (int k = 0; k < s->gw * s->gh; k++) {
            if (s->heal[k] <= t) continue;
            if (hold) { s->mv[2 * k] = s->mv[2 * k + 1] = 0; }
            else if (bloom) {
                int i = k % s->gw, j = k / s->gw;
                float cx = (i + 0.5f) * G - px, cy = (j + 0.5f) * G - py, nn = hypotf(cx, cy) + 1, f = powf(0.9f, dt * 30);
                s->mv[2 * k] = s->mv[2 * k] * f + cx / nn * 0.8f * dt * 30 * dt * 30;
                s->mv[2 * k + 1] = s->mv[2 * k + 1] * f + cy / nn * 0.8f * dt * 30 * dt * 30;
                double cap = s->bloom_until + 0.2 + 0.6 * zr(&mr);   // the bloom ends: everything heals within ~0.8 s
                if (s->heal[k] > cap) s->heal[k] = cap;
            }
            int i = k % s->gw, j = k / s->gw;
            float cx = (i + 0.5f) * G, cy = (j + 0.5f) * G;
            if (!in->has_pos || (cx - px) * (cx - px) + (cy - py) * (cy - py) > lim2) { s->heal[k] = 0; continue; }
            if (!hold && !bloom) { s->mv[2 * k] *= decay; s->mv[2 * k + 1] *= decay; }
            float m = hypotf(s->mv[2 * k], s->mv[2 * k + 1]);
            // inside the heat field: the block's vector wobbles with the haze (per block, so no per-pixel swirl)
            float wx = sinf(cx / sc * 0.011f + (float)t * 1.3f + j * 0.7f), wy = cosf(cy / sc * 0.013f - (float)t * 1.1f + i * 0.5f);
            float w = m > 0.3f ? (0.6f + 1.5f * s->E) : 0;
            struct zg_inst *q = zg_add(s, ZK_MOSH);
            if (!q) { s->heal[k] = 0; continue; }
            q->r[0] = floorf(i * G); q->r[1] = floorf(j * G); q->r[2] = ceilf((i + 1) * G) - floorf(i * G); q->r[3] = ceilf((j + 1) * G) - floorf(j * G);
            q->a[0] = -roundf(s->mv[2 * k] + wx * w); q->a[1] = -roundf(s->mv[2 * k + 1] + wy * w);
            q->a[2] = dither ? fminf(1, (float)(s->heal[k] - t) / fmaxf(s->hdur[k] * 0.3f, 1e-3f)) : 1;
            s->nmosh++;
        }
    }

    // ---- what the effect draws itself (in front of the cursor): dust, the ring, ghost cursors
    s->nfront = 0;
    float fb[4] = {0, 0, 0, 0};
    uint32_t tick15 = (uint32_t)floor(t * 15);
    for (int i = 0; i < s->ndust; i++) {
        struct zg_dust *d = &s->dust[i];
        float u = (float)(t - d->t0) / d->life, a = 1;
        if (u > 0.7f) {
            if (reduce) a = 1 - zg_smooth(0.6f, 1.0f, u);
            else if ((tick15 + (d->seed % 3)) % 2) continue;   // dying: a 7.5 Hz flicker
        }
        struct zg_inst *q = zg_push(s->front, &s->nfront);
        if (!q) break;
        float x = floorf(d->x / 2) * 2 * sc, y = floorf(d->y / 2) * 2 * sc, w = d->size * sc;
        q->r[0] = floorf(x); q->r[1] = floorf(y); q->r[2] = ceilf(w); q->r[3] = ceilf(w);
        q->a[0] = d->col[0] * a; q->a[1] = d->col[1] * a; q->a[2] = d->col[2] * a; q->a[3] = a;
        q->b[0] = 0;
        zg_grow(fb, q->r[0], q->r[1], q->r[0] + q->r[2], q->r[1] + q->r[3]);
    }
    float ring_a = (P[ZG_RING] < 0.5f) ? s->rot_amt * zg_smooth(0.3f, 1.2f, age) * s->vis * s->shim : 0;
    if (ring_a > 0.003f && in->has_pos) {
        float k = s->cur_lh / 48.0f;
        float bx = s->cur_lw * 0.5f - s->cur_hot_x, by = s->cur_lh * 0.5f - s->cur_hot_y;   // the cursor's body
        if (!s->cur_feed) { bx = 12 * k; by = 17 * k; }
        float Rr = 34 * k * sc, cx = in->x1 + bx * sc, cy = in->y1 + by * sc, m = Rr + 8 * sc;
        struct zg_inst *q = zg_push(s->front, &s->nfront);
        if (q) {
            q->r[0] = floorf(cx - m); q->r[1] = floorf(cy - m); q->r[2] = ceilf(2 * m); q->r[3] = ceilf(2 * m);
            q->b[0] = 1; q->b[1] = Rr; q->b[2] = s->rot_ang; q->b[3] = ring_a;
            zg_grow(fb, q->r[0], q->r[1], q->r[0] + q->r[2], q->r[1] + q->r[3]);
        }
    }
    for (int i = 0; i < s->nghosts; i++) {
        const struct zg_ghost *q = &s->ghosts[i];
        float fade = (float)(t - q->t0) / q->life, a = 0.8f, sl = 0;
        struct zg_rng vr = zg_rng_at(tick15, q->seed, 0x9405);
        if (reduce) a = 0.75f * (1 - zg_smooth(0.5f, 1.0f, fade));
        else {
            if (zr(&vr) > (fade < 0.6f ? 0.9f : 0.55f)) continue;    // flickering, more as it dies
            if (fade > 0.75f) sl = floorf(zr(&vr) * 21 - 10);        // dying: its top half slips sideways
        }
        float gx = floorf(q->x / 2) * 2 - s->cur_hot_x, gy = floorf(q->y / 2) * 2 - s->cur_hot_y, w = s->cur_lw, h = s->cur_lh;
        for (int half = 0; half < (sl != 0 ? 2 : 1); half++) {
            struct zg_inst *z = zg_push(s->front, &s->nfront);
            if (!z) break;
            float y0 = sl != 0 && half ? h * 0.5f : 0, hh = sl != 0 ? h * 0.5f : h, dx = sl != 0 && !half ? sl : 0;
            z->r[0] = floorf((gx + dx) * sc); z->r[1] = floorf((gy + y0) * sc); z->r[2] = ceilf(w * sc); z->r[3] = ceilf(hh * sc);
            z->a[0] = 0; z->a[1] = y0 / h; z->a[2] = 1; z->a[3] = hh / h;
            z->b[0] = 2; z->b[1] = q->tint; z->b[3] = a;
            zg_grow(fb, z->r[0], z->r[1], z->r[0] + z->r[2], z->r[1] + z->r[3]);
        }
    }

    // ---- the pass
    fx_pass_defaults(&s->pass);
    s->pass.reach = in->has_pos ? reach_now : 0;
    s->pass.offset_smooth = 8;
    s->pass.offset_hard = S > 0.775f ? 160 : 64;
    s->pass.split_smooth = 16;
    s->pass.split_hard = 64;
    s->pass.stale = P[ZG_DRAG] > 0 && in->has_pos && (s->nmosh > 0 || in->still < 2.0);
    const char *prb = getenv("ZALGO_PROBE");
    if (prb && prb[0] == '2') s->pass.stale = true;   // tests: a mode 2 probe (stale is set before its first frame)
    float ramp_k[5] = {0.55f, 1, 1, 1, 1};
    int ramp_i[5] = {2, 2, 1, 0, 3};
    for (int i = 0; i < 5; i++)
        for (int c = 0; c < 3; c++) s->pass.ramp[i][c] = s->pal[ramp_i[i]][c] * ramp_k[i];
    int add_i[3] = {3, 0, 1};
    for (int i = 0; i < 3; i++) memcpy(s->pass.add[i], s->pal[add_i[i]], sizeof s->pass.add[i]);
    s->pass.bleed = in->has_pos ? zg_bleed(s, P, sc) : 0;
    {
        const char *bl = getenv("ZALGO_BLEED_LOG");   // tests: "t bleed" per update
        if (bl && *bl) {
            FILE *f = fopen(bl, "a");
            if (f) { fprintf(f, "%.4f %g\n", t, s->pass.bleed); fclose(f); }
        }
    }

    // ---- report: alive, rate, damage
    float fieldv = (1 - s->rest_w) * fmaxf(s->haze, s->split) + s->rest_w * fmaxf(s->rest_haze, s->rest_split);
    bool field_alive = in->has_pos && s->vis > 0.01f && (age < end || in->moved) && fieldv > 0.01f;
    bool anything = field_alive || s->ndust > 0 || s->nmosh > 0 || ring_a > 0.003f || s->nshards > 0 || s->nghosts > 0 || s->burst > 0 ||
                    (s->nbursts > 0 && in->has_pos);
    r->settled = !anything && in->still > 0.1;
    // Ring, shimmer and idle bursts use the same glass policy until the pointer wakes them.
    s->pass.idle_glass_fps = in->has_pos && !r->settled && in->still >= 0.6 ? 5 : 0;
    fx_pass_describe(&s->pass);
    memcpy(s->prev_box, s->box, sizeof s->box);
    memset(s->box, 0, sizeof s->box);
    // damage covers what the frame itself shows (dust, the ring, ghosts); the pass buffers are read whole by the plugin
    // inside `reach`, so the field needs no damage of its own (as Hellfire's heat tiles)
    if (fb[2] > fb[0]) zg_grow(s->box, fb[0], fb[1], fb[2], fb[3]);
    r->nrects = 0;
    if (!r->settled) {
        float u[4];
        memcpy(u, s->box, sizeof u);
        if (s->prev_box[2] > s->prev_box[0]) zg_grow(u, s->prev_box[0], s->prev_box[1], s->prev_box[2], s->prev_box[3]);
        if (u[2] > u[0]) {
            int *d = &r->rects[0];
            d[0] = (int)floorf(u[0]); d[1] = (int)floorf(u[1]);
            d[2] = (int)ceilf(u[2] - u[0]); d[3] = (int)ceilf(u[3] - u[1]);
            r->nrects = 1;
        }
    }
    r->unchanged = !anything && r->nrects == 0;

    // ---- where the extra strips are not empty (fx_effect.extra_footprint; the slot adds the previous frame's): the
    // front's dust, ring and ghosts; the pass's field quad and the box of every override drawn over it. A stale (drag)
    // block is written as mode 2 for every frame it lives, so it is inside the box on every frame its output can change
    // from the previous output; the frame it heals is covered by the previous frame's footprint.
    memset(&s->fp_front, 0, sizeof s->fp_front);
    memset(&s->fp_pass, 0, sizeof s->fp_pass);
    if (!r->settled && in->has_pos) {
        if (fb[2] > fb[0]) fx_footprint_add(&s->fp_front, (int)floorf(fb[0]), (int)floorf(fb[1]), (int)ceilf(fb[2] - fb[0]) + 1, (int)ceilf(fb[3] - fb[1]) + 1);
        float ob[4] = {0, 0, 0, 0};
        for (int k = 1; k < ZK_N; k++)
            for (int i = 0; i < s->fn[k]; i++) {
                const float *q = s->fl[k][i].r;
                zg_grow(ob, q[0], q[1], q[0] + q[2], q[1] + q[3]);
            }
        if (s->fn[ZK_BASE]) {   // the field is a disc inside its quad: 12 bands, each as wide as the disc's widest chord in it
            const float *q = s->fl[ZK_BASE][0].r;
            float R = q[2] / 2, cx = q[0] + R, cy = q[1] + R;
            for (int j = 0; j < 12; j++) {
                float y0 = q[1] + q[3] * j / 12, y1 = q[1] + q[3] * (j + 1) / 12;
                float dy = (y0 <= cy && cy <= y1) ? 0 : fminf(fabsf(y0 - cy), fabsf(y1 - cy));
                float hw = sqrtf(fmaxf(0, R * R - dy * dy)) + 2;
                fx_footprint_add(&s->fp_pass, (int)floorf(cx - hw), (int)floorf(y0) - 1, (int)ceilf(2 * hw) + 1, (int)ceilf(y1 - y0) + 2);
            }
        }
        if (ob[2] > ob[0]) fx_footprint_add(&s->fp_pass, (int)floorf(ob[0]), (int)floorf(ob[1]), (int)ceilf(ob[2] - ob[0]) + 1, (int)ceilf(ob[3] - ob[1]) + 1);
    }
    {
        const char *fl = getenv("ZALGO_FOOTPRINT_LOG");   // tests: "t F x y w h ... P x y w h ..." per update
        if (fl && *fl) {
            FILE *f = fopen(fl, "a");
            if (f) {
                fprintf(f, "%.4f F", t);
                for (int i = 0; i < s->fp_front.nrects; i++) fprintf(f, " %d %d %d %d", s->fp_front.rects[i][0], s->fp_front.rects[i][1], s->fp_front.rects[i][2], s->fp_front.rects[i][3]);
                fprintf(f, " P");
                for (int i = 0; i < s->fp_pass.nrects; i++) fprintf(f, " %d %d %d %d", s->fp_pass.rects[i][0], s->fp_pass.rects[i][1], s->fp_pass.rects[i][2], s->fp_pass.rects[i][3]);
                fprintf(f, "\n");
                fclose(f);
            }
        }
    }
    // rate: the output's top rate while moving or busy; the turning at 20 fps, the shimmer at 12 (chill 12 / 8)
    bool moving = in->still < 0.4 || s->speed / 2400 > 0.02f || s->ndust > 0 || (age < 1.5f && s->rest_w < 0.999f);
    bool flicker = s->nbursts > 0 || s->nshards > 0 || s->nghosts > 0 || s->nmosh > 0;   // at rest these run at 30 fps (chill 20)
    if (moving) r->fps = 0;
    else if (flicker) r->fps = in->chill ? 20 : 30;
    else if (s->rot_amt > 0.001f || age < 3) r->fps = in->chill ? 12 : 20;
    else r->fps = in->chill ? 8 : 12;
}

// How far the pass reads around any pixel this frame (fx_pass.bleed, logical px along either axis, split and block taps
// included): from what the buffers really hold. base_b bounds the field itself (haze + split, active and resting);
// every override adds its own reach from the values it was given. +1 covers rounding to whole pixels.
static float zg_bleed(const struct zalgo *s, const float *P, float sc) {
    const float NZ = 0.7425f;   // the haze noise never exceeds (1 + 0.35) * 0.55
    float plane = fmaxf(fabsf(s->plane_x), fabsf(s->plane_y));
    float act = s->rest_w < 0.999f ? NZ * s->haze + s->split + plane + 1 : 0;
    float rim = P[ZG_RIM] < 0.5f && s->rot_amt > 0.01f ? 3 + 4.5f : 0;
    float rest = s->rest_w > 0.001f ? NZ * s->rest_haze + s->rest_split * 1.3f + rim : 0;
    float base_b = act + rest, base_spl = s->split + plane + s->rest_split * 1.3f + rim;
    float b = s->fn[ZK_BASE] ? base_b : 0;
    for (int k = 1; k < ZK_N; k++)
        for (int i = 0; i < s->fn[k]; i++) {
            const float *a = s->fl[k][i].a, *r = s->fl[k][i].r;
            float v = 0;
            switch (k) {
            case ZK_SHOVE: v = base_b + fabsf(a[0]) + fabsf(a[1]); break;
            case ZK_COMB: v = base_b + fabsf(a[0]); break;
            case ZK_ROLL: v = base_b + a[1] / sc; break;
            case ZK_SLAB: v = fabsf(a[0]) + fabsf(a[1]) * r[3] / sc + base_spl; break;
            case ZK_HOLD: v = base_b + 130 + fabsf(a[2]) + fabsf(a[3]); break;
            case ZK_BLOCK:
                v = a[0] < 0.5f ? base_b + fmaxf(fabsf(a[1]), fabsf(a[2])) : a[0] < 1.5f ? r[3] / sc + base_spl : a[0] < 2.5f ? base_b + 16 : base_b;
                break;
            case ZK_SHARD: case ZK_MOSH: v = fmaxf(fabsf(a[0]), fabsf(a[1])); break;
            case ZK_ADD: v = base_b; break;
            }
            b = fmaxf(b, v + 1);
        }
    float cap = fmaxf(s->pass.offset_smooth + s->pass.split_smooth, s->pass.offset_hard + s->pass.split_hard) + 16;
    return ceilf(fminf(b, cap));
}

// ------------------------------------------------------------------------------------------------ drawing
static void zg_draw_list(struct zalgo *s, const struct zg_inst *list, int n) {
    if (n <= 0) return;
    glBindBuffer(GL_ARRAY_BUFFER, s->vbo);
    glBufferSubData(GL_ARRAY_BUFFER, 0, sizeof(struct zg_inst) * n, list);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n);
}

// The pass buffers (out 0 = draw_distort, 1 = draw_glitch), into the bound framebuffer, blending off.
static void zg_draw_field(struct zalgo *s, const struct fx_input *in, int out) {
    if (!in->has_pos || s->fn[ZK_BASE] == 0) return;
    // tests: "mode op rgb arg split_x split_y [offset_x offset_y [center_x center_y]]" (logical px) in a 60 px square at the
    // pointer (or at the given center): one exact pass byte, to check the plugin's shader against the contract
    const char *pr = getenv("ZALGO_PROBE");
    if (pr && *pr) {
        int mode = 0, op = 0, rgb = 0, arg = 0;
        float sx = 0, sy = 0, ox = 0, oy = 0, cx = in->x1 / in->scale, cy = in->y1 / in->scale;
        if (sscanf(pr, "%d %d %d %d %f %f %f %f %f %f", &mode, &op, &rgb, &arg, &sx, &sy, &ox, &oy, &cx, &cy) >= 6) {
            float rs = mode == 0 ? s->pass.split_smooth : s->pass.split_hard, h = 30 * in->scale;
            float ro = mode == 0 ? s->pass.offset_smooth : s->pass.offset_hard;
            glEnable(GL_SCISSOR_TEST);
            glScissor((int)(cx * in->scale - h), in->viewport_y + in->bh - (int)(cy * in->scale + h), (int)(2 * h), (int)(2 * h));
            if (out == 0) glClearColor((128 + roundf(ox / ro * 127)) / 255.0f, (128 + roundf(oy / ro * 127)) / 255.0f, 1, 1);
            else glClearColor((128 + roundf(sx / rs * 127)) / 255.0f, (128 + roundf(sy / rs * 127)) / 255.0f,
                              (FX_PASS_BYTE(mode, op, rgb, arg) + 0.5f) / 255.0f, 1);
            glClear(GL_COLOR_BUFFER_BIT);
            glDisable(GL_SCISSOR_TEST);
        }
        return;
    }
    const float *P = in->p;
    GLuint p = s->p_field;
    glUseProgram(p);
    glDisable(GL_BLEND);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, s->noise);
    glBindVertexArray(s->vao);
    glUniform2f(glGetUniformLocation(p, "uFb"), (float)in->bw, (float)in->bh);
    glUniform1f(glGetUniformLocation(p, "uScale"), in->scale);
    glUniform1f(glGetUniformLocation(p, "uTime"), (float)fmod(in->t, 3600.0));
    glUniform1i(glGetUniformLocation(p, "uOut"), out);
    glUniform2f(glGetUniformLocation(p, "uPtr"), in->x1, in->y1);
    glUniform1f(glGetUniformLocation(p, "uFieldR"), s->field_r);
    glUniform1f(glGetUniformLocation(p, "uActW"), (1 - s->rest_w) * s->vis);
    glUniform1f(glGetUniformLocation(p, "uHaze"), s->haze);
    glUniform1f(glGetUniformLocation(p, "uCell"), s->cell);
    glUniform2f(glGetUniformLocation(p, "uMdir"), s->mdx, s->mdy);
    glUniform1f(glGetUniformLocation(p, "uK"), s->k);
    glUniform1f(glGetUniformLocation(p, "uSplit"), s->split);
    glUniform2f(glGetUniformLocation(p, "uPlane"), s->plane_x, s->plane_y);
    glUniform1f(glGetUniformLocation(p, "uReach"), s->pass.reach);
    glUniform1f(glGetUniformLocation(p, "uRestW"), s->rest_w * s->vis);
    glUniform1f(glGetUniformLocation(p, "uRestR"), s->rest_r);
    glUniform1f(glGetUniformLocation(p, "uRestHaze"), s->rest_haze);
    glUniform1f(glGetUniformLocation(p, "uRestSplit"), s->rest_split);
    glUniform1f(glGetUniformLocation(p, "uRotAmt"), s->rot_amt);
    glUniform1f(glGetUniformLocation(p, "uRotAng"), s->rot_ang);
    glUniform1i(glGetUniformLocation(p, "uOrbit"), P[ZG_ORBIT] < 0.5f);
    glUniform1i(glGetUniformLocation(p, "uRim"), P[ZG_RIM] < 0.5f);
    glUniform1i(glGetUniformLocation(p, "uRgb"), P[ZG_PLANES] > 0.5f || s->planes_rgb);
    glUniform1f(glGetUniformLocation(p, "uWho"), P[ZG_GLITCH_CURSOR] < 0.5f ? 1.0f : 0.5f);
    glUniform4f(glGetUniformLocation(p, "uRange"), s->pass.offset_smooth, s->pass.offset_hard, s->pass.split_smooth, s->pass.split_hard);
    GLint lk = glGetUniformLocation(p, "uKind");
    for (int i = 0; i < ZK_N; i++) {
        int k = zg_order[i];
        if (!s->fn[k]) continue;
        glUniform1i(lk, k);
        zg_draw_list(s, s->fl[k], s->fn[k]);
    }
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
}

static void zg_draw_front(struct zalgo *s, const struct fx_input *in) {
    if (s->nfront == 0) return;
    GLuint p = s->p_front;
    glUseProgram(p);
    const struct fx_cursor *cu = in->cursor;
    GLint keep = glGetUniformLocation(p, "uKeep");
    if (in->p[ZG_GLITCH_CURSOR] > 0.5f && in->has_pos && cu && cu->visible && cu->has_pixels && s->cur_feed) {
        float sc = in->scale;
        glUniform4f(keep, roundf(in->x1 - cu->hot_x * sc), roundf(in->y1 - cu->hot_y * sc),
                    fmaxf(1, roundf(cu->logical_w * sc)), fmaxf(1, roundf(cu->logical_h * sc)));
    } else
        glUniform4f(keep, 0, 0, 0, 0);
    glEnable(GL_BLEND);
    glBlendEquation(GL_FUNC_ADD);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, s->cur_tex);
    glActiveTexture(GL_TEXTURE0);
    glBindVertexArray(s->vao);
    glUniform2f(glGetUniformLocation(p, "uFb"), (float)in->bw, (float)in->bh);
    glUniform1f(glGetUniformLocation(p, "uScale"), in->scale);
    glUniform1f(glGetUniformLocation(p, "uTime"), (float)fmod(in->t, 3600.0));
    glUniform3fv(glGetUniformLocation(p, "uCyan"), 1, s->pal[0]);
    glUniform3fv(glGetUniformLocation(p, "uPink"), 1, s->pal[1]);
    glUniform3fv(glGetUniformLocation(p, "uIndigo"), 1, s->pal[2]);
    zg_draw_list(s, s->front, s->nfront);
    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glDisable(GL_BLEND);
}

static void zalgo_draw_distort(void *st, const struct fx_input *in) { zg_draw_field(st, in, 0); }
static void zalgo_draw_glitch(void *st, const struct fx_input *in) { zg_draw_field(st, in, 1); }
static void zalgo_draw_front(void *st, const struct fx_input *in) { zg_draw_front(st, in); }

// The frame itself (behind the windows) stays empty: Zalgo is the pass and the front. Without Outline's feed there is
// no pass and no front, so the dust and the ring are drawn here instead, behind the windows, so something shows.
// Review tooling: ZALGO_VIEW=distort|glitch makes draw() write that pass buffer instead (`fxbook zalgo OUT --rgba`),
// exactly as the plugin would receive it (tests read the bytes; `fxbook --pass` shows what the screen would).
static void zalgo_draw(void *st, const struct fx_input *in) {
    struct zalgo *s = st;
    const char *v = getenv("ZALGO_VIEW");
    if (v && *v) {
        glClearColor(128 / 255.0f, 128 / 255.0f, 0, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        if (!strcmp(v, "distort")) zg_draw_field(s, in, 0);
        else if (!strcmp(v, "glitch")) zg_draw_field(s, in, 1);
        else if (!strcmp(v, "front")) { glClearColor(0, 0, 0, 0); glClear(GL_COLOR_BUFFER_BIT); zg_draw_front(s, in); }
        else if (!strcmp(v, "cost")) { zg_draw_field(s, in, 0); zg_draw_field(s, in, 1); zg_draw_front(s, in); }
        return;
    }
    if (!in->cursor) zg_draw_front(s, in);
}

// The front and pass strips' support for this frame (computed in update()). The review and probe hooks draw something
// else into the strips: they fall back to the whole reach.
static bool zalgo_extra_footprint(void *st, const struct fx_input *in, struct fx_footprint *front, struct fx_footprint *pass) {
    (void)in;
    const struct zalgo *s = st;
    const char *v = getenv("ZALGO_VIEW"), *pr = getenv("ZALGO_PROBE");
    if ((v && *v) || (pr && *pr)) return false;
    *front = s->fp_front;
    *pass = s->fp_pass;
    return true;
}

static const struct fx_effect fx_zalgo = {
    .name = "zalgo", .title = "Zalgo", .hidden = false,
    .tail_grace = 1e7f,   // the resting sequence can last minutes (or until the lock); the effect settles itself
    .params = zalgo_params, .nparams = ZG_NPARAMS,
    .create = zalgo_create, .update = zalgo_update, .draw = zalgo_draw, .destroy = zalgo_destroy,
    .draw_front = zalgo_draw_front,
    .draw_distort = zalgo_draw_distort,
    .draw_glitch = zalgo_draw_glitch,
    .direct_strips = true,
    .extra_footprint = zalgo_extra_footprint,
};

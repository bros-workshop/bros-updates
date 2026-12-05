// fluid/effects/hackerman.c — Hackerman: code rain that falls out of the pointer (the Hackerman deck's paired effect).
//
// The glyphs, greens and scanline are Rain Check's (rain/): the atlas is baked by tools/bake-glyphs.py from the same
// font and glyph list, the deck palette maps fg -> head, accent2 -> just behind it, accent -> body, rainbow[2] ->
// tail, and every third pixel row is dimmed like rain/scene.hpp does. Model: a fixed glyph grid on the monitor
// (cells snapped to whole pixels, sampled 1:1). A stream owns one column; its head starts in the pointer's row and
// writes one glyph per step downward; cells fade by how many steps ago the head passed them (discrete, like the
// wallpaper), so a stream erodes from the top after its head dies. Moving: every column the pointer crosses can
// spawn a stream (faster = denser and longer), so a sweep leaves a curtain whose top edge traces the path. Still:
// a drizzle of single thin streams from the pointer's column, until idle_seconds; then everything falls out and
// the surface goes away. Between steps nothing changes: those frames are reported unchanged (no redraw).

#include <limits.h>
#include <stdint.h>

#define HK_MAX 768
#define HK_COLS 1024

enum { HK_DENSITY, HK_LENGTH, HK_SPEED, HK_SIZE, HK_GLOW, HK_DRIZZLE, HK_BRIGHTNESS, HK_SMOKE, HK_PALETTE, HK_GLYPHS, HK_COLORS,
       HK_TINTS, HK_NPARAMS };
static const struct fx_param hackerman_params[] = {
    [HK_DENSITY] = {"density", FX_NUM, 0.6f, 0.1f, 1.0f, NULL},          // share of crossed columns that rain
    [HK_LENGTH] = {"length", FX_NUM, 14, 4, 40, NULL},                   // tail, glyphs
    [HK_SPEED] = {"speed", FX_NUM, 16, 4, 40, NULL},                     // fall speed, glyphs per second
    [HK_SIZE] = {"size", FX_NUM, 26, 10, 40, NULL},                      // glyph height, logical px
    [HK_GLOW] = {"glow", FX_NUM, 0.5f, 0, 1, NULL},                      // phosphor glow around each glyph
    [HK_DRIZZLE] = {"drizzle", FX_NUM, 0.5f, 0, 1, NULL},                // still-pointer drizzle (0 = none)
    [HK_BRIGHTNESS] = {"brightness", FX_NUM, 1.0f, 0.2f, 1, NULL},       // overall strength
    [HK_SMOKE] = {"smoke", FX_NUM, 0.45f, 0, 0.7f, NULL},                // smoked glass behind each stream
    [HK_PALETTE] = {"palette", FX_CHOICE, 0, 0, 0, "deck|classic|amber|rainbow"},
    [HK_GLYPHS] = {"glyphs", FX_CHOICE, 0, 0, 0, "katakana|hex|binary|bro"},
    [HK_COLORS] = {"colors", FX_COLORS, 0, 0, 0, NULL},                  // head, bright, body, tail (deck palette)
    [HK_TINTS] = {"tints", FX_COLORS, 0, 0, 0, NULL},                    // rainbow palette: one per stream
};

struct hk_entry { int set, size, cw, ch, pad, count, per_line, x, y; };
static struct {
    bool tried, ok;
    GLuint tex, prog, vao, quad, inst;
    int n;
    struct hk_entry e[64];
    GLint uBuf, uCell, uEntry, uT, uHead, uBright, uMid, uDim, uTints, uNTints, uGlow, uBrightness, uWords, uWordLen, uSmoke;
} hk;

struct hk_stream {
    int col, row0;
    double birth;
    float speed, life, len, bright;
    float burst;      // glyphs written at HK_BURST_RATE right after birth, then it settles to `speed`
    int layer;        // 0 near (the glyph size you picked), 1 behind (one size smaller, dimmer, slower)
    int phase;        // px: this stream's rows start this far down, so rows never line up across columns
    unsigned seed;
    int tint, word;
    int ptop, pbot;   // rows drawn at the previous presented frame (damage); pbot < ptop: none yet
};
struct hk_state {
    struct hk_stream s[HK_MAX];
    int n;
    int entry;                 // index into hk.e (near layer)
    int entry_far;             // the behind layer: the next smaller size of the same glyph set
    int glyphs;                // glyph set the grid was built for
    float size_px;
    double last_birth[HK_COLS];
    int last_row[HK_COLS];
    double next_drizzle;
    double last_any;           // last birth anywhere
    unsigned sig;              // what the presented frame showed
    int removed[FX_MAX_RECTS * 4], nremoved;
    unsigned rng;
};

static const char *hk_vs =
    "#version 300 es\n"
    "precision highp float;\n"
    "layout(location = 0) in vec2 aCorner;\n"
    "layout(location = 1) in vec4 a0;\n"  // col x px, top px, bottom px (exclusive), row0
    "layout(location = 2) in vec4 a1;\n"  // birth, speed, life, len
    "layout(location = 3) in vec4 a2;\n"  // seed, bright, tint, word
    "layout(location = 4) in vec4 a3;\n"  // burst, -, -, -
    "uniform vec2 uBuf;\n"
    "uniform ivec4 uCell;\n"              // cw, ch, pad, -
    "flat out vec4 v0; flat out vec4 v1; flat out vec4 v2; flat out vec4 v3;\n"
    "void main() {\n"
    "    float pad = float(uCell.z);\n"
    "    vec2 p0 = vec2(a0.x - pad, a0.y - pad), p1 = vec2(a0.x + float(uCell.x) + pad, a0.z + pad);\n"
    "    vec2 p = mix(p0, p1, aCorner);\n"
    "    v0 = a0; v1 = a1; v2 = a2; v3 = a3;\n"
    "    gl_Position = vec4(p.x / uBuf.x * 2.0 - 1.0, 1.0 - p.y / uBuf.y * 2.0, 0.0, 1.0);\n"
    "}\n";

static const char *hk_fs =
    "#version 300 es\n"
    "precision highp float;\n"
    "precision highp int;\n"
    "uniform sampler2D uAtlas;\n"
    "uniform vec2 uBuf;\n"
    "uniform ivec4 uCell;\n"              // cw, ch, pad
    "uniform ivec4 uEntry;\n"             // atlas x, y, per_line, count
    "uniform float uT, uGlow, uBrightness, uSmoke;\n"
    "uniform vec3 uHead, uBright, uMid, uDim;\n"
    "uniform vec3 uTints[8];\n"
    "uniform int uNTints;\n"
    "uniform int uWords[64];\n"
    "uniform int uWordLen;\n"
    "flat in vec4 v0; flat in vec4 v1; flat in vec4 v2; flat in vec4 v3;\n"
    "out vec4 fragColor;\n"
    "uint hsh(uint x) { x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15; x *= 0x846ca68bu; x ^= x >> 16; return x; }\n"
    "int hkSteps(float age, float speed, float burst) {\n"   // = hk_steps() in C
    "    if (age < 0.0) return -1;\n"
    "    float tb = burst / 90.0;\n"
    "    return age < tb ? int(floor(age * 90.0)) : int(floor(burst + (age - tb) * speed));\n"
    "}\n"
    "void main() {\n"
    "    int cw = uCell.x, ch = uCell.y, pad = uCell.z;\n"
    "    int px = int(gl_FragCoord.x), py = int(uBuf.y) - 1 - int(gl_FragCoord.y);\n"
    "    int lx = px - int(v0.x);\n"
    "    int pyp = py - int(v3.y);\n"   // this stream's rows start `phase` px down
    "    int r = pyp >= 0 ? pyp / ch : -((ch - 1 - pyp) / ch);\n"
    "    float age = uT - v1.x, speed = v1.y, life = v1.z, len = v1.w;\n"
    "    int steps = hkSteps(age, speed, v3.x);\n"
    "    int lifeSteps = hkSteps(life, speed, v3.x);\n"
    "    int row0 = int(v0.w);\n"
    "    bool dying = age >= life;\n"
    "    int dropRow = row0 + lifeSteps + 1 + int(floor((age - life) * speed * 1.4));\n"
    "    float dropA = dying ? 1.0 - (age - life) / 0.4 : 0.0;\n"
    "    uint seed = uint(v2.x);\n"
    "    uint ep12 = uint(floor(uT * 12.0));\n"
    "    vec3 white = vec3(1.0);\n"
    "    vec3 rgb = vec3(0.0); float a = 0.0;\n"
    "    int lyo = pyp - r * ch;\n"   // neighbor rows only matter inside their glow pad
    "    int r0 = lyo < pad ? r - 1 : r, r1 = lyo >= ch - pad ? r + 1 : r;\n"
    "    for (int rr = r0; rr <= r1; rr++) {\n"
    "        int ly = pyp - rr * ch;\n"
    "        if (lx < -pad || lx >= cw + pad) continue;\n"
    "        int i = rr - row0;\n"
    "        int k = steps - i;\n"
    "        bool drop = dying && dropA > 0.0 && rr == dropRow;\n"
    "        if (!drop && (i < 0 || i > lifeSteps || k < 0 || float(k) >= len)) continue;\n"
    "        bool head = drop || (k == 0 && !dying);\n"
    "        uint hc = hsh(seed ^ uint(rr) * 0x9e3779b9u);\n"
    "        float u = drop ? 0.0 : float(k) / len;\n"
    "        if (!head) {\n"   // the tail flickers out instead of just fading (all of it once the head has dropped)
    "            float d = smoothstep(0.55, 1.0, u) + (dying ? (age - life) * speed / len * 1.6 : 0.0);\n"
    "            if (float(hsh(hc ^ ep12 * 0x27d4eb2fu) & 1023u) / 1023.0 < d * 0.9) continue;\n"
    "        }\n"
    "        int g;\n"
    "        if (uWordLen > 0) {\n"
    "            g = uWords[(int(v2.w) + max(i, 0)) % uWordLen];\n"
    "            if (g < 0 && !head) continue;\n"
    "            if (head || g < 0 || (hc & 15u) == 0u) g = int(hsh(hc + uint(steps)) % uint(uEntry.w));\n"
    "        } else {\n"
    "            float rate = (hc & 3u) == 0u ? 0.6 + float((hc >> 8) & 255u) / 64.0 : 0.0;\n"  // a quarter flicker
    "            uint ep = head ? uint(steps) * 7u : uint(floor(uT * rate + float((hc >> 4) & 15u) / 15.0));\n"
    "            g = int(hsh(hc ^ ep * 0x85ebca6bu) % uint(uEntry.w));\n"
    "        }\n"
    "        ivec2 at = ivec2(uEntry.x + (g % uEntry.z) * (cw + 2 * pad) + lx + pad,\n"
    "                         uEntry.y + (g / uEntry.z) * (ch + 2 * pad) + ly + pad);\n"
    "        vec2 m = texelFetch(uAtlas, at, 0).rg;\n"
    "        vec3 bright = uBright, mid = uMid, dim = uDim;\n"
    "        if (uNTints > 0) { vec3 tn = uTints[int(v2.z) % uNTints]; bright = mix(tn, white, 0.45); mid = tn; dim = tn * 0.5; }\n"
    "        float kk = float(k);\n"
    "        vec3 hot = mix(uHead, white, 0.55);\n"   // heads near white
    "        vec3 c = head ? hot : (kk < 1.5 ? mix(hot, mid, 0.55) : (kk < 3.5 ? mix(bright, mid, 0.75) : mix(mid, dim, smoothstep(0.4, 1.0, u))));\n"
    "        float s = head ? (drop ? dropA : 1.0) * max(v2.y, 0.9) : pow(1.0 - u, 1.5) * v2.y;\n"
    "        float ink = m.r * s, glow = m.g * s * uGlow * (head ? 2.0 : 0.6);\n"
    "        vec3 cc = c * ink + (head ? mix(hot, mid, 0.35) : mid) * glow;\n"
    "        rgb = max(rgb, cc); a = max(a, max(ink, glow * 0.85));\n"
    "    }\n"
    // smoked glass behind the stream, one continuous value per pixel: follows the stream's own gradient, fades in
    // below the birthplace and out past the head, feathered ~half a cell on the sides: never a box, never a top edge
    "    if (uSmoke > 0.0 && steps >= 0) {\n"
    "        float yrel = float(pyp) - float(row0 * ch);\n"
    "        float headY = float(min(steps, lifeSteps) + 1) * float(ch);\n"
    "        float uc = clamp((headY - yrel) / (len * float(ch)), 0.0, 1.0);\n"
    "        float hx = abs(float(lx) - float(cw) * 0.5);\n"
    "        float sm = uSmoke * pow(1.0 - uc, 1.4) * v2.y\n"
    "                 * smoothstep(-0.3 * float(ch), 1.2 * float(ch), yrel)\n"
    "                 * smoothstep(headY + 0.6 * float(ch), headY - 0.2 * float(ch), yrel)\n"
    "                 * (1.0 - smoothstep(float(cw) * 0.12, float(cw) * 0.5 + float(pad), hx))\n"
    "                 * (dying ? max(0.0, 1.0 - (age - life) / 0.4) : 1.0);\n"
    "        a = max(a, sm);\n"
    "    }\n"
    "    if (a <= 0.0) discard;\n"
    "    if (py % 3 == 0) { rgb *= 0.86; a *= 0.93; }\n"   // the house scanline, as rain/scene.hpp (225/255)
    "    fragColor = vec4(rgb, a) * uBrightness;\n"
    "}\n";

static bool hk_load_atlas(void) {
    if (hk.tried) return hk.ok;
    hk.tried = true;
    char path[600];
    if (!fx_data_path("hackerman-glyphs.bin", path, sizeof path)) {
        fprintf(stderr, "cursor-fluid: hackerman: glyph atlas missing (%s)\n", path);
        return false;
    }
    FILE *f = fopen(path, "rb");
    if (!f) return false;
    unsigned char hdr[20];
    unsigned w, h, ver, n;
    if (fread(hdr, 1, 20, f) != 20 || memcmp(hdr, "HKGL", 4)) { fclose(f); return false; }
    memcpy(&ver, hdr + 4, 4); memcpy(&w, hdr + 8, 4); memcpy(&h, hdr + 12, 4); memcpy(&n, hdr + 16, 4);
    if (ver != 1 || n > 64 || w > 8192 || h > 8192) { fclose(f); return false; }
    for (unsigned i = 0; i < n; i++) {
        unsigned char e[20];
        if (fread(e, 1, 20, f) != 20) { fclose(f); return false; }
        unsigned short v[8];
        memcpy(v, e + 2, 16);
        unsigned y;
        memcpy(&y, e + 16, 4);
        hk.e[i] = (struct hk_entry){e[0], v[0], v[1], v[2], v[3], v[4], v[5], v[6], (int)y};
    }
    hk.n = (int)n;
    size_t bytes = (size_t)w * h * 2;
    unsigned char *px = malloc(bytes);
    bool ok = px && fread(px, 1, bytes, f) == bytes;
    fclose(f);
    if (!ok) { free(px); return false; }
    glGenTextures(1, &hk.tex);
    glBindTexture(GL_TEXTURE_2D, hk.tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RG8, (GLsizei)w, (GLsizei)h, 0, GL_RG, GL_UNSIGNED_BYTE, px);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    free(px);

    hk.prog = fx_program(hk_vs, hk_fs);
#define HKU(n) hk.n = glGetUniformLocation(hk.prog, #n)
    HKU(uBuf); HKU(uCell); HKU(uEntry); HKU(uT); HKU(uHead); HKU(uBright); HKU(uMid); HKU(uDim); HKU(uTints);
    HKU(uNTints); HKU(uGlow); HKU(uBrightness); HKU(uWords); HKU(uWordLen); HKU(uSmoke);
#undef HKU
    static const float corners[] = {0, 0, 1, 0, 0, 1, 1, 1};
    glGenVertexArrays(1, &hk.vao);
    glBindVertexArray(hk.vao);
    glGenBuffers(1, &hk.quad);
    glBindBuffer(GL_ARRAY_BUFFER, hk.quad);
    glBufferData(GL_ARRAY_BUFFER, sizeof corners, corners, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
    glGenBuffers(1, &hk.inst);
    glBindBuffer(GL_ARRAY_BUFFER, hk.inst);
    glBufferData(GL_ARRAY_BUFFER, HK_MAX * 16 * sizeof(float), NULL, GL_DYNAMIC_DRAW);
    for (int i = 0; i < 4; i++) {
        glEnableVertexAttribArray(1 + i);
        glVertexAttribPointer(1 + i, 4, GL_FLOAT, GL_FALSE, 16 * sizeof(float), (void *)(uintptr_t)(i * 4 * sizeof(float)));
        glVertexAttribDivisor(1 + i, 1);
    }
    glBindVertexArray(quad_vao);  // leave the plasma's VAO bound, as everything else expects
    hk.ok = true;
    return true;
}

static unsigned hk_rand(struct hk_state *st) {
    st->rng ^= st->rng << 13;
    st->rng ^= st->rng >> 17;
    st->rng ^= st->rng << 5;
    return st->rng;
}
static float hk_frand(struct hk_state *st) { return (hk_rand(st) & 0xffffff) / (float)0x1000000; }

static int hk_pick_entry(int set, float px) {
    int best = -1;
    float bd = 1e9f;
    for (int i = 0; i < hk.n; i++) {
        if (hk.e[i].set != set) continue;
        float d = fabsf(hk.e[i].size - px);
        if (d < bd) { bd = d; best = i; }
    }
    return best;
}

static const struct hk_entry *hk_ent(const struct hk_state *st, int layer) {
    return &hk.e[layer && st->entry_far >= 0 ? st->entry_far : st->entry];
}
// Left edge of a stream's cells: columns are the near grid; a behind stream sits centered in its column.
static int hk_x(const struct hk_state *st, const struct hk_stream *s) {
    const struct hk_entry *n = &hk.e[st->entry], *e = hk_ent(st, s->layer);
    return s->col * n->cw + (n->cw - e->cw) / 2;
}

static void *hackerman_create(const struct fx_input *in) {
    if (!hk_load_atlas()) return NULL;
    struct hk_state *st = calloc(1, sizeof *st);
    if (!st) return NULL;
    st->entry = -1;
    st->rng = 0x9e3779b9u ^ (unsigned)(in->t * 1000.0) ^ (unsigned)rand();
    if (!st->rng) st->rng = 1;
    return st;
}
static void hackerman_destroy(void *p) { free(p); }

// Head steps taken at `age` (the shader's hkSteps() is the same): a quick burst of `burst` glyphs, then fall speed.
#define HK_BURST_RATE 90.0
#define HK_DROP_S 0.4     // after its life, the last head drops off and fades over this long
static int hk_steps(const struct hk_stream *s, double age) {
    if (age < 0) return -1;
    double tb = s->burst / HK_BURST_RATE;
    return age < tb ? (int)floor(age * HK_BURST_RATE) : (int)floor(s->burst + (age - tb) * s->speed);
}

// Row extent a stream shows at time t: [top, bot] (bot < top: nothing). Includes the dropping head.
static void hk_rows(const struct hk_stream *s, double t, int *top, int *bot) {
    double age = t - s->birth;
    int steps = hk_steps(s, age), life_steps = hk_steps(s, s->life);
    int head = steps < life_steps ? steps : life_steps;
    *bot = s->row0 + head;
    *top = s->row0 + (steps - (int)s->len + 1 > 0 ? steps - (int)s->len + 1 : 0);
    if (age >= s->life && age < s->life + HK_DROP_S) {
        int drop = s->row0 + life_steps + 1 + (int)floor((age - s->life) * s->speed * 1.4);
        if (*top > *bot) *top = drop;
        *bot = drop;
    }
    if (age < 0) *bot = *top - 1;
}

static void hk_spawn(struct hk_state *st, const struct fx_input *in, int col, float y, float fast, bool drizzle) {
    const struct hk_entry *n = &hk.e[st->entry];
    if (col < 0 || col >= HK_COLS || col * n->cw >= in->bw || y >= in->bh || y < 0) return;
    int layer = !drizzle && st->entry_far >= 0 && hk_frand(st) < 0.3f;
    const struct hk_entry *e = hk_ent(st, layer);
    int phase = (int)(hk_rand(st) % (unsigned)e->ch);
    int row = (int)floorf((y - phase) / e->ch);
    if (st->n >= (in->chill ? HK_MAX * 2 / 5 : HK_MAX)) {  // full: the oldest goes
        memmove(&st->s[0], &st->s[1], (size_t)(st->n - 1) * sizeof st->s[0]);
        st->n--;
    }
    struct hk_stream *s = &st->s[st->n++];
    float lenp = in->p[HK_LENGTH], spd = in->p[HK_SPEED];
    s->col = col;
    s->row0 = row;
    s->layer = layer;
    s->phase = phase;
    s->birth = in->t;
    s->seed = hk_rand(st) & 0xffffff;
    s->tint = (int)(hk_rand(st) % 8);
    s->word = (int)(hk_rand(st) % 64);
    s->ptop = 0, s->pbot = -1;
    if (drizzle) {  // one clear stream from the tip: 8-12 glyphs, bright head, calm
        s->speed = spd * 0.8f;
        s->life = 1.6f + 0.6f * hk_frand(st);
        s->len = (8.0f + 4.0f * hk_frand(st)) * (lenp / 14.0f > 1.0f ? lenp / 14.0f : 1.0f);
        s->bright = 1.0f;
        s->burst = 1.0f;
    } else {
        s->burst = 4.0f + 2.99f * hk_frand(st);  // the wake hangs at once
        float sf = 0.6f + 0.8f * hk_frand(st);  // per-column speed
        s->speed = spd * sf * (1.0f + 0.3f * fast) * (layer ? 0.7f : 1.0f);
        s->life = (0.8f + 1.7f * hk_frand(st)) * (0.8f + 0.45f * fast);
        // length ~4..14 at the default 14, loosely tied to speed (faster = longer)
        s->len = lenp * (0.29f + 0.71f * (0.6f * (sf - 0.6f) / 0.8f + 0.4f * hk_frand(st))) * (0.9f + 0.25f * fast);
        s->birth = in->t + 0.12 * hk_frand(st);  // a little start jitter: the line of heads is ragged, not a staircase
        // per-column brightness: the behind layer sits well back, like the wallpaper's depths
        s->bright = layer ? 0.42f + 0.18f * hk_frand(st) : 0.72f + 0.28f * hk_frand(st);
    }
    if (in->chill) { s->life *= 0.7f; s->len *= 0.7f; }
    if (s->len < 3) s->len = 3;
    st->last_birth[col] = in->t;
    st->last_any = in->t;
    st->last_row[col] = (int)floorf(y / n->ch);
}

static void hk_add_rect(struct fx_result *r, int x, int y, int w, int h) {
    if (r->full) return;
    if (r->nrects >= FX_MAX_RECTS) {  // merge into the nearest by x (bounding box)
        int best = 0;
        long bd = LONG_MAX;
        for (int i = 0; i < r->nrects; i++) {
            long d = labs((long)r->rects[4 * i] - x);
            if (d < bd) { bd = d; best = i; }
        }
        int *q = &r->rects[4 * best];
        int x0 = q[0] < x ? q[0] : x, y0 = q[1] < y ? q[1] : y;
        int x1 = q[0] + q[2] > x + w ? q[0] + q[2] : x + w, y1 = q[1] + q[3] > y + h ? q[1] + q[3] : y + h;
        q[0] = x0, q[1] = y0, q[2] = x1 - x0, q[3] = y1 - y0;
        return;
    }
    int *q = &r->rects[4 * r->nrects++];
    q[0] = x, q[1] = y, q[2] = w, q[3] = h;
}

static void hackerman_update(void *p, const struct fx_input *in, struct fx_result *r) {
    struct hk_state *st = p;
    int set = (int)in->p[HK_GLYPHS];
    float want_px = in->p[HK_SIZE] * in->scale;
    if (st->entry < 0 || set != st->glyphs || fabsf(want_px - st->size_px) > 0.01f) {
        int e = hk_pick_entry(set, want_px);
        if (e < 0) e = hk_pick_entry(0, want_px);
        if (e != st->entry) {  // a new grid: start over
            st->n = 0;
            r->full = true;
            for (int i = 0; i < HK_COLS; i++) st->last_birth[i] = -1e9, st->last_row[i] = -1000;
        }
        st->entry = e;
        st->entry_far = -1;
        for (int i = 0; i < hk.n; i++)  // the next smaller baked size of the same set
            if (hk.e[i].set == hk.e[e].set && hk.e[i].size < hk.e[e].size &&
                (st->entry_far < 0 || hk.e[i].size > hk.e[st->entry_far].size))
                st->entry_far = i;
        st->glyphs = set;
        st->size_px = want_px;
    }
    const struct hk_entry *e = &hk.e[st->entry];
    double t = in->t;

    // emission along the path of travel
    float fast = 0;
    if (in->moved) {
        float dx = in->x1 - in->x0, dy = in->y1 - in->y0;
        float dt = (float)(in->dt > 1.0 / 240 ? in->dt : 1.0 / 60);
        float v = sqrtf(dx * dx + dy * dy) / in->scale / dt;  // logical px/s
        fast = fminf(1.0f, fmaxf(0.0f, (v - 250.0f) / 1750.0f));
        // a slow drag drips; past ~1000 px/s every glyph cell along the path rains (no gaps) at density >= 0.6
        float dens = in->p[HK_DENSITY];
        float sm = fminf(1.0f, fmaxf(0.0f, (fast - 0.2f) / 0.5f));
        sm = sm * sm * (3 - 2 * sm);
        float plo = 0.05f + 0.08f * dens, phi = fminf(0.95f, 0.25f + 0.6f * dens);  // a flick at 0.6: ~60% of columns
        float prob = plo + (phi - plo) * sm;
        float adx = fabsf(dx), ady = fabsf(dy);
        float vert = ady / (adx + ady + 1e-3f);  // 0 sideways .. 1 straight up/down
        float plen = sqrtf(dx * dx + dy * dy);
        int nsamp = (int)ceilf(plen / (0.5f * (e->cw < e->ch ? e->cw : e->ch))) + 1;
        if (nsamp > 600) nsamp = 600;
        for (int j = 1; j <= nsamp; j++) {  // sample the segment every half cell: interpolated, so nothing is skipped
            float u = (float)j / nsamp;
            float x = in->x0 + dx * u, y = in->y0 + dy * u;
            // a stroke up or down scatters into the neighboring columns, so it reads as a stroke, not one column
            float jit = vert > 0.35f ? (hk_frand(st) * 2 - 1) * 1.3f * e->cw * vert : 0;
            int c = (int)floorf((x + jit) / e->cw), row = (int)floorf(y / e->ch);
            if (c < 0 || c >= HK_COLS) continue;
            bool ready = t - st->last_birth[c] > 0.3 || abs(row - st->last_row[c]) >= (vert > 0.5f ? 2 : 3);
            if (ready && hk_frand(st) < prob) hk_spawn(st, in, c, y, fast, false);
            else if (ready) st->last_birth[c] = t, st->last_row[c] = row;  // a gap stays a gap (no retry next sample)
        }
        int c1 = (int)floorf(in->x1 / e->cw);
        if (c1 >= 0 && c1 < HK_COLS && t - st->last_any > 0.3)
            hk_spawn(st, in, c1, in->y1, fast, false);  // the pointer itself always drips a little, even creeping
        st->next_drizzle = t + 0.35;
    } else if (in->has_pos && in->p[HK_DRIZZLE] > 0 && in->still > 0.3 && in->still < in->idle_seconds - 1.5 && t >= st->next_drizzle) {
        int c = (int)floorf(in->x1 / e->cw);
        hk_spawn(st, in, c, in->y1, 0, true);
        // the next drop starts when this one is ~a third of the way down (drizzle 0.5), so a tail is always alive
        float frac = 0.6f - 0.4f * in->p[HK_DRIZZLE];
        st->next_drizzle = t + st->s[st->n - 1].life * frac * (0.9 + 0.2 * hk_frand(st)) * (in->chill ? 1.4 : 1.0);
    }

    // age out, damage, the visible signature
    unsigned sig = 2166136261u;
    int w = 0;
    for (int i = 0; i < st->n; i++) {
        struct hk_stream *s = &st->s[i];
        int top, bot;
        hk_rows(s, t, &top, &bot);
        const struct hk_entry *le = hk_ent(st, s->layer);
        int pad = le->pad, nrows = (in->bh - s->phase + le->ch - 1) / le->ch;
        if (bot >= nrows) bot = nrows - 1;
        bool dead = top > bot && t - s->birth > s->life + HK_DROP_S;
        int dtop = s->pbot >= s->ptop ? (s->ptop < top ? s->ptop : top) : top;
        int dbot = s->pbot >= s->ptop ? (s->pbot > bot ? s->pbot : bot) : bot;
        if (dbot >= dtop && (top != s->ptop || bot != s->pbot || !dead))
            hk_add_rect(r, hk_x(st, s) - pad, s->phase + dtop * le->ch - pad, le->cw + 2 * pad, (dbot - dtop + 1) * le->ch + 2 * pad);
        if (dead) continue;
        s->ptop = top, s->pbot = bot;
        unsigned steps = (unsigned)hk_steps(s, t - s->birth);
        sig = (sig ^ (steps + 31u * s->seed)) * 16777619u;
        st->s[w++] = *s;
    }
    st->n = w;
    unsigned flick = (unsigned)floor(t * 12.0);  // the shader's flicker / flicker-out steps 12 times a second
    if (st->n) sig = (sig ^ flick) * 16777619u;
    r->unchanged = !r->full && sig == st->sig && st->n > 0;
    if (!r->unchanged) st->sig = sig;
    bool drizzling = in->has_pos && in->p[HK_DRIZZLE] > 0 && in->still < in->idle_seconds - 1.5;
    r->settled = st->n == 0 && !drizzling && in->still > 0.3;
    if (st->n == 0 && !r->settled) r->unchanged = !r->full && st->sig == 0;
    if (st->n == 0) st->sig = 0;
    r->fps = in->moved ? 0 : (in->chill ? 20 : 30);
    if (st->n == 0 && drizzling) r->fps = 10;  // waiting for the next drop
}

static const float HK_CLASSIC[4][3] = {{0.90f, 1.00f, 0.92f}, {0.55f, 1.00f, 0.62f}, {0.00f, 1.00f, 0.255f}, {0.00f, 0.42f, 0.10f}};
static const float HK_AMBER[4][3] = {{1.00f, 0.95f, 0.82f}, {1.00f, 0.77f, 0.38f}, {1.00f, 0.69f, 0.00f}, {0.42f, 0.23f, 0.00f}};
static const char HK_WORDS[] = "BRO  SEND IT  SUDO  ROOT  GAINS  HACK THE PLANET  FULL SEND  ";  // <= 64 (the uniform array)

static void hk_pass(struct hk_state *st, const struct fx_input *in, int layer, const float *buf, int n, int base) {
    if (!n) return;
    const struct hk_entry *e = hk_ent(st, layer);
    glUniform4i(hk.uCell, e->cw, e->ch, e->pad, 0);
    glUniform4i(hk.uEntry, e->x, e->y, e->per_line, e->count);
    for (int i = 0; i < 4; i++)
        glVertexAttribPointer(1 + i, 4, GL_FLOAT, GL_FALSE, 16 * sizeof(float),
                              (void *)(uintptr_t)((base * 16 + i * 4) * sizeof(float)));
    (void)buf;
    (void)in;
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n);
}

static void hackerman_draw(void *p, const struct fx_input *in) {
    struct hk_state *st = p;
    if (!st->n) return;
    static float buf[HK_MAX * 16];
    float tb = (float)fmod(in->t, 512.0);  // shader clock: small, so float keeps sub-ms precision
    int nfar = 0;  // behind streams first in the buffer, then near ones
    for (int i = 0; i < st->n; i++) nfar += st->s[i].layer == 1;
    int k = 0;
    for (int pass = 1; pass >= 0; pass--) {
        for (int i = 0; i < st->n; i++) {
            const struct hk_stream *s = &st->s[i];
            if (s->layer != pass) continue;
            const struct hk_entry *e = hk_ent(st, s->layer);
            float *b = &buf[16 * k++];
            b[0] = (float)hk_x(st, s);
            b[1] = (float)(s->phase + s->ptop * e->ch);
            b[2] = (float)(s->phase + (s->pbot + 1) * e->ch);
            b[3] = (float)s->row0;
            b[4] = tb - (float)(in->t - s->birth);
            b[5] = s->speed, b[6] = s->life, b[7] = s->len;
            b[8] = (float)s->seed, b[9] = s->bright, b[10] = (float)s->tint, b[11] = (float)s->word;
            b[12] = s->burst, b[13] = (float)s->phase, b[14] = b[15] = 0;
        }
    }
    glUseProgram(hk.prog);
    glUniform2f(hk.uBuf, (float)in->bw, (float)in->bh);
    glUniform1f(hk.uT, tb);
    int pal = (int)in->p[HK_PALETTE];
    const struct fx_colors *c = &in->c[0], *tints = &in->c[1];
    float col[4][3];
    memcpy(col, pal == 2 ? HK_AMBER : HK_CLASSIC, sizeof col);
    if ((pal == 0 || pal == 3) && c->n >= 4) memcpy(col, c->rgb, sizeof col);
    glUniform3fv(hk.uHead, 1, col[0]);
    glUniform3fv(hk.uBright, 1, col[1]);
    glUniform3fv(hk.uMid, 1, col[2]);
    glUniform3fv(hk.uDim, 1, col[3]);
    int nt = pal == 3 ? (tints->n < 8 ? tints->n : 8) : 0;
    if (nt) glUniform3fv(hk.uTints, nt, &tints->rgb[0][0]);
    glUniform1i(hk.uNTints, nt);
    glUniform1f(hk.uGlow, in->p[HK_GLOW]);
    glUniform1f(hk.uBrightness, in->p[HK_BRIGHTNESS]);
    glUniform1f(hk.uSmoke, in->p[HK_SMOKE]);
    if ((int)in->p[HK_GLYPHS] == 3 && hk.e[st->entry].set == 3) {
        int words[64], n = 0;
        for (const char *q = HK_WORDS; *q && n < 64; q++) words[n++] = *q >= 'A' && *q <= 'Z' ? *q - 'A' : -1;
        glUniform1iv(hk.uWords, n, words);
        glUniform1i(hk.uWordLen, n);
    } else
        glUniform1i(hk.uWordLen, 0);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, hk.tex);
    glUniform1i(glGetUniformLocation(hk.prog, "uAtlas"), 0);
    glBindVertexArray(hk.vao);
    glBindBuffer(GL_ARRAY_BUFFER, hk.inst);
    glBufferSubData(GL_ARRAY_BUFFER, 0, (GLsizeiptr)k * 16 * sizeof(float), buf);
    glEnable(GL_BLEND);
    glBlendEquation(GL_MAX);  // a cell drawn by two streams keeps the brighter one
    glBlendFunc(GL_ONE, GL_ONE);
    hk_pass(st, in, 1, buf, nfar, 0);
    hk_pass(st, in, 0, buf, k - nfar, nfar);
    glBlendEquation(GL_FUNC_ADD);
    glDisable(GL_BLEND);
    glBindVertexArray(quad_vao);
}

static const struct fx_effect fx_hackerman = {
    .name = "hackerman", .title = "Hackerman", .tail_grace = 4.0f,
    .params = hackerman_params, .nparams = HK_NPARAMS,
    .create = hackerman_create, .update = hackerman_update, .draw = hackerman_draw, .destroy = hackerman_destroy,
};

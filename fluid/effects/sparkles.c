// SPDX-License-Identifier: MIT
// What comes off the tip of a wand: hard white stars that snap to full size, twinkle where they are, and vanish.
// A quick flick sends a run of light down its path and ends in one big star. A click throws a ring of them, now and
// then in the shape of a card suit. Draw a circle and a rabbit comes out of it, joined up like a constellation.
#define SPK_MAX 288
#define SPK_BATCH 96         // uniforms for this many at a time
#define SPK_BOXES 30
#define SPK_PATH 160
_Static_assert(SPK_BOXES * 2 <= FX_MAX_RECTS, "sparkles report old and new bounds");

enum { SPK_AMOUNT, SPK_SIZE, SPK_TWINKLE, SPK_STARS, SPK_CLICK, SPK_RABBIT };
enum { SPK_TINY, SPK_SMALL, SPK_BIG, SPK_KEPT };  // which go first when there are too many; SPK_KEPT never does

struct spk {
    float x, y, tx, ty;       // let go here, lands there a tenth of a second later. A line: its two ends
    float size, turn;         // half its longest point, in buffer pixels; its tilt as it snaps open
    float life, beat;         // seconds; twinkles per second
    double born;              // may lie ahead: a run of light is stars born one after another
    unsigned char points;     // 4, 6 or 8; 0 is a line, 1 a round flash of light
    unsigned char rank, tint;
};
struct spk_step { float x, y, bend; double t; };

struct sparkles_state {
    struct spk star[SPK_MAX];
    int n, visible, nbefore;
    float place[SPK_MAX][4], form[SPK_MAX][4];
    int before[SPK_BOXES][4];
    struct spk_step path[SPK_PATH];
    int steps;                // written so far; the newest is steps - 1
    float carry, spacing;     // buffer pixels since the last star, and until the next
    float since_big, big_after;
    float speed, heading;     // logical pixels per second, smoothed; radians
    bool flicked;
    double click, circled, rest_at;
    int rests;
    unsigned char suits[4];
    int suit, until_suit;
    GLuint shader;
    GLint screen, places, forms, scale, tints;
};

static const struct fx_param sparkles_params[] = {
    {"amount", FX_NUM, .6f, .15f, 1.f, NULL},
    {"size", FX_NUM, 1.f, .6f, 1.8f, NULL},
    {"twinkle", FX_NUM, 1.f, .5f, 2.f, NULL},
    {"stars", FX_CHOICE, 0, 0, 0, "mixed|four|six|eight"},
    {"click", FX_CHOICE, 0, 0, 0, "cards|ring|off"},
    {"rabbit", FX_CHOICE, 0, 0, 0, "on|off"},
    {"palette", FX_CHOICE, 0, 0, 0, "white|deck|rainbow"},
    {"colors", FX_COLORS, 0, 0, 0, NULL},
};

static const char sparkles_vs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "uniform vec2 uScreen; uniform float uScale; uniform vec4 uPlace[96], uForm[96];\n"
    "out vec2 at; flat out vec4 form; flat out float size;\n"
    "void main(){\n"
    " vec2 corner=vec2((gl_VertexID&1)==0?-1.:1.,gl_VertexID<2?-1.:1.);\n"
    " vec4 p=uPlace[gl_InstanceID]; form=uForm[gl_InstanceID]; size=p.z;\n"
    " float c=cos(p.w),s=sin(p.w),pad=2.+(form.x<.5?7.:3.)*uScale;\n"
    " at=corner*vec2(form.x<.5?pad:p.z*(form.x<1.5?1.:1.3)+pad,form.x<.5||form.x>1.5?p.z*(form.x<.5?1.:1.3)+pad:p.z+pad);\n"
    " gl_Position=vec4((p.xy+mat2(c,s,-s,c)*at)/uScreen*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);\n"
    "}\n";
// Every edge is one screen pixel wide whatever the scale. A star is solid white and gives off a little cold light, which
// is added to what lies under it. A thin blue rim, unseen on a dark picture, holds its shape on a white one.
static const char sparkles_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 at; flat in vec4 form; flat in float size; uniform float uScale; uniform vec3 uTints[12]; out vec4 fragColor;\n"
    "const vec3 RIM=vec3(.05,.08,.22);\n"
    "vec2 best;\n"  // coverage, distance
    "void arm(vec2 dir,float len,float wide){\n"
    " float along=abs(dot(at,dir)),off=abs(at.x*dir.y-at.y*dir.x),k=max(0.,1.-along/len),half_=wide*k*k;\n"
    " best=vec2(max(best.x,clamp(half_+.5-off,0.,1.)*min(1.,half_*2.6)),min(best.y,max(off-half_,along-len)));\n"
    "}\n"
    "void main(){\n"
    " vec3 tint=uTints[int(form.z)],cold=tint*vec3(.74,.86,1.); float light=form.y,r=length(at); best=vec2(0.,99.);\n"
    " if(form.x<.5){\n"
    "  float end=clamp(size-abs(at.y),0.,1.),off=abs(at.x),ink=clamp(.5+.55*uScale-off,0.,1.)*end,k=max(0.,1.-off/(7.*uScale));\n"
    "  float rim=(1.-smoothstep(.4*uScale,2.4*uScale,off))*.34*end;\n"
    "  fragColor=(vec4(mix(vec3(1.),tint,.5)*ink,ink)+(vec4(RIM,1.)*rim+vec4(cold*.45*k*k*clamp((size-abs(at.y))/(7.*uScale),0.,1.),0.))*(1.-ink))*light; return;\n"
    " }\n"
    " if(form.x<1.5){ float k=max(0.,1.-r/size); fragColor=vec4(mix(cold,vec3(1.),k*k)*k*k*(.35+.65*k)*light,0.); return; }\n"
    " float wide=max(.7*uScale,size*form.w);\n"
    " if(form.x<5.){ arm(vec2(0.,1.),size,wide); arm(vec2(1.,0.),size*.66,wide); }\n"
    " else if(form.x<7.){ arm(vec2(0.,1.),size,wide); arm(vec2(.8660254,.5),size*.86,wide); arm(vec2(.8660254,-.5),size*.86,wide); }\n"
    " else { arm(vec2(0.,1.),size,wide); arm(vec2(1.,0.),size*.8,wide); arm(vec2(.7071068),size*.46,wide*.8); arm(vec2(.7071068,-.7071068),size*.46,wide*.8); }\n"
    " float core=max(.8*uScale,size*.12),ink=max(best.x,clamp(core+.5-r,0.,1.)),k=max(0.,1.-r/(size*1.3+2.*uScale));\n"
    " float rim=(1.-smoothstep(0.,1.9*uScale,min(best.y,r-core)))*mix(.26,.44,smoothstep(8.*uScale,16.*uScale,size));\n"
    " float glow=(.75*exp(-r*r/(size*size*.06+.5))+.5*k*k*k)*(1.-1.7*rim);\n"
    " vec3 white=mix(vec3(1.),tint,smoothstep(.10,.55,r/size));\n"
    " fragColor=(vec4(white*ink,ink)+(vec4(RIM,1.)*rim+vec4(cold*glow,0.))*(1.-ink))*light;\n"
    "}\n";

static float spk_between(float lo, float hi) { return lo + (hi - lo) * frand(); }
static float spk_scatter(void) { return (frand() + frand() + frand() - 1.5f) * .667f; }  // -1 to 1, mostly near 0

static void *sparkles_create(const struct fx_input *in) {
    struct sparkles_state *st = calloc(1, sizeof *st);
    if (!st) return NULL;
    st->shader = fx_program(sparkles_vs, sparkles_fs);
    st->screen = glGetUniformLocation(st->shader, "uScreen");
    st->places = glGetUniformLocation(st->shader, "uPlace[0]");
    st->forms = glGetUniformLocation(st->shader, "uForm[0]");
    st->scale = glGetUniformLocation(st->shader, "uScale");
    st->tints = glGetUniformLocation(st->shader, "uTints[0]");
    st->click = in->last_click <= in->t ? in->last_click : 0;
    st->circled = -1e9;
    st->big_after = spk_between(60, 200);
    st->suit = 4;
    st->until_suit = (int)spk_between(1, 3.99f);
    return st;
}
static void sparkles_destroy(void *state) { free(state); }

// A free place, taken from the oldest of the least important when all are in use. NULL: this one matters less than all of them.
static struct spk *spk_new(struct sparkles_state *st, int rank) {
    if (st->n < SPK_MAX) return &st->star[st->n++];
    for (int low = SPK_TINY; low < rank && low < SPK_KEPT; low++)
        for (int i = 0; i < st->n; i++)
            if (st->star[i].rank == low) {
                memmove(&st->star[i], &st->star[i + 1], (size_t)(st->n - 1 - i) * sizeof st->star[0]);
                return &st->star[st->n - 1];
            }
    return NULL;
}

// One star at x, y, thrown a few pixels toward (dx, dy). `size` in logical pixels; it gives `beats` flashes, then is gone.
static struct spk *spk_star(struct sparkles_state *st, const struct fx_input *in, int rank, float x, float y, float dx, float dy,
                            float size, float life, int beats, double born) {
    struct spk *s = spk_new(st, rank);
    if (!s) return NULL;
    const int kind = (int)in->p[SPK_STARS];
    const float roll = frand();
    *s = (struct spk){
        .x = x, .y = y, .tx = x + dx * in->scale, .ty = y + dy * in->scale, .size = size * in->scale * in->p[SPK_SIZE],
        .turn = spk_between(-.9f, .9f), .life = life * in->p[SPK_TWINKLE], .born = born, .rank = (unsigned char)rank,
        .points = kind == 1 ? 4 : kind == 2 ? 6 : kind == 3 ? 8 : rank == SPK_TINY || roll < .62f ? 4 : roll < .84f ? 8 : 6,
        .tint = (unsigned char)(frand() * 11.99f),
    };
    s->beat = (beats + .5f) / s->life;  // the last flash ends in the dark
    return s;
}
static void spk_line(struct sparkles_state *st, float x, float y, float tx, float ty, float life, double born) {
    struct spk *s = spk_new(st, SPK_KEPT);
    if (s) *s = (struct spk){.x = x, .y = y, .tx = tx, .ty = ty, .size = hypotf(tx - x, ty - y) / 2, .life = life, .born = born, .rank = SPK_KEPT};
}

// What the moving tip sheds at one point of its way: mostly dust, many small stars, and here and there a showpiece as
// tall as the pointer. (ux, uy) is the way it goes.
static void spk_shed(struct sparkles_state *st, const struct fx_input *in, float x, float y, float ux, float uy, bool quick) {
    const float s = in->scale, side = spk_scatter(), away = side < 0 ? -1 : 1;
    const bool big = st->since_big > st->big_after * s, small = !big && frand() < .37f;
    const float wide = (big ? 8 : small ? 17 : 25) * (quick ? .7f : 1), throw = spk_between(3, quick ? 10 : 17);
    const int rank = big ? SPK_BIG : small ? SPK_SMALL : SPK_TINY;
    const float size = big ? spk_between(23, 38) : small ? spk_between(9, 18) : spk_between(3.4f, 7.5f);
    const float life = big ? spk_between(.6f, 1.05f) : small ? spk_between(.5f, 1.25f) : spk_between(.35f, 1.3f);
    const int beats = 1 + (int)(life * spk_between(1.2f, 2.6f));
    x += -uy * side * wide * s, y += ux * side * wide * s;
    spk_star(st, in, rank, x, y, -uy * away * throw + ux * throw * .5f, ux * away * throw + uy * throw * .5f, size, life, beats,
             in->t + frand() * .03f);
    if (big) st->since_big = 0, st->big_after = spk_between(48, 125) / (.4f + in->p[SPK_AMOUNT]);
}

// Round light with no edge, gone in a blink.
static void spk_flash(struct sparkles_state *st, const struct fx_input *in, float size, float life, double born) {
    struct spk *f = spk_new(st, SPK_KEPT);
    if (f) *f = (struct spk){.x = in->x1, .y = in->y1, .tx = in->x1, .ty = in->y1, .size = size * in->scale * in->p[SPK_SIZE], .life = life,
                             .born = born, .points = 1, .rank = SPK_KEPT, .tint = (unsigned char)(frand() * 11.99f)};
}

static struct spk_step *spk_back(struct sparkles_state *st, int i) {  // the i-th newest step
    return &st->path[(st->steps - 1 - i) % SPK_PATH];
}

// The tip stopped dead after a flick: light runs down the last of its path and rings out in one big star.
static void spk_flourish(struct sparkles_state *st, const struct fx_input *in) {
    const float s = in->scale, reach = 520 * s;
    const int have = st->steps < SPK_PATH ? st->steps : SPK_PATH;
    float length = 0;
    int last = 0;
    while (last + 1 < have && length < reach && in->t - spk_back(st, last + 1)->t < .6) {
        length += hypotf(spk_back(st, last)->x - spk_back(st, last + 1)->x, spk_back(st, last)->y - spk_back(st, last + 1)->y);
        last++;
    }
    if (length > 90 * s) {
        const int count = (int)fminf(12, length / (34 * s));
        const float gap = length / (count + .4f);
        float along = 0;
        int step = 0;
        for (int i = 1; i <= count; i++) {
            const float goal = i * gap + spk_between(-.22f, .22f) * gap;
            while (step < last) {
                const struct spk_step *a = spk_back(st, step), *b = spk_back(st, step + 1);
                const float leg = hypotf(a->x - b->x, a->y - b->y);
                if (along + leg >= goal && leg > 0) {
                    const float f = (goal - along) / leg, near = 1 - (float)i / (count + 1);
                    spk_star(st, in, SPK_KEPT, a->x + (b->x - a->x) * f + spk_scatter() * 7 * s, a->y + (b->y - a->y) * f + spk_scatter() * 7 * s,
                             0, 0, 9 + 17 * near * spk_between(.7f, 1.15f), spk_between(.28f, .5f), 1, in->t + .13f * near);
                    break;
                }
                along += leg, step++;
            }
        }
    }
    struct spk *tip = spk_star(st, in, SPK_KEPT, in->x1, in->y1, 0, 0, spk_between(52, 66), spk_between(.6f, .8f), 1, in->t + .14);
    spk_flash(st, in, 92, .3f, in->t + .14);
    if (tip) {
        tip->turn = frand() < .5f ? -1.1f : 1.1f;
        if (!in->p[SPK_STARS]) tip->points = frand() < .7f ? 4 : 8;
    }
}

// Card suits, traced once round, in hundredths of half their height, y down.
static const signed char spk_suits[4][19][2] = {
    // spade
    {{0, -100}, {28, -62}, {62, -28}, {84, 8}, {74, 44}, {42, 54}, {10, 34}, {14, 70}, {30, 98}, {-30, 98}, {-14, 70}, {-10, 34}, {-42, 54}, {-74, 44}, {-84, 8}, {-62, -28}, {-28, -62}, {0, -100}, {0, -100}},
    // heart
    {{0, 96}, {32, 62}, {64, 28}, {88, -10}, {86, -48}, {62, -78}, {30, -78}, {8, -58}, {0, -38}, {-8, -58}, {-30, -78}, {-62, -78}, {-86, -48}, {-88, -10}, {-64, 28}, {-32, 62}, {0, 96}, {0, 96}, {0, 96}},
    // club
    {{12, -34}, {38, -56}, {30, -90}, {0, -104}, {-30, -90}, {-38, -56}, {-12, -34}, {-48, -40}, {-82, -14}, {-76, 28}, {-40, 42}, {-10, 26}, {-30, 98}, {30, 98}, {10, 26}, {40, 42}, {76, 28}, {82, -14}, {48, -40}},
    // diamond
    {{0, -102}, {20, -66}, {42, -32}, {66, 0}, {42, 32}, {20, 66}, {0, 102}, {-20, 66}, {-42, 32}, {-66, 0}, {-42, -32}, {-20, -66}, {0, -102}, {0, -102}, {0, -102}, {0, -102}, {0, -102}, {0, -102}, {0, -102}},
};

static void spk_clicked(struct sparkles_state *st, const struct fx_input *in) {
    const float s = in->scale, tilt = frand() * 6.2831853f;
    struct spk *flash = spk_star(st, in, SPK_KEPT, in->x1, in->y1, 0, 0, spk_between(40, 50), .36f, 1, in->t);
    spk_flash(st, in, spk_between(82, 100), .24f, in->t);
    if (flash) flash->points = in->p[SPK_STARS] ? flash->points : 8;
    const char *asked = getenv("SPARKLES_SUIT");  // previews and tests: this suit (0 to 3) from the first click
    if (in->p[SPK_CLICK] < .5f && (st->until_suit-- <= 0 || asked)) {
        if (st->suit >= 4) {  // all four come by before one comes back
            for (int i = 0; i < 4; i++) st->suits[i] = (unsigned char)i;
            for (int i = 3; i > 0; i--) {
                const int j = (int)(frand() * (i + .999f)), hold = st->suits[i];
                st->suits[i] = st->suits[j], st->suits[j] = (unsigned char)hold;
            }
            st->suit = 0;
        }
        const int suit = st->suits[st->suit++];
        const signed char (*line)[2] = spk_suits[asked ? atoi(asked) & 3 : suit];
        const float r = spk_between(.58f, .68f) * s, cx = in->x1 - 8 * s, cy = in->y1 - 26 * s;  // clear of the pointer
        const int from = (int)(frand() * 18.99f);
        for (int i = 0; i < 19; i++) {
            const signed char *a = line[i], *b = line[(i + 1) % 19];
            const double born = in->t + .05 + .011 * ((i - from + 19) % 19);
            const float ax = cx + a[0] * r, ay = cy + a[1] * r, bx = cx + b[0] * r, by = cy + b[1] * r;
            if (hypotf(bx - ax, by - ay) < s) continue;
            spk_line(st, ax, ay, bx, by, .78f, born + .05);
            spk_star(st, in, SPK_KEPT, ax, ay, 0, 0, spk_between(8, 14), spk_between(.86f, 1) / in->p[SPK_TWINKLE], 2, born);
        }
        st->until_suit = (int)spk_between(2, 4.99f);
        return;
    }
    const int count = (int)spk_between(15, 22.99f);
    const float far = spk_between(56, 78);
    for (int i = 0; i < count; i++) {
        const float a = tilt + 6.2831853f * (i + spk_between(-.18f, .18f)) / count, d = far * (i % 2 ? spk_between(.62f, .74f) : spk_between(.92f, 1.08f));
        spk_star(st, in, SPK_KEPT, in->x1 + cosf(a) * 12 * s, in->y1 + sinf(a) * 12 * s, cosf(a) * (d - 12), sinf(a) * (d - 12),
                 i % 2 ? spk_between(5, 9) : spk_between(12, 19), spk_between(.4f, .7f), frand() < .5f ? 1 : 2, in->t + frand() * .035f);
    }
}

// The rabbit, chin first and once round, then his eyes and nose. Hundredths of half his height, y down.
#define SPK_OUTLINE 17
static const signed char spk_rabbit[SPK_OUTLINE + 3][2] = {
    {0, 86}, {-36, 78}, {-61, 50}, {-60, 14}, {-38, -10}, {-49, -56}, {-38, -106}, {-17, -60}, {-9, -16},
    {9, -16}, {17, -60}, {38, -106}, {49, -56}, {38, -10}, {60, 14}, {61, 50}, {36, 78},
    {-25, 30}, {25, 30}, {0, 54},
};

// The tip came full circle: light runs round the ring and the rabbit hops out of it, winks and is gone.
static void spk_circle(struct sparkles_state *st, const struct fx_input *in, int first, float cx, float cy, float radius) {
    const float s = in->scale, r = fminf(118 * s, fmaxf(44 * s, radius * .86f));
    const int count = 14;
    for (int i = 0; i < count; i++) {
        const struct spk_step *p = spk_back(st, first - first * i / count);
        spk_star(st, in, SPK_KEPT, p->x, p->y, 0, 0, spk_between(11, 20), spk_between(.3f, .5f), 1, in->t + .022 * i);
    }
    const double born = in->t + .3, gone = born + 1.75;
    const float hop = r / s * .34f;
    for (int i = 0; i < SPK_OUTLINE + 3; i++) {
        const float x = cx + spk_rabbit[i][0] * r / 100, y = cy + spk_rabbit[i][1] * r / 100;
        const double at = born + (i < SPK_OUTLINE ? .015 * (i <= SPK_OUTLINE / 2 ? i : SPK_OUTLINE - i) : .2), end = gone - .16 * (spk_rabbit[i][1] + 100) / 200;
        struct spk *star = spk_star(st, in, SPK_KEPT, x, y + hop * s, 0, -hop, i < SPK_OUTLINE ? spk_between(7, 11) : i < SPK_OUTLINE + 2 ? 15 : 7, 1, 3, at);
        if (!star) return;
        star->life = (float)(end - at);
        star->beat = i == SPK_OUTLINE ? 1.5f / star->life : i == SPK_OUTLINE + 1 ? .5f / star->life : spk_between(2.2f, 3.4f);
        star->points = i == SPK_OUTLINE || i == SPK_OUTLINE + 1 ? 8 : 4;
        if (i < SPK_OUTLINE) {
            const signed char *next = spk_rabbit[(i + 1) % SPK_OUTLINE];
            spk_line(st, x, y, cx + next[0] * r / 100, cy + next[1] * r / 100, (float)(end - at) - .2f, at + .13);
        }
    }
    st->circled = in->t;
}

// Whether the last of the path is one whole round that ends where it began.
static bool spk_round(struct sparkles_state *st, const struct fx_input *in) {
    const float s = in->scale;
    const int have = st->steps < SPK_PATH ? st->steps : SPK_PATH;
    const struct spk_step *now = spk_back(st, 0);
    float turned = 0, x0 = now->x, x1 = now->x, y0 = now->y, y1 = now->y;
    for (int i = 1; i < have; i++) {
        const struct spk_step *p = spk_back(st, i);
        if (in->t - p->t > 2.2) return false;
        turned += spk_back(st, i - 1)->bend;
        x0 = fminf(x0, p->x), x1 = fmaxf(x1, p->x), y0 = fminf(y0, p->y), y1 = fmaxf(y1, p->y);
        const float w = x1 - x0, h = y1 - y0, most = fmaxf(w, h);
        if (fabsf(turned) < 5.4f) continue;
        if (most < 70 * s || most > 900 * s || fminf(w, h) < most * .5f) return false;
        if (hypotf(now->x - p->x, now->y - p->y) < most * .3f) {
            spk_circle(st, in, i, (x0 + x1) / 2, (y0 + y1) / 2, (w + h) / 4);
            return true;
        }
        if (fabsf(turned) > 7.6f) return false;
    }
    return false;
}

static void sparkles_update(void *state, const struct fx_input *in, struct fx_result *out) {
    struct sparkles_state *st = state;
    const bool light = in->chill || in->covered, shown = !in->cursor || in->cursor->visible;
    const float s = in->scale, dx = in->x1 - in->x0, dy = in->y1 - in->y0, travel = hypotf(dx, dy);
    const float now = in->dt > 0 ? travel / s / fmaxf(.004f, (float)in->dt) : 0;
    st->speed += (now - st->speed) * (now > st->speed ? .7f : 1 - expf(-(float)in->dt * 26));
    if (in->moved && in->has_pos && shown && travel > .05f) {
        const float ux = dx / travel, uy = dy / travel;
        const bool quick = st->speed > 1500;
        const float gap = (light ? 19.f : quick ? 3.4f : 1.7f) * s / in->p[SPK_AMOUNT];
        if (st->spacing <= 0) st->spacing = gap * spk_between(.1f, .6f);
        float done = 0;
        for (int i = 0; i < (light ? 2 : 16); i++) {
            const float need = fmaxf(0, st->spacing - st->carry);
            if (done + need > travel) break;
            done += need;
            st->since_big += st->spacing;
            st->carry = 0, st->spacing = gap * spk_between(.45f, 1.6f);
            spk_shed(st, in, in->x0 + ux * done, in->y0 + uy * done, ux, uy, quick);
        }
        st->carry = fminf(st->spacing, st->carry + travel - done);
        // Its path, for a flourish or a circle.
        const struct spk_step *was = st->steps ? spk_back(st, 0) : NULL;
        const float hx = was ? in->x1 - was->x : 0, hy = was ? in->y1 - was->y : 0;
        if (!was || hypotf(hx, hy) >= 6 * s) {
            const float heading = atan2f(hy, hx);
            float bend = was ? remainderf(heading - st->heading, 6.2831853f) : 0;
            if (was && in->t - was->t > .25) bend = 0;  // it rested: a new stroke
            st->heading = heading;
            st->path[st->steps++ % SPK_PATH] = (struct spk_step){in->x1, in->y1, bend, in->t};
            if (st->steps > 2 * SPK_PATH) st->steps -= SPK_PATH;
            if (!light && in->p[SPK_RABBIT] < .5f && in->t - st->circled > 3.5 && spk_round(st, in)) st->flicked = false;
        }
        if (st->speed > 1700 && in->t - st->circled > 1) st->flicked = true;
        st->rests = 2, st->rest_at = in->t + spk_between(1.5f, 3);
    }
    if (st->flicked && st->speed < 300) {
        st->flicked = false;
        if (!light && shown) spk_flourish(st, in);
    }
    if (in->last_click > st->click && in->last_click <= in->t) {
        if (in->t - in->last_click < .3 && in->has_pos && shown && !light && in->p[SPK_CLICK] < 1.5f) spk_clicked(st, in);
        st->click = in->last_click;
    }
    if (light || !shown) st->rests = 0;
    if (st->rests > 0 && in->has_pos && in->t >= st->rest_at) {  // a last glint or two on the tip
        spk_star(st, in, SPK_SMALL, in->x1 - spk_between(1, 9) * s, in->y1 - spk_between(1, 9) * s, 0, 0, spk_between(13, 21), spk_between(.4f, .6f), 1, in->t);
        st->rests--, st->rest_at = in->t + spk_between(1.8f, 4);
    }

    out->nrects = st->nbefore;
    memcpy(out->rects, st->before, sizeof st->before[0] * (size_t)st->nbefore);
    int live = 0;
    bool young = in->moved;
    double due = st->rests > 0 ? st->rest_at - in->t : 9;
    st->visible = 0;
    for (int i = 0; i < st->n; i++) {
        const struct spk p = st->star[i];
        const float t = (float)(in->t - p.born);
        if (t >= p.life) continue;
        st->star[live++] = p;
        if (t < 0) {
            due = fmin(due, -t);
            continue;
        }
        const float in_ = fminf(1, (t + .008f) / .045f), out_ = fminf(1, (p.life - t) / .07f);
        young |= t < .14f || out_ < 1;
        due = fmin(due, 1 / 32.);
        float *place = st->place[st->visible], *form = st->form[st->visible];
        if (!p.points) {
            place[0] = (p.x + p.tx) / 2, place[1] = (p.y + p.ty) / 2, place[2] = p.size;
            place[3] = atan2f(p.x - p.tx, p.ty - p.y);
            form[0] = 0, form[1] = .72f * in_ * out_, form[2] = 0, form[3] = 0;
            st->visible++;
            continue;
        }
        if (p.points == 1) {
            const float k = 1 - t / p.life;
            place[0] = p.x, place[1] = p.y, place[2] = p.size * (1.15f - .15f * k), place[3] = 0;
            form[0] = 1, form[1] = k * k * in_, form[2] = p.tint, form[3] = 0;
            st->visible++;
            continue;
        }
        float flash = .5f + .5f * cosf(6.2831853f * p.beat * t);
        flash *= flash;
        const float over = t < .1f ? 1 + .22f * sinf(3.1415927f * fminf(1, t / .1f)) : 1, throw = 1 - expf(-t * 24);
        // On whole pixels: a star's thin points stay thin.
        place[0] = floorf(p.x + (p.tx - p.x) * throw) + .5f, place[1] = floorf(p.y + (p.ty - p.y) * throw) + .5f;
        place[2] = fmaxf(1.4f * s, p.size * in_ * over * (.42f + .58f * flash) * out_);
        place[3] = p.turn * expf(-t * 22);
        form[0] = p.points, form[1] = 1, form[2] = p.tint;
        form[3] = p.rank == SPK_TINY ? .2f : p.size > 21 * s ? .1f : .14f;
        st->visible++;
    }
    st->n = live;

    // Neighbors in the list are neighbors on the screen, so a few boxes hold them all.
    st->nbefore = 0;
    const int each = (st->visible + SPK_BOXES - 1) / SPK_BOXES;
    for (int i = 0; i < st->visible; i += each) {
        float x0 = 1e9f, y0 = 1e9f, x1 = -1e9f, y1 = -1e9f;
        for (int j = i; j < i + each && j < st->visible; j++) {
            const float r = st->place[j][2] * (st->form[j][0] > 1 ? 1.3f : 1) + 3 + (st->form[j][0] < 1 ? 7 : 3) * s, reach = r * (fabsf(st->place[j][3]) > .02f ? 1.1f : 1);
            x0 = fminf(x0, st->place[j][0] - reach), x1 = fmaxf(x1, st->place[j][0] + reach);
            y0 = fminf(y0, st->place[j][1] - reach), y1 = fmaxf(y1, st->place[j][1] + reach);
        }
        x0 = fmaxf(0, floorf(x0)), y0 = fmaxf(0, floorf(y0)), x1 = fminf(in->bw, ceilf(x1)), y1 = fminf(in->bh, ceilf(y1));
        if (x1 <= x0 || y1 <= y0) continue;
        const int box[4] = {(int)x0, (int)y0, (int)(x1 - x0), (int)(y1 - y0)};
        memcpy(st->before[st->nbefore++], box, sizeof box);
        memcpy(&out->rects[4 * out->nrects++], box, sizeof box);
    }
    out->unchanged = !out->nrects;
    out->settled = !live && !out->nrects && st->rests <= 0 && in->still > .1;
    out->fps = light ? 24 : young ? 60 : (int)fmin(40, fmax(20, ceil(1 / fmax(due, .001))));
}

static void sparkles_draw(void *state, const struct fx_input *in) {
    struct sparkles_state *st = state;
    if (!st->visible) return;
    float tints[12][3];
    const struct fx_colors *c = &in->c[0];
    for (int i = 0; i < 12; i++)
        if (c->n) memcpy(tints[i], c->rgb[i % c->n], sizeof tints[i]);
        else tints[i][0] = tints[i][1] = tints[i][2] = 1;
    glUseProgram(st->shader);
    glUniform2f(st->screen, in->bw, in->bh);
    glUniform1f(st->scale, in->scale);
    glUniform3fv(st->tints, 12, &tints[0][0]);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glBindVertexArray(quad_vao);
    for (int from = 0; from < st->visible; from += SPK_BATCH) {
        const int n = st->visible - from < SPK_BATCH ? st->visible - from : SPK_BATCH;
        glUniform4fv(st->places, n, st->place[from]);
        glUniform4fv(st->forms, n, st->form[from]);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n);
    }
    glDisable(GL_BLEND);
}

static const struct fx_effect fx_sparkles = {
    .name = "sparkles", .title = "Sparkles", .params = sparkles_params, .nparams = sizeof sparkles_params / sizeof sparkles_params[0],
    .create = sparkles_create, .update = sparkles_update, .draw = sparkles_draw, .destroy = sparkles_destroy,
};

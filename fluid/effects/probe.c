// fluid/effects/probe.c — the smallest possible effect (hidden: tests and EFFECTS.md's worked example). Squares
// trail the pointer and fade over 0.5 s; drawn with scissored clears, so no shader at all.
#define PROBE_N 48
struct probe {
    struct { float x, y; double t; } dot[PROBE_N];
    int n;                     // dots written so far (ring index = n % PROBE_N)
    float prev[PROBE_N * 4];   // rects of the previous frame (they must be repainted as background: damage)
    int nprev;
};
static const struct fx_param probe_params[] = {
    {"size", FX_NUM, 12, 2, 64, NULL},        // square size, logical px
    {"life", FX_NUM, 0.5f, 0.1f, 3, NULL},    // seconds a square stays
    {"colors", FX_COLORS, 0, 0, 0, NULL},     // first color = the squares (default white)
};
static void *probe_create(const struct fx_input *in) { (void)in; return calloc(1, sizeof(struct probe)); }
static void probe_destroy(void *st) { free(st); }

static void probe_update(void *st, const struct fx_input *in, struct fx_result *r) {
    struct probe *p = st;
    if (in->moved) {
        p->dot[p->n % PROBE_N].x = in->x1;
        p->dot[p->n % PROBE_N].y = in->y1;
        p->dot[p->n % PROBE_N].t = in->t;
        p->n++;
    }
    float s = in->p[0] * in->scale;
    int live = 0;
    r->nrects = 0;
    for (int i = 0; i < p->nprev && r->nrects < FX_MAX_RECTS; i++, r->nrects++)
        memcpy(&r->rects[4 * r->nrects], &(int[4]){(int)p->prev[4 * i], (int)p->prev[4 * i + 1], (int)p->prev[4 * i + 2], (int)p->prev[4 * i + 3]}, sizeof(int[4]));
    p->nprev = 0;
    for (int i = 0; i < PROBE_N && i < p->n; i++) {
        if (in->t - p->dot[i].t > in->p[1]) continue;
        live++;
        float *q = &p->prev[4 * p->nprev++];
        q[0] = floorf(p->dot[i].x - s / 2); q[1] = floorf(p->dot[i].y - s / 2); q[2] = ceilf(s); q[3] = ceilf(s);
        if (r->nrects < FX_MAX_RECTS) {
            int *d = &r->rects[4 * r->nrects++];
            d[0] = (int)q[0]; d[1] = (int)q[1]; d[2] = (int)q[2]; d[3] = (int)q[3];
        } else r->full = true;
    }
    r->settled = live == 0 && in->still > 0.1;
    r->unchanged = live == 0 && r->nrects == 0;
    struct fx_pass pass;
    fx_pass_defaults(&pass);
    pass.reach = 200;
    pass.offset_hard = 48;
    fx_pass_describe(&pass);
}

static void probe_draw(void *st, const struct fx_input *in) {
    struct probe *p = st;
    float c[3] = {1, 1, 1};
    if (in->c[0].n > 0) memcpy(c, in->c[0].rgb[0], sizeof c);
    glEnable(GL_SCISSOR_TEST);
    for (int i = 0; i < PROBE_N && i < p->n; i++) {
        double age = in->t - p->dot[i].t;
        if (age > in->p[1]) continue;
        float a = 1.0f - (float)(age / in->p[1]);
        float s = in->p[0] * in->scale;
        glScissor((int)floorf(p->dot[i].x - s / 2), in->bh - (int)floorf(p->dot[i].y - s / 2) - (int)ceilf(s), (int)ceilf(s), (int)ceilf(s));
        glClearColor(c[0] * a, c[1] * a, c[2] * a, a);  // premultiplied
        glClear(GL_COLOR_BUFFER_BIT);
    }
    glDisable(GL_SCISSOR_TEST);
}

// Tests: everything within 60 logical px of the pointer shows what lies FX_DISTORT_MAX px to its right.
static void probe_distort(void *st, const struct fx_input *in) {
    (void)st;
    if (!in->has_pos) return;
    int r = (int)(60 * in->scale);
    glEnable(GL_SCISSOR_TEST);
    glScissor((int)in->x1 - r, in->bh - (int)in->y1 - r, 2 * r, 2 * r);
    const char *top = getenv("CF_PROBE_TOP");  // unset: under the windows; 1: everything; 2: and the cursor
    glClearColor(1, 128 / 255.0f, !top || !*top ? 0.0f : *top == '2' ? 1.0f : 0.5f, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
}

// Tests (CF_PROBE_GLITCH=1): the same square in hard mode, so the offset uses the hard range (set to 48 px in
// update): everything in it shows what lies 48 px to its right. Proves the glitch buffer, its packed byte and the
// per-mode ranges arrive.
static void probe_glitch(void *st, const struct fx_input *in) {
    (void)st;
    const char *g = getenv("CF_PROBE_GLITCH");
    if (!in->has_pos || !g || !*g) return;
    int r = (int)(60 * in->scale);
    glEnable(GL_SCISSOR_TEST);
    glScissor((int)in->x1 - r, in->bh - (int)in->y1 - r, 2 * r, 2 * r);
    glClearColor(128 / 255.0f, 128 / 255.0f, (FX_PASS_BYTE(1, FX_OP_NONE, 0, 0) + 0.5f) / 255.0f, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
}

static bool probe_extra_footprint(void *st, const struct fx_input *in, struct fx_footprint *front, struct fx_footprint *pass) {
    (void)st;
    (void)front;
    if (in->has_pos) {
        int r = (int)(60 * in->scale);
        fx_footprint_add(pass, (int)in->x1 - r, (int)in->y1 - r, 2 * r, 2 * r);
    }
    return true;
}

static const struct fx_effect fx_probe = {
    .name = "probe", .title = "Probe", .hidden = true, .tail_grace = 1.0f,
    .params = probe_params, .nparams = 3,
    .create = probe_create, .update = probe_update, .draw = probe_draw, .destroy = probe_destroy,
    .draw_distort = probe_distort, .draw_glitch = probe_glitch,
    .extra_footprint = probe_extra_footprint,
};

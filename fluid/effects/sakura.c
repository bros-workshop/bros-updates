// SPDX-License-Identifier: MIT
// Detached cherry petals coast behind the pointer, then fall clear.
#define PETALS_MAX 30
_Static_assert(PETALS_MAX * 2 <= FX_MAX_RECTS, "petals report old and new bounds");

struct petal_particle {
    float x, y, vx, vy, size, spin, phase, life, drag, fall;
    double born;
};
struct petals_state {
    struct petal_particle particles[PETALS_MAX];
    float positions[PETALS_MAX][4], appearance[PETALS_MAX][4];
    int n, visible, previous_count;
    int previous[PETALS_MAX][4];
    float carry, interval;
    bool was_moving;
    GLuint shader;
    GLint screen, position, shape, tip;
};

static const struct fx_param petals_params[] = {
    {"amount", FX_NUM, .64f, .15f, 1.f, NULL},
};

static const char petals_vs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "uniform vec4 uTip; uniform vec2 uScreen; uniform vec4 uPositions[30], uShape[30];\n"
    "out vec2 uv; out vec2 relative; flat out vec4 form;\n"
    "void main(){\n"
    " vec2 corner=vec2((gl_VertexID&1)==0?-1.:1.,gl_VertexID<2?-1.:1.);\n"
    " vec4 p=uPositions[gl_InstanceID]; form=uShape[gl_InstanceID]; uv=corner*1.35;\n"
    " vec2 q=vec2(uv.x*form.x,uv.y); float c=cos(p.w),s=sin(p.w);\n"
    " vec2 pos=p.xy+p.z*mat2(c,s,-s,c)*q;\n"
    " relative=pos-uTip.xy;\n"
    " gl_Position=vec4(pos/uScreen*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);\n"
    "}\n";
static const char petals_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 uv; in vec2 relative; uniform vec4 uTip; flat in vec4 form; out vec4 fragColor;\n"
    "void main(){\n"
    " float taper=mix(.31,.70,smoothstep(-.87,.27,uv.y));\n"
    " float edge=length(vec2(uv.x/taper,uv.y*.98))-.95;\n"
    " float notch=length((uv-vec2(.02,.97))*vec2(4.8,1.6))-.37;\n"
    " float d=max(edge,-notch); float aa=max(fwidth(d),.027);\n"
    " float a=(1.-smoothstep(-aa,aa,d))*form.y*smoothstep(uTip.z,uTip.w,length(relative));\n"
    " vec3 rose=mix(vec3(.87,.24,.51),vec3(1.,.82,.91),smoothstep(-.80,.77,uv.y));\n"
    " rose=mix(rose,vec3(1.,.93,.97),form.z*.47);\n"
    " float vein=exp(-25.*abs(uv.x+.12*(uv.y*uv.y-.42)))*smoothstep(-.74,-.14,uv.y)*(1.-smoothstep(.15,.65,uv.y));\n"
    " rose=mix(rose,vec3(1.,.94,.96),vein*.40);\n"
    " rose=mix(rose,vec3(1.,.90,.95), (1.-smoothstep(.01,.16,abs(d)))*.48);\n"
    " float shade=(1.-smoothstep(.00,.18,d))*form.y*.32*smoothstep(uTip.z,uTip.w,length(relative));\n"
    " fragColor=vec4(rose*a+vec3(.24,.07,.14)*shade*(1.-a),a+shade*(1.-a));\n"
    "}\n";

static void *petals_create(const struct fx_input *in) {
    (void)in;
    struct petals_state *st = calloc(1, sizeof(*st));
    if (!st) return NULL;
    st->shader = fx_program(petals_vs, petals_fs);
    if (!st->shader) {
        free(st);
        return NULL;
    }
    st->screen = glGetUniformLocation(st->shader, "uScreen");
    st->position = glGetUniformLocation(st->shader, "uPositions[0]");
    st->shape = glGetUniformLocation(st->shader, "uShape[0]");
    st->tip = glGetUniformLocation(st->shader, "uTip");
    st->interval = 1.f;
    return st;
}

static void petals_emit(struct petals_state *st, const struct fx_input *in, float at, bool light) {
    if (st->n >= PETALS_MAX)
        return;
    float scale = in->scale;
    float dx = in->x1 - in->x0, dy = in->y1 - in->y0;
    float travel = hypotf(dx, dy);
    float lateral = (frand() - .5f) * 64.f * scale;
    float wake = fminf(travel / fmaxf(.012f, (float)in->dt), 900.f * scale) * .16f;
    float size = (6.4f + frand() * 6.5f + (frand() < .15f ? 2.1f : 0.f)) * scale;
    st->particles[st->n++] = (struct petal_particle){
        .x = in->x0 + at * dx + (frand() - .5f) * 10.f * scale,
        .y = in->y0 + at * dy + (3.f + frand() * 8.f) * scale,
        .vx = lateral + dx / travel * wake, .vy = (13.f + frand() * 17.f) * scale + dy / travel * wake,
        .size = size, .spin = (frand() < .5 ? -1.f : 1.f) * (1.3f + frand() * 3.7f),
        .phase = frand() * 6.2831853f, .drag = .7f + frand() * .6f, .fall = (98.f + frand() * 65.f) * scale,
        .life = light ? .72f + frand() * .40f : 1.15f + frand() * .54f, .born = in->t,
    };
}

static void petals_update(void *state, const struct fx_input *in, struct fx_result *out) {
    struct petals_state *st = state;
    bool light = in->chill || in->covered;
    float travel = hypotf(in->x1 - in->x0, in->y1 - in->y0);
    bool shedding = in->moved && in->has_pos && travel > .05f && (!in->cursor || in->cursor->visible);
    if (shedding) {
        float speed = travel / fmaxf(.012f, (float)in->dt) / in->scale;
        bool flick = !light && speed > 850.f;
        float distance = (light ? 34.f : flick ? 11.f : 17.f) * in->scale / in->p[0];
        if (!st->was_moving) {
            petals_emit(st, in, .9f, light);
            st->carry = 0;
        }
        float progress = 0;
        for (int i = 0; i < (light ? 2 : flick ? 6 : 4); ++i) {
            float needed = fmaxf(0.f, distance * st->interval - st->carry);
            if (needed + progress > travel)
                break;
            progress += needed;
            st->carry = 0;
            float at = progress / travel;
            petals_emit(st, in, at, light);
            if (!light && frand() < (flick ? .54f : .28f))
                petals_emit(st, in, at, light);
            st->interval = .58f + .84f * frand();
        }
        st->carry = fminf(distance * st->interval, st->carry + travel - progress);
    }
    st->was_moving = shedding;

    out->fps = light ? 20 : 36;
    out->nrects = st->previous_count;
    memcpy(out->rects, st->previous, sizeof(st->previous[0]) * st->previous_count);
    st->previous_count = st->visible = 0;
    int live = 0;
    for (int i = 0; i < st->n; ++i) {
        struct petal_particle p = st->particles[i];
        float t = (float)(in->t - p.born);
        if (t >= p.life)
            continue;
        st->particles[live++] = p;
        float coast = -expm1f(-t * 3.6f * p.drag) / (3.6f * p.drag);
        float x = p.x + p.vx * coast + (sinf(p.phase + (4.4f + p.drag) * t) - sinf(p.phase)) * 17.f * in->scale * fminf(t * 2.8f, 1.f);
        float y = p.y + p.vy * coast + p.fall * (t - coast);
        float a = fminf(1.f,t * 23.f) * fminf(1.f,(p.life-t) / (.22f * p.life)) * .97f;
        float angle = sinf(p.phase + p.spin * t) * 1.39f;
        float flip = .31f + .69f * fabsf(cosf(p.phase + p.spin * t));
        int r = (int)ceilf(p.size * 1.95f);
        int rect[] = {(int)floorf(x)-r, (int)floorf(y)-r, r*2+2, r*2+2};
        if (rect[0]+rect[2] <= 0 || rect[1]+rect[3] <= 0 || rect[0] >= in->bw || rect[1] >= in->bh)
            continue;
        int j = st->visible++;
        memcpy(st->positions[j], (float[]){x,y,p.size,angle}, sizeof(st->positions[j]));
        memcpy(st->appearance[j], (float[]){flip,a,flip,0}, sizeof(st->appearance[j]));
        memcpy(st->previous[st->previous_count++], rect, sizeof rect);
        memcpy(&out->rects[4 * out->nrects++], rect, sizeof rect);
    }
    st->n = live;
    out->settled = !live && !out->nrects && in->still > .09;
    out->unchanged = !live && !out->nrects;
}

static void petals_draw(void *state, const struct fx_input *in) {
    struct petals_state *st = state;
    if (!st->visible)
        return;
    glUseProgram(st->shader);
    glUniform2f(st->screen, in->bw, in->bh);
    glUniform4f(st->tip, in->x1, in->y1, 10.f * in->scale, 16.f * in->scale);
    glUniform4fv(st->position, st->visible, &st->positions[0][0]);
    glUniform4fv(st->shape, st->visible, &st->appearance[0][0]);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glBindVertexArray(quad_vao);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, st->visible);
    glDisable(GL_BLEND);
}

static void petals_destroy(void *state) {
    struct petals_state *st = state;
    glDeleteProgram(st->shader);
    free(st);
}

static const struct fx_effect fx_sakura = {
    .name = "sakura", .title = "Sakura", .params = petals_params, .nparams = 1,
    .create = petals_create, .update = petals_update, .draw = petals_draw, .destroy = petals_destroy,
};

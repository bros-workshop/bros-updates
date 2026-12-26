// SPDX-License-Identifier: MIT
// Golden fairy dust: powder shaken off a wing. Fine grains catch the light as they turn, hang where the air holds them,
// drift on a breath and settle, on the top of a window too. Moving back through the cloud stirs it. Stopping short lets
// the powder fly on. A click is a soft puff, and now and then the puff takes the shape of a moth before it falls.
//
// Everything is in logical pixels until it is handed to the shader.
#define DUST_MAX 4000
#define DUST_MOTH 620   // grains that make the moth
#define DUST_EDGES 32   // changed boxes a frame, old and new together at most FX_MAX_RECTS
_Static_assert(DUST_EDGES * 2 <= FX_MAX_RECTS, "dust reports old and new bounds");

struct dust_grain {
    float x, y, vx, vy;
    float size, tint, phase, spin, sink, drag, age, life;
    float haze;         // radius of the soft light it carries, 0 for most
    float wx, wy;       // its place in the moth
    bool wing, landed, light;
};
struct dust_vertex { float x, y, size, squash, angle, lit, alpha, tint, haze; };
struct dust_state {
    struct dust_grain grain[DUST_MAX];
    struct dust_vertex vertex[2 * DUST_MAX];
    int n, visible;
    int previous[DUST_EDGES][4], nprevious;
    float carry, clump;                   // of the path still owed a grain, and where in the thick and thin of it
    float px, py, speed;                  // pointer velocity a moment ago, and how fast
    double moved, click, last_moth, rushing;
    float phase[6];                       // of the slow air, different every time
    double gust; float gx, gy;            // the next breath
    double moth; float mx, my, tilt, mdx; // where the moth in the dust is
    bool telling;
    GLuint shader, vao, vbo;
    GLint screen, glow, colors;
};

enum { DUST_AMOUNT, DUST_HANG, DUST_GLOW, DUST_BREEZE, DUST_CLICK, DUST_PALETTE, DUST_COLORS };
enum { DUST_SURPRISE, DUST_PUFF, DUST_ALWAYS, DUST_QUIET };
static const struct fx_param dust_params[] = {
    {"amount", FX_NUM, .6f, .1f, 1.f, NULL},
    {"hang", FX_NUM, 3.2f, 1.f, 6.f, NULL},
    {"glow", FX_NUM, .6f, 0.f, 1.f, NULL},
    {"breeze", FX_NUM, .5f, 0.f, 1.f, NULL},
    {"click", FX_CHOICE, 0, 0, 0, "surprise|puff|moth|off"},
    {"palette", FX_CHOICE, 0, 0, 0, "gold|rose|copper|deck"},
    {"colors", FX_COLORS, 0, 0, 0, NULL},  // in its shadow, turned to you, catching the light
};

static const char dust_vs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "layout(location=0) in vec2 aPlace; layout(location=1) in vec4 aShape; layout(location=2) in vec3 aLook;\n"
    "uniform vec2 uScreen;\n"
    "flat out vec4 shape; flat out vec3 look; flat out float reach;\n"
    "void main(){\n"
    " shape=aShape; look=aLook;\n"
    " reach=look.z>0.?look.z:shape.x*(1.+2.6*shape.w)+1.5;\n"
    " gl_PointSize=2.*reach;\n"
    " gl_Position=vec4(aPlace/uScreen*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);\n"
    "}\n";
static const char dust_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "flat in vec4 shape; flat in vec3 look; flat in float reach; uniform vec3 uColors[3]; uniform float uGlow; out vec4 fragColor;\n"
    "void main(){\n"
    " vec2 p=(gl_PointCoord*2.-1.)*reach;\n"
    " if(look.z>0.){\n"
    // Thick powder glows. Eight bits are too few for something this faint, so the steps are broken up.
    "  float d=max(0.,1.-dot(p,p)/(reach*reach)); float k=d*d*look.x*uGlow;\n"
    "  vec4 light=vec4(mix(uColors[0],uColors[1],.40)*vec3(1.27,1.05,.72)*k,k*.16);\n"
    "  float grit=fract(52.9829189*fract(dot(gl_FragCoord.xy+look.z*vec2(7.1,3.3),vec2(.06711056,.00583715))));\n"
    "  fragColor=floor(light*255.+grit)/255.; return;\n"
    " }\n"
    " float c=cos(shape.z),s=sin(shape.z); vec2 q=vec2(c*p.x+s*p.y,(c*p.y-s*p.x)/shape.y);\n"
    // A grain thinner than a pixel is a pixel with less in it.
    " float body=clamp((shape.x-length(q))*shape.y+.5,0.,1.);\n"
    " float lit=shape.w; vec3 gold=mix(uColors[0],uColors[1],min(1.,.18+.5*look.y+smoothstep(0.,.45,lit)*.7));\n"
    " gold=mix(gold,uColors[2],smoothstep(.35,1.,lit));\n"
    " gold*=1.12-.42*smoothstep(-.6,1.,dot(p,vec2(.45,.9))/shape.x);\n"  // lit from above
    " float bloom=exp(-dot(p,p)/(shape.x*shape.x*2.6+.8))*lit*.55*(.4+uGlow);\n"
    " vec3 add=mix(uColors[1],uColors[2],.35)*bloom;\n"
    " fragColor=vec4(gold*body+add*(1.-body*.5),max(body,bloom*.35))*look.x;\n"
    "}\n";

// Half a moth in the dust, body to wing tip, in logical pixels: outline of the front wing, of the back wing, its eye,
// a feeler and half the body. The other half is its mirror.
static const float dust_front[][2] = {{4,-7},{17,-25},{36,-39},{55,-44},{66,-40},{61,-28},{57,-24},{55,-14},{49,-11},{45,-3},{36,-2},{20,1},{5,2}};
static const float dust_back[][2] = {{5,3},{24,4},{41,5},{49,13},{45,22},{46,29},{37,32},{33,40},{25,35},{16,28},{8,15}};
static const float dust_feeler[][2] = {{2,-12},{6,-21},{13,-28},{21,-31}};

static float dust_bell(void) { return (frand() + frand() + frand()) * 2.f / 3.f - 1.f; }  // -1 to 1, mostly near 0
static float dust_stray(void) { return dust_bell() * (.45f + 2.f * frand() * frand()); }    // and a few far out

#define DUST_AIR 320  // the air, every 8 logical pixels across or down
static int dust_step(float at) { return at <= 0 ? 0 : at >= (DUST_AIR - 1) * 8 ? DUST_AIR - 1 : (int)(at / 8); }

static void dust_along(const float (*line)[2], int n, float at, float *x, float *y) {
    float total = 0;
    for (int i = 1; i < n; i++) total += hypotf(line[i][0] - line[i - 1][0], line[i][1] - line[i - 1][1]);
    at *= total;
    for (int i = 1; i < n; i++) {
        const float dx = line[i][0] - line[i - 1][0], dy = line[i][1] - line[i - 1][1], d = hypotf(dx, dy);
        if (at <= d || i == n - 1) {
            *x = line[i - 1][0] + dx * at / d, *y = line[i - 1][1] + dy * at / d;
            return;
        }
        at -= d;
    }
}

static void dust_place(struct dust_grain *g, int i) {
    const float u = frand();
    #define DUST_LINE(line) dust_along(line, (int)(sizeof line / sizeof line[0]), u, &g->wx, &g->wy)
    if (i % 20 < 8) DUST_LINE(dust_front);
    else if (i % 20 < 13) DUST_LINE(dust_back);
    else if (i % 20 < 15) g->wx = 43 + 5.5f * cosf(6.2832f * u), g->wy = -27 + 5.5f * sinf(6.2832f * u);
    else if (i % 20 < 17) DUST_LINE(dust_feeler);
    else if (i % 20 < 18) g->wx = 2.4f * frand(), g->wy = -11 + 31 * u;
    else {  // the veins, thin
        const int k = 2 + (int)(frand() * 8);
        g->wx = 5 + (dust_front[k][0] - 5) * u, g->wy = -4 + (dust_front[k][1] + 4) * u;
    }
    #undef DUST_LINE
    g->wx += dust_bell() * .9f, g->wy += dust_bell() * .9f;
    if (i & 1) g->wx = -g->wx;
    g->wing = true;
}

static void *dust_create(const struct fx_input *in) {
    struct dust_state *st = calloc(1, sizeof(*st));
    if (!st) return NULL;
    st->shader = fx_program(dust_vs, dust_fs);
    st->screen = glGetUniformLocation(st->shader, "uScreen");
    st->glow = glGetUniformLocation(st->shader, "uGlow");
    st->colors = glGetUniformLocation(st->shader, "uColors[0]");
    glGenVertexArrays(1, &st->vao);
    glGenBuffers(1, &st->vbo);
    glBindVertexArray(st->vao);
    glBindBuffer(GL_ARRAY_BUFFER, st->vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof st->vertex, NULL, GL_STREAM_DRAW);
    const int parts[][2] = {{2, 0}, {4, 2}, {3, 6}};
    for (int i = 0; i < 3; i++) {
        glEnableVertexAttribArray((GLuint)i);
        glVertexAttribPointer((GLuint)i, parts[i][0], GL_FLOAT, GL_FALSE, sizeof(struct dust_vertex), (void *)(parts[i][1] * sizeof(float)));
    }
    glBindVertexArray(quad_vao);
    for (int i = 0; i < 6; i++) st->phase[i] = frand() * 6.2832f;
    st->click = in->t, st->moved = st->last_moth = st->rushing = st->moth = -1e9;
    st->gust = in->t + 1.2 + frand() * 2;
    return st;
}

static void dust_destroy(void *state) {
    struct dust_state *st = state;
    glDeleteVertexArrays(1, &st->vao);
    glDeleteBuffers(1, &st->vbo);
    free(st);
}

static struct dust_grain *dust_shed(struct dust_state *st, const struct fx_input *in, float x, float y, float vx, float vy) {
    if (st->n >= DUST_MAX) return NULL;
    const bool flake = frand() < .035f;
    const float r = frand();
    // Some fall early and a few hang on long after the rest.
    const float stay = .55f + .75f * frand() + (frand() < .12f ? .7f : 0.f);
    struct dust_grain *g = &st->grain[st->n++];
    *g = (struct dust_grain){
        .x = x, .y = y, .vx = vx, .vy = vy, .size = flake ? 1.05f + .55f * r : .50f + .68f * r * r * r, .tint = frand(),
        .phase = frand() * 6.2832f, .spin = (frand() < .5f ? -1.f : 1.f) * (flake ? .9f + 1.6f * frand() : 1.3f + 3.2f * frand()),
        .sink = flake ? 20.f + 18.f * frand() : 6.f + 17.f * frand(), .drag = flake ? 2.1f + frand() : 2.9f + 1.8f * frand(),
        .life = in->p[DUST_HANG] * stay * (in->chill ? .6f : 1.f), .light = flake,
        .haze = !in->chill && frand() < .034f ? 24.f + 30.f * frand() : 0.f,
    };
    return g;
}

static void dust_update(void *state, const struct fx_input *in, struct fx_result *out) {
    struct dust_state *st = state;
    const float S = in->scale, dt = fminf((float)in->dt, .05f), amount = in->p[DUST_AMOUNT];
    const float x0 = in->x0 / S, y0 = in->y0 / S, x1 = in->x1 / S, y1 = in->y1 / S;
    const float travel = hypotf(x1 - x0, y1 - y0);
    const bool shown = in->has_pos && (!in->cursor || in->cursor->visible), light = in->chill || in->covered;
    const bool shedding = in->moved && shown && travel > .05f;
    const float vx = shedding ? (x1 - x0) / fmaxf(.008f, (float)in->dt) : 0, vy = shedding ? (y1 - y0) / fmaxf(.008f, (float)in->dt) : 0;
    const float speed = hypotf(vx, vy), fast = fminf(1.f, 1500.f / fmaxf(1.f, speed));

    if (shedding) {
        // Thick and thin along the way, never an even line. Quick strokes shake off less for each pixel.
        const float each = 1.f / (amount * (light ? .8f : 6.4f) * (.40f + .60f * fast));
        float left = travel + st->carry;
        if (in->t - st->moved > 1.6 && !light)  // what gathered while the pointer rested
            for (int i = 0; i < 110 * amount; i++) dust_shed(st, in, x1 + dust_bell() * 7, y1 + 9 + dust_bell() * 8, vx * .03f + dust_bell() * 26, dust_bell() * 20);
        for (int i = 0; i < 420 && left >= each; i++) {
            left -= each;
            st->clump += each;
            const float u = 1.f - fminf(1.f, left / travel);
            const float thick = .55f + .30f * sinf(st->clump * .071f + st->phase[0]) + .25f * sinf(st->clump * .029f + st->phase[1]);
            if (frand() > thick || frand() < st->n / (float)DUST_MAX) continue;
            const float take = (.03f + .17f * frand() * frand()) * fast;
            dust_shed(st, in, x0 + (x1 - x0) * u + 3 + dust_stray() * 16, y0 + (y1 - y0) * u + 8 + dust_stray() * 17,
                      vx * take + dust_stray() * 78, vy * take + dust_stray() * 72);
        }
        st->carry = fminf(left, each);
        st->moved = in->t;
    }
    // Stop short after a quick stroke and the powder flies on.
    if (speed > 1150) st->rushing = in->t;
    if (!light && in->t - st->rushing < .16 && speed < .35f * st->speed && st->speed > 900) {
        const float push = fminf(st->speed, 2600.f) / st->speed, heading = atan2f(st->py, st->px);
        for (int i = 0; i < 620 * amount; i++) {
            const float far = frand(), turn = heading + dust_stray() * (.95f - .5f * far), go = st->speed * push * (.02f + .46f * far * far);
            struct dust_grain *g = dust_shed(st, in, x1 + 3 + dust_stray() * 9, y1 + 7 + dust_stray() * 9, cosf(turn) * go + dust_stray() * 30, sinf(turn) * go + dust_stray() * 30);
            if (g) g->drag *= .75f + .3f * frand();
        }
        st->rushing = -1e9, st->speed = 0;
    }
    st->speed *= expf(-5 * dt);
    if (speed > st->speed) st->px = vx, st->py = vy, st->speed = speed;

    // A tap on the wing.
    const int answer = (int)in->p[DUST_CLICK];
    float tap = 0;
    if (in->last_click > st->click && in->last_click <= in->t) {
        const bool now = in->t - in->last_click < .2;
        st->click = in->last_click;
        if (now && shown && answer != DUST_QUIET) {
            const bool moth = !light && !in->over_window && in->t - st->moth > 3 &&
                              (answer == DUST_ALWAYS || (answer == DUST_SURPRISE && in->t - st->last_moth > 45 && frand() < .14f));
            tap = 1;
            const int first = st->n, many = moth ? DUST_MOTH : (int)((light || in->over_window ? 110 : 760) * amount);
            for (int i = 0; i < many; i++) {
                const float a = frand() * 6.2832f, far = frand(), go = moth ? 40 + 150 * far : 14 + 230 * far * far;
                struct dust_grain *g = dust_shed(st, in, x1 + 2 + dust_bell() * 4, y1 + 4 + dust_bell() * 4, cosf(a) * go + dust_stray() * 24, sinf(a) * go * .85f - 38 + dust_stray() * 24);
                if (g && moth) {
                    dust_place(g, i);
                    g->size = fminf(g->size, 1.1f), g->haze = i % 29 ? 0.f : 30.f, g->life += 2.2f;
                } else if (g)
                    g->drag *= 1.35f;
            }
            if (moth && st->n - first > DUST_MOTH / 2) {
                st->moth = st->last_moth = in->t;
                st->mx = x1, st->my = y1 - 58, st->tilt = dust_bell() * .5f, st->mdx = (frand() < .5f ? -1 : 1) * (8 + 14 * frand());
            }
        }
    }

    // A breath through what hangs in the air, every few seconds and never the same.
    if (in->t > st->gust + 1.6) {
        st->gust = in->t + 1 + 3.2 * frand();
        const float a = frand() * 6.2832f;
        st->gx = cosf(a) * 62, st->gy = sinf(a) * 20 - 16;
    }
    const float breeze = in->p[DUST_BREEZE] * 2, blow = breeze * expf(-powf((float)(in->t - st->gust - .8) / .42f, 2.f));
    const float T = (float)fmod(in->t, 3600), wakes = shedding ? fminf(speed, 1300.f) / fmaxf(1.f, speed) : 0;

    // Air turns in slow loops: each part moves across the way it changes, so the powder never bunches up.
    float across[DUST_AIR], up[DUST_AIR];
    if (st->n)
        for (int i = 0; i < DUST_AIR; i++) {
            const float at = i * 8.f;
            across[i] = (15 * sinf(at * .021f + T * .43f + st->phase[0]) + 9 * sinf(at * .047f - T * .71f + st->phase[1])) * breeze + st->gx * blow;
            up[i] = (11 * sinf(at * .018f - T * .37f + st->phase[2]) + 7 * sinf(at * .041f + T * .83f + st->phase[3])) * breeze + st->gy * blow;
        }

    // The moth: together in half a second, two beats while it rises, then it is powder again.
    const float m = (float)(in->t - st->moth), rise = 24 * fmaxf(0.f, m - .4f), beat = m < .55f ? 1.f : .28f + .72f * fabsf(cosf((m - .55f) * 5.4f));
    const bool flying = m < 1.95f;
    const float ct = cosf(st->tilt), stt = sinf(st->tilt), wide = beat * 1.12f;
    const bool falls = m >= 1.95f && m - dt < 1.95f;

    int live = 0;
    bool lively = shedding || tap > 0 || flying || in->t - st->moved < .7 || in->t - st->click < .8;
    float box[DUST_EDGES][4];
    int nbox = 0, cells[DUST_EDGES];
    memset(cells, -1, sizeof cells);
    struct dust_vertex *haze = st->vertex, *grains = st->vertex + DUST_MAX;
    int nhaze = 0, ngrain = 0;
    struct fx_light lights[FX_LIGHTS_MAX];
    int nlights = 0, nsoft = 0;
    for (int i = 0; i < st->n; i++) {
        struct dust_grain g = st->grain[i];
        g.age += dt;
        if (g.age >= g.life) continue;
        if (flying && g.wing) {
            const float wx = g.wx * wide, wy = g.wy * 1.12f + fabsf(g.wx) * (1 - beat) * -.45f;
            const float tx = st->mx + st->mdx * m + ct * wx - stt * wy, ty = st->my - rise + stt * wx + ct * wy;
            const float k = 1 - expf(-dt * (3.f + 16.f * fminf(1.f, m * 2.2f)));
            g.vx = (tx - g.x) * k / fmaxf(dt, .001f), g.vy = (ty - g.y) * k / fmaxf(dt, .001f);
            g.x += (tx - g.x) * k, g.y += (ty - g.y) * k;
        } else if (!g.landed) {
            if (falls && g.wing) g.vx = g.vx * .2f + g.wx * .9f + dust_bell() * 16, g.vy = 10 + dust_bell() * 16;
            const float hang = fminf(1.f, fmaxf(0.f, (g.age - .35f) / 1.5f));
            const float ax = across[dust_step(g.y)], ay = up[dust_step(g.x)] + g.sink * (.25f + .75f * hang);
            const float k = 1 - expf(-g.drag * dt);
            g.vx += (ax - g.vx) * k, g.vy += (ay - g.vy) * k;
            if (g.age > .12f && (shedding || tap > 0)) {
                const float u = travel > 0 ? fminf(1.f, fmaxf(0.f, ((g.x - x0) * (x1 - x0) + (g.y - y0) * (y1 - y0)) / (travel * travel))) : 1;
                const float ox = g.x - x0 - (x1 - x0) * u, oy = g.y - y0 - (y1 - y0) * u, d = hypotf(ox, oy);
                if (shedding && d < 64) {  // the pointer goes through it: along with the stroke, and curling away behind it
                    const float w = (1 - d / 64) * (1 - d / 64) * wakes * fminf(1.f, dt * 26), side = ox * vy - oy * vx > 0 ? 1.f : -1.f;
                    g.vx += (vx * .20f + vy * .13f * side) * w, g.vy += (vy * .20f - vx * .13f * side) * w;
                }
                if (tap > 0 && d < 150) {
                    const float w = 170 * (1 - d / 150) / fmaxf(6.f, d);
                    g.vx += ox * w, g.vy += oy * w;
                }
            }
            const float was = g.y;
            g.x += g.vx * dt, g.y += g.vy * dt;
            // Powder that comes down on a window stays on its edge a while. The bottom of the screen is an edge too.
            float edge = in->bh / S;
            bool on = was < edge && g.y >= edge - 1;
            for (int w = 0; w < in->nwindows && !on; w++) {
                const float *q = in->windows[w];
                edge = q[1] / S;
                on = was < edge && g.y >= edge - 1 && g.x > q[0] / S + 8 && g.x < (q[0] + q[2]) / S - 8 && g.tint < .8f;
            }
            if (on) {
                g.landed = true, g.y = edge - .6f * g.size - .5f, g.haze = 0;
                g.life = fmaxf(g.life, g.age + .8f + 1.6f * frand()), g.spin *= .45f;
            }
        } else if (shedding && fabsf(g.x - x1) < 46 && fabsf(g.y - y1) < 34 && speed > 260)
            g.landed = false, g.vx = vx * .12f + dust_bell() * 40, g.vy = -30 - 50 * frand();  // swept off again
        g.phase += g.spin * dt;
        st->grain[live++] = g;

        const float out_ = g.life - g.age, fade = fminf(1.f, g.age * 9) * fminf(1.f, out_ / (.38f * g.life));
        const float away = hypotf(g.x - x1 - 1, g.y - y1 - 2);
        const float clear = shown ? .12f + .88f * fminf(1.f, fmaxf(0.f, (away - 5) / 9)) : 1;  // the tip stays easy to see
        const float turned = fabsf(cosf(g.phase)), glint = turned * turned * turned * turned;
        const float lit = fminf(1.f, glint * glint * (.75f + .5f * g.tint) + (flying && g.wing ? .30f : 0.f)) * (.35f + .65f * fade);
        const float x = g.x * S, y = g.y * S;
        if (g.haze > 0) {
            const float r = g.haze * S * (.6f + .4f * fminf(1.f, g.age * 1.6f)), swell = fminf(1.f, g.age * 3.5f) * fminf(1.f, out_ / (.55f * g.life));
            if (x + r > 0 && y + r > 0 && x - r < in->bw && y - r < in->bh)
                haze[nhaze++] = (struct dust_vertex){.x = x, .y = y, .alpha = .15f * swell * swell, .haze = r};
            if (nsoft < FX_LIGHTS_MAX / 2 && nlights < FX_LIGHTS_MAX)
                nsoft++, lights[nlights++] = (struct fx_light){x, y, swell * swell * (.4f + in->p[DUST_GLOW]), r};
        }
        const float size = g.size * S * (.7f + .3f * fade), reach = fmaxf(size * (1 + 2.6f * lit) + 1.5f, g.haze * S) + 1;
        if (x + reach <= 0 || y + reach <= 0 || x - reach >= in->bw || y - reach >= in->bh) continue;
        grains[ngrain++] = (struct dust_vertex){.x = x, .y = y, .size = size, .squash = .38f + .62f * turned, .angle = g.phase * .37f + g.tint * 6,
                                                .lit = lit, .alpha = (.68f + .32f * turned) * fade * clear, .tint = g.tint};
        if (g.light && nlights < FX_LIGHTS_MAX) lights[nlights++] = (struct fx_light){x, y, fade * (.3f + .7f * lit), 0};
        const int cx = (int)(fminf(fmaxf(x, 0.f), in->bw - 1.f) * 8 / in->bw), cy = (int)(fminf(fmaxf(y, 0.f), in->bh - 1.f) * 4 / in->bh);
        int *cell = &cells[cy * 8 + cx];
        if (*cell < 0) *cell = nbox++, memcpy(box[*cell], (float[]){x - reach, y - reach, x + reach, y + reach}, sizeof box[0]);
        float *b = box[*cell];
        b[0] = fminf(b[0], x - reach), b[1] = fminf(b[1], y - reach), b[2] = fmaxf(b[2], x + reach), b[3] = fmaxf(b[3], y + reach);
    }
    st->n = live;
    // Soft light first, powder over it, one after the other in the buffer.
    memmove(haze + nhaze, grains, sizeof *grains * (size_t)ngrain);
    st->visible = nhaze + ngrain;

    out->fps = light ? 20 : lively ? 0 : 30;
    out->nrects = st->nprevious;
    memcpy(out->rects, st->previous, sizeof st->previous[0] * (size_t)st->nprevious);
    st->nprevious = nbox;
    for (int i = 0; i < nbox; i++) {
        const int x = (int)floorf(box[i][0]), y = (int)floorf(box[i][1]);
        const int rect[] = {x, y, (int)ceilf(box[i][2]) - x, (int)ceilf(box[i][3]) - y};
        memcpy(st->previous[i], rect, sizeof rect);
        memcpy(&out->rects[4 * out->nrects++], rect, sizeof rect);
    }
    if (nlights || st->telling) fx_lights(in, lights, nlights);
    st->telling = nlights > 0;
    out->unchanged = !st->visible && !out->nrects;
    out->settled = !live && !out->nrects && in->still > .25;
}

static void dust_draw(void *state, const struct fx_input *in) {
    struct dust_state *st = state;
    if (!st->visible) return;
    static const float gold[] = {.62f, .37f, .10f, 1.f, .72f, .28f, 1.f, .95f, .78f};
    glUseProgram(st->shader);
    glUniform2f(st->screen, in->bw, in->bh);
    glUniform1f(st->glow, in->p[DUST_GLOW]);
    glUniform3fv(st->colors, 3, in->c[0].n >= 3 ? &in->c[0].rgb[0][0] : gold);
    glBindVertexArray(st->vao);
    glBindBuffer(GL_ARRAY_BUFFER, st->vbo);
    glBufferSubData(GL_ARRAY_BUFFER, 0, (GLsizeiptr)(sizeof st->vertex[0] * (size_t)st->visible), st->vertex);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glDrawArrays(GL_POINTS, 0, st->visible);
    glDisable(GL_BLEND);
    glBindVertexArray(quad_vao);
}

static const struct fx_effect fx_fairydust = {
    .name = "fairydust", .title = "Fairy dust", .params = dust_params, .nparams = sizeof dust_params / sizeof dust_params[0],
    .create = dust_create, .update = dust_update, .draw = dust_draw, .destroy = dust_destroy,
};

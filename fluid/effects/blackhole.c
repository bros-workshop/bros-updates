// SPDX-License-Identifier: MIT
// A small black hole on a leash. It follows the pointer a little behind, and everything on the screen bends around it as
// light bends around a mass: straight lines bow, what lies right behind it smears into a ring at its edge, and the picture
// springs back when it has gone by. Three parts:
//
//   the lens   (draw_distort) bends the finished screen: wallpaper, windows and bar.
//   the hole   (draw_front) the black disc, its ring of light, and the bead that always faces the wallpaper's own sun. It is
//              drawn after the lens, so it stays round, and never over the pointer's tip.
//   the crown  (draw) on the empty desktop: the field lines of two charges, itself and the sun in the wallpaper. They are the
//              level lines of a stream function, so one shader draws them all without following a single one.
//
// Over a window it is small and stands off the tip, the picture under the tip stays exactly where it is, and it goes away
// while you type or rest.
enum { BH_GRAVITY, BH_SIZE, BH_WINDOWS };
#define BH_SPARKS 7
#define BH_RANGE 64.0f   // logical px: the farthest the lens moves anything

static const struct fx_param blackhole_params[] = {
    {"gravity", FX_NUM, .5f, 0, 1, NULL},
    {"size", FX_NUM, 1, .6f, 1.8f, NULL},
    {"windows", FX_CHOICE, 0, 0, 0, "on|off"},
    {"colors", FX_COLORS, 0, 0, 0, NULL},
};

struct bh_spring { float x, v; };
struct bh_spark { float turn, from, life, size; double born; bool swallowed; };

struct blackhole_state {
    struct bh_spring x, y;     // logical px
    struct bh_spring here;     // 0 gone, 1 there. It snaps open and overshoots
    struct bh_spring mass;     // how hard it bends now, of its own strength
    struct bh_spring bead;     // where the bead is, radians
    float over;                // 1: over a window or the bar, 0: over the bare picture
    float wind[2];             // its own speed, smoothed: the crown trails behind
    float pull_x, pull_y;      // the way it goes, and how much it stretches what it passes
    float stretch, flow, live, flash, near, spin, seed, phase;
    float sun[3];              // the picture's own sun, logical px; radius 0: none
    double sun_at, click, ripple, spark_due, moved_at;
    bool started, inside, said;
    int sparks_left;
    struct bh_spark spark[BH_SPARKS];
    float bar[4];              // what panels keep at each edge, logical px: left, top, right, bottom
    float rd, k, field;        // this frame: radius, squared ring radius, how far it reaches. Logical px
    int back[4], was[4];       // what draw() covers, buffer px
    GLuint crown, hole, lens, spark_prog, cursor;
    unsigned cursor_serial;
    bool cursor_known;
};

static const char bh_vs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "uniform vec2 uScreen; uniform vec4 uBox; out vec2 at;\n"
    "void main(){ vec2 c=vec2(float(gl_VertexID&1),float(gl_VertexID>>1)); at=mix(uBox.xy,uBox.zw,c);\n"
    " gl_Position=vec4(at/uScreen*vec2(2.,-2.)+vec2(-1.,1.),0.,1.); }\n";

// The crown. Everything in heights of the screen, as the Deck's own engraving is (longboard/tools/walltotality.py).
// Drawn twice: far out it lies on the picture, behind the windows, and the lens bends it with the rest. Close in, where the
// lens would smear its lines into a haze, the hole itself draws it, already bent. e: from the hole, on the picture; dir: the
// way it goes; seen: how far out it is on the screen; grow: how much the lens widens it.
#define BH_CROWN \
    "uniform vec2 uC,uWind; uniform vec3 uSun,uGold,uHot; uniform float uH,uR,uK,uPull,uNear,uFlow,uLive,uSeed;\n" \
    "const float N=112.,TAU=6.2831853;\n" \
    "vec3 crown(vec2 at,vec2 e,vec2 dir,float seen,float grow){\n" \
    " float d=length(e)+1e-5,q=uR/uH/seen,psi=atan(dir.y,dir.x),phi=log(seen),g=9.,side=0.; vec2 v=e/(d*d);\n" \
    " if(uSun.z>0.){\n" \
    "  vec2 G=(at-uSun.xy)/uH,A=normalize(uC-uSun.xy); g=length(G)+1e-5;\n" \
    "  psi-=uPull*atan(A.x*G.y-A.y*G.x,dot(A,G)); phi-=uPull*log(g); v-=uPull*G/(g*g); side=smoothstep(-.35,.45,dot(A,G)/g);\n" \
    " }\n" \
    " float ramp=min(1.,d/.09); psi+=ramp*(uWind.x*e.y-uWind.y*e.x); v+=ramp*uWind;\n" \
    " float n=N*psi/TAU,line=floor(n+.5),k=mod(line,N),gap=grow*TAU*uH/(N*length(v)),off=abs(n-line)*gap,from=k/N*TAU;\n" \
    " float lum=(.62+.38*sin(k*7.1+uSeed)*cos(k*2.7+uSeed*1.7))*(.86+.22*sin(from*3.+uSeed)+.16*sin(from*5.-uSeed*2.));\n" \
    " float b=1.75*lum*pow(q,1.12),L0=1.-smoothstep(.17,.335,d);\n" \
    " if(uSun.z>0.){ float r=uSun.z/uH; b+=.62*uNear*(.35+.65*lum)*pow(max(0.,1.-d/.72),.3)*exp(-pow((g-r)/.26,2.))*side; float by=max(L0,uNear*(1.-smoothstep(.10,.25,g-r))*side); L0=by*smoothstep(r,r*1.012,g); }\n" \
    /* light runs down the lines and into it */ \
    " float run=.5+.5*cos(phi*4.+k*2.399+uFlow); b*=1.+uLive*(.8*run*run*run-.22);\n" \
    " float px=uH/1080.,w=clamp(.62+2.1*b,.62,2.6)*px,L=pow(clamp(b,0.,1.5),1.1)*.72;\n" \
    " float ink=mix(min(1.,w/gap),clamp(w*.5+.5-off,0.,1.),smoothstep(1.2,2.4,gap));\n" \
    /* where it grows faint the engraver lifts the needle: dashes, about ten pixels long */ \
    " float beat=exp2(floor(log2(uH/(length(v)*12.*px*uH)*length(v)*length(v))));\n" \
    " float dash=smoothstep(.10,.24,abs(fract(phi*beat+k*.37)-.5)); ink*=mix(dash,1.,smoothstep(.015,.05,b));\n" \
    /* in linear light, as the picture was drawn */ \
    " vec3 gold=pow(uGold,vec3(2.2)),hot=pow(uHot,vec3(2.2)),deep=pow(gold,vec3(1.45));\n" \
    " vec3 lin=mix(mix(deep,gold,smoothstep(.05,.55,b)),hot,.55*clamp(b*.8-.75,0.,1.))*L*ink+mix(deep,gold,.25)*.42*pow(q,2.6);\n" \
    " float most=max(lin.r,max(lin.g,lin.b))+1e-5; return pow(lin/most*(1.-exp(-2.6*most)),vec3(.4545))*L0;\n" \
    "}\n"
// The way everything bends, in logical px: q from the hole; back comes how far to look aside.
#define BH_BEND \
    "uniform vec2 uWay; uniform float uRd,uKl,uField,uStretch,uTwist;\n" \
    "vec2 bend(vec2 q,out float r,out vec2 u){\n" \
    " q-=uWay*dot(q,uWay)*uStretch; r=max(length(q),uRd*.7); float x=r/uField,w=max(0.,1.-x*x); w*=w; u=q/r;\n" \
    " return -u*uKl/r*w+vec2(-u.y,u.x)*uTwist*uKl*uRd/(r*r)*w; }\n"

static const char bh_crown_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 at; out vec4 o; uniform float uLight;\n" BH_CROWN
    "void main(){\n"
    " vec2 e=(at-uC)/uH; float d=length(e),seen=.5*(d+sqrt(d*d+4.*uK/(uH*uH))),R=seen*uH/uR;\n"  // where the lens will show it
    " vec3 c=crown(at,e,e,seen,1.)*smoothstep(2.2,2.9,R);\n"
    " o=vec4(c,.6*max(c.r,max(c.g,c.b)))*uLight;\n"
    "}\n";

static const char bh_hole_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 at; out vec4 o; uniform vec2 uBead; uniform float uS,uLight,uFlash,uOver,uClear; uniform sampler2D uCur; uniform vec4 uCurBox;\n" BH_CROWN BH_BEND
    "void main(){\n"
    " vec2 q=at-uC; float d=length(q)+1e-4,out_=d-uR,face=.5+.5*dot(q/d,uBead),a=atan(q.y,q.x);\n"
    " float disc=clamp(.5-out_,0.,1.),w=max(.8*uS,uR*.035);\n"
    " float ring=exp(-pow((out_-w*.4)/w,2.))*(.42+.78*face*face);\n"
    " float ray=.72+.28*sin(a*11.+uSeed)*sin(a*7.-uSeed*3.);\n"
    " float glow=out_<0.?0.:exp(-out_/(uR*.30+1.5*uS))*(.30+.45*face)*mix(.45,ray,uOver);\n"
    " vec2 b=q-uBead*uR; float along=abs(dot(b,uBead)),across=abs(b.x*uBead.y-b.y*uBead.x),bd=length(b),rb=max(1.5*uS,uR*.105)*(1.+.5*uFlash);\n"
    " float bead=exp(-bd*bd/(rb*rb)),halo=exp(-bd/(rb*1.9))*.55;\n"
    " float star=exp(-across/(.45*uS))*exp(-along/(rb*2.6))+exp(-along/(.45*uS))*exp(-across/(rb*2.));\n"
    " float bright=1.+1.2*uFlash; vec3 light=uGold*glow+uHot*ring*bright+(mix(uHot,vec3(1.),.75)*bead+uHot*halo+uHot*star*.6)*bright;\n"
    " float cover=max(disc,clamp(ring*.95+glow*.6+bead+halo*.6+star*.4,0.,1.)),R=d/uR;\n"
    " o=vec4(min(light,vec3(cover)),cover);\n"
    " if(uOver<.98&&R>1.&&R<2.9){\n"
    "  float r; vec2 u,s=(q+bend(q/uS,r,u)*uS); float sd=length(s)+1e-3; vec2 dir=normalize(mix(q/d,s/sd,smoothstep(1.5,2.9,R)));\n"
    "  float far=max(sd,uR*.6); vec3 c=crown(uC+s,dir*far/uH,dir,d/uH,d/far)*(1.-smoothstep(2.2,2.9,R))*(1.-uOver)*(1.+.5*uFlash);\n"
    "  c=min(c,vec3(1.)); vec4 k=vec4(c,max(.8*max(c.r,max(c.g,c.b)),.5*smoothstep(2.6,1.2,R)*(1.-uOver))); o=vec4(o.rgb+k.rgb*(1.-o.a),o.a+k.a*(1.-o.a)); }\n"
    " vec2 m=(at-uCurBox.xy)/uCurBox.zw; if(uClear>0.&&all(greaterThan(m,vec2(0.)))&&all(lessThan(m,vec2(1.)))) o*=1.-uClear*texture(uCur,m).a;\n"  // the pointer stays in front
    " o*=uLight;\n"
    "}\n";

static const char bh_lens_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 at; out vec4 o;\n"  // logical px from here on
    "uniform vec2 uC,uTip; uniform float uS,uShield,uWave,uWaveAt,uFine,uRange;\n" BH_BEND
    "void main(){\n"
    " float r; vec2 u,off=bend(at/uS-uC,r,u);\n"
    " if(uWave>0.){ float y=(r-uWaveAt)/22.; off+=u*uWave*y*exp(-y*y)*2.33; }\n"
    " off*=mix(1.,smoothstep(5.,38.,length(at/uS-uTip)),uShield);\n"  // what you point at is where you see it
    " float l=length(off); off*=min(1.,uRange*.99/max(l,1e-3));\n"
    " if(l<.02){ o=vec4(128./255.,128./255.,uFine>.5?0.:.5,1.); return; }\n"
    " if(uFine>.5){ vec2 n=floor(off/uRange*2047.+2048.5),hi=floor(n/16.),lo=n-16.*hi; o=vec4(hi,lo.x*16.+lo.y,255.)/255.; }\n"
    " else o=vec4((128.+off/uRange*127.)/255.,.5,1.);\n"
    "}\n";

static const char bh_spark_fs[] =
    "#version 300 es\n"
    "precision highp float;\n"
    "in vec2 at; out vec4 o; uniform vec4 uLine; uniform vec3 uGold,uHot; uniform float uW,uLight;\n"
    "void main(){ vec2 a=uLine.xy,b=uLine.zw-a; float t=clamp(dot(at-a,b)/max(dot(b,b),1e-3),0.,1.),d=length(at-a-b*t);\n"
    " float k=uLight*(.12+.88*t*t),core=clamp(uW*(.45+.55*t)+.5-d,0.,1.),halo=exp(-d/(uW*1.8))*.35;\n"
    " o=vec4(mix(uGold,uHot,t)*(core+halo),core+halo*.5)*k; }\n";

static float bh_mix(float a, float b, float k) { return a + (b - a) * k; }
static float bh_ease(float a, float b, float x) {
    x = fminf(1, fmaxf(0, (x - a) / (b - a)));
    return x * x * (3 - 2 * x);
}
static float bh_between(float a, float b) { return a + (b - a) * frand(); }
static void bh_pull(struct bh_spring *s, float to, float speed, float damp, float dt) {
    s->v += ((to - s->x) * speed * speed - 2 * damp * speed * s->v) * dt;
    s->x += s->v * dt;
}

static void *blackhole_create(const struct fx_input *in) {
    struct blackhole_state *st = calloc(1, sizeof *st);
    if (!st) return NULL;
    st->crown = fx_program(bh_vs, bh_crown_fs);
    st->hole = fx_program(bh_vs, bh_hole_fs);
    st->lens = fx_program(bh_vs, bh_lens_fs);
    st->spark_prog = fx_program(bh_vs, bh_spark_fs);
    st->click = in->last_click <= in->t ? in->last_click : 0;
    st->ripple = -9;
    st->seed = bh_between(0, 40);
    st->spin = frand() < .5f ? -1 : 1;
    st->phase = bh_between(0, 6.28f);
    st->bead.x = -2.4f;
    st->mass.x = 1;
    fx_edges(in, st->bar);
    return st;
}
static void blackhole_destroy(void *state) {
    struct blackhole_state *st = state;
    if (st->cursor) glDeleteTextures(1, &st->cursor);
    free(st);
}

static void bh_learn_cursor(struct blackhole_state *st, const struct fx_cursor *c) {
    if (!c || (st->cursor_known && c->serial == st->cursor_serial)) return;
    st->cursor_serial = c->serial, st->cursor_known = true;
    if (st->cursor) glDeleteTextures(1, &st->cursor);
    st->cursor = 0;
    if (!c->has_pixels || !c->rgba) return;
    glGenTextures(1, &st->cursor);
    glBindTexture(GL_TEXTURE_2D, st->cursor);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, c->w, c->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, c->rgba);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
}

// 0 on the bare picture, 1 over a window or the bar, in between as it comes near one.
static float bh_covered(const struct blackhole_state *st, const struct fx_input *in, float x, float y, float W, float H) {
    float gap = fminf(fminf(x - st->bar[0], W - st->bar[2] - x), fminf(y - st->bar[1], H - st->bar[3] - y));
    for (int i = 0; i < in->nwindows; i++) {
        const float *w = in->windows[i], s = in->scale;
        const float dx = fmaxf(w[0] / s - x, x - (w[0] + w[2]) / s), dy = fmaxf(w[1] / s - y, y - (w[1] + w[3]) / s);
        gap = fminf(gap, dx > 0 && dy > 0 ? hypotf(dx, dy) : fmaxf(dx, dy));
    }
    return in->over_window ? 1 : 1 - bh_ease(0, 80, gap);
}

static void bh_box(const struct fx_input *in, float x, float y, float r, int box[4]) {
    const float s = in->scale, x0 = fmaxf(0, floorf((x - r) * s)), y0 = fmaxf(0, floorf((y - r) * s));
    const float x1 = fminf(in->bw, ceilf((x + r) * s)), y1 = fminf(in->bh, ceilf((y + r) * s));
    box[0] = (int)x0, box[1] = (int)y0, box[2] = (int)fmaxf(0, x1 - x0), box[3] = (int)fmaxf(0, y1 - y0);
}

static void blackhole_update(void *state, const struct fx_input *in, struct fx_result *out) {
    struct blackhole_state *st = state;
    const float s = in->scale, W = in->bw / s, H = in->bh / s, tip_x = in->x1 / s, tip_y = in->y1 / s;
    const bool calm = in->chill, shown = !in->cursor || in->cursor->visible;
    const float grown = in->p[BH_SIZE], gravity = in->p[BH_GRAVITY];
    if (in->moved) st->moved_at = in->t;
    const float still = (float)in->still;
    if (in->t >= st->sun_at) {
        st->sun_at = in->t + 1;
        if (fx_sun(in, st->sun)) st->sun[0] *= W, st->sun[1] *= H, st->sun[2] *= H;
        else st->sun[2] = 0;
    }
    const bool sun = st->sun[2] > 0;

    const float covered = in->has_pos ? bh_covered(st, in, tip_x, tip_y, W, H) : 0;
    const bool typing = in->last_key > in->t - 1.5 && in->last_key > in->t - in->still;
    const bool wanted = in->has_pos && shown && !typing && !(covered > .5f && in->p[BH_WINDOWS] > .5f) &&
                        still < (covered > .5f ? 2.6f : in->idle_seconds - .7f);
    if (!st->started && in->has_pos) {
        st->started = true, st->over = covered;
        st->x.x = tip_x, st->y.x = tip_y;
        st->sparks_left = 0;
    }

    const float dt = fminf(.1f, (float)in->dt);
    const int steps = (int)ceilf(dt / .008f);
    const float h = steps ? dt / steps : 0;
    for (int i = 0; i < steps; i++) {
        st->over += (covered - st->over) * (1 - expf(-h * 11));
        const float full = bh_mix(28, 9.5f, st->over) * grown, away = full + bh_mix(15, 13, st->over);
        // Up and to the left of the tip, clear of what it points at; the arrow itself hangs down on the other side.
        const float ax = bh_mix(-.05f, -.66f, st->over), ay = -sqrtf(1 - ax * ax);
        float to_x = tip_x + ax * away, to_y = tip_y + ay * away;
        if (sun && st->over < .9f) {  // two masses
            const float dx = st->sun[0] - st->x.x, dy = st->sun[1] - st->y.x, far = hypotf(dx, dy), close = expf(-powf(fmaxf(0, far - st->sun[2]) / (.16f * H), 2));
            to_x += dx * .16f * close * (1 - st->over), to_y += dy * .16f * close * (1 - st->over);
        }
        const float speed = bh_mix(13, 24, st->over);
        bh_pull(&st->x, to_x, speed, .82f, h), bh_pull(&st->y, to_y, speed, .82f, h);
        // Never over the tip.
        const float dx = st->x.x - tip_x, dy = st->y.x - tip_y, d = hypotf(dx, dy), least = full * fminf(1, st->here.x) + 7;
        if (d < least) {
            const float ux = d > .5f ? dx / d : ax, uy = d > .5f ? dy / d : ay, in_ = st->x.v * ux + st->y.v * uy;
            st->x.x = tip_x + ux * least, st->y.x = tip_y + uy * least;
            if (in_ < 0) st->x.v -= in_ * ux, st->y.v -= in_ * uy;
        }
        const float v = hypotf(st->x.v, st->y.v), fast = fminf(1, v / 1900) * bh_mix(1, .45f, st->over) * (calm ? .3f : 1);
        if (v > 40) {
            const float k = 1 - expf(-h * 16);
            st->pull_x += (st->x.v / v - st->pull_x) * k, st->pull_y += (st->y.v / v - st->pull_y) * k;
        }
        st->stretch += (.62f * fast - st->stretch) * (1 - expf(-h * 14));
        bh_pull(&st->mass, 1 + .55f * fast, 19, calm ? 1 : .24f, h);
        bh_pull(&st->here, wanted ? 1 : 0, wanted ? 17 : 13, wanted ? .62f : 1, h);
        st->here.x = fmaxf(0, st->here.x);
        const float k = 1 - expf(-h * 5);
        st->wind[0] += (st->x.v / H - st->wind[0]) * k, st->wind[1] += (st->y.v / H - st->wind[1]) * k;
        // The bead: toward the sun. Without one it hangs back like a compass needle and comes home.
        const float goal = sun ? atan2f(st->sun[1] - st->y.x, st->sun[0] - st->x.x) : v > 120 ? atan2f(-st->y.v, -st->x.v) : -2.4f;
        const float turn = remainderf(goal - st->bead.x, 6.2831853f);
        bh_pull(&st->bead, st->bead.x + turn, 10, .75f, h);
        st->flash *= expf(-h * 2.4f);
        st->flow += h * 5 * st->live;
    }
    const float want_live = still < (calm ? .1f : 4.5f) ? 1 : 0;  // light goes on falling in for a while, then the picture rests
    st->live += (want_live - st->live) * (1 - expf(-dt * (want_live ? 6 : 2.4f)));
    if (!want_live && st->live < .02f) st->live = 0;

    const float full = bh_mix(28, 9.5f, st->over) * grown;
    st->rd = full * st->here.x;
    const float edge = bh_mix(1.36f, 1.72f, st->over) * sqrtf(2 * gravity);
    st->k = !in->cursor ? 0 : st->rd * st->rd * edge * edge * fminf(1.9f, fmaxf(.2f, st->mass.x));
    st->field = fminf(430, bh_mix(8.6f, 12.f, st->over) * st->rd * fminf(1.5f, fmaxf(.6f, edge)));  // no Outline, no lens
    st->near = 0;
    if (sun) {
        const float far = hypotf(st->x.x - st->sun[0], st->y.x - st->sun[1]);
        st->near = expf(-powf(fmaxf(0, far - st->sun[2]) / (.34f * H), 2)) * (1 - st->over);
        const bool inside = far < st->sun[2] * .5f && st->over < .3f && st->here.x > .6f;
        if (inside && !st->inside) st->flash = 1;  // one eclipse inside the other
        st->inside = inside;
    }

    // A click: one ripple through everything it bends.
    if (in->last_click > st->click && in->last_click <= in->t) {
        if (in->t - in->last_click < .3 && st->here.x > .3f && !calm) st->ripple = in->t, st->flash = fmaxf(st->flash, .55f);
        st->click = in->last_click;
    }
    // At rest it feeds: sparks spiral in, one at a time, and the ring lights up as each one goes.
    if (in->moved) st->sparks_left = calm || in->covered ? 0 : (int)bh_between(4, 7.99f), st->spark_due = in->t + bh_between(.45f, .8f);
    if (wanted && st->sparks_left > 0 && st->over < .5f && still > .3f && in->t >= st->spark_due) {
        for (int i = 0; i < BH_SPARKS; i++)
            if (st->spark[i].life <= 0) {
                st->spark[i] = (struct bh_spark){.turn = bh_between(0, 6.2831853f), .from = bh_between(2.9f, 5.2f), .life = bh_between(1.5f, 2.6f), .size = bh_between(.8f, 1.7f), .born = in->t};
                break;
            }
        st->sparks_left--, st->spark_due = in->t + bh_between(.25f, .9f);
    }
    bool feeding = st->sparks_left > 0 && st->over < .5f && wanted;
    for (int i = 0; i < BH_SPARKS; i++) {
        struct bh_spark *p = &st->spark[i];
        if (p->life <= 0) continue;
        feeding = true;
        if (in->t - p->born >= p->life) st->flash = fmaxf(st->flash, .22f), p->life = 0;
    }

    const bool rippling = in->t - st->ripple < .75;
    const bool moving = in->moved || hypotf(st->x.v, st->y.v) > .8f || fabsf(st->here.x - (wanted ? 1 : 0)) > .004f || fabsf(st->here.v) > .02f ||
                        fabsf(st->mass.v) > .02f || fabsf(st->bead.v) > .02f || st->flash > .02f || fabsf(covered - st->over) > .004f || st->stretch > .01f;
    out->settled = !wanted && st->here.x < .01f && !rippling;
    const bool crowned = st->over < .98f && !in->covered && st->rd > .5f;
    memcpy(st->was, st->back, sizeof st->was);
    if (crowned) {
        bh_box(in, st->x.x, st->y.x, .345f * H, st->back);
        if (sun && st->near > .03f) {  // and the bridge to the sun
            const float dx = st->x.x - st->sun[0], dy = st->y.x - st->sun[1], far = hypotf(dx, dy) + .01f, r = st->sun[2] + .25f * H;
            float x0 = st->back[0], y0 = st->back[1], x1 = x0 + st->back[2], y1 = y0 + st->back[3];
            for (int i = 0; i < 32; i++) {  // only the side that faces it
                const float ux = cosf(i * .19635f), uy = sinf(i * .19635f);
                if (ux * dx / far + uy * dy / far < -.45f) continue;
                const float x = (st->sun[0] + ux * r) * s, y = (st->sun[1] + uy * r) * s;
                x0 = fminf(x0, x), x1 = fmaxf(x1, x), y0 = fminf(y0, y), y1 = fmaxf(y1, y);
            }
            x0 = fmaxf(0, floorf(x0)), y0 = fmaxf(0, floorf(y0)), x1 = fminf(in->bw, ceilf(x1)), y1 = fminf(in->bh, ceilf(y1));
            st->back[0] = (int)x0, st->back[1] = (int)y0, st->back[2] = (int)(x1 - x0), st->back[3] = (int)(y1 - y0);
        }
    } else
        memset(st->back, 0, sizeof st->back);
    out->nrects = 0;
    if (st->was[2] > 0) memcpy(&out->rects[4 * out->nrects++], st->was, sizeof st->was);
    if (st->back[2] > 0) memcpy(&out->rects[4 * out->nrects++], st->back, sizeof st->back);
    out->unchanged = !moving && !rippling && !feeding && st->live <= 0 && !out->settled;
    out->fps = out->unchanged ? 4 : calm || !(moving || rippling) ? 30 : 0;

    // The picture answers it (rain/LIVING.md): where it is, and how much of it is over the bare picture.
    const struct fx_light said = {st->x.x * s, st->y.x * s, fminf(1, st->here.x) * (1 - st->over), st->rd * s};
    const bool say = !out->settled && said.glow > .02f;  // also at rest: the picture stays bent while it is there
    if (say || st->said) fx_lights(in, &said, say ? 1 : 0);
    st->said = say;

    struct fx_pass pass;
    fx_pass_defaults(&pass);
    pass.reach = FX_REACH_MAX;
    pass.offset_smooth = BH_RANGE;
    pass.fine = fx_fine_supported() ? 1.5f : 0;
    pass.bleed = st->over > .97f ? 26 : BH_RANGE;
    pass.idle_glass_fps = moving ? 0 : 2;
    fx_pass_describe(&pass);
}

struct bh_colors { float gold[3], hot[3]; };
static struct bh_colors bh_paint(const struct fx_input *in) {  // the pointer's own color, and that color white-hot
    struct bh_colors c = {.gold = {1, .745f, .27f}};
    if (in->c[0].n) memcpy(c.gold, in->c[0].rgb[0], sizeof c.gold);
    for (int i = 0; i < 3; i++) c.hot[i] = bh_mix(c.gold[i], 1, .72f);
    return c;
}

static void bh_use(GLuint p, const struct fx_input *in, float x, float y, float r) {
    const float s = in->scale;
    glUseProgram(p);
    glUniform2f(glGetUniformLocation(p, "uScreen"), in->bw, in->bh);
    glUniform4f(glGetUniformLocation(p, "uBox"), (x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s);
    glBindVertexArray(quad_vao);
}
#define BH_F(p, name, v) glUniform1f(glGetUniformLocation(p, name), v)
#define BH_2(p, name, a, b) glUniform2f(glGetUniformLocation(p, name), a, b)

static void blackhole_front(void *state, const struct fx_input *in);

static void bh_crowned(GLuint p, const struct blackhole_state *st, const struct fx_input *in) {  // what crown() reads
    const struct bh_colors c = bh_paint(in);
    const float s = in->scale, wx = -9 * st->wind[0], wy = -9 * st->wind[1], w = hypotf(wx, wy), cap = w > 14 ? 14 / w : 1;
    glUniform3fv(glGetUniformLocation(p, "uGold"), 1, c.gold);
    glUniform3fv(glGetUniformLocation(p, "uHot"), 1, c.hot);
    BH_2(p, "uC", st->x.x * s, st->y.x * s);
    glUniform3f(glGetUniformLocation(p, "uSun"), st->sun[0] * s, st->sun[1] * s, st->sun[2] * s);
    BH_2(p, "uWind", wx * cap, wy * cap);
    BH_F(p, "uH", in->bh);
    BH_F(p, "uR", fmaxf(1, st->rd * s));
    BH_F(p, "uK", st->k * s * s);
    BH_F(p, "uPull", 1.7f * st->near);
    BH_F(p, "uNear", st->near);
    BH_F(p, "uFlow", st->flow);
    BH_F(p, "uLive", st->live);
    BH_F(p, "uSeed", st->seed);
}
static void bh_bent(GLuint p, const struct blackhole_state *st) {  // what bend() reads
    const float way = hypotf(st->pull_x, st->pull_y);
    BH_2(p, "uWay", way > .01f ? st->pull_x / way : 1, way > .01f ? st->pull_y / way : 0);
    BH_F(p, "uKl", st->k);
    BH_F(p, "uRd", st->rd);
    BH_F(p, "uField", st->field);
    BH_F(p, "uStretch", st->stretch);
    BH_F(p, "uTwist", st->spin * bh_mix(.16f, .08f, st->over));
}

static void blackhole_draw(void *state, const struct fx_input *in) {
    struct blackhole_state *st = state;
    if (st->back[2] > 0) {
        const GLuint p = st->crown;
        glUseProgram(p);
        BH_2(p, "uScreen", in->bw, in->bh);
        glUniform4f(glGetUniformLocation(p, "uBox"), st->back[0], st->back[1], st->back[0] + st->back[2], st->back[1] + st->back[3]);
        bh_crowned(p, st, in);
        BH_F(p, "uLight", (1 - st->over) * fminf(1, st->here.x));
        glBindVertexArray(quad_vao);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    }
    if (!in->cursor) blackhole_front(state, in);  // no Outline: behind the windows it is, then
}

static float bh_front_reach(const struct blackhole_state *st) {
    float r = st->rd * bh_mix(2.95f, 2.6f, st->over) + 14;
    for (int i = 0; i < BH_SPARKS; i++)
        if (st->spark[i].life > 0) r = fmaxf(r, st->rd * 5.4f + 6);
    return r;
}

static void blackhole_front(void *state, const struct fx_input *in) {
    struct blackhole_state *st = state;
    if (st->rd < .4f) return;
    const struct bh_colors c = bh_paint(in);
    const float s = in->scale, light = fminf(1, st->here.x * 2);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    GLuint p = st->spark_prog;
    for (int i = 0; i < BH_SPARKS; i++) {
        const struct bh_spark *a = &st->spark[i];
        if (a->life <= 0) continue;
        float at[2][2];
        const float u = fminf(1, (float)(in->t - a->born) / a->life);
        for (int j = 0; j < 2; j++) {  // where it was a moment ago, and where it is
            const float k = fmaxf(0, u - (1 - j) * .045f), r = bh_mix(1, a->from, powf(1 - k, .62f)) * st->rd;
            const float turn = a->turn + st->spin * 4.2f * (powf(1 - k + .035f, -.55f) - 1);
            at[j][0] = (st->x.x + cosf(turn) * r) * s, at[j][1] = (st->y.x + sinf(turn) * r) * s;
        }
        const float pad = 9 * s;
        glUseProgram(p);
        BH_2(p, "uScreen", in->bw, in->bh);
        glUniform4f(glGetUniformLocation(p, "uBox"), fminf(at[0][0], at[1][0]) - pad, fminf(at[0][1], at[1][1]) - pad, fmaxf(at[0][0], at[1][0]) + pad, fmaxf(at[0][1], at[1][1]) + pad);
        glUniform4f(glGetUniformLocation(p, "uLine"), at[0][0], at[0][1], at[1][0], at[1][1]);
        glUniform3fv(glGetUniformLocation(p, "uGold"), 1, c.gold);
        glUniform3fv(glGetUniformLocation(p, "uHot"), 1, c.hot);
        BH_F(p, "uW", a->size * .62f * s);
        BH_F(p, "uLight", light * bh_ease(0, .18f, u) * (.55f + .45f * u));
        glBindVertexArray(quad_vao);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    }
    p = st->hole;
    bh_use(p, in, st->x.x, st->y.x, st->rd * bh_mix(2.95f, 2.6f, st->over) + 12);
    bh_crowned(p, st, in), bh_bent(p, st);
    BH_2(p, "uBead", cosf(st->bead.x), sinf(st->bead.x));
    BH_F(p, "uS", s);
    BH_F(p, "uLight", light);
    BH_F(p, "uFlash", st->flash);
    BH_F(p, "uOver", st->over);
    bh_learn_cursor(st, in->cursor);
    // At speed the pointer is a frame ahead of this drawing, and a gap in its shape would trail behind it.
    BH_F(p, "uClear", st->cursor ? 1 - bh_ease(250, 900, hypotf(st->x.v, st->y.v)) : 0);
    if (st->cursor) {
        const struct fx_cursor *a = in->cursor;
        glUniform4f(glGetUniformLocation(p, "uCurBox"), in->x1 - a->hot_x * s, in->y1 - a->hot_y * s, a->logical_w * s, a->logical_h * s);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, st->cursor);
        glUniform1i(glGetUniformLocation(p, "uCur"), 0);
    }
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glDisable(GL_BLEND);
}

static float bh_wave(const struct blackhole_state *st, const struct fx_input *in, float *at) {
    const float u = (float)(in->t - st->ripple) / .75f;
    *at = st->rd + 300 * u;
    return u >= 1 ? 0 : (1 - u) * (1 - u) * bh_mix(9, 4.5f, st->over) * fminf(1, 2 * in->p[BH_GRAVITY]);
}
static float bh_lens_reach(const struct blackhole_state *st, const struct fx_input *in) {
    float at;
    return bh_wave(st, in, &at) > .05f ? fmaxf(st->field, at + 60) : st->field;
}

static void blackhole_distort(void *state, const struct fx_input *in) {
    struct blackhole_state *st = state;
    const float reach = bh_lens_reach(st, in);
    if (st->rd < .4f || reach < 2) return;
    const float s = in->scale;
    float at;
    const GLuint p = st->lens;
    bh_use(p, in, st->x.x, st->y.x, reach);
    BH_2(p, "uC", st->x.x, st->y.x);
    BH_2(p, "uTip", in->x1 / s, in->y1 / s);
    bh_bent(p, st);
    BH_F(p, "uS", s);
    BH_F(p, "uShield", st->over);
    BH_F(p, "uWave", bh_wave(st, in, &at));
    BH_F(p, "uWaveAt", at);
    BH_F(p, "uFine", fx_fine_supported() ? 1 : 0);
    BH_F(p, "uRange", BH_RANGE);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

static bool blackhole_footprint(void *state, const struct fx_input *in, struct fx_footprint *front, struct fx_footprint *pass) {
    const struct blackhole_state *st = state;
    int b[4];
    if (st->rd < .4f) return true;
    bh_box(in, st->x.x, st->y.x, bh_front_reach(st), b);
    fx_footprint_add(front, b[0], b[1], b[2], b[3]);
    bh_box(in, st->x.x, st->y.x, bh_lens_reach(st, in), b);
    fx_footprint_add(pass, b[0], b[1], b[2], b[3]);
    return true;
}

static const struct fx_effect fx_blackhole = {
    .name = "blackhole", .title = "Black hole", .tail_grace = .6f, .params = blackhole_params,
    .nparams = sizeof blackhole_params / sizeof blackhole_params[0], .create = blackhole_create, .update = blackhole_update,
    .draw = blackhole_draw, .destroy = blackhole_destroy, .draw_front = blackhole_front, .draw_distort = blackhole_distort,
    .extra_footprint = blackhole_footprint, .direct_strips = true,
};

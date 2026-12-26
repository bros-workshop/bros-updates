// ui.c - the Peace Out menu (radial: glass pucks orbiting the deck ring) and the send-off (a CRT switch-off,
// sibling of Bouncer's lock-in, that lands on Drop In's keyframe so Plymouth / the greeter continue it).
//
// Menu: one overlay layer surface on the focused output ("hyprbro-peace": Hyprland blurs the desktop behind
// it = smoked glass). Frames are drawn only while something moves (entrance, springs, hold ring, exit);
// a settled menu costs nothing. Keyboard: first letters, arrows, Enter/Space, Esc. Pointer: hover selects,
// click activates, press-and-hold confirms the destructive ones (the center ring charges up).
// Send-off: windows are asked to close (unsaved-work prompts stop us: "holdout"), every output is captured,
// a "hyprbro-peace-sendoff" overlay per output plays squash -> line -> dot -> the dot blooms into the ring
// keyframe + the Plymouth message, then the action runs; a watchdog runs it anyway if we hang or die.
// SPDX-License-Identifier: MIT
#include "peace.h"

#include "scanlines.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include "../../showoff/tools/film_frame.h"
#include <time.h>
#include <unistd.h>
#include <xkbcommon/xkbcommon-keysyms.h>
#include <linux/input-event-codes.h>

enum st { ST_MENU, ST_CLOSING, ST_SENDOFF, ST_EXIT, ST_DONE };

struct text {
    GLuint tex;
    int w, h;
    char key[200];
};

struct ui {
    struct bro_app app;
    struct bro_deck deck;
    struct items I;
    struct peace_opts *o;
    enum bro_level level;
    bool plain, render_mode;
    GLuint p_menu, p_quad, p_glyph, p_send, p_down, p_gauss, glyph_tex;
    GLuint bg_tex;             // the desktop under the menu: captured once, blurred once (frosted glass, client side)
    struct bro_fbo bg_a, bg_b;
    bool bg_wait;              // capture requested, not there yet
    double fps_cap;
    float cur_scale;           // physical px per logical px of the output being drawn (scanline pitch)
    bool gl_ok;
    int mo;                    // output index with the menu (-1 none)
    int sel;                   // index into I.order
    double t0, now;
    double sc[A_N], scv[A_N], gw[A_N], gwv[A_N];
    double hold, holdv;
    bool hold_ptr, countdown, ptr_down;
    int ptr_item;
    double beam_t0;
    enum st state;
    double exit_t0, close_t0, last_poll;
    char banner[300];
    bool forced;
    const struct item *held;   // an app blocks this one and the person has been asked: the same pick again goes ahead
    const struct item *act;
    struct text tx[64];
    int ntx;
    double ptr_x, ptr_y;
    // send-off
    double send_t0, send_len, action_at;
    GLuint wm_tex;             // Drop In's "BrOS" keyframe word (its wordmark.pgm, coverage), 0 = none
    int wm_w, wm_h;
    float wm_ref;              // the short side (px) Drop In rendered it for
    bool wm_tried;
    double sleep_d0;           // sleep send-off: CLOCK_BOOTTIME - CLOCK_MONOTONIC when Suspend was asked (grows on resume)
    bool action_done, send_mapped[BRO_MAX_OUT];
    GLuint cap_tex[BRO_MAX_OUT];
    bool cap_bgra[BRO_MAX_OUT], cap_yflip[BRO_MAX_OUT];
    int wd_fd;
    char pidfile[1100];
    GLuint target_fb;          // where frames go: 0 = the surface (live), an FBO in render mode
    bool opaque_now[BRO_MAX_OUT];
    bool dirty;
    int rc;
    // round 3: the dial (light + rotation follow the pointer)
    bool reopen, fresh;        // apps come back after a restart; not the next time
    bool fancy;                // off: chill, plain/bailed, `hover = "simple"`
    bool ptr_in, key_mode;     // pointer over the menu output / last input was a key
    double ptr_ang, ptr_r;     // pointer angle (turns, 0 = 12 o'clock, clockwise) and radius (in S)
    double bang, bvel;         // beam angle (turns, unwrapped) and velocity for the settle flourish
    double ptr_motion_at;      // timestamp of the most recent pointer motion
    double rrot, rrotv;        // ring rainbow rotation (turns): dragged by the beam, springs back
    double lock;               // 0..1 how squarely the beam sits on the selection
    double last_input;
    double pop_t[8], leave_t[8], clk[8];        // per dial position: hover pop, leave, detent flash
    double tilt[8][2], tiltv[8][2], lean[8], leanv[8];
    bool ptr_real;             // in Studio: a real pointer is on the picture, so the simulated one steps aside
    double demo_rps;           // PEACEOUT_DEMO_SWEEP (test mode / Lift / renders): a simulated pointer circling
    bool idle_slow;            // only the idle breathing is moving: 20 fps
    int nframes, nidle;        // menu frames drawn (and how many were idle-breathing frames)
};

static struct ui U;
static GLuint saver_vao(void) {
    static GLuint vao;
    if (!vao) glGenVertexArrays(1, &vao);
    return vao;
}

// assets: $PEACEOUT_ASSETS, next to the binary (installed), or ../assets (build tree)
static const char *assets_dir(void) {
    static char d[1100];
    const char *e = getenv("PEACEOUT_ASSETS");
    if (e && *e) return e;
    char exe[1024];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n > 0) {
        exe[n] = 0;
        char *sl = strrchr(exe, '/');
        if (sl) *sl = 0;
        snprintf(d, sizeof d, "%s/assets/glyphs.png", exe);
        if (access(d, R_OK) == 0) {
            snprintf(d, sizeof d, "%s/assets", exe);
            return d;
        }
        snprintf(d, sizeof d, "%s/../assets", exe);
        return d;
    }
    return "assets";
}
static volatile sig_atomic_t g_quit, g_toggle;
static void on_sig(int s) { g_quit = 1; }
static void on_toggle(int s) { g_toggle = 1; }   // a second `bro peace` while the menu is up closes it

// ------------------------------------------------------------------------------------------ shaders
static const char *menu_fs_body =
    "uniform vec2 res; uniform vec2 C; uniform float S, scrim, sweep, ringa, hold, alpha, orbit, beam, busy, t;\n"
    "uniform int n, sel; uniform vec2 pos[8]; uniform float rad[8], glow[8], app[8]; uniform vec3 hue[8];\n"
    "uniform bool plain, has_bg; uniform sampler2D bgt; uniform float scan, sp;\n"
    // round 3: the dial
    "uniform bool fancy; uniform float bang, block, bvel, brot, breath; uniform float clk[8], popt[8], leavet[8], spill[8];\n"
    "uniform vec2 tilt[8]; uniform float tang8[8];\n"   // tile angles (turns), precomputed
    "in vec2 uv; out vec4 frag;\n"
    "float angd(float a, float b) { float d = abs(fract(a) - fract(b)); return min(d, 1. - d); }\n"
    "vec2 rotp(vec2 p, float turns) { float a = turns * 6.2831853; float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }\n"
    // distance behind the beam along its motion (0..1 turns), for trails
    "float behind(float a, float b, float v) { float d = fract((b - a) * (v >= 0. ? 1. : -1.)); return d; }\n"
    // faceted pucks: a hexagon with slightly softened corners (house style: sharp, not curvy)
    "float sdHex(vec2 p, float r) { const vec3 k = vec3(-.866025404, .5, .577350269); p = abs(p);\n"
    "  p -= 2. * min(dot(k.xy, p), 0.) * k.xy; p -= vec2(clamp(p.x, -k.z * r, k.z * r), r); return length(p) * sign(p.y); }\n"
    "void main() {\n"
    "  vec2 px = vec2(gl_FragCoord.x, res.y - gl_FragCoord.y);\n"
    "  vec2 p = px - C;\n"
    "  float r = length(p);\n"
    "  float RM = .138 * S, w = max(2., .008 * S), sg = .019 * S;\n"
    // smoked glass scrim (Hyprland blurs what is under it) with a soft vignette and a hint of the ring's light
    "  float a0 = scrim * (plain ? .86 : (.50 + .22 * smoothstep(.25 * S, .9 * S, r)));\n"
    "  vec3 tint = bg * .9 + rainbow(hue_at(p)) * .035 * exp(-r / (.5 * S)) * float(!plain);\n"
    "  vec4 c = vec4(tint * a0, a0);\n"
    // frosted desktop (captured + blurred once): the menu is opaque once faded in, so nothing below renders
    "  if (has_bg) { vec3 d = texture(bgt, vec2(uv.x, 1. - uv.y)).rgb; c = vec4(mix(d * .92, tint, a0) * scrim, scrim); }\n"
    // tron hairline orbit with ticks at each item
    "  float Ro = .295 * S;\n"
    "  float orb = exp(-pow((r - Ro) / 1.1, 2.)) * .22 * orbit * float(!plain);\n"
    "  float ang = fract(hue_at(p));\n"
    "  float tick = 0.;\n"
    "  if (abs(r - Ro) < .03 * S) for (int i = 0; i < n; i++) { float da = angd(ang, tang8[i]);\n"
    "    tick += exp(-pow(da * 6.2831853 * Ro / 1.2, 2.)) * smoothstep(Ro - .03 * S, Ro - .02 * S, r) * (1. - smoothstep(Ro + .02 * S, Ro + .03 * S, r)); }\n"
    "  orb += tick * .35 * orbit * float(!plain);\n"
    "  orb *= 1. - smoothstep(0., 1., float(n > 0) * 0.);\n"
    "  c = over(vec4(vec3(.75, .85, 1.) * orb, orb), c);\n"
    // outer HUD ring: faint tick marks every 5 degrees
    "  float Rh = .405 * S;\n"
    "  float hud = exp(-pow((r - Rh) / 1.0, 2.)) * .10;\n"
    "  float tk = step(.85, fract(ang * 72.)) * smoothstep(Rh - .012 * S, Rh - .006 * S, r) * (1. - step(Rh, r));\n"
    "  hud += tk * .16;\n"
    "  hud *= orbit * float(!plain) * smoothstep(0., .3, sweep);\n"
    "  vec3 hudc = rainbow(ang) * hud;\n"
    "  if (fancy && abs(r - Rh) < .014 * S) {\n"   // the dial: ticks light up in sequence as the beam sweeps past, a click at each detent
    "    float tl = min(abs(bvel) * .16, .30);\n"
    "    float bh = behind(ang, bang, bvel);\n"
    "    float lit = exp(-pow(angd(ang, bang) / .006, 2.) * .5) + (bh < tl ? exp(-bh / max(tl * .45, .004)) * min(abs(bvel) * 1.2, 1.) * .8 : 0.);\n"
    "    for (int i = 0; i < n; i++) if (clk[i] > .01) lit += clk[i] * 1.6 * exp(-pow(angd(ang, tang8[i]) / .005, 2.) * .5);\n"
    "    float tka = tk * smoothstep(0., .3, sweep) * orbit;\n"
    "    float lt = clamp(tka * lit * breath, 0., 1.5);\n"
    "    hudc += mix(rainbow(ang - brot), vec3(1.), .35) * lt;\n"
    "    hud = clamp(hud + lt * .8, 0., 1.);\n"
    "  }\n"
    "  c = over(vec4(hudc, hud), c);\n"
    // beam: tron connector from the ring to the selected puck
    "  if (fancy && orbit > 0.) {\n"   // a searchlight: soft wedge + core, swung by the pointer, tight when locked
    "    float ba = bang * 6.2831853; vec2 bd = vec2(sin(ba), -cos(ba));\n"
    "    float al = dot(p, bd), pr = p.x * bd.y - p.y * bd.x;\n"
    "    float L0 = RM + w * 1.6;\n"
    "    if (al > L0 * .9 && abs(pr) < al * .42 + 8.) {\n"   // only inside the cone
    "      float off = atan(pr, al);\n"
    "      float wa = mix(.10, .028, block);\n"
    "      float cone = exp(-off * off / (2. * wa * wa));\n"
    "      float rad_ = smoothstep(L0, L0 + .02 * S, al) * exp(-(al - L0) / (.30 * S));\n"
    "      float Lc = .295 * S + .02 * S;\n"
    "      float core = exp(-pr * pr / (2. * pow(.9 + .9 * block, 2.))) * smoothstep(L0, L0 + .01 * S, al) * (1. - smoothstep(Lc, Lc + .04 * S, al));\n"
    "      float sl0 = hb_scanline(gl_FragCoord.y, sp);\n"
    "      float I = ((.22 + .12 * block) * cone * rad_ + core * (.15 + .75 * block)) * breath * orbit;\n"
    "      I *= hb_scan_tint(sl0, .28);\n"   // house scanlines, subtle, in the light
    "      vec3 bc = mix(rainbow(bang - brot), vec3(1.), .25 + .45 * core * block);\n"
    "      c = over(vec4(bc * I, clamp(I, 0., 1.)), c);\n"
    "    }\n"
    "  } else if (sel >= 0 && beam > 0.) {\n"
    "    vec2 d = normalize(pos[sel]); float L0 = RM + w * 1.5, L1 = length(pos[sel]) - rad[sel] - 2.;\n"
    "    float Lb = mix(L0, L1, beam);\n"
    "    float al = dot(p, d), pr = abs(p.x * d.y - p.y * d.x);\n"
    "    float on = step(L0, al) * step(al, Lb);\n"
    "    float bl = (exp(-pr * pr / 1.4) + .35 * exp(-pr / (.006 * S))) * on * glow[sel];\n"
    "    c = over(vec4(mix(hue[sel], vec3(1.), .35) * bl, clamp(bl, 0., 1.)), c);\n"
    "  }\n"
    // the center ring (the deck motif), drawn in by a sweep at the entrance
    "  float cov = sweep >= .999 ? 1. : smoothstep(ang - .002, ang + .002, sweep);\n"
    "  if (r < RM + .24 * S) {\n"   // the ring + its bloom reach no further
    "    vec2 pq = fancy ? rotp(p, -brot) : p;\n"   // the rainbow turns with you (geometry unchanged)
    "    c = over(bloom(pq, RM, .05 * S, .30 * ringa * (1. + .8 * hold)) * cov, c);\n"
    "    c = over(tube(pq, RM, w, sg, 1. + 1.2 * hold) * ringa * cov, c);\n"
    "  }\n"
    "  if (fancy && abs(r - RM) < w * 7.) {\n"   // a specular glint rides the glass at the beam angle, a comet trail behind fast motion
    "    float dr = r - RM;\n"
    "    float tube_ = exp(-dr * dr / (2. * pow(w * .62, 2.))) + .35 * exp(-dr * dr / (2. * pow(w * 2.2, 2.)));\n"
    "    float tl = min(abs(bvel) * .12, .25);\n"
    "    float bh = behind(ang, bang, bvel);\n"
    "    float g = exp(-pow(angd(ang, bang) / .011, 2.) * .5) * (.55 + .45 * block);\n"
    "    g += bh < tl ? exp(-bh / max(tl * .4, .003)) * min(abs(bvel) * .9, 1.) * .65 : 0.;\n"
    "    float gl = clamp(g * tube_ * breath * cov, 0., 1.3);\n"
    "    c = over(vec4(mix(rainbow(ang - brot), vec3(1.), .7) * gl, clamp(gl, 0., 1.)), c);\n"
    "  }\n"
    "  if (sweep > 0. && sweep < 1.) {\n"
    "    vec2 hp = RM * vec2(sin(sweep * 6.2831853), -cos(sweep * 6.2831853)); float hd = length(p - hp);\n"
    "    float head = exp(-hd * hd / (2. * pow(.005 * S, 2.))) + .3 * exp(-hd * hd / (2. * pow(.02 * S, 2.)));\n"
    "    c.rgb += vec3(1.) * head * ringa; c.a = max(c.a, clamp(head, 0., 1.));\n"
    "  }\n"
    // hold: a white-hot charge runs clockwise around the ring
    "  if (hold > 0.) {\n"
    "    float on = smoothstep(ang - .003, ang + .003, hold);\n"
    "    float d = r - RM;\n"
    "    float hc = (exp(-d * d / (2. * pow(w * .55, 2.))) + .45 * exp(-d * d / (2. * pow(w * 2.4, 2.)))) * on;\n"
    "    vec2 hp = RM * vec2(sin(hold * 6.2831853), -cos(hold * 6.2831853)); float hd = length(p - hp);\n"
    "    hc += (exp(-hd * hd / (2. * pow(.007 * S, 2.))) + .4 * exp(-hd * hd / (2. * pow(.03 * S, 2.)))) * step(.001, hold) * (1. - step(.999, hold));\n"
    "    c = over(vec4(mix(hue[max(sel, 0)], vec3(1.), .7) * hc, clamp(hc, 0., 1.)), c);\n"
    "  }\n"
    // busy spinner (closing apps): a comet orbiting the ring
    "  if (busy > 0.) {\n"
    "    float hd = abs(fract(ang - t * .8) - .5);\n"
    "    float tail = exp(-(1. - fract(t * .8 - ang)) * 9.) * exp(-pow((r - RM) / (w * .8), 2.));\n"
    "    c = over(vec4(vec3(1.) * tail * busy, clamp(tail * busy, 0., 1.)), c);\n"
    "  }\n"
    // pucks: smoked glass discs with a neon rim, a sheen, and a double tron edge when selected
    "  for (int i = 0; i < n; i++) {\n"
    "    if (app[i] <= 0.) continue;\n"
    "    vec2 q = p - pos[i];\n"
    "    if (dot(q, q) > pow(rad[i] * 3., 2.)) continue;\n"   // nothing of this tile reaches here
    // fake 3D tilt toward the pointer: the near side grows, the far side shrinks
    "    vec2 tv = fancy ? tilt[i] : vec2(0.);\n"
    "    float pz = 1. + dot(q / rad[i], tv) * .22;\n"
    "    q /= pz;\n"
    "    float rr = rad[i] * .10; float d = sdHex(q, rad[i] * .93 - rr) - rr;\n"
    "    float g = glow[i], ap = clamp(app[i], 0., 1.);\n"
    "    float fill = 1. - smoothstep(-1., 1., d);\n"
    "    vec3 fc = mix(bg * 1.1, hue[i] * .35, .10 + .12 * g);\n"
    "    float sheen = smoothstep(.0, .9, -q.y / rad[i]) * .06 * fill;\n"
    "    float fa = fill * (plain ? .95 : (.62 + .2 * g));\n"
    "    vec4 pk = vec4((fc + sheen) * fa, fa);\n"
    "    float ew = 1.1 + .9 * g;\n"
    "    float edge = exp(-d * d / (ew * ew)) * (.55 + .45 * g);\n"
    "    float halo = (plain ? 0. : 1.) * exp(-max(d, 0.) / (.010 * S + .02 * S * g)) * (.10 + .45 * g) * step(0., d);\n"
    "    float d2 = d - (.012 * S) * (.6 + .4 * g);\n"
    "    float edge2 = exp(-d2 * d2 / .9) * .55 * g * float(!plain);\n"
    "    vec3 ec = mix(hue[i], vec3(1.), .25 + .45 * g);\n"
    "    float tscan = 0.;\n"
    "    if (fancy) {\n"
    "      edge += spill[i] * .45 * exp(-d * d / 2.);\n"   // neighbors catch a little of the light
    "      float tang = (leavet[i] < .16 || popt[i] < .18) ? fract(atan(q.x, -q.y) / 6.2831853) : 0.;\n"
    "      float lv = leavet[i];\n"   // leaving: the outer edge recedes (the entrance's sweep, reversed)
    "      if (lv < .16) edge2 = exp(-d2 * d2 / .9) * .55 * max(g, 1. - lv / .16) * step(tang, 1. - lv / .16);\n"
    "      float pt = popt[i];\n"
    "      if (pt < .18) {\n"   // hover: the entrance in miniature - a comet draws the edge, scanlines flash
    "        float e = pt / .18;\n"
    "        float head = exp(-pow(angd(tang, e) * 6.2831853 * rad[i] / (.012 * S), 2.)) * exp(-d * d / 3.);\n"
    "        edge += head * 1.4 * (1. - e * .5);\n"
    "        tscan = 1. - e;\n"
    "      }\n"
    "      if (pt < .40) {\n"   // a foil sweep across the glass, iridescent
    "        vec2 sd = normalize(tv + vec2(.0007, -.0007));\n"
    "        float sc = dot(q / rad[i], sd), bc = mix(-1.3, 1.3, pt / .40);\n"
    "        float band = exp(-pow((sc - bc) / .22, 2.)) * fill * (1. - pt / .40);\n"
    "        pk.rgb += mix(rainbow(sc * .45 + bang), vec3(1.), .35) * band * .45;\n"
    "      }\n"
    "      pk.rgb += rainbow(dot(q / rad[i], tv) * 1.6 + float(i) * .13) * .09 * g * fill;\n"   // angle-dependent iridescence
    "      pk.rgb += hue[i] * .10 * g * block * fill;\n"   // lit by the beam
    "    }\n"
    "    vec4 em = vec4(ec * (edge + edge2) + hue[i] * halo, clamp(edge + edge2 + halo * .8, 0., 1.));\n"
    "    em.rgb *= hb_scan_tint(hb_scanline(gl_FragCoord.y, sp), tscan);\n"
    "    pk = over(em, pk);\n"
    "    c = over(pk * ap, c);\n"
    "  }\n"
    "  float sl = hb_scanline(gl_FragCoord.y, sp);\n"
    "  vec3 base = has_bg ? mix(texture(bgt, vec2(uv.x, 1. - uv.y)).rgb * .92, tint, a0) * scrim : tint * a0;\n"
    "  vec3 emis = max(c.rgb - base, 0.);\n"   // light added on top of the glass
    "  c.rgb = base + emis * hb_scan_tint(sl, scan);\n"
    "  frag = c * alpha;\n"
    "}\n";


static const char *quad_vs =
    "#version 300 es\n"
    "uniform vec4 rect; uniform vec2 view; uniform vec4 tc;\n"
    "out vec2 v_uv;\n"
    "void main() {\n"
    "  vec2 a = vec2(float(gl_VertexID & 1), float((gl_VertexID >> 1) & 1));\n"
    "  vec2 p = rect.xy + a * rect.zw;\n"
    "  v_uv = mix(tc.xy, tc.zw, a);\n"
    "  gl_Position = vec4(p.x / view.x * 2. - 1., 1. - p.y / view.y * 2., 0., 1.);\n"
    "}\n";
static const char *quad_fs =
    "#version 300 es\nprecision highp float;\nuniform sampler2D tex; uniform float alpha; in vec2 v_uv; out vec4 o;\n"
    "void main() { o = texture(tex, v_uv) * alpha; }\n";
static const char *glyph_fs =
    "#version 300 es\nprecision highp float;\nuniform sampler2D tex; uniform float alpha, bias; uniform vec3 main_c, acc_c;\n"
    "in vec2 v_uv; out vec4 o;\n"
    "void main() { vec4 m = texture(tex, v_uv, bias); vec3 c = main_c * m.r + acc_c * m.g; o = vec4(c, m.a) * alpha;\n"
    // the halo (mip-blurred) fades out radially, so the cell's square never shows
    "  if (bias > 0.) { vec2 lc = vec2(fract(v_uv.x * 8.), v_uv.y) - .5; o *= 1. - smoothstep(.18, .48, length(lc)); } }\n";

// Send-off: the sibling of Bouncer's CRT lock-in (same beats: squash with a barrel bulge, white-hot line,
// pinch to a dot) - but the dot blooms into the deck ring and settles on Drop In's keyframe.
static const char *send_fs_body =
    "uniform sampler2D cap; uniform bool cap_bgra, cap_yflip, has_cap, fadeout; uniform vec2 res; uniform float t, sp; uniform vec3 glowc;\n"
    "uniform sampler2D wm; uniform bool wm_on; uniform vec2 wm_px; uniform float wm_ref; uniform vec3 wfg;\n"
    "in vec2 uv; out vec4 frag;\n"
    "vec3 capc(vec2 u) { if (!has_cap) return bg; if (cap_yflip) u.y = 1. - u.y; vec4 c = texture(cap, u); return cap_bgra ? c.bgr : c.rgb; }\n"

    "void main() {\n"
    "  vec2 px = vec2(gl_FragCoord.x, res.y - gl_FragCoord.y);\n"
    "  vec2 p = px - .5 * res; float S = min(res.x, res.y);\n"
    "  const float SQ = .25, HOLD = .30, DOT = .45, BLOOM = 1.05;\n"
    "  vec3 col = vec3(0.);\n"
    "  if (t < SQ) {\n"
    "    float k = t / SQ, e = k * k * k;\n"
    "    float sy = mix(1., .0035, e), sx = mix(1., 1.025, k * k);\n"
    "    vec2 nn = p / (.5 * res); nn *= 1. + .07 * k * dot(nn, nn);\n"
    "    vec2 u = vec2(nn.x / sx, nn.y / sy) * .5 + .5;\n"
    "    float inside = step(0., u.x) * step(u.x, 1.) * step(0., u.y) * step(u.y, 1.);\n"
    "    vec2 cu = clamp(u, 0., 1.); float ca = .0035 * k;\n"
    "    vec3 img = vec3(capc(cu + vec2(ca, 0.)).r, capc(cu).g, capc(cu - vec2(ca, 0.)).b);\n"
    "    float lum = dot(img, vec3(.299, .587, .114));\n"
    "    img = mix(img, vec3(lum), .55 * e);\n"
    "    img = img * (1. + 2.6 * e) + glowc * 1.8 * e * e;\n"
    "    img *= hb_scan_tint(hb_scanline(px.y, sp), smoothstep(.05, .6, k));\n"
    "    col = img * inside;\n"
    "    float hh = .5 * res.y * sy, dy = max(abs(p.y) - hh, 0.);\n"
    "    float xin = smoothstep(.5 * res.x * sx + 24. * sp, .5 * res.x * sx - 24. * sp, abs(p.x));\n"
    "    col += glowc * exp(-dy / ((4. + 26. * e) * sp)) * .85 * e * xin * (1. - inside);\n"
    "  } else if (t < DOT) {\n"
    "    float k = clamp((t - HOLD) / (DOT - HOLD), 0., 1.), e = k * k;\n"
    "    float hw = mix(.5 * res.x * 1.025, 1.5 * sp, e), th = mix(1.7, 2.6, e) * sp;\n"
    "    float dx = max(abs(p.x) - hw, 0.), dy = abs(p.y);\n"
    "    float core = exp(-dy * dy / (th * th)) * exp(-dx * dx / (th * th * 3.));\n"
    "    float halo = exp(-length(vec2(dx, dy)) / (12. * sp)) * .6;\n"
    "    float wide = exp(-dy / (70. * sp)) * exp(-dx / (90. * sp)) * .16;\n"
    "    col = (vec3(1.) * core * 1.25 + glowc * (halo + wide)) * (1. + .7 * e) * (1. + .06 * sin(t * 190.));\n"
    "  } else if (fadeout) {\n"
    // sleep: no ring - the dot's afterglow dies away to black (the screens are about to go off)
    "    float k = clamp((t - DOT) / (BLOOM - DOT), 0., 1.), r = length(p), dec = exp(-k * 5.) * (1. - k);\n"
    "    col = vec3(1.) * exp(-r * r / pow(2.6 * sp, 2.)) * 1.4 * dec + glowc * exp(-r / (22. * sp)) * .8 * dec;\n"
    "  } else {\n"
    // the dot blooms into the ring; everything settles exactly on the keyframe
    "    float k = clamp((t - DOT) / (BLOOM - DOT), 0., 1.);\n"
    "    float e = 1. - pow(1. - k, 3.);\n"
    "    float ov = 1. + .06 * sin(k * 3.14159) * (1. - k);\n"
    "    float R = ring_r * S * e * ov, w = max(2., ring_w * S), sg = glow_sigma * S;\n"
    "    vec4 c4 = vec4(bg * smoothstep(0., .6, k), 1.);\n"
    "    c4 = over(bloom(p, max(R, 1.), bloom_sigma * S * (.4 + .6 * e), key_bloom * smoothstep(.2, 1., k) + .5 * (1. - k) * step(.0, k)), c4);\n"
    "    vec4 tb = tube(p, max(R, .5), w * (.6 + .4 * e), sg * (.5 + .5 * e), 1. + 2.5 * (1. - e));\n"
    "    tb.rgb = mix(vec3(tb.a), tb.rgb, smoothstep(.05, .7, k));\n"   // white-hot at first, rainbow as it opens
    "    c4 = over(tb, c4);\n"
    "    float r = length(p), dec = exp(-k * 7.);\n"
    "    vec3 dotc = vec3(1.) * exp(-r * r / pow(2.6 * sp, 2.)) * 1.4 * dec + glowc * exp(-r / (22. * sp)) * .8 * dec;\n"
    "    col = c4.rgb + dotc;\n"
    // Drop In's "BrOS" inside the ring (its wordmark.pgm, scaled like its entrance does), in for the keyframe:
    // the splash fades it in over 0.3 s, so it is there by the time the ring settles
    "    if (wm_on) {\n"
    "      vec2 q = p / (S / wm_ref) / wm_px + .5;\n"
    "      float al = (q.x > 0. && q.x < 1. && q.y > 0. && q.y < 1.) ? texture(wm, q).r * smoothstep(.75, 1.05, t) : 0.;\n"
    "      col = col * (1. - al) + wfg * al;\n"
    "    }\n"
    "  }\n"
    "  frag = vec4(col, 1.);\n"
    "}\n";

// one-shot frosted glass: downsample the capture to 1/6, then two separable 9-tap gaussian passes (twice)
static const char *down_fs =
    "#version 300 es\nprecision highp float;\nuniform sampler2D cap; uniform bool bgra, yflip; uniform vec2 texel;\n"
    "in vec2 uv; out vec4 o;\n"
    "vec3 c(vec2 u) { if (yflip) u.y = 1. - u.y; vec4 t = texture(cap, u); return bgra ? t.bgr : t.rgb; }\n"
    "void main() { vec3 s = vec3(0.); for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) s += c(uv + vec2(x, y) * texel);\n"
    "  o = vec4(s / 9., 1.); }\n";
static const char *gauss_fs =
    "#version 300 es\nprecision highp float;\nuniform sampler2D src; uniform vec2 dir;\nout vec4 o;\n"
    "void main() { vec2 p = gl_FragCoord.xy / vec2(textureSize(src, 0));\n"
    "  float w[5] = float[5](.227027, .1945946, .1216216, .054054, .016216);\n"
    "  vec3 s = texture(src, p).rgb * w[0];\n"
    "  for (int i = 1; i < 5; i++) s += (texture(src, p + dir * float(i)).rgb + texture(src, p - dir * float(i)).rgb) * w[i];\n"
    "  o = vec4(s, 1.); }\n";

static bool gl_setup(struct ui *u) {
    if (u->gl_ok) return true;
    char head[12288];
    snprintf(head, sizeof head, "#version 300 es\nprecision highp float;\n%s%s", bro_glsl_ring, bro_glsl_scanlines);
    u->p_menu = bro_gl_program2(bro_glsl_fullscreen_vs, head, menu_fs_body, "peace-menu");
    u->p_send = bro_gl_program2(bro_glsl_fullscreen_vs, head, send_fs_body, "peace-sendoff");   // head has the scanlines
    u->p_quad = bro_gl_program(quad_vs, quad_fs, "peace-quad");
    u->p_glyph = bro_gl_program(quad_vs, glyph_fs, "peace-glyph");
    u->p_down = bro_gl_program(bro_glsl_fullscreen_vs, down_fs, "peace-down");
    u->p_gauss = bro_gl_program(bro_glsl_fullscreen_vs, gauss_fs, "peace-gauss");
    if (!u->p_menu || !u->p_send || !u->p_quad || !u->p_glyph || !u->p_down || !u->p_gauss) return false;
    char p[1200];
    snprintf(p, sizeof p, "%s/glyphs.png", assets_dir());
    int w = 0, h = 0;
    uint8_t *img = bro_png_read(p, &w, &h);
    if (img) {
        u->glyph_tex = bro_tex_rgba(img, w, h, true);
        free(img);
    } else
        LOGW("no glyph atlas at %s (icons off)", p);
    u->gl_ok = true;
    return true;
}

// tex = the desktop (capture or a test image); builds u->bg_tex (texture "t" up = screen up)
static void build_bg(struct ui *u, GLuint tex, int w, int h, bool bgra, bool yflip) {
    int bw = w / 6 > 8 ? w / 6 : 8, bh = h / 6 > 8 ? h / 6 : 8;
    if (!bro_fbo_make(&u->bg_a, bw, bh, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR) ||
        !bro_fbo_make(&u->bg_b, bw, bh, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR))
        return;
    glDisable(GL_BLEND);
    glBindVertexArray(saver_vao());
    glBindFramebuffer(GL_FRAMEBUFFER, u->bg_a.fb);
    glViewport(0, 0, bw, bh);
    glUseProgram(u->p_down);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform1i(glGetUniformLocation(u->p_down, "cap"), 0);
    glUniform1i(glGetUniformLocation(u->p_down, "bgra"), bgra);
    glUniform1i(glGetUniformLocation(u->p_down, "yflip"), yflip);   // uv.y = 0 at the FBO top = capture row 0
    glUniform2f(glGetUniformLocation(u->p_down, "texel"), 2.f / w, 2.f / h);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    glUseProgram(u->p_gauss);
    for (int pass = 0; pass < 2; pass++) {
        glBindFramebuffer(GL_FRAMEBUFFER, u->bg_b.fb);
        glBindTexture(GL_TEXTURE_2D, u->bg_a.tex);
        glUniform1i(glGetUniformLocation(u->p_gauss, "src"), 0);
        glUniform2f(glGetUniformLocation(u->p_gauss, "dir"), 1.4f / bw, 0);
        glDrawArrays(GL_TRIANGLES, 0, 3);
        glBindFramebuffer(GL_FRAMEBUFFER, u->bg_a.fb);
        glBindTexture(GL_TEXTURE_2D, u->bg_b.tex);
        glUniform2f(glGetUniformLocation(u->p_gauss, "dir"), 0, 1.4f / bh);
        glDrawArrays(GL_TRIANGLES, 0, 3);
    }
    bro_fbo_free(&u->bg_b);
    u->bg_tex = u->bg_a.tex;
}

// ------------------------------------------------------------------------------------------ text cache
static struct text *text_get(struct ui *u, const char *s, const char *weight, float px, bro_rgb col, float a, int maxw) {
    char key[200];
    snprintf(key, sizeof key, "%s|%s|%.1f|%.2f%.2f%.2f|%d", s, weight, px, col.r, col.g, col.b, maxw);
    for (int i = 0; i < u->ntx; i++)
        if (!strcmp(u->tx[i].key, key)) return &u->tx[i];
    if (u->ntx == 64) {   // full: drop everything (rare: output size changes)
        for (int i = 0; i < u->ntx; i++) glDeleteTextures(1, &u->tx[i].tex);
        u->ntx = 0;
    }
    char font[160];
    snprintf(font, sizeof font, "%s %s", u->deck.font, weight);
    struct text *t = &u->tx[u->ntx++];
    snprintf(t->key, sizeof t->key, "%s", key);
    uint8_t *rgba = bro_text_rgba(s, font, px, col, a, &t->w, &t->h, maxw);
    t->tex = bro_tex_rgba(rgba, t->w, t->h, false);
    free(rgba);
    return t;
}

static void quad(struct ui *u, GLuint prog, GLuint tex, float x, float y, float w, float h, float vw, float vh, float alpha,
                 float u0, float u1) {
    glUseProgram(prog);
    glUniform4f(glGetUniformLocation(prog, "rect"), x, y, w, h);
    glUniform2f(glGetUniformLocation(prog, "view"), vw, vh);
    glUniform4f(glGetUniformLocation(prog, "tc"), u0, 0, u1, 1);
    glUniform1f(glGetUniformLocation(prog, "alpha"), alpha);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform1i(glGetUniformLocation(prog, "tex"), 0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

static void text_at(struct ui *u, const char *s, const char *weight, float px, bro_rgb col, float cx, float cy, float vw,
                    float vh, float alpha, int maxw) {
    if (!s || !*s || alpha <= 0.001f) return;
    struct text *t = text_get(u, s, weight, px, col, 1, maxw);
    quad(u, u->p_quad, t->tex, roundf(cx - t->w * .5f), roundf(cy - t->h * .5f), (float)t->w, (float)t->h, vw, vh, alpha, 0, 1);
}

// ------------------------------------------------------------------------------------------ menu model
static bro_rgb rb(const struct bro_deck *d, double t) {
    t -= floor(t);
    double x = t * d->nrainbow;
    int i = (int)x;
    double f = x - i;
    f = f * f * (3 - 2 * f) * .35 + f * .65;
    bro_rgb a = d->rainbow[i % d->nrainbow], b = d->rainbow[(i + 1) % d->nrainbow];
    return (bro_rgb){(float)(a.r + (b.r - a.r) * f), (float)(a.g + (b.g - a.g) * f), (float)(a.b + (b.b - a.b) * f)};
}

static double item_angle(struct ui *u, int k) { return (double)k / (u->I.n > 0 ? u->I.n : 1); }   // turns, 0 = 12 o'clock

static double appear(struct ui *u, int k, double t) {
    if (u->plain) return 1;
    double tk = t - (0.07 + 0.045 * k);
    if (tk <= 0) return 0;
    return 1 - exp(-tk / 0.09) * cos(tk * 13.0);
}

static void spring(double *x, double *v, double target, double dt, double k, double damp) {
    for (double left = dt; left > 0; left -= 0.004) {
        double h = left < 0.004 ? left : 0.004;
        double a = k * (target - *x) - damp * *v;
        *v += a * h;
        *x += *v * h;
    }
}

static bool dial_moving(struct ui *u);
static const char *anim_why;   // debug: what keeps the menu at full rate
static bool menu_animating_(struct ui *u) {
    double t = u->now - u->t0;
    u->idle_slow = false;
    anim_why = "state";
    if (u->state == ST_CLOSING || u->state == ST_EXIT || u->state == ST_SENDOFF) return true;
    anim_why = "entrance";
    if (t < 0.75 && !u->plain) return true;
    anim_why = "hold";
    if (u->hold_ptr || u->countdown || u->hold > 0.001) return true;
    anim_why = "beam-flash";
    if (u->now - u->beam_t0 < 0.2) return true;
    anim_why = "tile-spring";
    for (int k = 0; k < u->I.n; k++) {
        int a = u->I.order[k];
        double ts = k == u->sel ? 1.14 + 0.05 * u->hold : 1.0, tg = k == u->sel ? 1.0 : 0.0;
        if (fabs(u->sc[a] - ts) > 0.002 || fabs(u->scv[a]) > 0.01 || fabs(u->gw[a] - tg) > 0.003 || fabs(u->gwv[a]) > 0.01)
            return true;
    }
    anim_why = "dial";
    if (dial_moving(u)) return true;
    anim_why = "breathing";
    if (u->fancy && u->state == ST_MENU) {   // idle: the beam breathes, the ring drifts: alive but calm, 20 fps
        u->idle_slow = true;
        return true;
    }
    anim_why = "still";
    return false;
}
static bool menu_animating(struct ui *u) {
    static const char *last;
    bool r = menu_animating_(u);
    if (anim_why != last) { LOGD("pace: %s", anim_why); last = anim_why; }
    return r;
}

static void select_item(struct ui *u, int k) {
    if (k == u->sel) return;
    if (u->sel >= 0 && u->sel < 8) u->leave_t[u->sel] = u->now;
    if (k >= 0 && k < u->I.n) LOGD("selected %s", u->I.it[u->I.order[k]].id);
    if (k >= 0 && k < 8) {
        u->pop_t[k] = u->now;
        if (u->fancy && u->now - u->t0 > 0.6) u->scv[u->I.order[k]] += 3.2;   // the entrance's spring pop, small
    }
    u->sel = k;
    if (u->held) u->held = NULL, u->banner[0] = 0;   // the question was about the other tile
    u->beam_t0 = u->now;
    u->countdown = false;
    u->hold_ptr = false;
    u->dirty = true;
}

// ------------------------------------------------------------------------------------------ the dial (round 3)
// Opt-out: `hover = "simple"` in ~/.config/hyprbro/peaceout.toml or PEACEOUT_HOVER=simple -> the round-2 hover.
bool peace_hover_fancy(void) {
    const char *e = getenv("PEACEOUT_HOVER");
    if (e && *e) return strcmp(e, "simple") != 0;
    char p[1100];
    snprintf(p, sizeof p, "%s/peaceout.toml", bro_config_dir());
    char *txt = bro_read_file(p, NULL);
    bool fancy = true;
    for (char *l = txt; l && *l; l = strchr(l, '\n') ? strchr(l, '\n') + 1 : NULL) {
        while (*l == ' ' || *l == '\t') l++;
        if (strncmp(l, "hover", 5)) continue;
        char *v = l + 5 + strspn(l + 5, " \t");
        if (*v++ != '=') continue;
        v += strspn(v, " \t");
        if (*v != '"' && *v != '\'') continue;
        char quote = *v++;
        size_t n = strcspn(v, quote == '"' ? "\"\n" : "'\n");
        if (v[n] != quote) continue;
        char *end = v + n + 1;
        end += strspn(end, " \t\r");
        if (*end && *end != '\n' && *end != '#') continue;
        if (n == 6 && !strncmp(v, "simple", n)) fancy = false;
        if (n == 4 && !strncmp(v, "dial", n)) fancy = true;
    }
    free(txt);
    return fancy;
}

static double wrapd(double a) { a -= floor(a + 0.5); return a; }   // to [-0.5, 0.5)
static double angdist(double a, double b) { return fabs(wrapd(a - b)); }

static int item_at(struct ui *u, double lx, double ly);
// pointer on the dial: the tile the LIGHT points at is the selection (nearest by beam angle, with hysteresis),
// like a rotary selector, with the tile directly under the pointer taking priority
static void dial_pick(struct ui *u) {
    if (!u->fancy || u->state != ST_MENU || !u->ptr_in || u->key_mode || u->hold_ptr || u->I.n < 1) return;
    if (u->ptr_r < 0.10 || u->ptr_r > 0.44) return;
    if (u->mo >= 0 && item_at(u, u->ptr_x, u->ptr_y) >= 0) return;   // right over a tile: that tile wins
    double a = u->ptr_ang;
    int n = u->I.n, k = ((int)floor(a * n + 0.5)) % n;
    if (k == u->sel) return;
    if (u->sel < 0 || angdist(a, item_angle(u, k)) < angdist(a, item_angle(u, u->sel)) - 0.06 / n) select_item(u, k);
}

static double dial_drift(struct ui *u) {   // idle: the ring drifts a few degrees
    return (u->now - u->last_input > 1.4) ? 0.007 * sin(2 * M_PI * (u->now - u->t0) / 9.0) : 0.0;
}

static bool tracks_pointer(const struct ui *u) {
    // Keep tracking across frame callbacks between successive pointer events.
    return u->state == ST_MENU && u->ptr_in && !u->key_mode && u->ptr_r > 0.09 &&
           u->now - u->ptr_motion_at < 0.045;
}

static double dial_target(struct ui *u) {
    double tgt = (u->sel >= 0) ? item_angle(u, u->sel) : 0;
    if (u->ptr_in && !u->key_mode && u->ptr_r > 0.09 &&
        (tracks_pointer(u) || u->mo < 0 || item_at(u, u->ptr_x, u->ptr_y) < 0))
        tgt = u->ptr_ang;
    return u->bang + wrapd(tgt - u->bang);
}

static void dial_update(struct ui *u, double dt, float S) {
    if (!u->fancy || dt <= 0) return;
    if (dt > 0.1) dt = 0.1;
    double prev = u->bang;
    double target = dial_target(u);
    if (tracks_pointer(u)) {
        u->bang = target;
        if (target != prev)
            u->bvel = fmin(2, fmax(-2, (target - prev) / dt));
        else
            u->bvel *= exp(-dt / 0.022);
    } else {
        spring(&u->bang, &u->bvel, target, dt, 230, 22);
    }
    // the ring's rainbow is dragged along by the beam and springs back (overshoot + settle)
    double drift = dial_drift(u);
    for (double left = dt; left > 0; left -= 0.004) {
        double h = left < 0.004 ? left : 0.004;
        double a = 55 * (drift - u->rrot) - 9 * u->rrotv + 4.5 * u->bvel;
        u->rrotv += a * h;
        u->rrot += u->rrotv * h;
    }
    if (u->rrot > 0.2) u->rrot = 0.2, u->rrotv = 0;
    if (u->rrot < -0.2) u->rrot = -0.2, u->rrotv = 0;
    int n = u->I.n;
    double sel_a = u->sel >= 0 ? item_angle(u, u->sel) : 0;
    double lt = 1 - bro_smooth(0.01, 0.5 / (n > 0 ? n : 1), angdist(u->bang, sel_a));
    u->lock += (lt - u->lock) * (1 - exp(-dt / 0.05));
    for (int k = 0; k < n && k < 8; k++) {
        double ak = item_angle(u, k), d0 = wrapd(prev - ak), d1 = wrapd(u->bang - ak);
        if (fabs(u->bang - prev) > 0.0001 && (d0 < 0) != (d1 < 0) &&
            fabs(d0) < 0.25 && fabs(d1) < 0.25) u->clk[k] = 1;   // the detent "click"
        u->clk[k] *= exp(-dt / 0.11);
        // the selected tile tilts toward the pointer (or along the beam's swing for keys); neighbors lean away
        double tx = 0, ty = 0, ln = 0;
        if (k == u->sel) {
            if (u->ptr_in && !u->key_mode) {
                struct bro_out *o = u->mo >= 0 ? &u->app.outs[u->mo] : NULL;
                double Ls = o ? (o->lw < o->lh ? o->lw : o->lh) : 1;
                double a2 = ak * 2 * M_PI, cxp = .295 * sin(a2), cyp = -.295 * cos(a2);
                double px = u->ptr_r * sin(u->ptr_ang * 2 * M_PI), py = -u->ptr_r * cos(u->ptr_ang * 2 * M_PI);
                tx = (px - cxp) / .061, ty = (py - cyp) / .061;
                double l = hypot(tx, ty);
                if (l > 0.9) tx *= 0.9 / l, ty *= 0.9 / l;
                tx *= 0.55, ty *= 0.55;
                (void)Ls;
            } else {
                double a2 = ak * 2 * M_PI, v = u->bvel > 0.05 ? 1 : u->bvel < -0.05 ? -1 : 0;
                tx = cos(a2) * 0.25 * v, ty = sin(a2) * 0.25 * v;
            }
        } else {
            double sp = exp(-pow(angdist(u->bang, ak) / 0.07, 2) * 0.5);
            ln = sp * (wrapd(ak - u->bang) > 0 ? 1 : -1) * 4.0 * S / 1080.0;
        }
        spring(&u->tilt[k][0], &u->tiltv[k][0], tx, dt, 260, 22);
        spring(&u->tilt[k][1], &u->tiltv[k][1], ty, dt, 260, 22);
        spring(&u->lean[k], &u->leanv[k], ln, dt, 220, 20);
    }
    dial_pick(u);
}

static bool dial_moving(struct ui *u) {
    if (!u->fancy) return false;
    if (tracks_pointer(u)) return true;
    anim_why = "dial-beam";
    if (fabs(u->bvel) > 0.002 || angdist(u->bang, dial_target(u)) > 0.0006) return true;
    // the idle drift is a slow moving target: following it is "breathing" (20 fps), not motion
    bool idle = u->now - u->last_input > 1.4;
    anim_why = "dial-ring";
    if (!idle && (fabs(u->rrotv) > 0.003 || fabs(u->rrot) > 0.002)) return true;
    if (idle && fabs(u->rrot - dial_drift(u)) > 0.01) return true;
    for (int k = 0; k < u->I.n && k < 8; k++) {
        anim_why = "dial-click/pop";
        if (u->clk[k] > 0.01 || u->now - u->pop_t[k] < 0.45 || u->now - u->leave_t[k] < 0.2) return true;
        anim_why = "dial-tilt";
        if (fabs(u->tiltv[k][0]) + fabs(u->tiltv[k][1]) + fabs(u->leanv[k]) > 0.01) return true;
    }
    return false;
}

// Restart, Soft Reset, Shut down and Log out bring the apps back. N, or a click on the line, starts fresh once.
static bool leaving(const struct ui *u) {
    const struct item *it = u->sel >= 0 && u->sel < u->I.n ? &u->I.it[u->I.order[u->sel]] : NULL;
    return u->reopen && it && !it->disabled && !u->banner[0] && (it->destructive || it->act == A_SOFT);
}

// draw the menu into the current framebuffer (w x h buffer px, scale = buffer px per logical px)
static void draw_menu(struct ui *u, int w, int h, double dt) {
    double t = u->now - u->t0;
    float S = (float)(w < h ? w : h);
    float cx = w * .5f, cy = h * .5f;
    dial_update(u, dt, S);
    // springs
    for (int k = 0; k < u->I.n; k++) {
        int a = u->I.order[k];
        double ts = k == u->sel ? 1.14 + 0.05 * u->hold : 1.0, tg = k == u->sel ? 1.0 : 0.0;
        if (u->plain) u->sc[a] = ts, u->gw[a] = tg;
        else {
            spring(&u->sc[a], &u->scv[a], ts, dt, 520, 26);
            spring(&u->gw[a], &u->gwv[a], tg, dt, 700, 48);
        }
    }
    float alpha = 1;
    if (u->state == ST_EXIT) alpha = 1 - (float)bro_smooth(0, 0.14, u->now - u->exit_t0);
    float scrim = u->plain ? 1 : (float)bro_smooth(0, 0.16, t);
    float sweep = u->plain ? 1 : (float)bro_smooth(0.03, 0.36, t);
    float orbit = (float)bro_smooth(0.12, 0.5, t);
    float beam = (float)bro_smooth(0, 0.12, u->now - u->beam_t0);
    float pucks_a = u->state == ST_CLOSING ? 1 - (float)bro_smooth(0, 0.25, u->now - u->close_t0) : 1;
    float Ro = .295f * S, rp = .061f * S;
    float pos[16], rad[8], glow[8], app[8], hue[24];
    for (int k = 0; k < u->I.n && k < 8; k++) {
        int a = u->I.order[k];
        double ang = item_angle(u, k) * 2 * M_PI;
        double ap = appear(u, k, t) * pucks_a;
        float rr = Ro * (float)(0.86 + 0.14 * fmin(ap, 1.0));
        pos[k * 2] = rr * (float)sin(ang);
        pos[k * 2 + 1] = -rr * (float)cos(ang);
        if (u->fancy && k < 8) {   // neighbors lean away from the beam (tangentially)
            pos[k * 2] += (float)(u->lean[k] * cos(ang));
            pos[k * 2 + 1] += (float)(u->lean[k] * sin(ang));
        }
        rad[k] = rp * (float)u->sc[a] * (float)(0.55 + 0.45 * ap);
        glow[k] = (float)fmax(0, u->gw[a]) * (u->state == ST_CLOSING ? 0 : 1);
        app[k] = (float)ap;
        if (u->I.it[a].disabled) {
            glow[k] = 0;
            app[k] *= .28f;
        }
        bro_rgb c = rb(&u->deck, item_angle(u, k));
        hue[k * 3] = c.r, hue[k * 3 + 1] = c.g, hue[k * 3 + 2] = c.b;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, u->target_fb);   // never trust what is bound (build_bg binds FBOs)
    glViewport(0, 0, w, h);
    glClearColor(0, 0, 0, 0);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_BLEND);
    GLuint P = u->p_menu;
    glUseProgram(P);
    bro_gl_ring_uniforms(P, &u->deck);
    glUniform2f(glGetUniformLocation(P, "res"), (float)w, (float)h);
    glUniform2f(glGetUniformLocation(P, "C"), cx, cy);
    glUniform1f(glGetUniformLocation(P, "S"), S);
    glUniform1f(glGetUniformLocation(P, "scrim"), scrim);
    glUniform1f(glGetUniformLocation(P, "sweep"), sweep);
    glUniform1f(glGetUniformLocation(P, "ringa"), 1);
    glUniform1f(glGetUniformLocation(P, "hold"), (float)fmin(u->hold, 1.0));
    glUniform1f(glGetUniformLocation(P, "alpha"), alpha);
    glUniform1f(glGetUniformLocation(P, "orbit"), orbit * pucks_a);
    glUniform1f(glGetUniformLocation(P, "beam"), u->sel >= 0 && pucks_a > 0.5 ? beam : 0);
    glUniform1f(glGetUniformLocation(P, "busy"), u->state == ST_CLOSING ? (float)bro_smooth(0, 0.2, u->now - u->close_t0) : 0);
    glUniform1f(glGetUniformLocation(P, "t"), (float)t);
    glUniform1i(glGetUniformLocation(P, "n"), u->I.n);
    const struct item *selected = u->sel >= 0 && u->sel < u->I.n ? &u->I.it[u->I.order[u->sel]] : NULL;
    glUniform1i(glGetUniformLocation(P, "sel"), selected && selected->disabled ? -1 : u->sel);
    glUniform2fv(glGetUniformLocation(P, "pos"), 8, pos);
    glUniform1fv(glGetUniformLocation(P, "rad"), 8, rad);
    glUniform1fv(glGetUniformLocation(P, "glow"), 8, glow);
    glUniform1fv(glGetUniformLocation(P, "app"), 8, app);
    glUniform3fv(glGetUniformLocation(P, "hue"), 8, hue);
    glUniform1i(glGetUniformLocation(P, "plain"), u->plain);
    glUniform1i(glGetUniformLocation(P, "has_bg"), u->bg_tex != 0);
    glUniform1f(glGetUniformLocation(P, "scan"), u->plain ? 0.f : 1.f - (float)bro_smooth(0, 0.75, t));
    glUniform1f(glGetUniformLocation(P, "sp"), u->cur_scale > 0 ? u->cur_scale : 1.f);
    {
        float clk[8] = {0}, popt[8], leavet[8], spill[8] = {0}, tilt[16] = {0};
        double breath = (u->now - u->last_input > 1.4 && !dial_moving(u)) ? 0.90 + 0.10 * sin(2 * M_PI * t / 3.0) : 1.0;
        for (int k = 0; k < 8; k++) {
            popt[k] = (float)fmin(u->now - u->pop_t[k], 9.0);
            leavet[k] = (float)fmin(u->now - u->leave_t[k], 9.0);
            if (k < u->I.n) {
                clk[k] = (float)u->clk[k];
                spill[k] = k == u->sel ? 0.f : (float)exp(-pow(angdist(u->bang, item_angle(u, k)) / 0.07, 2) * 0.5);
                tilt[k * 2] = (float)u->tilt[k][0], tilt[k * 2 + 1] = (float)u->tilt[k][1];
            }
        }
        glUniform1i(glGetUniformLocation(P, "fancy"), u->fancy && !u->plain && pucks_a > 0.5);
        glUniform1f(glGetUniformLocation(P, "bang"), (float)(u->bang - floor(u->bang)));
        glUniform1f(glGetUniformLocation(P, "block"), (float)u->lock);
        glUniform1f(glGetUniformLocation(P, "bvel"), (float)u->bvel);
        glUniform1f(glGetUniformLocation(P, "brot"), (float)u->rrot);
        glUniform1f(glGetUniformLocation(P, "breath"), (float)breath);
        glUniform1fv(glGetUniformLocation(P, "clk"), 8, clk);
        glUniform1fv(glGetUniformLocation(P, "popt"), 8, popt);
        glUniform1fv(glGetUniformLocation(P, "leavet"), 8, leavet);
        glUniform1fv(glGetUniformLocation(P, "spill"), 8, spill);
        glUniform2fv(glGetUniformLocation(P, "tilt"), 8, tilt);
        float t8[8] = {0};
        for (int k = 0; k < u->I.n && k < 8; k++) t8[k] = (float)item_angle(u, k);
        glUniform1fv(glGetUniformLocation(P, "tang8"), 8, t8);
    }
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, u->bg_tex);
    glUniform1i(glGetUniformLocation(P, "bgt"), 1);
    glActiveTexture(GL_TEXTURE0);
    glBindVertexArray(saver_vao());
    glDrawArrays(GL_TRIANGLES, 0, 3);

    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    // glyphs
    if (u->glyph_tex) {
        for (int k = 0; k < u->I.n; k++) {
            int a = u->I.order[k];
            float gs = rad[k] * 1.08f;
            float gx = cx + pos[k * 2] - gs * .5f, gy = cy + pos[k * 2 + 1] - gs * .5f;
            glUseProgram(u->p_glyph);
            bro_rgb main_c = u->deck.fg;
            float g = glow[k];
            glUniform3f(glGetUniformLocation(u->p_glyph, "main_c"), main_c.r * (0.8f + 0.2f * g), main_c.g * (0.8f + 0.2f * g),
                        main_c.b * (0.8f + 0.2f * g));
            glUniform3f(glGetUniformLocation(u->p_glyph, "acc_c"), hue[k * 3], hue[k * 3 + 1], hue[k * 3 + 2]);
            int cell = u->I.it[a].glyph;
            glUniform1f(glGetUniformLocation(u->p_glyph, "bias"), 0.f);
            if (u->fancy && k == u->sel && g > 0.05f) {
                // the icon under the beam gets the white-hot core treatment: a soft halo in its hue, then a hot core
                float hot = g * (float)(0.35 + 0.65 * u->lock);
                glUniform3f(glGetUniformLocation(u->p_glyph, "main_c"), hue[k * 3], hue[k * 3 + 1], hue[k * 3 + 2]);
                glUniform1f(glGetUniformLocation(u->p_glyph, "bias"), 2.6f);
                float hs = gs * 1.5f;
                quad(u, u->p_glyph, u->glyph_tex, cx + pos[k * 2] - hs * .5f, cy + pos[k * 2 + 1] - hs * .5f, hs, hs, (float)w,
                     (float)h, alpha * 0.55f * hot, cell / 9.f, (cell + 1) / 9.f);
                glUniform1f(glGetUniformLocation(u->p_glyph, "bias"), 0.f);
                float wv = 1.0f + 0.25f * hot;
                glUniform3f(glGetUniformLocation(u->p_glyph, "main_c"), main_c.r + (wv - main_c.r) * hot, main_c.g + (wv - main_c.g) * hot,
                            main_c.b + (wv - main_c.b) * hot);
            }
            quad(u, u->p_glyph, u->glyph_tex, gx, gy, gs, gs, (float)w, (float)h, alpha * fminf(app[k], 1) * (0.72f + 0.28f * g),
                 cell / 9.f, (cell + 1) / 9.f);
        }
    }
    // text
    float ta = alpha * (u->plain ? 1 : (float)bro_smooth(0.12, 0.3, t));
    if (u->state == ST_CLOSING) {
        char sub[96];
        int nw = hypr_windows(NULL, 0);
        snprintf(sub, sizeof sub, nw > 0 ? "closing %d app%s" : "all clear", nw, nw == 1 ? "" : "s");
        text_at(u, "Wrapping up", "Bold", .036f * S, u->deck.fg, cx, cy - .012f * S, (float)w, (float)h, ta, (int)(.28f * S));
        text_at(u, sub, "Medium", .017f * S, u->deck.muted, cx, cy + .028f * S, (float)w, (float)h, ta, (int)(.28f * S));
    } else if (u->sel >= 0 && u->sel < u->I.n) {
        const struct item *it = &u->I.it[u->I.order[u->sel]];
        text_at(u, it->bro, "Bold", .036f * S, u->deck.fg, cx, cy - .012f * S, (float)w, (float)h, ta, (int)(.28f * S));
        char sub[160];
        if (u->countdown) snprintf(sub, sizeof sub, "%s in %.0f… Enter = now", it->plain, ceil((1 - u->hold) * u->o->countdown_s));
        else if (u->hold_ptr) snprintf(sub, sizeof sub, "%s - keep holding", it->plain);
        else if (!u->key_mode && it->destructive && !it->disabled) snprintf(sub, sizeof sub, "Hold to confirm");
        else if (it->act == A_SOFT) snprintf(sub, sizeof sub, "A faster restart");
        else snprintf(sub, sizeof sub, "%s", it->plain);
        text_at(u, sub, "Medium", .017f * S, u->deck.muted, cx, cy + .030f * S, (float)w, (float)h, ta, (int)(.28f * S));
    }
    // keycaps next to the pucks (outside the orbit)
    for (int k = 0; k < u->I.n; k++) {
        const struct item *it = &u->I.it[u->I.order[k]];
        char kc[4] = {(char)(it->key - 32), 0};
        double ang = item_angle(u, k) * 2 * M_PI;
        float kr = Ro + rp * 1.6f;
        text_at(u, kc, "Bold", .016f * S, (bro_rgb){hue[k * 3], hue[k * 3 + 1], hue[k * 3 + 2]}, cx + kr * (float)sin(ang),
                cy - kr * (float)cos(ang), (float)w, (float)h, ta * fminf(app[k], 1) * (0.55f + 0.45f * glow[k]), 0);
    }
    // warnings / holdout banner (top), state + hints (bottom)
    const char *warn = u->banner[0] ? u->banner : (u->sel >= 0 && u->sel < u->I.n ? u->I.it[u->I.order[u->sel]].warn : "");
    bool soft = selected && selected->act == A_SOFT && !u->banner[0];
    if (soft && !selected->disabled) {
        text_at(u, "Your open apps will close.", "Medium", .019f * S,
                u->deck.warn, cx, (warn[0] ? .049f : .064f) * h, w, h, ta, (int)(w * .9f));
        if (warn[0]) text_at(u, warn, "Medium", .016f * S,
                             u->deck.fg, cx, .078f * h, w, h, ta, (int)(w * .9f));
    } else if (warn[0]) {
        char wl[320];
        snprintf(wl, sizeof wl, "\xe2\x9a\xa0  %s", warn);
        text_at(u, wl, "Medium", .017f * S, u->deck.warn, cx, .07f * h, (float)w, (float)h, ta, (int)(w * .9f));
    }
    char st[200];
    bool back = leaving(u);
    if (back) snprintf(st, sizeof st, "%s%s", soft ? "Wi-Fi drops for a few seconds. " : "",
                       u->fresh ? "Starting fresh next time. N brings your apps back." : "Your apps come back. N starts fresh.");
    else if (soft && !selected->disabled) snprintf(st, sizeof st, "Wi-Fi drops for a few seconds.");
    else peace_state_line(st, sizeof st);
    text_at(u, st, "Medium", (back ? .016f : .0145f) * S, back ? u->deck.fg : u->deck.muted, cx, h - .036f * S, (float)w, (float)h,
            ta * .9f, (int)(w * .9f));
    char hints[400];
    size_t o = 0;
    for (int k = 0; k < u->I.n && o < sizeof hints - 64; k++) {
        const struct item *it = &u->I.it[u->I.order[k]];
        o += (size_t)snprintf(hints + o, sizeof hints - o, "%s%c %s", k ? "   " : "", it->key - 32, it->plain);
    }
    snprintf(hints + o, sizeof hints - o, "   Esc stay");
    text_at(u, hints, "Medium", .016f * S, u->deck.fg, cx, h - .068f * S, (float)w, (float)h, ta * .86f, (int)(w * .95f));
    glDisable(GL_BLEND);
}

// ------------------------------------------------------------------------------------------ send-off
static double boot_minus_mono(void) {   // grows by the time spent suspended
    struct timespec b, m;
    clock_gettime(CLOCK_BOOTTIME, &b);
    clock_gettime(CLOCK_MONOTONIC, &m);
    return (double)(b.tv_sec - m.tv_sec) + (b.tv_nsec - m.tv_nsec) * 1e-9;
}

// Drop In's keyframe word: hooks/deck renders brandart.keyframe_text() for the boot panel's short side into
// $HYPRBRO_STATE/dropin/wordmark.pgm (8-bit coverage, the halo included) and names it in entrance.conf; the
// entrance, the splash and the greeter all show that word in the ring, so the send-off's last frame does too.
// No Drop In (or no wordmark): the bare ring, as before (nothing with the word follows then).
static char *pgm_tok(char **c, char *end) {
    for (;;) {
        while (*c < end && (**c == ' ' || **c == '\n' || **c == '\r' || **c == '\t')) (*c)++;
        if (*c < end && **c == '#') {
            while (*c < end && **c != '\n') (*c)++;
            continue;
        }
        return *c < end ? *c : NULL;
    }
}
static void load_wordmark(struct ui *u) {
    if (u->wm_tried) return;
    u->wm_tried = true;
    char conf[1100], path[1024] = "";
    double ref = 0;
    snprintf(conf, sizeof conf, "%s/dropin/entrance.conf", bro_state_dir());
    char *txt = bro_read_file(conf, NULL);
    for (char *l = txt; l && *l;) {
        char *nl = strchr(l, '\n');
        if (nl) *nl = 0;
        if (!strncmp(l, "wordmark=", 9)) snprintf(path, sizeof path, "%s", l + 9);
        else if (!strncmp(l, "wordmark_ref=", 13)) ref = atof(l + 13);
        l = nl ? nl + 1 : NULL;
    }
    free(txt);
    if (!path[0] || ref <= 0) {
        LOGI("no Drop In wordmark (%s): the send-off ends on the bare ring", conf);
        return;
    }
    size_t len = 0;
    char *pgm = bro_read_file(path, &len), *c = pgm, *end = pgm + len;
    int v[3] = {0, 0, 0};
    bool ok = pgm && len > 2 && pgm[0] == 'P' && pgm[1] == '5';
    if (ok) c += 2;
    for (int i = 0; ok && i < 3; i++) {
        char *t = pgm_tok(&c, end);
        if (!t) ok = false;
        else v[i] = (int)strtol(t, &c, 10);
    }
    if (ok) c++;   // the single whitespace before the raster
    ok = ok && v[0] > 0 && v[1] > 0 && v[0] < 8192 && v[1] < 8192 && v[2] == 255 && end - c >= (long)v[0] * v[1];
    if (!ok) {
        LOGW("Drop In's wordmark %s is not an 8-bit PGM: the send-off ends on the bare ring", path);
        free(pgm);
        return;
    }
    glGenTextures(1, &u->wm_tex);
    glBindTexture(GL_TEXTURE_2D, u->wm_tex);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, v[0], v[1], 0, GL_RED, GL_UNSIGNED_BYTE, c);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    // sampled exactly like Drop In's entrance (bilinear, scaled by S / wordmark_ref): 1:1 on the boot panel
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    u->wm_w = v[0];
    u->wm_h = v[1];
    u->wm_ref = (float)ref;
    free(pgm);
    LOGI("Drop In's wordmark: %dx%d, rendered for a %.0f px short side", v[0], v[1], ref);
}

static double send_len(struct ui *u) { return u->level == BRO_CHILL ? 0.7 : 1.15; }

static void draw_sendoff(struct ui *u, int i, int w, int h, double ts, float sp) {
    // ts: send-off time in "full-send seconds" (chill plays it faster)
    glBindFramebuffer(GL_FRAMEBUFFER, u->target_fb);
    glViewport(0, 0, w, h);
    glDisable(GL_BLEND);
    GLuint P = u->p_send;
    glUseProgram(P);
    bro_gl_ring_uniforms(P, &u->deck);
    glUniform2f(glGetUniformLocation(P, "res"), (float)w, (float)h);
    glUniform1f(glGetUniformLocation(P, "t"), (float)ts);
    glUniform1f(glGetUniformLocation(P, "sp"), sp);
    bool sleep = u->act && u->act->act == A_SLEEP;
    glUniform1i(glGetUniformLocation(P, "fadeout"), sleep);
    if (!sleep) load_wordmark(u);
    glUniform1i(glGetUniformLocation(P, "wm_on"), !sleep && u->wm_tex != 0);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, u->wm_tex);
    glUniform1i(glGetUniformLocation(P, "wm"), 1);
    glUniform2f(glGetUniformLocation(P, "wm_px"), (float)u->wm_w, (float)u->wm_h);
    glUniform1f(glGetUniformLocation(P, "wm_ref"), u->wm_ref > 0 ? u->wm_ref : 1.f);
    glUniform3f(glGetUniformLocation(P, "wfg"), u->deck.fg.r, u->deck.fg.g, u->deck.fg.b);
    // Bouncer's CRT glow color (bouncer/README "House style"): mix((0.62, 0.80, 1.0), deck accent, 0.25)
    glUniform3f(glGetUniformLocation(P, "glowc"), .62f * .75f + u->deck.accent.r * .25f, .80f * .75f + u->deck.accent.g * .25f,
                1.0f * .75f + u->deck.accent.b * .25f);
    bool has = u->cap_tex[i] != 0 && ts < 0.3;
    glUniform1i(glGetUniformLocation(P, "has_cap"), has);
    glUniform1i(glGetUniformLocation(P, "cap_bgra"), u->cap_bgra[i]);
    glUniform1i(glGetUniformLocation(P, "cap_yflip"), u->cap_yflip[i]);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, has ? u->cap_tex[i] : 0);
    glUniform1i(glGetUniformLocation(P, "cap"), 0);
    glBindVertexArray(saver_vao());
    glDrawArrays(GL_TRIANGLES, 0, 3);
    // Plymouth's message: muted, 0.0125*S, centered at H - 0.075*S (dropin/plymouth/hyprbro.script.in).
    // Sleep has no ring and no Plymouth after it: its line sits where the dot went out, a touch larger.
    if (u->act && u->act->msg[0] && ts > (sleep ? 0.5 : 0.85)) {
        float S = (float)(w < h ? w : h);
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        if (sleep)
            text_at(u, u->act->msg, "Regular", fmaxf(11, .016f * S), u->deck.muted, w * .5f, h * .5f + .05f * S, (float)w,
                    (float)h, (float)bro_smooth(0.5, 0.75, ts), 0);
        else
            text_at(u, u->act->msg, "Regular", fmaxf(10, .0125f * S), u->deck.muted, w * .5f, h - .075f * S, (float)w,
                    (float)h, (float)bro_smooth(0.85, 1.1, ts), 0);
        glDisable(GL_BLEND);
    }
}

// ------------------------------------------------------------------------------------------ wayland side
static void destroy_out(struct ui *u, int i) {
    struct bro_out *o = &u->app.outs[i];
    if (o->surf) bro_surface_destroy(&u->app, o);
}

static void on_key(struct bro_app *a, uint32_t sym, uint32_t cp, bool pressed, uint32_t mods, void *ud);
static void on_ptr(struct bro_app *a, enum bro_ptr_ev ev, struct bro_out *o, double x, double y, uint32_t b, bool pr, void *ud);
static int item_at(struct ui *u, double lx, double ly);

static void start_exit(struct ui *u) {
    if (u->state == ST_EXIT) return;
    u->state = ST_EXIT;
    u->exit_t0 = u->now;
    u->dirty = true;
}

static void confirm(struct ui *u);

static void activate(struct ui *u, int k, bool from_key) {
    if (k < 0 || k >= u->I.n) return;
    const struct item *it = &u->I.it[u->I.order[k]];
    select_item(u, k);
    if (it->disabled) return;
    if (!it->destructive) {
        u->act = it;
        confirm(u);
        return;
    }
    if (from_key) {
        if (u->countdown) {
            u->hold = 1;
            confirm(u);
        } else {
            u->countdown = true;
            u->hold = 0;
            u->holdv = 0;
        }
    }
    u->dirty = true;
}

static int item_at(struct ui *u, double lx, double ly) {
    struct bro_out *o = &u->app.outs[u->mo];
    double S = o->lw < o->lh ? o->lw : o->lh;
    double cx = o->lw * .5, cy = o->lh * .5;
    for (int k = 0; k < u->I.n; k++) {
        double ang = item_angle(u, k) * 2 * M_PI;
        double px = cx + .295 * S * sin(ang), py = cy - .295 * S * cos(ang);
        if (hypot(lx - px, ly - py) < .061 * S * 1.25) return k;
    }
    return -1;
}

static void on_ptr(struct bro_app *a, enum bro_ptr_ev ev, struct bro_out *o, double x, double y, uint32_t b, bool pr, void *ud) {
    struct ui *u = ud;
    if (u->state != ST_MENU || !o || o->index != u->mo) return;
    if (ev == BRO_PTR_LEAVE) {
        u->ptr_in = false;
        u->dirty = true;
        return;
    }
    if (ev == BRO_PTR_MOTION || ev == BRO_PTR_ENTER) {
        u->ptr_x = x, u->ptr_y = y;
        struct bro_out *mo = &u->app.outs[u->mo];
        double Ls = mo->lw < mo->lh ? mo->lw : mo->lh, dx = x - mo->lw * .5, dy = y - mo->lh * .5;
        if (Ls > 0) {
            u->ptr_ang = atan2(dx, -dy) / (2 * M_PI);
            u->ptr_ang -= floor(u->ptr_ang);
            u->ptr_r = hypot(dx, dy) / Ls;
        }
        if (ev == BRO_PTR_MOTION) u->key_mode = false, u->last_input = u->ptr_motion_at = bro_now();
        u->ptr_in = true;
        u->dirty = true;
        int k = item_at(u, x, y);
        if (k >= 0 && !u->hold_ptr) select_item(u, k);
        else dial_pick(u);
    } else if (ev == BRO_PTR_BUTTON && b == BTN_LEFT) {
        int k = item_at(u, u->ptr_x, u->ptr_y);
        if (pr) {
            u->ptr_down = true;
            u->ptr_item = k;
            if (k < 0) {
                struct bro_out *mo = &u->app.outs[u->mo];
                double Ls = mo->lw < mo->lh ? mo->lw : mo->lh;
                if (leaving(u) && fabs(u->ptr_y - (mo->lh - .036 * Ls)) < .016 * Ls && fabs(u->ptr_x - mo->lw * .5) < .32 * Ls) {
                    u->fresh = !u->fresh;
                    return;
                }
                start_exit(u);   // click on the glass = stay
                return;
            }
            select_item(u, k);
            if (u->I.it[u->I.order[k]].destructive && !u->I.it[u->I.order[k]].disabled) {
                u->hold_ptr = true;
                u->countdown = false;
            }
        } else {
            u->ptr_down = false;
            if (u->hold_ptr) {
                LOGD("released at hold %.2f", u->hold);
                u->hold_ptr = false;   // released early: the charge drains back
            } else if (k >= 0 && k == u->ptr_item)
                activate(u, k, false);
        }
        u->dirty = true;
    } else if (ev == BRO_PTR_BUTTON && b == BTN_RIGHT && pr)
        start_exit(u);
}

static void on_key(struct bro_app *a, uint32_t sym, uint32_t cp, bool pressed, uint32_t mods, void *ud) {
    struct ui *u = ud;
    if (pressed && u->state == ST_CLOSING && sym == XKB_KEY_Escape) {   // the menu still says "Esc stay"
        LOGI("stay: Esc while the apps were closing");
        peace_freeze(false);
        start_exit(u);
        return;
    }
    if (!pressed || u->state != ST_MENU) return;
    u->dirty = true;
    u->key_mode = true;   // keys drive the same beam/rotation as the pointer
    u->last_input = u->now;
    if (sym == XKB_KEY_Escape) {
        if (u->countdown || u->hold_ptr) {
            u->countdown = u->hold_ptr = false;
            return;
        }
        start_exit(u);
        return;
    }
    int n = u->I.n;
    if (sym == XKB_KEY_Right || sym == XKB_KEY_Down || sym == XKB_KEY_Tab) {
        select_item(u, (u->sel + 1 + n) % n);
        return;
    }
    if (sym == XKB_KEY_Left || sym == XKB_KEY_Up || sym == XKB_KEY_ISO_Left_Tab) {
        select_item(u, (u->sel - 1 + n) % n);
        return;
    }
    if (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter || sym == XKB_KEY_space) {
        activate(u, u->sel, true);
        return;
    }
    if (cp >= '1' && cp <= '9' && (int)(cp - '1') < n) {
        activate(u, (int)(cp - '1'), true);
        return;
    }
    if (cp >= 'A' && cp <= 'Z') cp += 32;
    if (sym == XKB_KEY_d) cp = 'p';   // "down" also means shut down
    if (cp == 'n' && leaving(u)) {
        u->fresh = !u->fresh;
        return;
    }
    for (int k = 0; k < n; k++)
        if (u->I.it[u->I.order[k]].key == (char)cp) {
            if (k == u->sel && u->countdown) {
                u->hold = 1;
                confirm(u);
            } else
                activate(u, k, true);
            return;
        }
}

static void notify(const char *msg) {
    char req[512], rep[128];
    snprintf(req, sizeof req, "notify 1 6000 rgb(ffdf44) %s", msg);
    if (hypr_request(req, rep, sizeof rep) < 0) LOGW("%s", msg);
}

// logind turns down a blocked action outright, whoever asks. Name the app that blocks it.
static void refused(const struct item *it) {
    const char *msg = it->warn[0] ? it->warn : "Peace Out: the system refused - nothing happened";
    LOGI("refused %s: %s", it->id, msg);
    notify(msg);
}

// An app blocks this one. Say which, and ask once.
static void ask_anyway(struct ui *u, const struct item *it) {
    u->held = it;
    u->act = NULL;   // the next pick may be another tile
    u->hold = 0;
    snprintf(u->banner, sizeof u->banner, "%.200s. Confirm again to %s anyway.", it->warn,
             it->act == A_SLEEP ? "sleep" : it->act == A_SHUTDOWN ? "shut down" : "restart");
    LOGI("asking about %s: %s", it->id, u->banner);
    u->dirty = true;
}

// logind may ask for a password now, so the menu gets out of the way first (keyboard focus!).
static void act_directly(struct ui *u, bool force) {
    if (u->mo >= 0) destroy_out(u, u->mo);
    wl_display_flush(u->app.dpy);
    u->rc = peace_run_action(u->act, force) == 0 ? 0 : 1;
    if (u->rc && (u->act->destructive || u->act->act == A_SLEEP) && u->act->act != A_SOFT) refused(u->act);
    u->state = ST_DONE;
}

// map the send-off overlays (first frame = the capture) and start the clock + the watchdog
static void begin_sendoff(struct ui *u) {
    struct bro_app *a = &u->app;
    u->state = ST_SENDOFF;
    if (u->pidfile[0]) unlink(u->pidfile), u->pidfile[0] = 0;   // a send-off is not canceled by bail
    bool anim = !u->o->no_anim && !u->plain && u->level != BRO_LOCKEDIN;
    if (!anim) {
        LOGI("%s (no send-off: %s)", u->act->id, u->plain ? "bailed" : u->level == BRO_LOCKEDIN ? "locked-in" : "--no-anim");
        if (u->mo >= 0) destroy_out(u, u->mo);
        wl_display_flush(a->dpy);
        u->rc = peace_run_action(u->act, u->forced) == 0 ? 0 : 1;
        if (u->rc) notify("Peace Out: the system said no (see the log)");
        u->state = ST_DONE;
        return;
    }
    u->send_len = send_len(u);
    u->action_at = u->send_len + 0.12;
    u->wd_fd = -1;
    if (!u->render_mode) watchdog_start(u->act, u->action_at + 3.0, &u->wd_fd);
    int n = bro_capture_all(a, 300);
    LOGI("send-off for %s: captured %d/%d outputs", u->act->id, n, a->nouts);
    for (int i = 0; i < a->nouts; i++) {
        struct bro_out *o = &a->outs[i];
        if (o->closed) continue;
        if (i == u->mo) destroy_out(u, i);   // replaced below by a send-off surface (same first frame)
        bro_layer_create(a, o, PEACE_NS_SENDOFF, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, BRO_KBD_NONE, false);
        o->rscale = 1;
    }
    u->mo = -1;
    wl_display_roundtrip(a->dpy);
    u->send_t0 = -1;   // starts at the first presented frame
}

// Studio's page: the pick plays its send-off (the lock has none) and the menu comes back.
static void show_again(struct ui *u) {
    u->state = ST_MENU;
    u->t0 = u->last_input = u->now;
    u->hold = u->holdv = 0;
    u->hold_ptr = u->countdown = u->ptr_down = false;
    u->act = NULL;
    u->dirty = true;
}
static void show_pick(struct ui *u) {
    u->countdown = u->hold_ptr = false;
    if (!u->act->destructive && u->act->act != A_SLEEP) {
        start_exit(u);
        return;
    }
    u->send_len = send_len(u);
    u->send_t0 = -1;
    u->state = ST_SENDOFF;
}
// The page's own pointer goes round the dial until a real one arrives.
static void show_ptr(struct bro_app *a, enum bro_ptr_ev ev, struct bro_out *o, double x, double y, uint32_t b, bool pr, void *ud) {
    struct ui *u = ud;
    u->ptr_real = ev != BRO_PTR_LEAVE;
    on_ptr(a, ev, o, x, y, b, pr, ud);
}
static void show_sweep(struct ui *u) {
    struct bro_out *o = &u->app.outs[u->mo];
    if (u->ptr_real || u->key_mode || u->state != ST_MENU || u->now - u->t0 < 0.8 || o->lw <= 0) return;
    double turn = fmod((u->now - u->t0 - 0.8) / 9, 1) * 2 * M_PI, r = .295 * (o->lw < o->lh ? o->lw : o->lh);
    on_ptr(&u->app, BRO_PTR_MOTION, o, o->lw * .5 + r * sin(turn), o->lh * .5 - r * cos(turn), 0, false, u);
}
// Hears what Studio shows. False once the page is gone.
static bool show_follow(struct ui *u) {
    char key[64], value[64];
    int heard = bro_follow_read(key, sizeof key, value, sizeof value);
    if (heard > 0) {
        bool fancy = value[0] && !strcmp(key, "peaceout.hover") ? strcmp(value, "simple") != 0 : peace_hover_fancy();
        if (fancy != u->fancy) {
            u->fancy = fancy;
            memset(u->lean, 0, sizeof u->lean);
            memset(u->tilt, 0, sizeof u->tilt);
            u->dirty = true;
        }
    }
    return heard >= 0;
}

// Nothing is left open. If the app that held this back went with the rest, it is an ordinary send-off.
static void apps_closed(struct ui *u) {
    if (item_held(u->act)) {
        item_recheck(&u->I, u->act->act);
        bool held = item_held(u->act);
        if (held || strcmp(u->act->can, "yes")) {
            LOGI("%s is %s: asking the system directly", u->act->id, held ? "still held" : u->act->can);
            act_directly(u, held);
            return;
        }
    }
    begin_sendoff(u);
}

static void confirm(struct ui *u) {
    const struct item *it = u->I.n > 0 && u->sel >= 0 ? &u->I.it[u->I.order[u->sel]] : NULL;
    // A direct request already has a target. Never replace it with the
    // highlighted tile, even if a future menu layout omits that action.
    if (!u->o->only_action && (!u->act || u->act->destructive)) u->act = it;
    if (!u->act || u->act->disabled) return;
    u->countdown = u->hold_ptr = false;
    LOGI("%s: %s", peace_show_only ? "shown" : "confirmed", u->act->id);
    if (peace_show_only) {
        show_pick(u);
        return;
    }
    bool held = item_held(u->act);
    if (held && u->held != u->act && !u->o->force) {
        ask_anyway(u, u->act);
        return;
    }
    if (u->act->act == A_SLEEP && !strcmp(u->act->can, "yes") && !held) {
        // sleep: the screens switch off with "sweet dreams, BrOS." (no apps closed), then Suspend; the overlay
        // stays black until the machine is asleep and steps aside on resume (the lock is up by then)
        begin_sendoff(u);
        return;
    }
    if (u->reopen && (u->act->destructive || u->act->act == A_SOFT)) peace_start_fresh(u->fresh);
    if (!u->act->destructive || u->act->act == A_SOFT) {
        act_directly(u, held);   // lock / sleep / soft restart
        return;
    }
    peace_freeze(true);
    // needs authentication: no show - polkit may need the keyboard
    if (!held && strcmp(u->act->can, "yes")) {
        LOGI("%s is %s: asking the system directly", u->act->id, u->act->can);
        act_directly(u, u->forced);
        return;
    }
    int nw = u->o->close_apps && !u->forced ? hypr_windows(NULL, 0) : 0;
    if (nw > 0) {
        LOGI("asking %d window(s) to close", nw);
        hypr_close_all();
        u->state = ST_CLOSING;
        u->close_t0 = u->now;
        u->last_poll = u->now;
        return;
    }
    apps_closed(u);
}

// ------------------------------------------------------------------------------------------ main loop
// The opaque region is committed with the same buffer (it is pending state until eglSwapBuffers commits).
// Compositor-side culls (Hyprland's, pacer's covered_cull) trust it: it must never claim more than the frame.
static void set_opaque(struct ui *u, struct bro_out *o, int i, bool on) {
    if (u->opaque_now[i] == on) return;
    bro_out_set_opaque(&u->app, o, on);
    u->opaque_now[i] = on;
}

static void render_frame(struct ui *u, struct bro_out *o, int i, double dt) {
    if (!bro_out_begin(&u->app, o)) return;
    double g0 = bro_now();
    bool had = u->gl_ok;
    if (!gl_setup(u)) {
        u->state = ST_DONE;
        u->rc = 1;
        return;
    }
    if (!had) LOGD("GL setup %.0f ms", (bro_now() - g0) * 1000);
    if (u->state == ST_SENDOFF) {
        if (peace_show_only && u->send_t0 < 0) {   // no screen to capture: the menu's own last frame collapses
            draw_menu(u, o->bw, o->bh, dt);
            if (!u->cap_tex[i]) glGenTextures(1, &u->cap_tex[i]);
            glBindTexture(GL_TEXTURE_2D, u->cap_tex[i]);
            glCopyTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 0, 0, o->bw, o->bh, 0);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
            u->cap_yflip[i] = true;
        }
        if (!u->cap_tex[i] && o->cap.ready) {
            u->cap_tex[i] = bro_capture_texture(&o->cap, &u->cap_bgra[i], &u->cap_yflip[i]);
            bro_capture_free(&o->cap);
        }
        double ts = u->send_t0 < 0 ? 0 : (u->now - u->send_t0) * (1.15 / u->send_len);
        float sp = (float)(o->bw / (double)(o->lw > 0 ? o->lw : 1));
        draw_sendoff(u, i, o->bw, o->bh, ts, sp);
        set_opaque(u, o, i, true);   // every send-off frame is opaque (the capture, then the keyframe)
    } else {
        if (!u->bg_tex && o->cap.ready) {
            LOGD("desktop captured %.0f ms after start", (bro_now() - u->t0) * 1000);
            bool bgra, yflip;
            GLuint t = bro_capture_texture(&o->cap, &bgra, &yflip);
            if (t) build_bg(u, t, o->cap.w, o->cap.h, bgra, yflip), glDeleteTextures(1, &t);
            bro_capture_free(&o->cap);   // the frosted copy is all we keep
            if (!bro_out_begin(&u->app, o)) return;
        }
        u->cur_scale = (float)(o->bw / (double)(o->lw > 0 ? o->lw : 1));
        draw_menu(u, o->bw, o->bh, dt);
        u->nframes++;
        if (u->idle_slow) u->nidle++;
        // opaque region ONLY while this exact frame is opaque: frosted background in, not fading out
        bool opaque = u->bg_tex && !u->plain && u->now - u->t0 > 0.17 && (u->state == ST_MENU || u->state == ST_CLOSING);
        set_opaque(u, o, i, opaque);
    }
    bro_out_end(&u->app, o, true);
}

// One Peace Out at a time (a bar button can fire twice; two overlays would fight). flock on
// $RUNTIME/peace.lock for the whole process. A second launch while the MENU is up closes it (toggle, SIGUSR1);
// while a send-off runs it does nothing. `bro peace ACTION` while the menu is up closes the menu, then acts.
int peace_lock_fd = -1;

static bool same_exe(int pid) {
    char a[64], b[1024], c[1024];
    snprintf(a, sizeof a, "/proc/%d/exe", pid);
    ssize_t n = readlink(a, b, sizeof b - 1), m = readlink("/proc/self/exe", c, sizeof c - 1);
    if (n <= 0 || m <= 0) return false;
    b[n] = 0, c[m] = 0;
    return !strcmp(b, c);
}

static int instance_lock(const struct peace_opts *o) {
    char p[1100];
    snprintf(p, sizeof p, "%s/peace.lock", bro_runtime_dir());
    int fd = open(p, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    if (fd < 0) return -2;   // no runtime dir: carry on unguarded
    if (flock(fd, LOCK_EX | LOCK_NB) == 0) return fd;
    snprintf(p, sizeof p, "%s/peace-menu.pid", bro_runtime_dir());
    char *txt = bro_read_file(p, NULL);
    int pid = txt ? atoi(txt) : 0;
    free(txt);
    bool menu = pid > 0 && same_exe(pid);
    if (menu) kill(pid, SIGUSR1);
    LOGI("another Peace Out is running (%s): %s", menu ? "menu" : "send-off",
         menu ? (o->only_action ? "closing its menu first" : "closing it (toggle)") : "leaving it be");
    if (!menu || !o->only_action) {
        close(fd);
        return -1;
    }
    for (int i = 0; i < 40; i++) {
        usleep(25000);
        if (flock(fd, LOCK_EX | LOCK_NB) == 0) return fd;
    }
    close(fd);
    return -1;
}

// A direct request must never fall back to the first tile. In particular,
// an empty Windows entry clears logind's selection and would restart BrOS.
static int direct_action(struct items *items, const char *id) {
    static const char *const reason[A_N] = {
        [A_SHUTDOWN] = "This computer can’t shut down right now.",
        [A_REBOOT] = "This computer can’t restart right now.",
        [A_SOFT] = "Soft Reset isn’t available. Choose Restart instead.",
        [A_WINDOWS] = "BrOS couldn’t find Windows on this computer.",
        [A_BOOTMENU] = "This computer can’t open the startup menu from BrOS.",
        [A_FIRMWARE] = "This computer can’t open firmware settings from BrOS.",
        [A_LOGOUT] = "BrOS can’t sign you out right now.",
        [A_LOCK] = "BrOS can’t lock the screen right now.",
        [A_SLEEP] = "This computer can’t sleep right now.",
    };
    struct item *it = items_find(items, id);
    if (!it) return 64;
    if (!it->available || it->disabled || (it->act == A_WINDOWS && !it->entry[0])) {
        const char *why = it->disabled && it->warn[0] ? it->warn : reason[it->act];
        fprintf(stderr, "%s\n", why);
        if (!isatty(STDERR_FILENO)) notify(why);
        return 1;
    }
    // confirm() and the retry screen both use the highlighted dial item.
    if (it->act == A_BOOTMENU && items->it[A_WINDOWS].available)
        for (int k = 0; k < items->n; k++)
            if (items->order[k] == A_WINDOWS) items->order[k] = A_BOOTMENU;
    return 0;
}

int peace_menu_main(struct peace_opts *opts) {
    struct ui *u = &U;
    memset(u, 0, sizeof *u);
    u->o = opts;
    u->mo = -1;
    u->wd_fd = -1;
    if (opts->only_action) {
        // Check before taking over an open menu, contacting any apps or starting a send-off.
        items_init(&u->I);
        items_detect(&u->I);
        int rc = direct_action(&u->I, opts->only_action);
        if (rc || opts->check_only) return rc;
    }
    if (!peace_show_only) peace_lock_fd = instance_lock(opts);
    if (!peace_show_only && peace_lock_fd == -1) return 0;
    if (!opts->only_action && !peace_show_only) {   // the menu's pid, right away: a second launch can find and toggle it
        char pid[32];
        snprintf(u->pidfile, sizeof u->pidfile, "%s/peace-menu.pid", bro_runtime_dir());
        int n = snprintf(pid, sizeof pid, "%d\n", (int)getpid());
        bro_write_file_atomic(u->pidfile, pid, (size_t)n);
    }
    bro_deck_load(&u->deck, NULL);
    u->level = bro_send_level("peaceout");
    if (peace_show_only) u->level = BRO_FULL;
    u->plain = opts->plain || bro_bailed() || u->level == BRO_LOCKEDIN;   // locked-in: plain, no animation
    u->fps_cap = u->level == BRO_CHILL ? 30 : 60;
    char path[1100];
    snprintf(path, sizeof path, "%s/reopen", bro_config_dir());
    char *choice = bro_read_file(path, NULL);
    u->reopen = !choice || strcmp(choice, "fresh\n");
    free(choice);
    u->fresh = peace_fresh_next();
    u->fancy = !u->plain && u->level != BRO_CHILL && peace_hover_fancy();
    LOGD("hover: %s", u->fancy ? "dial (round 3)" : "simple");
    if (peace_test_mode() && getenv("PEACEOUT_DEMO_SWEEP")) u->demo_rps = atof(getenv("PEACEOUT_DEMO_SWEEP"));
    if (!opts->only_action) {
        items_init(&u->I);
        items_detect(&u->I);
    }
    u->sel = 0;
    const struct item *direct = opts->only_action && !opts->force ? items_find(&u->I, opts->only_action) : NULL;
    if (direct && (item_held(direct) || (direct->act == A_LOGOUT && direct->warn[0]))) {
        // A direct request normally skips the menu. When an app holds it back, show the same warning and
        // confirmation as a selection in Peace Out, before asking any apps to close.
        LOGW("%s", direct->warn);
        opts->only_action = NULL;
        for (int k = 0; k < u->I.n; k++)
            if (u->I.order[k] == (int)direct->act) u->sel = k;
        if (item_held(direct)) ask_anyway(u, direct);
        u->key_mode = true;
    }
    for (int k = 0; k < u->I.n; k++) u->sc[u->I.order[k]] = 1;
    u->forced = opts->force;
    signal(SIGTERM, on_sig);
    signal(SIGINT, on_sig);
    signal(SIGUSR1, on_toggle);
    signal(SIGPIPE, SIG_IGN);
    struct bro_app *a = &u->app;
    a->in.key = on_key;
    a->in.pointer = peace_show_only ? show_ptr : on_ptr;
    a->in.ud = u;
    if (peace_show_only) bro_follow_start(a);
    double t_start = bro_now();
    if (!bro_wl_connect(a, !opts->only_action) || (!a->layer_shell && !peace_show_only)) {
        LOGE("no wayland compositor with wlr-layer-shell");
        if (opts->only_action) {   // still do it: the animation is optional, the action is not
            struct item *it = items_find(&u->I, opts->only_action);
            return it ? (peace_run_action(it, opts->force) == 0 ? 0 : 1) : 64;
        }
        return 1;
    }
    LOGD("connected %.0f ms", (bro_now() - t_start) * 1000);
    if (!bro_egl_init(a, false)) {
        LOGE("EGL init failed");
        if (opts->only_action) {
            struct item *it = items_find(&u->I, opts->only_action);
            return it ? (peace_run_action(it, opts->force) == 0 ? 0 : 1) : 64;
        }
        return 1;
    }
    LOGD("EGL %.0f ms", (bro_now() - t_start) * 1000);
    u->now = bro_now();
    u->t0 = u->now;
    if (opts->only_action) {
        struct item *it = items_find(&u->I, opts->only_action);
        if (!it) {
            LOGE("unknown action %s", opts->only_action);
            return 64;
        }
        u->act = it;
        for (int k = 0; k < u->I.n; k++)
            if (u->I.order[k] == (int)it->act) u->sel = k;
        confirm(u);
    } else if (peace_show_only) {
        for (int i = 1; i < a->nouts; i++) a->outs[i].closed = true;
        u->mo = 0;
        a->outs[0].rscale = 1;
        if (!bro_toplevel_create(a, &a->outs[0], "Power menu", "hyprbro-peace-preview", 1280, 720)) return 1;
    } else {
        // the menu goes to the output the compositor considers active (output NULL)
        struct bro_out *o = &a->outs[a->nouts < BRO_MAX_OUT ? a->nouts : BRO_MAX_OUT - 1];
        if (a->nouts < BRO_MAX_OUT) {
            memset(o, 0, sizeof *o);
            o->app = a;
            o->index = a->nouts;
            o->scale = 1;
            o->pscale = 1;
            o->rscale = 1;
            o->power_mode = -1;
        }
        // which wl_output is focused? ask Hyprland (read-only); else let the compositor choose (NULL)
        char buf[4096];
        struct bro_out *target = NULL;
        const char *want_out = getenv("PEACEOUT_OUTPUT");   // Lift: the monitor it measures
        for (int i = 0; want_out && *want_out && i < a->nouts; i++)
            if (!strcmp(a->outs[i].name, want_out)) target = &a->outs[i];
        if (!target && hypr_request("j/activeworkspace", buf, sizeof buf) > 0) {
            char *m = strstr(buf, "\"monitor\": \"");
            if (m) {
                m += 12;
                char *q = strchr(m, '"');
                if (q)
                    for (int i = 0; i < a->nouts; i++)
                        if ((size_t)(q - m) == strlen(a->outs[i].name) && !strncmp(a->outs[i].name, m, (size_t)(q - m)))
                            target = &a->outs[i];
            }
        }
        if (!target) target = &a->outs[0];
        u->mo = target->index;
        LOGI("menu on %s", target->name[0] ? target->name : "the first output");
        target->rscale = 1;
        if (!u->plain) u->bg_wait = bro_capture_request(a, target);   // runs in the compositor while EGL starts
        bro_layer_create(a, target, PEACE_NS, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, BRO_KBD_EXCLUSIVE, true);
        (void)o;
    }
    // compile the programs now, while the compositor works on the capture (surfaceless context)
    if (eglMakeCurrent(a->edpy, EGL_NO_SURFACE, EGL_NO_SURFACE, a->ectx) && gl_setup(u))
        LOGD("GL ready %.0f ms", (bro_now() - t_start) * 1000);
    double last = bro_now(), first_frame = -1;
    u->dirty = true;
    while (u->state != ST_DONE && !g_quit) {
        u->now = bro_now();
        if (peace_show_only) {
            if (!show_follow(u)) break;
            if (a->outs[0].frame_pending && u->now - last > .5) last = u->now;   // the page was at rest, and so was the menu
            show_sweep(u);
        }
        if (u->demo_rps != 0 && u->state == ST_MENU && u->now - u->t0 > 0.8) {   // a simulated pointer circling the dial
            u->ptr_in = true;
            u->key_mode = false;
            u->ptr_r = 0.30;
            u->ptr_ang = fmod((u->now - u->t0 - 0.8) * u->demo_rps, 1.0);
            if (u->ptr_ang < 0) u->ptr_ang += 1;
            u->last_input = u->ptr_motion_at = u->now;
            dial_pick(u);
        }
        if (g_toggle) {
            g_toggle = 0;
            // a bar button that fires twice (press + release) must not open-then-close: 0.4 s debounce
            if (u->state == ST_MENU && u->now - u->t0 > 0.4) {
                LOGI("closed by a second launch (toggle)");
                start_exit(u);
            } else if (u->state == ST_MENU)
                LOGI("second launch %.0f ms after opening: ignored (double fire)", (u->now - u->t0) * 1000);
        }
        double dt = u->now - last;
        last = u->now;
        if (peace_show_only) dt = fmin(dt, 0.05);
        // hold / countdown progress
        if (u->state == ST_MENU) {
            if (u->hold_ptr) u->hold = fmin(1.0, u->hold + dt / u->o->hold_s);
            else if (u->countdown) u->hold = fmin(1.0, u->hold + dt / u->o->countdown_s);
            else if (u->hold > 0) {
                spring(&u->hold, &u->holdv, 0, dt, 300, 30);
                if (u->hold < 0.002) u->hold = 0, u->holdv = 0;
            }
            if ((u->hold_ptr || u->countdown) && fmod(u->now, 0.1) < dt) LOGD("hold %.2f (dt %.3f)", u->hold, dt);
            if (u->hold >= 1.0 && (u->hold_ptr || u->countdown)) confirm(u);
        } else if (u->state == ST_CLOSING) {
            if (u->now - u->last_poll > 0.15) {
                u->last_poll = u->now;
                char who[160];
                int nw = hypr_windows(who, sizeof who);
                if (nw <= 0) apps_closed(u);
                else if (u->now - u->close_t0 > u->o->close_timeout) {
                    peace_freeze(false);
                    LOGI("holdout: %d window(s) still open (%s)", nw, who);
                    snprintf(u->banner, sizeof u->banner, "%s still open (unsaved stuff?) - sort it, or confirm again to force it", who);
                    u->forced = true;
                    u->state = ST_MENU;
                    u->hold = 0;
                    if (u->mo < 0) {   // `do` mode: no menu to come back to, and asking again asks the app again
                        snprintf(u->banner, sizeof u->banner, "%s still open (unsaved stuff?) - sort it and ask again. The power menu can force it.", who);
                        notify(u->banner);
                        u->rc = 2;
                        u->state = ST_DONE;
                    }
                }
            }
        } else if (peace_show_only && ((u->state == ST_EXIT && u->now - u->exit_t0 > 0.5) ||
                                       (u->state == ST_SENDOFF && u->send_t0 > 0 && u->now - u->send_t0 > u->send_len + 1.6))) {
            show_again(u);
        } else if (peace_show_only) {
            ;   // its send-off is only a picture: no action follows it
        } else if (u->state == ST_EXIT && u->now - u->exit_t0 > 0.15) {
            u->state = ST_DONE;
            break;
        } else if (u->state == ST_SENDOFF) {
            if (u->send_t0 > 0 && !u->action_done && u->now - u->send_t0 >= u->action_at) {
                u->action_done = true;
                watchdog_done(u->wd_fd);   // we do it ourselves now
                u->wd_fd = -1;
                LOGI("send-off done in %.2fs: %s", u->now - u->send_t0, u->act->id);
                u->sleep_d0 = boot_minus_mono();
                u->rc = peace_run_action(u->act, u->forced) == 0 ? 0 : 1;
                if (u->rc) {
                    notify("Peace Out: the system refused - nothing happened");
                    u->state = ST_DONE;
                }
            }
            if (u->action_done && u->act->act == A_SLEEP && u->state == ST_SENDOFF) {
                if (boot_minus_mono() - u->sleep_d0 > 0.5) {
                    LOGI("resumed: the sleep send-off steps aside");
                    u->state = ST_DONE;
                } else if (u->now - u->send_t0 > u->action_at + (peace_test_mode() ? 1.5 : 8.0))
                    u->state = ST_DONE;   // never slept (or slept without us noticing): don't sit on the screens
            }
            if (u->action_done && u->now - u->send_t0 > u->action_at + (peace_test_mode() ? 1.5 : 20.0)) u->state = ST_DONE;
        }
        bool anim = menu_animating(u) || u->dirty;
        bool sendoff_static = u->state == ST_SENDOFF && u->send_t0 > 0 && u->now - u->send_t0 > u->send_len * 1.2 + 0.1;
        double next = 1.0;
        for (int i = 0; i < a->nouts; i++) {
            struct bro_out *o = &a->outs[i];
            if (!o->surf || !o->configured || o->closed) continue;
            if (o->frame_pending) {
                next = peace_show_only ? 60 : fmin(next, 0.05);
                continue;
            }
            if (u->state == ST_SENDOFF) {
                if (sendoff_static && o->last_frame > 0) continue;
            } else {
                if (!anim && o->last_frame > 0) continue;
                if (i == u->mo && u->bg_wait && !o->cap.ready && !o->cap.failed && u->now - t_start < 0.11) {
                    next = fmin(next, 0.01);   // the frosted desktop is a moment away: our first frame waits for it
                    continue;
                }
                double gap = u->level != BRO_CHILL && tracks_pointer(u) ? 0 :
                             1.0 / (u->idle_slow ? 20.0 : u->fps_cap) - 0.002;
                if (o->last_frame > 0 && u->now - o->last_frame < gap) {
                    next = fmin(next, gap - (u->now - o->last_frame));
                    continue;
                }
            }
            if (peace_show_only && !u->bg_tex && !o->cap.ready && !o->cap.failed)
                o->cap.failed = !bro_follow_desktop(&o->cap, u->deck.wallpaper, o->lw, o->lh);
            render_frame(u, o, i, dt);
            if (peace_show_only && bro_gl_software()) {
                LOGI("no graphics card here: the page keeps its pictures");
                u->rc = 1;
                u->state = ST_DONE;
            }
            if (first_frame < 0) {
                first_frame = bro_now();
                LOGI("first frame %.0f ms after start", (first_frame - t_start) * 1000);
            }
            if (u->state == ST_SENDOFF && u->send_t0 < 0) u->send_t0 = bro_now();
            next = fmin(next, 0.008);
        }
        u->dirty = false;
        if (u->state == ST_DONE) break;
        if (bro_wl_dispatch_timeout(a, anim || u->state != ST_MENU ? (int)(next * 1000) + 1 : -1) < 0) {
            if (u->state == ST_SENDOFF && u->action_done) break;   // the session is going away: expected
            LOGW("compositor connection lost");
            if (u->state == ST_SENDOFF && !u->action_done) {
                watchdog_done(u->wd_fd);
                u->rc = peace_run_action(u->act, u->forced) == 0 ? 0 : 1;
            }
            break;
        }
        if (u->mo >= 0 && a->outs[u->mo].closed && u->state == ST_MENU) break;
    }
    if (g_quit && u->state == ST_SENDOFF && !u->action_done) {
        // killed mid-animation: the watchdog will do it (pipe closes without 'D')
        LOGW("interrupted during the send-off: the watchdog takes over");
    }
    if (u->pidfile[0]) unlink(u->pidfile);
    if (u->nframes) LOGI("menu: %d frames in %.1f s (%d idle-breathing frames at 20 fps)", u->nframes, bro_now() - u->t0, u->nidle);
    for (int i = 0; i < a->nouts; i++) destroy_out(u, i);
    if (a->dpy) wl_display_flush(a->dpy);
    bro_egl_fini(a);
    bro_wl_disconnect(a);
    return u->rc;
}

// ------------------------------------------------------------------------------------------ offscreen render
// hyprbro-peace render --out DIR [--size WxH] [--desktop PNG] : menu entrance, selection, hold, holdout,
// plain (bail) and the send-off, over a synthetic desktop (frosted on the GPU exactly like a live open).
static uint8_t *synth_desktop(int W, int H) {
    uint8_t *px = malloc((size_t)W * H * 4);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            float fx = (float)x / W, fy = (float)y / H;
            float r = 0.10f + 0.30f * fx + 0.10f * sinf(fy * 6 + fx * 3), g = 0.12f + 0.12f * fy, b = 0.32f + 0.30f * (1 - fy);
            bool w1 = x > W * 0.06 && x < W * 0.50 && y > H * 0.10 && y < H * 0.86;
            bool w2 = x > W * 0.53 && x < W * 0.95 && y > H * 0.10 && y < H * 0.86;
            if (w1 || w2) {
                r = 0.12f, g = 0.13f, b = 0.17f;
                if ((y / 14) % 2 == 0 && (x % 300) < 220) r = w1 ? 0.55f : 0.95f, g = w1 ? 0.85f : 0.70f, b = w1 ? 0.60f : 0.40f;
            }
            uint8_t *d = px + ((size_t)y * W + x) * 4;
            d[0] = (uint8_t)(fminf(r, 1) * 255), d[1] = (uint8_t)(fminf(g, 1) * 255), d[2] = (uint8_t)(fminf(b, 1) * 255), d[3] = 255;
        }
    return px;
}

static void dump(struct bro_fbo *f, const uint8_t *under, int W, int H, const char *path) {
    uint8_t *px = malloc((size_t)W * H * 4), *out = malloc((size_t)W * H * 4);
    glBindFramebuffer(GL_FRAMEBUFFER, f->fb);
    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, px);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            const uint8_t *s = px + ((size_t)(H - 1 - y) * W + x) * 4, *d = under + ((size_t)y * W + x) * 4;
            uint8_t *o = out + ((size_t)y * W + x) * 4;
            float al = s[3] / 255.f;
            for (int k = 0; k < 3; k++) o[k] = (uint8_t)fminf(255.f, s[k] + d[k] * (1 - al) + 0.5f);
            o[3] = 255;
        }
    bro_png_write(path, out, W, H, false);
    free(px);
    free(out);
}

int peace_render_main(int argc, char **argv) {
    const char *out = NULL, *desk = NULL;
    int W = 1920, H = 1080;
    for (int i = 2; i + 1 < argc; i += 2) {
        if (!strcmp(argv[i], "--out")) out = argv[i + 1];
        else if (!strcmp(argv[i], "--size")) sscanf(argv[i + 1], "%dx%d", &W, &H);
        else if (!strcmp(argv[i], "--desktop")) desk = argv[i + 1];
    }
    if (!out) {
        fprintf(stderr, "usage: hyprbro-peace render --out DIR [--size WxH] [--desktop PNG]\n");
        return 64;
    }
    if (strcmp(out, ":film:")) mkdir(out, 0755);
    struct ui *u = &U;
    memset(u, 0, sizeof *u);
    static struct peace_opts po = {.hold_s = 0.75, .countdown_s = 1.6, .close_timeout = 4, .close_apps = true};
    u->o = &po;
    u->render_mode = 1;
    u->fancy = peace_hover_fancy();
    bro_deck_load(&u->deck, NULL);
    u->level = BRO_FULL;
    u->reopen = true;
    items_init(&u->I);
    setenv("PEACEOUT_TEST", "1", 0);
    if (!getenv("PEACEOUT_TEST_WINDOWS")) setenv("PEACEOUT_TEST_WINDOWS", "auto-windows", 0);
    if (!getenv("PEACEOUT_CAN_FIRMWARE")) setenv("PEACEOUT_CAN_FIRMWARE", "yes", 0);
    items_detect(&u->I);
    if (!bro_egl_init(&u->app, true) || !gl_setup(u)) {
        fprintf(stderr, "render: EGL/GL setup failed\n");
        return 1;
    }
    bro_gpu_timer_init();
    uint8_t *dsk = NULL;
    int dw, dh;
    if (desk && (dsk = bro_png_read(desk, &dw, &dh)) && (dw != W || dh != H)) free(dsk), dsk = NULL;
    if (!dsk) dsk = synth_desktop(W, H);
    uint8_t *blurred = dsk;   // under a translucent frame Hyprland shows the live desktop; the frost is ours
    {
        GLuint t = bro_tex_rgba(dsk, W, H, false);
        build_bg(u, t, W, H, false, false);
        glDeleteTextures(1, &t);
    }
    struct bro_fbo f;
    bro_fbo_make(&f, W, H, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR);
    u->target_fb = f.fb;
    glBindFramebuffer(GL_FRAMEBUFFER, f.fb);
    char path[1200];
    // entrance (selection on shutdown), then settle
    for (int k = 0; k < u->I.n; k++) u->sc[u->I.order[k]] = 1;
    if (!strcmp(out, ":film:")) {
        struct film_frame film = {0};
        if (!film_open(&film, W, H)) return 1;
        double t;
        while (film_time(&t)) {
            glBindFramebuffer(GL_FRAMEBUFFER, f.fb);
            double dt = fmin(.05, t-u->now);
            u->now = t;
            if (t < 3.6) {
                if (t >= .5 && t < 2.9) {
                    u->ptr_in = true;
                    u->ptr_r = .30;
                    u->ptr_ang = fmod(.02 + (t-.5)/2.4, 1.);
                    u->last_input = u->ptr_motion_at = t;
                    dial_pick(u);
                }
                draw_menu(u, W, H, dt);
            } else {
                if (!u->cap_tex[0]) {
                    u->act = &u->I.it[A_SHUTDOWN];
                    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, film.pixels);
                    for (int y = 0; y < H; y++)
                        for (int x = 0; x < W; x++) {
                            uint8_t *d = dsk + 4*(W*y+x);
                            uint8_t *s = film.pixels + 4*(W*(H-1-y)+x);
                            for (int k = 0; k < 3; k++) d[k] = fmin(255, s[k]+d[k]*(1-s[3]/255.));
                        }
                    u->cap_tex[0] = bro_tex_rgba(dsk, W, H, false);
                }
                draw_sendoff(u, 0, W, H, fmin(1.6, t-3.6), 1.f);
            }
            film_publish(&film, dsk);
        }
        return 0;
    }

    double times[] = {0.0, 0.05, 0.10, 0.16, 0.24, 0.34, 0.50, 0.90};
    double prev = 0;
    for (size_t i = 0; i < sizeof times / sizeof *times; i++) {
        if (getenv("PEACEOUT_TEST_SOFT_ONLY") && u->I.it[A_SOFT].available) {
            prev = .9;
            break;
        }
        u->t0 = 0;
        for (double tt = prev; tt < times[i]; tt += 1.0 / 120) {
            u->now = tt;
            draw_menu(u, W, H, 1.0 / 120);
        }
        u->now = times[i];
        prev = times[i];
        bro_gpu_timer_begin();
        draw_menu(u, W, H, 0.0);
        bro_gpu_timer_end();
        snprintf(path, sizeof path, "%s/menu-in-%03.0fms.png", out, times[i] * 1000);
        dump(&f, blurred, W, H, path);
    }
    if (u->I.it[A_SOFT].available) {
        for (int k = 0; k < u->I.n; k++)
            if (u->I.order[k] == A_SOFT) u->sel = k;
        u->beam_t0 = prev;
        for (int i = 0; i < 40; i++) {
            u->now = prev + (i + 1) / 90.;
            draw_menu(u, W, H, 1. / 90);
        }
        snprintf(path, sizeof path, "%s/restart-softly.png", out);
        dump(&f, blurred, W, H, path);
        if (getenv("PEACEOUT_TEST_SOFT_ONLY")) return 0;
    }
    // move the selection to "Brb" (lock) and let the springs/beam run
    double base = 1.0;
    int lock_k = 0;
    for (int k = 0; k < u->I.n; k++)
        if (u->I.order[k] == A_LOCK) lock_k = k;
    u->beam_t0 = base;
    u->sel = lock_k;
    for (double tt = base; tt <= base + 0.5; tt += 1.0 / 120) {
        u->now = tt;
        draw_menu(u, W, H, 1.0 / 120);
        if (fabs(tt - base - 0.06) < 0.004 || fabs(tt - base - 0.5) < 0.004) {
            snprintf(path, sizeof path, "%s/menu-select-%03.0fms.png", out, (tt - base) * 1000);
            dump(&f, blurred, W, H, path);
        }
    }
    // hold on shutdown
    u->sel = 0;
    u->beam_t0 = base + 0.5;
    for (double tt = base + 0.5; tt <= base + 0.8; tt += 1.0 / 120) u->now = tt, draw_menu(u, W, H, 1.0 / 120);
    u->fresh = true;
    draw_menu(u, W, H, 0.0);
    snprintf(path, sizeof path, "%s/menu-fresh.png", out);
    dump(&f, blurred, W, H, path);
    u->fresh = false;
    u->hold_ptr = true;
    for (double h = 0; h <= 0.72; h += 1.0 / 120) {
        u->hold = h / 0.75;
        u->now += 1.0 / 120;
        draw_menu(u, W, H, 1.0 / 120);
        if (fabs(h - 0.36) < 0.004 || fabs(h - 0.72) < 0.004) {
            snprintf(path, sizeof path, "%s/menu-hold-%02.0f.png", out, u->hold * 100);
            dump(&f, blurred, W, H, path);
        }
    }
    u->hold_ptr = false;
    u->hold = 0;
    // holdout banner + inhibitor warning
    snprintf(u->banner, sizeof u->banner, "kitty still open (unsaved stuff?) - sort it, or confirm again to force it");
    u->now += 0.3;
    draw_menu(u, W, H, 0.3);
    snprintf(path, sizeof path, "%s/menu-holdout.png", out);
    dump(&f, blurred, W, H, path);
    u->banner[0] = 0;
    // closing apps
    u->state = ST_CLOSING;
    u->close_t0 = u->now;
    u->now += 0.5;
    draw_menu(u, W, H, 0.5);
    snprintf(path, sizeof path, "%s/menu-closing.png", out);
    dump(&f, blurred, W, H, path);
    u->state = ST_MENU;
    // plain (bailed)
    u->plain = true;
    draw_menu(u, W, H, 0.1);
    snprintf(path, sizeof path, "%s/menu-plain-bailed.png", out);
    dump(&f, dsk, W, H, path);
    u->plain = false;
    // round 3: the dial - a pointer circling it once (2.4 s) at 60 fps, every frame (hover/f0000.png ...), 1280x720
    if (getenv("PEACEOUT_RENDER_HOVER")) {
        int HW = 1280, HH = 720;
        char hd[1100];
        snprintf(hd, sizeof hd, "%s/hover", out);
        mkdir(hd, 0755);
        struct bro_fbo hf;   // (f = the 1080p target above)
        bro_fbo_make(&hf, HW, HH, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR);
        uint8_t *under = synth_desktop(HW, HH);
        u->target_fb = hf.fb;
        u->fancy = peace_hover_fancy();
        u->plain = false;
        u->banner[0] = 0;
        u->sel = 0;
        double T0 = u->now + 1.0;
        u->t0 = T0 - 2.0;
        u->bang = 0, u->bvel = 0, u->rrot = 0, u->rrotv = 0;
        double rps = 1 / 2.4;
        int nf = (int)(2.4 * 60) + 60;   // one turn, then a second of settling + idle breathing
        bro_gpu_timer_reset();
        for (int fr = 0; fr < nf; fr++) {
            u->now = T0 + fr / 60.0;
            if (fr < 144) {
                u->ptr_in = true, u->key_mode = false, u->ptr_r = 0.30;
                u->ptr_ang = fmod(0.02 + fr / 60.0 * rps, 1.0);
                u->last_input = u->ptr_motion_at = u->now;
                dial_pick(u);
            }
            bro_gpu_timer_begin();
            draw_menu(u, HW, HH, 1.0 / 60);
            bro_gpu_timer_end();
            snprintf(path, sizeof path, "%s/f%04d.png", hd, fr);
            dump(&hf, under, HW, HH, path);
        }
        glFinish();
        printf("render: hover sweep %d frames 1280x720, GPU %.3f ms/frame\n", nf, bro_gpu_timer_avg_ms());
        free(under);
        bro_fbo_free(&hf);
        u->target_fb = f.fb;
    }
    // the send-off: capture = the menu over the desktop (what the screen shows at confirm time)
    u->act = &u->I.it[A_SHUTDOWN];
    uint8_t *cap = malloc((size_t)W * H * 4), *raw = malloc((size_t)W * H * 4);
    u->now += 0.3;
    draw_menu(u, W, H, 0.3);
    glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, raw);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            const uint8_t *s = raw + ((size_t)(H - 1 - y) * W + x) * 4, *d = blurred + ((size_t)y * W + x) * 4;
            uint8_t *o = cap + ((size_t)y * W + x) * 4;
            float al = s[3] / 255.f;
            for (int k = 0; k < 3; k++) o[k] = (uint8_t)fminf(255.f, s[k] + d[k] * (1 - al));
            o[3] = 255;
        }
    u->cap_tex[0] = bro_tex_rgba(cap, W, H, false);
    double st[] = {0.0, 0.08, 0.16, 0.22, 0.27, 0.36, 0.45, 0.55, 0.70, 0.90, 1.15, 1.6};
    for (size_t i = 0; i < sizeof st / sizeof *st; i++) {
        glBindFramebuffer(GL_FRAMEBUFFER, f.fb);
        bro_gpu_timer_begin();
        draw_sendoff(u, 0, W, H, st[i], 1.0f);
        bro_gpu_timer_end();
        snprintf(path, sizeof path, "%s/sendoff-%04.0fms.png", out, st[i] * 1000);
        dump(&f, dsk, W, H, path);
    }
    // sleep: the same switch-off, no ring, "sweet dreams, BrOS." where the dot went out
    u->act = &u->I.it[A_SLEEP];
    double ss[] = {0.36, 0.5, 0.62, 0.8, 1.15};
    for (size_t i = 0; i < sizeof ss / sizeof *ss; i++) {
        glBindFramebuffer(GL_FRAMEBUFFER, f.fb);
        draw_sendoff(u, 0, W, H, ss[i], 1.0f);
        snprintf(path, sizeof path, "%s/sleep-%04.0fms.png", out, ss[i] * 1000);
        dump(&f, dsk, W, H, path);
    }
    u->act = &u->I.it[A_SHUTDOWN];
    glFinish();
    printf("render: peaceout %dx%d -> %s, GPU %.3f ms/frame (%d frames timed)\n", W, H, out, bro_gpu_timer_avg_ms(),
           bro_gpu_timer_count());
    free(cap);
    free(raw);
    free(dsk);
    bro_fbo_free(&f);
    bro_egl_fini(&u->app);
    return 0;
}

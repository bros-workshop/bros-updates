// locker.c - the lock client: lifecycle, timelines, input, password entry, authentication, rendering loop.
//
// Lifecycle: capture outputs (animated styles) -> lock (first frame = the capture, opaque) -> `locked`
// -> lock-in animation -> capture freed -> idle scene (shimmer for a while, then nothing but a per-minute
// clock tick) -> slide / type -> PAM -> unlock: fade, unlock_and_destroy, reveal on the overlay -> exit 0.
// The process never unlocks on errors or signals: dying leaves the compositor locked (fail-closed).
// SPDX-License-Identifier: MIT
#include "locker.h"

#include <sys/file.h>
#include "services.h"

#include "cursor-shape-v1-client-protocol.h"
#include "ext-session-lock-v1-client-protocol.h"
#include "viewporter-client-protocol.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <json-c/json.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <poll.h>
#include <stdarg.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

static struct locker *G;
static bool scene_reveal(const struct locker *L);

// ------------------------------------------------------------------------------------------ status
static void report(struct locker *L, const char *what) {
    LOGI("state: %s", what);
    if (L->status_fd >= 0) {
        char line[80];
        int n = snprintf(line, sizeof line, "%s\n", what);
        if (!write_full(L->status_fd, line, (size_t)n)) {
            close(L->status_fd);
            L->status_fd = -1;
        }
    }
}

// ------------------------------------------------------------------------------------------ timelines
static bool anim_enabled(const struct locker *L) {
    return !L->cfg.no_anim && !L->recover && !L->sleep_mode && L->cfg.style != STYLE_PLAIN && L->use_gl && L->cfg.send != SEND_LOCKED_IN;
}
static bool chill(const struct locker *L) { return L->cfg.send == SEND_CHILL; }
// Reduced motion (and the GPU-free path): the glint is the facet lit whole for its 600 ms, then off: two frames.
static bool glint_discrete(const struct locker *L) {
    return L->cfg.no_anim || L->cfg.less_motion || L->cfg.send == SEND_LOCKED_IN || !L->use_gl;
}

double lk_lock_anim_len(const struct locker *L) {
    if (!anim_enabled(L)) return 0;
    if (chill(L)) return 0.38;
    return L->cfg.style == STYLE_GLASS ? 0.62 : 1.14;
}
// success: the gems, or the track after a swipe, give way to a sweep of light first, then the unlock fade
// (CRT) / reveal (glass) follows
static double success_len(const struct locker *L) {
    return anim_enabled(L) && (L->cfg.dots != DOTS_DOTS || L->ui.mode == UM_SLIDE) ? GEM_FUSE_LEN * 0.8 : 0;
}

static double unlock_fade_len(const struct locker *L) {
    if (!anim_enabled(L)) return 0;
    if (chill(L)) return 0.0;
    return L->cfg.style == STYLE_GLASS ? 0.0 : 0.17;
}
double lk_reveal_len(const struct locker *L) {
    if (!anim_enabled(L) || (!L->layer_shell && !L->preview)) return 0;   // (the preview acts it out in its window)
    if (chill(L)) return 0.26;
    return L->cfg.style == STYLE_GLASS ? 0.42 : 1.08;
}

static float spring_step(float *x, float *v, float target, float dt, float w, float zeta) {
    for (float left = dt; left > 0; left -= 0.004f) {
        float h = left < 0.004f ? left : 0.004f;
        float a = -w * w * (*x - target) - 2.f * zeta * w * (*v);
        *v += a * h;
        *x += *v * h;
    }
    return *x;
}

static bool slide_word_visible(struct locker *L, struct output *o) {
    return !L->ui.cooldown_until && L->cfg.slide_zalgo && anim_enabled(L) && !L->cfg.less_motion && o && o->main &&
        o == (L->hero_hint ? L->hero_hint : lk_main_output(L)) && !o->power_off && o->spr && o->spr->s[SPR_WORD_CLEAN].surf;
}

double lk_word_wait(struct locker *L, struct output *o, double now) {
    if (!slide_word_visible(L, o) || o->word_settled || L->ui.word_canceled ||
        L->state != LS_LOCKED || L->ui.mode != UM_SLIDE) return -1;
    double start = L->ui.word_start;
    if (!start) return fmax(0, L->ui.lock_t0 + lk_lock_anim_len(L) - now);
    double tick = floor(fmax(0, o->last_render - start) * 30 + 1e-6) + 1;
    return fmax(0, start + tick / 30 - now);
}

static bool shimmer_on(const struct locker *L, double now) {
    if (L->state != LS_LOCKED || L->cfg.send == SEND_LOCKED_IN || L->cfg.style == STYLE_PLAIN || !L->use_gl) return false;
    if (L->ui.cooldown_until || L->ui.mode != UM_SLIDE || L->cfg.shimmer_seconds <= 0) return false;
    struct output *m = lk_main_output((struct locker *)L);
    if (m && m->power_off) return false;
    return now - L->ui.last_input < L->cfg.shimmer_seconds + 0.6;
}

// ------------------------------------------------------------------------------------------ the clock
double lk_wall(const struct locker *L, double now) { return L->wall_base > 0 ? L->wall_base + (now - L->wall_mono) : wall_s(); }

// live seconds: asked for (or the glitch clock), and only at full-send (chill and locked-in: minutes)
bool lk_seconds(const struct locker *L) {
    const struct config *c = &L->cfg;
    return (c->seconds || c->clock_style == CLK_GLITCH) && c->send == SEND_FULL && L->use_gl;
}
static bool glitchy(const struct locker *L) { return L->cfg.clock_style == CLK_GLITCH && L->cfg.send != SEND_LOCKED_IN && L->use_gl; }

static int clock_text(const struct locker *L, time_t t, char *buf, size_t n) {
    struct tm tm;
    localtime_r(&t, &tm);
    int h = tm.tm_hour;
    if (!ui_clock_24h(&L->cfg)) h = h % 12 ? h % 12 : 12;
    if (lk_seconds(L)) return snprintf(buf, n, ui_clock_24h(&L->cfg) ? "%02d:%02d:%02d" : "%d:%02d:%02d", h, tm.tm_min, tm.tm_sec);
    return snprintf(buf, n, ui_clock_24h(&L->cfg) ? "%02d:%02d" : "%d:%02d", h, tm.tm_min);
}

#define ASK_QUIET 0.35     // a Home Base answer usually comes sooner than this; after it, say that we are checking
#define GLITCH_LEN 0.38     // a second's tick
#define GLITCH_LEN_MIN 0.62 // a minute's (bigger)
static float h11(float x) { float v = sinf(x * 78.233f + 12.9898f) * 43758.5453f; return v - floorf(v); }

// Which atlas glyph each position shows this frame, and its glitch: a glyph that just changed scrambles
// through wrong glyphs, slips and splits, then settles with a flash; its neighbors shiver for a moment.
static void clock_glyphs(struct locker *L, struct output *o, double now, struct frame *f) {
    f->clk_n = 0;
    if (!o->spr || !o->spr->atlas.ok) return;
    const struct clock_atlas *at = &o->spr->atlas;
    double wall = lk_wall(L, now);
    time_t sec = (time_t)floor(wall);
    double ph = wall - (double)sec;           // time since this second's tick
    char cur[16], prev[16];
    int n = clock_text(L, sec, cur, sizeof cur);
    clock_text(L, sec - (lk_seconds(L) ? 1 : 60), prev, sizeof prev);
    bool minute_tick = (sec % 60) == 0;
    if (!lk_seconds(L) && !minute_tick) ph = 1e9;  // minutes only: a tick at :00
    double len = minute_tick ? GLITCH_LEN_MIN : GLITCH_LEN;
    bool g = glitchy(L) && ph < len && L->state == LS_LOCKED;
    if (n > 10) n = 10;
    f->clk_seed = (float)fmod((double)sec * 0.618, 97.0);
    for (int i = 0; i < n; i++) {
        int idx = ui_atlas_index(at, cur[i]);
        float gl = 0, fl = 0;
        if (g) {
            bool changed = (int)strlen(prev) != n || prev[i] != cur[i];
            if (changed) {
                float k = (float)(ph / len);
                gl = powf(1.f - k, 1.4f);
                // scramble through wrong glyphs for the first ~40 %, switching every 45 ms
                if (k < 0.42f && cur[i] != ':') {
                    float r = h11((float)floor(ph / 0.045) * 3.1f + i * 7.7f + f->clk_seed);
                    int pick = r < 0.5f ? (int)(r * 2 * 10) : 11 + (int)((r - 0.5f) * 2 * (at->n - 11));
                    if (pick >= 0 && pick < at->n) idx = pick;
                }
                if (k >= 0.42f && k < 0.62f) fl = 1.f - (k - 0.42f) / 0.2f;  // the settle flash
            } else if (ph < 0.12) gl = 0.25f * (float)(1.0 - ph / 0.12);   // neighbors shiver
        }
        f->clk_idx[i] = (signed char)(idx >= 0 ? idx : -1);
        f->clk_glitch[i] = gl;
        f->clk_flash[i] = fl;
    }
    f->clk_n = n;
}

// Is the clock animating (a glitch running) right now?
bool lk_clock_animating(const struct locker *L, double now) {
    if (!glitchy(L)) return false;
    double wall = lk_wall(L, now), ph = wall - floor(wall);
    bool minute_tick = ((long)floor(wall) % 60) == 0;
    if (!lk_seconds(L) && !minute_tick) return false;
    return ph < (minute_tick ? GLITCH_LEN_MIN : GLITCH_LEN);
}

void lk_frame_params(struct locker *L, struct output *o, double now, bool overlay, struct frame *f) {
    struct ui *ui = &L->ui;
    memset(f, 0, sizeof *f);
    f->kind = FK_SCENE;
    f->scene_alpha = 1;
    f->scene_zoom = 1;
    f->btn_glow_i = -1;
    float u = o->spr ? o->spr->lay.u * o->spr->lay.s : 1;
    bool glass = L->cfg.style == STYLE_GLASS;
    if (overlay) {
        double t = now - ui->reveal_t0;
        if (chill(L) || glass) {
            float len = (float)lk_reveal_len(L);
            float k = len > 0 ? clampf((float)(t / len), 0, 1) : 1;
            f->kind = FK_GLASS_OUT;
            f->scene_alpha = 1.f - ease_in_out_cubic(k);
            f->scene_zoom = glass ? 1.f + 0.07f * ease_out_cubic(k) : 1.f;
        } else {
            f->kind = FK_CRT_ON;
            f->t = (float)t;
            f->scene_alpha = 0;
        }
        // the success line ([text] success) rides the warm-up: it comes in as the line spans the screen
        // (just above it) and leaves as the picture settles; with the glass fade it simply comes and goes
        if (L->cfg.text[TX_SUCCESS][0] && o->main) {
            float len = (float)lk_reveal_len(L), tt = (float)t;
            if (f->kind == FK_CRT_ON) f->success_alpha = smoothstepf(0.20f, 0.32f, tt) * (1.f - smoothstepf(len - 0.42f, len - 0.04f, tt));
            else f->success_alpha = smoothstepf(0.f, 0.06f, tt) * (1.f - smoothstepf(len * 0.55f, len, tt));
        }
    } else if (L->state <= LS_LOCKED || L->state == LS_UNLOCKING) {
        double t = now - ui->lock_t0;
        double len = lk_lock_anim_len(L);
        if (ui->lock_t0 <= 0) t = 0;
        if (len > 0 && t < len) {
            if (chill(L)) {
                f->kind = o->cap_tex ? FK_XFADE : FK_BLACK;
                f->scene_alpha = ease_out_cubic((float)(t / len));
            } else if (glass) {
                f->kind = o->cap_tex ? FK_FROST : FK_BLACK;
                f->k = ease_out_cubic((float)(t / 0.45));
                f->scene_alpha = smoothstepf(0.16f, 0.62f, (float)t);
                f->scene_zoom = 1.f + 0.04f * (1.f - ease_out_cubic(clampf((float)((t - 0.1) / 0.5), 0, 1)));
            } else if (o->cap_tex) {
                f->kind = FK_CRT_OFF;
                f->t = (float)t;
                f->scene_alpha = ease_out_cubic(clampf((float)((t - 0.64) / 0.5), 0, 1));
                f->scene_zoom = 1.f + 0.035f * (1.f - ease_out_cubic(clampf((float)((t - 0.64) / 0.5), 0, 1)));
            } else {
                f->kind = FK_BLACK;
                f->scene_alpha = ease_out_cubic(clampf((float)(t / 0.35), 0, 1));
            }
        }
        if (L->state == LS_UNLOCKING) {
            double ft = unlock_fade_len(L);
            double t0 = ui->unlock_t0 + success_len(L);
            float k = ft > 0 ? clampf((float)((now - t0) / ft), 0, 1) : (now >= t0 ? 1.f : 0.f);
            f->scene_alpha *= 1.f - ease_in_cubic(k);
            f->scene_zoom *= 1.f - 0.015f * k;
            if (k >= 1) f->kind = FK_BLACK;
        }
    }
    // slider / password group
    float mt = ui->mode_t;
    f->slider_alpha = 1.f - ease_out_cubic(clampf(mt * 1.6f, 0, 1));
    f->pw_alpha = ease_out_cubic(clampf(mt * 1.4f - 0.15f, 0, 1));
    if (ui->cooldown_until) f->slider_alpha = f->pw_alpha = 0;
    f->pw_dy = (1.f - ease_out_cubic(mt)) * 10 * u;
    f->knob_px = ui->knob * (o->spr ? o->spr->lay.s : 1);
    float travel = o->spr ? o->spr->lay.knob_travel : 1;
    f->slider_text_alpha = 1.f - clampf(f->knob_px / (travel * 0.42f + 1e-3f), 0, 1);
    double st = now - ui->shake_t0;
    if (ui->shake_t0 > 0 && st < 0.55) f->shake_dx = (float)(sin(st * 52.0) * exp(-st * 7.5) * 16.0 * u);
    // the glyphs breathe on their own while PAM checks (gl.c draw_gems); the placeholder waits for leaving ones
    f->dots_alpha = L->use_gl && L->cfg.send != SEND_LOCKED_IN ? gems_placeholder_alpha(&ui->gems, now) : 1.f;
    f->now = now;
    f->lockout_notice = !overlay && (ui->msg_kind == MSG_LOCKOUT || ui->msg_kind == MSG_TRY_AGAIN);
    if (!f->lockout_notice && ui->message[0])
        f->msg_alpha = ease_out_cubic(clampf((float)((now - ui->msg_t0) / 0.2), 0, 1));
    f->media_alpha = 1;
    for (int i = 0; i < 3; i++) f->btn_alpha[i] = ui->hover_btn == i || ui->hot_btn == i ? 1.f : 0.9f;
    if (ui->hover_btn >= 0) f->btn_glow_i = ui->hover_btn, f->btn_glow = 1.f;
    else if (ui->hot_btn >= 0) f->btn_glow_i = ui->hot_btn, f->btn_glow = 0.55f;
    f->caps_line = (ui->caps && L->cfg.text[TX_CAPS][0]) || (ui->authenticating && L->cfg.text[TX_CHECKING][0]);
    f->shimmer_time = (float)(now - ui->lock_t0);
    f->fill = travel > 0 ? clampf(f->knob_px / travel, 0, 1) : 0;
    f->snap = ui->snap_t0 > 0 && now - ui->snap_t0 < 0.45 ? (float)((now - ui->snap_t0) / 0.45) : -1.f;
    {   // the sparks fade out completely within the 0.6 s lk_animating keeps rendering them (no residue)
        double e = exp(-(now - ui->spark_t) / 0.18), e0 = exp(-0.6 / 0.18);
        f->spark = ui->spark > 0 && e > e0 ? ui->spark * (float)((e - e0) / (1 - e0)) : 0.f;
    }
    f->head_px = -1e9f;
    f->word_time = -1;
    if (!overlay && slide_word_visible(L, o)) {
        if (ui->word_start == 0 && ui->lock_t0 > 0 && L->state == LS_LOCKED &&
            now >= ui->lock_t0 + lk_lock_anim_len(L)) L->ui.word_start = now;
        double elapsed = ui->word_start > 0 ? fmax(0, now - ui->word_start) : 0;
        f->word_time = ui->word_canceled ? 2.14f : (float)(fmin(64, floor(elapsed * 30 + 1e-6)) / 30);
    }
    if (shimmer_on(L, now) && !(f->word_time >= 0 && !o->word_settled && !ui->word_canceled)) {
        double left = L->cfg.shimmer_seconds - (now - ui->last_input);
        f->shimmer_amount = clampf((float)(left / 0.5 + 1.0), 0, 1);  // 0 for the last 0.1 s: clean last frames
        if (left > 0) f->shimmer_amount = 1;
    }
    if (L->cfg.send == SEND_LOCKED_IN || !L->use_gl) f->shimmer_amount = 0;
    if (L->cfg.slider == SLIDER_NEON && o->spr && f->shimmer_amount > 0) {
        // the energy sweep: runs along the track's neon edge and through the label, then rests
        const float *tr = o->spr->lay.track;
        float tt = fmodf(f->shimmer_time, 2.7f) / 2.1f;
        if (tt <= 1.f) {
            f->head_px = tr[0] - 0.25f * tr[2] + tt * 1.5f * tr[2];
            f->band_px = 0.11f * tr[2];
        }
    }
    if (!overlay) clock_glyphs(L, o, now, f);
    // the holographic emblem follows the pointer (the foil shifts with the "viewing angle")
    f->emblem_phase[0] = L->ptr_target[0];
    f->emblem_phase[1] = L->ptr_target[1];
    // scanline bands breathe only while a live scene redraws everything anyway (no frames of their own)
    f->glint_k = L->cfg.notify_glint != NG_OFF && !overlay ? glint_progress(&ui->glint, now) : -1.f;
    f->glint_discrete = glint_discrete(L);
    f->band_drift = o->scn.def && !o->scn.frozen && !o->scn.failed && L->cfg.send == SEND_FULL ? (float)fmod(now * 0.9, 1000.0) : 0.f;
}

// The neon sweep's footprint: the px span its light reaches (edge, glow, label) this frame; false when it rests.
// Beyond 2.75 bands it adds less than half a level (exp(-7.6) x the brightest gain, 2.4).
static bool sweep_span(const struct frame *f, float *x0, float *x1) {
    if (f->head_px < -1e8f || f->band_px <= 0) return false;
    *x0 = f->head_px - 2.75f * f->band_px;
    *x1 = f->head_px + 2.75f * f->band_px;
    return true;
}

// The neon slider's quad (FS_SLIDER draws its glow up to 40 units around the track): see draw_neon.
static void neon_quad(const struct layout *ly, float q[4]) {
    float m = 40 * ly->u * ly->s;
    q[0] = ly->track[0] - m;
    q[1] = ly->track[1] - m;
    q[2] = ly->track[0] + ly->track[2] + m;
    q[3] = ly->track[1] + ly->track[3] + m;
}

// What changed in a frame where only the slider's shimmer moved (sets f->partial and its rect, px). Classic: the
// slider text. Neon: where the sweep is now plus where it was in the last frame, the full height of the glow.
// Returns false when nothing changed (the sweep rests between passes, and rested last frame too).
bool lk_shimmer_damage(struct locker *L, struct output *o, struct frame *f) {
    if (!o->spr) return false;
    if (f->word_time >= 0 && !o->word_settled && !L->ui.word_canceled) {
        const struct sprite *w = &o->spr->s[SPR_WORD_CLEAN];
        f->partial = true;
        f->px = w->x; f->py = w->y;
        f->pw = w->w; f->ph = w->h;
        return true;
    }
    if (L->cfg.slider != SLIDER_NEON) {
        const struct sprite *t = &o->spr->s[SPR_SLIDER_TEXT];
        f->partial = true;
        f->px = (int)floorf(t->x) - 2;
        f->py = (int)floorf(t->y) - 2;
        f->pw = t->w + 4;
        f->ph = t->h + 4;
        return true;
    }
    float a0 = 1e9f, a1 = -1e9f, s0, s1, q[4];
    if (sweep_span(f, &s0, &s1)) a0 = s0, a1 = s1;
    if (o->sweep_x1 > o->sweep_x0) a0 = fminf(a0, o->sweep_x0), a1 = fmaxf(a1, o->sweep_x1);
    neon_quad(&o->spr->lay, q);
    a0 = fmaxf(a0, q[0]);
    a1 = fminf(a1, q[2]);
    if (a1 <= a0) return false;
    f->partial = true;
    f->px = (int)floorf(a0) - 1;
    f->py = (int)floorf(q[1]) - 1;
    f->pw = (int)ceilf(a1) + 1 - f->px;
    f->ph = (int)ceilf(q[3]) + 1 - f->py;
    return true;
}

// After any frame of the scene went out: remember where the sweep was lit (the next shimmer frame erases it).
void lk_frame_rendered(struct locker *L, struct output *o, const struct frame *f) {
    if (f->word_time >= 2.13f) o->word_settled = true;
    float s0, s1;
    if (L->cfg.slider == SLIDER_NEON && f->slider_alpha > 0.002f && sweep_span(f, &s0, &s1)) o->sweep_x0 = s0, o->sweep_x1 = s1;
    else o->sweep_x0 = o->sweep_x1 = 0;
}

static bool lock_anim_running(struct locker *L, double now) {
    return L->ui.lock_t0 > 0 && now - L->ui.lock_t0 < lk_lock_anim_len(L);
}

bool lk_animating(struct locker *L, double now) {
    struct ui *ui = &L->ui;
    if (L->state == LS_REVEAL || L->state == LS_UNLOCKING) return true;
    if (lock_anim_running(L, now)) return true;
    float target = ui->mode == UM_PASSWORD ? 1.f : 0.f;
    if (fabsf(ui->mode_t - target) > 0.001f) return true;
    if (!ui->dragging && !L->asking.pid && (fabsf(ui->knob) > 0.05f || fabsf(ui->knob_v) > 0.5f) && ui->mode == UM_SLIDE) return true;
    if (ui->shake_t0 > 0 && now - ui->shake_t0 < 0.6) return true;
    if (ui->msg_kind < MSG_LOCKOUT && ui->message[0] && now - ui->msg_t0 < 0.25) return true;
    if (ui->authenticating) return true;
    if (ui->snap_t0 > 0 && now - ui->snap_t0 < 0.5) return true;
    if (ui->spark > 0.01f && now - ui->spark_t < 0.6) return true;
    if (gems_animating(&ui->gems, now, ui->authenticating) && L->cfg.send != SEND_LOCKED_IN && L->use_gl) return true;
    if (L->cfg.notify_glint != NG_OFF && glint_running(&ui->glint, now) && !glint_discrete(L)) return true;
    return false;
}

// ------------------------------------------------------------------------------------------ outputs
struct output *lk_main_output(struct locker *L) {
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) if (o->main) return o;
    return wl_list_empty(&L->outputs) ? NULL : wl_container_of(L->outputs.next, o, link);
}

static void set_main(struct locker *L, struct output *m) {
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) {
        bool want = o == m || L->cfg.others == OTHERS_FULL;
        if (o->main != want) {
            o->main = want;
            o->dirty = true;
        }
    }
    L->hero_hint = m;
    stage_plan(L);
}

void lk_dirty_all(struct locker *L) {
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) o->dirty = true;
}

// Read-only Hyprland IPC: which monitor has focus (the full scene goes there).
static bool hypr_focused(char *name, size_t n) {
    const char *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE"), *rt = getenv("XDG_RUNTIME_DIR");
    if (!sig || !rt) return false;
    struct sockaddr_un sa = {.sun_family = AF_UNIX};
    if (snprintf(sa.sun_path, sizeof sa.sun_path, "%s/hypr/%s/.socket.sock", rt, sig) >= (int)sizeof sa.sun_path) return false;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return false;
    struct timeval tv = {0, 300000};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    bool ok = false;
    if (connect(fd, (struct sockaddr *)&sa, sizeof sa) == 0 && write_full(fd, "j/monitors", 10)) {
        size_t cap = 1 << 16, len = 0;
        char *buf = malloc(cap);
        while (buf && len < cap - 1) {
            ssize_t r = read(fd, buf + len, cap - 1 - len);
            if (r <= 0) break;
            len += (size_t)r;
        }
        if (buf) {
            buf[len] = 0;
            json_object *arr = json_tokener_parse(buf);
            for (size_t i = 0; arr && json_object_is_type(arr, json_type_array) && i < json_object_array_length(arr); i++) {
                json_object *m = json_object_array_get_idx(arr, i), *f, *nm;
                if (json_object_object_get_ex(m, "focused", &f) && json_object_get_boolean(f) && json_object_object_get_ex(m, "name", &nm)) {
                    snprintf(name, n, "%s", json_object_get_string(nm));
                    ok = true;
                }
            }
            if (arr) json_object_put(arr);
            free(buf);
        }
    }
    close(fd);
    return ok;
}

static void choose_main(struct locker *L) {
    char name[64] = "";
    struct output *o, *pick = NULL;
    if (L->cfg.main_output[0]) {
        wl_list_for_each(o, &L->outputs, link) if (!strcmp(o->name, L->cfg.main_output)) pick = o;
    }
    if (!pick && hypr_focused(name, sizeof name)) {
        wl_list_for_each(o, &L->outputs, link) if (!strcmp(o->name, name)) pick = o;
    }
    if (!pick) {
        wl_list_for_each(o, &L->outputs, link) if (!o->power_off) { pick = o; break; }
    }
    if (!pick) pick = lk_main_output(L);
    if (pick) set_main(L, pick);
}

void lk_output_added(struct locker *L, struct output *o) {
    o->dirty = true;
    if (L->lock) {
        LOGI("output added while locked: %s", o->name);
        wl_create_lock_surface(L, o);
        if (L->locked_event && lk_reveal_len(L) > 0 && !scene_reveal(L)) wl_create_overlay(L, o);
        if (L->cfg.others == OTHERS_FULL) o->main = true;
        // The only display went away and came back (a monitor switched off): the password field returns with it.
        struct output *m = lk_main_output(L);
        if (m && !m->main) set_main(L, m);
    }
    stage_plan(L);
}

void lk_output_removed(struct locker *L, struct output *o) {
    if (L->hero_hint == o) L->hero_hint = NULL;
    if (L->pointer_output == o) L->pointer_output = NULL;
    if (L->touch_output == o) L->touch_output = NULL;
    if (o->main) {
        o->main = false;
        struct output *x;
        wl_list_for_each(x, &L->outputs, link) if (x != o) { set_main(L, x); break; }
    }
}

void lk_output_configured(struct locker *L, struct output *o) { o->dirty = true; }

void lk_frame_done(struct locker *L, struct output *o) {
    if (L->locked_event) o->presented = true;
    if (o->sleep_frame) o->sleep_shown = true;  // only a frame drawn after the request (not one still in flight)
    o->sleep_frame = false;
    double now = now_s();
    if (lk_animating(L, now)) o->dirty = true;
    else if (shimmer_on(L, now) && o->main) o->shimmer_due = true;  // only the slider text moves
}

void lk_ov_frame_done(struct locker *L, struct output *o) {
    if (L->state == LS_REVEAL) o->ov_dirty = true;
}

void lk_locked(struct locker *L) {
    L->locked_event = true;
    if (L->state < LS_LOCKED) L->state = LS_LOCKED;
    L->t_locked = now_s();
    LOGI("locked (%.0f ms after the request)", (L->t_locked - L->t_lock_requested) * 1000);
    report(L, "locked");
    L->reported_locked = true;
    if (L->svc) services_set_locked_hint(L->svc, true);
    // The unlock overlay is mapped now, while nothing of it can be seen, so it is long past any layer open
    // animation and fully opaque by the time we unlock.
    if (lk_reveal_len(L) > 0 && !scene_reveal(L)) {  // CRT: a black overlay waits mapped (glass maps at unlock)
        struct output *o;
        wl_list_for_each(o, &L->outputs, link) wl_create_overlay(L, o);
    }
}

void lk_finished(struct locker *L) {
    L->finished_event = true;
    if (!L->locked_event) {
        LOGW("the compositor refused the lock (another locker is active?)");
        L->exit_code = EXIT_ALREADY;
    } else {
        LOGW("the compositor ended our lock (replaced by another lock client?)");
        L->exit_code = EXIT_LOST;
    }
    L->want_exit = true;
}

// ------------------------------------------------------------------------------------------ password
static int gem_slots(struct locker *L) {
    struct output *m = lk_main_output(L);
    return m && m->spr ? ui_gem_slots(&m->spr->lay, &L->cfg) : 16;
}

static void pw_clear(struct locker *L) {
    secure_wipe(L->pw, PW_MAX + 1);
    L->pw_len = 0;
    L->ui.pw_chars = 0;
    L->ui.dots_version++;
}

static void set_message(struct locker *L, enum message_kind kind, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static void set_message(struct locker *L, enum message_kind kind, const char *fmt, ...) {
    char buf[sizeof L->ui.message];
    buf[0] = 0;
    if (fmt) {
        va_list ap;
        va_start(ap, fmt);
        vsnprintf(buf, sizeof buf, fmt, ap);
        va_end(ap);
        // a cut never splits a UTF-8 character (pango would draw garbage)
        size_t n = strlen(buf);
        if (n == sizeof buf - 1) {
            size_t k = n;
            while (k > 0 && ((unsigned char)buf[k - 1] & 0xC0) == 0x80) k--;
            if (k > 0 && ((unsigned char)buf[k - 1] & 0xC0) == 0xC0) {
                unsigned char lead = (unsigned char)buf[k - 1];
                size_t need = lead >= 0xF0 ? 4 : lead >= 0xE0 ? 3 : 2;
                if (n - (k - 1) < need) buf[k - 1] = 0;
            }
        }
    }
    if (!strcmp(buf, L->ui.message) && L->ui.msg_kind == kind) return;
    if (buf[0]) LOGI("says: %s", buf);   // what the lock screen tells the user (never anything typed)
    snprintf(L->ui.message, sizeof L->ui.message, "%s", buf);
    L->ui.msg_kind = kind;
    L->ui.msg_t0 = now_s();
    L->ui.msg_version++;
    lk_dirty_all(L);
}

// PAM owns the tally. Refresh it at startup, on wake, and once per wall-clock second
// so a failure or reset in another PAM service also reaches a folded screen.
static int refresh_lockout(struct locker *L) {
    struct ui *ui = &L->ui;
    time_t now = time(NULL);
    time_t previous = ui->cooldown_until;
    time_t until = previous;
    int left = -1;
    if (!L->preview) {
        left = faillock_status(L->pam_service, &until);
        // A concurrent PAM writer can make the tally briefly unreadable.
        if (left < 0) until = previous;
    }
    ui->cooldown_checked = now;
    ui->cooldown_until = until == -1 || until > now ? until : 0;
    if (!ui->cooldown_until) {
        if (previous) {
            L->preview_tries = 3;
            set_message(L, MSG_TRY_AGAIN, "You can try again now.");
        }
        return left;
    }
    if (ui->msg_kind != MSG_LOCKOUT) {
        pw_clear(L);
        gems_reset(&ui->gems);
        ui->dragging = ui->sliding_axis = false;
        ui->knob = ui->knob_v = 0;
        ui->snap_t0 = 0;
        wl_set_cursor(L, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
    }
    if (ui->cooldown_until == -1) {
        set_message(L, MSG_LOCKOUT, LOCKED_FOR_GOOD);
    } else {
        char message[TEXT_MAX + 32];
        const char *copy = L->cfg.text[TX_COOLDOWN];
        if (!strstr(copy, "{time}")) copy = "Too many tries. Try again in {time}.";
        text_expand(copy, message, sizeof message, 0, (int)(ui->cooldown_until - now));
        set_message(L, MSG_LOCKOUT, "%s", message);
    }
    return left;
}

static bool input_locked_out(struct locker *L) {
    refresh_lockout(L);
    return L->ui.cooldown_until != 0;
}

// Anything else that happens first takes a Home Base question back.
static void stop_asking(struct locker *L) {
    if (!L->asking.pid) return;
    home_cancel(&L->asking);
    if (L->ui.msg_kind == MSG_INFO) set_message(L, MSG_HINT, NULL);
    lk_dirty_all(L);
}

// The boot clock runs through sleep and the other one does not, so the distance between them grows only by sleeping.
static void notice_sleep(struct locker *L) {
    double boot = boot_s(), ahead = boot - now_s(), slept = ahead - L->boot_ahead;
    if (L->boot_seen > 0 && slept > 0.5) {
        L->woke = L->boot_seen + slept;
        stop_asking(L);
    }
    L->boot_seen = boot;
    L->boot_ahead = ahead;
}

static void enter_password_mode(struct locker *L) {
    if (L->ui.mode == UM_PASSWORD) return;
    stop_asking(L);
    L->ui.word_canceled = true;
    L->ui.mode = UM_PASSWORD;
    L->ui.dragging = false;
    L->ui.dots_version++;
    lk_dirty_all(L);
}

static void leave_password_mode(struct locker *L) {
    stop_asking(L);
    pw_clear(L);
    gems_reset(&L->ui.gems);
    L->ui.mode = UM_SLIDE;
    L->ui.knob = 0;
    L->ui.knob_v = 0;
    L->ui.snap_t0 = 0;
    if (L->ui.msg_kind < MSG_LOCKOUT) set_message(L, MSG_HINT, NULL);
    lk_dirty_all(L);
}

static void start_unlock(struct locker *L);
static void ui_update_all(struct locker *L);
static void tour_step(struct locker *L, int dir);
static const struct scene_def *tour_scene(int k);

static void submit(struct locker *L) {
    struct ui *ui = &L->ui;
    if (ui->authenticating || L->state != LS_LOCKED) return;
    if (ui->cooldown_until) return;
    if (L->pw_len == 0) {
        set_message(L, MSG_HINT, "%s", L->cfg.text[TX_EMPTY]);
        return;
    }
    set_message(L, MSG_HINT, NULL);
    if (L->preview) {  // nothing is checked: any password "takes", the word "wrong" shows a miss
        L->preview_fail = (L->pw_len == 5 && !memcmp(L->pw, "wrong", 5));
        int shown = ui->pw_chars;
        pw_clear(L);
        ui->pw_chars = shown;
        ui->authenticating = true;
        ui->msg_t0 = now_s();
        L->preview_auth_at = now_s() + 0.45;
        ui->dots_version++;
        lk_dirty_all(L);
        return;
    }
    if (!auth_start(&L->auth, L->pam_service, L->pw, L->pw_len)) {
        pw_clear(L);
        set_message(L, MSG_ERROR, "Could not start the password check. Try again.");
        return;
    }
    int shown = ui->pw_chars;
    pw_clear(L);  // the helper has it now; we keep nothing
    ui->pw_chars = shown;  // ...but the dots stay on screen while it checks
    ui->authenticating = true;
    ui->msg_t0 = now_s();
    ui->dots_version++;
    lk_dirty_all(L);
}

static void auth_result(struct locker *L, enum auth_result r, char *msg);
static void auth_finished(struct locker *L) {
    char msg[192] = "";
    enum auth_result r = auth_poll(&L->auth, msg, sizeof msg);
    if (r == AUTH_PENDING) return;
    auth_result(L, r, msg);
}

static void auth_result(struct locker *L, enum auth_result r, char *msg) {
    struct ui *ui = &L->ui;
    ui->authenticating = false;
    ui->dots_version++;
    if (r == AUTH_OK) {
        LOGI("authenticated");
        ui->success_t0 = now_s();
        ui->cooldown_until = 0;
        L->preview_tries = 3;
        gems_fuse(&ui->gems, ui->success_t0);
        stage_kick(L, 0.8f, 0);  // the post stack's aberration kicks as the password takes
        L->consecutive_fails = 0;
        set_message(L, MSG_HINT, NULL);
        start_unlock(L);
        return;
    }
    if (r == AUTH_DENIED && !L->preview && L->state == LS_LOCKED &&
        ui->cooldown_until != -1 && ui->cooldown_until <= time(NULL))
        report(L, "denied");
    L->consecutive_fails++;
    LOGI("authentication failed (%d in a row)%s%s", L->consecutive_fails, msg[0] ? ": " : "", msg);
    ui->pw_chars = 0;
    ui->shake_t0 = now_s();
    stage_kick(L, 0, 1.f);
    gems_clear(&ui->gems, ui->shake_t0, GFX_DROP);
    int left;
    if (L->preview) {
        left = --L->preview_tries;
        int wait = L->moment == MOMENT_GUESS ? preview_wait() : 30;
        if (left == 0) ui->cooldown_until = wait ? time(NULL) + wait : -1;
        refresh_lockout(L);
    } else left = refresh_lockout(L);
    ui->tries_left = left;
    if (ui->cooldown_until) return;
    if (r == AUTH_ERROR) {
        LOGW("authentication error: %s", msg[0] ? msg : "(helper died)");
        set_message(L, MSG_ERROR, "Couldn't check that (%s). Try again.", msg[0] ? msg : "PAM error");
    } else if (msg[0] && strcmp(msg, "Authentication failure") != 0) {
        set_message(L, MSG_ERROR, "%s", msg);
    } else if (left > 0 && left <= 2) {
        char m[TEXT_MAX + 32];
        text_expand(L->cfg.text[TX_TRIES], m, sizeof m, left, 0);
        set_message(L, MSG_ERROR, "%s", m);
    } else {
        set_message(L, MSG_ERROR, "%s", L->cfg.text[TX_WRONG]);
    }
    lk_dirty_all(L);
}

static void pw_append(struct locker *L, const char *utf8) {
    size_t n = strlen(utf8);
    if (!n || L->pw_len + n > PW_MAX) return;
    memcpy(L->pw + L->pw_len, utf8, n);
    L->pw_len += n;
    L->pw[L->pw_len] = 0;
    L->ui.pw_chars++;
    L->ui.dots_version++;
    gems_add(&L->ui.gems, gem_slots(L), L->ui.pw_chars, now_s());
    if ((L->ui.msg_kind == MSG_HINT || L->ui.msg_kind == MSG_TRY_AGAIN) && L->ui.message[0]) set_message(L, MSG_HINT, NULL);
}

static void pw_backspace(struct locker *L) {
    if (!L->pw_len) return;
    size_t i = L->pw_len - 1;
    while (i > 0 && ((unsigned char)L->pw[i] & 0xC0) == 0x80) i--;
    secure_wipe(L->pw + i, L->pw_len - i);
    L->pw_len = i;
    L->ui.pw_chars--;
    L->ui.dots_version++;
    gems_backspace(&L->ui.gems, gem_slots(L), L->ui.pw_chars, now_s());
}

// ------------------------------------------------------------------------------------------ unlock
static void start_unlock(struct locker *L) {
    L->state = LS_UNLOCKING;
    L->ui.unlock_t0 = now_s();
    report(L, "unlocking");
    lk_dirty_all(L);
}

static void finish_lock_anim(struct locker *L) {
    // free every desktop capture: from here on nothing of it exists anymore
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) {
        if (o->cap_tex || o->cap.data) {
            output_free_capture(L, o);
            LOGD("capture of %s freed", o->name);
        }
    }
}

static void ui_update_all(struct locker *L) {
    struct output *o;
    double now = now_s();
    wl_list_for_each(o, &L->outputs, link) if (o->configured && o->spr) ui_update_sprites(L, o, now);
}

static bool scene_reveal(const struct locker *L) {
    return lk_reveal_len(L) > 0 && L->use_gl && (chill(L) || L->cfg.style == STYLE_GLASS);
}

// Glass/chill reveal: the overlay must show the scene in the very first unlocked frame. Hyprland reliably
// shows a layer surface's *first* buffer (its map) even when that happens while locked, but not a later
// buffer committed to an already mapped, hidden surface. So for these styles the overlay is created at
// unlock time (still locked) and mapped directly with the scene, read back into shm; GL takes over after.
bool lk_overlay_map_scene(struct locker *L, struct output *o) {
    if (L->state != LS_UNLOCKING || !scene_reveal(L) || !L->gl) return false;
    double sc = o->scale > 0 ? o->scale : 1;
    int pw = (int)lround(o->ov_lw * sc), ph = (int)lround(o->ov_lh * sc);
    if (pw < 1 || ph < 1) return false;
    if (o->ov_first.buffer && (o->ov_first.w != pw || o->ov_first.h != ph)) shm_buffer_destroy(&o->ov_first);
    if (!o->ov_first.buffer && !shm_buffer_create(L, &o->ov_first, pw, ph, pw * 4, WL_SHM_FORMAT_ARGB8888)) return false;
    double saved = L->ui.reveal_t0;
    L->ui.reveal_t0 = now_s();
    struct frame f;
    lk_frame_params(L, o, L->ui.reveal_t0, true, &f);
    L->ui.reveal_t0 = saved;
    if (!gl_render_to_shm(L, o, &f, &o->ov_first)) return false;
    if (o->ov_viewport) wp_viewport_set_destination(o->ov_viewport, o->ov_lw, o->ov_lh);
    wl_surface_attach(o->ov_surface, o->ov_first.buffer, 0, 0);
    wl_surface_damage_buffer(o->ov_surface, 0, 0, pw, ph);
    wl_surface_commit(o->ov_surface);
    wl_display_flush(L->display);
    return true;
}

static void follow_relock(struct locker *L);
static void do_unlock(struct locker *L) {
    double reveal = lk_reveal_len(L);
    struct output *o;
    if (L->preview) {  // the preview never unlocks anything: it acts out the reveal, then back to the lock screen
        double now = now_s();
        if (L->preview_reveal_t0 <= 0 && lk_reveal_len(L) > 0) {
            L->preview_reveal_t0 = L->ui.reveal_t0 = now;
            lk_dirty_all(L);
            return;
        }
        if (L->preview_reveal_t0 > 0 && now - L->preview_reveal_t0 < lk_reveal_len(L) + (L->follow ? 0.8 : 0.25)) return;
        L->preview_reveal_t0 = 0;
        L->ui.word_canceled = false;
        L->ui.word_start = 0;
        wl_list_for_each(o, &L->outputs, link) o->word_settled = false;
        L->state = LS_LOCKED;
        L->ui.success_t0 = 0;
        L->ui.unlock_t0 = 0;
        gems_reset(&L->ui.gems);
        leave_password_mode(L);
        L->ui.last_input = now_s();
        lk_dirty_all(L);
        follow_relock(L);
        return;
    }
    if (reveal > 0 && L->use_gl && scene_reveal(L) && L->unlock_at <= 0) {
        ui_update_all(L);  // green dots into the sprites first
        wl_list_for_each(o, &L->outputs, link) {
            if (!o->configured) continue;
            wl_overlay_destroy(o);
            wl_create_overlay(L, o);
        }
        wl_display_flush(L->display);
        L->unlock_at = now_s() + 0.15;  // deadline for the overlays to map
#ifdef BOUNCER_TEST_BUILD
        if (getenv("BOUNCER_TEST_UNLOCK_DELAY")) L->unlock_at = now_s() + atof(getenv("BOUNCER_TEST_UNLOCK_DELAY"));
#endif
        return;
    }
    bool overlay_ok = reveal > 0 && L->use_gl;
    if (overlay_ok) {
        wl_list_for_each(o, &L->outputs, link) if (o->configured && !o->ov_configured) overlay_ok = false;
    }
    if (L->unlock_at > 0 && !overlay_ok && now_s() < L->unlock_at) return;  // still mapping
    if (L->unlock_at > 0 && !overlay_ok) LOGW("unlock overlays did not map in time; revealing without them");
    L->ui.reveal_t0 = now_s();
    // Like the config watchdog, this also bounds a stall in dispatch.
    // SIGALRM ends only the locker. Without an "unlocked" record the
    // supervisor must replace it and require fresh authentication.
    alarm(3);
    bool confirmed = wl_unlock(L);
    alarm(0);
    if (!confirmed) {
        LOGE("the compositor did not confirm unlock");
        L->state = LS_DONE;
        L->exit_code = EXIT_FAIL;
        return;
    }
    services_set_locked_hint(L->svc, false);
    report(L, "unlocked");
    if (overlay_ok) {
        L->state = LS_REVEAL;
        wl_list_for_each(o, &L->outputs, link) o->ov_dirty = true;
    } else {
        wl_list_for_each(o, &L->outputs, link) wl_overlay_destroy(o);
        L->state = LS_DONE;
        L->exit_code = EXIT_UNLOCKED;
        L->want_exit = true;
    }
}

// ------------------------------------------------------------------------------------------ input
static void touch_input(struct locker *L) {
    L->ui.last_input = now_s();
    if (log_verbose) {
        static double last;
        if (L->ui.last_input - last > 1.0) {
            LOGD("input (pointer on %s)", L->pointer_output ? L->pointer_output->name : "-");
            last = L->ui.last_input;
        }
    }
    struct output *m = lk_main_output(L);
    if (m) m->dirty = true;
}

static void layout_name(struct locker *L) {
    struct ui *ui = &L->ui;
    ui->n_layouts = L->keymap ? (int)xkb_keymap_num_layouts(L->keymap) : 0;
    char out[24] = "";
    if (ui->n_layouts > 1 && L->xkb_state) {
        xkb_layout_index_t idx = xkb_state_serialize_layout(L->xkb_state, XKB_STATE_LAYOUT_EFFECTIVE);
        const char *nm = xkb_keymap_layout_get_name(L->keymap, idx);
        if (nm) {
            static const char *tbl[][2] = {{"English", "EN"}, {"French", "FR"}, {"German", "DE"}, {"Spanish", "ES"}, {"Italian", "IT"},
                                           {"Portuguese", "PT"}, {"Russian", "RU"}, {"Ukrainian", "UA"}, {"Polish", "PL"}, {"Czech", "CZ"},
                                           {"Swedish", "SE"}, {"Norwegian", "NO"}, {"Danish", "DK"}, {"Finnish", "FI"}, {"Dutch", "NL"},
                                           {"Greek", "GR"}, {"Turkish", "TR"}, {"Japanese", "JP"}, {"Korean", "KR"}, {"Chinese", "CN"},
                                           {"Arabic", "AR"}, {"Hebrew", "HE"}, {"Hungarian", "HU"}, {"Romanian", "RO"}, {"Belgian", "BE"},
                                           {"Swiss", "CH"}};
            const char *p = strchr(nm, '(');
            if (p && strlen(p) <= 5 && p[1] && strchr(p, ')') - p - 1 <= 3) {
                snprintf(out, sizeof out, "%.*s", (int)(strchr(p, ')') - p - 1), p + 1);
            } else {
                for (size_t i = 0; i < sizeof tbl / sizeof tbl[0]; i++)
                    if (!strncmp(nm, tbl[i][0], strlen(tbl[i][0]))) snprintf(out, sizeof out, "%s", tbl[i][1]);
                if (!out[0]) snprintf(out, sizeof out, "%.2s", nm);
            }
            for (char *c = out; *c; c++) *c = (char)toupper((unsigned char)*c);
        }
    }
    if (strcmp(out, ui->layout)) {
        snprintf(ui->layout, sizeof ui->layout, "%s", out);
        ui->dots_version++;
        lk_dirty_all(L);
    }
}

void lk_modifiers(struct locker *L) {
    if (!L->xkb_state) return;
    bool caps = xkb_state_mod_name_is_active(L->xkb_state, XKB_MOD_NAME_CAPS, XKB_STATE_MODS_LOCKED) > 0;
    if (caps != L->ui.caps) {
        L->ui.caps = caps;
        L->ui.dots_version++;
        lk_dirty_all(L);
    }
    layout_name(L);
}

// Neither a wake event nor entering the password field is an unlock gesture.
// Keep the normal password path for unknown or changing policy and recovery.
static void open_by_gesture(struct locker *L) {
    L->ui.success_t0 = now_s();
    gems_fuse(&L->ui.gems, L->ui.success_t0);
    start_unlock(L);
}

// `meant`: a whole swipe or its key, not a knob that was already near the end.
static void finish_gesture(struct locker *L, bool meant) {
    if (L->state != LS_LOCKED || L->ui.mode != UM_SLIDE || L->ui.authenticating || L->pw_len || L->asking.pid) return;
    int left = refresh_lockout(L);
    if (L->ui.cooldown_until) return;
    notice_sleep(L);
    if (L->swipe && (L->preview || (left > 0 && swipe_enabled()))) open_by_gesture(L);
    else if (!meant || L->preview || left <= 0 || !home_ask(&L->asking, &L->home, L->woke)) enter_password_mode(L);
}

// Home Base answers within a moment, and every answer but a clear yes is the password field.
static void poll_home(struct locker *L, double now) {
    struct ui *ui = &L->ui;
    if (!L->asking.pid) return;
    if (L->state != LS_LOCKED || ui->mode != UM_SLIDE || ui->authenticating || L->pw_len || ui->cooldown_until) {
        stop_asking(L);
        return;
    }
    int said = home_answer(&L->asking, &L->home);
    if (said < 0) {
        if (now - L->asking.started > ASK_QUIET && ui->msg_kind != MSG_INFO) set_message(L, MSG_INFO, "%s", L->cfg.text[TX_CHECKING]);
        return;
    }
    if (ui->msg_kind == MSG_INFO) set_message(L, MSG_HINT, NULL);
    int left = refresh_lockout(L);
    if (ui->cooldown_until) return;
    if (said && left > 0) open_by_gesture(L);
    else enter_password_mode(L);
}

static void follow_hands(struct locker *L);
static void follow_relock(struct locker *L);
static void process_key(struct locker *L, uint32_t key, bool repeat) {
    if (!L->xkb_state || L->state != LS_LOCKED) return;
    struct ui *ui = &L->ui;
    xkb_keysym_t sym = xkb_state_key_get_one_sym(L->xkb_state, key);
    bool ctrl = xkb_state_mod_name_is_active(L->xkb_state, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_EFFECTIVE) > 0;
    bool alt = xkb_state_mod_name_is_active(L->xkb_state, XKB_MOD_NAME_ALT, XKB_STATE_MODS_EFFECTIVE) > 0;
    bool logo = xkb_state_mod_name_is_active(L->xkb_state, XKB_MOD_NAME_LOGO, XKB_STATE_MODS_EFFECTIVE) > 0;
    touch_input(L);
    follow_hands(L);
    if (L->preview && !L->follow && ((ctrl && (sym == XKB_KEY_q || sym == XKB_KEY_Q)) || (sym == XKB_KEY_Escape && ui->mode == UM_SLIDE))) {
        L->want_exit = true;  // a preview closes like any window
        return;
    }
    if (L->tour && (sym == XKB_KEY_Right || sym == XKB_KEY_Left)) {
        tour_step(L, sym == XKB_KEY_Right ? 1 : -1);
        return;
    }
    bool locked_out = input_locked_out(L);
    if (locked_out && sym == XKB_KEY_Escape && ui->mode == UM_PASSWORD) leave_password_mode(L);
    switch (sym) {
    case XKB_KEY_Return:
    case XKB_KEY_KP_Enter:
        if (locked_out) return;
        if (ui->mode == UM_SLIDE && !repeat && ctrl && !alt && !logo &&
            xkb_state_mod_name_is_active(L->xkb_state, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_DEPRESSED) > 0)
            finish_gesture(L, true);
        else if (ui->mode == UM_SLIDE) enter_password_mode(L);
        else submit(L);
        return;
    case XKB_KEY_Escape:
        if (locked_out || ui->authenticating) return;
        if (L->pw_len) {
            pw_clear(L);
            gems_clear(&ui->gems, now_s(), GFX_SCATTER);
        } else leave_password_mode(L);
        lk_dirty_all(L);
        return;
    case XKB_KEY_BackSpace:
        if (locked_out || ui->authenticating) return;
        if (ctrl) {
            pw_clear(L);
            gems_clear(&ui->gems, now_s(), GFX_SCATTER);
        } else pw_backspace(L);
        lk_dirty_all(L);
        return;
    case XKB_KEY_XF86AudioPlay:
    case XKB_KEY_XF86AudioPause:
        if (L->cfg.media_controls) services_media_action(L->svc, 1);
        return;
    case XKB_KEY_XF86AudioNext:
        if (L->cfg.media_controls) services_media_action(L->svc, 2);
        return;
    case XKB_KEY_XF86AudioPrev:
        if (L->cfg.media_controls) services_media_action(L->svc, 0);
        return;
    default:
        break;
    }
    if (locked_out || ui->authenticating) return;
    if (ctrl && (sym == XKB_KEY_u || sym == XKB_KEY_U)) {
        pw_clear(L);
        gems_clear(&ui->gems, now_s(), GFX_SCATTER);
        lk_dirty_all(L);
        return;
    }
    if ((ctrl && !alt) || logo) return;  // shortcuts are not password characters (AltGr = ctrl+alt passes)
    char utf8[16];
    int n = xkb_state_key_get_utf8(L->xkb_state, key, utf8, sizeof utf8);
    if (n <= 0 || (unsigned char)utf8[0] < 0x20 || utf8[0] == 0x7f) return;
    if (ui->mode == UM_SLIDE) {
        if (sym == XKB_KEY_space) {  // space just opens the field, like Enter
            enter_password_mode(L);
            return;
        }
        enter_password_mode(L);
    }
    pw_append(L, utf8);
    secure_wipe(utf8, sizeof utf8);
    lk_dirty_all(L);
}

void lk_key(struct locker *L, uint32_t key, bool pressed) {
    if (!L->xkb_state) return;
    if (pressed) {
        stage_kick(L, 0.35f, 0);
        process_key(L, key, false);
        if (L->keymap && xkb_keymap_key_repeats(L->keymap, key) && L->repeat_rate > 0) {
            L->repeat_key = key;
            L->repeat_next = now_s() + L->repeat_delay / 1000.0;
        } else L->repeat_key = 0;
    } else if (key == L->repeat_key) {
        L->repeat_key = 0;
    }
}

static void slide_release(struct locker *L);
static bool in_rect(const float r[4], double x, double y) { return x >= r[0] && y >= r[1] && x < r[0] + r[2] && y < r[1] + r[3]; }

static void slide_release(struct locker *L) {
    struct ui *ui = &L->ui;
    struct output *m = lk_main_output(L);
    bool deliberate = ui->dragging || (ui->sliding_axis && ui->axis_steps >= 3);
    ui->dragging = ui->sliding_axis = false;
    float travel = m && m->spr ? m->spr->lay.knob_travel / m->spr->lay.s : 1;
    bool meant = deliberate && travel >= 80 && ui->knob - ui->knob0 >= travel * 0.7f;
    if (ui->knob >= travel * 0.86f && (!L->swipe || meant)) {
        ui->knob = travel;
        ui->knob_v = 0;
        ui->snap_t0 = now_s();  // neon: the charged snap flash; the field morphs in right after
        finish_gesture(L, meant);
    }
    wl_set_cursor(L, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
    lk_dirty_all(L);
}

static void slide_to(struct locker *L, double x_logical) {
    struct ui *ui = &L->ui;
    struct output *m = lk_main_output(L);
    float travel = m && m->spr ? m->spr->lay.knob_travel / m->spr->lay.s : 1;
    float before = ui->knob;
    ui->knob = clampf(ui->knob0 + (float)(x_logical - ui->drag_x0), 0, travel);
    ui->knob_v = 0;
    // drag energy for the sparks at the handle (decays in lk_frame_params)
    double now = now_s();
    double dt = now - ui->spark_t;
    float speed = dt > 0.001 ? fabsf(ui->knob - before) / (float)dt : 0;
    float cur = ui->spark * (float)exp(-dt / 0.18);
    ui->spark = fmaxf(cur, clampf(speed / 1400.f, 0, 1));
    ui->spark_t = now;
    if (m) m->dirty = true;
    if (L->cfg.slider == SLIDER_NEON && ui->knob >= travel * 0.985f) slide_release(L);  // reached the end: snap
}

static int button_at(struct locker *L, struct output *o, double lx, double ly) {
    if (!o->spr || !L->cfg.media_controls || !L->ui.media.present || !o->main) return -1;
    double x = lx * o->spr->lay.s, y = ly * o->spr->lay.s;
    for (int i = 0; i < 3; i++)
        if (in_rect(o->spr->lay.btn[i], x, y)) return i;
    return -1;
}

static void press_at(struct locker *L, struct output *o, double lx, double ly) {
    struct ui *ui = &L->ui;
    touch_input(L);
    follow_hands(L);
    if (L->state != LS_LOCKED || !o) return;
    bool locked_out = input_locked_out(L);
    if (!o->main) {  // clicked on a clock-only monitor: the full scene moves there
        set_main(L, o);
        return;
    }
    if (!o->spr) return;
    double x = lx * o->spr->lay.s, y = ly * o->spr->lay.s;
    int b = button_at(L, o, lx, ly);
    if (b >= 0) {
        services_media_action(L->svc, b);
        ui->hover_btn = b;
        o->dirty = true;
        return;
    }
    if (locked_out || ui->mode != UM_SLIDE || ui->sliding_axis || L->asking.pid) return;
    float kx[4];
    memcpy(kx, o->spr->lay.knob, sizeof kx);
    kx[0] += ui->knob * o->spr->lay.s;
    kx[0] -= 10;
    kx[1] -= 10;
    kx[2] += 20;
    kx[3] += 20;
    if (in_rect(kx, x, y)) {
        ui->word_canceled = true;
        ui->dragging = true;
        ui->drag_x0 = lx;
        ui->knob0 = ui->knob;
        wl_set_cursor(L, WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_GRABBING);
    } else if (in_rect(o->spr->lay.track, x, y)) {
        ui->knob_v = 260.f;  // tap on the track: the knob hops to say "drag me"
        o->dirty = true;
    }
}

void lk_pointer_motion(struct locker *L, struct output *o, double x, double y) {
    L->px = x;
    L->py = y;
    stage_pointer(L, o, x, y);
    L->pointer_output = o;
    if (L->state == LS_LOCKED && time(NULL) != L->ui.cooldown_checked) refresh_lockout(L);
    if (L->ui.dragging && L->pointer_down && !L->touch_output && o->main) {
        slide_to(L, x);
        touch_input(L);
    } else {
        int b = button_at(L, o, x, y);
        if (b != L->ui.hover_btn && L->ui.hover_btn >= 0) {
            L->ui.hover_btn = -1;
    L->ui.hot_btn = -1;
            o->dirty = true;
        }
        if (b != L->ui.hot_btn) {   // the hovered button goes white-hot
            L->ui.hot_btn = b;
            o->dirty = true;
        }
        if (o->spr && !L->ui.cooldown_until && L->ui.mode == UM_SLIDE && o->main) {
            float kx[4];
            memcpy(kx, o->spr->lay.knob, sizeof kx);
            kx[0] += L->ui.knob * o->spr->lay.s;
            bool over = in_rect(kx, x * o->spr->lay.s, y * o->spr->lay.s);
            wl_set_cursor(L, over ? WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_GRAB : b >= 0 ? WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_POINTER : WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT);
        }
    }
}

void lk_pointer_button(struct locker *L, uint32_t button, bool pressed) {
    if (pressed) stage_kick(L, 0.2f, 0);
    if (button != BTN_LEFT) {
        if (L->state == LS_LOCKED) refresh_lockout(L);
        touch_input(L);
        return;
    }
    if (L->touch_output) return;
    L->pointer_down = pressed;
    if (pressed) press_at(L, L->pointer_output, L->px, L->py);
    else {
        if (L->ui.hover_btn >= 0) {
            L->ui.hover_btn = -1;
    L->ui.hot_btn = -1;
            lk_dirty_all(L);
        }
        if (L->ui.dragging) slide_release(L);
    }
}

void lk_pointer_axis(struct locker *L, uint32_t axis, double value, bool stop) {
    struct ui *ui = &L->ui;
    touch_input(L);
    if (L->state != LS_LOCKED || input_locked_out(L) || ui->mode != UM_SLIDE || L->asking.pid || axis != WL_POINTER_AXIS_HORIZONTAL_SCROLL) return;
    if (stop) {
        if (ui->sliding_axis) slide_release(L);
        return;
    }
    // two-finger swipe right on a touchpad drags the knob (natural or not, rightward progress counts)
    struct output *m = lk_main_output(L);
    float travel = m && m->spr ? m->spr->lay.knob_travel / m->spr->lay.s : 1;
    ui->word_canceled = true;
    if (ui->dragging || !m || !m->spr) return;
    if (!ui->sliding_axis) {
        ui->knob0 = ui->knob;
        ui->axis_steps = 0;
    }
    if (value > 0) ui->axis_steps++;
    ui->sliding_axis = true;
    ui->knob = clampf(ui->knob + (float)fabs(value) * (value > 0 ? 1.f : -1.f), 0, travel);
    ui->knob_v = 0;
    ui->axis_last = now_s();
    if (m) m->dirty = true;
}

void lk_touch(struct locker *L, struct output *o, int kind, int32_t id, double x, double y) {
    struct ui *ui = &L->ui;
    if (kind == 0) {
        if (L->pointer_down || L->touch_output) return;  // one device drives the slider
        L->touch_output = o;
        L->touch_id = id;
        L->tx = x;
        L->ty = y;
        press_at(L, o, x, y);
    } else if (kind == 1) {
        if (id != L->touch_id || !L->touch_output) return;
        L->tx = x;
        if (ui->dragging) slide_to(L, x);
        touch_input(L);
    } else {
        if (!L->touch_output || (id != L->touch_id && kind == 2)) return;
        if (kind == 3) ui->dragging = false;  // a canceled touch is never a release
        if (ui->dragging) slide_release(L);
        if (ui->hover_btn >= 0) {
            ui->hover_btn = -1;
            lk_dirty_all(L);
        }
        L->touch_output = NULL;
    }
}

// ------------------------------------------------------------------------------------------ rendering
static void ensure_background(struct locker *L, struct output *o) {
    bool dark = stage_dark(L, o);
    int mx, my;   // with CRT curvature the wallpaper runs on past the frame (gl.c draws it there)
    crt_overscan(&L->cfg, o->pw, o->ph, &mx, &my);
    if (o->bg_surf && o->bg_w == o->pw && o->bg_h == o->ph && o->bg_mx == mx && o->bg_my == my && o->bg_dark == dark) return;
    if (o->pw <= 0) return;
    if (o->bg_surf) cairo_surface_destroy(o->bg_surf);
    double t0 = now_s();
    o->bg_surf = ui_render_background(&L->cfg, L->wp_loaded && !dark ? &L->wallpaper : NULL, o->pw + 2 * mx, o->ph + 2 * my, L->use_gl);
    o->bg_mx = mx;
    o->bg_my = my;
    o->bg_dark = dark;
    o->bg_w = o->pw;
    o->bg_h = o->ph;
    o->bg_valid = false;
    LOGD("background for %s: %.0f ms", o->name, (now_s() - t0) * 1000);
}

static void render_output(struct locker *L, struct output *o, double now) {
    if (o->needs_resize) {
        o->pw = (int)lround(o->lw * o->scale);
        o->ph = (int)lround(o->lh * o->scale);
        o->needs_resize = false;
    }
    struct frame f;
    // sprites + background are built lazily: the first frames of the CRT animation only need the capture
    bool scene_needed = true;
    if (!o->spr) {
        lk_frame_params(L, o, now, false, &f);
        scene_needed = f.lockout_notice || f.scene_alpha > 0 || f.kind == FK_SCENE;
    }
    if (scene_needed) {
        o->pw = (int)lround(o->lw * o->scale);
        o->ph = (int)lround(o->lh * o->scale);
        ui_update_sprites(L, o, now);
        ensure_background(L, o);
    }
    if (L->use_gl && o->cap_state == CAP_READY && !o->cap_tex) gl_upload_capture(L->gl, o);
    // spring the knob home when it is not held; an accepted swipe stays at the end, and so does one being asked about
    struct ui *ui = &L->ui;
    if (o->main && L->state <= LS_LOCKED && ui->mode == UM_SLIDE && !ui->dragging && !ui->sliding_axis && !L->asking.pid) {
        static double last;
        float dt = last > 0 ? (float)fmin(now - last, 0.05) : 0.016f;
        last = now;
        if (L->cfg.slider == SLIDER_NEON) {
            // springy, deliberate return: underdamped, bouncing off the start
            spring_step(&ui->knob, &ui->knob_v, 0, dt, 15.f, 0.42f);
            if (ui->knob < 0) {
                ui->knob = -ui->knob * 0.35f;
                ui->knob_v = -ui->knob_v * 0.38f;
            }
            if (fabsf(ui->knob) < 0.05f && fabsf(ui->knob_v) < 0.5f) ui->knob = ui->knob_v = 0;
        } else {
            spring_step(&ui->knob, &ui->knob_v, 0, dt, 17.f, 1.f);
            if (ui->knob < 0) ui->knob = 0, ui->knob_v = fabsf(ui->knob_v) * 0.2f;
        }
    }
    lk_frame_params(L, o, now, L->preview && L->preview_reveal_t0 > 0, &f);
    bool shim = !o->dirty && o->shimmer_due && o->spr && o->spr->s[SPR_SLIDER_TEXT].tex && lk_shimmer_damage(L, o, &f);
    if (!o->dirty && o->clock_due && o->spr) {
        // the clock's box (with room for the glitch and the glow), merged with the shimmer's rect
        const float *cb = o->spr->lay.clock;
        float m = o->spr->atlas.ok ? o->spr->atlas.pad : 20 * o->spr->lay.u * o->spr->lay.s;
        int x0 = (int)floorf(cb[0]), y0 = (int)floorf(cb[1] - m), x1 = (int)ceilf(cb[0] + cb[2]), y1 = (int)ceilf(cb[1] + cb[3] + m);
        if (shim) {
            x0 = x0 < f.px ? x0 : f.px;
            y0 = y0 < f.py ? y0 : f.py;
            x1 = x1 > f.px + f.pw ? x1 : f.px + f.pw;
            y1 = y1 > f.py + f.ph ? y1 : f.py + f.ph;
        }
        f.partial = true;
        f.px = x0;
        f.py = y0;
        f.pw = x1 - x0;
        f.ph = y1 - y0;
        shim = true;
    }
    if (!o->dirty && o->shimmer_due && !shim) {
        o->last_render = now;  // the sweep rests between passes: this frame would equal the last one
        if (!shimmer_on(L, now)) o->shimmer_due = false;
        return;
    }
    if (log_verbose) {
        static double last_log;
        static int count;
        count++;
        if (now - last_log > 2.0) {
            LOGD("render %s: %d frames in %.1fs (anim=%d shimmer=%d knob=%.3f v=%.3f mode_t=%.3f gems=%d)", o->name, count,
                 last_log > 0 ? now - last_log : 0.0, lk_animating(L, now), shimmer_on(L, now), ui->knob, ui->knob_v, ui->mode_t,
                 gems_animating(&ui->gems, now, ui->authenticating));
            count = 0;
            last_log = now;
        }
    }
    bool ok = L->use_gl ? gl_render_output(L, o, &f) : plain_render_output(L, o, &f);
    if (!ok) LOGW("render failed on %s", o->name);
    // a static frame drawn after a sleep request counts once presented, even if that happens before `locked`
    // (the request can arrive while the lock is still pending; nothing else may render after `locked`)
    if (ok && L->sleep_client_fd >= 0) o->sleep_frame = true;
    lk_frame_rendered(L, o, &f);
    o->last_render = now;
    o->dirty = false;
    o->shimmer_due = false;
    o->clock_due = false;
}

static void render_overlay(struct locker *L, struct output *o, double now) {
    struct frame f;
    lk_frame_params(L, o, now, true, &f);
    gl_render_overlay(L, o, &f);
    o->ov_dirty = false;
}

double lk_frame_interval(struct locker *L, double now) {
    if (lk_animating(L, now)) return chill(L) ? 1.0 / 40 : 1.0 / 60;
    if (lk_clock_animating(L, now)) return 1.0 / 30;
    if (shimmer_on(L, now)) return chill(L) ? 1.0 / 15 : 1.0 / 30;
    return 0;
}

// Renders what is due; returns the delay (s) until the next frame is wanted, or -1 for none.
static double render_due(struct locker *L, double now) {
    double next = -1;
    double iv = lk_frame_interval(L, now);
    struct output *o;
    // mode crossfade progress (shared by all outputs)
    struct ui *ui = &L->ui;
    static double last_mode;
    float target = ui->mode == UM_PASSWORD ? 1.f : 0.f;
    float dt = last_mode > 0 ? (float)fmin(now - last_mode, 0.05) : 0;
    last_mode = now;
    bool hold = ui->snap_t0 > 0 && now - ui->snap_t0 < 0.14;  // neon: let the snap flash land first
    {   // the arrival glint: one more frame when its light goes out (discrete: the only other frame)
        double gw = L->cfg.notify_glint != NG_OFF ? glint_wake(&ui->glint, now) : -1;
        if (gw == 0) lk_dirty_all(L);
        else if (gw > 0) next = gw;
    }
    if (ui->mode_t < target && !hold) ui->mode_t = fminf(target, ui->mode_t + dt / 0.30f);
    else if (ui->mode_t > target) ui->mode_t = fmaxf(target, ui->mode_t - dt / 0.30f);

    wl_list_for_each(o, &L->outputs, link) {
        if (L->state == LS_REVEAL) {
            if (!o->ov_surface || !o->ov_configured) continue;
            if (o->ov_frame_cb && now - o->last_render < 0.25) continue;  // waiting for the compositor
            if (o->ov_frame_cb) {  // no callback for a while (output off?): stop waiting
                wl_callback_destroy(o->ov_frame_cb);
                o->ov_frame_cb = NULL;
            }
            if (now - o->last_render >= 1.0 / 60 - 0.002) {
                render_overlay(L, o, now);
                o->last_render = now;
            } else next = next < 0 ? 1.0 / 60 : fmin(next, 1.0 / 60);
            continue;
        }
        if (!o->surface || !o->configured) continue;
        bool first = !o->committed;
        if (!first && o->power_off) continue;
        // a live background scene redraws the whole output at its own pace; the shimmer rides along
        if (o->scn.def && !o->scn.failed && L->state >= LS_LOCKED && L->state < LS_UNLOCKING) {
            double sw = -1;
            if (stage_due(L, o, now, &sw)) o->dirty = true;
            else if (sw > 0) next = next < 0 ? sw : fmin(next, sw);
            if (!o->scn.frozen) o->shimmer_due = false;
        }
        if (o->frame_cb && !first) continue;
        double word_wait = lk_word_wait(L, o, now);
        if (word_wait == 0) o->shimmer_due = true;
        else if (word_wait > 0) next = next < 0 ? word_wait : fmin(next, word_wait);
        if (lk_clock_animating(L, now) && L->state == LS_LOCKED) o->clock_due = true;  // a glitch is running
        if (!first && !o->dirty && !o->shimmer_due && !o->clock_due) continue;
        if (!first && iv > 0 && now - o->last_render < iv - 0.002) {
            double wait = iv - (now - o->last_render);
            next = next < 0 ? wait : fmin(next, wait);
            continue;
        }
        render_output(L, o, now);
    }
    if (iv > 0 && next < 0) next = iv;
    return next;
}

// ------------------------------------------------------------------------------------------ main loop
static void sleep_check(struct locker *L, double now) {
    if (L->sleep_client_fd < 0) return;
    bool all = L->locked_event;
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) if (o->configured && !o->power_off && !o->sleep_shown) all = false;
    if (all || now - L->sleep_requested > 2.5) {
        write_full(L->sleep_client_fd, all ? "ready\n" : "ready-timeout\n", all ? 6 : 14);
        close(L->sleep_client_fd);
        L->sleep_client_fd = -1;
    }
}

static void ready_check(struct locker *L, double now) {
    if (L->reported_ready || !L->locked_event) return;
    // `locked` is only sent once the compositor presented a lock frame on every powered output; without a
    // lock animation that frame already is the final scene, so that is "ready".
    if (!lock_anim_running(L, now) && L->ui.lock_t0 > 0) {
        report(L, "ready");
        L->reported_ready = true;
        return;
    }
    bool all = true;
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) if (o->configured && !o->power_off && !o->presented) all = false;
    if (all || now - L->t_locked > 1.5) {
        report(L, "ready");
        L->reported_ready = true;
    }
}

static void handle_ctl(struct locker *L) {
    int c = accept4(L->ctl_fd, NULL, NULL, SOCK_CLOEXEC);
    if (c < 0) return;
    struct ucred cr;
    socklen_t crl = sizeof cr;
    if (getsockopt(c, SOL_SOCKET, SO_PEERCRED, &cr, &crl) < 0 || cr.uid != getuid()) {
        close(c);
        return;
    }
    struct timeval tv = {0, 200000};
    setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    char buf[64] = "";
    ssize_t n = read(c, buf, sizeof buf - 1);
    if (n <= 0) {
        close(c);
        return;
    }
    buf[n] = 0;
    char *nl = strchr(buf, '\n');
    if (nl) *nl = 0;
    LOGD("ctl: %s", buf);
    if (!strcmp(buf, "status")) {
        const char *s = L->state == LS_LOCKED ? "locked" : L->state < LS_LOCKED ? "locking" : "unlocking";
        write_full(c, s, strlen(s));
        write_full(c, "\n", 1);
        close(c);
    } else if (!strcmp(buf, "ping")) {
        write_full(c, "pong\n", 5);
        close(c);
    } else if (!strcmp(buf, "sleep")) {
        // finish any lock animation now (no capture may survive into a suspend), present a static scene,
        // answer when every powered output has shown it
        if (L->sleep_client_fd >= 0) close(L->sleep_client_fd);
        L->sleep_client_fd = c;
        stop_asking(L);
        L->ui.dragging = L->ui.sliding_axis = false;
        L->ui.knob = L->ui.knob_v = 0;
        L->repeat_key = 0;
        L->sleep_requested = now_s();
        L->sleep_mode = true;  // an animation that has not started yet never starts
        if (lock_anim_running(L, now_s())) L->ui.lock_t0 = now_s() - lk_lock_anim_len(L) - 0.01;
        finish_lock_anim(L);
        L->ui.last_input = now_s() - L->cfg.shimmer_seconds - 1;  // shimmer off
        struct output *o;
        wl_list_for_each(o, &L->outputs, link) {
            o->sleep_frame = o->sleep_shown = false;  // a callback still due is for a frame from before it
            o->dirty = true;
        }
    } else if (!strcmp(buf, "resume")) {
        notice_sleep(L);
        stop_asking(L);
        if (L->state <= LS_LOCKED) {
            refresh_lockout(L);
            // Paint fresh buffers even if the compositor kept a pre-sleep callback pending.
            struct output *o;
            wl_list_for_each(o, &L->outputs, link) {
                if (o->frame_cb) wl_callback_destroy(o->frame_cb);
                o->frame_cb = NULL;
                o->dirty = true;
            }
        }
        write_full(c, "ok\n", 3);
        close(c);
    } else if (!strncmp(buf, "send ", 5)) {
        enum send_level lv = L->cfg.send;
        if (!strncmp(buf + 5, "chill", 5)) lv = SEND_CHILL;
        else if (!strncmp(buf + 5, "locked", 6)) lv = SEND_LOCKED_IN;
        else if (!strncmp(buf + 5, "full", 4)) lv = SEND_FULL;
        L->cfg.send = lv;
        if (lv == SEND_LOCKED_IN) L->cfg.no_anim = true;
        write_full(c, "ok\n", 3);
        close(c);
        stage_plan(L);
        lk_dirty_all(L);
    } else if (!strcmp(buf, "held")) {  // the power key asked for sleep and something holds it. Never says what.
        if (L->state == LS_LOCKED && !L->ui.cooldown_until && !L->ui.authenticating) {
            L->ui.last_input = now_s();
            set_message(L, MSG_INFO, "Can\xe2\x80\x99t sleep yet. Something is still running.");
            L->ui.note_until = now_s() + 4.0;
        }
        write_full(c, "ok\n", 3);
        close(c);
    } else if (!strcmp(buf, "calm")) {  // bail: stop every effect for the rest of this lock
        L->cfg.send = SEND_LOCKED_IN;
        L->cfg.no_anim = true;
        L->cfg.crt = CRT_OFF;
        write_full(c, "ok\n", 3);
        close(c);
        stage_plan(L);  // bail: the wallpaper, no scene
        lk_dirty_all(L);
    } else {
        write_full(c, "?\n", 2);
        close(c);
    }
}

static void poll_jobs(struct locker *L) {
    if (L->wp_job.fd >= 0) {
        int r = image_job_poll(&L->wp_job, &L->wallpaper);
        if (r != 0) {
            L->wp_loaded = r > 0;
            if (r > 0) {
                LOGD("wallpaper %dx%d loaded", L->wallpaper.w, L->wallpaper.h);
                struct output *o;
                wl_list_for_each(o, &L->outputs, link) {
                    if (o->bg_surf) cairo_surface_destroy(o->bg_surf);
                    o->bg_surf = NULL;
                    o->bg_w = o->bg_h = 0;
                    o->dirty = true;
                }
            } else LOGW("wallpaper could not be loaded");
        }
    }
    if (L->art_job.fd >= 0) {
        struct image img = {0};
        int r = image_job_poll(&L->art_job, &img);
        if (r > 0) {
            image_free(&L->ui.media.art);
            L->ui.media.art = img;
            L->ui.media_version++;
            lk_dirty_all(L);
        }
    }
}

static void preview_reload(struct locker *L);
static void follow_step(struct locker *L, double now);
static void follow_read(struct locker *L);
static bool follow_waits(const struct locker *L);
static void start_wallpaper(struct locker *L);
static int run(struct locker *L) {
    while (!L->want_exit) {
        double now = now_s();
        notice_sleep(L);
        // key repeat
        if (L->repeat_key && now >= L->repeat_next && L->repeat_rate > 0) {
            process_key(L, L->repeat_key, true);
            L->repeat_next = now + 1.0 / L->repeat_rate;
        }
        // wheel-style horizontal scrolling has no axis_stop: release after a pause
        if (L->ui.sliding_axis && now - L->ui.axis_last > 0.22) slide_release(L);
        // clock
        double wall = wall_s();
        if (wall >= L->next_minute) {
            L->next_minute = floor(wall / 60.0 + 1.0) * 60.0;
            L->ui.clock_version++;
            lk_dirty_all(L);
        }
        // live seconds: one clock-only redraw per second (the classic clock re-renders its text)
        if (lk_seconds(L) && wall >= L->next_second) {
            L->next_second = floor(wall) + 1.0;
            if (L->cfg.clock_style == CLK_CLASSIC || L->cfg.bands == BANDS_CLASSIC) L->ui.clock_version++;  // sprite clock
            struct output *o;
            wl_list_for_each(o, &L->outputs, link) o->clock_due = true;
        }
        // password field folds back when left alone
        if (L->ui.mode == UM_PASSWORD && !L->follow && !L->ui.authenticating && now - L->ui.last_input > L->cfg.password_seconds) {
            LOGD("password entry folded after being idle");
            leave_password_mode(L);
        }
        // lock animation finished: drop the capture
        if (L->ui.lock_t0 > 0 && now - L->ui.lock_t0 >= lk_lock_anim_len(L)) {
            struct output *o;
            bool any = false;
            wl_list_for_each(o, &L->outputs, link) any |= o->cap_tex || o->cap.data;
            if (any) finish_lock_anim(L);
        }
        if (L->state == LS_UNLOCKING && now - L->ui.unlock_t0 >= success_len(L) + unlock_fade_len(L)) do_unlock(L);
        if (L->tour && L->ui.mode == UM_SLIDE && L->tour_next > 0 && now >= L->tour_next) tour_step(L, 1);
        if (L->preview && L->ui.authenticating && now >= L->preview_auth_at) {
            char none[4] = "";
            auth_result(L, L->preview_fail ? AUTH_FAIL : AUTH_OK, none);
        }
        if (follow_waits(L) && now >= L->act_at) follow_step(L, now);
        gems_gc(&L->ui.gems, now);
        if (L->state == LS_REVEAL && now - L->ui.reveal_t0 >= lk_reveal_len(L) + 0.02) {
            struct output *o;
            wl_list_for_each(o, &L->outputs, link) wl_overlay_destroy(o);
            wl_display_flush(L->display);
            L->state = LS_DONE;
            L->exit_code = EXIT_UNLOCKED;
            break;
        }
        if (L->state == LS_DONE) break;
        if (L->ui.note_until > 0 && now >= L->ui.note_until) {   // checked at least once a second (cooldown_checked)
            L->ui.note_until = 0;
            if (L->ui.msg_kind == MSG_INFO) set_message(L, MSG_HINT, NULL);
        }
        poll_jobs(L);
        poll_home(L, now);
        // the lock animation starts with the first frame actually rendered
        if (L->state <= LS_LOCKED && (!L->preview || L->ui.cooldown_until) &&
            time(NULL) != L->ui.cooldown_checked) refresh_lockout(L);
        double next = render_due(L, now);
        if (L->ui.lock_t0 <= 0) {
            struct output *o;
            wl_list_for_each(o, &L->outputs, link) if (o->committed) { L->ui.lock_t0 = now; break; }
        }
        ready_check(L, now);
        sleep_check(L, now);

        // ---- wait
        int timeout = next < 0 ? -1 : (int)ceil(next * 1000);
        double until_minute = L->next_minute - wall_s();
        int tm = (int)ceil(until_minute * 1000) + 5;
        if (timeout < 0 || tm < timeout) timeout = tm;
        if (lk_seconds(L)) {
            int ts = (int)ceil((L->next_second - wall_s()) * 1000) + 2;
            if (ts < 0) ts = 0;
            if (timeout < 0 || ts < timeout) timeout = ts;
        }
        if (L->state <= LS_LOCKED && (!L->preview || L->ui.cooldown_until)) {
            int tc = (int)ceil((L->ui.cooldown_checked + 1.0 - wall_s()) * 1000) + 2;
            if (tc > 1000) tc = 1000;
            if (tc < 0) tc = 0;
            if (timeout < 0 || tc < timeout) timeout = tc;
        }
        if (L->repeat_key) {
            int tr = (int)ceil((L->repeat_next - now) * 1000);
            if (tr < 0) tr = 0;
            if (timeout < 0 || tr < timeout) timeout = tr;
        }
        if (L->ui.sliding_axis && (timeout < 0 || timeout > 60)) timeout = 60;
        if (L->ui.mode == UM_PASSWORD && !L->follow && !L->ui.authenticating) {
            int tp = (int)ceil((L->ui.last_input + L->cfg.password_seconds - now) * 1000) + 5;
            if (tp < 0) tp = 0;
            if (timeout < 0 || tp < timeout) timeout = tp;
        }
        if (L->ui.lock_t0 > 0 && lock_anim_running(L, now) && (timeout < 0 || timeout > 20)) timeout = 20;
        if ((L->wp_job.fd >= 0 || L->art_job.fd >= 0) && (timeout < 0 || timeout > 200)) timeout = 200;
        if (!L->reported_ready && L->locked_event && (timeout < 0 || timeout > 100)) timeout = 100;
        if (L->sleep_client_fd >= 0 && (timeout < 0 || timeout > 100)) timeout = 100;
        if (L->state == LS_UNLOCKING || L->state == LS_REVEAL) timeout = timeout < 0 || timeout > 8 ? 8 : timeout;
        if (L->tour && L->tour_next > 0) {
            int tt = (int)ceil((L->tour_next - now) * 1000) + 1;
            if (tt < 0) tt = 0;
            if (timeout < 0 || tt < timeout) timeout = tt;
        }
        if (L->preview && L->ui.authenticating) {
            int tp = (int)ceil((L->preview_auth_at - now) * 1000) + 1;
            if (tp < 0) tp = 0;
            if (timeout < 0 || tp < timeout) timeout = tp;
        }
        if (follow_waits(L)) {
            int ta = (int)ceil((L->act_at - now) * 1000) + 1;
            if (ta < 0) ta = 0;
            if (timeout < 0 || ta < timeout) timeout = ta;
        }
        if (L->asking.pid && (timeout < 0 || timeout > 100)) timeout = 100;
        int st = services_timeout_ms(L->svc);
        if (st >= 0 && (timeout < 0 || st < timeout)) timeout = st;

        struct pollfd pfd[17];
        int n = 0;
        pfd[n++] = (struct pollfd){wl_display_get_fd(L->display), POLLIN, 0};
        int auth_i = -1, ctl_i = -1, wp_i = -1, art_i = -1, ino_i = -1, say_i = -1;
        if (L->follow) { say_i = n; pfd[n++] = (struct pollfd){STDIN_FILENO, POLLIN, 0}; }
        if (L->preview && L->inotify_fd > 0) { ino_i = n; pfd[n++] = (struct pollfd){L->inotify_fd, POLLIN, 0}; }
        if (L->auth.fd >= 0) { auth_i = n; pfd[n++] = (struct pollfd){L->auth.fd, POLLIN, 0}; }
        if (L->ctl_fd >= 0) { ctl_i = n; pfd[n++] = (struct pollfd){L->ctl_fd, POLLIN, 0}; }
        if (L->wp_job.fd >= 0) { wp_i = n; pfd[n++] = (struct pollfd){L->wp_job.fd, POLLIN, 0}; }
        if (L->art_job.fd >= 0) { art_i = n; pfd[n++] = (struct pollfd){L->art_job.fd, POLLIN, 0}; }
        if (L->asking.pid) pfd[n++] = (struct pollfd){L->asking.fd, POLLIN, 0};
        int svc_i = n;
        n += services_pollfds(L->svc, pfd + n, 17 - n);

        while (wl_display_prepare_read(L->display) != 0) wl_display_dispatch_pending(L->display);
        if (wl_display_flush(L->display) < 0 && errno != EAGAIN) {
            wl_display_cancel_read(L->display);
            LOGE("lost the Wayland connection");
            return EXIT_LOST;
        }
        int r = poll(pfd, (nfds_t)n, timeout);
        if (r < 0 && errno != EINTR) {
            wl_display_cancel_read(L->display);
            return EXIT_FAIL;
        }
        if (r > 0 && (pfd[0].revents & POLLIN)) {
            if (wl_display_read_events(L->display) < 0) {
                LOGE("lost the Wayland connection");
                return EXIT_LOST;
            }
        } else wl_display_cancel_read(L->display);
        if (pfd[0].revents & (POLLERR | POLLHUP)) {
            LOGE("Wayland connection closed");
            return EXIT_LOST;
        }
        // Apply a queued resume before processing Wayland input or composing another frame.
        if (ctl_i >= 0 && (pfd[ctl_i].revents & POLLIN)) handle_ctl(L);
        if (wl_display_dispatch_pending(L->display) < 0) {
            LOGE("Wayland protocol error %d", wl_display_get_error(L->display));
            return EXIT_LOST;
        }
        if (auth_i >= 0 && pfd[auth_i].revents) auth_finished(L);
        if (ino_i >= 0 && (pfd[ino_i].revents & POLLIN)) preview_reload(L);
        if (say_i >= 0 && pfd[say_i].revents) follow_read(L);
        (void)wp_i;
        (void)art_i;
        if (n > svc_i || services_timeout_ms(L->svc) == 0) services_dispatch(L->svc);
    }
    return L->exit_code;
}

// ------------------------------------------------------------------------------------------ setup
void lk_wallpaper_path(const struct config *cfg, char path[PATH_MAX]) {
    snprintf(path, PATH_MAX, "%s", cfg->bg == BG_IMAGE && cfg->bg_image[0] ? cfg->bg_image : cfg->wallpaper);
    if (!path[0]) {
        // remembered by the deck hook / the last lock: Noctalia's current wallpaper
        char p[PATH_MAX];
        snprintf(p, sizeof p, "%s/bouncer/wallpaper", bro_state_dir());
        char *t = read_file(p, PATH_MAX - 1, NULL);
        if (t) {
            char *nl = strchr(t, '\n');
            if (nl) *nl = 0;
            if (t[0] == '/' && access(t, R_OK) == 0) snprintf(path, PATH_MAX, "%s", t);
            free(t);
        }
    }
}

static void start_wallpaper(struct locker *L) {
    L->wp_job.fd = -1;
    L->art_job.fd = -1;
    char path[PATH_MAX];
    lk_wallpaper_path(&L->cfg, path);
    if (!path[0]) return;
    // decode straight to the size the background is built at (GL: blurred at 1/2 or 1/4 resolution)
    int maxw = 0, maxh = 0;
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) {
        int w = o->mode_w > 0 ? o->mode_w : 1920, h = o->mode_h > 0 ? o->mode_h : 1080;
        if (w > maxw) maxw = w;
        if (h > maxh) maxh = h;
    }
    if (maxw <= 0) maxw = 1920, maxh = 1080;
    int div = !L->use_gl ? 1 : L->cfg.style == STYLE_GLASS ? 4 : 2;
    // contain-fit, then the background cover-fits: allow the long side to overshoot by the aspect ratio
    maxw = maxw / div * 3 / 2;
    maxh = maxh / div * 3 / 2;
    if (!image_job_start(&L->wp_job, path, maxw, maxh, false, 4000)) LOGW("cannot start the wallpaper decoder");
}

static void sigterm(int sig) {
    (void)sig;
    // Never unlock on a signal. Leaving the process ends it; the session stays locked (fail-closed) and
    // the supervisor brings a new locker in.
    _exit(128 + SIGTERM);
}

// ------------------------------------------------------------------------------------------ preview
static void preview_config(struct locker *L) {
    config_defaults(&L->cfg);
    config_load(&L->cfg);
    if (L->follow) {  // the option on show is seen at its best, as in the stills
        preview_overrides(L);
        config_motif(&L->cfg, L->show_motif);
        L->cfg.send = SEND_FULL;
        L->cfg.bailed = false;
    } else for (int i = 0; i < L->n_cli; i++)
        if (!config_apply_cli(&L->cfg, L->cli_k[i], L->cli_v[i])) fprintf(stderr, "preview: --%s %s: not applied\n", L->cli_k[i], L->cli_v[i]);
    if (L->tour && tour_scene(L->tour_i)) config_apply_cli(&L->cfg, "background", tour_scene(L->tour_i)->name);
    config_finish(&L->cfg);
    ui_check_fonts(&L->cfg);
    if (config_problems.n) {
        fprintf(stderr, "preview: %d problem%s in the options (the lock screen skips these values):\n", config_problems.n, config_problems.n == 1 ? "" : "s");
        for (int i = 0; i < config_problems.n; i++) fprintf(stderr, "  %s\n", config_problems.msg[i]);
    }
}

// bouncer.toml or the deck changed: read everything again and redraw
static void preview_apply(struct locker *L);
static void preview_reload(struct locker *L) {
    char buf[4096];
    while (read(L->inotify_fd, buf, sizeof buf) > 0) {}
    preview_apply(L);
}

// the tour: the hero scenes, one after another
static int tour_count(void) {
    int n = 0;
    for (int i = 0; i < scene_count(); i++) n += !strcmp(scene_at(i)->kind, "hero");
    return n;
}
static const struct scene_def *tour_scene(int k) {
    for (int i = 0; i < scene_count(); i++)
        if (!strcmp(scene_at(i)->kind, "hero") && k-- == 0) return scene_at(i);
    return NULL;
}
static void tour_step(struct locker *L, int dir) {
    int n = tour_count();
    if (n <= 0) return;
    L->tour_i = ((L->tour_i + dir) % n + n) % n;
    L->tour_next = now_s() + 10.0;
    preview_apply(L);
    const struct scene_def *d = tour_scene(L->tour_i);
    if (d) fprintf(stderr, "tour %d/%d: %s - %s\n", L->tour_i + 1, n, d->name, d->title);
}

// An option for the other monitors is seen on one of them: the window plays the second screen.
static void follow_plan(struct locker *L) {
    static struct output hero = {.main = true};
    struct output *o = wl_container_of(L->outputs.next, o, link);
    bool other = !strcmp(L->show, "background.ambient") || !strcmp(L->show, "monitors.others");
    snprintf(o->name, sizeof o->name, "%s", other ? "PREVIEW-2" : L->cfg.main_output[0] ? L->cfg.main_output : "PREVIEW-1");
    snprintf(hero.name, sizeof hero.name, "%s", L->cfg.main_output[0] ? L->cfg.main_output : "PREVIEW-1");
    if (other) wl_list_insert(&L->outputs, &hero.link);
    o->main = !other || L->cfg.others == OTHERS_FULL;
    L->hero_hint = other ? &hero : o;
    stage_plan(L);
    if (other) wl_list_remove(&hero.link);
}

static void preview_apply(struct locker *L) {
    char wp[PATH_MAX], next[PATH_MAX];
    lk_wallpaper_path(&L->cfg, wp);
    preview_config(L);
    if (!L->follow) fprintf(stderr, "preview: options reloaded (preset %s)\n", L->cfg.preset);
    struct output *o;
    wl_list_for_each(o, &L->outputs, link) {
        if (o->spr) {
            o->spr->built_static = false;
            o->spr->atlas.ok = false;
        }
        o->dirty = true;
        if (L->follow) {  // a scene that is still the right one runs on (stage_plan), and words leave the wallpaper be
            if (strncmp(L->show, "text.", 5)) o->bg_w = 0;
            continue;
        }
        if (L->gl) scene_release(&o->scn);
        memset(&o->scn, 0, sizeof o->scn);
        if (o->bg_surf) cairo_surface_destroy(o->bg_surf);
        o->bg_surf = NULL;
        o->bg_valid = false;
        o->dirty = true;
    }
    lk_wallpaper_path(&L->cfg, next);
    if (strcmp(wp, next)) start_wallpaper(L);
    L->ui.clock_version++;
    L->ui.status_version++;
    L->ui.media_version++;
    if (L->follow) follow_plan(L);
    else stage_plan(L);
    lk_dirty_all(L);
}

// ---- preview --follow: Studio shows the window inside its page and names the option in hand, one JSON object a
// line: {"show": KEY, "value": VALUE}. The screen then does what that option is about, again and again, until a
// hand takes over. The end of stdin is the end of the page.
enum follow_act { ACT_NONE, ACT_HANDS, ACT_AGAIN, ACT_UNLOCK, ACT_MISS, ACT_GLINT, ACT_KICK, ACT_WORD, ACT_SLIDE, ACT_SWIPE, ACT_GUESS };

static enum follow_act follow_act_for(const char *key) {
    static const struct { const char *key; enum follow_act act; } acts[] = {
        {"preset", ACT_UNLOCK}, {"look.transition", ACT_UNLOCK}, {"look.gems", ACT_UNLOCK}, {"text.success", ACT_UNLOCK},
        {"text.wrong", ACT_MISS}, {"text.tries", ACT_MISS}, {"text.cooldown", ACT_AGAIN},
        {"widgets.notify_glint", ACT_GLINT}, {"crt.kicks", ACT_KICK},
        {"text.slide_effect", ACT_WORD}, {"look.slider", ACT_SLIDE},
    };
    for (size_t i = 0; i < sizeof acts / sizeof acts[0]; i++)
        if (!strcmp(key, acts[i].key)) return acts[i].act;
    return ACT_NONE;
}

// Nothing is staged while the last frame is still unseen: a page at rest wakes nobody.
static bool follow_waits(const struct locker *L) {
    if (!L->follow || L->act_at <= 0) return false;
    struct output *o = wl_container_of(L->outputs.next, o, link);
    return !o->frame_cb;
}

static void follow_stage(struct locker *L) {
    double now = now_s();
    struct ui *ui = &L->ui;
    static const enum follow_act moments[] = {
        [MOMENT_FIELD] = ACT_UNLOCK, [MOMENT_SWIPE] = ACT_SWIPE, [MOMENT_GUESS] = ACT_GUESS, [MOMENT_WAIT] = ACT_AGAIN,
    };
    enum preview_pose pose = !L->moment ? preview_pose_for(L->show) : L->moment == MOMENT_SWIPE ? POSE_IDLE : POSE_PASSWORD;
    enum follow_act act = L->moment ? moments[L->moment] : follow_act_for(L->show);
    finish_lock_anim(L);
    pw_clear(L);
    preview_stage(L, L->show, (act == ACT_UNLOCK && !L->moment) || act == ACT_MISS ? POSE_IDLE : act == ACT_GLINT ? POSE_NOTIFICATIONS : pose, now);
    L->state = LS_LOCKED;
    L->preview_reveal_t0 = 0;
    L->preview_auth_at = now + 1e6;  // "checking" is a line to look at here
    ui->lock_t0 = now - 60;
    ui->last_input = now;
    if (preview_typed(L, L->show, pose) && act != ACT_UNLOCK) {
        for (int i = 0; i < 7; i++) gems_add(&ui->gems, gem_slots(L), i + 1, now - 3.0 + i * 0.1);
        ui->pw_chars = 7;
    }
    L->act = act;
    L->act_step = 0;
    if (act == ACT_GUESS) L->preview_tries = L->moment_n ? L->moment_n : INT_MAX;
    L->act_at = act == ACT_NONE ? 0 : now + (act == ACT_AGAIN ? L->moment_n == 10 ? 14 : 25 : act == ACT_UNLOCK || act == ACT_MISS || act >= ACT_SWIPE ? 0.9 : 0.3);
    lk_dirty_all(L);
}

// A hand on the lock screen has it to itself; the show goes on some seconds after it leaves.
static void follow_hands(struct locker *L) {
    if (!L->follow) return;
    if (L->act != ACT_HANDS && L->ui.pw_chars && L->state == LS_LOCKED && !L->ui.authenticating) {
        pw_clear(L);
        gems_reset(&L->ui.gems);
    }
    L->act = ACT_HANDS;
    L->act_at = now_s() + 8;
    L->preview_auth_at = now_s() + 0.45;
}

static void follow_relock(struct locker *L) {
    if (!L->follow) return;
    struct output *o = lk_main_output(L);
    if (o && anim_enabled(L) && preview_desktop(L, o)) L->ui.lock_t0 = now_s();
    if (L->act == ACT_UNLOCK || L->act == ACT_SWIPE) L->act_step = 0, L->act_at = now_s() + lk_lock_anim_len(L) + 1.8;
}

static void follow_step(struct locker *L, double now) {
    struct ui *ui = &L->ui;
    int step = L->act_step++;
    switch ((enum follow_act)L->act) {
    case ACT_NONE:
        L->act_at = 0;
        return;
    case ACT_HANDS:
    case ACT_AGAIN:
        if (L->state == LS_LOCKED && !ui->authenticating && !ui->dragging) follow_stage(L);
        else L->act_at = now + 1;
        return;
    case ACT_UNLOCK:
    case ACT_MISS: {
        int typed = L->act == ACT_MISS ? 5 : 7;
        ui->last_input = now;
        if (step == 0) {
            ui->pw_chars = 0;
            gems_reset(&ui->gems);
            enter_password_mode(L);
            L->act_at = now + 0.4;
        } else if (step <= typed) {
            char one[2] = {L->act == ACT_MISS ? "wrong"[step - 1] : 'x', 0};
            pw_append(L, one);
            L->act_at = now + (step == typed ? 0.5 : 0.11);
        } else if (step == typed + 1) {
            // the third miss of a row says how many are left; the first says only that it was wrong
            L->preview_tries = !strcmp(L->show, "text.tries") ? 3 : 4;
            submit(L);
            L->act_at = now + (L->act == ACT_MISS ? 4.2 : 6);
        } else follow_stage(L);
        lk_dirty_all(L);
        return;
    }
    case ACT_GLINT:
        ui->notif_count = 1 + step % 3;
        ui->status_version++;
        glint_arrive(&ui->glint, L->cfg.notify_glint, URG_CRITICAL, now);
        lk_dirty_all(L);
        L->act_at = now + 3.2;
        return;
    case ACT_KICK:
        stage_kick(L, 0.8f, 0);
        lk_dirty_all(L);
        L->act_at = now + 2.2;
        return;
    case ACT_WORD: {
        struct output *o = lk_main_output(L);
        ui->word_canceled = false;
        ui->word_start = 0;
        if (o) o->word_settled = false;
        lk_dirty_all(L);
        L->act_at = now + 5;
        return;
    }
    case ACT_GUESS:
        ui->last_input = now;
        if (step > 1000) follow_stage(L);
        else if (ui->cooldown_until) {  // long enough to read
            L->act_step = 1001;
            L->act_at = now + 10;
        } else if (step % 6 < 5) {
            char one[2] = {"wrong"[step % 6], 0};
            pw_append(L, one);
            L->act_step = step % 6 + 1;
            L->act_at = now + 0.05;
        } else {
            submit(L);
            L->act_step = 0;
            L->act_at = now + 1.05;
        }
        lk_dirty_all(L);
        return;
    case ACT_SWIPE:
    case ACT_SLIDE: {
        struct output *o = lk_main_output(L);
        float travel = o && o->spr ? o->spr->lay.knob_travel / o->spr->lay.s : 0;
        const int push = 34;
        const float far = L->act == ACT_SWIPE ? 1 : 0.78f;
        if (step < push) {
            float t = (float)step / (float)push;
            ui->dragging = true;
            ui->drag_x0 = 0;
            ui->knob0 = 0;
            slide_to(L, travel * far * t * t * (3 - 2 * t));
            L->act_at = now + 0.016;
        } else if (L->act == ACT_SWIPE) {
            ui->dragging = false;
            if (step == push) finish_gesture(L, true);
            else follow_stage(L);
            L->act_at = now + 6;
        } else {
            ui->dragging = false;
            lk_dirty_all(L);
            L->act_step = 0;
            L->act_at = now + 2.6;
        }
        return;
    }
    }
}

static void follow_show(struct locker *L, json_object *said) {
    json_object *key, *value;
    if (!json_object_object_get_ex(said, "show", &key) || !json_object_object_get_ex(said, "value", &value)) return;
    const char *name = json_object_get_string(key);
    if (!name) return;
    if (!strncmp(name, "bouncer.", 8)) name += 8;  // another page's row for one of ours
    if (preview_moment(L, name, json_object_get_string(value))) {
        snprintf(L->show, sizeof L->show, "%s", name);
        L->show_motif[0] = 0;
        L->n_cli = 0;
        return;
    }
    // the Decks page asks for a Deck's shape: it is seen on the background that draws it
    bool motif = !strcmp(name, "motif");
    const char *canon = config_canonical_key(motif ? "background" : name);
    snprintf(L->show, sizeof L->show, "%s", canon ? canon : "");
    snprintf(L->show_motif, sizeof L->show_motif, "%s", motif && value ? json_object_get_string(value) : "");
    snprintf(L->show_value, sizeof L->show_value, "%s", motif ? "motif" : json_object_is_type(value, json_type_string) ?
             json_object_get_string(value) : json_object_to_json_string_ext(value, JSON_C_TO_STRING_PLAIN));
    L->cli_k[0] = L->show;
    L->cli_v[0] = L->show_value;
    L->n_cli = canon && !json_object_is_type(value, json_type_null) ? 1 : 0;
}

static void follow_read(struct locker *L) {
    ssize_t n = read(STDIN_FILENO, L->follow_in + L->follow_len, sizeof L->follow_in - 1 - L->follow_len);
    if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR)) {
        L->want_exit = true;
        return;
    }
    if (n < 0) return;
    L->follow_len += (size_t)n;
    L->follow_in[L->follow_len] = 0;
    // a slider can say more than one value a frame: only the last one is drawn
    char was[sizeof L->show];
    snprintf(was, sizeof was, "%s", L->show);
    bool heard = false;
    char *line = L->follow_in, *end;
    for (; (end = strchr(line, '\n')); line = end + 1) {
        *end = 0;
        json_object *said = json_tokener_parse(line);
        if (said && json_object_is_type(said, json_type_object)) follow_show(L, said), heard = true;
        if (said) json_object_put(said);
    }
    L->follow_len = strlen(line);
    memmove(L->follow_in, line, L->follow_len + 1);
    if (L->follow_len == sizeof L->follow_in - 1) L->follow_len = 0;  // no line is this long
    if (!heard) return;
    bool same = !strcmp(was, L->show), tube = !strncmp(L->show, "crt.", 4), wall = !strcmp(L->show, "background.blur") || !strcmp(L->show, "background.dim");
    if (same && (tube || wall)) {
        // a slider in the hand: the tube is drawn over the finished screen, and blur and dim touch the wallpaper alone
        preview_config(L);
        struct output *o = wl_container_of(L->outputs.next, o, link);
        if (wall) o->bg_w = 0;
        else if (o->spr) o->spr->built_static &= strcmp(L->show, "crt.curvature") != 0;
        lk_dirty_all(L);
        return;
    }
    preview_apply(L);
    // the same option with another value goes on with what it was doing
    if (!same || L->moment || L->act == ACT_NONE || L->act == ACT_HANDS || strstr(L->show, "text.") == L->show) follow_stage(L);
}

// `bouncer preview [--size WxH] [--shot FILE.png] [--OPTION VALUE]...`: the lock screen in a window, live,
// with the real renderer - nothing is locked, no password is checked (any one "unlocks" the preview, the
// word "wrong" shows a miss), and bouncer.toml / the deck are re-read when saved. --shot renders one frame
// to a PNG instead (offscreen; no window), for onboarding thumbnails.
int preview_main(int argc, char **argv) {
    static struct locker Ls;
    struct locker *L = &Ls;
    G = L;
    L->status_fd = -1;
    L->ctl_fd = -1;
    L->sleep_client_fd = -1;
    L->auth.fd = -1;
    L->inotify_fd = -1;
    L->ui.hover_btn = -1;
    L->ui.hot_btn = -1;
    L->ui.tries_left = -1;
    L->preview = true;
    L->swipe = swipe_enabled();
    L->preview_tries = 3;
    auth_forbidden = true;
    int W = 1280, H = 720;
    const char *shot = NULL;
    enum preview_pose pose = POSE_IDLE;
    bool pose_set = false;
    bool single = false;
    char *moment = NULL;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--size") && i + 1 < argc) sscanf(argv[++i], "%dx%d", &W, &H);
        else if (!strcmp(argv[i], "--shot") && i + 1 < argc) shot = argv[++i];
        else if ((!strcmp(argv[i], "--preview-state") || !strcmp(argv[i], "--state")) && i + 1 < argc) {
            const char *name = argv[++i];
            static const char *const poses[] = {"idle", "playing", "alerts", "password", "wrong", "glint", "glint-settled"};
            pose_set = false;
            for (int p = 0; p < (int)(sizeof poses / sizeof poses[0]); p++) {
                if (!strcmp(name, poses[p])) pose = (enum preview_pose)p, pose_set = true;
            }
            if (!strcmp(name, "notifications")) pose = POSE_NOTIFICATIONS, pose_set = true;
            if (!pose_set) {
                fprintf(stderr, "preview: --preview-state expects idle, playing, alerts, password, wrong, glint or glint-settled\n");
                return EXIT_USAGE;
            }
        }
        else if (!strcmp(argv[i], "--moment") && i + 1 < argc) moment = argv[++i];
        else if (!strcmp(argv[i], "--verbose") || !strcmp(argv[i], "-v")) log_verbose = true;
        else if (!strcmp(argv[i], "--tour")) L->tour = true;
        else if (!strcmp(argv[i], "--follow")) L->follow = true;
        else if (!strcmp(argv[i], "--single")) single = true;
        else if (!strncmp(argv[i], "--", 2) && i + 1 < argc && L->n_cli < (int)(sizeof L->cli_k / sizeof L->cli_k[0])) {
            L->cli_k[L->n_cli] = argv[i] + 2;
            L->cli_v[L->n_cli++] = argv[++i];
        } else {
            fprintf(stderr, "usage: bouncer preview [--size WxH] [--shot FILE.png [--preview-state STATE]] [--preset P] [--bands B] [--clock C] [--background S] [--crt L] ...\n");
            return EXIT_USAGE;
        }
    }
    if (W < 320 || H < 240 || W > 7680 || H > 4320) W = 1280, H = 720;
    if (moment) {
        char *value = strchr(moment, '=');
        if (value) *value++ = 0;
        if (!shot || !value || !preview_moment(L, moment, value)) {
            fprintf(stderr, "preview: --moment takes KEY=VALUE from Passwords or Home Base, and requires --shot\n");
            return EXIT_USAGE;
        }
    }
    if (shot) return render_preview_shot(L, shot, W, H, pose);
    if (pose_set) {
        fprintf(stderr, "preview: --preview-state requires --shot\n");
        return EXIT_USAGE;
    }
    // one preview window at a time for HyprBro Customize (--single): a second one just leaves - the open one
    // re-reads the deck by itself. Every preview takes the lock so the customizer never opens a second.
    if (L->follow) fcntl(STDIN_FILENO, F_SETFL, fcntl(STDIN_FILENO, F_GETFL) | O_NONBLOCK);
    else {
        char lp[PATH_MAX];
        snprintf(lp, sizeof lp, "%s/bouncer-preview.lock", bro_runtime_dir());
        int lf = open(lp, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
        if (lf >= 0 && flock(lf, LOCK_EX | LOCK_NB) != 0) {
            if (single) return 0;
            close(lf);
        }
    }
    if (getenv("BOUNCER_DEBUG")) log_verbose = true;
    ui_fonts_init();
    preview_config(L);
    L->pw = mmap(NULL, PW_MAX + 1, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (L->pw == MAP_FAILED) return EXIT_INIT;
    mlock(L->pw, PW_MAX + 1);
    if (!wl_setup(L)) return EXIT_INIT;
    struct output *o = wl_create_preview_window(L, W, H);
    if (!o) return EXIT_INIT;
    for (int i = 0; i < 4 && !o->configured; i++) wl_display_roundtrip(L->display);
    L->gl = gl_init(L->display);
    L->use_gl = L->gl != NULL;
    if (L->follow && (!L->use_gl || gl_software())) {
        fprintf(stderr, "preview: no graphics card here, so the page keeps its pictures\n");
        return EXIT_INIT;
    }
    stage_load_rig(L);
    if (L->follow) L->rig.on_ac = true;  // on battery the scene would hold still, and it is being chosen
    snprintf(L->auto_scene, sizeof L->auto_scene, "monolith");
    L->scene_seed = (float)fmod(now_s() * 0.618, 1.0);
    o->main = true;
    set_main(L, o);
    ui_prewarm(&L->cfg);
    L->state = LS_LOCKED;
    L->locked_event = true;
    L->ui.lock_t0 = now_s() - 60;  // no lock animation (there is no desktop capture to collapse)
    start_wallpaper(L);
    L->ui.last_input = now_s();
    L->next_minute = floor(wall_s() / 60.0 + 1.0) * 60.0;
    L->next_second = floor(wall_s()) + 1.0;
    L->ui.clock_version = L->ui.status_version = L->ui.media_version = L->ui.dots_version = 1;
    if (L->tour) {
        L->tour_next = now_s() + 10.0;
        const struct scene_def *d = tour_scene(0);
        if (d) fprintf(stderr, "tour 1/%d: %s - %s (arrows step, Esc quits)\n", tour_count(), d->name, d->title);
    }
    if (L->follow) follow_stage(L);  // sample player, battery and notifications, as in the stills
    else L->svc = services_start(L);
    // live reload: watch the directories of bouncer.toml and the deck
    L->inotify_fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (L->inotify_fd >= 0) {
        const char *paths[2] = {config_user_path(), getenv("HYPRBRO_DECK")};
        char defdeck[PATH_MAX];
        snprintf(defdeck, sizeof defdeck, "%s/deck.json", bro_state_dir());
        if (!paths[1] || !paths[1][0]) paths[1] = defdeck;
        for (int i = 0; i < 2; i++) {
            char d[PATH_MAX];
            snprintf(d, sizeof d, "%s", paths[i]);
            char *sl = strrchr(d, '/');
            if (sl) *sl = 0;
            inotify_add_watch(L->inotify_fd, d, IN_CLOSE_WRITE | IN_MOVED_TO);
        }
    }
    if (!L->follow) fprintf(stderr, "preview: nothing is locked. Drag the slider or type (any password plays the unlock, \"wrong\" plays a miss).\n"
                    "preview: save %s and it shows here. Esc or Ctrl+Q closes.\n", config_user_path());
    int rc = run(L);
    secure_wipe(L->pw, PW_MAX + 1);
    services_stop(L->svc);
    wl_teardown(L);
    if (L->gl) gl_destroy(L->gl);
    L->gl = NULL;
    wl_disconnect(L);
    return rc == EXIT_UNLOCKED || rc == 0 ? 0 : rc;
}

int locker_main(int argc, char **argv) {
    static struct locker Ls;
    struct locker *L = &Ls;
    G = L;
    L->inotify_fd = -1;  // (0 would be stdin)
    L->status_fd = -1;
    L->ctl_fd = -1;
    L->sleep_client_fd = -1;
    L->auth.fd = -1;
    L->ui.hover_btn = -1;
    L->ui.hot_btn = -1;
    L->ui.tries_left = -1;
    log_open("bouncer");
    config_defaults(&L->cfg);
    bool safe = false;
    for (int i = 2; i < argc; i++)
        if (!strcmp(argv[i], "--safe")) safe = true;
    if (safe) {
        // a previous locker died before or after locking: compiled defaults only (no deck, no bouncer.toml)
        config_load_safe(&L->cfg);
        LOGW("safe mode: built-in look only (the deck and bouncer.toml are skipped this time)");
    } else {
        // user-written config must never hang the lock: if parsing takes longer than 3 s, SIGALRM ends this
        // locker before it locked anything and the supervisor starts a safe one
        alarm(3);
        config_load(&L->cfg);
        L->swipe = swipe_enabled();
        home_load(&L->home);
        alarm(0);
    }
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--no-anim")) L->cfg.no_anim = true;
        else if (!strcmp(argv[i], "--plain")) L->cfg.style = STYLE_PLAIN;
        else if (!strcmp(argv[i], "--recover")) L->recover = true;
        else if (!strcmp(argv[i], "--locked-pam") && i + 1 < argc)
            snprintf(L->cfg.pam_service, sizeof L->cfg.pam_service, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--sleep")) L->sleep_mode = true;
        else if (!strcmp(argv[i], "--verbose")) log_verbose = true;
        else if (!strcmp(argv[i], "--style") && i + 1 < argc) {
            const char *s = argv[++i];
            L->cfg.style = !strcmp(s, "glass") ? STYLE_GLASS : !strcmp(s, "plain") ? STYLE_PLAIN : STYLE_CRT;
        } else if (!strcmp(argv[i], "--status-fd") && i + 1 < argc) L->status_fd = atoi(argv[++i]);
    }
    if (L->status_fd >= 0) fcntl(L->status_fd, F_SETFD, FD_CLOEXEC);
    if (L->recover) L->swipe = false, L->home.n = 0;
    L->test = is_test_build();
    signal(SIGPIPE, SIG_IGN);
    signal(SIGHUP, SIG_IGN);
    signal(SIGTERM, sigterm);
    signal(SIGINT, sigterm);

    if (!L->test) {
        if (!pam_service_resolve(L->cfg.pam_service, L->pam_service, sizeof L->pam_service)) {
            LOGE("no usable PAM service (%s or login) - refusing to lock a session nobody could unlock", L->cfg.pam_service);
            return EXIT_INIT;
        }
    } else snprintf(L->pam_service, sizeof L->pam_service, "test");
    char policy[72];
    if (strpbrk(L->pam_service, "\r\n")) return EXIT_INIT;
    snprintf(policy, sizeof policy, "pam %.63s", L->pam_service);
    report(L, policy);
    LOGI("bouncer %s%s: style %s, send %s%s%s, PAM service %s", BOUNCER_VERSION, L->test ? " (TEST BUILD)" : "", style_name(L->cfg.style),
         send_name(L->cfg.send), L->cfg.no_anim ? ", no-anim" : "", L->recover ? ", recover" : "", L->pam_service);

    L->pw = mmap(NULL, PW_MAX + 1, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (L->pw == MAP_FAILED) return EXIT_INIT;
    mlock(L->pw, PW_MAX + 1);
    madvise(L->pw, PW_MAX + 1, MADV_DONTDUMP);

    if (!wl_setup(L)) return EXIT_INIT;
#ifdef BOUNCER_TEST_BUILD
    // The test build must never lock the live session (its password is public). The test harness passes
    // the live compositor's pid; we compare it with the pid on the other end of our Wayland socket.
    {
        const char *forbid = getenv("BOUNCER_TEST_FORBID_PID");
        struct ucred cr;
        socklen_t crl = sizeof cr;
        if (!forbid || getsockopt(wl_display_get_fd(L->display), SOL_SOCKET, SO_PEERCRED, &cr, &crl) < 0) {
            LOGE("test build: BOUNCER_TEST_FORBID_PID is required (and the compositor pid must be readable)");
            return EXIT_USAGE;
        }
        char list[256];
        snprintf(list, sizeof list, "%s", forbid);
        char *save = NULL;
        for (char *t = strtok_r(list, ", ", &save); t; t = strtok_r(NULL, ", ", &save)) {
            if (atoi(t) == cr.pid) {
                LOGE("test build: refusing to lock compositor pid %d (the live session)", cr.pid);
                return EXIT_USAGE;
            }
        }
        LOGI("test build: compositor pid %d is not the live one, ok", cr.pid);
    }
#endif
    if (L->already_locked && !L->recover) {
        LOGW("the session is already locked");
        return EXIT_ALREADY;
    }
    // listen before the slower setup: a "sleep" request in the first moments must find us (it is queued
    // in the socket's backlog and answered from the main loop once the lock is on screen)
    L->ctl_fd = ctl_listen();
    if (wl_list_empty(&L->outputs)) LOGW("no outputs right now; locking anyway (surfaces follow hot-plug)");
    choose_main(L);
    // Without a lock animation (sleep, no-anim, a crashed locker's replacement) nothing needs GL for the
    // first frame: lock at once (each surface gets an instant black frame), set up GL behind it.
    bool want_anim = !L->cfg.no_anim && !L->recover && !L->sleep_mode && L->cfg.style != STYLE_PLAIN && L->cfg.send != SEND_LOCKED_IN;
    if (!want_anim) {
        if (!wl_lock(L)) return EXIT_INIT;
        L->state = LS_LOCKING;
        report(L, "locking");
        wl_display_roundtrip(L->display);  // configure -> black frames out before the slower setup below
    }
    if (L->cfg.style != STYLE_PLAIN) {
        L->gl = gl_init(L->display);
        L->use_gl = L->gl != NULL;
        if (!L->use_gl) LOGW("no GL: plain rendering");
    }
    if (!safe) stage_load_rig(L);
    snprintf(L->auto_scene, sizeof L->auto_scene, "%s", getenv("BOUNCER_AUTO_SCENE") ? getenv("BOUNCER_AUTO_SCENE") : "monolith");
    L->scene_seed = (float)fmod(now_s() * 0.618, 1.0);
    stage_plan(L);
    ui_fonts_init();
    ui_check_fonts(&L->cfg);
    ui_prewarm(&L->cfg);
    if (want_anim) {
        // capture first (animated styles only): it is what the first lock frame shows
        if (anim_enabled(L) && L->screencopy) {
            double t0 = now_s();
            bool any = wl_capture_all(L, 250);
            LOGD("capture %s in %.0f ms", any ? "ok" : "failed", (now_s() - t0) * 1000);
        }
        if (!wl_lock(L)) return EXIT_INIT;
        L->state = LS_LOCKING;
        report(L, "locking");
    }
    if (safe) enter_password_mode(L);
    else start_wallpaper(L);
    L->ui.last_input = now_s();
    L->next_minute = floor(wall_s() / 60.0 + 1.0) * 60.0;
    L->next_second = floor(wall_s()) + 1.0;
    L->ui.clock_version = 1;
    L->ui.status_version = 1;
    L->ui.media_version = 1;
    L->ui.dots_version = 1;
    L->svc = services_start(L);
    if (L->locked_event && L->svc) services_set_locked_hint(L->svc, true);

    int rc = run(L);

    // leaving: never unlock here. If we did not unlock above, the compositor stays locked.
    if (L->auth.fd >= 0) auth_cancel(&L->auth);
    secure_wipe(L->pw, PW_MAX + 1);
    if (L->ctl_fd >= 0) {
        close(L->ctl_fd);
        unlink(ctl_socket_path());
    }
    services_stop(L->svc);
    if (rc == EXIT_UNLOCKED) {
        wl_teardown(L);
        if (L->gl) gl_destroy(L->gl);
        L->gl = NULL;
        wl_disconnect(L);
    }
    LOGI("exit %d", rc);
    return rc;
}

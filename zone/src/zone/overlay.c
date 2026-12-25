// overlay.c - the saver on every output (wlr-layer-shell overlay), or in a preview window.
//
//   hyprbro-zone saver [--saver NAME] [--duration S] [--no-lock] [--manual] [--lock-cmd CMD] [--fps N]
//                      [--outputs A,B] [--start-at S] [--no-fade]      (the last three: Lift scenarios)
//   hyprbro-zone preview NAME [--size WxH] [--duration S]
//   hyprbro-zone preview --follow                                  (inside Studio's page: common/follow.c)
//
// Saver lifecycle: (capture outputs for capture savers) -> map one overlay per output -> animate at <= fps
// with a reduced internal resolution (viewporter upscales) -> at T draw the hand-off still once and stop
// rendering -> start the lock command detached -> hold the still until hyprland_lock_notifier says
// `locked` (then layers are hidden anyway) -> exit 2. Any real input (key/button/scroll/pointer travel)
// or SIGUSR1/SIGTERM/SIGINT -> surfaces destroyed at once -> exit 0. Exit 3: the lock never came; 4: refused
// (Send says locked-in); 1: error.
// SPDX-License-Identifier: MIT
#include "saver.h"
#include "zone.h"

#include "hyprland-lock-notify-v1-client-protocol.h"
#include "wlr-layer-shell-unstable-v1-client-protocol.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { EXIT_DISMISSED = 0, EXIT_ERROR = 1, EXIT_LOCKED = 2, EXIT_NOLOCK = 3, EXIT_REFUSED = 4 };

static volatile sig_atomic_t g_dismiss;
static void on_signal(int s) { g_dismiss = 1; }

struct run {
    struct bro_app app;
    const struct saver_ops *ops;
    struct saver_ctx c;
    struct saver_view views[BRO_MAX_OUT];
    bool view_ok[BRO_MAX_OUT];
    bool final_drawn[BRO_MAX_OUT];
    double t0, last_t[BRO_MAX_OUT];
    bool preview, manual, dismissed, locked;
    bool evdi[BRO_MAX_OUT];
    bool stall[BRO_MAX_OUT];
    int nframes[BRO_MAX_OUT];   // test seam: this output "never presents" (ZONE_TEST_STALL_OUTPUT, test mode only)
    double ptr_x, ptr_y, ptr_travel;
    bool ptr_known;
    struct hyprland_lock_notification_v1 *lockn;
};

static void lk_locked(void *data, struct hyprland_lock_notification_v1 *n) { ((struct run *)data)->locked = true; }
static void lk_unlocked(void *data, struct hyprland_lock_notification_v1 *n) {}
static const struct hyprland_lock_notification_v1_listener lock_listener = {lk_locked, lk_unlocked};

static void dismiss(struct run *r, const char *why) {
    if (r->dismissed || r->preview) return;
    LOGI("dismissed by %s at t=%.1fs", why, bro_now() - r->t0);
    r->dismissed = true;
}

static void on_any(struct bro_app *a, const char *what, void *ud) { dismiss(ud, what); }

static void on_pointer(struct bro_app *a, enum bro_ptr_ev ev, struct bro_out *o, double x, double y, uint32_t button,
                       bool pressed, void *ud) {
    struct run *r = ud;
    if (ev == BRO_PTR_ENTER) {
        r->ptr_x = x;
        r->ptr_y = y;
        r->ptr_known = true;
        return;
    }
    if (ev != BRO_PTR_MOTION) return;
    if (r->ptr_known) r->ptr_travel += hypot(x - r->ptr_x, y - r->ptr_y);
    r->ptr_x = x;
    r->ptr_y = y;
    r->ptr_known = true;
    // a resting hand can jitter a pixel or two; a manual start may still have the hand on the mouse
    double grace = r->manual ? 0.6 : 0.15;
    if (bro_now() - r->t0 < grace) {
        r->ptr_travel = 0;
        return;
    }
    if (r->ptr_travel > 6) dismiss(r, "pointer motion");
}

// DisplayLink/evdi outputs have no vblank pacing and every frame costs CPU compression + USB
// (docs/perf/idle-and-displaylink.md): savers tick at half rate there.
static bool is_evdi(const char *name) {
    if (!name[0]) return false;
    DIR *d = opendir("/sys/class/drm");
    if (!d) return false;
    struct dirent *e;
    bool evdi = false;
    while ((e = readdir(d)) && !evdi) {
        const char *dash = strchr(e->d_name, '-');
        if (strncmp(e->d_name, "card", 4) || !dash || strcmp(dash + 1, name)) continue;
        char p[600], t[600];
        snprintf(p, sizeof p, "/sys/class/drm/%s/device/driver", e->d_name);
        ssize_t n = readlink(p, t, sizeof t - 1);
        if (n > 0) {
            t[n] = 0;
            const char *b = strrchr(t, '/');
            evdi = b && !strcmp(b + 1, "evdi");
        }
    }
    closedir(d);
    return evdi;
}

static void spawn_detached(const char *cmd) {
    pid_t p = fork();
    if (p == 0) {
        setsid();
        pid_t q = fork();
        if (q == 0) {
            int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
            if (fd >= 0) {
                dup2(fd, 0);
                if (!getenv("ZONE_LOCK_STDOUT")) dup2(fd, 1);
            }
            execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
            _exit(127);
        }
        _exit(0);
    }
    if (p > 0) waitpid(p, NULL, 0);
}

static bool make_views(struct run *r) {
    struct bro_app *a = &r->app;
    for (int i = 0; i < a->nouts; i++) {
        struct bro_out *o = &a->outs[i];
        if (o->closed) continue;
        o->rscale = r->c.scale;
        struct saver_view *v = &r->views[i];
        memset(v, 0, sizeof *v);
        v->index = i;
        if (r->ops->needs_capture && o->cap.ready) {
            if (!o->es) continue;   // texture is created after the EGL context is current (first frame)
        }
    }
    return true;
}

static void draw_out(struct run *r, int i, double t) {
    struct bro_app *a = &r->app;
    struct bro_out *o = &a->outs[i];
    if (!bro_out_begin(a, o)) return;
    struct saver_view *v = &r->views[i];
    v->w = o->bw;
    v->h = o->bh;
    v->fb = 0;
    if (!r->view_ok[i]) {
        if (r->ops->needs_capture && o->cap.ready && !v->cap_tex) {
            v->cap_tex = bro_capture_texture(&o->cap, &v->cap_bgra, &v->cap_yflip);
            v->cap_w = o->cap.w;
            v->cap_h = o->cap.h;
        }
        if (r->ops->view_init && !r->ops->view_init(&r->c, v)) LOGW("%s: view init failed on %s", r->ops->name, o->name);
        r->view_ok[i] = true;
    }
    double dt = r->last_t[i] > 0 ? t - r->last_t[i] : 1.0 / r->c.fps;
    r->last_t[i] = t;
    bro_gpu_timer_begin();
    r->ops->draw(&r->c, v, t, dt);
    bro_gpu_timer_end();
    r->nframes[i]++;
    if (!r->preview && !o->opaque_set && t >= r->c.fade_in + 0.05) bro_out_set_opaque(a, o, true);
    bro_out_end(a, o, true);
}

static void free_captures(struct run *r) {
    for (int i = 0; i < r->app.nouts; i++) {
        struct saver_view *v = &r->views[i];
        if (v->cap_tex) {
            struct bro_out *o = &r->app.outs[i];
            if (o->es) eglMakeCurrent(r->app.edpy, o->es, o->es, r->app.ectx);
            glDeleteTextures(1, &v->cap_tex);
            v->cap_tex = 0;
        }
        bro_capture_free(&r->app.outs[i].cap);
    }
}

// Inside Studio: play what the page points at. Random plays its savers one after another.
static bool g_follow;
static const char *const RANDOM_POOL[] = {"starfield", "plasma", "burnout"};
static void restart(struct run *r, bool inited) {
    struct bro_app *a = &r->app;
    for (int i = 0; i < a->nouts; i++) {
        r->final_drawn[i] = false;
        r->last_t[i] = 0;
        r->nframes[i] = 0;
        if (r->view_ok[i] && r->ops->view_fini) r->ops->view_fini(&r->c, &r->views[i]);
        r->view_ok[i] = false;
        a->outs[i].rscale = r->c.scale;
    }
    if (inited) r->ops->fini(&r->c);
    r->t0 = bro_now();
}
static void follow_play(struct run *r, bool inited, const char *key, const char *value) {
    static uint32_t turn;
    struct bro_out *o = &r->app.outs[0];
    const char *want = !strcmp(key, "saver") && value[0] ? value : r->c.deck.saver;
    const struct saver_ops *ops = saver_find(!strcmp(want, "random") ? RANDOM_POOL[turn++ % 3] : want);
    if (o->es) eglMakeCurrent(r->app.edpy, o->es, o->es, r->app.ectx);
    restart(r, inited);
    free_captures(r);
    r->ops = ops ? ops : &saver_starfield;
    r->c.level = !strcmp(key, "zone.chill") ? BRO_CHILL : BRO_FULL;
    r->c.fps = r->c.level == BRO_CHILL ? 15 : 30;
    o->rscale = r->c.scale = r->c.level == BRO_CHILL ? r->ops->scale_chill : r->ops->scale_full;
    if (r->ops->needs_capture && o->lw > 0) bro_follow_desktop(&o->cap, r->c.deck.wallpaper, o->lw, o->lh);
}

static const char *g_outputs;   // --outputs: only these outputs (Lift measures one monitor)
static double g_start_at;       // --start-at: begin the timeline here (Lift measures mid-animation)
static bool g_no_fade;

static int parse_common(int argc, char **argv, int start, const char **saver, double *dur, bool *no_lock, bool *manual,
                        const char **lock_cmd, int *fps, int *w, int *h) {
    for (int i = start; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--no-lock")) *no_lock = true;
        else if (!strcmp(a, "--outputs") && v) g_outputs = argv[++i];
        else if (!strcmp(a, "--start-at") && v) g_start_at = atof(argv[++i]);
        else if (!strcmp(a, "--no-fade")) g_no_fade = true;
        else if (!strcmp(a, "--follow")) g_follow = true;
        else if (!strcmp(a, "--manual")) *manual = true;
        else if (!strcmp(a, "--saver") && v) *saver = argv[++i];
        else if (!strcmp(a, "--duration") && v) *dur = atof(argv[++i]);
        else if (!strcmp(a, "--lock-cmd") && v) *lock_cmd = argv[++i];
        else if (!strcmp(a, "--fps") && v) *fps = atoi(argv[++i]);
        else if (!strcmp(a, "--size") && v) sscanf(argv[++i], "%dx%d", w, h);
        else if (a[0] != '-' && !*saver) *saver = a;
        else {
            fprintf(stderr, "zone: unknown option %s\n", a);
            return -1;
        }
    }
    return 0;
}

const char *zone_pick_saver(const char *want, const struct bro_deck *d, uint32_t seed) {
    const char *name = want && *want && strcmp(want, "deck") ? want : d->saver;
    if (!strcmp(name, "random")) {
        return RANDOM_POOL[seed % 3];
    }
    if (!strcmp(name, "none") || !strcmp(name, "off")) return "none";
    return saver_find(name) ? name : "starfield";
}

int zone_saver_main(int argc, char **argv) {
    bool preview = !strcmp(argv[1], "preview");
    const char *want = NULL, *lock_cmd = getenv("ZONE_LOCK_CMD");
    double dur = -1;
    bool no_lock = false, manual = false;
    int fps = 0, pw = 960, ph = 540;
    if (parse_common(argc, argv, 2, &want, &dur, &no_lock, &manual, &lock_cmd, &fps, &pw, &ph) < 0) return 64;
    if (!lock_cmd || !*lock_cmd) lock_cmd = "bro lock -d || loginctl lock-session";

    static struct run R;
    struct run *r = &R;
    r->preview = preview;
    r->manual = manual;
    bro_deck_load(&r->c.deck, NULL);
    r->c.level = bro_send_level("zone");
    r->c.seed = (uint32_t)(time(NULL) ^ getpid());
    if (!preview && r->c.level == BRO_LOCKEDIN && !manual) {
        LOGI("Send says locked-in (a game is running): no saver");
        return EXIT_REFUSED;
    }
    const char *name = zone_pick_saver(want, &r->c.deck, r->c.seed);
    if (bro_bailed() && !preview) name = "none";
    if (!strcmp(name, "none")) {
        if (preview) name = "starfield";
        else {
            LOGI("saver: none -> straight to the lock");
            if (!no_lock) spawn_detached(lock_cmd);
            return EXIT_LOCKED;
        }
    }
    r->ops = saver_find(name);
    r->c.T = dur > 0 ? dur : g_follow ? 16 : preview ? 20 : 60;
    if (g_follow) r->c.level = BRO_FULL;
    r->c.fade_in = (r->ops->needs_capture || preview || g_no_fade) ? 0 : 2.5;
    r->c.fps = fps > 0 ? fps : (r->c.level == BRO_CHILL ? 15 : 30);
    r->c.scale = r->c.level == BRO_CHILL ? r->ops->scale_chill : r->ops->scale_full;
    if (getenv("ZONE_SCALE")) r->c.scale = (float)atof(getenv("ZONE_SCALE"));

    struct bro_app *a = &r->app;
    a->in.any = on_any;
    a->in.pointer = on_pointer;
    a->in.ud = r;
    a->hide_cursor = !preview;
    if (preview && g_follow) bro_follow_start(a);
    if (!bro_wl_connect(a, true)) {
        LOGE("no wayland display");
        return EXIT_ERROR;
    }
    if (!preview && !a->layer_shell) {
        LOGE("compositor has no wlr-layer-shell");
        return EXIT_ERROR;
    }
    if (!bro_egl_init(a, false)) {
        LOGE("EGL init failed");
        return EXIT_ERROR;
    }
    if (r->ops->needs_capture && !a->follow) {
        double c0 = bro_now();
        int n = bro_capture_all(a, 400);
        LOGI("captured %d/%d outputs in %.0f ms", n, a->nouts, (bro_now() - c0) * 1000);
        if (n == 0) {
            LOGW("%s needs a screen capture and none worked: starfield instead", r->ops->name);
            r->ops = &saver_starfield;
            r->c.fade_in = preview ? 0 : 2.5;
            r->c.scale = r->c.level == BRO_CHILL ? r->ops->scale_chill : r->ops->scale_full;
        }
    }
    if (preview) {
        // one window; capture savers use the first output's capture
        for (int i = 1; i < a->nouts; i++) {
            bro_capture_free(&a->outs[i].cap);
            a->outs[i].closed = true;
        }
        struct bro_out *o = &a->outs[0];
        o->rscale = 1;
        if (!bro_toplevel_create(a, o, "Zone preview", "hyprbro-zone-preview", pw, ph)) return EXIT_ERROR;
    } else {
        // test seam: nested tests keep savers off the nested compositor's own window output, which gets the
        // host's real mouse (it would dismiss them)
        const char *only = g_outputs ? g_outputs : getenv("ZONE_TEST") ? getenv("ZONE_TEST_ONLY_OUTPUTS") : NULL;
        for (int i = 0; i < a->nouts; i++) {
            if (only && !strstr(only, a->outs[i].name)) {
                a->outs[i].closed = true;
                continue;
            }
            bro_layer_create(a, &a->outs[i], ZONE_NS, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, BRO_KBD_EXCLUSIVE, true);
        }
        if (a->lock_notifier) {
            r->lockn = hyprland_lock_notifier_v1_get_lock_notification(a->lock_notifier);
            hyprland_lock_notification_v1_add_listener(r->lockn, &lock_listener, r);
        }
    }
    make_views(r);
    wl_display_roundtrip(a->dpy);
    const char *stall = getenv("ZONE_TEST") ? getenv("ZONE_TEST_STALL_OUTPUT") : NULL;
    for (int i = 0; i < a->nouts; i++) {
        if ((r->evdi[i] = is_evdi(a->outs[i].name))) LOGI("%s is a DisplayLink (evdi) output: half rate there", a->outs[i].name);
        if (stall && !strcmp(stall, a->outs[i].name)) r->stall[i] = true;
    }
    if (r->locked && !preview) {
        LOGI("session already locked: nothing to do");
        bro_wl_disconnect(a);
        return EXIT_LOCKED;
    }
    // GL objects: make any surface current first (init needs a context)
    bool inited = false;
    signal(SIGUSR1, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGINT, on_signal);
    signal(SIGCHLD, SIG_DFL);
    r->t0 = bro_now() - g_start_at;
    double lock_at = -1, frame = 1.0 / r->c.fps;
    int rc = EXIT_DISMISSED;
    bool fallback_tried = false;
    LOGI("saver %s on %d output(s): T=%.0fs fps=%d scale=%.2f level=%s%s", r->ops->name, a->nouts, r->c.T, r->c.fps,
         r->c.scale, bro_level_name(r->c.level), preview ? " (preview)" : "");
    char key[64] = "saver", value[64] = "";
    snprintf(value, sizeof value, "%.63s", want ? want : r->c.deck.saver);
    for (;;) {
        if (a->follow) {
            char k[sizeof key], v[sizeof value];
            snprintf(k, sizeof k, "%s", key);
            snprintf(v, sizeof v, "%s", value);
            int heard = bro_follow_read(key, sizeof key, value, sizeof value);
            if (heard < 0) break;
            if (heard && (strcmp(k, key) || strcmp(v, value))) {
                follow_play(r, inited, key, value);
                inited = false;
            }
            if (a->outs[0].frame_pending) {   // the page has not shown the last frame yet: at rest, that is a long time
                double held = bro_now();
                if (bro_wl_dispatch_timeout(a, 60000) < 0) break;
                if (bro_now() - held > 0.5) r->t0 += bro_now() - held;
                continue;
            }
        }
        if (g_dismiss) {
            LOGI("dismissed by signal at t=%.1fs", bro_now() - r->t0);
            break;
        }
        if (r->dismissed) break;
        double now = bro_now(), t = now - r->t0;
        if (a->follow && t > r->c.T + 3.0) {
            follow_play(r, inited, key, value);
            inited = false;
            continue;
        }
        if (preview && t > r->c.T + 3.0) {   // loop the preview
            r->t0 = now;
            t = 0;
            for (int i = 0; i < a->nouts; i++) r->final_drawn[i] = false, r->last_t[i] = 0;
            if (r->ops->view_fini)
                for (int i = 0; i < a->nouts; i++)
                    if (r->view_ok[i]) r->ops->view_fini(&r->c, &r->views[i]), r->view_ok[i] = false;
            r->ops->fini(&r->c);
            inited = false;
        }
        bool all_final = true, any_alive = false;
        double next = 0.25;
        for (int i = 0; i < a->nouts; i++) {
            struct bro_out *o = &a->outs[i];
            if (o->closed || !o->surf) continue;
            any_alive = true;
            if (!o->configured) {
                all_final = false;
                continue;
            }
            if (!inited) {
                if (!bro_out_begin(a, o)) continue;
                if (a->follow && bro_gl_software()) {
                    LOGI("no graphics card here: the page keeps its pictures");
                    rc = EXIT_ERROR;
                    goto out;
                }
                if (a->follow && r->ops->needs_capture && !o->cap.ready) bro_follow_desktop(&o->cap, r->c.deck.wallpaper, o->lw, o->lh);
                bro_gpu_timer_init();
                if (!r->ops->init(&r->c)) {
                    LOGE("%s init failed", r->ops->name);
                    rc = EXIT_ERROR;
                    goto out;
                }
                inited = true;
            }
            if (r->stall[i] && o->last_frame > 0) o->frame_pending = true;   // its callbacks never come
            if (r->final_drawn[i]) continue;
            // An output that stops presenting (no frame callbacks: off, stuck, hidden) must never hold up the
            // hand-off to the lock: past T, a callback overdue by 0.4 s counts as "final" for that output.
            if (t >= r->c.T && o->frame_pending && now - o->last_frame > 0.4) {
                LOGW("%s has not presented for %.1fs: not waiting for it", o->name, now - o->last_frame);
                r->final_drawn[i] = true;
                continue;
            }
            all_final = false;
            if (r->ops->static_frame && r->nframes[i] >= 3 && t < r->c.T) continue;   // blank: static after 3 frames
            if (o->frame_pending) continue;
            double due = o->last_frame + (r->evdi[i] ? frame * 2 : frame) - 0.004;
            if (now >= due) {
                bool fin = t >= r->c.T;
                if (fin) o->rscale = 1;   // the hand-off still is drawn once: at full resolution, crisp like Plymouth's
                draw_out(r, i, fin ? r->c.T + 0.001 : t);
                if (fin && !preview) r->final_drawn[i] = true;
                if (fin && preview) r->final_drawn[i] = true;
            } else if (due - now < next)
                next = due - now;
        }
        if (!any_alive && !preview) {
            LOGW("all outputs gone");
            rc = EXIT_ERROR;
            break;
        }
        // the capture is private: drop it as soon as the saver no longer shows it
        if (r->ops->needs_capture && r->ops->capture_done && r->ops->capture_done(&r->c, t)) free_captures(r);
        // the lock is driven by the clock, not by frames: at T + 0.5 s it goes whatever the outputs did
        if (!preview && lock_at < 0 && !all_final && t >= r->c.T + 0.5) {
            LOGW("hand-off by the clock: not every output showed the still");
            all_final = true;
        }
        if (all_final && !preview && lock_at < 0) {
            free_captures(r);
            if (no_lock) {
                LOGI("hand-off still shown (--no-lock): holding 2 s");
                lock_at = now;
            } else {
                LOGI("hand-off: locking with: %s", lock_cmd);
                spawn_detached(lock_cmd);
                lock_at = now;
            }
        }
        if (lock_at >= 0) {
            if (r->locked) {
                LOGI("locked %.2fs after the hand-off", now - lock_at);
                rc = EXIT_LOCKED;
                break;
            }
            if (no_lock && now - lock_at > 2.0) {
                rc = EXIT_LOCKED;
                break;
            }
            if (!no_lock && !a->lock_notifier && now - lock_at > 3.0) {   // can't observe the lock: trust it
                rc = EXIT_LOCKED;
                break;
            }
            if (!no_lock && now - lock_at > 6.0 && !fallback_tried) {
                LOGW("no lock 6 s after `%s`: trying loginctl lock-session", lock_cmd);
                spawn_detached("loginctl lock-session");
                fallback_tried = true;
            }
            if (!no_lock && now - lock_at > 10.0) {
                LOGE("the session did not lock");
                rc = EXIT_NOLOCK;
                break;
            }
            next = 0.1;
        }
        if (!preview && lock_at < 0) {
            double until_t = r->c.T + 0.5 - t;
            if (until_t > 0 && until_t < next) next = until_t;
            if (next > 0.1 && t >= r->c.T) next = 0.1;
        }
        if (bro_wl_dispatch_timeout(a, (int)(next * 1000) + 1) < 0) {
            if (g_dismiss) continue;
            LOGW("wayland connection lost");
            rc = r->locked ? EXIT_LOCKED : EXIT_ERROR;
            break;
        }
    }
out:;
    double gpu = bro_gpu_timer_avg_ms();
    if (gpu >= 0) LOGI("GPU %.3f ms/frame average over %d frames", gpu, bro_gpu_timer_count());
    // destroy surfaces first (instant dismissal), then GL
    for (int i = 0; i < a->nouts; i++) bro_surface_destroy(a, &a->outs[i]);
    wl_display_flush(a->dpy);
    free_captures(r);
    if (r->lockn) hyprland_lock_notification_v1_destroy(r->lockn);
    bro_egl_fini(a);
    bro_wl_disconnect(a);
    return r->dismissed ? EXIT_DISMISSED : rc;
}

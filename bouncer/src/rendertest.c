// rendertest.c - `bouncer render-test`: renders the lock screen's frames offscreen (surfaceless EGL) to PNGs,
// using the real timeline code (lk_frame_params) and the real renderer (gl_draw). No compositor needed.
//   bouncer render-test --out DIR [--size 1280x720] [--scale 1.5] [--style crt|glass] [--capture desk.png]
//                       [--wallpaper wall.png] [--media "Title|Artist|art.png"] [--only NAME]
// Overlay (unlock) frames are composited over the capture on the CPU the way the compositor does it
// (premultiplied "over"), so they show what the user would see.
// SPDX-License-Identifier: MIT
#include "locker.h"

#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define FILM_BUFFER_COUNT 12  // bounded live lookahead for the Night Market walk
#include "../../showoff/tools/film_frame.h"

static GLuint fbo, fbo_tex;
static int FW, FH;
static bool g_kit_plate;   // rendertest_greeter_kit: preview_frame draws the plate (no text, no personal wallpaper)

static void make_fbo(int w, int h) {
    glGenTextures(1, &fbo_tex);
    glBindTexture(GL_TEXTURE_2D, fbo_tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, fbo_tex, 0);
    FW = w;
    FH = h;
}

// Reads the FBO (rows bottom-up, RGBA premultiplied) into a cairo ARGB32 surface (top-down).
static cairo_surface_t *read_fbo(void) {
    uint8_t *px = malloc((size_t)FW * FH * 4);
    glReadPixels(0, 0, FW, FH, GL_RGBA, GL_UNSIGNED_BYTE, px);
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, FW, FH);
    cairo_surface_flush(s);
    uint8_t *d = cairo_image_surface_get_data(s);
    int st = cairo_image_surface_get_stride(s);
    for (int y = 0; y < FH; y++) {
        const uint8_t *in = px + (size_t)(FH - 1 - y) * FW * 4;
        uint32_t *row = (uint32_t *)(d + (size_t)y * st);
        for (int x = 0; x < FW; x++) {
            const uint8_t *p = in + x * 4;
            unsigned a = p[3], r = p[0], g = p[1], b = p[2];
            if (r > a) a = r;  // additive light (rgb > alpha) must survive in an ARGB32 surface
            if (g > a) a = g;
            if (b > a) a = b;
            row[x] = a << 24 | r << 16 | g << 8 | b;
        }
    }
    cairo_surface_mark_dirty(s);
    free(px);
    return s;
}

static void save(cairo_surface_t *s, const char *dir, const char *name) {
    char p[PATH_MAX];
    snprintf(p, sizeof p, "%s/%s.png", dir, name);
    cairo_surface_write_to_png(s, p);
}

// What the screen shows: the overlay composited over the desktop (premultiplied over, done per pixel so
// that "additive" pixels (rgb > alpha) behave as they would in the compositor's blend).
static cairo_surface_t *composite_over(const struct image *desk) {
    uint8_t *px = malloc((size_t)FW * FH * 4);
    glReadPixels(0, 0, FW, FH, GL_RGBA, GL_UNSIGNED_BYTE, px);
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, FW, FH);
    cairo_surface_flush(s);
    uint8_t *d = cairo_image_surface_get_data(s);
    int st = cairo_image_surface_get_stride(s);
    for (int y = 0; y < FH; y++) {
        const uint8_t *in = px + (size_t)(FH - 1 - y) * FW * 4;
        uint32_t *row = (uint32_t *)(d + (size_t)y * st);
        int dy = desk && desk->h ? y * desk->h / FH : 0;
        for (int x = 0; x < FW; x++) {
            const uint8_t *p = in + x * 4;
            float a = p[3] / 255.f;
            float bg[3] = {0, 0, 0};
            if (desk && desk->rgba) {
                const uint8_t *q = desk->rgba + ((size_t)dy * desk->w + x * desk->w / FW) * 4;
                bg[0] = q[0] / 255.f;
                bg[1] = q[1] / 255.f;
                bg[2] = q[2] / 255.f;
            }
            float r = p[0] / 255.f + bg[0] * (1 - a), g = p[1] / 255.f + bg[1] * (1 - a), b = p[2] / 255.f + bg[2] * (1 - a);
            unsigned R = r >= 1 ? 255 : (unsigned)(r * 255 + 0.5f), Gc = g >= 1 ? 255 : (unsigned)(g * 255 + 0.5f), B = b >= 1 ? 255 : (unsigned)(b * 255 + 0.5f);
            row[x] = 0xff000000u | R << 16 | Gc << 8 | B;
        }
    }
    cairo_surface_mark_dirty(s);
    free(px);
    return s;
}

static void frame_at(struct locker *L, struct output *o, double t, bool overlay, const char *dir, const char *name, const struct image *desk) {
    struct frame f;
    ui_update_sprites(L, o, t);
    lk_frame_params(L, o, t, overlay, &f);
    gl_upload_sprites(L->gl, o);
    gl_upload_background(L->gl, o);
    gl_draw_final(L, o, &f, fbo, FW, FH);
    glFinish();
    cairo_surface_t *s = overlay ? composite_over(desk) : read_fbo();
    save(s, dir, name);
    cairo_surface_destroy(s);
}

static unsigned upload_image(const struct image *img) {
    GLuint t;
    glGenTextures(1, &t);
    glBindTexture(GL_TEXTURE_2D, t);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, img->w, img->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, img->rgba);
    glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    return t;
}

// ------------------------------------------------------------------------------------------ thumbnails
// The installed Customize tiles and Studio's one-shot preview use the same composed renderer.
#include <turbojpeg.h>

static void sim_inputs(struct scene_inputs *in, double t);

static bool write_jpeg(cairo_surface_t *s, const char *path) {
    cairo_surface_flush(s);
    int w = cairo_image_surface_get_width(s), h = cairo_image_surface_get_height(s), st = cairo_image_surface_get_stride(s);
    tjhandle tj = tjInitCompress();
    if (!tj) return false;
    unsigned char *buf = NULL;
    unsigned long len = 0;
    bool ok = tjCompress2(tj, cairo_image_surface_get_data(s), w, st, h, TJPF_BGRX, &buf, &len, TJSAMP_420, 88, TJFLAG_ACCURATEDCT) == 0;
    if (ok) {
        FILE *f = fopen(path, "wb");
        ok = f && fwrite(buf, 1, len, f) == len;
        if (f && fclose(f) != 0) ok = false;
    }
    if (buf) tjFree(buf);
    tjDestroy(tj);
    return ok;
}

static cairo_surface_t *scale_still(cairo_surface_t *src, int w, int h) {
    cairo_surface_t *dst = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
    cairo_t *cr = cairo_create(dst);
    cairo_scale(cr, (double)w / FW, (double)h / FH);
    cairo_set_source_surface(cr, src, 0, 0);
    cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_BEST);
    cairo_paint(cr);
    cairo_destroy(cr);
    return dst;
}

static bool preview_setup(struct locker *L, struct output *o, int w, int h) {
    ui_fonts_init();
    L->gl = gl_init_offscreen();
    if (!L->gl) {
        fprintf(stderr, "preview: no surfaceless EGL\n");
        return false;
    }
    L->use_gl = true;
    L->layer_shell = (void *)1;
    stage_load_rig(L);
    const char *auto_scene = getenv("BOUNCER_AUTO_SCENE");
    snprintf(L->auto_scene, sizeof L->auto_scene, "%s", auto_scene ? auto_scene : "monolith");
    wl_list_init(&L->outputs);
    o->L = L;
    o->scale = 1;
    o->pw = o->lw = w;
    o->ph = o->lh = h;
    o->configured = true;
    wl_list_insert(&L->outputs, &o->link);
    make_fbo(w, h);
    return true;
}

static void preview_scene(struct locker *L, struct output *o, double now) {
    struct scene_rt *rt = &o->scn;
    if (!rt->def) return;
    if (rt->frozen) {
        stage_render(L, o, now, 1);
        return;
    }
    struct scene_inputs in;
    rt->intro_t0 = rt->t0 = now - 8.0;
    if (rt->def->feedback) {
        scene_release(rt);
        double step = 1.0 / (rt->fps > 0 ? rt->fps : 30);
        for (double t = 0; t < 8.0 && !rt->failed; t += step) {
            sim_inputs(&in, t);
            scene_render(rt, o->pw, o->ph, rt->t0 + t, &in, &L->cfg);
        }
    }
    sim_inputs(&in, 8.0);
    scene_render(rt, o->pw, o->ph, now, &in, &L->cfg);
}

// Preview dependent options against the renderer they belong to unless a backdrop was supplied explicitly.
static const char *preview_backdrop(const char *key) {
    if (!strcmp(key, "background.prism_shape")) return "prism";
    if (!strncmp(key, "background.nightmarket_", 23)) return "nightmarket";
    if (!strcmp(key, "background.image") || !strcmp(key, "background.blur") || !strcmp(key, "background.dim"))
        return "wallpaper";
    return NULL;
}

enum preview_pose preview_pose_for(const char *key) {
    if (!strncmp(key, "widgets.", 8) && (key[8] == 'm' || key[8] == 'a' || key[8] == 'f')) return POSE_PLAYING;
    if (!strcmp(key, "widgets.notifications")) return POSE_NOTIFICATIONS;
    if (!strcmp(key, "widgets.notify_glint")) return POSE_GLINT;
    if (!strcmp(key, "look.gems") || (!strncmp(key, "text.", 5) && strncmp(key, "text.slide", 10))) return POSE_PASSWORD;
    return POSE_IDLE;
}

// Locked out, for this many seconds or (0) for good.
static void preview_lockout(struct locker *L, time_t now, int wait) {
    struct ui *ui = &L->ui;
    ui->cooldown_checked = now;
    ui->cooldown_until = wait ? now + wait : -1;
    ui->msg_kind = MSG_LOCKOUT;
    text_expand(wait ? L->cfg.text[TX_COOLDOWN] : LOCKED_FOR_GOOD, ui->message, sizeof ui->message, 0, wait);
}

// How long this computer locks out for, as PAM is told. It only words the preview.
int preview_wait(void) {
    static const char *const files[] = {"/etc/security/faillock.conf", "/usr/share/pam/security/faillock.conf"};
    int wait = 600;
    char *conf = NULL;
    for (int i = 0; i < 2 && !conf; i++) conf = read_file(files[i], 1 << 16, NULL);
    char *save = NULL;
    for (char *line = conf ? strtok_r(conf, "\n", &save) : NULL; line; line = strtok_r(NULL, "\n", &save)) {
        char value[16];
        if (sscanf(line, " unlock_time %*[= \t]%15[a-z0-9]", value) == 1) wait = !strcmp(value, "never") ? 0 : atoi(value);
    }
    free(conf);
    return wait;
}

// Passwords and Home Base choose what the lock screen asks for, not how it looks, so there is no option to lay over the
// saved ones. A value of theirs names a moment instead. Only a preview can be in one: the locker never comes here, never
// reads its stdin, and asks its own files (swipe_enabled, home_ask) whether a swipe opens.
bool preview_moment(struct locker *L, const char *key, const char *value) {
    L->moment = MOMENT_NONE;
    L->moment_n = 0;
    if (!L->preview) return false;
    if (!value) value = "";
    if (!strcmp(key, "password.lock")) L->moment = !strcmp(value, "off") ? MOMENT_SWIPE : MOMENT_FIELD;
    else if (!strcmp(key, "password.home-base")) L->moment = MOMENT_SWIPE;
    else if (!strcmp(key, "home-base.connected") || !strcmp(key, "home-base.range")) L->moment = value[0] ? MOMENT_SWIPE : MOMENT_FIELD;
    else if (!strcmp(key, "password.tries")) {
        L->moment = MOMENT_GUESS;
        L->moment_n = atoi(value);
    } else if (!strcmp(key, "password.lockout")) {
        static const struct { const char *said; int wait; } waits[] = {
            {"10 seconds", 10}, {"one minute", 60}, {"five minutes", 300}, {"ten minutes", 600},
        };
        L->moment = MOMENT_WAIT;
        L->moment_n = atoi(value);
        for (size_t i = 0; i < sizeof waits / sizeof waits[0]; i++)
            if (!strcmp(value, waits[i].said)) L->moment_n = waits[i].wait;
    }
    L->swipe = L->moment ? L->moment == MOMENT_SWIPE : swipe_enabled();
    return L->moment != MOMENT_NONE;
}

// Puts the lock screen in the moment an option can be seen in: something playing, waiting notifications, a miss.
// The stills and the live preview both use this, so they always show the same thing.
void preview_stage(struct locker *L, const char *selected, enum preview_pose pose, double now) {
    static uint32_t version;
    struct config *cfg = &L->cfg;
    struct ui *ui = &L->ui;
    image_free(&ui->media.art);
    memset(ui, 0, sizeof *ui);
    ui->hover_btn = ui->hot_btn = -1;
    ui->tries_left = -1;
    ui->clock_version = ui->status_version = ui->media_version = ui->dots_version = ui->msg_version = ++version;
    ui->bat_present = true;
    ui->bat_pct = pose == POSE_NOTIFICATIONS ? 17 : 73;
    bool glint_pose = pose == POSE_GLINT || pose == POSE_GLINT_SETTLED;
    ui->notif_count = pose == POSE_NOTIFICATIONS || glint_pose ? 3 : 0;
#ifdef BOUNCER_TEST_BUILD
    if (getenv("BOUNCER_TEST_REMINDER")) ui->reminder = "Reminder";
#endif
    if (glint_pose && cfg->notify_glint != NG_OFF) {
        // a critical arrival (it shows only with urgent), caught mid-flight (glint) or settled
        glint_arrive(&ui->glint, cfg->notify_glint, URG_CRITICAL, pose == POSE_GLINT ? now - GLINT_LEN * 0.42 : now - 2.0);
    }
    ui->last_input = now - 60;
    ui->word_canceled = true;
    ui->media.present = ui->media.playing = pose == POSE_PLAYING;
    ui->media.can_prev = ui->media.can_next = ui->media.can_play = true;
    snprintf(ui->media.title, sizeof ui->media.title, "Midnight City");
    snprintf(ui->media.artist, sizeof ui->media.artist, "M83");
    if (ui->media.present && cfg->artwork && cfg->fetch_art) {
        char path[PATH_MAX];
        lk_wallpaper_path(cfg, path);
        if (path[0]) image_decode_file(path, 256, 256, &ui->media.art);
        if (!ui->media.art.rgba) {
            // Local sample art gives the fetch switch a visible example without a media player or network.
            unsigned char *pixels = malloc(64 * 64 * 4);
            if (pixels) {
                ui->media.art = (struct image){.w = 64, .h = 64, .rgba = pixels};
                for (int y = 0; y < 64; y++) {
                    for (int x = 0; x < 64; x++) {
                        unsigned char *p = pixels + (y * 64 + x) * 4;
                        p[0] = 20 + 3 * x;
                        p[1] = 32 + 2 * y;
                        p[2] = 140 + x;
                        p[3] = 255;
                    }
                }
            }
        }
    }
    if (pose == POSE_PASSWORD || pose == POSE_WRONG) {
        ui->mode = UM_PASSWORD;
        ui->mode_t = 1;
        ui->last_input = now;
        ui->authenticating = !strcmp(selected, "text.checking");
        ui->caps = !strcmp(selected, "text.caps");
        if (!strcmp(selected, "text.empty")) snprintf(ui->message, sizeof ui->message, "%s", cfg->text[TX_EMPTY]);
        if (pose == POSE_WRONG || !strcmp(selected, "text.wrong")) snprintf(ui->message, sizeof ui->message, "%s", cfg->text[TX_WRONG]);
        if (!strcmp(selected, "text.tries")) text_expand(cfg->text[TX_TRIES], ui->message, sizeof ui->message, 2, 0);
        if (ui->message[0]) {
            ui->msg_t0 = now - 1;
            ui->msg_kind = !strcmp(selected, "text.empty") ? MSG_HINT : MSG_ERROR;
        }
    }
    if (!strcmp(selected, "text.cooldown")) preview_lockout(L, time(NULL), 30);
    if (L->moment == MOMENT_WAIT) preview_lockout(L, time(NULL), L->moment_n);
}

// Whether that moment has glyphs in the password field.
bool preview_typed(const struct locker *L, const char *selected, enum preview_pose pose) {
    if (L->moment) return L->moment == MOMENT_FIELD;
    return pose == POSE_PASSWORD && (strncmp(selected, "text.", 5) || L->ui.authenticating || L->ui.caps);
}

// The wallpaper stands in for the captured desktop, so the lock animation has something to collapse.
bool preview_desktop(struct locker *L, struct output *o) {
    char wallpaper[PATH_MAX];
    struct image desk = {0};
    lk_wallpaper_path(&L->cfg, wallpaper);
    if (!wallpaper[0] || !image_decode_file(wallpaper, o->pw, o->ph, &desk)) return false;
    o->cap_tex = upload_image(&desk);
    o->cap_format = 0;
    o->cap_yinvert = false;
    if (L->cfg.style == STYLE_GLASS) o->cap_blur_tex = gl_blur_capture(L->gl, o, desk.w, desk.h);
    image_free(&desk);
    return true;
}

static cairo_surface_t *preview_frame(struct locker *L, struct output *o, const char *key, enum preview_pose pose) {
    struct config *cfg = &L->cfg;
    const char *canon = key ? config_canonical_key(key) : NULL;
    char selected[128];
    snprintf(selected, sizeof selected, "%s", canon ? canon : "");
    bool ambient = !strcmp(selected, "background.ambient") || !strcmp(selected, "monitors.others");
    struct output hero = {.main = true};
    snprintf(o->name, sizeof o->name, "%s", ambient ? "PREVIEW-2" :
             cfg->main_output[0] ? cfg->main_output : "PREVIEW-1");
    snprintf(hero.name, sizeof hero.name, "%s", cfg->main_output[0] ? cfg->main_output : "PREVIEW-1");
    if (ambient) wl_list_insert(&L->outputs, &hero.link);
    o->main = !ambient || cfg->others == OTHERS_FULL;
    L->hero_hint = ambient ? &hero : o;
    // Stage plans a companion against the hero. Only the selected output is rendered.
    stage_plan(L);
    if (ambient) wl_list_remove(&hero.link);

    const double t0 = 1000.0, now = t0 + 8.0;
    preview_scene(L, o, now);
    char path[PATH_MAX];
    lk_wallpaper_path(cfg, path);
    struct image wall = {0};
    if (path[0] && !g_kit_plate) image_load(path, FW, FH, false, &wall, 4000);
    bool dark = stage_dark(L, o);
    if (o->bg_surf) cairo_surface_destroy(o->bg_surf);
    crt_overscan(cfg, FW, FH, &o->bg_mx, &o->bg_my);
    o->bg_surf = ui_render_background(cfg, dark ? NULL : &wall, FW + 2 * o->bg_mx, FH + 2 * o->bg_my, true);
    o->bg_valid = false;
    if (o->spr) {
        o->spr->built_static = false;
        o->spr->atlas.ok = false;
    }
    struct ui *ui = &L->ui;
    preview_stage(L, selected, pose, now);
    ui->lock_t0 = t0;
    L->state = LS_LOCKED;
    L->locked_event = true;
    struct tm date = {.tm_year = 126, .tm_mon = 10, .tm_mday = 28, .tm_hour = 21, .tm_min = 42, .tm_sec = 0, .tm_isdst = -1};
    L->wall_base = (double)mktime(&date) + 0.23;
    L->wall_mono = now;
    bool success = !strcmp(selected, "text.success");
    if (!strcmp(selected, "text.cooldown")) {
        ui->cooldown_checked = (time_t)L->wall_base;
        ui->cooldown_until = ui->cooldown_checked + 30;
    }
    if (L->moment == MOMENT_WAIT || (L->moment == MOMENT_GUESS && L->moment_n))
        preview_lockout(L, (time_t)L->wall_base, L->moment == MOMENT_WAIT ? L->moment_n : preview_wait());
    if (!strcmp(selected, "text.slide_effect") && cfg->slide_zalgo) {
        ui->word_canceled = false;
        ui->word_start = now - 0.55;
        ui->last_input = now;
    }
    if (!strcmp(selected, "crt.kicks") && cfg->crt_kicks) {
        L->post_kick = 1;
        L->post_kick_t = now - 0.04;
    }
    ui_update_sprites(L, o, now);
    bool typed = preview_typed(L, selected, pose);
    if (typed) {
        int slots = ui_gem_slots(&o->spr->lay, cfg);
        for (int i = 0; i < 7; i++) gems_add(&ui->gems, slots, i + 1, now - 3.0 + i * 0.1);
        ui->pw_chars = 7;
        ui->dots_version++;
        ui_update_sprites(L, o, now);
    }
    struct frame frame;
    if (success) {
        L->state = LS_REVEAL;
        ui->reveal_t0 = now - 0.42;
    }
    // On the way to locked, with a desktop to take away: folding for the tube, fading for the glass.
    bool taking = !strcmp(selected, "look.transition") && !g_kit_plate && preview_desktop(L, o);
    if (!strcmp(selected, "look.transition")) ui->lock_t0 = now - (cfg->style == STYLE_GLASS ? 0.32 : 0.2);
    lk_frame_params(L, o, now, success, &frame);
    frame.plate = g_kit_plate;
    if (!strcmp(selected, "crt.flicker") || !strcmp(selected, "crt.humbar"))
        frame.now = gl_crt_preview_time(L, now, !strcmp(selected, "crt.humbar"));
    if (!success && o->main && cfg->no_anim) frame.scene_alpha = 1;
    gl_upload_sprites(L->gl, o);
    gl_upload_background(L->gl, o);
    gl_draw_final(L, o, &frame, fbo, FW, FH);
    glFinish();
    cairo_surface_t *still = success ? composite_over(&wall) : read_fbo();
    image_free(&wall);
    if (taking) {
        glDeleteTextures(1, &o->cap_tex);
        glDeleteTextures(1, &o->cap_blur_tex);
        o->cap_tex = o->cap_blur_tex = 0;
    }
    L->post_kick = 0;
    L->post_kick_t = 0;
    return still;
}

static int preview_frames(struct locker *L, const char *out, int w, int h,
                          const char *key, bool transition, const char *capture) {
    struct output o = {0};
    if (!preview_setup(L, &o, w, h)) return 1;
    cairo_surface_t *poster = preview_frame(L, &o, key, POSE_IDLE);
    cairo_surface_destroy(poster);
    struct image desk = {0};
    if (transition) {
        char wallpaper[PATH_MAX];
        lk_wallpaper_path(&L->cfg, wallpaper);
        if (!image_decode_file(capture ? capture : wallpaper, w, h, &desk)) {
            fprintf(stderr, "render-test: transition-loop needs a desktop capture or wallpaper\n");
            return 1;
        }
        o.cap_tex = upload_image(&desk);
        if (L->cfg.style == STYLE_GLASS)
            o.cap_blur_tex = gl_blur_capture(L->gl, &o, desk.w, desk.h);
        L->ui.lock_t0 = 1008.25;
        L->ui.reveal_t0 = 1010.75;
    }
    const int fps = transition ? 24 : 12;
    const int count = 5 * fps;
    int rc = 0;
    for (int i = 0; i < count; i++) {
        // Companion samples ease scene time out and back. Transition clips use the live lock and reveal timelines.
        double t = transition ? (double)i / fps : (1.0 - cos(2.0 * M_PI * i / count)) * 1.25;
        if (!transition && o.scn.def && !o.scn.frozen) {
            struct scene_inputs in;
            sim_inputs(&in, 8.0 + t);
            if (!scene_render(&o.scn, w, h, 1008.0 + t, &in, &L->cfg)) { rc = 1; break; }
        }
        cairo_surface_t *still;
        if (transition && (t < 0.25 || t >= 2.75 + lk_reveal_len(L))) {
            // Bookend the actual animation with its desktop plate so a replay can loop cleanly.
            glBindFramebuffer(GL_FRAMEBUFFER, fbo);
            glViewport(0, 0, w, h);
            glDisable(GL_SCISSOR_TEST);
            glClearColor(0, 0, 0, 0);
            glClear(GL_COLOR_BUFFER_BIT);
            still = composite_over(&desk);
        } else {
            struct frame frame;
            bool reveal = transition && t >= 2.75;
            lk_frame_params(L, &o, transition ? 1008.0 + t : 1008.0, reveal, &frame);
            gl_draw_final(L, &o, &frame, fbo, FW, FH);
            still = reveal ? composite_over(&desk) : read_fbo();
        }
        char path[PATH_MAX];
        snprintf(path, sizeof path, "%s/%03d.jpg", out, i);
        cairo_surface_t *rgb = scale_still(still, w, h);
        bool ok = write_jpeg(rgb, path);
        cairo_surface_destroy(rgb);
        cairo_surface_destroy(still);
        if (!ok) { rc = 1; break; }
    }
    image_free(&desk);
    return L->scenes_broken ? 1 : rc;
}

// Lays the previewed options over the saved ones, with the scene or strength they need to be seen at all.
// Returns the option being shown ("" without one), NULL when a value does not fit.
const char *preview_overrides(struct locker *L) {
    bool explicit_background = false, explicit_crt = false, explicit_others = false, crt_strength = false;
    const char *implied = NULL, *key = "";
    for (int i = 0; i < L->n_cli; i++) {
        const char *option = L->cli_k[i];
        const char *canon = config_canonical_key(option);
        if (canon) {
            explicit_background |= !strcmp(canon, "background.scene");
            explicit_crt |= !strcmp(canon, "crt.level");
            explicit_others |= !strcmp(canon, "monitors.others");
            crt_strength |= !strncmp(canon, "crt.", 4) && strcmp(canon, "crt.level");
            const char *scene = preview_backdrop(canon);
            if (scene) implied = scene;
            // Keep the cue for the override being demonstrated even when backdrop is supplied after it.
            if (strcmp(canon, "background.scene") || !key[0]) key = option;
        }
        if (!config_apply_cli(&L->cfg, option, L->cli_v[i])) {
            fprintf(stderr, "preview: invalid override --%s\n", option);
            return NULL;
        }
    }
    if (implied && !explicit_background) config_apply_cli(&L->cfg, "background", implied);
    if (crt_strength && !explicit_crt && L->cfg.crt == CRT_OFF) L->cfg.crt = CRT_MEDIUM;
    const char *canon = config_canonical_key(key);
    if (canon && !strcmp(canon, "background.ambient") && !explicit_others && L->cfg.others == OTHERS_BLANK)
        L->cfg.others = OTHERS_CLOCK;
    return key;
}

int render_preview_shot(struct locker *L, const char *path, int w, int h, enum preview_pose pose) {
    config_defaults(&L->cfg);
    config_load(&L->cfg);
    const char *key = preview_overrides(L);
    if (!key) return EXIT_USAGE;
    L->cfg.send = SEND_FULL;
    L->cfg.bailed = false;
    config_finish(&L->cfg);
    struct output preview = {0};
    if (!preview_setup(L, &preview, w, h)) return 1;
    if (L->moment) pose = L->moment == MOMENT_SWIPE ? POSE_IDLE : L->moment == MOMENT_GUESS && !L->moment_n ? POSE_WRONG : POSE_PASSWORD;
    cairo_surface_t *still = preview_frame(L, &preview, key[0] ? key : NULL, pose);
    cairo_status_t status = cairo_surface_write_to_png(still, path);
    cairo_surface_destroy(still);
    if (status != CAIRO_STATUS_SUCCESS) fprintf(stderr, "preview: %s: %s\n", path, cairo_status_to_string(status));
    return status == CAIRO_STATUS_SUCCESS && !preview.scn.failed && !L->scenes_broken ? 0 : 1;
}

int rendertest_thumbs(const char *dir, const struct thumb_job *jobs, int n) {
    static struct locker Ls;
    struct locker *L = &Ls;
    struct config base;
    config_defaults(&base);
    config_load(&base);
    base.send = SEND_FULL;
    base.bailed = false;
    struct output o = {0};
    if (!preview_setup(L, &o, 960, 540)) return 1;
    int made = 0;
    for (int i = 0; i < n; i++) {
        const struct thumb_job *j = &jobs[i];
        L->cfg = base;
        memset(&config_problems, 0, sizeof config_problems);
        const char *canon = config_canonical_key(j->key);
        const char *backdrop = canon ? preview_backdrop(canon) : NULL;
        enum preview_pose pose = canon && !j->idle ? preview_pose_for(canon) : POSE_IDLE;
        if (backdrop) config_apply_cli(&L->cfg, "background", backdrop);
        if (j->value && !config_apply_cli(&L->cfg, j->key, j->value)) {
            fprintf(stderr, "customize: %s = %s not applied\n", j->key, j->value);
            continue;
        }
        config_finish(&L->cfg);
        cairo_surface_t *frame = preview_frame(L, &o, j->key, pose);
        cairo_surface_t *still = scale_still(frame, 320, 180);
        char path[PATH_MAX];
        snprintf(path, sizeof path, "%s/%s", dir, j->file);
        if (write_jpeg(still, path)) made++;
        else fprintf(stderr, "customize: cannot write %s\n", path);
        cairo_surface_destroy(still);
        cairo_surface_destroy(frame);
    }
    printf("customize: %d of %d thumbnails in %s\n", made, n, dir);
    return made == n ? 0 : 1;
}

// --only takes a comma-separated list of exact names; no --only = every default scene
static bool named(const char *only, const char *name) {
    if (!only) return false;
    size_t n = strlen(name);
    for (const char *p = only; *p;) {
        const char *e = strchr(p, ',');
        size_t len = e ? (size_t)(e - p) : strlen(p);
        if (len == n && !strncmp(p, name, n)) return true;
        if (!e) break;
        p = e + 1;
    }
    return false;
}
static bool want(const char *only, const char *name) { return !only || named(only, name); }

// Synthetic input for scene frames: the pointer idles on a slow lissajous, sweeps fast between 4 and 6 s,
// a key press at 6 s (energy) and a wrong password at 9 s (alarm). Deterministic.
static void sim_pointer(double t, float *x, float *y) {
    double fast = t > 4.0 && t < 6.0 ? (t - 4.0) / 2.0 : 0;
    *x = (float)(0.35 * sin(t * 0.31) + 0.5 * sin(fast * M_PI) * cos(t * 2.1));
    *y = (float)(0.22 * cos(t * 0.23) + 0.3 * sin(fast * M_PI) * sin(t * 2.7));
}
static void sim_inputs(struct scene_inputs *in, double t) {
    memset(in, 0, sizeof *in);
    float x0, y0, x1, y1;
    sim_pointer(t, &x0, &y0);
    sim_pointer(t - 0.05, &x1, &y1);
    in->pointer[0] = x0;
    in->pointer[1] = y0;
    in->pointer_v[0] = (x0 - x1) / 0.05f;
    in->pointer_v[1] = (y0 - y1) / 0.05f;
    for (int i = 0; i < SCENE_TRAIL; i++) {
        double age = i * 0.08;
        float a, b, c, d;
        sim_pointer(t - age, &a, &b);
        sim_pointer(t - age - 0.05, &c, &d);
        in->trail[i][0] = a;
        in->trail[i][1] = b;
        in->trail[i][2] = t - age >= 0 ? (float)age : -1.f;
        in->trail[i][3] = hypotf(a - c, b - d) / 0.05f;
    }
    in->energy = t >= 6.0 ? (float)exp(-(t - 6.0) / 0.8) : 0.f;
    in->alarm = t >= 9.0 ? (float)exp(-(t - 9.0) / 0.6) : 0.f;
    in->seed = 0.37f;
}
static void scene_report(const struct scene_def *d, bool ok, const char *log) {
    if (ok) printf("ok    %-12s %-8s %2d fps  scale %.2f %.2f %.2f  %s\n", d->name, d->kind, d->fps, d->scale[0], d->scale[1], d->scale[2], d->title);
    else printf("FAIL  %-12s\n%s\n", d->name, log);
}

int rendertest_main(int argc, char **argv) {
    const char *out = NULL, *capture = NULL, *wallpaper = NULL, *media = NULL, *only = NULL, *style = NULL;
    const char *bgname = NULL, *times_arg = NULL, *frame_name = NULL;
    const char *opt_k[16], *opt_v[16];
    int n_opt = 0;
    int quality = 1;
    bool ambient = false, swipe = false;
    int lw = 1280, lh = 720;
    double scale = 1.5;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--size") && i + 1 < argc) sscanf(argv[++i], "%dx%d", &lw, &lh);
        else if (!strcmp(argv[i], "--scale") && i + 1 < argc) scale = atof(argv[++i]);
        else if (!strcmp(argv[i], "--capture") && i + 1 < argc) capture = argv[++i];
        else if (!strcmp(argv[i], "--wallpaper") && i + 1 < argc) wallpaper = argv[++i];
        else if (!strcmp(argv[i], "--media") && i + 1 < argc) media = argv[++i];
        else if (!strcmp(argv[i], "--only") && i + 1 < argc) only = argv[++i];
        else if (!strcmp(argv[i], "--style") && i + 1 < argc) style = argv[++i];
        else if (!strcmp(argv[i], "--background") && i + 1 < argc) bgname = argv[++i];
        else if (!strcmp(argv[i], "--quality") && i + 1 < argc) quality = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--swipe")) swipe = true;
        else if (!strcmp(argv[i], "--ambient")) ambient = true;
        else if (!strcmp(argv[i], "--times") && i + 1 < argc) times_arg = argv[++i];
        else if (!strcmp(argv[i], "--name") && i + 1 < argc) frame_name = argv[++i];
        else if (!strncmp(argv[i], "--", 2) && i + 1 < argc && n_opt < 16) {  // any option: --bands glass, --crt full ...
            opt_k[n_opt] = argv[i] + 2;
            opt_v[n_opt++] = argv[++i];
        }
    }
    if (!out) {
        fprintf(stderr, "render-test: --out DIR required\n");
        return EXIT_USAGE;
    }
    if (strcmp(out, ":film:") && strcmp(out, ":warm:")) mkdir(out, 0755);
    if (getenv("BOUNCER_DEBUG")) log_verbose = true;  // stderr only: a dev tool writes nothing but its PNGs
    static struct locker Ls;
    struct locker *L = &Ls;
    config_defaults(&L->cfg);
    config_load(&L->cfg);
    L->swipe = swipe;
    for (int i = 0; i < n_opt; i++)
        if (!config_apply_cli(&L->cfg, opt_k[i], opt_v[i])) fprintf(stderr, "render-test: option --%s %s not applied\n", opt_k[i], opt_v[i]);
    config_finish(&L->cfg);
    if (only && (!strcmp(only, "companion-loop") || !strcmp(only, "transition-loop"))) {
        bool transition = !strcmp(only, "transition-loop");
        if (bgname && !config_apply_cli(&L->cfg, "background", bgname)) return EXIT_USAGE;
        if (wallpaper && !config_apply_cli(&L->cfg, "wallpaper", wallpaper)) return EXIT_USAGE;
        if (transition && style && !config_apply_cli(&L->cfg, "style", style)) return EXIT_USAGE;
        L->cfg.send = SEND_FULL;
        L->cfg.bailed = false;
        config_finish(&L->cfg);
        const char *key = transition ? NULL : ambient ? "ambient" : "others";
        return preview_frames(L, out, lw, lh, key, transition, capture);
    }
    ui_fonts_init();
    if (style) L->cfg.style = !strcmp(style, "glass") ? STYLE_GLASS : STYLE_CRT;
    L->cfg.send = getenv("BOUNCER_SEND") && !strncmp(getenv("BOUNCER_SEND"), "chill", 5) ? SEND_CHILL : SEND_FULL;
    L->gl = gl_init_offscreen();
    if (!L->gl) {
        fprintf(stderr, "render-test: no surfaceless EGL\n");
        return 1;
    }
    L->use_gl = true;
    L->layer_shell = (void *)1;  // pretend: reveal animations enabled
    wl_list_init(&L->outputs);
    struct output *o = calloc(1, sizeof *o);
    o->L = L;
    o->main = true;
    o->lw = lw;
    o->lh = lh;
    o->scale = scale;
    o->pw = (int)lround(lw * scale);
    o->ph = (int)lround(lh * scale);
    o->configured = true;
    snprintf(o->name, sizeof o->name, "TEST-1");
    wl_list_insert(&L->outputs, &o->link);
    make_fbo(o->pw, o->ph);

    struct image desk = {0};
    if (capture && image_decode_file(capture, o->pw, o->ph, &desk)) {
        o->cap_tex = upload_image(&desk);
        o->cap_format = 0;
        if (L->cfg.style == STYLE_GLASS) o->cap_blur_tex = gl_blur_capture(L->gl, o, desk.w, desk.h);
    }
    if (wallpaper && image_decode_file(wallpaper, o->pw, o->ph, &L->wallpaper)) L->wp_loaded = true;
    struct ui *ui = &L->ui;
    ui->hover_btn = -1;
    ui->hot_btn = -1;
    ui->tries_left = -1;
    ui->clock_version = ui->status_version = ui->media_version = ui->dots_version = ui->msg_version = 1;
    ui->bat_present = true;
    ui->bat_pct = 73;
    ui->bat_charging = true;
    ui->notif_count = 3;
    if (media) {
        char buf[2048];
        snprintf(buf, sizeof buf, "%s", media);
        char *save_p = NULL, *f[3] = {0};
        int n = 0;
        for (char *t = strtok_r(buf, "|", &save_p); t && n < 3; t = strtok_r(NULL, "|", &save_p)) f[n++] = t;
        ui->media.present = true;
        ui->media.playing = true;
        ui->media.can_prev = ui->media.can_next = ui->media.can_play = true;
        snprintf(ui->media.title, sizeof ui->media.title, "%s", f[0] ? f[0] : "");
        snprintf(ui->media.artist, sizeof ui->media.artist, "%s", f[1] ? f[1] : "");
        if (f[2]) image_decode_file(f[2], 512, 512, &ui->media.art);
    }
    crt_overscan(&L->cfg, o->pw, o->ph, &o->bg_mx, &o->bg_my);
    o->bg_surf = ui_render_background(&L->cfg, L->wp_loaded ? &L->wallpaper : NULL, o->pw + 2 * o->bg_mx, o->ph + 2 * o->bg_my, true);
    o->bg_w = o->pw;
    o->bg_h = o->ph;
    char name[64];
    // timeline origin: lock_t0 = 1000 (times passed below are absolute "now")
    const double T0 = 1000.0;
    ui->lock_t0 = T0;
    ui->last_input = T0;
    L->state = LS_LOCKED;
    L->locked_event = true;

    // Draw to the test FBO only. No lock, capture, image files or auth helper.
    if (!strcmp(out, ":warm:")) {
        struct scene_inputs in;
        sim_inputs(&in, 1);
        ui->last_input = T0 - 30;
        ui_update_sprites(L, o, T0 + 1);
        gl_upload_sprites(L->gl, o);
        gl_upload_background(L->gl, o);
        int failed = 0;
        for (int i = 0; i < scene_count(); i++) {
            const struct scene_def *def = scene_at(i);
            if (!strcmp(def->kind, "test")) continue;
            o->scn = (struct scene_rt){.def = def, .quality = quality, .t0 = T0, .intro_t0 = T0};
            if (scene_render(&o->scn, o->pw, o->ph, T0 + 1, &in, &L->cfg)) {
                struct frame frame;
                lk_frame_params(L, o, T0 + 1, false, &frame);
                gl_draw_final(L, o, &frame, fbo, FW, FH);
            } else failed = 1;
            scene_release(&o->scn);
        }
        glFinish();
        puts((const char *)glGetString(GL_RENDERER));
        gl_destroy(L->gl);
        return failed;
    }

    // Show Off asks only for pixels. Never create a lock surface or an auth helper.
    if (!strcmp(out, ":film:")) {
        struct film_frame film = {0};
        o->scn.def = bgname ? scene_find(bgname) : NULL;
        if (!o->scn.def || !only || !film_open(&film, FW, FH)) return 1;
        o->scn.quality = quality;
        o->scn.t0 = o->scn.intro_t0 = T0;
        bool unlock = !strcmp(only, "unlock"), slider = !strcmp(only, "slide-live");
        // Show Off's continuous Night Market shot. The camera has its own
        // speed, while the clock, rain on the glass and slider keep real time.
        bool market = !strcmp(only, "nightmarket-live") && !strcmp(bgname, "nightmarket");
        if (market) ui->bat_pct = 87;
        double base = T0 + 8.5;
        struct tm saturday = {.tm_year = 126, .tm_mon = 11, .tm_mday = 12, .tm_hour = 12,
                              .tm_min = 34, .tm_sec = 55, .tm_isdst = -1};
        L->wall_base = mktime(&saturday) + (market ? 0. : .5);
        L->wall_mono = base;
        ui->word_start = ui->last_input = base;
        ui_update_sprites(L, o, base);
        gl_upload_background(L->gl, o);
        double t, slide = -1.;
        while (true) {
            if (market) {
                // Both clocks are supplied by the same continuous walk.
                char line[64];
                if (!fgets(line, sizeof line, stdin) || sscanf(line, "%lf %lf", &t, &slide) != 2 ||
                    !isfinite(t) || !isfinite(slide) || t < 0 || t > 60 || slide > t) break;
            } else if (!film_time(&t)) break;
            double now = (market || slider || unlock ? base : T0) + t;
            struct scene_inputs in;
            sim_inputs(&in, now - T0);
            if (market) {
                // Look into the right-hand crossing on 51.1. At t=4 the
                // center ray meets the shop line at z=18.9 (middle of bay 4):
                // .212*79.73 - .94 - .78 + 2.49/.67. Walk at 2.5x.
                o->scn.t0 = now - (69.73 + 2.5 * t);
                double turn = fmax(0., 1. - fabs(t - 4.) / 2.);
                o->scn.market_yaw = (atan(.67) + atan(.018 * 1.14)) * turn*turn*(3.-2.*turn);
                in.pointer[0] = in.pointer[1] = 0;
                // Tick on 49.3, then stay in the same displayed minute.
                L->wall_mono = base + fmax(0., t - 4.);
            }
            if (!scene_render(&o->scn, FW, FH, now, &in, &L->cfg)) return 1;
            glBindFramebuffer(GL_FRAMEBUFFER, fbo);
            if (!market && !slider && !unlock) {
                gl_draw_scene_only(L, o, now, FW, FH);
            } else {
                if (market) {
                    double k = fmin(1., fmax(0., slide));
                    double start = now - slide;
                    ui->knob = o->spr->lay.knob_travel / o->spr->lay.s * k*k*(3-2*k);
                    if (k == 1.) ui->snap_t0 = start + 1.;
                    if (slide >= 1.3) L->state = LS_UNLOCKING, ui->unlock_t0 = start + 1.3;
                    if (slide >= 1.5) L->state = LS_REVEAL, ui->reveal_t0 = start + 1.5;
                } else if (unlock) {
                    double k = fmin(1, fmax(0, (t-1.2)/.7));
                    ui->knob = o->spr->lay.knob_travel / o->spr->lay.s * k*k*(3-2*k);
                    if (k == 1) ui->snap_t0 = base + 1.9;
                    if (t >= 2.1) {
                        ui->mode = UM_PASSWORD;
                        ui->mode_t = fmin(1, (t-2.1)*5);
                        int count = fmin(10, fmax(0, (t-2.4)*22));
                        while (ui->pw_chars < count) {
                            ui->pw_chars++;
                            ui->dots_version++;
                            gems_add(&ui->gems, ui_gem_slots(&o->spr->lay, &L->cfg),
                                     ui->pw_chars, base + 2.4 + ui->pw_chars/22.);
                        }
                    }
                    if (t >= 2.95) L->state = LS_UNLOCKING, ui->unlock_t0 = base+2.95;
                    if (t >= 3.15) L->state = LS_REVEAL, ui->reveal_t0 = base+3.15;
                }
                struct frame f;
                ui_update_sprites(L, o, now);
                lk_frame_params(L, o, now, L->state == LS_REVEAL, &f);
                gl_upload_sprites(L->gl, o);
                gl_draw_final(L, o, &f, fbo, FW, FH);
                lk_frame_rendered(L, o, &f);
            }
            film_publish(&film, L->state == LS_REVEAL && desk.w == FW && desk.h == FH ? desk.rgba : NULL);
        }
        return 0;
    }

    if (want(only, "lock")) {
        static const double ts[] = {0, 0.06, 0.12, 0.18, 0.22, 0.25, 0.28, 0.32, 0.36, 0.40, 0.44, 0.50, 0.60, 0.70, 0.80, 0.90, 1.0, 1.14};
        for (size_t i = 0; i < sizeof ts / sizeof ts[0]; i++) {
            snprintf(name, sizeof name, "lock-%s-%04d", style_name(L->cfg.style), (int)(ts[i] * 1000));
            frame_at(L, o, T0 + ts[i], false, out, name, NULL);
        }
    }
    double idle = T0 + 5;  // past every lock animation
    if (want(only, "scene")) {
        static const double sh[] = {0.3, 0.9, 1.3, 1.7};
        for (size_t i = 0; i < 4; i++) {
            snprintf(name, sizeof name, "scene-%s-shimmer%zu", style_name(L->cfg.style), i);
            ui->last_input = idle;
            frame_at(L, o, idle + sh[i], false, out, name, NULL);
        }
    }
    if (want(only, "slide")) {
        ui_update_sprites(L, o, idle);
        float travel = o->spr ? o->spr->lay.knob_travel / o->spr->lay.s : 300;
        float ks[] = {0.25f, 0.6f, 0.95f};
        for (int i = 0; i < 3; i++) {
            ui->knob = travel * ks[i];
            ui->last_input = idle;
            ui->spark = 0.85f;  // mid-drag energy
            ui->spark_t = idle + 1.1;
            snprintf(name, sizeof name, "slide-%s-%d", style_name(L->cfg.style), (int)(ks[i] * 100));
            frame_at(L, o, idle + 1.1, false, out, name, NULL);
        }
        ui->spark = 0;
        // the charged snap at the end
        ui->knob = travel;
        ui->snap_t0 = idle + 1.5;
        static const double sn[] = {0.02, 0.08, 0.16, 0.28};
        for (int i = 0; i < 4; i++) {
            snprintf(name, sizeof name, "snap-%s-%03d", style_name(L->cfg.style), (int)(sn[i] * 1000));
            frame_at(L, o, ui->snap_t0 + sn[i], false, out, name, NULL);
        }
        ui->snap_t0 = 0;
        ui->knob = 0;
    }
    if (want(only, "password")) {
        ui->mode = UM_PASSWORD;
        ui->mode_t = 1;
        ui->pw_chars = 9;
        ui->dots_version++;
        ui_update_sprites(L, o, idle + 2);
        gems_reset(&ui->gems);
        for (int i = 0; i < 9; i++) gems_add(&ui->gems, ui_gem_slots(&o->spr->lay, &L->cfg), i + 1, idle + 2 - 3.0 + i * 0.1);
        snprintf(name, sizeof name, "password-%s", style_name(L->cfg.style));
        frame_at(L, o, idle + 2, false, out, name, NULL);
        ui->caps = true;
        ui->n_layouts = 2;
        snprintf(ui->layout, sizeof ui->layout, "US");
        ui->dots_version++;
        text_expand(L->cfg.text[TX_TRIES], ui->message, sizeof ui->message, 2, 0);
        ui->msg_kind = MSG_ERROR;
        ui->msg_t0 = idle;
        ui->msg_version++;
        ui->shake_t0 = idle + 2;
        gems_clear(&ui->gems, idle + 2, GFX_DROP);
        for (int i = 0; i < 3; i++) {
            snprintf(name, sizeof name, "wrong-%s-%d", style_name(L->cfg.style), i);
            frame_at(L, o, idle + 2 + 0.03 + i * 0.07, false, out, name, NULL);
        }
        ui->pw_chars = 0;
        gems_reset(&ui->gems);
        ui->caps = false;
        ui->n_layouts = 1;
        ui->layout[0] = 0;
        ui->message[0] = 0;
        ui->msg_version++;
        ui->dots_version++;
        ui->shake_t0 = 0;
        ui->mode = UM_SLIDE;
        ui->mode_t = 0;
    }
    if (named(only, "swiped")) {  // an accepted swipe: the handle stays at the end while the light crosses
        ui->mode = UM_SLIDE;
        ui->mode_t = 0;
        ui_update_sprites(L, o, idle);
        ui->knob = o->spr->lay.knob_travel / o->spr->lay.s;
        L->state = LS_UNLOCKING;
        ui->unlock_t0 = ui->snap_t0 = idle + 3;
        gems_fuse(&ui->gems, ui->unlock_t0);
        for (int ms = 30; ms <= 240; ms += 70) {
            snprintf(name, sizeof name, "swiped-%03d", ms);
            frame_at(L, o, ui->unlock_t0 + ms / 1000.0, false, out, name, NULL);
        }
        gems_reset(&ui->gems);
        ui->knob = 0;
        ui->snap_t0 = 0;
        L->state = LS_LOCKED;
    }
    if (want(only, "unlock")) {
        L->state = LS_UNLOCKING;
        ui->unlock_t0 = idle + 3;
        static const double uf[] = {0.05, 0.12, 0.17};
        for (int i = 0; i < 3; i++) {
            snprintf(name, sizeof name, "unlock-fade-%s-%03d", style_name(L->cfg.style), (int)(uf[i] * 1000));
            frame_at(L, o, ui->unlock_t0 + uf[i], false, out, name, NULL);
        }
        L->state = LS_REVEAL;
        ui->reveal_t0 = idle + 4;
        static const double rv[] = {0, 0.05, 0.10, 0.16, 0.22, 0.28, 0.34, 0.40, 0.46, 0.54, 0.62, 0.72, 0.84, 1.0};
        for (size_t i = 0; i < sizeof rv / sizeof rv[0]; i++) {
            snprintf(name, sizeof name, "reveal-%s-%04d", style_name(L->cfg.style), (int)(rv[i] * 1000));
            frame_at(L, o, ui->reveal_t0 + rv[i], true, out, name, &desk);
        }
        L->state = LS_LOCKED;
    }
    if (want(only, "prime")) {  // the glass overlay's first frame as it goes out through shm
        L->state = LS_REVEAL;
        ui->reveal_t0 = idle + 6;
        struct shm_buffer fake = {0};
        fake.w = o->pw;
        fake.h = o->ph;
        fake.stride = o->pw * 4;
        fake.data = calloc((size_t)fake.stride, (size_t)fake.h);
        struct frame f;
        ui_update_sprites(L, o, ui->reveal_t0);
        lk_frame_params(L, o, ui->reveal_t0, true, &f);
        bool ok = gl_render_to_shm(L, o, &f, &fake);
        cairo_surface_t *cs = cairo_image_surface_create_for_data(fake.data, CAIRO_FORMAT_ARGB32, fake.w, fake.h, fake.stride);
        snprintf(name, sizeof name, "prime-%s", style_name(L->cfg.style));
        save(cs, out, name);
        printf("prime readback %s\n", ok ? "ok" : "FAILED");
        cairo_surface_destroy(cs);
        free(fake.data);
        L->state = LS_LOCKED;
    }
    if (want(only, "gems")) {
        // scripted typing: overlapping springs, backspace burn, clear scatter, wrong drop, success fuse
        ui->mode = UM_PASSWORD;
        ui->mode_t = 1;
        ui->knob = 0;
        L->state = LS_LOCKED;
        ui_update_sprites(L, o, idle);
        int slots = ui_gem_slots(&o->spr->lay, &L->cfg);
        gems_reset(&ui->gems);
        double T = idle + 10;
        struct { double at; char what; } script[] = {
            {0.00, 'a'}, {0.09, 'a'}, {0.17, 'a'}, {0.24, 'a'}, {0.36, 'a'}, {0.44, 'a'}, {0.55, 'a'}, {0.63, 'a'},
            {2.00, 'b'}, {3.00, 'c'}, {4.00, 'a'}, {4.10, 'a'}, {4.20, 'a'}, {4.30, 'a'}, {4.40, 'a'}, {5.50, 'w'},
            {6.50, 'a'}, {6.60, 'a'}, {6.70, 'a'}, {6.80, 'a'}, {6.90, 'a'}, {7.00, 'a'}, {8.00, 's'}};
        double shots[] = {0.03, 0.10, 0.20, 0.30, 0.50, 0.75, 1.60, 2.04, 2.12, 2.22, 2.36, 3.05, 3.14, 3.26, 3.40,
                          5.56, 5.66, 5.80, 5.98, 8.03, 8.08, 8.14, 8.20, 8.26};
        size_t si = 0, ns = sizeof script / sizeof script[0];
        for (size_t k = 0; k < sizeof shots / sizeof shots[0]; k++) {
            double t = shots[k];
            while (si < ns && script[si].at <= t) {
                double at = T + script[si].at;
                switch (script[si].what) {
                case 'a': ui->pw_chars++; gems_add(&ui->gems, slots, ui->pw_chars, at); break;
                case 'b': ui->pw_chars--; gems_backspace(&ui->gems, slots, ui->pw_chars, at); break;
                case 'c': ui->pw_chars = 0; gems_clear(&ui->gems, at, GFX_SCATTER); break;
                case 'w': ui->pw_chars = 0; gems_clear(&ui->gems, at, GFX_DROP); ui->shake_t0 = at; break;
                case 's': gems_fuse(&ui->gems, at); ui->success_t0 = at; break;
                }
                ui->dots_version++;
                si++;
            }
            gems_gc(&ui->gems, T + t);
            snprintf(name, sizeof name, "gems-%s-%s-%04d", style_name(L->cfg.style),
                     L->cfg.dots == DOTS_DOTS ? "dots" : L->cfg.dots == DOTS_DIAMONDS ? "diamonds" : "hex", (int)(t * 1000));
            frame_at(L, o, T + t, false, out, name, NULL);
        }
        ui->mode = UM_SLIDE;
        ui->mode_t = 0;
        ui->pw_chars = 0;
        gems_reset(&ui->gems);
        ui->success_t0 = 0;
        ui->shake_t0 = 0;
    }
    if (named(only, "bench")) {  // GPU cost of an idle scene frame (shimmer running), full redraw
        ui->mode = UM_SLIDE;
        ui->mode_t = 0;
        ui->last_input = idle;
        struct frame f;
        ui_update_sprites(L, o, idle);
        gl_upload_sprites(L->gl, o);
        gl_upload_background(L->gl, o);
        glBindFramebuffer(GL_FRAMEBUFFER, fbo);
        for (int i = 0; i < 10; i++) {  // warm up
            lk_frame_params(L, o, idle + 0.5 + i * 0.033, false, &f);
            gl_draw(L, o, &f, FW, FH);
        }
        glFinish();
        double t0 = now_s();
        int n = 120;
        for (int i = 0; i < n; i++) {
            lk_frame_params(L, o, idle + 1.0 + i * 0.033, false, &f);
            gl_draw(L, o, &f, FW, FH);
            glFinish();
        }
        printf("bench %s slider: %.2f ms per full frame (%dx%d)\n", L->cfg.slider == SLIDER_NEON ? "neon" : "classic",
               (now_s() - t0) * 1000.0 / n, FW, FH);
    }
    if (named(only, "partial")) {
        // shimmer frames drawn the way the compositor gets them (scissored onto the previous frame, buffer age 1)
        // must equal full redraws: run 3.6 s of them (a whole sweep, its rest and the next start) and compare
        ui->mode = UM_SLIDE;
        ui->mode_t = 0;
        ui->knob = ui->knob_v = 0;
        ui->spark = 0;
        ui->last_input = idle;
        ui_update_sprites(L, o, idle);
        gl_upload_sprites(L->gl, o);
        gl_upload_background(L->gl, o);
        GLuint ref_tex, ref_fbo;
        glGenTextures(1, &ref_tex);
        glBindTexture(GL_TEXTURE_2D, ref_tex);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, FW, FH, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        glGenFramebuffers(1, &ref_fbo);
        glBindFramebuffer(GL_FRAMEBUFFER, ref_fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, ref_tex, 0);
        uint8_t *pa = malloc((size_t)FW * FH * 4), *pb = malloc((size_t)FW * FH * 4);
        struct frame f;
        double t = idle + 0.3;
        lk_frame_params(L, o, t, false, &f);
        glBindFramebuffer(GL_FRAMEBUFFER, fbo);
        gl_draw(L, o, &f, FW, FH);
        lk_frame_rendered(L, o, &f);
        int worst = 0, n_part = 0, n_skip = 0;
        double area = 0;
        for (int k = 1; k <= 108; k++) {
            t += 1.0 / 30;
            lk_frame_params(L, o, t, false, &f);
            glBindFramebuffer(GL_FRAMEBUFFER, fbo);
            if (lk_shimmer_damage(L, o, &f)) {
                int sc[4] = {f.px < 0 ? 0 : f.px, f.py < 0 ? 0 : f.py, 0, 0};
                sc[2] = (f.px + f.pw > FW ? FW : f.px + f.pw) - sc[0];
                sc[3] = (f.py + f.ph > FH ? FH : f.py + f.ph) - sc[1];
                gl_draw_scissored(L, o, &f, FW, FH, sc);
                lk_frame_rendered(L, o, &f);
                n_part++;
                area += (double)sc[2] * sc[3];
            } else n_skip++;
            if (k % 6) continue;
            glReadPixels(0, 0, FW, FH, GL_RGBA, GL_UNSIGNED_BYTE, pa);
            glBindFramebuffer(GL_FRAMEBUFFER, ref_fbo);
            gl_draw(L, o, &f, FW, FH);
            glReadPixels(0, 0, FW, FH, GL_RGBA, GL_UNSIGNED_BYTE, pb);
            int w = 0, bad = 0;
            for (size_t i = 0; i < (size_t)FW * FH * 4; i++) {
                int dd = abs((int)pa[i] - (int)pb[i]);
                if (dd > w) w = dd;
                if (dd > 1) bad++;
            }
            if (w > worst) worst = w;
            if (w > 1) printf("partial: t=%.3f differs from a full redraw by up to %d (%d values > 1)\n", t - idle, w, bad);
        }
        printf("partial %s: %d partial frames (avg %.0f px, %.1f%% of the output), %d skipped, worst diff %d -> %s\n",
               L->cfg.slider == SLIDER_NEON ? "neon" : "classic", n_part, n_part ? area / n_part : 0.0,
               n_part ? 100.0 * area / n_part / ((double)FW * FH) : 0.0, n_skip, worst, worst <= 1 ? "OK" : "FAIL");
        free(pa);
        free(pb);
        glDeleteFramebuffers(1, &ref_fbo);
        glDeleteTextures(1, &ref_tex);
    }
    if (named(only, "word-state")) {
        ui_update_sprites(L, o, T0 + 5);
        // Use a single presentation origin, as the Wayland lock does. Exercise
        // scheduling separately from exporting frames with the CRT plate frozen.
        double start = T0 + lk_lock_anim_len(L);
        struct frame f;
        lk_frame_params(L, o, start - .01, false, &f);
        bool ok = ui->word_start == 0;
        lk_frame_params(L, o, start + 1e-6, false, &f);
        start = ui->word_start;
        ok &= start > 0 && f.word_time == 0;
        for (int i = 0; i <= 64; i++) {
            double t = start + i / 30.;
            lk_frame_params(L, o, t, false, &f);
            ok &= fabs(f.word_time - i / 30.) < .001;
            lk_frame_rendered(L, o, &f);
            o->last_render = t;
            double wait = lk_word_wait(L, o, t);
            ok &= i < 64 ? fabs(wait - 1./30) < .001 : wait < 0;
        }
        ok &= lk_word_wait(L, o, start + 120) < 0;
        o->word_settled = false;
        o->power_off = true;
        ok &= lk_word_wait(L, o, start + .2) < 0;
        o->power_off = false;
        o->main = false;
        ok &= lk_word_wait(L, o, start + .2) < 0;
        o->main = true;
        ui->word_canceled = true;
        ok &= lk_word_wait(L, o, start + .2) < 0;
        ui->mode = UM_PASSWORD;
        ok &= lk_word_wait(L, o, start + .2) < 0;
        printf("word presentation, pacing, DPMS, ambient, activation, idle: %s\n", ok ? "PASS" : "FAIL");
    }
    bool word_live = named(only, "slide-live");
    bool word_probe = word_live || named(only, "slide-word") || named(only, "word-bench");
    if (word_probe || named(only, "hud") || named(only, "glitch") || named(only, "copy")) {
        // a fixed wall clock: 10:09:58.80 today, so a strip crosses a second tick and a minute tick
        time_t nowt = time(NULL);
        struct tm tm;
        localtime_r(&nowt, &tm);
        tm.tm_hour = 10;
        tm.tm_min = 9;
        tm.tm_sec = 58;
        L->wall_base = (double)mktime(&tm) + 0.80;
        L->wall_mono = T0 + 8.0;
        if (bgname) {
            const struct scene_def *sd = scene_find(bgname);
            if (sd) {
                o->scn.def = sd;
                o->scn.quality = quality;
                o->scn.t0 = T0;
                o->scn.intro_t0 = T0;
                struct scene_inputs in;
                if (sd->feedback)
                    for (double st = 0; st < 8.0; st += 1.0 / 30) {
                        sim_inputs(&in, st);
                        scene_render(&o->scn, o->pw, o->ph, T0 + st, &in, &L->cfg);
                    }
                sim_inputs(&in, 8.0);
                scene_render(&o->scn, o->pw, o->ph, T0 + 8.0, &in, &L->cfg);
            }
        }
        ui->last_input = T0 + 8.0 - 30;  // the shimmer resting
        if (getenv("BOUNCER_TEST_PTR")) {  // where the pointer is (the holographic emblem's angle)
            L->ptr_target[0] = (float)atof(getenv("BOUNCER_TEST_PTR"));
            L->ptr_target[1] = 0.3f;
        }
        const char *kick = getenv("BOUNCER_TEST_KICK");  // key | alarm: a frame in the middle of a post-stack kick
        if (kick) {
            double tk = T0 + 8.0 + 0.5 - 0.04;
            L->post_kick = 1.f;
            L->post_kick_t = tk;
            if (!strcmp(kick, "alarm")) {
                L->scene_in.alarm = 1.f;
                L->alarm_t = tk;
                ui->shake_t0 = tk;
            }
        }
        if (word_probe) {
            // Freeze the scene, CRT and clock at the same instant as the mock's plate.
            // Advance only presentation age to isolate the changed pixels and GPU work.
            double plate = T0 + 8.5;
            ui_update_sprites(L, o, plate);
            gl_upload_sprites(L->gl, o);
            gl_upload_background(L->gl, o);
            struct sprite *slot = &o->spr->s[SPR_WORD_CLEAN];
            printf("word slot %dx%d%+.0f%+.0f\n", slot->w, slot->h, slot->x, slot->y);
            bool bench = named(only, "word-bench");
            GLuint query = 0;
            if (bench && strstr((const char *)glGetString(GL_EXTENSIONS), "GL_EXT_disjoint_timer_query"))
                glGenQueries(1, &query);
            double ns = 0;
            int samples = 0;
            for (int i = 0; i < 81; i++) {
                double t = word_live ? plate + i / 30. : plate;
                ui->word_start = t - i / 30.;
                if (word_live) ui->last_input = plate;
                struct frame f;
                lk_frame_params(L, o, t, false, &f);
                if (query) glBeginQuery(GL_TIME_ELAPSED_EXT, query);
                if ((bench || word_live) && o->scn.def) {
                    struct scene_inputs in;
                    sim_inputs(&in, 8 + i / 30.);
                    scene_render(&o->scn, o->pw, o->ph, plate + i / 30., &in, &L->cfg);
                }
                gl_draw_final(L, o, &f, fbo, FW, FH);
                if (query) {
                    glEndQuery(GL_TIME_ELAPSED_EXT);
                    GLuint elapsed;
                    glGetQueryObjectuiv(query, GL_QUERY_RESULT, &elapsed);
                    GLint disjoint;
                    glGetIntegerv(GL_GPU_DISJOINT_EXT, &disjoint);
                    if (i >= 3 && i < 64 && !disjoint) { ns += elapsed; samples++; }
                }
                lk_frame_rendered(L, o, &f);
                if (!bench) {
                    snprintf(name, sizeof name, "word-%03d", i);
                    cairo_surface_t *surface = read_fbo();
                    save(surface, out, name);
                    cairo_surface_destroy(surface);
                }
            }
            if (query) glDeleteQueries(1, &query);
            if (bench) printf("%s: GPU %.4f ms/frame (%d timer samples)\n", glGetString(GL_RENDERER),
                              samples ? ns / samples / 1e6 : -1, samples);
            // Isolate the lock's idle HUD on a static scene between clock ticks,
            // sampling every possible 30 Hz redraw for ten seconds after settlement.
            L->cfg.clock_style = CLK_CLASSIC;
            ui->word_start = plate - 64 / 30.;
            for (int sweep = 0; sweep <= 1; sweep++) {
                if (sweep) ui->last_input = plate - 64 / 30.;
                int draws = 0;
                for (int i = 1; i <= 300; i++) {
                    double now = plate + i / 30.;
                    if (lk_frame_interval(L, now) <= 0 && lk_word_wait(L, o, now) < 0) continue;
                    struct frame f;
                    lk_frame_params(L, o, now, false, &f);
                    if (!lk_shimmer_damage(L, o, &f)) continue;
                    gl_draw_final(L, o, &f, fbo, FW, FH);
                    lk_frame_rendered(L, o, &f);
                    draws++;
                }
                printf("%s HUD draws in 10 s: %d\n", sweep ? "shimmer" : "idle", draws);
            }
            if (bench && o->scn.def) {
                int scene_draws = 0;
                o->scn.fps = 30;
                o->scn.last = plate;
                for (int i = 1; i <= 600; i++) {
                    double now = plate + i / 60., wait = 0;
                    if (!stage_due(L, o, now, &wait) && lk_word_wait(L, o, now) != 0) continue;
                    stage_render(L, o, now, 1);
                    struct frame f;
                    lk_frame_params(L, o, now, false, &f);
                    gl_draw_final(L, o, &f, fbo, FW, FH);
                    lk_frame_rendered(L, o, &f);
                    scene_draws++;
                }
                printf("live scene draws in 10 s: %d\n", scene_draws);
            }
        }
        if (named(only, "hud")) frame_at(L, o, T0 + 8.0 + 0.5, false, out, frame_name ? frame_name : "hud", NULL);
        if (named(only, "copy")) {
            // every line of the password step ([text]): copy-<state>[-<name>].png
            const char *pre = frame_name ? frame_name : "copy";
            double tc = T0 + 8.5;
            int slots;
            ui_update_sprites(L, o, tc);
            slots = ui_gem_slots(&o->spr->lay, &L->cfg);
#define SHOT(state) do { snprintf(name, sizeof name, "%s-%s", pre, state); frame_at(L, o, tc, false, out, name, NULL); } while (0)
#define MSG(kind_, txt) do { snprintf(ui->message, sizeof ui->message, "%.*s", (int)sizeof ui->message - 1, txt); ui->msg_kind = kind_; ui->msg_t0 = tc - 1; ui->msg_version++; } while (0)
            SHOT("slide");
            ui->mode = UM_PASSWORD;
            ui->mode_t = 1;
            ui->last_input = tc;
            ui->dots_version++;
            SHOT("prompt");
            for (int i = 0; i < 7; i++) gems_add(&ui->gems, slots, i + 1, tc - 3.0 + i * 0.1);
            ui->pw_chars = 7;
            ui->authenticating = true;
            ui->dots_version++;
            SHOT("checking");
            ui->authenticating = false;
            ui->caps = true;
            ui->dots_version++;
            SHOT("caps");
            ui->caps = false;
            ui->pw_chars = 0;
            gems_reset(&ui->gems);
            ui->dots_version++;
            MSG(0, L->cfg.text[TX_EMPTY]);
            SHOT("empty");
            MSG(1, L->cfg.text[TX_WRONG]);
            SHOT("wrong");
            char m[TEXT_MAX + 32];
            text_expand(L->cfg.text[TX_TRIES], m, sizeof m, 2, 0);
            MSG(1, m);
            SHOT("two-left");
            text_expand(L->cfg.text[TX_TRIES], m, sizeof m, 1, 0);
            MSG(1, m);
            SHOT("tries");
            text_expand(L->cfg.text[TX_COOLDOWN], m, sizeof m, 0, 30);
            MSG(1, m);
            SHOT("cooldown");
            if (frame_name && !strcmp(frame_name, "password-policy")) {
                const int waits[] = {10, 42, 60, 300, 600};
                for (size_t i = 0; i < sizeof waits / sizeof waits[0]; i++) {
                    text_expand(L->cfg.text[TX_COOLDOWN], m, sizeof m, 0, waits[i]);
                    MSG(1, m);
                    snprintf(name, sizeof name, "%s-wait-%d", pre, waits[i]);
                    frame_at(L, o, tc, false, out, name, NULL);
                }
            }
            ui->message[0] = 0;
            ui->msg_version++;
            // the success line over the warm-up (needs --capture for the desktop underneath)
            L->state = LS_REVEAL;
            ui->reveal_t0 = tc;
            snprintf(name, sizeof name, "%s-success", pre);
            frame_at(L, o, tc + 0.42, true, out, name, &desk);
            L->state = LS_LOCKED;
            ui->mode = UM_SLIDE;
            ui->mode_t = 0;
#undef SHOT
#undef MSG
        }
        if (named(only, "glitch")) {
            // the second tick at +0.20 s, the minute tick at +1.20 s
            static const double gt[] = {0.15, 0.21, 0.24, 0.28, 0.32, 0.37, 0.43, 0.52, 0.70, 1.21, 1.25, 1.30, 1.36, 1.43, 1.52, 1.62, 1.75, 2.0};
            for (size_t i = 0; i < sizeof gt / sizeof gt[0]; i++) {
                snprintf(name, sizeof name, "%s-%04d", frame_name ? frame_name : "glitch", (int)lround(gt[i] * 1000));
                frame_at(L, o, T0 + 8.0 + gt[i], false, out, name, NULL);
            }
        }
        printf("render-test: frames in %s (%dx%d px)\n", out, FW, FH);
        return 0;
    }
    if (named(only, "scene-check")) {  // compile every scene, print the GLSL log of failures
        int bad = scene_check_all(scene_report);
        return bad ? 1 : 0;
    }
    if (bgname) {
        const struct scene_def *sd = scene_find(bgname);
        if (!sd) {
            fprintf(stderr, "render-test: no scene '%s'. Scenes:", bgname);
            for (int i = 0; i < scene_count(); i++) fprintf(stderr, " %s", scene_at(i)->name);
            fprintf(stderr, "\n");
            return EXIT_USAGE;
        }
        o->scn.def = sd;
        o->scn.quality = quality;
        o->scn.ambient = ambient;
        o->scn.t0 = T0;
        o->scn.intro_t0 = T0;
        double tl[32] = {0.4, 1.2, 2.5, 5.0, 8.0, 12.0, 18.0, 30.0};
        int nt = 8;
        if (times_arg) {
            nt = 0;
            char tb[256];
            snprintf(tb, sizeof tb, "%s", times_arg);
            for (char *sv = NULL, *tk = strtok_r(tb, ",", &sv); tk && nt < 32; tk = strtok_r(NULL, ",", &sv)) tl[nt++] = atof(tk);
        }
        struct scene_inputs in;
        if (named(only, "scene-bench")) {
            // GPU time per frame of the scene pass alone, per quality, at this output's size
            for (int q = 0; q <= 2; q++) {
                o->scn.quality = q;
                for (int k = 0; k < 5; k++) {
                    sim_inputs(&in, 7.0 + k * 0.033);
                    scene_render(&o->scn, o->pw, o->ph, T0 + 7.0 + k * 0.033, &in, &L->cfg);
                }
                glFinish();
                int n = 60;
                double t0 = now_s();
                for (int k = 0; k < n; k++) {
                    sim_inputs(&in, 8.0 + k * 0.033);
                    scene_render(&o->scn, o->pw, o->ph, T0 + 8.0 + k * 0.033, &in, &L->cfg);
                    glFinish();
                }
                double ms = (now_s() - t0) * 1000.0 / n;
                printf("bench %-12s q%d %4dx%-4d %6.2f ms/frame  (%s)\n", sd->name, q, o->scn.w, o->scn.h, ms, o->scn.failed ? "FAILED" : "ok");
            }
            o->scn.quality = quality;
        }
        double sim_t = 0;  // feedback scenes: simulated up to here
        if (named(only, "frame-bench")) {
            // a whole hero frame, timed in parts: the scene pass, the lock screen over it, the CRT post stack
            ui->last_input = T0 + 7.0 - 30;
            ui_update_sprites(L, o, T0 + 7.0);
            gl_upload_sprites(L->gl, o);
            gl_upload_background(L->gl, o);
            struct frame fr;
            double ts = 0, tu = 0, tp = 0;
            int n = 45;
            for (int k = -5; k < n; k++) {
                double tt = T0 + 7.0 + k * 0.033;
                sim_inputs(&in, tt - T0);
                glFinish();
                double a0 = now_s();
                scene_render(&o->scn, o->pw, o->ph, tt, &in, &L->cfg);
                glFinish();
                double a1 = now_s();
                lk_frame_params(L, o, tt, false, &fr);
                bool post = gl_draw_final(L, o, &fr, fbo, FW, FH);
                glFinish();
                double a2 = now_s();
                if (k < 0) continue;
                ts += a1 - a0;
                tu += a2 - a1;
                (void)post;
            }
            (void)tp;
            printf("frame %-12s q%d: scene %.2f ms + lock screen%s %.2f ms = %.2f ms per frame (%dx%d)\n", sd->name, o->scn.quality,
                   ts * 1000 / n, L->cfg.crt != CRT_OFF ? " + crt post" : "", tu * 1000 / n, (ts + tu) * 1000 / n, FW, FH);
        }
        if (want(only, "scenes")) {  // the background alone, upscaled like on screen
            for (int i = 0; i < nt; i++) {
                if (sd->feedback) {  // a state that depends on its history: step there at 30 Hz
                    if (tl[i] < sim_t) {
                        scene_release(&o->scn);
                        o->scn.last = 0;
                        sim_t = 0;
                    }
                    for (; sim_t + 1.0 / 30 < tl[i]; sim_t += 1.0 / 30) {
                        sim_inputs(&in, sim_t);
                        scene_render(&o->scn, o->pw, o->ph, T0 + sim_t, &in, &L->cfg);
                    }
                    sim_t = tl[i];
                }
                sim_inputs(&in, tl[i]);
                if (!scene_render(&o->scn, o->pw, o->ph, T0 + tl[i], &in, &L->cfg)) break;
                glBindFramebuffer(GL_FRAMEBUFFER, fbo);
                gl_draw_scene_only(L, o, T0 + tl[i], FW, FH);
                glFinish();
                cairo_surface_t *s = read_fbo();
                snprintf(name, sizeof name, "bg-%s-q%d%s-t%05d", sd->name, o->scn.quality, ambient ? "-amb" : "", (int)lround(tl[i] * 1000));
                save(s, out, name);
                cairo_surface_destroy(s);
            }
        }
        if (want(only, "scene-ui")) {  // the lock screen over it
            double tu = nt > 0 && times_arg ? tl[0] : 8.0;
            if (sd->feedback)
                for (double st = 0; st < tu; st += 1.0 / 30) {
                    sim_inputs(&in, st);
                    scene_render(&o->scn, o->pw, o->ph, T0 + st, &in, &L->cfg);
                }
            sim_inputs(&in, tu);
            if (scene_render(&o->scn, o->pw, o->ph, T0 + tu, &in, &L->cfg)) {
                ui->last_input = T0 + tu - 30;  // shimmer resting
                snprintf(name, sizeof name, "ui-%s-q%d-t%05d", sd->name, o->scn.quality, (int)lround(tu * 1000));
                frame_at(L, o, T0 + tu, false, out, name, NULL);
            }
        }
        if (o->scn.failed) fprintf(stderr, "render-test: scene %s failed to compile (see the log above)\n", sd->name);
        printf("render-test: frames in %s (%dx%d px)\n", out, FW, FH);
        return o->scn.failed ? 1 : 0;
    }
    if (want(only, "clock")) {
        o->main = false;
        snprintf(name, sizeof name, "clockonly-%s", style_name(L->cfg.style));
        frame_at(L, o, idle + 1, false, out, name, NULL);
        o->main = true;
    }
    printf("render-test: frames in %s (%dx%d px)\n", out, o->pw, o->ph);
    return 0;
}

// ------------------------------------------------------------------------------------------ the greeter kit
// What Drop In's SDDM theme reuses from the lock screen (the interface is documented in KIT.md): per output
// size a plate (the scene + the bands + the empty password field, through the CRT stack: no text, no status,
// never a personal picture), the neon clock's glyphs pre-colored per clock slot, and the layout in pixels.
static double kit_scan(double y, double s) { return 0.5 + 0.5 * cos(y * 6.28318 / (3.0 * s)); }

static bool kit_clock_slots(const struct output *o, const struct config *cfg, const char *dir, const char *tag) {
    const struct output_sprites *sp = o->spr;
    const struct clock_atlas *at = &sp->atlas;
    cairo_surface_t *src = sp->s[SPR_ATLAS].surf;
    if (!at->ok || !src) return false;
    cairo_surface_flush(src);
    int W = cairo_image_surface_get_width(src), H = cairo_image_surface_get_height(src), st = cairo_image_surface_get_stride(src);
    const uint8_t *d = cairo_image_surface_get_data(src);
    const struct layout *ly = &sp->lay;
    double ytop = ly->clock[1] + ly->clock[3] / 2 - at->cell_h / 2;
    const struct palette *pal = &cfg->pal;
    int nrb = pal->n_rainbow > 0 ? pal->n_rainbow : 1;
    for (int slot = 0; slot < 5; slot++) {   // HH:MM - gl.c draw_clock's color walk for clk_n = 5
        float hue = slot / 4.f * (nrb - 1);
        int k = (int)floorf(hue);
        float fr = hue - k;
        const rgba *c0 = &pal->rainbow[k < nrb ? k : nrb - 1], *c1 = &pal->rainbow[k + 1 < nrb ? k + 1 : nrb - 1];
        double cr = c0->r + (c1->r - c0->r) * fr, cg = c0->g + (c1->g - c0->g) * fr, cb = c0->b + (c1->b - c0->b) * fr;
        cairo_surface_t *out = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, W, H);
        cairo_surface_flush(out);
        uint8_t *q = cairo_image_surface_get_data(out);
        int qs = cairo_image_surface_get_stride(out);
        for (int y = 0; y < H; y++) {
            double tint = 1.0 + (0.70 + 0.30 * kit_scan(ytop + y + 0.5, ly->s) - 1.0) * 0.55;   // hb_scan_tint(sl, 0.55)
            for (int x = 0; x < W; x++) {
                const uint8_t *px = d + (size_t)y * st + x * 4;
                double core = px[0] / 255.0, glow = (px[1] / 255.0 * 0.55 + px[2] / 255.0 * 0.42) * tint;   // FS_CLOCK
                double r = core + cr * glow, g = core + cg * glow, b = core + cb * glow;
                double a = fmax(r, fmax(g, b));
                if (a > 1) { r /= a; g /= a; b /= a; a = 1; }   // white-hot cores saturate
                uint32_t *o32 = (uint32_t *)(q + (size_t)y * qs + x * 4);
                *o32 = (uint32_t)lround(a * 255) << 24 | (uint32_t)lround(r * 255) << 16 | (uint32_t)lround(g * 255) << 8 | (uint32_t)lround(b * 255);
            }
        }
        cairo_surface_mark_dirty(out);
        char path[PATH_MAX + 96];
        snprintf(path, sizeof path, "%s/clock-%s-%d.png", dir, tag, slot);
        cairo_status_t ok = cairo_surface_write_to_png(out, path);
        cairo_surface_destroy(out);
        if (ok != CAIRO_STATUS_SUCCESS) return false;
    }
    return true;
}

static void kit_rect(FILE *f, const char *name, const float *r) {
    fprintf(f, "      \"%s\": [%.1f, %.1f, %.1f, %.1f],\n", name, r[0], r[1], r[2], r[3]);
}

static void kit_str(FILE *f, const char *name, const char *v, bool last) {
    fprintf(f, "  \"%s\": \"", name);
    for (const char *c = v; *c; c++) {
        if (*c == '"' || *c == '\\') fputc('\\', f);
        if ((unsigned char)*c >= 0x20) fputc(*c, f);
    }
    fprintf(f, "\"%s\n", last ? "" : ",");
}

static void kit_color(FILE *f, const char *name, const rgba *c) {
    fprintf(f, "\"%s\": \"#%02x%02x%02x\"", name, (int)lround(c->r * 255), (int)lround(c->g * 255), (int)lround(c->b * 255));
}

int rendertest_greeter_kit(const char *dir, int n, const int *ws, const int *hs, const float *scales) {
    static struct locker Ls;
    struct locker *L = &Ls;
    config_defaults(&L->cfg);
    config_load(&L->cfg);
    struct config *c = &L->cfg;
    // the greeter runs before anyone logs in: only procedural scenes, never a picture; the neon HUD look
    if (c->bg != BG_SCENE || !scene_find(c->bg_scene)) {
        c->bg = BG_SCENE;
        snprintf(c->bg_scene, sizeof c->bg_scene, "monolith");
    }
    config_apply_cli(c, "background_quality", "high");
    config_apply_cli(c, "emblem", "none");
    config_apply_cli(c, "notifications", "off");
    config_apply_cli(c, "battery", "off");
    config_apply_cli(c, "media", "off");
    if (c->clock_style != CLK_NEON) config_apply_cli(c, "clock_style", "neon");
    c->send = SEND_FULL;
    c->bailed = false;
    c->wallpaper[0] = 0;
    c->bg_image[0] = 0;
    config_finish(c);
    if (strlen(dir) > PATH_MAX - 128) return 1;
    char tmp[PATH_MAX];
    snprintf(tmp, sizeof tmp, "%s.new", dir);
    char cmd[PATH_MAX * 2 + 32];
    snprintf(cmd, sizeof cmd, "rm -rf -- '%s'", tmp);
    if (strchr(tmp, '\'') || system(cmd) != 0) return 1;
    if (mkdir(tmp, 0755) != 0) {
        fprintf(stderr, "greeter-kit: cannot create %s\n", tmp);
        return 1;
    }
    struct output o = {0};
    if (!preview_setup(L, &o, ws[0], hs[0])) return 1;
    g_kit_plate = true;
    char mp[PATH_MAX + 32];
    snprintf(mp, sizeof mp, "%s/manifest.json", tmp);
    FILE *f = fopen(mp, "w");
    if (!f) return 1;
    fprintf(f, "{\n  \"schema\": 1,\n  \"generator\": \"bouncer greeter-kit\",\n");
    kit_str(f, "scene", c->bg_scene, false);
    kit_str(f, "font_clock", c->font_clock, false);
    kit_str(f, "font_ui", c->font, false);
    kit_str(f, "label_case", c->label_case == CASE_UPPER ? "upper" : "as-written", false);
    fprintf(f, "  \"palette\": {");
    kit_color(f, "fg", &c->pal.fg); fprintf(f, ", ");
    kit_color(f, "muted", &c->pal.muted); fprintf(f, ", ");
    kit_color(f, "accent", &c->pal.accent); fprintf(f, ", ");
    kit_color(f, "accent2", &c->pal.accent2); fprintf(f, ", ");
    kit_color(f, "bad", &c->pal.bad); fprintf(f, ", ");
    kit_color(f, "bg", &c->pal.bg);
    fprintf(f, "},\n  \"sizes\": [\n");
    int made = 0;
    for (int i = 0; i < n; i++) {
        int w = ws[i], h = hs[i];
        float sc = scales[i] > 0 ? scales[i] : 1;
        if (i > 0) make_fbo(w, h);
        o.scale = sc;
        o.pw = w;
        o.ph = h;
        o.lw = (int)lroundf(w / sc);
        o.lh = (int)lroundf(h / sc);
        if (o.spr) o.spr->built_static = false;
        cairo_surface_t *plate = preview_frame(L, &o, "text.prompt", POSE_PASSWORD);
        bool scene_ok = o.scn.def && o.scn.have_frame && !o.scn.failed;
        char tag[48], path[PATH_MAX + 96];
        snprintf(tag, sizeof tag, "%dx%d@%g", w, h, sc);
        snprintf(path, sizeof path, "%s/plate-%s.png", tmp, tag);
        bool ok = scene_ok && cairo_surface_write_to_png(plate, path) == CAIRO_STATUS_SUCCESS &&
                  kit_clock_slots(&o, c, tmp, tag);
        cairo_surface_destroy(plate);
        if (!ok) {
            fprintf(stderr, "greeter-kit: %s not exported (%s)\n", tag, scene_ok ? "write failed" : "the scene did not render");
            continue;
        }
        const struct layout *ly = &o.spr->lay;
        const struct clock_atlas *at = &o.spr->atlas;
        float gx0, gstep, gr;
        ui_gem_geometry(ly, c, &gx0, &gstep, &gr);
        float tab_top = ly->top_ht, tab_bot = ly->ph - ly->bot_ht;
        // where the avatar goes: the monolith ring's center (its camera puts it at 0.47 of the height), else
        // the middle between the two tabs
        float fy = !strcmp(c->bg_scene, "monolith") ? ly->ph * 0.47f : (tab_top + tab_bot) / 2;
        fprintf(f, "%s    {\n      \"size\": [%d, %d], \"scale\": %g, \"unit\": %.3f,\n", made ? ",\n" : "", w, h, sc, ly->u * ly->s);
        fprintf(f, "      \"plate\": \"plate-%s.png\",\n", tag);
        fprintf(f, "      \"clock_slots\": [\"clock-%s-0.png\", \"clock-%s-1.png\", \"clock-%s-2.png\", \"clock-%s-3.png\", \"clock-%s-4.png\"],\n",
                tag, tag, tag, tag, tag);
        kit_rect(f, "clock", ly->clock);
        kit_rect(f, "date", ly->date);
        kit_rect(f, "field", ly->field);
        kit_rect(f, "message", ly->message);
        kit_rect(f, "hint", ly->hint);
        fprintf(f, "      \"top_band\": {\"side\": %.1f, \"tab\": %.1f, \"x0\": %.1f, \"x1\": %.1f},\n", ly->top_hs, ly->top_ht, ly->top_x0, ly->top_x1);
        fprintf(f, "      \"bottom_band\": {\"side\": %.1f, \"tab\": %.1f, \"x0\": %.1f, \"x1\": %.1f},\n", ly->bot_hs, ly->bot_ht, ly->bot_x0, ly->bot_x1);
        fprintf(f, "      \"gems\": {\"x0\": %.1f, \"step\": %.1f, \"radius\": %.1f},\n", gx0, gstep, gr);
        fprintf(f, "      \"focus\": [%.1f, %.1f],\n", ly->pw / 2.f, fy);
        fprintf(f, "      \"glyphs\": {\"size\": %.1f, \"cell_h\": %.1f, \"pad\": %.1f, \"atlas_w\": %d, \"chars\": {", at->size, at->cell_h, at->pad,
                cairo_image_surface_get_width(o.spr->s[SPR_ATLAS].surf));
        for (int g = 0; g < at->n && g < 11; g++)   // 0-9 and ':'
            fprintf(f, "%s\"%c\": [%.5f, %.5f, %.2f, %.1f]", g ? ", " : "", at->ch[g], at->u0[g], at->u1[g], at->adv[g], at->cell_w[g]);
        fprintf(f, "}}\n    }");
        made++;
    }
    fprintf(f, "\n  ]\n}\n");
    fclose(f);
    g_kit_plate = false;
    if (!made) return 1;
    snprintf(cmd, sizeof cmd, "rm -rf -- '%s' && mv -- '%s' '%s'", dir, tmp, dir);
    if (strchr(dir, '\'') || system(cmd) != 0) return 1;
    printf("greeter-kit: %d of %d sizes in %s\n", made, n, dir);
    return made == n ? 0 : 2;
}

// render.c - offscreen frame dumps of a saver (surfaceless EGL, no compositor): PNGs at chosen times,
// composited over a synthetic (or given) desktop exactly like a compositor would, plus GPU ms/frame
// from timer queries.
//   hyprbro-zone render SAVER --out DIR [--size WxH] [--times 0,5,30,..] [--duration T] [--fps N]
//                       [--scale F] [--level full-send|chill] [--deck FILE] [--desktop IMG.png] [--seed N]
// SPDX-License-Identifier: MIT
#include "saver.h"
#include "zone.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "../../../showoff/tools/film_frame.h"

// synthetic desktop: deck-ish gradient wallpaper, a bar, three windows with "text"
static uint8_t *synth_desktop(int W, int H) {
    uint8_t *px = malloc((size_t)W * H * 4);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++) {
            float fx = (float)x / W, fy = (float)y / H;
            float r = 0.10f + 0.30f * fx + 0.10f * sinf(fy * 6 + fx * 3);
            float g = 0.12f + 0.12f * fy;
            float b = 0.32f + 0.30f * (1 - fy);
            if (y < H * 0.032f) r = 0.07f, g = 0.08f, b = 0.11f;
            bool w1 = x > W * 0.06 && x < W * 0.50 && y > H * 0.10 && y < H * 0.86;
            bool w2 = x > W * 0.53 && x < W * 0.95 && y > H * 0.10 && y < H * 0.48;
            bool w3 = x > W * 0.53 && x < W * 0.95 && y > H * 0.52 && y < H * 0.86;
            if (w1 || w2 || w3) {
                r = 0.12f, g = 0.13f, b = 0.17f;
                int lx = w1 ? x - (int)(W * 0.06) : x - (int)(W * 0.53);
                int ly = w2 ? y - (int)(H * 0.10) : w3 ? y - (int)(H * 0.52) : y - (int)(H * 0.10);
                int line = ly / (H / 60 + 1);
                if (ly % (H / 60 + 1) < H / 110 && lx > 20 && lx < 20 + (int)(W * 0.30 * (0.4 + 0.6 * ((line * 37) % 11) / 10.0))) {
                    if (w1) r = 0.55f, g = 0.85f, b = 0.60f;
                    else if (w2) r = 0.85f, g = 0.86f, b = 0.90f;
                    else r = 0.95f, g = 0.70f, b = 0.40f;
                }
                if (ly < H / 40) r = 0.18f, g = 0.19f, b = 0.24f;   // title bar
            }
            uint8_t *d = px + ((size_t)y * W + x) * 4;
            d[0] = (uint8_t)(fminf(r, 1) * 255);
            d[1] = (uint8_t)(fminf(g, 1) * 255);
            d[2] = (uint8_t)(fminf(b, 1) * 255);
            d[3] = 255;
        }
    return px;
}

static void parse_times(const char *s, double *out, int *n, int max) {
    *n = 0;
    char buf[1024];
    snprintf(buf, sizeof buf, "%s", s);
    for (char *sv = NULL, *tok = strtok_r(buf, ",", &sv); tok && *n < max; tok = strtok_r(NULL, ",", &sv)) out[(*n)++] = atof(tok);
}

int zone_render_main(int argc, char **argv) {
    const char *name = argc > 2 ? argv[2] : NULL, *out = NULL, *deckf = NULL, *desk = NULL, *times_s = NULL;
    int W = 1920, H = 1080, fps = 30;
    double T = 60, scale = -1;
    enum bro_level level = BRO_FULL;
    uint32_t seed = 7;
    for (int i = 3; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!v) break;
        if (!strcmp(a, "--out")) out = v;
        else if (!strcmp(a, "--size")) sscanf(v, "%dx%d", &W, &H);
        else if (!strcmp(a, "--times")) times_s = v;
        else if (!strcmp(a, "--duration")) T = atof(v);
        else if (!strcmp(a, "--fps")) fps = atoi(v);
        else if (!strcmp(a, "--scale")) scale = atof(v);
        else if (!strcmp(a, "--level")) level = bro_level_parse(v, BRO_FULL);
        else if (!strcmp(a, "--deck")) deckf = v;
        else if (!strcmp(a, "--desktop")) desk = v;
        else if (!strcmp(a, "--seed")) seed = (uint32_t)atoi(v);
        else {
            fprintf(stderr, "render: unknown option %s\n", a);
            return 64;
        }
        i++;
    }
    const struct saver_ops *ops = saver_find(name);
    if (!ops || !out) {
        fprintf(stderr, "usage: hyprbro-zone render {%s} --out DIR [--size WxH] [--times a,b,..] [--duration T]\n"
                        "       [--fps N] [--scale F] [--level full-send|chill] [--deck FILE] [--desktop PNG] [--seed N]\n",
                saver_list());
        return 64;
    }
    double times[64];
    int nt = 0;
    if (times_s) parse_times(times_s, times, &nt, 64);
    else {
        double def[] = {0.5, 1.5, 3, 8, 20, 35, T - 8, T - 5, T - 3, T - 1.5, T - 0.5, T + 0.1};
        nt = (int)(sizeof def / sizeof *def);
        memcpy(times, def, sizeof def);
    }
    if (strcmp(out, ":film:") && strcmp(out, ":warm:")) mkdir(out, 0755);

    struct bro_app app = {0};
    if (!bro_egl_init(&app, true)) {
        fprintf(stderr, "render: surfaceless EGL failed\n");
        return 1;
    }
    bro_gpu_timer_init();
    if (deckf) setenv("HYPRBRO_DECK", deckf, 1);   // savers that read the deck themselves (nightmarket)
    struct saver_ctx c = {0};
    bro_deck_load(&c.deck, deckf);
    c.level = level;
    c.T = T;
    c.fade_in = ops->needs_capture ? 0 : 2.5;
    c.fps = fps;
    c.scale = scale > 0 ? (float)scale : level == BRO_CHILL ? ops->scale_chill : ops->scale_full;
    c.seed = seed;
    if (!ops->init(&c)) {
        fprintf(stderr, "render: %s init failed\n", ops->name);
        return 1;
    }
    int iw = (int)(W * c.scale + 0.5), ih = (int)(H * c.scale + 0.5);
    struct bro_fbo fbo, full;
    bro_fbo_make(&fbo, iw, ih, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR);
    bro_fbo_make(&full, W, H, GL_RGBA8, GL_RGBA, GL_UNSIGNED_BYTE, GL_LINEAR);
    uint8_t *desktop = NULL;
    int dw = W, dh = H;
    if (desk) {
        uint8_t *img = bro_png_read(desk, &dw, &dh);
        if (img && dw == W && dh == H) desktop = img;
        else {
            fprintf(stderr, "render: desktop image must be %dx%d; using the synthetic one\n", W, H);
            free(img);
        }
    }
    if (!desktop) desktop = synth_desktop(W, H);
    struct saver_view v = {.index = 0, .w = iw, .h = ih, .fb = fbo.fb};
    if (ops->needs_capture) {
        v.cap_tex = bro_tex_rgba(desktop, W, H, false);
        v.cap_w = W;
        v.cap_h = H;
        v.cap_bgra = false;
        v.cap_yflip = false;
    }
    if (ops->view_init && !ops->view_init(&c, &v)) {
        fprintf(stderr, "render: view init failed\n");
        return 1;
    }
    if (!strcmp(out, ":warm:")) {
        ops->draw(&c, &v, 0, 0);
        ops->draw(&c, &v, 1./30, 1./30);
        glFinish();
        if (ops->view_fini) ops->view_fini(&c, &v);
        if (ops->fini) ops->fini(&c);
        bro_egl_fini(&app);
        return 0;
    }
    if (!strcmp(out, ":film:")) {
        struct film_frame film = {0};
        if (iw != W || ih != H || !film_open(&film, W, H)) return 1;
        double t, prior = 0;
        while (film_time(&t)) {
            ops->draw(&c, &v, t, fmin(1./30, t-prior));
            prior = t;
            glBindFramebuffer(GL_FRAMEBUFFER, fbo.fb);
            film_publish(&film, desktop);
        }
        return 0;
    }

    double tmax = 0;
    for (int i = 0; i < nt; i++)
        if (times[i] > tmax) tmax = times[i];
    uint8_t *px = malloc((size_t)W * H * 4), *rgba = malloc((size_t)W * H * 4);
    int frames = (int)ceil(tmax * fps) + 1;
    bool *done = calloc((size_t)nt, 1);
    double prev = 0;
    for (int f = 0; f < frames; f++) {
        double t = (double)f / fps;
        // land exactly on requested times
        for (int i = 0; i < nt; i++)
            if (!done[i] && times[i] <= t + 1e-9 && times[i] > prev - 1e-9) t = times[i];
        bool fin = t >= c.T;   // like the overlay: the hand-off still is drawn once at full resolution
        struct saver_view vf = v;
        if (fin) vf.w = W, vf.h = H, vf.fb = full.fb;
        bro_gpu_timer_begin();
        ops->draw(&c, fin ? &vf : &v, t, t - prev);
        bro_gpu_timer_end();
        if (fin) v.priv = vf.priv;
        if (v.cap_tex && ops->capture_done && ops->capture_done(&c, t)) {
            glDeleteTextures(1, &v.cap_tex);
            v.cap_tex = 0;
        }
        prev = t;
        for (int i = 0; i < nt; i++) {
            if (done[i] || fabs(times[i] - t) > 1e-6) continue;
            done[i] = true;
            if (!fin) {
                glBindFramebuffer(GL_READ_FRAMEBUFFER, fbo.fb);
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, full.fb);
                glBlitFramebuffer(0, 0, iw, ih, 0, 0, W, H, GL_COLOR_BUFFER_BIT, GL_LINEAR);
            }
            glBindFramebuffer(GL_FRAMEBUFFER, full.fb);
            glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, px);
            // composite (premultiplied over) onto the desktop, flip to top-down
            for (int y = 0; y < H; y++)
                for (int x = 0; x < W; x++) {
                    const uint8_t *s = px + ((size_t)(H - 1 - y) * W + x) * 4;
                    const uint8_t *d = desktop + ((size_t)y * W + x) * 4;
                    uint8_t *o = rgba + ((size_t)y * W + x) * 4;
                    float al = s[3] / 255.f;
                    for (int k = 0; k < 3; k++) {
                        float val = s[k] / 255.f + d[k] / 255.f * (1 - al);
                        o[k] = (uint8_t)(fminf(val, 1.f) * 255 + 0.5f);
                    }
                    o[3] = 255;
                }
            char path[1200];
            snprintf(path, sizeof path, "%s/%s-%06.2f.png", out, ops->name, times[i]);
            bro_png_write(path, rgba, W, H, false);
        }
        // the hand-off still is static: nothing else changes after T
    }
    glFinish();
    double gpu = bro_gpu_timer_avg_ms();
    printf("render: %s %dx%d (internal %dx%d, scale %.2f, %s), %d frames to t=%.2f, GPU %s%.3f ms/frame%s\n", ops->name, W, H,
           iw, ih, c.scale, bro_level_name(level), frames, tmax, gpu < 0 ? "n/a " : "", gpu < 0 ? 0 : gpu,
           bro_gpu_timer_ok() ? " (GL_EXT_disjoint_timer_query)" : "");
    if (ops->view_fini) ops->view_fini(&c, &v);
    ops->fini(&c);
    free(px);
    free(rgba);
    free(desktop);
    free(done);
    bro_fbo_free(&fbo);
    bro_fbo_free(&full);
    bro_egl_fini(&app);
    return 0;
}

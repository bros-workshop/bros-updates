// saver.h - the screensaver plug-in interface shared by every saver and the runtimes (overlay, preview,
// offscreen render).
// SPDX-License-Identifier: MIT
#pragma once
#include "bro.h"

struct saver_ctx {
    struct bro_deck deck;
    enum bro_level level;
    double T;            // hand-off time: at t >= T the saver shows its final still (the lock moment)
    double fade_in;      // seconds of fade from the desktop into the saver (non-capture savers)
    int fps;
    float scale;         // render scale (internal resolution, upscaled by the compositor)
    uint32_t seed;
    void *priv;
};

struct saver_view {
    int index;           // output index (per-output variation)
    int w, h;            // render target size in pixels
    GLuint fb;           // framebuffer the runtime wants the frame in (0 = window surface)
    GLuint cap_tex;      // desktop capture (capture savers), 0 if none
    bool cap_bgra, cap_yflip;
    int cap_w, cap_h;
    void *priv;
};

struct saver_ops {
    const char *name;
    const char *title;           // human name
    bool needs_capture;
    bool opt_in;                 // looks like breakage: never a default, never picked by "random"
    bool static_frame;           // draw once, then never again (Lift's blank baseline)
    float scale_full, scale_chill;
    bool (*init)(struct saver_ctx *c);
    bool (*view_init)(struct saver_ctx *c, struct saver_view *v);
    // draw the frame for time t (seconds since start; dt = time since the previous frame of this view)
    // into v->fb (premultiplied RGBA; alpha < 1 lets the desktop through during the fade-in)
    void (*draw)(struct saver_ctx *c, struct saver_view *v, double t, double dt);
    // true once the desktop capture is no longer needed (it is deleted then)
    bool (*capture_done)(struct saver_ctx *c, double t);
    void (*view_fini)(struct saver_ctx *c, struct saver_view *v);
    void (*fini)(struct saver_ctx *c);
};

extern const struct saver_ops saver_starfield, saver_plasma, saver_glitch, saver_burnout, saver_nightmarket, saver_blank;
const struct saver_ops *saver_find(const char *name);   // NULL if unknown
const char *saver_list(void);                           // "starfield plasma burnout nightmarket glitch"

// shared helpers (saver_common.c)
void saver_bind_target(struct saver_view *v);
GLuint saver_empty_vao(void);
float saver_fade(const struct saver_ctx *c, double t);   // 0..1 fade-in
double saver_hash(uint32_t *state);                       // xorshift PRNG in [0,1)

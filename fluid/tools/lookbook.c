// lookbook: render the real cursor-fluid simulation headless (EGL surfaceless: no compositor, no Wayland
// socket, no window, the pointer never moves) along a scripted cursor stroke, with whatever look the config
// chain resolves to ($XDG_CONFIG_HOME/cursor-fluid/config, then config.look, then config.level, exactly
// like the daemon). Used for Welcome's preview stills, the contact sheet and the look-cost table.
//
//   lookbook OUTDIR [--size WxH] [--frames N] [--every K] [--from F] [--path swoosh|loop] [--cost] [--seed N]
//            [--switch-at F LOOKFILE|none]
//   lookbook preview brush|swirl|linger|brightness VALUE --output PNG
//   lookbook --dump-config      print the resolved settings (config -> config.look -> config.level) and exit
//
// Writes OUTDIR/f%04d.rgba (premultiplied RGBA8, top-down, the size given) for frames F, F+K, ... < N, and
// prints one summary line (key=value) to stdout: when the stroke ended, when the last visible dye faded
// (the daemon removes its surface then), and with --cost the GPU time of one simulation step and of the
// display pass right after the stroke, where the dye is densest (wall clock, GPU-bound, after glFinish).
// --switch-at F FILE: at frame F, FILE replaces config.look ("none" removes it) and the daemon's own reload_config()
// runs, exactly what SIGHUP does in the daemon (bro plasma set): the look changes mid-flow, nothing restarts.
//
// Built by `make lookbook` from the same cursor-fluid.c the daemon is built from (this file includes it), so
// what it shows is what the plasma draws.
#ifndef LB_COLOR_EVERY
#define LB_COLOR_EVERY cfg.color_every  // -DLB_COLOR_EVERY_LITERAL -DLB_COLOR_EVERY=0.1: against a pre-looks cursor-fluid.c
#endif
#define main cursor_fluid_main
#include "../cursor-fluid.c"
#undef main
#include <png.h>

static bool lb_init_egl(void) {
    PFNEGLGETPLATFORMDISPLAYEXTPROC gpd = (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!gpd) return false;
    egl_display = gpd(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL);
    if (egl_display == EGL_NO_DISPLAY || !eglInitialize(egl_display, NULL, NULL)) return false;
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint attrs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_NONE};  // the default (window) has no surfaceless config
    EGLint n = 0;
    if (!eglChooseConfig(egl_display, attrs, &egl_config, 1, &n) || n < 1) return false;
    const EGLint ctx_attrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 0, EGL_NONE};
    egl_context = eglCreateContext(egl_display, egl_config, EGL_NO_CONTEXT, ctx_attrs);
    if (egl_context == EGL_NO_CONTEXT) return false;
    return eglMakeCurrent(egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, egl_context);
}

// The cursor at frame f (60 Hz) in canvas pixels; false once the stroke is over.
//  swoosh: one confident S-shaped sweep across the screen and a curl back (about 1.6 s), like a hand
//          flicking the mouse over an empty desktop; this is what the preview stills show.
//  loop:   the self-test's Lissajous loop for 75 frames.
static int lb_stroke_frames = 96;
static bool lb_cursor(const char *path, int f, int W, int H, double *x, double *y) {
    if (!strcmp(path, "loop")) {
        if (f >= 75) return false;
        double a = f * 0.09;
        *x = W / 2.0 + W * 300.0 / 1280 * cos(a);
        *y = H / 2.0 + H * 200.0 / 720 * sin(a * 1.3);
        return true;
    }
    if (f >= lb_stroke_frames) return false;
    double u = (double)f / (lb_stroke_frames - 1);       // 0..1 along the stroke
    double e = u < 0.5 ? 2 * u * u : 1 - pow(-2 * u + 2, 2) / 2;  // ease in-out: fast in the middle
    double t = e * 1.25 * M_PI;
    // left-low to right-high S-curve that hooks back at the end
    *x = W * (0.14 + 0.62 * e + 0.10 * sin(t * 1.6));
    *y = H * (0.66 - 0.30 * e + 0.17 * sin(t * 2.0));
    return true;
}

// Same units and limits as plasma.py KNOBS. Apply only to this renderer's config copy.
static bool lb_candidate(const char *key, const char *word) {
    char *end;
    double v = strtod(word, &end);
    if (end == word || *end || !isfinite(v)) return false;
    if (!strcmp(key, "brush") && v >= 0.1 && v <= 3) cfg.splat_radius = v;
    else if (!strcmp(key, "swirl") && v >= 0 && v <= 120) cfg.curl = v;
    else if (!strcmp(key, "linger") && v >= 1.5 && v <= 15) cfg.density_dissipation = pow(1.0 / 255, 1.0 / (60 * v));
    else if (!strcmp(key, "brightness") && v >= 30 && v <= 300) cfg.color_intensity = 0.15 * v / 100;
    else return false;
    return true;
}

// The shader produces premultiplied RGBA. Composite on charcoal for a legible
// specimen and let libpng invert GL's bottom-up rows with a negative stride.
static bool lb_png(const char *path, unsigned char *px, int w, int h) {
    for (int i = 0; i < w * h; i++) {
        unsigned char *p = px + 4 * i;
        int bg = (255 - p[3]) * 18 / 255;
        for (int c = 0; c < 3; c++) p[c] += bg;
        p[3] = 255;
    }
    png_image image = {.version = PNG_IMAGE_VERSION, .width = w, .height = h, .format = PNG_FORMAT_RGBA};
    image.flags = PNG_IMAGE_FLAG_FAST;
    if (png_image_write_to_file(&image, path, 0, px, -4 * w, NULL)) return true;
    fprintf(stderr, "fluid preview: %s\n", image.message);
    return false;
}

int main(int argc, char **argv) {
#ifndef LB_COLOR_EVERY_LITERAL
    if (argc == 2 && !strcmp(argv[1], "--dump-config")) {
        load_config();
        printf("splat_radius=%g curl=%g splat_force=%g velocity_dissipation=%g density_dissipation=%g color_intensity=%g "
               "opacity=%g shading=%d fps=%d fade_fps=%d covered_fps=%d idle_seconds=%g sim_resolution=%d dye_resolution=%d "
               "palette=%s color_every=%g color_walk=%g tone_hue=%d contrast=%g core=%g body=%g sheen=%g deep=%g styled=%d "
               "vis_opacity=%g\n",
               cfg.splat_radius, cfg.curl, cfg.splat_force, cfg.velocity_dissipation, cfg.density_dissipation, cfg.color_intensity,
               cfg.opacity, cfg.shading, cfg.fps, cfg.fade_fps, cfg.covered_fps, cfg.idle_seconds, cfg.sim_resolution,
               cfg.dye_resolution, cfg.palette[0] ? cfg.palette : "rainbow", cfg.color_every, cfg.color_walk, cfg.tone_hue,
               cfg.contrast, cfg.core, cfg.body, cfg.sheen, cfg.deep, look_styled(), vis_opacity());
        return 0;
    }
#endif
    if (argc < 2) {
        fprintf(stderr, "usage: lookbook OUTDIR [--size WxH] [--frames N] [--every K] [--from F] [--path swoosh|loop] [--cost] [--seed N]\n");
        return 2;
    }
    const char *outdir = argv[1], *path = "swoosh";
    int W = 1280, H = 720, frames = 240, every = 2, from = 0;
    bool cost = false, studio = !strcmp(argv[1], "preview");
    if (studio && (argc != 6 || strcmp(argv[4], "--output"))) {
        fprintf(stderr, "usage: bro fluid preview brush|swirl|linger|brightness VALUE --output PNG\n");
        return 2;
    }
    unsigned seed = 12345;
    int switch_at = -1;
    const char *switch_file = NULL;
    for (int i = 2; !studio && i < argc; i++) {
        if (!strcmp(argv[i], "--size") && i + 1 < argc) sscanf(argv[++i], "%dx%d", &W, &H);
        else if (!strcmp(argv[i], "--frames") && i + 1 < argc) frames = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--every") && i + 1 < argc) every = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--from") && i + 1 < argc) from = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--path") && i + 1 < argc) path = argv[++i];
        else if (!strcmp(argv[i], "--cost")) cost = true;
        else if (!strcmp(argv[i], "--seed") && i + 1 < argc) seed = (unsigned)strtoul(argv[++i], NULL, 10);
        else if (!strcmp(argv[i], "--switch-at") && i + 2 < argc) { switch_at = atoi(argv[++i]); switch_file = argv[++i]; }
        else { fprintf(stderr, "lookbook: unknown argument %s\n", argv[i]); return 2; }
    }
    if (every < 1) every = 1;
#ifndef LB_COLOR_EVERY_LITERAL
    cfg_boot = cfg;  // as the daemon's main() does: the base of every reload
#endif
    load_config();
    if (studio) {
        // Fixed small specimen, with a short fade after the sweep to expose linger.
        if (!lb_candidate(argv[2], argv[3])) {
            fprintf(stderr, "fluid preview: invalid candidate %s %s\n", argv[2], argv[3]);
            return 2;
        }
        seed = 99;
        W = 384;
        H = 216;
        lb_stroke_frames = 40;
        frames = lb_stroke_frames + 4;
        from = frames - 1;
        cfg.sim_resolution = 64;
        cfg.dye_resolution = 128;
        cfg.pressure_iterations = 6;
    }
    if (!lb_init_egl()) {
        fprintf(stderr, "lookbook: no surfaceless EGL (EGL_MESA_platform_surfaceless)\n");
        return 1;
    }
    srand(seed);  // the same colors every run, so looks and builds can be compared
    init_gl();
    GLuint tex, dtex = 0;
    GLuint fb = make_rgba8_target(W, H, &tex);
    int bw, bh;
    display_size(W, H, false, cfg.dye_resolution, &bw, &bh);
    GLuint dfb = (bw == W && bh == H) ? fb : make_rgba8_target(bw, bh, &dtex);
    struct sim s = {0};
    sim_init(&s, W, H);
    struct readback rb = {0};
    if (!studio) readback_init(&rb, &s);
    unsigned char *px = malloc((size_t)W * H * 4);
    float color[3];
    double lx = 0, ly = 0, last_color = -1e9;
    bool has_last = false;
    int stroke_end = -1, faded = -1;
    for (int f = 0; f < frames; f++) {
        double t = f / 60.0, x, y;
#ifndef LB_COLOR_EVERY_LITERAL
        if (f == switch_at && switch_file) {  // what `bro plasma set` + SIGHUP do to a running plasma
            char look[600];
            const char *xdg = getenv("XDG_CONFIG_HOME");
            snprintf(look, sizeof look, "%s/cursor-fluid/config.look", xdg && *xdg ? xdg : ".");
            if (!strcmp(switch_file, "none")) unlink(look);
            else {
                FILE *in = fopen(switch_file, "rb"), *out = fopen(look, "wb");
                if (!in || !out) { perror(switch_file); return 1; }
                char buf[4096];
                size_t n;
                while ((n = fread(buf, 1, sizeof buf, in)) > 0) fwrite(buf, 1, n, out);
                fclose(in);
                fclose(out);
            }
            int sim0 = cfg.sim_resolution, dye0 = cfg.dye_resolution;
            reload_config();
            fprintf(stderr, "lookbook: reloaded at frame %d (grids kept: sim %d dye %d)\n", f, cfg.sim_resolution == sim0 ? sim0 : -1,
                    cfg.dye_resolution == dye0 ? dye0 : -1);
        }
#else
        (void)switch_at;
#endif
        if (lb_cursor(path, f, W, H, &x, &y)) {
            if (t - last_color > LB_COLOR_EVERY - 1e-9) { generate_color(color); last_color = t; }  // daemon: every 100 ms
            if (has_last) {
                float dx = (float)((x - lx) * cfg.splat_force), dy = (float)((y - ly) * cfg.splat_force);
                if (dx != 0 || dy != 0) sim_splat(&s, W, H, (float)x, (float)y, dx, dy, color);
            }
            lx = x; ly = y; has_last = true;
        } else if (stroke_end < 0) stroke_end = f;
        int steps = studio && f >= lb_stroke_frames ? 3 : 1;
        sim_step(&s, 0.016f, steps);
        if (!studio) {
            glFinish();  // pace like the daemon (one frame per step), so the async readback answers on time
            readback_poll(&rb, f);
            readback_request(&rb, &s, (float)W, f, f);
        }
        if (stroke_end >= 0 && faded < 0 && f - stroke_end > 30 && rb.invisible >= 3) faded = f;
        if (f >= from && (f - from) % every == 0) {
            display_fb = dfb;
            sim_display(&s, bw, bh, (float)W, (float)H);
            if (dfb != fb) {
                glBindFramebuffer(GL_READ_FRAMEBUFFER, dfb);
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fb);
                glBlitFramebuffer(0, 0, bw, bh, 0, 0, W, H, GL_COLOR_BUFFER_BIT, GL_LINEAR);
            }
            glBindFramebuffer(GL_FRAMEBUFFER, fb);
            glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, px);
            if (studio) {
                bool ok = lb_png(argv[5], px, W, H);
                free(px);
                return ok ? 0 : 1;
            }
            char name[1024];
            snprintf(name, sizeof name, "%s/f%04d.rgba", outdir, f);
            FILE *fo = fopen(name, "wb");
            if (!fo) { perror(name); return 1; }
            for (int r = H - 1; r >= 0; r--) fwrite(px + (size_t)r * W * 4, 1, (size_t)W * 4, fo);
            fclose(fo);
        }
    }
    // --cost: measured here, right after the stroke (the densest dye), on copies of the state, so the tail below
    // still starts from the same simulation
    double step_ms = -1, display_ms = -1;
    if (cost) {
        const int n = 200;
        struct sim c = {0};
        sim_init(&c, W, H);
        glFinish();
        double t1 = now_s();
        for (int i = 0; i < n; i++) sim_step(&c, 0.016f, 1);  // a step costs the same whatever the dye holds
        glFinish();
        step_ms = (now_s() - t1) * 1000.0 / n;
        display_fb = dfb;
        glFinish();
        t1 = now_s();
        for (int i = 0; i < n; i++) sim_display(&s, bw, bh, (float)W, (float)H);
        glFinish();
        display_ms = (now_s() - t1) * 1000.0 / n;
    }
    // keep stepping (no output) until the last visible dye is gone: how long the daemon keeps drawing
    for (int f = frames; faded < 0 && f < frames + 60 * 30; f++) {
        if (stroke_end < 0) stroke_end = f;
        sim_step(&s, 0.016f, 1);
        glFinish();
        readback_poll(&rb, f);
        readback_request(&rb, &s, (float)W, f, f);
        if (f - stroke_end > 30 && rb.invisible >= 3) faded = f;
    }
    printf("size=%dx%d display=%dx%d stroke_end_s=%.2f faded_s=%.2f tail_s=%.2f", W, H, bw, bh, stroke_end / 60.0,
           faded / 60.0, (faded - stroke_end) / 60.0);
    if (cost) printf(" step_ms=%.4f display_ms=%.4f", step_ms, display_ms);
    printf("\n");
    free(px);
    return 0;
}

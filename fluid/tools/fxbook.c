// fxbook: render a mouse effect headless (EGL surfaceless: no compositor, no Wayland, the pointer never moves)
// along a scripted pointer path, through the same slot code the daemon runs (effects/slot.c: fx_step). For Studio
// previews, contact sheets, clips and GPU timings. See fluid/EFFECTS.md.
//
//   fxbook EFFECT OUTDIR [--size WxH] [--scale S] [--path NAME|FILE] [--frames N] [--every K] [--from F]
//          [--fps F] [--chill] [--covered] [--front] [--pass] [--window X,Y,W,H] [--click SECONDS]... [--set KEY=VALUE]... [--bg IMAGE.png] [--rgba] [--missed] [--cost [--repeat N]] [--seed N]
//   fxbook EFFECT preview KEY VALUE --output PNG     Studio's one-shot preview (small, fixed path)
//   fxbook --params                                  every effect's parameters (name type default lo hi choices)
//
// --window X,Y,W,H (logical px): one visible window, so fx_input.over_window is true while the pointer is in it.
// It is only told to the effect; nothing is drawn for it.
//
// --missed: count the pixels an effect changed outside the rectangles it reported (missed_px in the summary, 0 is right).
// The compositor only takes the reported ones, so a missed pixel is a piece of the effect left standing on the screen.
//
// --pass: write what the SCREEN would show instead of the effect's layer alone: --bg (or black), the frame, the
// cursor (when CF_CURSOR_SHAPE names a record), then draw_distort() and draw_glitch() applied by the same shader
// Outline's plugin runs (outline/pass/pass_glsl.h, fx.h "The pass"), then draw_front() on top. No windows: the
// "under the windows" share and the "everything" share both bend the same picture.
//
// --size is the LOGICAL size (default 1280x720) and --scale the monitor scale (default 1.5): the buffer is
// size x scale, exactly like the daemon draws on a 1280x720@1.5 monitor. The config chain (config, config.look,
// config.effect, config.level under $XDG_CONFIG_HOME/cursor-fluid) is read first, then EFFECT and every --set.
// --fps F runs the daemon's pacing at F frames/s while the pointer moves (frames are still numbered at 60 Hz:
// frame f is t = f/60). Frames the effect reports unchanged are not redrawn (the previous image is written again).
// Output: OUTDIR/f%04d.png (composited over --bg, a PNG of the buffer size; else premultiplied RGBA as PNG) or
// .rgba with --rgba. Summary line on stdout: drawn/unchanged frames, when it settled, and with --cost the GPU time
// per drawn frame (timer queries when the driver has them, else glFinish wall clock). With GPU queries,
// --repeat N warms up the GPU, then queues N timed redraws of each frame and keeps the fastest draw.
//
// Paths (logical fractions of the size; t in seconds):
//   sweep   a fast flick left to right across the middle in 0.45 s, then still
//   curve   a slow arc over 2.4 s, then still
//   still   the pointer arrives with one short move, then rests (the still-cursor tail)
//   swoosh  lookbook's S-curve with a hook (1.6 s), then still: Studio tiles
//   stroke  a quick diagonal down-right turning straight down (0.6 s), then still
//   showcase a flick right, a flick back lower, then rest (Studio tiles and loops)
//   loop    a slow figure-eight for the whole run: timing worst case
//   FILE    lines "t x y" (seconds, logical px), linear between them
#define main cursor_fluid_main
#include "../cursor-fluid.c"
#undef main
#include <png.h>

static bool fb_init_egl(void) {
    PFNEGLGETPLATFORMDISPLAYEXTPROC gpd = (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!gpd) return false;
    egl_display = gpd(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL);
    if (egl_display == EGL_NO_DISPLAY || !eglInitialize(egl_display, NULL, NULL)) return false;
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint attrs[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_NONE};
    EGLint n = 0;
    if (!eglChooseConfig(egl_display, attrs, &egl_config, 1, &n) || n < 1) return false;
    const EGLint ctx_attrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 0, EGL_NONE};
    egl_context = eglCreateContext(egl_display, egl_config, EGL_NO_CONTEXT, ctx_attrs);
    if (egl_context == EGL_NO_CONTEXT) return false;
    return eglMakeCurrent(egl_display, EGL_NO_SURFACE, EGL_NO_SURFACE, egl_context);
}

enum { FB_QUERY_BATCH = 32, FB_WARM_DRAWS = 16 };

// Pixels that differ from the frame before and lie in none of the reported rectangles. `seen` is a scratch map, one byte a pixel.
static long fb_missed(const struct output *o, const struct fx_result *r, const unsigned char *now, unsigned char *before, unsigned char *seen) {
    long missed = 0;
    if (!r->full) {
        memset(seen, 0, (size_t)o->bw * o->bh);
        for (int i = 0; i < r->nrects; i++) {
            const int *q = r->rects + 4 * i;
            const int x0 = q[0] > 0 ? q[0] : 0, x1 = q[0] + q[2] < o->bw ? q[0] + q[2] : o->bw;
            for (int y = q[1] > 0 ? q[1] : 0; y < q[1] + q[3] && y < o->bh; y++)
                if (x1 > x0) memset(seen + (size_t)(o->bh - 1 - y) * o->bw + x0, 1, (size_t)(x1 - x0));
        }
        for (size_t i = 0; i < (size_t)o->bw * o->bh; i++) missed += !seen[i] && memcmp(now + 4 * i, before + 4 * i, 4);
    }
    memcpy(before, now, (size_t)o->bw * o->bh * 4);
    return missed;
}

static void fb_redraw(const struct output *o, const struct fx_input *in) {
    glClear(GL_COLOR_BUFFER_BIT);
    fx_cur->draw(o->fx_state, in);
}

static void fb_warm_gpu(const struct output *o, const struct fx_input *in) {
    const double until = now_s() + 0.4;
    do {
        for (int i = 0; i < 3 * FB_WARM_DRAWS; i++) fb_redraw(o, in);
        glFinish();
    } while (now_s() < until);
}

static double fb_repeat_cost(const struct output *o, const struct fx_input *in, int repeat, const GLuint *q,
                             PFNGLQUERYCOUNTEREXTPROC qc, PFNGLGETQUERYOBJECTUI64VEXTPROC qget) {
    double best = INFINITY;
    if (qc) {
        // Readback and CPU work between frames can let the GPU drop its clocks. Queue a fresh
        // workload ahead of the timed draws and read their timestamps only after submission.
        for (int done = 0; done < repeat;) {
            const int n = repeat - done < FB_QUERY_BATCH ? repeat - done : FB_QUERY_BATCH;
            for (int i = 0; i < FB_WARM_DRAWS; i++) fb_redraw(o, in);
            qc(q[0], GL_TIMESTAMP_EXT);
            for (int i = 0; i < n; i++) {
                fb_redraw(o, in);
                qc(q[i + 1], GL_TIMESTAMP_EXT);
            }
            glFlush();
            GLuint64 start = 0;
            qget(q[0], GL_QUERY_RESULT_EXT, &start);
            for (int i = 1; i <= n; i++) {
                GLuint64 end = 0;
                qget(q[i], GL_QUERY_RESULT_EXT, &end);
                if (end > start) best = fmin(best, (end - start) / 1e6);
                start = end;
            }
            done += n;
        }
        if (isfinite(best)) return best;
    }
    for (int i = 0; i < repeat; i++) {
        glFinish();
        double start = now_s();
        fb_redraw(o, in);
        glFinish();
        best = fmin(best, (now_s() - start) * 1000.0);
    }
    return best;
}

static double fb_ease(double u) { return u < 0.5 ? 2 * u * u : 1 - pow(-2 * u + 2, 2) / 2; }

static struct { double t, x, y; } *fb_pts;
static int fb_npts;

// Pointer at time t in logical px; false = not on the output yet.
static bool fb_pointer(const char *path, double t, int W, int H, double *x, double *y) {
    if (fb_npts > 0) {
        if (t < fb_pts[0].t) return false;
        int i = 0;
        while (i + 1 < fb_npts && fb_pts[i + 1].t <= t) i++;
        if (i + 1 >= fb_npts) { *x = fb_pts[i].x; *y = fb_pts[i].y; return true; }
        double u = (t - fb_pts[i].t) / (fb_pts[i + 1].t - fb_pts[i].t);
        *x = fb_pts[i].x + (fb_pts[i + 1].x - fb_pts[i].x) * u;
        *y = fb_pts[i].y + (fb_pts[i + 1].y - fb_pts[i].y) * u;
        return true;
    }
    double u;
    if (!strcmp(path, "sweep")) {
        u = fb_ease(fmin(1.0, fmax(0.0, (t - 0.1) / 0.45)));
        *x = W * (0.10 + 0.80 * u);
        *y = H * (0.42 + 0.06 * sin(u * M_PI));
    } else if (!strcmp(path, "curve")) {
        u = fb_ease(fmin(1.0, fmax(0.0, (t - 0.1) / 2.4)));
        double a = M_PI * (1.05 + 0.9 * u);
        *x = W * (0.5 + 0.30 * cos(a));
        *y = H * (0.62 + 0.36 * sin(a));
    } else if (!strcmp(path, "still")) {
        u = fb_ease(fmin(1.0, fmax(0.0, (t - 0.05) / 0.15)));
        *x = W * (0.47 + 0.03 * u);
        *y = H * (0.30 - 0.02 * u);
    } else if (!strcmp(path, "stroke")) {  // a quick diagonal down-right, then straight down
        u = fb_ease(fmin(1.0, fmax(0.0, (t - 0.1) / 0.6)));
        *x = W * (0.35 + 0.18 * fmin(1.0, u * 1.6));
        *y = H * (0.12 + 0.62 * u);
    } else if (!strcmp(path, "showcase")) {  // Studio tiles: a flick right, a flick back lower, then the resting tail
        if (t < 0.9) {
            u = fb_ease(fmin(1.0, fmax(0.0, (t - 0.1) / 0.4)));
            *x = W * (0.12 + 0.70 * u);
            *y = H * (0.22 + 0.05 * sin(u * M_PI));
        } else {
            u = fb_ease(fmin(1.0, fmax(0.0, (t - 0.9) / 0.45)));
            *x = W * (0.82 - 0.40 * u);
            *y = H * (0.22 + 0.16 * u);
        }
    } else if (!strcmp(path, "loop")) {
        *x = W * (0.5 + 0.32 * sin(t * 1.1));
        *y = H * (0.5 + 0.22 * sin(t * 2.2));
    } else {  // swoosh (lookbook's stroke, 1.6 s)
        u = fb_ease(fmin(1.0, t / 1.6));
        double a = u * 1.25 * M_PI;
        *x = W * (0.14 + 0.62 * u + 0.10 * sin(a * 1.6));
        *y = H * (0.66 - 0.30 * u + 0.17 * sin(a * 2.0));
    }
    return true;
}

static bool fb_load_path(const char *file) {
    FILE *f = fopen(file, "r");
    if (!f) return false;
    double t, x, y;
    int cap = 0;
    while (fscanf(f, "%lf %lf %lf", &t, &x, &y) == 3) {
        if (fb_npts == cap) fb_pts = realloc(fb_pts, sizeof *fb_pts * (cap = cap ? cap * 2 : 64));
        fb_pts[fb_npts].t = t;
        fb_pts[fb_npts].x = x;
        fb_pts[fb_npts].y = y;
        fb_npts++;
    }
    fclose(f);
    return fb_npts > 0;
}

#if __has_include("../../outline/pass/pass_glsl.h")
#include "../../outline/pass/pass_glsl.h"
#define FB_HAVE_PASS 1
#endif

static unsigned char *fb_bg;  // composited background (RGBA8, buffer size), optional
static bool fb_load_bg(const char *file, int w, int h) {
    png_image im = {.version = PNG_IMAGE_VERSION};
    if (!png_image_begin_read_from_file(&im, file)) return false;
    im.format = PNG_FORMAT_RGBA;
    if ((int)im.width != w || (int)im.height != h) {
        fprintf(stderr, "fxbook: --bg must be %dx%d (got %ux%u)\n", w, h, im.width, im.height);
        png_image_free(&im);
        return false;
    }
    fb_bg = malloc((size_t)w * h * 4);
    return png_image_finish_read(&im, NULL, fb_bg, 0, NULL) != 0;
}

// px: GL rows (bottom-up), premultiplied. Writes top-down.
static bool fb_write(const char *path, const unsigned char *px, int w, int h, bool raw) {
    unsigned char *out = malloc((size_t)w * h * 4);
    for (int r = 0; r < h; r++) {
        const unsigned char *s = px + (size_t)(h - 1 - r) * w * 4;
        unsigned char *d = out + (size_t)r * w * 4;
        const unsigned char *b = fb_bg ? fb_bg + (size_t)r * w * 4 : NULL;
        for (int x = 0; x < w; x++, s += 4, d += 4) {
            if (raw) { memcpy(d, s, 4); continue; }
            if (b) {
                for (int c = 0; c < 3; c++) d[c] = (unsigned char)fmin(255, s[c] + b[4 * x + c] * (255 - s[3]) / 255);
                d[3] = 255;
            } else {  // straight alpha for viewers
                for (int c = 0; c < 3; c++) d[c] = s[3] ? (unsigned char)fmin(255, s[c] * 255 / s[3]) : 0;
                d[3] = s[3];
            }
        }
    }
    bool ok;
    if (raw) {
        FILE *f = fopen(path, "wb");
        ok = f && fwrite(out, 1, (size_t)w * h * 4, f) == (size_t)w * h * 4;
        if (f) fclose(f);
    } else {
        png_image im = {.version = PNG_IMAGE_VERSION, .width = (unsigned)w, .height = (unsigned)h,
                        .format = fb_bg ? PNG_FORMAT_RGB : PNG_FORMAT_RGBA};
        im.flags = PNG_IMAGE_FLAG_FAST;
        if (fb_bg) {  // pack RGB
            for (int i = 0; i < w * h; i++) memmove(out + 3 * i, out + 4 * i, 3);
        }
        ok = png_image_write_to_file(&im, path, 0, out, 0, NULL);
        if (!ok) fprintf(stderr, "fxbook: %s: %s\n", path, im.message);
    }
    free(out);
    return ok;
}

#ifdef FB_HAVE_PASS
// ------------------------------------------------------------------------------------------------------- --pass
// GL rows are bottom-up here and the effect's buffer is stacked bottom-up too (frame, front, distort, glitch), so
// the shader gets uMapFlip = 1 and "monitor y down" is "window y up" (uAy = 0, -1).
struct fb_pass {
    int n;                      // strips
    GLuint tall_fb, tall_tex;   // the effect's buffer as the plugin sees it
    GLuint fb[2], tex[2];       // the picture, ping-pong
    GLuint prev_fb, prev_tex;   // the pass's last output
    bool prev_ok;
    GLuint prog, copy, bg_tex, cur_tex;
    unsigned cur_serial;
    struct fx_front front;
};
static struct fb_pass fbp;

static const char *fb_quad_vs = "#version 300 es\nlayout(location=0) in vec2 a;\nuniform vec4 uRect;\nout vec2 vMap;\nout vec2 vUv;\n"
                                "void main(){ vec2 p = a * 0.5 + 0.5; gl_Position = vec4(uRect.xy + p * uRect.zw, 0.0, 1.0);\n"
                                "  vUv = p; vec2 q = (uRect.xy + p * uRect.zw) * 0.5 + 0.5; vMap = vec2(q.x, 1.0 - q.y); }\n";
// uUv = offset.xy + scale.xy over the quad (v up); premultiplied source
static const char *fb_copy_fs = "#version 300 es\nprecision highp float;\nuniform sampler2D t;\nuniform vec4 uUv;\nin vec2 vUv;\nout vec4 o;\n"
                                "void main(){ o = texture(t, uUv.xy + vUv * uUv.zw); }\n";

static void fb_pass_init(const struct output *o, const struct fx_effect *E) {
    fbp.n = E->draw_glitch ? 4 : E->draw_distort ? 3 : E->draw_front ? 2 : 1;
    fbp.tall_fb = make_rgba8_target(o->bw, fbp.n * o->bh, &fbp.tall_tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    for (int i = 0; i < 2; i++) {
        fbp.fb[i] = make_rgba8_target(o->bw, o->bh, &fbp.tex[i]);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    }
    fbp.prev_fb = make_rgba8_target(o->bw, o->bh, &fbp.prev_tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    fbp.prog = fx_program(fb_quad_vs, fbp.n >= 4
        ? "#version 300 es\n#define OUTLINE_PASS_MAP_FLIP 1\n#define OUTLINE_PASS_GLITCH 1\n" OUTLINE_PASS_FS("sampler2D")
        : "#version 300 es\n#define OUTLINE_PASS_MAP_FLIP 1\n" OUTLINE_PASS_FS("sampler2D"));
    fbp.copy = fx_program(fb_quad_vs, fb_copy_fs);
    if (fb_bg) {  // row 0 = the top: sampled with v flipped
        glGenTextures(1, &fbp.bg_tex);
        glBindTexture(GL_TEXTURE_2D, fbp.bg_tex);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, o->bw, o->bh, 0, GL_RGBA, GL_UNSIGNED_BYTE, fb_bg);
        free(fb_bg);
        fb_bg = NULL;  // already in the picture: fb_write must not put it under again
    }
    fbp.front.on = fbp.n;
    fx_strip_fbo = fbp.tall_fb;
}

// Draw texture `tex` (the part uv) into the rectangle rect (clip space x, y, w, h) of the bound framebuffer.
static void fb_pass_copy(GLuint tex, const float rect[4], const float uv[4], bool blend) {
    glUseProgram(fbp.copy);
    if (blend) { glEnable(GL_BLEND); glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA); }
    else glDisable(GL_BLEND);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, tex);
    glUniform1i(glGetUniformLocation(fbp.copy, "t"), 0);
    glUniform4fv(glGetUniformLocation(fbp.copy, "uRect"), 1, rect);
    glUniform4fv(glGetUniformLocation(fbp.copy, "uUv"), 1, uv);
    glBindVertexArray(quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glDisable(GL_BLEND);
}

// One stage of the pass: `from` -> the bound framebuffer, inside the reach box around the pointer.
static void fb_pass_stage(const struct output *o, GLuint from, bool top, float px, float py, const struct fx_cursor *cur, const float cur_box[4]) {
    const struct fx_pass *P = &fx_pass_now;
    float sc = (float)o->bw / (float)o->width;
    float reach = fminf(P->reach, FX_REACH_MAX) * sc;
    glEnable(GL_SCISSOR_TEST);
    glScissor((int)floorf(px - reach), (int)floorf((float)o->bh - py - reach), (int)ceilf(2 * reach), (int)ceilf(2 * reach));
    glDisable(GL_BLEND);
    glUseProgram(fbp.prog);
    GLuint p = fbp.prog;
    bool stale = top && P->stale && fbp.prev_ok;
    glActiveTexture(GL_TEXTURE0); glBindTexture(GL_TEXTURE_2D, from);
    glActiveTexture(GL_TEXTURE1); glBindTexture(GL_TEXTURE_2D, fbp.tall_tex);
    glActiveTexture(GL_TEXTURE2); glBindTexture(GL_TEXTURE_2D, cur && fbp.cur_tex ? fbp.cur_tex : from);
    glActiveTexture(GL_TEXTURE3); glBindTexture(GL_TEXTURE_2D, stale ? fbp.prev_tex : from);
    glActiveTexture(GL_TEXTURE0);
    glUniform1i(glGetUniformLocation(p, "uCopy"), 0);
    glUniform1i(glGetUniformLocation(p, "uMap"), 1);
    glUniform1i(glGetUniformLocation(p, "uCursor"), 2);
    glUniform1i(glGetUniformLocation(p, "uPrev"), 3);
    glUniform4f(glGetUniformLocation(p, "uRect"), -1, -1, 2, 2);
    glUniform2f(glGetUniformLocation(p, "uOrigin"), 0, 0);
    glUniform2f(glGetUniformLocation(p, "uSize"), (float)o->bw, (float)o->bh);
    glUniform2f(glGetUniformLocation(p, "uMon"), (float)o->bw, (float)o->bh);
    glUniform2f(glGetUniformLocation(p, "uAx"), 1, 0);
    glUniform2f(glGetUniformLocation(p, "uAy"), 0, -1);
    glUniform4f(glGetUniformLocation(p, "uRange"), P->offset_smooth * sc, P->offset_hard * sc, P->split_smooth * sc, P->split_hard * sc);
    glUniform1f(glGetUniformLocation(p, "uStrips"), (float)fbp.n);
    glUniform1f(glGetUniformLocation(p, "uFine"), P->fine);
    glUniform1f(glGetUniformLocation(p, "uBlock"), fmaxf(2.0f, 16.0f * sc));
    glUniform3fv(glGetUniformLocation(p, "uRamp"), 5, &P->ramp[0][0]);
    glUniform3fv(glGetUniformLocation(p, "uAdd"), 3, &P->add[0][0]);
    glUniform1f(glGetUniformLocation(p, "uStale"), stale ? 1.0f : 0.0f);
    glUniform1f(glGetUniformLocation(p, "uTop"), top ? 1.0f : 0.0f);
    bool spare = top && cur && fbp.cur_tex;
    glUniform1f(glGetUniformLocation(p, "uCur"), spare ? 1.0f : 0.0f);
    if (spare) {  // the cursor's top-left corner in window px, and its two edges
        glUniform2f(glGetUniformLocation(p, "uCurOrigin"), cur_box[0], (float)o->bh - cur_box[1]);
        glUniform2f(glGetUniformLocation(p, "uCurU"), cur_box[2], 0);
        glUniform2f(glGetUniformLocation(p, "uCurV"), 0, -cur_box[3]);
    } else {
        glUniform2f(glGetUniformLocation(p, "uCurU"), 1, 0);
        glUniform2f(glGetUniformLocation(p, "uCurV"), 0, 1);
    }
    glBindVertexArray(quad_vao);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glDisable(GL_SCISSOR_TEST);
}

// After fx_step filled the tall target: compose the screen into fbp.fb[?] and leave it bound for glReadPixels.
static void fb_pass_compose(const struct output *o, const struct fx_effect *E) {
    static const float whole[4] = {-1, -1, 2, 2};
    float n = (float)fbp.n;
    float px = (float)(o->lx * o->bw / o->width), py = (float)(o->ly * o->bh / o->height);
    glViewport(0, 0, o->bw, o->bh);
    glDisable(GL_SCISSOR_TEST);
    glBindFramebuffer(GL_FRAMEBUFFER, fbp.fb[0]);
    glClearColor(0, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    if (fbp.bg_tex) fb_pass_copy(fbp.bg_tex, whole, (float[4]){0, 1, 1, -1}, false);
    fb_pass_copy(fbp.tall_tex, whole, (float[4]){0, 0, 1, 1 / n}, true);  // the frame: the lowest strip
    int cur_i = 0;
    if (fbp.n >= 3) {  // under the windows
        glBindFramebuffer(GL_FRAMEBUFFER, fbp.fb[1]);
        fb_pass_copy(fbp.tex[0], whole, (float[4]){0, 0, 1, 1}, false);
        fb_pass_stage(o, fbp.tex[0], false, px, py, NULL, NULL);
        cur_i = 1;
    }
    const struct fx_cursor *cur = fx_cursor_poll();
    float box[4] = {0, 0, 0, 0};
    if (cur && cur->visible && cur->has_pixels && cur->rgba && o->has_last) {  // the cursor, where Hyprland would draw it
        if (!fbp.cur_tex) glGenTextures(1, &fbp.cur_tex);
        glBindTexture(GL_TEXTURE_2D, fbp.cur_tex);
        if (fbp.cur_serial != cur->serial + 1) {
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, cur->w, cur->h, 0, GL_RGBA, GL_UNSIGNED_BYTE, cur->rgba);
            fbp.cur_serial = cur->serial + 1;
        }
        float sc = (float)o->bw / (float)o->width;
        box[0] = roundf(px - cur->hot_x * sc);
        box[1] = roundf(py - cur->hot_y * sc);
        box[2] = roundf(cur->logical_w * sc);
        box[3] = roundf(cur->logical_h * sc);
        float rect[4] = {box[0] / o->bw * 2 - 1, 1 - (box[1] + box[3]) / o->bh * 2, box[2] / o->bw * 2, box[3] / o->bh * 2};
        glBindFramebuffer(GL_FRAMEBUFFER, fbp.fb[cur_i]);
        fb_pass_copy(fbp.cur_tex, rect, (float[4]){0, 1, 1, -1}, true);
    } else
        cur = NULL;
    if (fbp.n >= 3) {  // over everything
        glBindFramebuffer(GL_FRAMEBUFFER, fbp.fb[1 - cur_i]);
        fb_pass_copy(fbp.tex[cur_i], whole, (float[4]){0, 0, 1, 1}, false);
        fb_pass_stage(o, fbp.tex[cur_i], true, px, py, cur, box);
        cur_i = 1 - cur_i;
        if (fx_pass_now.stale) {
            glBindFramebuffer(GL_READ_FRAMEBUFFER, fbp.fb[cur_i]);
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fbp.prev_fb);
            glBlitFramebuffer(0, 0, o->bw, o->bh, 0, 0, o->bw, o->bh, GL_COLOR_BUFFER_BIT, GL_NEAREST);
            fbp.prev_ok = true;
        } else
            fbp.prev_ok = false;
    }
    glBindFramebuffer(GL_FRAMEBUFFER, fbp.fb[cur_i]);
    if (fbp.n >= 2 && E->draw_front) fb_pass_copy(fbp.tall_tex, whole, (float[4]){0, 1 / n, 1, 1 / n}, true);  // in front of the cursor
}
#endif

static int fb_cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return x < y ? -1 : x > y;
}

static void fb_params(void) {
    for (int i = 0; i < FX_N; i++) {
        const struct fx_effect *e = fx_registry[i];
        if (e->hidden) continue;
        for (int j = 0; j < e->nparams; j++) {
            const struct fx_param *p = &e->params[j];
            if (p->type == FX_NUM) printf("%s.%s num %g %g %g\n", e->name, p->name, p->def, p->lo, p->hi);
            else if (p->type == FX_CHOICE) printf("%s.%s choice %d %s\n", e->name, p->name, (int)p->def, p->choices);
            else printf("%s.%s colors\n", e->name, p->name);
        }
    }
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--params")) {
        fx_config_reset();
        fb_params();
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "--passes")) {  // effects whose look goes through Outline's pass (Studio previews it with --pass)
        for (int i = 0; i < FX_N; i++)
            if (!fx_registry[i]->hidden && (fx_registry[i]->draw_distort || fx_registry[i]->draw_glitch)) printf("%s\n", fx_registry[i]->name);
        return 0;
    }
    if (argc < 3) {
        fprintf(stderr, "usage: fxbook EFFECT OUTDIR [--size WxH] [--scale S] [--path NAME|FILE] [--frames N] [--every K] "
                        "[--from F] [--fps F] [--chill] [--covered] [--front] [--pass|--pass-auto] [--window X,Y,W,H] [--click SECONDS]... [--set KEY=VALUE]... [--bg IMAGE.png] [--rgba] [--cost]\n"
                        "       fxbook EFFECT preview KEY VALUE --output PNG\n");
        return 2;
    }
    const char *effect = argv[1], *outdir = argv[2], *path = "swoosh", *bg = NULL, *single = NULL;
    int W = 1280, H = 720, frames = 240, every = 2, from = 0, fps = 0;
    double scale = 1.5;
    bool chill = false, covered = false, raw = false, cost = false, missed = false, pass = false, pass_auto = false, studio = !strcmp(argv[2], "preview");
    fx_pass_offline = true;  // never write a running compositor's fx-pass file
    unsigned seed = 7;
    int repeat = 0;
    cfg_boot = cfg;
    load_config();
    char eff[96];
    snprintf(eff, sizeof eff, "%s", effect);
    fx_config_key("effect", eff);
    if (studio) {  // fxbook EFFECT preview KEY VALUE --output PNG: a small still mid-stroke, Studio's live preview
        if (argc != 7 || strcmp(argv[5], "--output")) {
            fprintf(stderr, "usage: fxbook EFFECT preview KEY VALUE --output PNG\n");
            return 2;
        }
        char k[160];
        snprintf(k, sizeof k, "%s.%s", effect, argv[3]);
        if (!fx_config_key(k, argv[4])) {
            fprintf(stderr, "fxbook: %s has no setting %s\n", effect, argv[3]);
            return 2;
        }
        W = 384, H = 216, scale = 1.0, path = "swoosh", single = argv[6];
        frames = 72, from = 71, every = 1;
    }
    for (int i = 3; !studio && i < argc; i++) {
        if (!strcmp(argv[i], "--size") && i + 1 < argc) sscanf(argv[++i], "%dx%d", &W, &H);
        else if (!strcmp(argv[i], "--scale") && i + 1 < argc) scale = atof(argv[++i]);
        else if (!strcmp(argv[i], "--path") && i + 1 < argc) path = argv[++i];
        else if (!strcmp(argv[i], "--frames") && i + 1 < argc) frames = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--every") && i + 1 < argc) every = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--from") && i + 1 < argc) from = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--fps") && i + 1 < argc) fps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--chill")) chill = true;
        else if (!strcmp(argv[i], "--covered")) covered = true;
        else if (!strcmp(argv[i], "--front")) fx_front_pass = true;
        else if (!strcmp(argv[i], "--pass")) pass = true;
        else if (!strcmp(argv[i], "--pass-auto")) pass_auto = true;   // --pass only for an effect that has one (Studio's previews)
        else if (!strcmp(argv[i], "--rgba")) raw = true;
        else if (!strcmp(argv[i], "--cost")) cost = true;
        else if (!strcmp(argv[i], "--missed")) missed = true;
        else if (!strcmp(argv[i], "--repeat") && i + 1 < argc) repeat = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--bg") && i + 1 < argc) bg = argv[++i];
        else if (!strcmp(argv[i], "--window") && i + 1 < argc) {  // a window for fx_input.over_window: X,Y,W,H logical px
            struct winfo win;
            memset(&win, 0, sizeof win);
            if (sscanf(argv[++i], "%lf,%lf,%lf,%lf", &win.ax, &win.ay, &win.sw, &win.sh) != 4) { fprintf(stderr, "fxbook: --window X,Y,W,H\n"); return 2; }
            fx_note_windows(&win, 1);
        }
        else if (!strcmp(argv[i], "--click") && i + 1 < argc) {  // a mouse button press at this second (can be given again)
            const double at = atof(argv[++i]);
            if (fx_pulse_nclicks < (int)(sizeof fx_pulse_clicks / sizeof *fx_pulse_clicks)) fx_pulse_clicks[fx_pulse_nclicks++] = at;
        }
        else if (!strcmp(argv[i], "--seed") && i + 1 < argc) seed = (unsigned)strtoul(argv[++i], NULL, 10);
        else if (!strcmp(argv[i], "--set") && i + 1 < argc) {
            char kv[512];
            snprintf(kv, sizeof kv, "%s", argv[++i]);
            char *eq = strchr(kv, '=');
            if (!eq) { fprintf(stderr, "fxbook: --set KEY=VALUE\n"); return 2; }
            *eq = 0;
            if (!fx_config_key(kv, eq + 1)) { fprintf(stderr, "fxbook: unknown key %s\n", kv); return 2; }
        } else { fprintf(stderr, "fxbook: unknown argument %s\n", argv[i]); return 2; }
    }
    if (chill) {  // what Send's config.level does
        cfg.fps = 30, cfg.covered_fps = 20, cfg.fade_fps = 10, cfg.idle_seconds = 5;
        fx_chill = true;
    }
    if (!fx_on()) {
        fprintf(stderr, "fxbook: '%s' is not an effect in this build (the plasma renders with tools/lookbook)\n", effect);
        return 2;
    }
#ifdef FB_HAVE_PASS
    if (pass_auto && (fx_cur->draw_distort || fx_cur->draw_glitch)) pass = true;
#endif
    if (!strcmp(path, "sweep") + !strcmp(path, "curve") + !strcmp(path, "still") + !strcmp(path, "swoosh") + !strcmp(path, "loop") + !strcmp(path, "stroke") + !strcmp(path, "showcase") == 0 &&
        !fb_load_path(path)) {
        fprintf(stderr, "fxbook: no such path %s\n", path);
        return 2;
    }
    if (every < 1) every = 1;
    if (!fx_data_dir[0] && !getenv("CF_FX_DATA")) {  // the checkout: data files are built into fluid/, one up from tools/
        char exe[512];
        ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
        if (n > 0) {
            exe[n] = 0;
            char *sl = strrchr(exe, '/');
            if (sl) *sl = 0;
            char probe[700];
            snprintf(probe, sizeof probe, "%s/../hackerman-glyphs.bin", exe);
            if (access(probe, R_OK) == 0) snprintf(fx_data_dir, sizeof fx_data_dir, "%.500s/..", exe);
        }
    }
    if (!fb_init_egl()) {
        fprintf(stderr, "fxbook: no surfaceless EGL (EGL_MESA_platform_surfaceless)\n");
        return 1;
    }
    srand(seed);
    init_gl();
    struct output o;
    memset(&o, 0, sizeof o);
    snprintf(o.name, sizeof o.name, "fxbook");
    o.width = W, o.height = H, o.hb_scale = scale, o.covered = covered;
    fx_buffer_size(&o, &o.bw, &o.bh);
    o.last_motion = -1e9;
    GLuint tex, fb = make_rgba8_target(o.bw, o.bh, &tex);
    if (bg && !fb_load_bg(bg, o.bw, o.bh)) return 1;
    if (pass) {
#ifdef FB_HAVE_PASS
        fb_pass_init(&o, fx_cur);
#else
        fprintf(stderr, "fxbook: --pass needs outline/pass/pass_glsl.h (this build has no Outline beside it)\n");
        return 2;
#endif
    }
    unsigned char *px = malloc((size_t)o.bw * o.bh * 4);
    memset(px, 0, (size_t)o.bw * o.bh * 4);
    PFNGLQUERYCOUNTEREXTPROC qc = (PFNGLQUERYCOUNTEREXTPROC)eglGetProcAddress("glQueryCounterEXT");
    PFNGLGETQUERYOBJECTUI64VEXTPROC qget = (PFNGLGETQUERYOBJECTUI64VEXTPROC)eglGetProcAddress("glGetQueryObjectui64vEXT");
    const char *extensions = (const char *)glGetString(GL_EXTENSIONS);
    if (!qget || !extensions || !strstr(extensions, "GL_EXT_disjoint_timer_query")) qc = NULL;
    GLuint q[FB_QUERY_BATCH + 1];
    if (cost && qc) glGenQueries(repeat > 0 ? FB_QUERY_BATCH + 1 : 2, q);
    double *ms = cost ? calloc((size_t)frames, sizeof *ms) : NULL;
    int nms = 0, drawn = 0, unchanged = 0, settled = -1;
    long damage_px = 0, missed_px = 0;
    unsigned char *before = missed ? calloc((size_t)o.bw * o.bh, 4) : NULL, *seen = missed ? malloc((size_t)o.bw * o.bh) : NULL;
    double next_frame = 0, cpu_ms = 0;
    int ncpu = 0;
    int top = fps > 0 ? fps : cfg.fps;
    int cur = top;
    FILE *trace = NULL;
    if (!single) {
        char tp[1100];
        snprintf(tp, sizeof tp, "%s/pointer.txt", outdir);
        trace = fopen(tp, "w");  // "frame x y" in buffer px for every written frame (shots draw the arrow there)
    }
    for (int f = 0; f < frames; f++) {
        double t = f / 60.0, x, y;
        if (fb_pointer(path, t, W, H, &x, &y)) {
            if (!o.has_last) { o.lx = o.px = x; o.ly = o.py = y; o.has_last = true; o.last_motion = t; }
            else if (x != (o.pending ? o.px : o.lx) || y != (o.pending ? o.py : o.ly)) {
                o.px = x; o.py = y; o.pending = true; o.last_motion = t;  // what the daemon's pointer poll does
                if (settled >= 0) settled = -1, fx_release(&o), next_frame = t;  // the daemon's surface went away and comes back
            }
        }
        bool due = settled < 0 && t + 1e-9 >= next_frame;
        if (due) {
            glBindFramebuffer(GL_FRAMEBUFFER, fb);
#ifdef FB_HAVE_PASS
            if (pass) {
                glBindFramebuffer(GL_FRAMEBUFFER, fbp.tall_fb);
                fx_front_now = &fbp.front;
            }
#endif
            if (cost) {
                glFinish();
                if (qc) qc(q[0], GL_TIMESTAMP_EXT);
            }
            double w0 = now_s();
            struct fx_result r;
            struct timespec c0, c1;
            clock_gettime(CLOCK_THREAD_CPUTIME_ID, &c0);
            const bool stepped = fx_step(&o, t, &r);
            clock_gettime(CLOCK_THREAD_CPUTIME_ID, &c1);
            if (f > 0) cpu_ms += (c1.tv_sec - c0.tv_sec) * 1e3 + (c1.tv_nsec - c0.tv_nsec) / 1e6, ncpu++;
            if (!stepped) { fprintf(stderr, "fxbook: the effect could not start\n"); return 1; }
            if (cost && !r.unchanged && drawn + unchanged > 0) {  // not the first frame: it uploads the effect's data
                if (qc) qc(q[1], GL_TIMESTAMP_EXT);
                glFinish();
                double v = (now_s() - w0) * 1000.0;
                if (qc) {
                    GLuint64 a = 0, b = 0;
                    qget(q[0], GL_QUERY_RESULT_EXT, &a);
                    qget(q[1], GL_QUERY_RESULT_EXT, &b);
                    if (b > a) v = (b - a) / 1e6;
                }
                ms[nms++] = v;
            }
            if (cost && repeat > 0 && !r.unchanged && !r.settled && drawn + unchanged > 0) {
                struct fx_input in2;
                fx_fill_input(&in2, &o, t, fx_cur);
                if (qc && nms == 1) fb_warm_gpu(&o, &in2);
                ms[nms - 1] = fb_repeat_cost(&o, &in2, repeat, q, qc, qget);
            }
            if (r.settled) settled = f;
            else if (r.unchanged) unchanged++;
            else {
                drawn++;
                if (r.full) damage_px += (long)o.bw * o.bh;
                else for (int i = 0; i < r.nrects; i++) damage_px += (long)r.rects[4 * i + 2] * r.rects[4 * i + 3];
#ifdef FB_HAVE_PASS
                if (pass) fb_pass_compose(&o, fx_cur);
#endif
                glReadPixels(0, 0, o.bw, o.bh, GL_RGBA, GL_UNSIGNED_BYTE, px);
                if (missed) missed_px += fb_missed(&o, &r, px, before, seen);
            }
            int want = top;
            if (o.covered && cfg.covered_fps < want) want = cfg.covered_fps;
            cur = r.fps > 0 && r.fps < want ? r.fps : want;
            next_frame = (t - next_frame < 1.0 / cur) ? next_frame + 1.0 / cur : t + 1.0 / cur;
        }
        if (settled >= 0 && settled != f) {
            memset(px, 0, (size_t)o.bw * o.bh * 4);
#ifdef FB_HAVE_PASS
            if (pass) {  // settled: the screen shows the untouched background and the cursor, not black
                glBindFramebuffer(GL_FRAMEBUFFER, fbp.tall_fb);
                glViewport(0, 0, o.bw, fbp.n * o.bh);
                glDisable(GL_SCISSOR_TEST);
                glClearColor(0, 0, 0, 0);
                glClear(GL_COLOR_BUFFER_BIT);
                if (fbp.n >= 3) {  // the distortion and glitch strips at "nothing"
                    glEnable(GL_SCISSOR_TEST);
                    glScissor(0, 2 * o.bh, o.bw, (fbp.n - 2) * o.bh);
                    glClearColor(128 / 255.0f, 128 / 255.0f, 0, 1);
                    glClear(GL_COLOR_BUFFER_BIT);
                    glDisable(GL_SCISSOR_TEST);
                }
                fb_pass_compose(&o, fx_cur);
                glReadPixels(0, 0, o.bw, o.bh, GL_RGBA, GL_UNSIGNED_BYTE, px);
            }
#endif
        }
        if (f >= from && (f - from) % every == 0) {
            char name[1100];
            if (single) snprintf(name, sizeof name, "%s", single);
            else snprintf(name, sizeof name, "%s/f%04d.%s", outdir, f, raw ? "rgba" : "png");
            if (!fb_write(name, px, o.bw, o.bh, raw)) return 1;
            if (trace && o.has_last)
                fprintf(trace, "%d %.1f %.1f\n", f, (o.pending ? o.px : o.lx) * scale, (o.pending ? o.py : o.ly) * scale);
            if (single) break;
        }
    }
    if (single) return 0;
    if (trace) fclose(trace);
    printf("effect=%s size=%dx%d buffer=%dx%d frames=%d drawn=%d unchanged=%d settled_s=%.2f damage_per_drawn=%.1f%%", fx_cur->name, W, H,
           o.bw, o.bh, frames, drawn, unchanged, settled >= 0 ? settled / 60.0 : -1.0,
           drawn ? 100.0 * damage_px / drawn / ((double)o.bw * o.bh) : 0.0);
    if (missed) printf(" missed_px=%ld", missed_px);
    if (cost && nms) {
        qsort(ms, nms, sizeof *ms, fb_cmp_double);
        double sum = 0;
        for (int i = 0; i < nms; i++) sum += ms[i];
        printf(" gpu_ms_mean=%.3f gpu_ms_p50=%.3f gpu_ms_p95=%.3f gpu_ms_max=%.3f timer=%s", sum / nms, ms[nms / 2],
               ms[(int)(nms * 0.95)], ms[nms - 1], qc ? "query" : "wall");
    }
    if (cost && ncpu) printf(" cpu_ms_mean=%.3f", cpu_ms / ncpu);  // the effect's own step and draw calls, without the first frame
    printf("\n");
    return 0;
}

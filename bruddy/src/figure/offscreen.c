// One rendering thread at a time in the desktop worker. EGL owns all GL objects until close.
#define _GNU_SOURCE
#define GL_GLEXT_PROTOTYPES
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include "../../../core/lib/offscreen_egl.h"
#include <GL/gl.h>
#include "../../../core/lib/gl_program.h"
#include "cloth.h"
#include <malloc.h>
#include <png.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

struct renderer {
    EGLDisplay display;
    EGLContext context;
    GLuint program, timer, board;
    GLint pose, view, canvas, head_state, wear, frame;
};

void figure_close(struct renderer *r) {
    if (!r)
        return;
    if (r->display) {
        if (r->context) {
            eglBindAPI(EGL_OPENGL_API);
            eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            eglDestroyContext(r->display, r->context);
        }
        eglTerminate(r->display);
    }
    free(r);
}

// Any thread may open it. Whichever draws holds the context from then on.
static int hold(struct renderer *r) {
    return eglBindAPI(EGL_OPENGL_API) && (eglGetCurrentContext() == r->context ||
           eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, r->context));
}

struct renderer *figure_open(const char *source) {
    struct renderer *r = calloc(1, sizeof *r);
    if (!r)
        return NULL;
    r->display = bros_offscreen_display();
    if (!r->display || !eglBindAPI(EGL_OPENGL_API))
        goto fail;
    r->context = eglCreateContext(r->display, bros_offscreen_config(r->display, EGL_OPENGL_BIT), EGL_NO_CONTEXT, NULL);
    if (!r->context || !eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, r->context))
        goto fail;
    const char *vertex = "#version 330 core\nvoid "
        "main(){gl_Position=vec4(vec2(gl_VertexID==1?3:-1,gl_VertexID==2?3:-1),0,1);}";
    char log[1024] = {0};
    r->program = bros_link_program(vertex, source, NULL, log, sizeof log);
    if (!r->program) {
        fprintf(stderr, "Figure shader: %s\n", log);
        goto fail;
    }
    glUseProgram(r->program);
    r->pose = glGetUniformLocation(r->program, "u");
    r->canvas = glGetUniformLocation(r->program, "canvas");
    r->head_state = glGetUniformLocation(r->program, "headState");
    r->view = glGetUniformLocation(r->program, "view");
    r->wear = glGetUniformLocation(r->program, "wear");
    r->frame = glGetUniformLocation(r->program, "frame");
    GLuint vao, fb, tex;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 1024, 1024, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE || glGetError() != GL_NO_ERROR)
        goto fail;
    // The compiler is done until the next login. Hand back what it used, over
    // 100 MB after an update empties the shader cache.
    glReleaseShaderCompiler();
    malloc_trim(0);
    eglMakeCurrent(r->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    return r;
fail:
    figure_close(r);
    return NULL;
}

// Both painted sides of his board, BGRA rows from the top. Smaller copies let the fine lines fade out at his real size.
int figure_board(struct renderer *r, const void *pixels, int w, int h) {
    if (!r || !pixels || w < 1 || h < 1 || w > 2048 || h > 2048 || !hold(r))
        return 0;
    if (!r->board)
        glGenTextures(1, &r->board);
    glBindTexture(GL_TEXTURE_2D, r->board);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGB8, w, h, 0, GL_BGRA, GL_UNSIGNED_BYTE, pixels);
    glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    // From the side the deck is a sliver. Keep its length sharp. Drivers without this blur it a little.
    glTexParameterf(GL_TEXTURE_2D, GL_TEXTURE_MAX_ANISOTROPY_EXT, 8);
    glGetError();
    return 1;
}

// What stays the same all over the picture. The shader asks for these at every step of every pixel, and working them
// out there leaves the graphics chip short of registers.
static void body_frame(const float *pose, float *out) {
    for (int j = 0; j < 2; ++j) {
        const float *toe = pose + 88 + 2 * j;       // how his shoe points, set only while he is on his board
        float still = j ? 1 : -.67f + 1.67f * pose[1], length = hypotf(toe[0], toe[1]), ankle = pose[27 + 20 * j];
        out[2 * j] = 3.65f * (length ? toe[0] : still);
        out[2 * j + 1] = 3.65f * toe[1];
        out[4 + 2 * j] = length ? toe[0] / length : 1;
        out[5 + 2 * j] = length ? toe[1] / length : 0;
        out[8 + 2 * j] = cosf(ankle);
        out[9 + 2 * j] = sinf(ankle);
    }
    // His chest turns at most halfway from us, except on his board, where it goes where his toes do.
    float x = pose[56] - pose[36], y = pose[57] - pose[37], z = pose[58] - pose[38], n = sqrtf(x * x + y * y + z * z);
    x /= fmaxf(n, .01f), z /= fmaxf(n, .01f);
    if (!pose[90] && !pose[91]) {
        x = fmaxf(x, .72f), z = fminf(fmaxf(z, -.58f), .58f);
    } else if (x * pose[91] < z * pose[90]) {
        x = -x, z = -z;
    }
    n = fmaxf(hypotf(x, z), .01f);
    out[12] = x / n, out[13] = z / n;
    x = pose[16] - pose[12], y = pose[17] - pose[13] + .01f, z = pose[18] - pose[14];
    n = sqrtf(x * x + y * y + z * z);
    out[16] = x / n, out[17] = y / n, out[18] = z / n;
}

// The diagnostic caller alone requests timing. The shader emits premultiplied color,
// in top-down order. BGRA is native Cairo ARGB32 on the release architecture.
int figure_draw(struct renderer *r, const float *pose, const float *view, const float *wear, int w, int h,
                void *pixels, uint64_t *ns) {
    if (!r || !pixels || w < 1 || h < 1 || w > 1024 || h > 1024 || !hold(r))
        return 0;
    glViewport(0, 0, w, h);
    glUniform2f(r->canvas, w, h);
    glUniform4fv(r->pose, 22, pose);
    glUniform4fv(r->view, 1, view);
    glUniform2fv(r->head_state, 1, view + 4);
    glUniform4fv(r->wear, 24, wear);
    float frame[20] = {0};
    body_frame(pose, frame);
    glUniform4fv(r->frame, 5, frame);
    if (ns) {
        if (!r->timer)
            glGenQueries(1, &r->timer);
        glBeginQuery(GL_TIME_ELAPSED, r->timer);
    }
    glDrawArrays(GL_TRIANGLES, 0, 3);
    if (ns)
        glEndQuery(GL_TIME_ELAPSED);
    glReadPixels(0, 0, w, h, GL_BGRA, GL_UNSIGNED_BYTE, pixels);
    if (ns)
        glGetQueryObjectui64v(r->timer, GL_QUERY_RESULT, ns);
    return glGetError() == GL_NO_ERROR;
}

// The worker hands short-lived tiles to the surface as PNGs. Use libpng's
// fast compression and the same rounded unpremultiplication as Cairo.
int figure_save_tile(const char *path, const uint32_t *pixels, int w, int h) {
    if (w <= 0 || w > 1024 || h <= 0 || h > 1024)
        return 0;
    uint32_t *bgra = malloc(w * h * sizeof *bgra);
    if (!bgra)
        return 0;
    for (int i = 0; i < w * h; ++i) {
        uint32_t p = pixels[i], a = p >> 24;
        if (a && a != 255) {
            uint32_t r = (((p >> 16) & 255) * 255 + a / 2) / a;
            uint32_t g = (((p >> 8) & 255) * 255 + a / 2) / a;
            uint32_t b = ((p & 255) * 255 + a / 2) / a;
            p = (a << 24) | (r << 16) | (g << 8) | b;
        }
        bgra[i] = p;
    }
    png_image png = {.version = PNG_IMAGE_VERSION, .width = w, .height = h,
                     .format = PNG_FORMAT_BGRA, .flags = PNG_IMAGE_FLAG_FAST};
    int ok = png_image_write_to_file(&png, path, 0, bgra, 0, NULL);
    png_image_free(&png);
    free(bgra);
    return ok;
}

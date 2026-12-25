// One rendering thread at a time in the desktop worker. EGL owns all GL objects until close.
#define _GNU_SOURCE
#define GL_GLEXT_PROTOTYPES
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include "../../../core/lib/offscreen_egl.h"
#include <GL/gl.h>
#include "../../../core/lib/gl_program.h"
#include <malloc.h>
#include <png.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

struct renderer {
    EGLDisplay display;
    EGLContext context;
    GLuint program, timer;
    GLint pose, view, canvas, head_state;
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

// The diagnostic caller alone requests timing. The shader emits premultiplied color,
// in top-down order. BGRA is native Cairo ARGB32 on the release architecture.
int figure_draw(struct renderer *r, const float *pose, const float *view, int w, int h, void *pixels,
                uint64_t *ns) {
    if (!r || !pixels || w < 1 || h < 1 || w > 1024 || h > 1024 || !hold(r))
        return 0;
    glViewport(0, 0, w, h);
    glUniform2f(r->canvas, w, h);
    glUniform4fv(r->pose, 22, pose);
    glUniform4fv(r->view, 1, view);
    glUniform2fv(r->head_state, 1, view + 4);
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

// A second GLES context in the compositor's share group, for a thread that builds programs.
#pragma once

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <array>

namespace bros {

// Requires the share context to be current. EGL_CONTEXT_MINOR_VERSION is
// valid at creation but Mesa rejects it in eglQueryContext. Ask GLES for the
// version, and preserve the reset strategy of a robust share group.
[[gnu::visibility("hidden")]] inline EGLContext sharedContext(EGLDisplay display, EGLContext share) {
    if (display == EGL_NO_DISPLAY || share == EGL_NO_CONTEXT)
        return EGL_NO_CONTEXT;

    EGLint id = 0, count = 0;
    if (!eglQueryContext(display, share, EGL_CONFIG_ID, &id))
        return EGL_NO_CONTEXT;
    EGLConfig config = nullptr;
    const EGLint configAttributes[] = {EGL_CONFIG_ID, id, EGL_NONE};
    if (id > 0 && (!eglChooseConfig(display, configAttributes, &config, 1, &count) || !count))
        return EGL_NO_CONTEXT;

    GLint major = 3, minor = 0;
    glGetIntegerv(GL_MAJOR_VERSION, &major);
    glGetIntegerv(GL_MINOR_VERSION, &minor);
    std::array<EGLint, 7> attrs = {EGL_CONTEXT_MAJOR_VERSION, major, EGL_CONTEXT_MINOR_VERSION, minor, EGL_NONE, EGL_NONE, EGL_NONE};
    EGLint reset = EGL_NO_RESET_NOTIFICATION_EXT;
    for (const EGLint attr : {EGL_CONTEXT_OPENGL_RESET_NOTIFICATION_STRATEGY_EXT, EGL_CONTEXT_OPENGL_RESET_NOTIFICATION_STRATEGY_KHR}) {
        if (eglQueryContext(display, share, attr, &reset)) {
            if (reset == EGL_LOSE_CONTEXT_ON_RESET_EXT) {
                attrs[4] = attr;
                attrs[5] = reset;
            }
            break;
        }
        eglGetError(); // a driver may expose only one spelling
    }
    return eglCreateContext(display, config, share, attrs.data());
}

}

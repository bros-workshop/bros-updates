// Headless workers use the same GPU as their warm-up. Never connect to a
// desktop or assume a particular render node number on a hybrid laptop.
#pragma once
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <stdlib.h>
#include <string.h>

static inline EGLDisplay bros_offscreen_display(void) {
    PFNEGLGETPLATFORMDISPLAYEXTPROC platform =
        (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!platform) return EGL_NO_DISPLAY;
    EGLDisplay mesa = platform(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, NULL);
    if (mesa && !eglInitialize(mesa, NULL, NULL)) mesa = EGL_NO_DISPLAY;
    const char *offload = getenv("__NV_PRIME_RENDER_OFFLOAD");
    PFNEGLQUERYDEVICESTRINGEXTPROC info =
        (PFNEGLQUERYDEVICESTRINGEXTPROC)eglGetProcAddress("eglQueryDeviceStringEXT");
    if (mesa && (getenv("LIBGL_ALWAYS_SOFTWARE") || !offload || strcmp(offload, "1"))) {
        // Keep the normal Mesa choice (including DRI_PRIME). Only probe
        // other devices if Mesa fell back to a software renderer.
        PFNEGLQUERYDISPLAYATTRIBEXTPROC query =
            (PFNEGLQUERYDISPLAYATTRIBEXTPROC)eglGetProcAddress("eglQueryDisplayAttribEXT");
        EGLAttrib device = 0;
        if (getenv("LIBGL_ALWAYS_SOFTWARE") || !query || !info || !query(mesa, EGL_DEVICE_EXT, &device))
            return mesa;
        const char *ext = info((EGLDeviceEXT)device, EGL_EXTENSIONS);
        if (!ext || !strstr(ext, "EGL_MESA_device_software")) return mesa;
    }

    // NVIDIA exposes EGL_EXT_platform_device, not Mesa's surfaceless platform.
    PFNEGLQUERYDEVICESEXTPROC devices = (PFNEGLQUERYDEVICESEXTPROC)eglGetProcAddress("eglQueryDevicesEXT");
    EGLDeviceEXT list[16];
    EGLint count = 0;
    if (devices && info && devices(16, list, &count)) {
        for (int i = 0; i < count; ++i) {
            const char *ext = info(list[i], EGL_EXTENSIONS);
            if (!ext || !strstr(ext, "EGL_NV_device_cuda")) continue;
            EGLDisplay display = platform(EGL_PLATFORM_DEVICE_EXT, list[i], NULL);
            if (display && eglInitialize(display, NULL, NULL)) {
                if (mesa && mesa != display) eglTerminate(mesa);
                return display;
            }
        }
    }
    return mesa;
}

// Some device displays require a real config even for a surfaceless context.
static inline EGLConfig bros_offscreen_config(EGLDisplay display, EGLint api) {
    const EGLint attributes[] = {EGL_SURFACE_TYPE, EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE, api, EGL_NONE};
    EGLConfig config = EGL_NO_CONFIG_KHR;
    EGLint count = 0;
    eglChooseConfig(display, attributes, &config, 1, &count);
    return count ? config : EGL_NO_CONFIG_KHR;
}

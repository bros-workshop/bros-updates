// Exercise Drip's actual shared-context setup against a compositor-style
// robust EGL context without opening a display or taking a compositor slot.
#include "../effect/BurnEffect.hpp"
#include "../../core/lib/gl_shared_context.hpp"
#include <gbm.h>
#include <fcntl.h>
#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <future>
#include <string_view>

int main(int argc, char** argv) {
    if (argc != 2)
        return 2;
    const std::string_view backend(argv[1]);
    const auto platform = reinterpret_cast<PFNEGLGETPLATFORMDISPLAYEXTPROC>(eglGetProcAddress("eglGetPlatformDisplayEXT"));
    if (!platform)
        return 77;
    EGLenum type = EGL_PLATFORM_SURFACELESS_MESA;
    void* native = EGL_DEFAULT_DISPLAY;
    int fd = -1;
    gbm_device* gbm = nullptr;
    constexpr auto renderNode = "/dev/dri/renderD128";
    if (backend == "gbm") {
        fd = open(renderNode, O_RDWR | O_CLOEXEC);
        if (fd < 0 || !(gbm = gbm_create_device(fd)))
            return 77;
        type = EGL_PLATFORM_GBM_KHR;
        native = gbm;
    } else if (backend == "device") {
        auto devices = reinterpret_cast<PFNEGLQUERYDEVICESEXTPROC>(eglGetProcAddress("eglQueryDevicesEXT"));
        auto name = reinterpret_cast<PFNEGLQUERYDEVICESTRINGEXTPROC>(eglGetProcAddress("eglQueryDeviceStringEXT"));
        EGLDeviceEXT available[16];
        EGLint count = 0;
        if (!devices || !name || !devices(16, available, &count))
            return 77;
        for (int i = 0; i < count; ++i) {
            if (const char* node = name(available[i], EGL_DRM_RENDER_NODE_FILE_EXT); node && std::string_view(node) == renderNode) {
                native = available[i];
                break;
            }
        }
        if (!native)
            return 77;
        type = EGL_PLATFORM_DEVICE_EXT;
    } else if (backend != "surfaceless") {
        return 2;
    }

    const auto display = platform(type, native, nullptr);
    if (!eglInitialize(display, nullptr, nullptr) || !eglBindAPI(EGL_OPENGL_ES_API))
        return 77;
    const EGLint attrs[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 2,
                            EGL_CONTEXT_OPENGL_RESET_NOTIFICATION_STRATEGY_EXT, EGL_LOSE_CONTEXT_ON_RESET_EXT, EGL_NONE};
    const auto compositor = eglCreateContext(display, nullptr, EGL_NO_CONTEXT, attrs);
    if (compositor == EGL_NO_CONTEXT || !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, compositor))
        return 77;

    const auto worker = bros::sharedContext(display, compositor);
    if (worker == EGL_NO_CONTEXT) {
        std::fprintf(stderr, "%s: shared context creation failed (EGL 0x%x)\n", argv[1], eglGetError());
        return 1;
    }
    burn::BurnEffect effect;
    std::string error;
    if (!effect.init(error) || !error.empty()) {
        std::fprintf(stderr, "%s: %s\n", argv[1], error.c_str());
        return 1;
    }
    const GLuint sentinel = glCreateProgram();
    for (int variant = 0; variant < burn::kFireVariants; ++variant) {
        auto prepared = std::async(std::launch::async, [&effect, display, worker, sentinel, variant] {
            std::string message;
            if (!eglBindAPI(EGL_OPENGL_ES_API) || !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, worker))
                return std::string("could not bind the worker context");
            if (!glIsProgram(sentinel))
                message = "the worker does not see compositor programs";
            else if (!effect.prepareFire(variant, message) && message.empty())
                message = "program preparation failed";
            glFinish();
            eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            eglReleaseThread();
            return message;
        });
        if (prepared.wait_for(std::chrono::seconds(6)) != std::future_status::ready) {
            std::fprintf(stderr, "%s: variant %d timed out\n", argv[1], variant);
            std::_Exit(1);
        }
        if (auto result = prepared.get(); !result.empty()) {
            std::fprintf(stderr, "%s: variant %d: %s\n", argv[1], variant, result.c_str());
            return 1;
        }
        std::printf("%s: variant %d ready\n", argv[1], variant);
    }
    glDeleteProgram(sentinel);
    effect.destroy();
    eglDestroyContext(display, worker);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroyContext(display, compositor);
    eglTerminate(display);
    if (gbm) gbm_device_destroy(gbm);
    if (fd >= 0) close(fd);
}

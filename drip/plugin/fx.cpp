#include "fx.hpp"
#include "config.hpp"
#include "gl_state.hpp"
#include "close_manager.hpp"
#include "open_manager.hpp"
#include "../../core/lib/gl_shared_context.hpp"
#include "../effect/Pass.hpp"

#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/render/OpenGL.hpp>

#include <EGL/egl.h>
#include <EGL/eglext.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <utility>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <format>

DRIP_NS_BEGIN namespace fx {

    namespace {
        drip::EffectLibrary* g_lib    = nullptr;
        bool                 g_ready  = false;
        bool                 g_failed = false;
        std::mutex            g_compileMutex;
        std::condition_variable_any g_compileWake;
        unsigned              g_pending = 0;
        unsigned              g_requested = 0; // compositor thread only
        std::atomic<unsigned> g_prepared = 1u; // Inferno is compiled on the main context at init.
        std::atomic<unsigned> g_finished = 0;
        float                 g_compileMs[burn::kFireVariants] = {};
        std::string           g_compileError[burn::kFireVariants];
        unsigned              g_reported = 0;
        unsigned              g_timedOut = 0;
        std::atomic<EGLint>   g_workerError = EGL_SUCCESS;
        bool                  g_workerErrorReported = false;
        using Clock = std::chrono::steady_clock;
        Clock::time_point    g_deadline[burn::kFireVariants];
        SP<CEventLoopTimer>  g_statusTimer;
        std::jthread          g_compiler;
        enum class ePrebuild { NONE, WORKING, DONE };
        std::atomic<ePrebuild> g_prebuild = ePrebuild::NONE;
        void                 (*g_onFailed)(const std::string&) = nullptr;

        unsigned drainGLErrors() {
            unsigned n = 0;
            while (glGetError() != GL_NO_ERROR && n < 32)
                n++;
            return n;
        }
        void compileFire(std::stop_token stop, EGLDisplay display, EGLContext context) {
            const bool current = eglBindAPI(EGL_OPENGL_ES_API) && eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context);
            if (g_prebuild == ePrebuild::WORKING) {
                if (current) {
                    try {
                        drip::EffectLibrary::prebuild([&] { return stop.stop_requested(); });
                    } catch (...) {} // init() builds what is missing
                    drainGLErrors();
                    glFinish(); // complete the shared GL objects before exposing them
                }
                g_prebuild = ePrebuild::DONE;
                g_prebuild.notify_all();
            }
            if (current) {
                const bool frameLog = std::getenv("HYPRDRIP_FRAME_LOG") != nullptr;
                while (!stop.stop_requested()) {
                    unsigned pending;
                    {
                        std::unique_lock lock(g_compileMutex);
                        if (!g_compileWake.wait(lock, stop, [] { return g_pending != 0; }))
                            break;
                        pending = std::exchange(g_pending, 0u);
                    }
                    for (int fire = 1; fire < burn::kFireVariants && !stop.stop_requested(); ++fire) {
                        const unsigned bit = 1u << fire;
                        if (!(pending & bit))
                            continue;
                        const auto started = std::chrono::steady_clock::now();
                        std::string err;
                        bool ready = false;
                        try {
                            // Inferno initialized the VAOs and textures on the compositor context.
                            // This call only builds new program slots. The draw path cannot read
                            // those slots until the bit is published.
                            ready = g_lib->prepareFire(fire, err);
                        } catch (...) {
                            ready = false;
                        }
                        if (ready)
                            glFinish(); // complete the shared GL objects before exposing them
                        g_compileError[fire] = std::move(err);
                        g_compileMs[fire] = std::chrono::duration<float, std::milli>(std::chrono::steady_clock::now() - started).count();
                        if (ready)
                            g_prepared.fetch_or(bit, std::memory_order_release);
                        g_finished.fetch_or(bit, std::memory_order_release);
                        if (frameLog)
                            std::fprintf(stderr, "drip fire worker variant %d %s %.1fms\n", fire, ready ? "ready" : "failed", g_compileMs[fire]);
                    }
                }
                eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
            } else {
                g_workerError.store(eglGetError(), std::memory_order_release);
            }
            eglDestroyContext(display, context);
            eglReleaseThread();
        }

        void startFireCompiler() {
            if (g_compiler.joinable())
                return;
            const EGLDisplay display = eglGetCurrentDisplay();
            const EGLContext worker = bros::sharedContext(display, eglGetCurrentContext());
            if (worker == EGL_NO_CONTEXT) {
                LOG(Log::WARN, "[hypr-drip] cannot create the shared Fire EGL context (EGL 0x{:x}); using Inferno", eglGetError());
                return;
            }
            try {
                g_compiler = std::jthread(compileFire, display, worker);
            } catch (...) {
                eglDestroyContext(display, worker);
                LOG(Log::WARN, "[hypr-drip] could not start Fire preparation; using Inferno");
            }
        }
    }

    namespace {
        bool preparing() {
            return !g_ready && g_prebuild != ePrebuild::NONE;
        }

        void armTimer() {
            if (!g_statusTimer) {
                g_statusTimer = makeShared<CEventLoopTimer>(std::nullopt,
                    [](SP<CEventLoopTimer>, void*) { reportPreparedFire(); }, nullptr);
                g_pEventLoopManager->addTimer(g_statusTimer);
            }
            if (!g_statusTimer->armed())
                g_statusTimer->updateTimeout(std::chrono::milliseconds(25));
        }
    }

    bool begin(void (*failed)(const std::string&)) {
        if (g_ready || g_failed)
            return g_ready;
        g_prebuild = ePrebuild::WORKING;
        startFireCompiler();
        if (!g_compiler.joinable()) {
            g_prebuild = ePrebuild::NONE;
            return false;
        }
        g_onFailed = failed;
        armTimer();
        return true;
    }

    bool ensure(std::string& err) {
        if (g_ready)
            return true;
        if (g_prebuild == ePrebuild::WORKING) {
            drip::EffectLibrary::prebuild([] { return false; });
            g_prebuild.wait(ePrebuild::WORKING); // the program the worker is on
        }
        if (g_failed) {
            err = "effects failed to initialize earlier";
            return false;
        }
        if (!g_lib)
            g_lib = new drip::EffectLibrary();
        if (const auto PRE = drainGLErrors(); PRE)
            LOG(Log::WARN, "[hypr-drip] {} pre-existing GL error(s) before effect init (not ours)", PRE);
        std::string e, warn;
        bool        ok = false;
        {
            CGLStateGuard guard;
            ok = g_lib->init(e, warn);
        }
        const GLenum GLERR = glGetError();
        drainGLErrors();
        burn::dropStock();
        g_prebuild = ePrebuild::NONE;
        if (!ok || GLERR != GL_NO_ERROR) {
            if (ok) {
                CGLStateGuard guard;
                g_lib->destroy();
            }
            g_failed = true;
            err      = e.empty() ? std::format("GL error 0x{:x} during effect init", (unsigned)GLERR) : e;
            while (!err.empty() && (err.back() == '\n' || err.back() == ' '))
                err.pop_back();
            return false;
        }
        if (!warn.empty())
            LOG(Log::ERR, "[hypr-drip] some effects are unavailable (they fall back to the default): {}", warn);
        g_ready = true;
        startFireCompiler();
        requestFire(config::fire().variant);
        LOG(Log::DEBUG, "[hypr-drip] effects initialized");
        return true;
    }

    bool ready(drip::Kind k) {
        return g_ready && g_lib && g_lib->ready(k);
    }

    drip::EffectLibrary* lib() {
        if (preparing()) {
            std::string err;
            Render::GL::g_pHyprOpenGL->makeEGLCurrent();
            if (!ensure(err))
                g_onFailed("effects failed to initialize: " + err);
        }
        return g_ready ? g_lib : nullptr;
    }

    void requestFire(int fire) {
        if (!g_ready || !g_compiler.joinable() || fire <= 0 || fire >= burn::kFireVariants)
            return;
        const unsigned bit = 1u << fire;
        if (g_requested & bit)
            return;
        g_requested |= bit;
        {
            std::lock_guard lock(g_compileMutex);
            g_pending |= bit;
        }
        g_compileWake.notify_one();
        g_deadline[fire] = Clock::now() + std::chrono::seconds(6);
        armTimer();
    }

    void reportPreparedFire() {
        if (preparing()) {
            if (g_prebuild == ePrebuild::WORKING) {
                g_statusTimer->updateTimeout(std::chrono::milliseconds(25));
                return;
            }
            if (!lib())
                return;
        }
        const auto eglError = g_workerError.load(std::memory_order_acquire);
        if (eglError != EGL_SUCCESS && !g_workerErrorReported) {
            g_workerErrorReported = true;
            LOG(Log::WARN, "[hypr-drip] cannot make the Fire EGL context current (EGL 0x{:x}); using Inferno", eglError);
        }
        bool waiting = false;
        const unsigned finished = g_finished.load(std::memory_order_acquire);
        const unsigned prepared = g_prepared.load(std::memory_order_acquire);
        const auto now = Clock::now();
        for (int fire = 1; fire < burn::kFireVariants; ++fire) {
            const unsigned bit = 1u << fire;
            if (!(g_requested & bit) || (g_reported & bit) || eglError != EGL_SUCCESS)
                continue;
            if (finished & bit) {
                g_reported |= bit;
                if (prepared & bit)
                    LOG(Log::DEBUG, "[hypr-drip] fire variant {} ready in {:.1f}ms", fire, g_compileMs[fire]);
                else if (!(g_timedOut & bit))
                    LOG(Log::WARN, "[hypr-drip] fire variant {} failed to prepare; using Inferno ({})", fire, g_compileError[fire]);
            } else if (now < g_deadline[fire]) {
                waiting = true;
            } else if (!(g_timedOut & bit)) {
                g_timedOut |= bit;
                LOG(Log::WARN, "[hypr-drip] fire variant {} did not prepare within 6 seconds; using Inferno until ready", fire);
            }
        }
        if (g_statusTimer && waiting)
            g_statusTimer->updateTimeout(std::chrono::milliseconds(25));
    }

    std::string fireStatus() {
        const auto variant = config::fire().variant;
        const unsigned bit = 1u << variant;
        const char* status = "preparing";
        if (preparing())
            status = "preparing";
        else if (g_prepared.load(std::memory_order_acquire) & bit)
            status = "ready";
        else if (!(g_requested & bit) || !g_compiler.joinable() ||
                 g_workerError.load(std::memory_order_acquire) != EGL_SUCCESS ||
                 ((g_finished.load(std::memory_order_acquire) | g_timedOut) & bit))
            status = "failed";
        return std::format(R"({{"variant":{},"status":"{}"}})", variant, status);
    }

    config::SFire fireForClose() {
        auto fire = config::fire();
        const auto ready = g_prepared.load(std::memory_order_acquire);
        if (!(ready & (1u << fire.variant)))
            return {};
        if (fire.variant == 3 && !fire.rainbow)
            fire.stops = config::palette();
        return fire;
    }

    void rest() {
        if (!g_ready || !g_lib || !g_lib->resting() || (g_burns && g_burns->count()) || (g_open && g_open->count()))
            return;
        Render::GL::g_pHyprOpenGL->makeEGLCurrent();
        CGLStateGuard guard;
        g_lib->rest();
    }

    void destroy() {
        if (g_statusTimer) {
            g_pEventLoopManager->removeTimer(g_statusTimer);
            g_statusTimer.reset();
        }
        if (g_compiler.joinable()) {
            g_compiler.request_stop();
            g_compileWake.notify_one();
            g_compiler.join();
        }
        burn::dropStock();
        g_prebuild = ePrebuild::NONE;
        if (g_lib && g_ready) {
            CGLStateGuard guard;
            g_lib->destroy();
            drainGLErrors();
        }
        delete g_lib;
        g_lib       = nullptr;
        g_ready     = false;
        g_requested = g_pending = g_reported = g_timedOut = 0;
        g_prepared = 1u;
        g_finished = 0;
        g_workerError = EGL_SUCCESS;
        g_workerErrorReported = false;
    }

    void fillCommon(drip::FrameInput& in, const config::SFire* fire) {
        const config::SPalette* colors = nullptr;
        if (fire) {
            in.fire = fire->variant;
            if (fire->variant == 4 || (fire->variant == 3 && !fire->rainbow))
                colors = &fire->stops;
        } else {
            colors = &config::palette();
        }
        if (colors) {
            in.paletteN = colors->n;
            std::memcpy(in.palette, colors->rgb, sizeof in.palette);
        }
        in.quality = config::quality();
        in.scanlines = config::scanlines() ? 1.F : 0.F;
    }

} DRIP_NS_END

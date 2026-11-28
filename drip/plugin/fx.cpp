#include "fx.hpp"
#include "config.hpp"
#include "gl_state.hpp"

#include <hyprland/src/debug/log/Logger.hpp>

#include <format>

DRIP_NS_BEGIN namespace fx {

    namespace {
        drip::EffectLibrary* g_lib    = nullptr;
        bool                 g_ready  = false;
        bool                 g_failed = false;
        unsigned             g_fireTried = 0;  // bit per fire variant we tried to build

        unsigned drainGLErrors() {
            unsigned n = 0;
            while (glGetError() != GL_NO_ERROR && n < 32)
                n++;
            return n;
        }
    }

    bool ensure(std::string& err) {
        if (g_ready)
            return true;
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
        LOG(Log::DEBUG, "[hypr-drip] effects initialized");
        return true;
    }

    bool ready(drip::Kind k) {
        return g_ready && g_lib && g_lib->ready(k);
    }

    drip::EffectLibrary* lib() {
        return g_ready ? g_lib : nullptr;
    }

    void prepareFire(int fire) {
        if (!g_ready || fire <= 0 || fire > 3 || (g_fireTried & (1u << fire)))
            return;
        g_fireTried |= 1u << fire;
        std::string err;
        bool        ok = false;
        {
            CGLStateGuard guard;
            ok = g_lib->prepareFire(fire, err);
        }
        drainGLErrors();
        if (!ok)
            LOG(Log::ERR, "[hypr-drip] {} (the burn keeps its default colors)", err);
    }

    void destroy() {
        if (g_lib && g_ready) {
            CGLStateGuard guard;
            g_lib->destroy();
            drainGLErrors();
        }
        delete g_lib;
        g_lib       = nullptr;
        g_ready     = false;
        g_fireTried = 0;
    }

    void fillCommon(drip::FrameInput& in) {
        const auto& P = config::palette();
        in.paletteN   = P.n;
        for (int i = 0; i < 8; i++)
            for (int c = 0; c < 3; c++)
                in.palette[i][c] = P.rgb[i][c];
        in.fire    = config::fire();
        in.quality = config::quality();
        in.scanlines = config::scanlines() ? 1.F : 0.F;
    }

} DRIP_NS_END

// Glow band.
//
// Hyprland 0.57 draws the inner glow (decoration:glow) as one quad over the whole window box. Its
// shader evaluates the rainbow gradient for every pixel and only then discards everything farther
// from the edges than the glow reaches, so a full-window redraw (anything animating behind a
// translucent window does that every frame) runs it on ~2 million pixels for a 1900x1025 window.
//
// This hook hands CHyprOpenGLImpl::renderInnerGlow only the part of the damage that lies in the
// edge band where the glow can be non-zero. Nothing else changes: same shader, same parameters,
// same pixels (screenshots of a nested instance with and without the hook are bit-identical); the
// shader just runs on about a tenth of the pixels. The single-gradient overload calls this one.

#include "Pacer.hpp"

#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/config/shared/complex/ComplexDataTypes.hpp>

#include <cmath>
#include <format>

using namespace Pacer;
using namespace Hyprutils::Math;

namespace {
    constexpr const char* GLOW_SIGNATURE =
        "Render::GL::CHyprOpenGLImpl::renderInnerGlow(Render::CRenderContext&, Hyprutils::Math::CBox const&, int, float, int, Config::CGradientValueData const&, "
        "Config::CGradientValueData const&, float, int, float)";

    using FnGlow = void (*)(void*, Render::CRenderContext&, const CBox&, int, float, int, const Config::CGradientValueData&, const Config::CGradientValueData&, float, int,
                            float);

    struct SState {
        CFunctionHook* hook       = nullptr;
        uint64_t       calls      = 0;
        uint64_t       restricted = 0;
    } g;

    // The shader's edge distance is a smooth-min of the four edge distances with k = range, which
    // undercuts the true minimum by at most 2 * k / 6; glow alpha is 0 from distance >= range on.
    // So nothing is drawn farther than 4/3 * range from every edge (+2 px for rounding).
    double bandWidth(int range) {
        return std::ceil(range * 4.0 / 3.0) + 2.0;
    }

    // Restores the caller's damage even if the original throws.
    struct SDamageRestore {
        Render::CRenderContext& ctx;
        CRegion                 saved;
        ~SDamageRestore() {
            ctx.m_data.damage = saved;
        }
    };

    void hkRenderInnerGlow(void* self, Render::CRenderContext& ctx, const CBox& box, int round, float roundingPower, int range, const Config::CGradientValueData& grad1,
                           const Config::CGradientValueData& grad2, float lerp, int glowPower, float a) {
        const auto ORIGINAL = rc<FnGlow>(g.hook->m_original);
        g.calls++;

        if (!g_active || !g_config.glowBand || !g_config.glowBand->value() || range <= 0) {
            ORIGINAL(self, ctx, box, round, roundingPower, range, grad1, grad2, lerp, glowPower, a);
            return;
        }

        CBox drawn = box; // the box renderInnerGlow itself draws (it applies the same modifier)
        ctx.m_data.renderModif.applyToBox(drawn);
        const double BAND = bandWidth(range);
        if (drawn.width <= 2 * BAND + 2 || drawn.height <= 2 * BAND + 2) {
            ORIGINAL(self, ctx, box, round, roundingPower, range, grad1, grad2, lerp, glowPower, a);
            return;
        }

        SDamageRestore restore{ctx, ctx.m_data.damage.copy()};
        CRegion        band = ctx.m_data.damage.copy().intersect(drawn);
        band.subtract(drawn.copy().expand(-BAND));
        ctx.m_data.damage = band;
        g.restricted++;
        ORIGINAL(self, ctx, box, round, roundingPower, range, grad1, grad2, lerp, glowPower, a);
    }
}

bool Glow::init(std::string& err) {
    void* addr = findFunction("renderInnerGlow", GLOW_SIGNATURE, err);
    if (!addr)
        return false;

    g.hook = HyprlandAPI::createFunctionHook(g_handle, addr, rc<void*>(&hkRenderInnerGlow));
    if (!g.hook || !g.hook->hook()) {
        if (g.hook)
            HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
        err    = "could not hook renderInnerGlow";
        return false;
    }
    return true;
}

void Glow::shutdown() {
    if (g.hook) {
        HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
    }
}

std::string Glow::status(bool json) {
    const bool ON = g.hook && g_config.glowBand && g_config.glowBand->value();
    if (json)
        return std::format(R"({{"hooked":{},"enabled":{},"draws":{},"restricted":{}}})", g.hook != nullptr, ON, g.calls, g.restricted);
    return std::format("glow band: {} ({} of {} glow draws limited to the edge band)\n", g.hook ? (ON ? "on" : "off") : "unavailable", g.restricted, g.calls);
}

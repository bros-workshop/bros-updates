// Opaque check fix for fractional scaling (`opaque_fix`, default off).
//
// Hyprland 0.57.2 CWindowPresentation::opaque() decides whether a fullscreen window may be shown
// "solitary" (and so directly scanned out). For Wayland clients it compares the extents of the
// surface's opaque region - surface-local, i.e. logical coordinates - against the surface's
// bufferSize, which is in buffer pixels (the source even says "TODO: this is wrong"). At a
// fractional scale such as 1.5 a fullscreen 1920x1080 buffer has a 1280x720 opaque region, so the
// check always fails unless the buffer format itself has no alpha. Measured: fullscreen mpv on the
// 1.5x laptop panel is blocked with solitaryBlockedBy=[OPAQUE]; the same at scale 1 has no blockers.
//
// The hook keeps every other condition of the original and only replaces that one comparison: the
// opaque region must cover the whole surface in surface-local coordinates (0,0 .. m_current.size).
// It only ever turns a "not opaque" into "opaque"; it never makes a window less opaque.

#include "Pacer.hpp"

#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Texture.hpp>
#include <hyprland/src/render/WindowRenderPresentation.hpp>

#include <format>

using namespace Pacer;

namespace {
    using FOpaque = bool (*)(const Desktop::View::CWindowPresentation*, const Render::SWindowRenderPresentation&);

    struct SState {
        CFunctionHook* hook  = nullptr;
        uint64_t       calls = 0, fixed = 0;
    } g;

    bool enabled() {
        return g_active && g_config.opaqueFix && g_config.opaqueFix->value();
    }

    PHLWINDOW windowOf(const Desktop::View::CWindowPresentation* p) {
        for (const auto& w : Desktop::windowState()->windows()) {
            if (w && &w->presentation() == p)
                return w;
        }
        return nullptr;
    }

    bool hkOpaque(const Desktop::View::CWindowPresentation* self, const Render::SWindowRenderPresentation& presentation) {
        const bool ORIGINAL = rc<FOpaque>(g.hook->m_original)(self, presentation);
        g.calls++;
        if (ORIGINAL || !enabled())
            return ORIGINAL;

        try {
            // the original's other conditions, unchanged
            using enum Desktop::View::eWindowAlpha;
            if (self->alphaValue(WINDOW_ALPHA_FADE) != 1.f || self->alphaValue(WINDOW_ALPHA_FULLSCREEN) != 1.f || self->alphaValue(WINDOW_ALPHA_ACTIVE) != 1.f)
                return false;
            if (presentation.workspaceAlpha != 1.f)
                return false;

            const auto W = windowOf(self);
            if (!W || !W->wlSurface())
                return false;
            if (W->wlSurface()->small() && !W->wlSurface()->m_fillIgnoreSmall)
                return false;
            if (W->backend().isX11())
                return false; // the original's X11 answer stands

            const auto RES = W->getSolitaryResource();
            if (!RES || !RES->m_current.texture)
                return false;

            const auto SIZE = RES->m_current.size; // surface-local (logical) size
            if (SIZE.x <= 0 || SIZE.y <= 0)
                return false;

            CRegion full{CBox{0, 0, SIZE.x, SIZE.y}};
            CRegion uncovered = full.copy().subtract(RES->m_current.opaque);
            if (!uncovered.empty())
                return false;

            g.fixed++;
            return true;
        } catch (...) {
            return ORIGINAL;
        }
    }
}

bool OpaqueFix::init(std::string& err) {
    void* addr = findFunction("CWindowPresentation6opaque", "Desktop::View::CWindowPresentation::opaque(Render::SWindowRenderPresentation const&) const", err);
    if (!addr)
        return false;
    g.hook = HyprlandAPI::createFunctionHook(g_handle, addr, rc<void*>(&hkOpaque));
    if (!g.hook || !g.hook->hook()) {
        if (g.hook)
            HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
        err    = "could not hook CWindowPresentation::opaque";
        return false;
    }
    return true;
}

void OpaqueFix::shutdown() {
    if (g.hook) {
        HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
    }
}

std::string OpaqueFix::status(bool json) {
    const bool ON = g.hook && g_config.opaqueFix && g_config.opaqueFix->value();
    if (json)
        return std::format(R"({{"hooked":{},"enabled":{},"calls":{},"fixed":{}}})", g.hook != nullptr, ON, g.calls, g.fixed);
    return std::format("opaque fix: {} (fixed {} of {} opaque checks)\n", g.hook ? (ON ? "on" : "off") : "unavailable", g.fixed, g.calls);
}

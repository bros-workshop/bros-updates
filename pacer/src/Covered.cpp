// Covered monitor (`covered_cull`, default off until measured live).
//
// Hyprland 0.57.2 culls what is hidden under an opaque full-screen layer (Zone, Drop In, Peace
// Out...) only partly: a bottom/background layer commit under the overlay (the cursor-fluid
// plasma) queues a pre-blur, which disables culling and forces full damage; and every live-blurred
// window (floating glass) under it punches its area out of the overlay's occlusion. Measured in a
// nested scene (docs/perf/overlays.md in HyprBro): 156-299 ms/s GPU instead of ~14.
//
// A monitor counts as covered for one frame when a mapped top/overlay layer on it
//   - has total alpha 1 and no alpha animation (not fading),
//   - sits exactly on the monitor box (surface logical box == monitor box),
//   - has an opaque region covering its whole surface (surface-local coordinates).
// The state is recomputed in render.pre for that monitor, before Hyprland collects damage.
//
// While covered, and only for the normal monitor render (never screencopy/workspace captures or
// Kickflip faces: those use other scene modes or read-only contexts):
//   - the workspace windows are not rendered at all (renderWorkspaceWindows[Fullscreen] return
//     early), like Hyprland does under a session lock: no live blur, no frame callbacks to hidden
//     clients;
//   - the pre-blur is not queued (PreBlur.cpp asks isCovered()); the blur stays dirty, so the first
//     uncovered frame does Hyprland's full re-blur.
// When the overlay goes away its unmap/commit damages the whole monitor, so the next frame renders
// everything again.

#include "Pacer.hpp"

#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/protocols/LayerShell.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/scene/SceneSelection.hpp>

#include <format>
#include <unordered_map>

using namespace Pacer;

namespace {
    using FRenderWs = void (*)(Render::IHyprRenderer*, Render::CRenderContext&, PHLMONITOR, PHLWORKSPACE, const Time::steady_tp&, Render::eSceneMode);

    struct SState {
        CFunctionHook*                              hWs = nullptr, *hWsFs = nullptr;
        std::unordered_map<Monitor::CMonitor*, bool> covered;
        uint64_t                                    coveredFrames = 0, skippedWs = 0, skippedBlurs = 0, transitions = 0;
    } g;

    bool enabled() {
        return g_active && g_config.coveredCull && g_config.coveredCull->value();
    }

    bool layerCovers(const PHLLS& L, const PHLMONITOR& mon) {
        if (!L || !L->mapped())
            return false;
        if (L->alpha().isBeingAnimated() || L->alpha().getTotal() < 1.F)
            return false;
        const auto SHELL = L->m_layerSurface.lock();
        if (!SHELL)
            return false;
        const auto SURF = SHELL->m_surface.lock();
        if (!SURF || !SURF->m_current.texture)
            return false;

        const auto BOX = L->surfaceLogicalBox();
        if (!BOX || BOX->x != mon->m_position.x || BOX->y != mon->m_position.y || BOX->w != mon->m_size.x || BOX->h != mon->m_size.y)
            return false;

        const auto SIZE = SURF->m_current.size;
        if (SIZE.x <= 0 || SIZE.y <= 0)
            return false;
        CRegion full{CBox{0, 0, SIZE.x, SIZE.y}};
        return full.subtract(SURF->m_current.opaque).empty();
    }

    bool normalMonitorRender(Render::CRenderContext& ctx) {
        return ctx.m_mode == Render::RENDER_MODE_NORMAL && !ctx.readOnlyEffects();
    }

    bool skipFor(Render::CRenderContext& ctx, const PHLMONITOR& mon, Render::eSceneMode mode) {
        return enabled() && mode == Render::eSceneMode::MONITOR && mon && normalMonitorRender(ctx) && Covered::isCovered(mon.get());
    }

    void hkWs(Render::IHyprRenderer* self, Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const Time::steady_tp& time, Render::eSceneMode mode) {
        if (skipFor(ctx, mon, mode)) {
            g.skippedWs++;
            return;
        }
        rc<FRenderWs>(g.hWs->m_original)(self, ctx, std::move(mon), std::move(ws), time, mode);
    }

    void hkWsFs(Render::IHyprRenderer* self, Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const Time::steady_tp& time, Render::eSceneMode mode) {
        if (skipFor(ctx, mon, mode)) {
            g.skippedWs++;
            return;
        }
        rc<FRenderWs>(g.hWsFs->m_original)(self, ctx, std::move(mon), std::move(ws), time, mode);
    }

    CFunctionHook* hook(const char* frag, const char* prefix, void* fn, std::string& err) {
        void* addr = findFunction(frag, prefix, err);
        if (!addr)
            return nullptr;
        auto h = HyprlandAPI::createFunctionHook(g_handle, addr, fn);
        if (!h || !h->hook()) {
            if (h)
                HyprlandAPI::removeFunctionHook(g_handle, h);
            err = std::format("could not hook {}", prefix);
            return nullptr;
        }
        return h;
    }
}

bool Covered::isCovered(Monitor::CMonitor* mon) {
    if (!enabled() || !mon)
        return false;
    const auto IT = g.covered.find(mon);
    return IT != g.covered.end() && IT->second;
}

void Covered::noteSkippedBlur() {
    g.skippedBlurs++;
}

void Covered::update(PHLMONITOR mon) {
    if (!mon)
        return;
    bool now = false;
    if (enabled()) {
        for (const size_t LEVEL : {size_t{2} /* top */, size_t{3} /* overlay */}) {
            for (const auto& ref : mon->m_layerSurfaceLayers[LEVEL]) {
                if (layerCovers(ref.lock(), mon)) {
                    now = true;
                    break;
                }
            }
            if (now)
                break;
        }
    }
    bool& was = g.covered[mon.get()];
    if (was != now)
        g.transitions++;
    was = now;
    if (now)
        g.coveredFrames++;
}

void Covered::reset() {
    g.covered.clear();
}

bool Covered::init(std::string& err) {
    g.hWs = hook("IHyprRenderer22renderWorkspaceWindows",
                 "Render::IHyprRenderer::renderWorkspaceWindows(Render::CRenderContext&, Hyprutils::Memory::CSharedPointer<Monitor::CMonitor>, "
                 "Hyprutils::Memory::CSharedPointer<Workspace::CHLWorkspace>, std::chrono::time_point<std::chrono::_V2::steady_clock, std::chrono::duration<long, "
                 "std::ratio<1l, 1000000000l> > > const&, Render::eSceneMode)",
                 rc<void*>(&hkWs), err);
    if (!g.hWs)
        return false;
    g.hWsFs = hook("IHyprRenderer32renderWorkspaceWindowsFullscreen",
                   "Render::IHyprRenderer::renderWorkspaceWindowsFullscreen(Render::CRenderContext&, Hyprutils::Memory::CSharedPointer<Monitor::CMonitor>, "
                   "Hyprutils::Memory::CSharedPointer<Workspace::CHLWorkspace>, std::chrono::time_point<std::chrono::_V2::steady_clock, std::chrono::duration<long, "
                   "std::ratio<1l, 1000000000l> > > const&, Render::eSceneMode)",
                   rc<void*>(&hkWsFs), err);
    if (!g.hWsFs) {
        shutdown();
        return false;
    }
    return true;
}

void Covered::shutdown() {
    for (auto** h : {&g.hWs, &g.hWsFs}) {
        if (*h) {
            HyprlandAPI::removeFunctionHook(g_handle, *h);
            *h = nullptr;
        }
    }
    g.covered.clear();
}

std::string Covered::status(bool json) {
    const bool ON = g.hWs && g.hWsFs && g_config.coveredCull && g_config.coveredCull->value();
    size_t     now = 0;
    for (const auto& [m, c] : g.covered)
        now += c;
    if (json)
        return std::format(R"({{"hooked":{},"enabled":{},"covered_now":{},"covered_frames":{},"skipped_workspaces":{},"skipped_preblurs":{},"transitions":{}}})",
                           g.hWs != nullptr, ON, now, g.coveredFrames, g.skippedWs, g.skippedBlurs, g.transitions);
    return std::format("covered cull: {} (covered monitors now {}, covered frames {}, skipped workspace renders {}, skipped pre-blurs {}, transitions {})\n",
                       g.hWs ? (ON ? "on" : "off") : "unavailable", now, g.coveredFrames, g.skippedWs, g.skippedBlurs, g.transitions);
}

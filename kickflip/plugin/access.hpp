// The few parts of Hyprland's renderer kickflip draws with, and its touchpad gestures.
//
// Halfpipe offers them by name (Render::CHalfpipeScene). Stock Hyprland 0.57 keeps them protected or private:
// the rest of this file and access.cpp are only for it.
//
// No `#define private public`: access.cpp captures pointers-to-member through explicit template
// instantiation, which may name private members ([temp.spec.general]/6). Class layouts and access
// specifiers stay exactly as Hyprland was compiled. Every member is referenced at link time, so a
// Hyprland that lacks one makes dlopen fail cleanly (-z now) instead of crashing later.
#pragma once

#include "globals.hpp"

#include <hyprland/src/desktop/state/Fadeout.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/scene/SceneSelection.hpp>
#include <hyprland/src/managers/input/trackpad/TrackpadGestures.hpp>
#if __has_include(<hyprland/src/plugins/Halfpipe.hpp>)
#include <hyprland/src/plugins/Halfpipe.hpp>
#include <hyprland/src/plugins/HalfpipeScene.hpp>
#endif

#ifdef HALFPIPE_CALL_POINTS
namespace kickflip {
    using access = Render::CHalfpipeScene;
}
#else
// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::access {

    using Render::CRenderContext;
    using Render::eSceneMode;
    using Render::IHyprRenderer;
    using Time::steady_tp;

    // ---- IHyprRenderer (protected / private) -------------------------------------------------------
    bool beginRender(PHLMONITOR mon, CRegion& damage, Render::eRenderMode mode, SP<Render::IFramebuffer> fb, bool simple, const Render::SRenderOptions& options);
    void renderMonitorBackground(CRenderContext& ctx, PHLMONITOR mon, const steady_tp& now, PHLWORKSPACE ws, eSceneMode mode);
    void renderLayer(CRenderContext& ctx, PHLLS ls, PHLMONITOR mon, const steady_tp& now, bool popups, bool lockscreen, bool workspaceScene);
    void renderWorkspaceWindows(CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const steady_tp& now, eSceneMode mode);
    void renderWorkspaceWindowsFullscreen(CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const steady_tp& now, eSceneMode mode);
    void renderFadeouts(CRenderContext& ctx, PHLMONITOR mon, Desktop::eFadeoutPlane plane, PHLWORKSPACE ws, eSceneMode mode);
    void renderWindow(CRenderContext& ctx, PHLWINDOW w, PHLMONITOR mon, const Render::SWindowRenderPresentation& pres, const steady_tp& now, bool decorate,
                      Render::eRenderPassMode pass);
    void renderDragIcon(CRenderContext& ctx, PHLMONITOR mon, const steady_tp& now);

    // address of the hooked function: IHyprRenderer::renderWorkspace(ctx, PHLMONITOR, PHLWORKSPACE, now, CBox)
    void* renderWorkspaceAddress();
    void* renderMonitorBackgroundAddress(); // walls hook (round 3)
    using FRenderWorkspace = void (*)(IHyprRenderer*, CRenderContext&, PHLMONITOR, PHLWORKSPACE, const steady_tp&, const CBox&);

    // ---- CTrackpadGestures (private) ----------------------------------------------------------------
    // Calls fn(UP<ITrackpadGesture>& slot, eTrackpadGestureDirection configuredDirection) for every
    // registered gesture, and for the active one if it is no longer in the list (config reload mid-swipe).
    void forEachGestureSlot(const std::function<void(UP<ITrackpadGesture>& slot, eTrackpadGestureDirection dir)>& fn);
}

#pragma GCC visibility pop
#endif

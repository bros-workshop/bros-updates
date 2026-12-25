#include "access.hpp"

#ifndef HALFPIPE_CALL_POINTS
#include <cstring>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace {
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wnon-template-friend"
    // Explicit instantiation defines stolen(Tag) as a friend returning the member pointer. Everything is in
    // an anonymous namespace: one definition per tag, nothing leaks out of this translation unit.
    template <typename Tag, typename Tag::type Member>
    struct SSteal {
        friend typename Tag::type stolen(Tag) {
            return Member;
        }
    };
    // Same, for members whose type names a private nested type (CTrackpadGestures::SGestureData): the type
    // is deduced inside the explicit instantiation, where access checks do not apply.
    template <typename Tag, auto Member>
    struct SStealAuto {
        friend auto stolenAuto(Tag) {
            return Member;
        }
    };
#pragma GCC diagnostic pop

#define KF_STEAL(TAG, CLASS, TYPE, MEMBER)                                                                                                                                      \
    struct TAG {                                                                                                                                                                \
        using type = TYPE CLASS::*;                                                                                                                                             \
        friend type stolen(TAG);                                                                                                                                                \
    };                                                                                                                                                                          \
    template struct SSteal<TAG, &CLASS::MEMBER>

#define KF_STEAL_AUTO(TAG, CLASS, MEMBER)                                                                                                                                       \
    struct TAG {                                                                                                                                                                \
        friend auto stolenAuto(TAG);                                                                                                                                            \
    };                                                                                                                                                                          \
    template struct SStealAuto<TAG, &CLASS::MEMBER>

    using namespace Render;
    using Time::steady_tp;

    using FBeginRender       = bool(PHLMONITOR, CRegion&, eRenderMode, SP<IHLBuffer>, SP<IFramebuffer>, bool, const SRenderOptions&,
                              std::optional<Monitor::CDamageRing::CTransaction>*);
    using FMonitorBackground = void(CRenderContext&, PHLMONITOR, const steady_tp&, PHLWORKSPACE, eSceneMode);
    using FRenderLayer       = void(CRenderContext&, PHLLS, PHLMONITOR, const steady_tp&, bool, bool, bool);
    using FWorkspaceWindows  = void(CRenderContext&, PHLMONITOR, PHLWORKSPACE, const steady_tp&, eSceneMode);
    using FFadeouts          = void(CRenderContext&, PHLMONITOR, Desktop::eFadeoutPlane, PHLWORKSPACE, eSceneMode);
    using FRenderWindow      = void(CRenderContext&, PHLWINDOW, PHLMONITOR, const SWindowRenderPresentation&, const steady_tp&, bool, eRenderPassMode, bool, bool);
    using FDragIcon          = void(CRenderContext&, PHLMONITOR, const steady_tp&);
    using FWorkspace5        = void(CRenderContext&, PHLMONITOR, PHLWORKSPACE, const steady_tp&, const CBox&);

    KF_STEAL(TBeginRender, IHyprRenderer, FBeginRender, beginRender);
    KF_STEAL(TMonitorBackground, IHyprRenderer, FMonitorBackground, renderMonitorBackground);
    KF_STEAL(TRenderLayer, IHyprRenderer, FRenderLayer, renderLayer);
    KF_STEAL(TWorkspaceWindows, IHyprRenderer, FWorkspaceWindows, renderWorkspaceWindows);
    KF_STEAL(TWorkspaceWindowsFS, IHyprRenderer, FWorkspaceWindows, renderWorkspaceWindowsFullscreen);
    KF_STEAL(TFadeouts, IHyprRenderer, FFadeouts, renderFadeouts);
    KF_STEAL(TRenderWindow, IHyprRenderer, FRenderWindow, renderWindow);
    KF_STEAL(TDragIcon, IHyprRenderer, FDragIcon, renderDragIcon);
    KF_STEAL(TWorkspace5, IHyprRenderer, FWorkspace5, renderWorkspace);

    KF_STEAL_AUTO(TGestures, CTrackpadGestures, m_gestures);
    KF_STEAL_AUTO(TActiveGesture, CTrackpadGestures, m_activeGesture);

#undef KF_STEAL
#undef KF_STEAL_AUTO

    IHyprRenderer* R() {
        return g_pHyprRenderer.get();
    }
}

namespace kickflip::access {

    bool beginRender(PHLMONITOR mon, CRegion& damage, Render::eRenderMode mode, SP<Render::IFramebuffer> fb, bool simple, const Render::SRenderOptions& options) {
        return (R()->*stolen(TBeginRender{}))(mon, damage, mode, nullptr, fb, simple, options, nullptr);
    }

    void renderMonitorBackground(CRenderContext& ctx, PHLMONITOR mon, const steady_tp& now, PHLWORKSPACE ws, eSceneMode mode) {
        (R()->*stolen(TMonitorBackground{}))(ctx, mon, now, ws, mode);
    }

    void renderLayer(CRenderContext& ctx, PHLLS ls, PHLMONITOR mon, const steady_tp& now, bool popups, bool lockscreen, bool workspaceScene) {
        (R()->*stolen(TRenderLayer{}))(ctx, ls, mon, now, popups, lockscreen, workspaceScene);
    }

    void renderWorkspaceWindows(CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const steady_tp& now, eSceneMode mode) {
        (R()->*stolen(TWorkspaceWindows{}))(ctx, mon, ws, now, mode);
    }

    void renderWorkspaceWindowsFullscreen(CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const steady_tp& now, eSceneMode mode) {
        (R()->*stolen(TWorkspaceWindowsFS{}))(ctx, mon, ws, now, mode);
    }

    void renderFadeouts(CRenderContext& ctx, PHLMONITOR mon, Desktop::eFadeoutPlane plane, PHLWORKSPACE ws, eSceneMode mode) {
        (R()->*stolen(TFadeouts{}))(ctx, mon, plane, ws, mode);
    }

    void renderWindow(CRenderContext& ctx, PHLWINDOW w, PHLMONITOR mon, const Render::SWindowRenderPresentation& pres, const steady_tp& now, bool decorate,
                      Render::eRenderPassMode pass) {
        (R()->*stolen(TRenderWindow{}))(ctx, w, mon, pres, now, decorate, pass, false, false);
    }

    void renderDragIcon(CRenderContext& ctx, PHLMONITOR mon, const steady_tp& now) {
        (R()->*stolen(TDragIcon{}))(ctx, mon, now);
    }

    void* renderWorkspaceAddress() {
        // Itanium C++ ABI: a pointer to a NON-virtual member function is {function address, this-adjust 0}.
        // renderWorkspace is not virtual, so the first word is the real entry point.
        const auto MP = stolen(TWorkspace5{});
        static_assert(sizeof(MP) == 2 * sizeof(void*));
        struct {
            uintptr_t ptr;
            ptrdiff_t adj;
        } raw{};
        std::memcpy(&raw, &MP, sizeof(raw));
        if (raw.ptr & 1 || raw.adj != 0) // virtual or adjusted: not what we expect, refuse
            return nullptr;
        return reinterpret_cast<void*>(raw.ptr);
    }

    void* renderMonitorBackgroundAddress() {
        const auto MP = stolen(TMonitorBackground{});
        static_assert(sizeof(MP) == 2 * sizeof(void*));
        struct {
            uintptr_t ptr;
            ptrdiff_t adj;
        } raw{};
        std::memcpy(&raw, &MP, sizeof(raw));
        if (raw.ptr & 1 || raw.adj != 0) // virtual or adjusted: refuse (walls then stays off)
            return nullptr;
        return reinterpret_cast<void*>(raw.ptr);
    }

    void forEachGestureSlot(const std::function<void(UP<ITrackpadGesture>& slot, eTrackpadGestureDirection dir)>& fn) {
        if (!g_pTrackpadGestures)
            return;
        auto& list   = g_pTrackpadGestures.get()->*stolenAuto(TGestures{});
        auto& active = g_pTrackpadGestures.get()->*stolenAuto(TActiveGesture{});
        bool  activeSeen = false;
        for (auto& g : list) {
            if (!g)
                continue;
            if (active && g == active)
                activeSeen = true;
            fn(g->gesture, g->direction);
        }
        if (active && !activeSeen)
            fn(active->gesture, active->direction);
    }
}

#pragma GCC visibility pop
#endif

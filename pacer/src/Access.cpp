#include "Access.hpp"

namespace {
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wnon-template-friend"
    // The explicit instantiations below define stolen(Tag) as a friend that returns the
    // member pointer. Everything lives in an anonymous namespace, so there is exactly one
    // definition per tag and nothing leaks out of this translation unit.
    template <typename Tag, typename Tag::type Member>
    struct SSteal {
        friend typename Tag::type stolen(Tag) {
            return Member;
        }
    };
#pragma GCC diagnostic pop

#define PACER_STEAL(TAG, CLASS, TYPE, MEMBER)                                                                                                                                   \
    struct TAG {                                                                                                                                                                \
        using type = TYPE CLASS::*;                                                                                                                                             \
        friend type stolen(TAG);                                                                                                                                                \
    };                                                                                                                                                                          \
    template struct SSteal<TAG, &CLASS::MEMBER>

    using FNoBorders = bool();
    using FBoxGlobal  = CBox();
    using FBoxGlobalP = CBox(const Render::SWindowRenderPresentation&);

    PACER_STEAL(TBorderGradient, CHyprBorderDecoration, CAnimatedDecorationGradient, m_gradient);
    PACER_STEAL(TShadowGradient, CHyprDropShadowDecoration, CAnimatedDecorationGradient, m_gradient);
    PACER_STEAL(TShadowWindow, CHyprDropShadowDecoration, PHLWINDOWREF, m_window);
    PACER_STEAL(TGlowGradient, CHyprInnerGlowDecoration, CAnimatedDecorationGradient, m_gradient);
    PACER_STEAL(TGlowWindow, CHyprInnerGlowDecoration, PHLWINDOWREF, m_window);
    PACER_STEAL(TBorderNoBorders, CHyprBorderDecoration, FNoBorders, doesntWantBorders);
    PACER_STEAL(TBorderBoxGlobal, CHyprBorderDecoration, FBoxGlobal, assignedBoxGlobal);
    PACER_STEAL(TBorderWindow, CHyprBorderDecoration, PHLWINDOWREF, m_window);
    PACER_STEAL(TBorderBoxGlobalP, CHyprBorderDecoration, FBoxGlobalP, assignedBoxGlobal);
    PACER_STEAL(TGradCurrent, CAnimatedDecorationGradient, Config::CGradientValueData, m_current);
    PACER_STEAL(TGradPrevious, CAnimatedDecorationGradient, Config::CGradientValueData, m_previous);
    PACER_STEAL(TGradAngle, CAnimatedDecorationGradient, PHLANIMVAR<float>, m_angleProgress);
    PACER_STEAL(TPresBorder, Desktop::View::CWindowPresentation, SP<CHyprBorderDecoration>, m_borderDecoration);
    PACER_STEAL(TSchedMonitor, Monitor::CMonitorFrameScheduler, PHLMONITORREF, m_monitor);

#undef PACER_STEAL
}

CAnimatedDecorationGradient& Pacer::Access::gradient(CHyprBorderDecoration& deco) {
    return deco.*stolen(TBorderGradient{});
}

CAnimatedDecorationGradient& Pacer::Access::gradient(CHyprDropShadowDecoration& deco) {
    return deco.*stolen(TShadowGradient{});
}

CAnimatedDecorationGradient& Pacer::Access::gradient(CHyprInnerGlowDecoration& deco) {
    return deco.*stolen(TGlowGradient{});
}

PHLWINDOWREF& Pacer::Access::window(CHyprDropShadowDecoration& deco) {
    return deco.*stolen(TShadowWindow{});
}

PHLWINDOWREF& Pacer::Access::window(CHyprInnerGlowDecoration& deco) {
    return deco.*stolen(TGlowWindow{});
}

CBox Pacer::Access::assignedBoxGlobal(CHyprBorderDecoration& deco) {
    return (deco.*stolen(TBorderBoxGlobal{}))();
}

CBox Pacer::Access::assignedBoxGlobal(CHyprBorderDecoration& deco, const Render::SWindowRenderPresentation& presentation) {
    return (deco.*stolen(TBorderBoxGlobalP{}))(presentation);
}

PHLWINDOWREF& Pacer::Access::window(CHyprBorderDecoration& deco) {
    return deco.*stolen(TBorderWindow{});
}

bool Pacer::Access::doesntWantBorders(CHyprBorderDecoration& deco) {
    return (deco.*stolen(TBorderNoBorders{}))();
}

Config::CGradientValueData& Pacer::Access::current(CAnimatedDecorationGradient& grad) {
    return grad.*stolen(TGradCurrent{});
}

Config::CGradientValueData& Pacer::Access::previous(CAnimatedDecorationGradient& grad) {
    return grad.*stolen(TGradPrevious{});
}

PHLANIMVAR<float>& Pacer::Access::angleProgress(CAnimatedDecorationGradient& grad) {
    return grad.*stolen(TGradAngle{});
}

SP<CHyprBorderDecoration>& Pacer::Access::border(Desktop::View::CWindowPresentation& presentation) {
    return presentation.*stolen(TPresBorder{});
}

PHLMONITORREF& Pacer::Access::monitor(Monitor::CMonitorFrameScheduler& scheduler) {
    return scheduler.*stolen(TSchedMonitor{});
}

#pragma once

// Typed access to the few private Hyprland members hypr-pacer needs.
//
// This does NOT use `#define private public`. Access.cpp captures pointers-to-member
// through explicit template instantiation, which C++ allows to name private members
// ([temp.spec.general]/6). Class layouts and access specifiers stay exactly as the
// Hyprland build saw them.

#include <hyprland/src/render/decorations/CHyprBorderDecoration.hpp>
#include <hyprland/src/render/decorations/CHyprDropShadowDecoration.hpp>
#include <hyprland/src/render/decorations/CHyprInnerGlowDecoration.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/output/MonitorFrameScheduler.hpp>

namespace Pacer::Access {
    // CHyprBorderDecoration::m_gradient
    CAnimatedDecorationGradient& gradient(CHyprBorderDecoration& deco);
    // the same members of the shadow and the inner glow
    CAnimatedDecorationGradient& gradient(CHyprDropShadowDecoration& deco);
    CAnimatedDecorationGradient& gradient(CHyprInnerGlowDecoration& deco);
    PHLWINDOWREF&                window(CHyprDropShadowDecoration& deco);
    PHLWINDOWREF&                window(CHyprInnerGlowDecoration& deco);

    // CHyprBorderDecoration::assignedBoxGlobal() (private; the border's outer box, global logical coords)
    CBox assignedBoxGlobal(CHyprBorderDecoration& deco);
    // ... the overload draw() uses, for a given render presentation
    CBox assignedBoxGlobal(CHyprBorderDecoration& deco, const Render::SWindowRenderPresentation& presentation);

    // CHyprBorderDecoration::m_window (the window draw() takes rounding from)
    PHLWINDOWREF& window(CHyprBorderDecoration& deco);

    // CHyprBorderDecoration::doesntWantBorders() (private member function)
    bool doesntWantBorders(CHyprBorderDecoration& deco);

    // CAnimatedDecorationGradient::m_current / m_previous / m_angleProgress
    Config::CGradientValueData& current(CAnimatedDecorationGradient& grad);
    Config::CGradientValueData& previous(CAnimatedDecorationGradient& grad);
    PHLANIMVAR<float>&          angleProgress(CAnimatedDecorationGradient& grad);

    // Desktop::View::CWindowPresentation::m_borderDecoration (the built-in border, never removed)
    SP<CHyprBorderDecoration>& border(Desktop::View::CWindowPresentation& presentation);

    // Monitor::CMonitorFrameScheduler::m_monitor
    PHLMONITORREF& monitor(Monitor::CMonitorFrameScheduler& scheduler);
}

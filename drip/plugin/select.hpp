// Which effect (if any) a window gets when it opens / closes: config defaults, `random` with weights, per-app
// rules, built-in exclusions. Pure decision code: no GL, no side effects except one log line per decision.
#pragma once

#include "globals.hpp"

#include <hyprland/src/desktop/DesktopTypes.hpp>

#include "../effect/Effects.hpp"

#include <optional>

DRIP_NS_BEGIN

    struct SChoice {
        drip::Kind  kind     = drip::Kind::NONE;
        float       duration = 0.F;  // seconds (already scaled by quality)
        bool        shatterReducedMotion = false;
        std::string why;             // when kind == NONE: the reason (logged at DEBUG)
    };

    // Called at window.openLate (after Hyprland applied its windowsIn animation).
    SChoice chooseOpen(const PHLWINDOW& window);
    // Called when Hyprland makes the window's fadeout. The close path checks plane/snapshot itself.
    SChoice chooseClose(const PHLWINDOW& window, bool probe = false);

    void initializeSelection();
    void rememberEffect(bool open, drip::Kind kind);

    // The seed of one eclipse. It ends (or begins) in the corner nearest the pointer, given as 0..1 across the window,
    // and nobody turns up twice in a row. A steady one is always the same.
    float pickEclipse(bool open, std::optional<Vector2D> pointer);

    // Seconds for kind k: per-app override > plugin:drip:*_duration > the effect's own; chill (quality < 1)
    // shortens drop-ins a little.
    float durationFor(drip::Kind k, float overrideSeconds);

DRIP_NS_END

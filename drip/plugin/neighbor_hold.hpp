// Neighbor hold: when a tiled window starts burning, Hyprland has already re-tiled its neighbors and
// their slide into the freed space has just begun. We re-time those slides on a "hold, then glide"
// curve so they don't rush over the fire, and restore each window's own animation config afterwards.
#pragma once

#include "globals.hpp"

#include <hyprland/src/desktop/DesktopTypes.hpp>

DRIP_NS_BEGIN namespace hold {

    // Right after a burn was adopted. seconds = total length of the neighbors' slide (0 = off).
    void onBurnStarted(const PHLWINDOW& closing, const PHLWORKSPACE& workspace, float seconds);

    // Restore windows whose held slide has finished. Cheap; call regularly (render.pre / timer).
    void tick();

    // Put every window's own animation config back right now (plugin unload / going inert).
    void restoreAll();

    // Config reload rebuilt the animation tree: forget our curve so it is re-registered on next use.
    void onConfigReloaded();
} DRIP_NS_END

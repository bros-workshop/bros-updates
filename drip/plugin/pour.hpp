// Where Pour's light comes from, and where Nightcap's goes back to.
#pragma once

#include "globals.hpp"

#include <hyprland/src/desktop/DesktopTypes.hpp>
#include <hyprland/src/helpers/math/Math.hpp>

#include <random>

DRIP_NS_BEGIN namespace pour {

    // In window uv. A Deck can say where the light in its picture is (plugin:drip:pour_spots); a window next to it
    // is lit from that side. Without one it comes up from below, and goes back to `hand`, or out over the top.
    Vector2D spot(bool closing, const PHLMONITOR& monitor, const PHLWORKSPACE& workspace, const CBox& window, float seed, const Vector2D* hand = nullptr);

    // This seed, or another one if it would come the same way as the last time.
    float fresh(bool closing, float seed, std::mt19937& rng);

} DRIP_NS_END

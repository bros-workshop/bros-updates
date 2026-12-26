#include "pour.hpp"
#include "close_manager.hpp"
#include "config.hpp"
#include "fx.hpp"
#include "open_manager.hpp"
#include "../effect/Pour.hpp"

#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <sstream>
#include <vector>

DRIP_NS_BEGIN namespace pour {

    namespace {
        // Four numbers for each picture of the Deck's set: from x y, to x y, 0..1 across the picture.
        const std::vector<std::array<double, 4>>& spots() {
            static std::string                        source;
            static std::vector<std::array<double, 4>> list;
            if (const auto now = config::pourSpots(); now != source) {
                source = now;
                list.clear();
                std::istringstream   in(now);
                std::array<double, 4> s;
                while (in >> s[0] >> s[1] >> s[2] >> s[3])
                    list.push_back(s);
            }
            return list;
        }
    }

    Vector2D spot(bool closing, const PHLMONITOR& monitor, const PHLWORKSPACE& workspace, const CBox& window, float seed, const Vector2D* hand) {
        if (window.w < 1 || window.h < 1)
            return {.5, .5};
        // Never further off than the folds can swing (drip::effectMargins).
        const double reach = .30 * std::min(window.w, window.h);
        auto         near  = [&](Vector2D p) {
            return Vector2D{std::clamp((p.x - window.x) / window.w, -reach / window.w, 1.0 + reach / window.w),
                            std::clamp((p.y - window.y) / window.h, -reach / window.h, 1.0 + reach / window.h)};
        };
        const auto& all = spots();
        const auto  number = workspace ? workspace->numberedID() : std::nullopt;
        if (!all.empty() && monitor && number && *number > 0) {
            const auto& s = all[size_t(*number - 1) % all.size()];
            // The picture is 16:9 and fills the screen, cut at whichever side is too long.
            const Vector2D size = monitor->m_size, pic = size.x * 9.0 > size.y * 16.0 ? Vector2D{size.x, size.x * 9.0 / 16.0} : Vector2D{size.y * 16.0 / 9.0, size.y};
            const Vector2D at{s[closing ? 2 : 0] - .5, s[closing ? 3 : 1] - .5};
            return near(monitor->m_position + size / 2.0 + Vector2D{at.x * pic.x, at.y * pic.y});
        }
        if (hand)
            return *hand;
        const double across = std::fmod(seed * 57.31, 1.0);
        return {.12 + .76 * across, closing ? .10 : .88};
    }

    float fresh(bool closing, float seed, std::mt19937& rng) {
        static int last[2] = {-1, -1};
        for (int i = 0; i < 24 && config::debugSeed() < 0.F && drip::pourWay(seed) == last[closing]; ++i)
            seed = std::uniform_real_distribution<float>(0.F, .99999F)(rng);
        last[closing] = drip::pourWay(seed);
        return seed;
    }

} DRIP_NS_END

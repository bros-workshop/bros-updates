#include "select.hpp"
#include "config.hpp"
#include "../effect/Eclipse.hpp"

#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowBackend.hpp>
#include <hyprland/src/desktop/view/window/WindowMetadata.hpp>
#include <hyprland/src/desktop/rule/windowRule/WindowRuleApplicator.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <algorithm>
#include <random>

DRIP_NS_BEGIN

    namespace {
        std::mt19937 g_rng;
        drip::Kind g_previousOpen = drip::Kind::NONE, g_previousClose = drip::Kind::NONE;

        drip::Kind resolve(const config::SEffectSelection& selection, bool open, bool probe) {
            const auto& pool = selection.legacyRandom ? (open ? config::randomOpen() : config::randomClose()) : selection.pool;
            if (pool.empty())
                return drip::Kind::NONE;
            if (probe || pool.size() == 1)
                return pool.front().kind;
            return config::pickEffect(pool, open ? g_previousOpen : g_previousClose, std::uniform_real_distribution<double>(0., 1.)(g_rng));
        }

        SChoice no(std::string why) {
            return SChoice{.kind = drip::Kind::NONE, .duration = 0.F, .why = std::move(why)};
        }

        // Shared exclusions for both directions. Empty string = allowed.
        std::string commonExclusion(const PHLWINDOW& w, bool shatterReducedMotion = false) {
            if (!config::enabled() && !shatterReducedMotion)
                return "plugin:drip:enabled is off";
            if (w->backend().traits().overrideRedirect)
                return "X11 override-redirect (menu/tooltip)";
            if (w->m_ruleApplicator && w->m_ruleApplicator->noAnim().valueOrDefault())
                return "noanim window rule";
            const auto& META = w->metadata();
            if (config::excluded(META.appID(), META.title()))
                return "excluded by plugin:drip:exclude_class/exclude_title";
            const Vector2D SIZE = w->size(Desktop::View::IGeometric::GEOMETRIC_GOAL);
            const int      MIN  = config::minSize();
            if (!(SIZE.x >= 1 && SIZE.y >= 1) || SIZE.x < MIN || SIZE.y < MIN)
                return "smaller than plugin:drip:min_size";
            return {};
        }
    }

    void initializeSelection() {
        g_rng.seed(std::random_device{}());
        g_previousOpen = g_previousClose = drip::Kind::NONE;
    }

    void rememberEffect(bool open, drip::Kind kind) {
        (open ? g_previousOpen : g_previousClose) = kind;
    }

    float pickEclipse(bool open, std::optional<Vector2D> pointer) {
        static drip::Guest last[2] = {drip::Guest::NONE, drip::Guest::NONE};
        if (const float SEED = config::debugSeed(); SEED >= 0.F)
            return SEED;
        if (config::steadyEclipse())
            return drip::steadyEclipseSeed;
        float seed = 0.F;
        for (int i = 0; i < 64; ++i) {
            seed = std::uniform_real_distribution<float>(0.F, .99999F)(g_rng);
            const auto GUEST = drip::eclipseGuest(seed);
            if ((!pointer || drip::eclipseCorner(seed) == drip::nearestCorner(pointer->x, pointer->y)) && (GUEST == drip::Guest::NONE || GUEST != last[open]))
                break;
        }
        last[open] = drip::eclipseGuest(seed);
        return seed;
    }

    float durationFor(drip::Kind k, float overrideSeconds) {
        float d = overrideSeconds > 0.F ? overrideSeconds : (drip::isOpenKind(k) ? config::openDuration() : config::closeDuration());
        if (!(d > 0.F))
            d = drip::defaultDuration(k, k == drip::Kind::UNRAVEL ? config::plainKnit() : config::neat());
        // chill: drop-ins a bit shorter (the burn keeps its timing: it is the user-approved look)
        const float Q = config::quality();
        if (Q < 0.99F && k != drip::Kind::BURN)
            d *= 0.75F + 0.25F * Q;
        return std::clamp(d, 0.15F, 10.F);
    }

    SChoice chooseOpen(const PHLWINDOW& w) {
        if (!w || !w->mapped())
            return no("not mapped");
        if (auto why = commonExclusion(w); !why.empty())
            return no(why);
        if (w->m_ruleApplicator && w->m_ruleApplicator->animationStyle().valueOrDefault().starts_with("glide"))
            return no("coming back into its place after a restart");
        if (w->backend().traits().suggestsNoBorder)
            return no("popup-like X11 window");
        if (w->isHidden())
            return no("hidden window");
        if (!w->m_workspace || !w->m_workspace->visible())
            return no("opened on an invisible workspace");
        if (!config::openFullscreen() && Fullscreen::controller() && Fullscreen::controller()->isFullscreen(w))
            return no("opened fullscreen (plugin:drip:open_fullscreen is off)");

        const auto& META = w->metadata();
        const auto* rule = config::ruleFor(META.appID(), META.title());
        if (rule && rule->none)
            return no("per-app rule: none");
        const auto& selection = rule && rule->open ? *rule->open : config::selection(true);
        const auto kind = resolve(selection, true, false);
        const float dur = rule ? rule->openDuration : 0.F;
        if (kind == drip::Kind::NONE)
            return no("open effect is none");
        return SChoice{.kind = kind, .duration = durationFor(kind, dur), .why = {}};
    }

    SChoice chooseClose(const PHLWINDOW& w, bool probe) {
        if (!w)
            return no("no window");
        const bool reduced = config::shatterReducedMotion();
        if (auto why = commonExclusion(w, reduced); !why.empty())
            return no(why);

        const auto& META = w->metadata();
        const auto* rule = config::ruleFor(META.appID(), META.title());
        if (rule && rule->none)
            return no("per-app rule: none");
        const auto& selection = rule && rule->close ? *rule->close : config::selection(false);
        const auto kind = resolve(selection, false, probe);
        const float dur = rule ? rule->closeDuration : 0.F;
        if (kind == drip::Kind::NONE)
            return no("close effect is none");
        if (reduced && kind != drip::Kind::SHATTER)
            return no("reduced motion uses the compositor for other effects");
        return SChoice{.kind = kind, .duration = reduced ? drip::shatterReducedDuration : durationFor(kind, dur),
                       .shatterReducedMotion = reduced, .why = {}};
    }

DRIP_NS_END

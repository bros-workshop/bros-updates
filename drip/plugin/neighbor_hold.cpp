#include "neighbor_hold.hpp"

#include <hyprland/src/animation/AnimationManager.hpp>
#include <hyprland/src/config/shared/animation/AnimationTree.hpp>
#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>

#include <hyprutils/animation/AnimationConfig.hpp>

#include <chrono>
#include <vector>

DRIP_NS_BEGIN namespace hold {

    namespace {
        using Clock = std::chrono::steady_clock;
        using Cfg   = Hyprutils::Animation::SAnimationPropertyConfig;

        // Slow start, then a smooth glide: barely moves for the first ~third, arrives softly.
        constexpr const char* CURVE = "hyprdripHold";

        struct SHeld {
            PHLWINDOWREF       window;
            bool               size = false; // false: position animation, true: size animation
            WP<Cfg>            previous;     // the window's own config (usually the windowsMove node)
            Clock::time_point  until;
        };

        std::vector<SHeld> g_held;
        SP<Cfg>            g_cfg; // our private config node; windows point at it only while held

        PHLANIMVAR<Vector2D>* animOf(const PHLWINDOW& w, bool size) {
            if (!w)
                return nullptr;
            auto& a = size ? w->sizeAnimation() : w->positionAnimation();
            return a ? &a : nullptr;
        }

        bool ensureCurve() {
            const auto& MGR = Animation::mgr();
            if (!MGR)
                return false;
            if (!MGR->bezierExists(CURVE))
                MGR->addBezierWithName(CURVE, Vector2D{0.55, 0.0}, Vector2D{0.15, 1.0});
            return MGR->bezierExists(CURVE);
        }

        void restore(SHeld& h) {
            const auto W = h.window.lock();
            if (!W)
                return;
            auto* A = animOf(W, h.size);
            if (!A)
                return;
            // only give it back if it still uses our node (someone else may have reassigned it)
            if ((*A)->getConfig().lock() == g_cfg) {
                if (const auto PREV = h.previous.lock(); PREV)
                    (*A)->setConfig(PREV);
                else if (const auto& TREE = Config::animationTree(); TREE)
                    (*A)->setConfig(TREE->getAnimationPropertyConfig("windowsMove"));
            }
        }
    }

    void onBurnStarted(const PHLWINDOW& closing, const PHLWORKSPACE& workspace, float seconds) {
        if (!(seconds > 0.05F) || !workspace)
            return;
        const auto& TREE = Config::animationTree();
        const auto& WS   = Desktop::windowState();
        if (!TREE || !WS || !ensureCurve())
            return;

        const auto MOVE = TREE->getAnimationPropertyConfig("windowsMove");
        const auto EFF  = MOVE ? MOVE->pValues.lock() : nullptr;
        if (!EFF || EFF->internalEnabled == 0)
            return; // the user turned window movement animations off: nothing to hold

        if (!g_cfg)
            g_cfg = makeShared<Cfg>();
        g_cfg->overridden      = true;
        g_cfg->internalBezier  = CURVE;
        g_cfg->internalStyle   = EFF->internalStyle;
        g_cfg->internalSpeed   = seconds * 10.F; // Hyprland animation speed is in deciseconds
        g_cfg->internalEnabled = 1;
        g_cfg->pValues         = g_cfg;
        g_cfg->pParentAnimation.reset();

        const auto UNTIL = Clock::now() + std::chrono::milliseconds((int)(seconds * 1000.F) + 150);
        int        n     = 0;
        for (const auto& w : WS->windows()) {
            if (!w || w == closing || !w->mapped() || w->m_workspace != workspace || w->isFloating())
                continue;
            for (const bool SIZE : {false, true}) {
                auto* A = animOf(w, SIZE);
                if (!A || !(*A)->isBeingAnimated())
                    continue;
                const auto PREV = (*A)->getConfig().lock();
                if (PREV == g_cfg)
                    continue; // already held by an earlier burn: keep its restore entry
                g_held.push_back({.window = w, .size = SIZE, .previous = PREV, .until = UNTIL});
                // restart the slide that just began, from where it is now, on the held curve
                (*A)->setConfig(g_cfg);
                const auto GOAL = (*A)->goal();
                (*A)->setValueAndWarp((*A)->value());
                **A = GOAL;
                n++;
            }
        }
        if (n)
            LOG(Log::DEBUG, "[hypr-drip] holding {} neighbor slide(s) for {:.2f}s", n, seconds);
    }

    void tick() {
        if (g_held.empty())
            return;
        const auto NOW = Clock::now();
        std::erase_if(g_held, [&](SHeld& h) {
            const auto W = h.window.lock();
            if (!W)
                return true;
            auto* A = animOf(W, h.size);
            if (!A)
                return true;
            if (NOW < h.until || (*A)->isBeingAnimated())
                return false; // still sliding on our curve
            restore(h);
            return true;
        });
    }

    void restoreAll() {
        for (auto& h : g_held)
            restore(h);
        g_held.clear();
    }

    void onConfigReloaded() {
        // The tree and curves are rebuilt by the reload; held windows go back to the fresh windowsMove node.
        for (auto& h : g_held)
            h.previous.reset();
        restoreAll();
    }
} DRIP_NS_END

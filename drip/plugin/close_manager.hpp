// Close effects (burn, scatter, glitch-out): adopts closing windows from Hyprland (their snapshot), feeds the
// render pass, damages, cleans up. This is hypr-burn's burn manager, generalized to every close effect.
#pragma once

#include "globals.hpp"
#include "rules.hpp"

#include <hyprland/src/desktop/state/WindowFadeout.hpp>
#include <hyprland/src/render/Renderer.hpp>

#include <array>
#include <chrono>
#include <cstdint>
#include <random>
#include <vector>

#include "../effect/Effects.hpp"

class CEventLoopTimer;

DRIP_NS_BEGIN

    // One window being burned. Created when Hyprland makes the window's fadeout; we take the fadeout
    // *instead of* Hyprland (it never enters Desktop::fadingOutState()), which keeps the snapshot
    // framebuffer alive for as long as we need it, independent of the windowsOut/fadeOut animations.
    struct SBurn {
        uint64_t                    id = 0;
        SP<Desktop::CWindowFadeout> fadeout; // owns the snapshot FB(s); also gives plane/zIndex/source
        PHLMONITORREF               monitor;
        PHLWORKSPACEREF             workspace;
        bool                        hadWorkspace = false;
        Desktop::eFadeoutPlane      plane        = Desktop::FADEOUT_PLANE_WINDOW_TILED;
        Desktop::SFadeoutSource     source;
        int                         zIndex = 0;

        CBox                        burnPx;  // burn rect (window + decorations) in monitor/snapshot px, top-left origin
        CBox                        winPx;   // the window surface alone (for the background blur)
        Vector2D                    monSize; // monitor transformed size at close (== snapshot size)
        float                       monScale = 1.F;
        float                       alpha    = 1.F; // window opacity multiplier at close (Hyprland's fade source alpha)
        float                       dimAround = 0.F;
        bool                        blurBehind = false;
        int                         rounding   = 0;
        float                       roundingPower = 2.F;
        bool                        xray          = false;

        drip::Kind                            kind     = drip::Kind::BURN;
        config::SFire                         fire;
        float                                 seed     = 0.F;
        float                                 duration = 1.8F;
        float                                 slashAngle = .4F;
        int                                   combo = 1;
        Vector2D                              impact = {.47,.46};
        bool                                  plainKnit = false, caught = false, pulled = false; // Unravel
        bool                                  quietSilk = false; // Sleeve
        std::optional<Vector2D>               silkPoint;         // Sleeve: from the window's corner, logical px
        float                                 force = .5F;
        bool                                  shatterReducedMotion = false;
        std::chrono::steady_clock::time_point start;

        CBox        lastDrawnBounds; // px bounds of what we actually drew last (offset/modifs applied)
        bool        dead = false;    // finished or invalid: damage once more and drop at the next sweep
        std::string what;            // "class: title" for logs
    };

    // What one CBurnPassElement needs at draw time (captured when the element is added).
    struct SBurnDrawData {
        uint64_t             burnId = 0;
        SP<Render::IFramebuffer> fb;   // keeps the texture alive until the element is gone
        CBox                 srcPx;    // where the window is inside the snapshot texture (px)
        CBox                 drawPx;   // where to draw it this frame (px, workspace offset applied; render modifs applied at draw)
        Vector2D             texSize;
        drip::Kind           kind     = drip::Kind::BURN;
        config::SFire        fire;
        float                alpha    = 1.F;
        float                progress = 0.F;
        float                time     = 0.F;
        float                seed     = 0.F;
        float                scale    = 1.F;
        float                slashAngle = .4F;
        int                  combo = 1;
        Vector2D             impact = {.47,.46};
        bool                 plainKnit = false, caught = false, pulled = false;
        bool                 quietSilk = false;
        std::optional<Vector2D> silkPoint;
        float                force = .5F;
        bool                 shatterReducedMotion = false;
        std::array<float, 4> frame = {};     // Eclipse: border and shadow around the window inside drawPx (px, left top right bottom)
        float                rounding = 0.F, roundingPower = 2.F;
        bool                 ground = false; // Eclipse: only keep what is behind the window
        CBox                 boundsLogical; // monitor-local logical box for IPassElement::boundingBox
    };

    class CBurnManager {
      public:
        CBurnManager();
        ~CBurnManager();

        // hooks
        bool adopt(const PHLWINDOW& window, const SP<Desktop::CWindowFadeout>& fadeout, float sourceAlpha);
        void addPassElements(Render::CRenderContext& ctx, const PHLMONITOR& monitor, Desktop::eFadeoutPlane plane, const PHLWORKSPACE& workspace, Render::eSceneMode mode);
        void drawBurn(Render::CRenderContext& ctx, const SBurnDrawData& data);

        // events
        void onPointerMove(const Vector2D& position);
        void onWindowClose(const PHLWINDOW& window);
        void onSwipeClose() { m_swiped = std::chrono::steady_clock::now(); }
        void onRenderPre(const PHLMONITOR& monitor); // neighbor-hold tick + sweep (outside the render pass)
        bool visibleOn(const PHLMONITOR& monitor) const;
        void damageOn(const PHLMONITOR& monitor); // a paced step: damage the burns drawn on that monitor
        void onMonitorGone(const PHLMONITOR& monitor);
        void sweep();

        // drop everything (damaging what we drew). Used by goInert() and PLUGIN_EXIT.
        void dropAll(const char* reason);

        // run the timer callback (onTimer) as soon as the event loop gets to it
        void kickTimer();

        size_t count() const {
            return m_burns.size();
        }

      private:
        float progressOf(const SBurn& b, std::chrono::steady_clock::time_point now) const;
        CBox  boundsFor(const SBurn& b, const CBox& boxPx) const;
        void  damageBurn(SBurn& b);
        void  armTimer(bool soon = false);

        struct {
            std::chrono::steady_clock::time_point time;
            Vector2D position;
            Vector2D recentDelta;
        } m_pointer;

        struct {
            PHLWINDOWREF window;
            Vector2D delta, position, size;
        } m_closeInput;
        std::chrono::steady_clock::time_point m_swiped;
        int                  m_lastWay = -1; // Unravel, Sleeve: never the same way twice in a row
        int                  m_lastTrick = -1;

        std::vector<SBurn>   m_burns;
        uint64_t             m_nextId = 1;
        bool                 m_loggedFirstDraw = false;
        unsigned             m_drawnFire = 0;
        std::mt19937         m_rng;
        SP<CEventLoopTimer>  m_timer;
    };

    extern CBurnManager* g_burns;

DRIP_NS_END

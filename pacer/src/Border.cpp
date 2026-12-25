// Border driver: rotates multi-color border gradients at a low, fixed rate.
//
// How it works
//  * A hook on CHyprBorderDecoration::draw adds the current rotation phase to the
//    gradient's angle for the duration of that one draw call and restores it right
//    after. Outside draw(), Hyprland's m_current / m_previous are never modified, so
//    CAnimatedDecorationGradient::setTarget's equality check, focus color fades and
//    config reloads behave exactly as without the plugin. The base angle is always
//    whatever Hyprland currently holds, so a new gradient (focus change, reload, rule)
//    is picked up on its next draw with no detection logic.
//  * The phase is a pure function of time (one revolution per border_period), so it
//    is continuous across focus changes and identical on every window and monitor.
//  * An event-loop timer at border_fps advances the phase and damages only the border
//    rings (CHyprBorderDecoration::damageEntire) of visible windows that have a
//    >= 2 color gradient. The phase only changes together with that full-ring damage,
//    so partial repaints in between (a terminal updating under the ring) reuse the
//    same phase and never show a seam.
//  * A border only counts if Hyprland would actually draw it: not a fullscreen window,
//    not hidden behind one, not a no-border/decorate=false window, on a powered monitor,
//    session not locked. When none is left only the idle-pause deadline remains;
//    focus/workspace/fullscreen/config events wake it immediately.
//  * If the built-in borderangle animation is enabled, Hyprland already rotates the
//    border; the plugin then leaves that window alone instead of rotating twice.

#include "Pacer.hpp"
#include "Access.hpp"

#include <hyprland/src/ipc/s2/S2.hpp>

#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/pass/Pass.hpp>
#include <hyprland/src/render/pass/PassElement.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <dlfcn.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <format>
#include <numbers>

using namespace Pacer;

namespace {
    using FDraw = void (*)(CHyprBorderDecoration*, Render::CRenderContext&, PHLMONITOR, const float&, const Render::SWindowRenderPresentation&);

    constexpr float TAU           = 2.F * std::numbers::pi_v<float>;

    struct SBorderState {
        CFunctionHook*      drawHook = nullptr;
        SP<CEventLoopTimer> timer;
        Time::steady_tp     epoch;

        // read by the draw hook
        float phase    = 0.F;   // radians
        bool  rotating = false; // apply `phase` in draw

        bool  idle = true; // no repeating border tick

        // stats for `hyprctl pacer`
        uint64_t ticks = 0, activeTicks = 0, rotatedDraws = 0;
        size_t   lastRotating = 0, lastBuiltin = 0;
        // idle pause: no input for idle_pause_seconds -> stop advancing (the border holds its angle)
        Time::steady_tp lastInput, pauseStart;
        bool     paused = false;
        uint64_t pauses = 0;
        uint64_t synced = 0;           // advances done inside a frame that rendered anyway
        uint64_t cursorSynced = 0;     // ... of those, inside an animated-cursor tick
        uint64_t cursorDeferred = 0;   // timer wakeups that left the tick to the cursor
        Time::steady_tp lastCursor;    // last cursor image change
        double   cursorInterval = 0;   // seconds between the last two cursor image changes
        Time::steady_tp lastAdvance;
        bool     lastWasSynced = false;
        bool     warnedBuiltin = false;
    } g;

    float wrapAngle(float a) {
        a = std::fmod(a, TAU);
        return a < 0.F ? a + TAU : a;
    }

    bool builtinRotation(CAnimatedDecorationGradient& grad) {
        const auto& ANGLE = Access::angleProgress(grad);
        return ANGLE && ANGLE->enabled();
    }

    // Restores the angles even if the original draw throws.
    struct SAngleRestore {
        Config::CGradientValueData& cur;
        Config::CGradientValueData& prev;
        float                       curBase, prevBase, rotated;
        ~SAngleRestore() {
            // only undo our own write; if something replaced the gradient meanwhile, keep theirs
            if (cur.m_angle == rotated)
                cur.m_angle = curBase;
            if (prev.m_angle == rotated)
                prev.m_angle = prevBase;
        }
    };

    void hkDrawInner(CHyprBorderDecoration* self, Render::CRenderContext& ctx, PHLMONITOR mon, const float& a, const Render::SWindowRenderPresentation& presentation) {
        const auto ORIGINAL = rc<FDraw>(g.drawHook->m_original);

        if (!g_active || !g.rotating) {
            ORIGINAL(self, ctx, std::move(mon), a, presentation);
            return;
        }

        auto& grad = Access::gradient(*self);
        auto& cur  = Access::current(grad);
        auto& prev = Access::previous(grad);

        // `prev` stays multi-color long after a focus fade to a single color has ended. Turning it then would
        // change nothing on screen, but the border would look new in every frame and glass over it would blur again.
        if ((cur.m_colors.size() < 2 && (prev.m_colors.size() < 2 || !grad.renderState().transitioning)) || builtinRotation(grad)) {
            ORIGINAL(self, ctx, std::move(mon), a, presentation);
            return;
        }

        // DPMS wake, unlock and the end of a built-in animation can reveal a
        // gradient without a focus change. Restart when it is actually drawn.
        if (g.idle && !g.paused && cur.m_colors.size() >= 2)
            Border::kick();

        const float   ROTATED = wrapAngle(cur.m_angle + g.phase);
        SAngleRestore restore{.cur = cur, .prev = prev, .curBase = cur.m_angle, .prevBase = prev.m_angle, .rotated = ROTATED};

        // Same rule as CAnimatedDecorationGradient::renderState for rotating gradients:
        // a focus fade blends colors, both ends share the rotated angle.
        cur.m_angle  = ROTATED;
        prev.m_angle = ROTATED;
        g.rotatedDraws++;

        ORIGINAL(self, ctx, std::move(mon), a, presentation);
    }

#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wnon-template-friend"
    // CRenderPass::m_passElements (private, element type private too: deduced, never spelled)
    template <typename Tag, auto Member>
    struct SStealAuto {
        friend auto stolenAuto(Tag) {
            return Member;
        }
    };
#pragma GCC diagnostic pop
    struct TPassElements {
        friend auto stolenAuto(TPassElements);
    };
    template struct SStealAuto<TPassElements, &Render::CRenderPass::m_passElements>;

    // opaque_band: an invisible pass element placed directly below a border element. It draws
    // nothing; its opaqueRegion is the border's straight band, which border.glsl paints with alpha 1
    // (no AA outside the corner zones, see exactDamage). CRenderPass::simplify subtracts opaque
    // regions from the damage of every element below, so the window surface (with its blur
    // sample), shadow, glow, wallpaper and clear no longer draw pixels the border overwrites
    // completely. The border itself is above it and unaffected.
    class CBorderBandOccluder : public IPassElement {
      public:
        CBorderBandOccluder(const CBox& bb, CRegion opaque) : m_bb(bb), m_opaque(std::move(opaque)) {}
        bool needsLiveBlur(Render::CRenderContext&) override {
            return false;
        }
        bool needsPrecomputeBlur(Render::CRenderContext&) override {
            return false;
        }
        const char* passName() override {
            return "CPacerBorderBand";
        }
        ePassElementType type() override {
            return EK_CUSTOM;
        }
        std::optional<CBox> boundingBox(Render::CRenderContext&) override {
            return m_bb;
        }
        CRegion opaqueRegion(Render::CRenderContext&) override {
            return m_opaque;
        }

      private:
        CBox    m_bb;     // monitor-local logical
        CRegion m_opaque; // monitor-local logical, integer rects that simplify() scales + rounds into the band
    };

    uint64_t g_bandOccluders = 0, g_bandSkipped = 0;

    // Largest integer logical rect whose physical image under simplify()'s own conversion
    // (CBox::scale(s).round()) lies inside `phys`. Empty if none.
    CBox logicalInside(const CBox& phys, double s) {
        CBox best;
        double bestArea = 0;
        const double X0 = std::floor(phys.x / s), Y0 = std::floor(phys.y / s), X1 = std::ceil((phys.x + phys.w) / s), Y1 = std::ceil((phys.y + phys.h) / s);
        for (int dx0 = 0; dx0 <= 2; dx0++)
            for (int dy0 = 0; dy0 <= 2; dy0++)
                for (int dx1 = 0; dx1 <= 2; dx1++)
                    for (int dy1 = 0; dy1 <= 2; dy1++) {
                        const double LX = X0 + dx0, LY = Y0 + dy0, LX2 = X1 - dx1, LY2 = Y1 - dy1;
                        if (LX2 <= LX || LY2 <= LY)
                            continue;
                        const CBox P = CBox{LX, LY, LX2 - LX, LY2 - LY}.scale(s).round();
                        if (P.w <= 0 || P.h <= 0 || P.x < phys.x || P.y < phys.y || P.x + P.w > phys.x + phys.w || P.y + P.h > phys.y + phys.h)
                            continue;
                        if (P.w * P.h > bestArea) {
                            bestArea = P.w * P.h;
                            best     = CBox{LX, LY, LX2 - LX, LY2 - LY};
                        }
                    }
        return best;
    }

    bool opaqueColors(const Config::CGradientValueData& g) {
        return std::ranges::all_of(g.m_colors, [](const CHyprColor& c) { return c.a >= 1.0; });
    }

    // after CHyprBorderDecoration::draw appended its CBorderPassElement: put the occluder under it
    void addBandOccluder(CHyprBorderDecoration* self, Render::CRenderContext& ctx, const PHLMONITOR& mon, float a, const Render::SWindowRenderPresentation& presentation,
                         size_t sizeBefore) {
        auto& elems = Render::IHyprRenderer::currentPass(ctx).*stolenAuto(TPassElements{});
        if (elems.size() != sizeBefore + 1 || !elems.back().element || elems.back().element->type() != EK_BORDER)
            return; // the border was not drawn (or something else got appended)

        auto&      grad = Access::gradient(*self);
        const auto W    = Access::window(*self).lock();
        if (!mon || !W || a < 1.F || !opaqueColors(Access::current(grad)) || !opaqueColors(Access::previous(grad)) || mon->m_transform != WL_OUTPUT_TRANSFORM_NORMAL ||
            (ctx.m_data.renderModif.enabled && !ctx.m_data.renderModif.modifs.empty()) || ctx.m_data.clipBox.width != 0 || ctx.m_data.clipBox.height != 0) {
            g_bandSkipped++;
            return;
        }

        const int    BS = self->borderSize();
        const double S  = mon->m_scale;
        const CBox   WB = Access::assignedBoxGlobal(*self, presentation).translate(-mon->m_position + presentation.floatingOffset).expand(-BS).scale(S).round();
        if (BS < 1 || WB.width < 1 || WB.height < 1)
            return;
        const double THICK    = std::round(BS * S);
        const CBox   QUAD     = {WB.x - THICK, WB.y - THICK, WB.width + 2 * THICK, WB.height + 2 * THICK};
        const double ROUNDING = W->presentation().rounding();
        const double CORR     = BS * (M_SQRT2 - 1) * std::max(2.0 - W->presentation().roundingPower(), 0.0);
        const double C        = ROUNDING > 0 ? std::ceil(std::max(ROUNDING * S + THICK, ((ROUNDING + BS) - CORR) * S)) + 2 : 0;
        if (QUAD.w <= 2 * C || QUAD.h <= 2 * C)
            return;

        CRegion opaque;
        for (const CBox& P : {CBox{QUAD.x + C, QUAD.y, QUAD.w - 2 * C, THICK}, CBox{QUAD.x + C, QUAD.y + QUAD.h - THICK, QUAD.w - 2 * C, THICK},
                              CBox{QUAD.x, QUAD.y + C, THICK, QUAD.h - 2 * C}, CBox{QUAD.x + QUAD.w - THICK, QUAD.y + C, THICK, QUAD.h - 2 * C}}) {
            const CBox L = logicalInside(P, S);
            if (L.w > 0 && L.h > 0)
                opaque.add(L);
        }
        if (opaque.empty())
            return;

        typename std::remove_cvref_t<decltype(elems)>::value_type data;
        data.element = makeUnique<CBorderBandOccluder>(CBox{QUAD.x / S, QUAD.y / S, QUAD.w / S, QUAD.h / S}, std::move(opaque));
        elems.insert(elems.end() - 1, std::move(data));
        g_bandOccluders++;
    }

    void hkDraw(CHyprBorderDecoration* self, Render::CRenderContext& ctx, PHLMONITOR mon, const float& a, const Render::SWindowRenderPresentation& presentation) {
        const bool   BAND   = g_active && g_config.opaqueBand && g_config.opaqueBand->value();
        const size_t BEFORE = BAND ? (Render::IHyprRenderer::currentPass(ctx).*stolenAuto(TPassElements{})).size() : 0;
        const float  A      = a;
        const auto   MON    = mon; // hkDrawInner moves `mon` into the original
        hkDrawInner(self, ctx, mon, a, presentation);
        if (BAND)
            addBandOccluder(self, ctx, MON, A, presentation, BEFORE);
    }

    template <typename F>
    void forEachVisibleBorder(F&& fn) {
        for (const auto& w : Desktop::windowState()->windows()) {
            if (!w || !w->mapped() || w->isHidden() || !w->m_workspace || !w->m_workspace->visible())
                continue;

            const auto& BORDER = Access::border(w->presentation());
            if (!BORDER)
                continue;

            fn(w, *BORDER);
        }
    }

    // Would Hyprland draw this border anywhere right now? Same conditions its own
    // CHyprBorderDecoration::draw / damageEntire use, so damage is never sent for a
    // ring nobody can see (and the timer can go idle under a fullscreen game).
    bool borderShown(const PHLWINDOW& w, CHyprBorderDecoration& border) {
        if (Access::doesntWantBorders(border) || border.borderSize() <= 0)
            return false;

        if (Fullscreen::controller()->getFullscreenModes(w).internal == Fullscreen::FSMODE_FULLSCREEN)
            return false;

        for (const auto& m : State::monitorState()->monitors()) {
            if (m && m->m_dpmsStatus && g_pHyprRenderer->shouldRenderWindow(w, m))
                return true;
        }

        return false;
    }

    // The pixels a border rotation changes. CHyprBorderDecoration::damageEntire damages a ring as
    // deep as border + corner radius on every side (rounding 14 with rounding_power 4 is a 28 px
    // radius: a 31 px deep ring, ~14% of a 1080p monitor around a maximized window). Along the
    // straight edges the border only covers its outer borderSize px, so this damages those strips
    // plus the four corner squares, each with damageEntire's own 2 px pad. Everything else under
    // the old ring (window content, blur, shadow, glow) does not change when the gradient turns.
    // Same visibility rules as damageEntire (fullscreen, monitors that don't render the window).
    // Falls back to damageEntire when the box is too small for strips and corners to make sense.
    uint64_t g_tightDamages = 0, g_fullDamages = 0, g_exactDamages = 0;

    // Halfpipe, BrOS's own Hyprland, draws a turn by itself when nothing else changed: only the ring, straight
    // into the output, over a kept copy of what lies under it. It decides per frame and otherwise treats the ring
    // as the same damage. Null on stock Hyprland.
    using FTurnBorder = void (*)(Monitor::CMonitor&, const PHLWINDOW&, const CRegion&, float angle);
    const FTurnBorder g_turnBorder = rc<FTurnBorder>(dlsym(RTLD_DEFAULT, "hyprland_turn_border"));

    // exact_damage: the pixels the border shader can change, in each monitor's physical pixels,
    // computed exactly like CHyprBorderDecoration::draw + CHyprOpenGLImpl::renderBorder do:
    //   windowBox = assignedBoxGlobal (+ floatingOffset) - monitor pos, expand(-borderSize), * scale, round
    //   quad      = windowBox grown by round(borderSize * scale) (= `thick`) on every side
    // border.glsl, outside the corner zones: a fragment is drawn opaque iff its distance to the
    // quad edge is <= thick, else discarded (no AA): exactly a `thick`-px band. Inside a corner zone
    // (within `radius` = rounding*scale + thick of a quad corner on both axes) it blends with
    // smoothstep AA, always inside the quad. So: the band plus four corner squares of
    // ceil(max(radius, outerRadius)) + 2 px, clipped to the quad. Nothing outside the quad is ever
    // drawn by the border. The old tight region (logical px, +2 px pad each way) was a 10 px band
    // with 52 px corners around a maximized window at scale 1.5; this is 3 px and 27 px.
    // Only for untransformed outputs (else: old tight region).
    bool exactDamage(const PHLWINDOW& w, CHyprBorderDecoration& border, const CBox& BOXG) {
        if (!g_config.exactDamage || !g_config.exactDamage->value())
            return false;
        for (const auto& m : State::monitorState()->monitors())
            if (m && m->m_transform != WL_OUTPUT_TRANSFORM_NORMAL)
                return false;

        const auto   PRES     = w->presentation().renderPresentation();
        const int    BS       = border.borderSize();
        const double ROUNDING = w->presentation().rounding();
        const double POWER    = w->presentation().roundingPower();
        const double CORR     = BS * (M_SQRT2 - 1) * std::max(2.0 - POWER, 0.0);

        for (const auto& m : State::monitorState()->monitors()) {
            if (!m || !m->m_enabled || !g_pHyprRenderer->shouldRenderWindow(w, m))
                continue;
            const CBox WB = BOXG.copy().translate(-m->m_position + PRES.floatingOffset).expand(-BS).scale(m->m_scale).round();
            if (WB.width < 1 || WB.height < 1)
                continue;
            const double THICK = std::round(BS * m->m_scale);
            const CBox   QUAD{WB.x - THICK, WB.y - THICK, WB.width + 2 * THICK, WB.height + 2 * THICK};
            if (!QUAD.intersection(CBox{{}, m->m_pixelSize}).w)
                continue;

            CRegion region(QUAD);
            region.subtract(CBox{WB.x, WB.y, WB.width, WB.height});
            if (ROUNDING > 0) {
                const double RADIUS = ROUNDING * m->m_scale + THICK;
                const double OUTER  = ((ROUNDING + BS) - CORR) * m->m_scale;
                const double C      = std::ceil(std::max(RADIUS, OUTER)) + 2;
                CRegion      corners;
                corners.add(CBox{QUAD.x, QUAD.y, C, C});
                corners.add(CBox{QUAD.x + QUAD.w - C, QUAD.y, C, C});
                corners.add(CBox{QUAD.x, QUAD.y + QUAD.h - C, C, C});
                corners.add(CBox{QUAD.x + QUAD.w - C, QUAD.y + QUAD.h - C, C, C});
                corners.intersect(QUAD);
                region.add(corners);
            }
            if (g_turnBorder)
                g_turnBorder(*m, w, region, wrapAngle(Access::current(Access::gradient(border)).m_angle + g.phase));
            else
                m->addDamage(region);
        }
        g_exactDamages++;
        return true;
    }
    void damageRing(const PHLWINDOW& w, CHyprBorderDecoration& border) {
        if (!g_config.tightDamage || !g_config.tightDamage->value()) {
            g_fullDamages++;
            border.damageEntire();
            return;
        }
        if (Fullscreen::controller()->getFullscreenModes(w).internal == Fullscreen::FSMODE_FULLSCREEN)
            return;

        const CBox BOX = Access::assignedBoxGlobal(border);
        if (BOX.w <= 0 || BOX.h <= 0)
            return;

        const double BS     = border.borderSize();
        const double STRIP  = BS + 1.0;                                    // border + 1 px AA, inward from the outer edge
        const double CORNER = w->presentation().rounding() + BS + 1.0;      // outer corner radius + AA
        if (BOX.w <= 2 * CORNER + 2 || BOX.h <= 2 * CORNER + 2) {
            g_fullDamages++;
            border.damageEntire();
            return;
        }

        if (exactDamage(w, border, BOX))
            return;

        CRegion region(BOX);
        region.subtract(BOX.copy().expand(-STRIP));
        region.add(CBox{BOX.x, BOX.y, CORNER, CORNER});
        region.add(CBox{BOX.x + BOX.w - CORNER, BOX.y, CORNER, CORNER});
        region.add(CBox{BOX.x, BOX.y + BOX.h - CORNER, CORNER, CORNER});
        region.add(CBox{BOX.x + BOX.w - CORNER, BOX.y + BOX.h - CORNER, CORNER, CORNER});
        region.expand(2); // pad, as damageEntire

        const CBox EXTENTS = region.getExtents();
        for (const auto& m : State::monitorState()->monitors()) {
            const CBox MONBOX = {m->m_position, m->m_size};
            if (EXTENTS.intersection(MONBOX).empty())
                continue;
            if (!g_pHyprRenderer->shouldRenderWindow(w, m))
                region.subtract(CRegion(MONBOX));
        }

        g_tightDamages++;
        g_pHyprRenderer->damageRegion(region);
    }

    bool sessionLocked() {
        return g_pSessionLockManager && g_pSessionLockManager->isSessionLocked();
    }

    // damage the ring of every visible multi-color border (used when the phase jumps back to 0)
    void damageMultiColorBorders() {
        forEachVisibleBorder([](const PHLWINDOW&, CHyprBorderDecoration& border) {
            auto& grad = Access::gradient(border);
            if (Access::current(grad).m_colors.size() >= 2 || Access::previous(grad).m_colors.size() >= 2)
                border.damageEntire();
        });
    }

    void arm(std::chrono::microseconds delay) {
        g.idle = false;
        if (g.timer)
            g.timer->updateTimeout(delay);
    }

    // Advance the phase to "now" and damage every rotating ring. Returns how many borders rotate.
    size_t advance() {
        const float PERIOD = g_config.borderPeriod->value();
        const double SECONDS = std::chrono::duration<double>(Time::steadyNow() - g.epoch).count();
        g.phase              = wrapAngle(sc<float>(std::fmod(SECONDS, sc<double>(PERIOD)) / PERIOD * TAU));
        g.rotating           = true;

        size_t rotating = 0, builtin = 0;
        if (!sessionLocked()) {
            forEachVisibleBorder([&](const PHLWINDOW& w, CHyprBorderDecoration& border) {
                auto& grad = Access::gradient(border);
                if (builtinRotation(grad)) {
                    builtin++;
                    return;
                }

                if (Access::current(grad).m_colors.size() < 2 || !borderShown(w, border))
                    return;

                damageRing(w, border);
                rotating++;
            });
        }

        g.lastRotating = rotating;
        g.lastAdvance  = Time::steadyNow();
        g.lastBuiltin  = builtin;

        if (builtin && !g.warnedBuiltin) {
            g.warnedBuiltin = true;
            PLOG(Log::WARN, "the built-in borderangle animation is enabled; leaving those borders to Hyprland. Disable it to let {} drive the border.", PACER_NAME);
            HyprlandAPI::addNotification(g_handle,
                                         "[hypr-pacer] borderangle animation is still enabled, so Hyprland keeps rotating the border at full frame rate. "
                                         "Set hl.animation({ leaf = \"borderangle\", enabled = false }) to use hypr-pacer.",
                                         CHyprColor{1.F, 0.75F, 0.2F, 1.F}, 10000);
        }

        return rotating;
    }

    bool syncEnabled() {
        return g_config.syncToFrames && g_config.syncToFrames->value();
    }

    bool cursorSyncEnabled() {
        return syncEnabled() && g_config.syncToCursor && g_config.syncToCursor->value();
    }

    // The cursor animates regularly (last two image changes at most 1.1 border periods apart, the
    // last one less than 1.25 of its own intervals ago), so each of its ticks brings a frame.
    // 1.1: a cursor clearly slower than the border never drives it (the border would then turn
    // less often than border_fps and look different). Yolo-Rainbow: 67 ms vs 66.7 ms at 15 fps.
    bool cursorFollowing(int fps) {
        if (!cursorSyncEnabled() || g.cursorInterval <= 0 || g.cursorInterval > 1.1 / fps)
            return false;
        const double SINCE = std::chrono::duration<double>(Time::steadyNow() - g.lastCursor).count();
        return SINCE < 1.25 * g.cursorInterval;
    }

    bool idleDue() {
        const int SECS = g_config.idlePauseSeconds ? sc<int>(g_config.idlePauseSeconds->value()) : 0;
        return SECS > 0 && std::chrono::duration<double>(Time::steadyNow() - g.lastInput).count() > SECS;
    }

    // CEventLoopTimer clears its deadline before calling tick. With no visible
    // ring the one remaining deadline is the shared cursor/border idle signal.
    // New input can move it later. Recheck then instead of rearming per event.
    void waitForInputOrBorder(bool watchIdle) {
        g.idle = true;
        const auto secs = g_config.idlePauseSeconds->value();
        if (watchIdle && secs > 0 && !g.paused) {
            const auto due = g.lastInput + std::chrono::seconds(secs);
            g.timer->updateTimeout(std::max(Time::steady_dur::zero(), due - Time::steadyNow()));
        }
    }

    void tick() {
        g.ticks++;

        FrameCap::sync();

        const bool  ENABLED = g_config.enabled->value();
        const int   FPS     = std::clamp<int>(g_config.borderFps->value(), 1, 240);
        const float PERIOD  = g_config.borderPeriod->value();

        if (!ENABLED || !(PERIOD > 0.F)) {
            if (g.rotating) {
                g.rotating = false;
                damageMultiColorBorders(); // repaint once at the base angle
            }
            g.lastRotating = 0;
            waitForInputOrBorder(false);
            return;
        }

        // nobody is using the machine: hold the current angle, no more ticks or damage until input
        if (g.paused || idleDue()) {
            if (!g.paused) {
                g.paused     = true;
                g.pauseStart = Time::steadyNow();
                g.pauses++;
                // one socket2 event per transition, so other components can share this idle signal
                IPC::Socket2::sock()->postEvent({.event = "paceridle", .data = "1"});
            }
            waitForInputOrBorder(false);
            return;
        }

        // an animated cursor ticks at least as often as the border: its ticks (and the frames they
        // schedule) carry the border, see onCursorChanged(). Wait for the next one; take over only
        // if it is more than a quarter interval late.
        if (g.lastRotating > 0 && cursorFollowing(FPS)) {
            const double SINCE    = std::chrono::duration<double>(Time::steadyNow() - g.lastCursor).count();
            const double DEADLINE = 1.25 * g.cursorInterval;
            g.cursorDeferred++;
            arm(std::chrono::microseconds(sc<int64_t>((DEADLINE - SINCE) * 1e6) + 1000));
            return;
        }

        // frames are flowing and the last advance rode on one of them: leave it to them unless
        // they stop for more than a quarter tick (the timer stays the housekeeping heartbeat)
        if (g.lastWasSynced && syncEnabled()) {
            const double ELAPSED = std::chrono::duration<double>(Time::steadyNow() - g.lastAdvance).count();
            const double TAKEOVER = 1.25 / FPS;
            if (ELAPSED < TAKEOVER) {
                arm(std::chrono::microseconds(sc<int64_t>((TAKEOVER - ELAPSED) * 1e6) + 1000));
                return;
            }
        }

        const size_t rotating = advance();
        g.lastWasSynced       = false;

        if (rotating) {
            g.activeTicks++;
            arm(std::chrono::microseconds(1'000'000 / FPS));
        } else
            waitForInputOrBorder(true);
    }
}

bool Border::init(std::string& err) {
    // A reload may reuse the mapped library. Start with a fresh idle epoch.
    g = {};
    const auto ADDR = findFunction("CHyprBorderDecoration4draw",
                                   "CHyprBorderDecoration::draw(Render::CRenderContext&, Hyprutils::Memory::CSharedPointer<Monitor::CMonitor>, float const&, "
                                   "Render::SWindowRenderPresentation const&)",
                                   err);
    if (!ADDR)
        return false;

    g.drawHook = HyprlandAPI::createFunctionHook(g_handle, ADDR, rc<void*>(&hkDraw));
    if (!g.drawHook || !g.drawHook->hook()) {
        err = "could not hook CHyprBorderDecoration::draw";
        if (g.drawHook)
            HyprlandAPI::removeFunctionHook(g_handle, g.drawHook);
        g.drawHook = nullptr;
        return false;
    }

    g.epoch     = Time::steadyNow();
    g.lastInput = g.epoch;
    g.timer = makeShared<CEventLoopTimer>(std::chrono::milliseconds(1), [](SP<CEventLoopTimer>, void*) { tick(); }, nullptr);
    g_pEventLoopManager->addTimer(g.timer);
    return true;
}

void Border::shutdown() {
    const bool WASROTATING = g.rotating;
    g.rotating             = false;

    if (g.timer) {
        g.timer->cancel();
        g_pEventLoopManager->removeTimer(g.timer);
        g.timer.reset();
    }

    if (g.drawHook) {
        HyprlandAPI::removeFunctionHook(g_handle, g.drawHook);
        g.drawHook = nullptr;
    }

    // nothing of ours persists in Hyprland's state; just repaint the rings at their base angle
    if (WASROTATING)
        damageMultiColorBorders();
}

// A frame is about to render on `mon` (IHyprRenderer::renderMonitor, before it collects damage).
// While other things keep the screen rendering (the plasma at 30 fps, window animations), the
// border turns inside those frames instead of the timer adding frames of its own: every extra
// frame right after a full-damage frame is itself a full redraw (buffer age), so an independent
// 15 fps tick during the plasma costed ~10 extra full redraws per second. The timer stays armed
// for when nothing else renders. Only advances when at least 3/4 of a tick period has passed.
// ---- cursor animation pause
// Hyprland animates its own theme cursor (XCursor frames or hyprcursor) from a timer that calls
// CCursorManager::tickAnimatedCursor; each tick swaps the cursor image and makes the monitor render
// a frame. While the border is idle-paused (idle_pause_cursor), the hook lets the tick do nothing,
// so the timer stays disarmed and the cursor holds its current frame. The first input calls the
// original tick once (deferred to the event loop), which shows the next frame and re-arms the timer.
// Cursors that applications animate themselves (e.g. through Xwayland) are not affected.
namespace {
    using FTickCursor = void (*)(void*);
    CFunctionHook* g_cursorTickHook = nullptr;
    void*          g_cursorMgr      = nullptr;
    bool           g_cursorHeld     = false;
    uint64_t       g_cursorHolds    = 0;

    bool cursorPauseEnabled() {
        return g_config.idlePauseCursor && g_config.idlePauseCursor->value();
    }

    void hkTickAnimatedCursor(void* self) {
        g_cursorMgr = self;
        if (g_active && g.paused && cursorPauseEnabled()) {
            if (!g_cursorHeld)
                g_cursorHolds++;
            g_cursorHeld = true; // timer stays disarmed until input
            return;
        }
        rc<FTickCursor>(g_cursorTickHook->m_original)(self);
    }

    void releaseCursor() {
        if (!g_cursorHeld)
            return;
        g_cursorHeld = false;
        g_pEventLoopManager->doLater([] {
            if (g_cursorTickHook && g_cursorMgr && !g_cursorHeld)
                rc<FTickCursor>(g_cursorTickHook->m_original)(g_cursorMgr);
        });
    }
}

bool Border::initCursorPause(std::string& err) {
    void* addr = findFunction("CCursorManager18tickAnimatedCursor", "Pointer::Cursor::CCursorManager::tickAnimatedCursor()", err);
    if (!addr)
        return false;
    g_cursorTickHook = HyprlandAPI::createFunctionHook(g_handle, addr, rc<void*>(&hkTickAnimatedCursor));
    if (!g_cursorTickHook || !g_cursorTickHook->hook()) {
        if (g_cursorTickHook)
            HyprlandAPI::removeFunctionHook(g_handle, g_cursorTickHook);
        g_cursorTickHook = nullptr;
        err              = "could not hook CCursorManager::tickAnimatedCursor";
        return false;
    }
    return true;
}

void Border::shutdownCursorPause() {
    if (!g_cursorTickHook)
        return;
    const bool HELD = g_cursorHeld;
    g_cursorHeld    = false;
    // restart a held animation before the hook goes away (synchronously: the plugin is unloading)
    if (HELD && g_cursorMgr)
        rc<FTickCursor>(g_cursorTickHook->m_original)(g_cursorMgr);
    HyprlandAPI::removeFunctionHook(g_handle, g_cursorTickHook);
    g_cursorTickHook = nullptr;
}

// Any user input (pointer, keys, touch, tablet). Resumes a paused border where it stopped: the
// epoch moves forward by the paused time, so the rotation continues without a jump.
void Border::onInput() {
    const auto NOW = Time::steadyNow();
    g.lastInput    = NOW;
    if (!g.paused)
        return;
    releaseCursor();
    g.epoch += NOW - g.pauseStart;
    g.paused = false;
    IPC::Socket2::sock()->postEvent({.event = "paceridle", .data = "0"});
    if (g.timer)
        arm(std::chrono::microseconds(0));
}

void Border::onRenderPre(PHLMONITOR mon) {
    if (!g_active || g.idle || g.paused || !g.rotating || !syncEnabled())
        return;
    if (!g_config.enabled->value() || !(g_config.borderPeriod->value() > 0.F) || sessionLocked())
        return;

    const int    FPS     = std::clamp<int>(g_config.borderFps->value(), 1, 240);
    const double ELAPSED = std::chrono::duration<double>(Time::steadyNow() - g.lastAdvance).count();
    if (ELAPSED < 0.75 / FPS)
        return;

    if (advance()) {
        g.synced++;
        g.lastWasSynced = true;
    }
}

// CPointerManager::m_events.cursorChanged: emitted on every animated-cursor frame (and on shape
// changes) after Hyprland has updated the hw cursor plane (setCursor -> scheduleFrame) or damaged the
// sw cursor box. Either way a frame follows on the cursor's monitor. Without this the 15 fps border
// timer and the ~15 fps cursor animation are two unrelated streams: up to ~30 frames/s, and the
// render.pre sync rarely locks them because vsync-quantized frame intervals (50/67/83 ms) straddle
// its 3/4-tick threshold. Advancing here, at the tick itself (timer-exact, ~67 ms apart), merges
// them: the border turns inside the cursor's frame and the timer waits for the next cursor tick.
// Threshold: the cursor tick nearest one border tick (see below); a fresh lock after a timer
// advance costs at most one longer interval (< 1.5 ticks).
void Border::onCursorChanged() {
    const auto NOW      = Time::steadyNow();
    const double DT     = std::chrono::duration<double>(NOW - g.lastCursor).count();
    g.cursorInterval    = DT > 0 && DT < 0.5 ? DT : 0;
    g.lastCursor        = NOW;

    if (!g_active || g.idle || g.paused || !g.rotating || !cursorSyncEnabled())
        return;
    if (!g_config.enabled->value() || !(g_config.borderPeriod->value() > 0.F) || sessionLocked())
        return;

    const int FPS = std::clamp<int>(g_config.borderFps->value(), 1, 240);
    if (!cursorFollowing(FPS))
        return;

    // Advance on the cursor tick nearest to one border tick after the last advance (rounded
    // slightly toward the later tick). A cursor faster than the border then carries it on every
    // n-th tick: 15 fps cursor + border_fps 8 -> every 2nd tick (7.5/s), border_fps 5 -> every 3rd.
    // A bare 1/2-tick threshold advanced on every cursor tick whenever border_fps > cursor/2.
    const double ELAPSED = std::chrono::duration<double>(NOW - g.lastAdvance).count();
    if (ELAPSED < std::max(0.5 / FPS, 1.0 / FPS - 0.45 * g.cursorInterval))
        return;

    if (advance()) {
        g.synced++;
        g.cursorSynced++;
        g.lastWasSynced = true;
    }
}

void Border::kick() {
    // An active animation already has a tick scheduled.
    if (g.timer && g.idle)
        arm(std::chrono::microseconds(0));
}

std::string Border::status(bool json) {
    const int   FPS    = g_config.borderFps ? sc<int>(g_config.borderFps->value()) : 0;
    const float PERIOD = g_config.borderPeriod ? g_config.borderPeriod->value() : 0.F;
    const bool  ON     = g_config.enabled && g_config.enabled->value();

    if (json)
        return std::format(R"({{"enabled":{},"border_fps":{},"border_period":{:.3f},"rotating_windows":{},"builtin_rotation_windows":{},"timer":"{}","ticks":{},"active_ticks":{},"rotated_draws":{},"phase_deg":{:.1f},"tight_damages":{},"exact_damages":{},"band_occluders":{},"band_skipped":{},"full_damages":{},"synced":{},"cursor_synced":{},"cursor_deferred":{},"cursor_interval_ms":{:.1f}}})",
                           ON, FPS, PERIOD, g.lastRotating, g.lastBuiltin, g.idle ? "idle" : "active", g.ticks, g.activeTicks, g.rotatedDraws, g.phase * 180.F / std::numbers::pi_v<float>,
                           g_tightDamages, g_exactDamages, g_bandOccluders, g_bandSkipped, g_fullDamages, g.synced, g.cursorSynced, g.cursorDeferred, g.cursorInterval * 1000.0);

    return std::format("border: {} fps={} period={:.2f}s rotating={} builtin={} timer={} ticks={} active_ticks={} rotated_draws={} phase={:.1f}deg damage={} (tight {} / exact {} / full {}) band occluders={} (skipped {}) synced={} (cursor {}, timer deferred to cursor {}, cursor interval {:.1f} ms)\n", ON ? "on" : "off", FPS,
                       PERIOD, g.lastRotating, g.lastBuiltin, g.idle ? "idle" : "active", g.ticks, g.activeTicks, g.rotatedDraws, g.phase * 180.F / std::numbers::pi_v<float>,
                       (g_config.tightDamage && g_config.tightDamage->value()) ? "tight" : "full", g_tightDamages, g_exactDamages, g_fullDamages, g_bandOccluders, g_bandSkipped, g.synced, g.cursorSynced, g.cursorDeferred,
                       g.cursorInterval * 1000.0) +
        std::format("idle pause: {} ({}; {} pauses; cursor animation {}, held {} times)\n", g_config.idlePauseSeconds && g_config.idlePauseSeconds->value() > 0 ? std::format("after {} s", g_config.idlePauseSeconds->value()) : std::string("off"),
                    g.paused ? "paused now" : "running", g.pauses, g_cursorTickHook ? (cursorPauseEnabled() ? (g_cursorHeld ? "held now" : "pauses too") : "keeps running") : "hook unavailable", g_cursorHolds);
}

#include "close_manager.hpp"
#include "pacing.hpp"
#include "config.hpp"
#include "fx.hpp"
#include "gl_state.hpp"
#include "select.hpp"
#include "neighbor_hold.hpp"
#include "pass_element.hpp"
#include "../effect/Eclipse.hpp"
#include "../effect/Silk.hpp"
#include "pour.hpp"
#include "../effect/Pour.hpp"
#include "../effect/Weave.hpp"


#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/desktop/rule/windowRule/WindowRuleApplicator.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowBackend.hpp>
#include <hyprland/src/desktop/view/window/WindowMetadata.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopTimer.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/pointer/PointerManager.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/decorations/DecorationPositioner.hpp>
#include <hyprland/src/render/pass/RectPassElement.hpp>
#include <hyprland/src/render/scene/SceneSelection.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <hyprutils/os/Process.hpp>

#include <algorithm>
#include <cstdlib>
#include <cmath>
#include <format>
#include <numbers>
#include <utility>
#include <sys/stat.h>

DRIP_NS_BEGIN

    CBurnManager* g_burns = nullptr;
    static constexpr auto BURN_EVENT = "hyprbro:drip:burn";
    static SP<Event::CEventBus::CCustomEvent> burnEvent;

    using Clock = std::chrono::steady_clock;

    // extents larger than this (huge shadows, dim_around pseudo-extents) are not part of the "paper"
    static constexpr double MAX_DECO_EXTENT = 48.0; // logical px per side
    // the effect contract: surface fully consumed by BURN_END (see effect/glsl/common.glsl)
    static constexpr float BURN_END = 0.66F;
    // progress by which a close effect has removed the window surface (the background blur fades out by then)
    static float goneAt(drip::Kind k) {
        switch (k) {
            case drip::Kind::SLIME: return 0.21F;
            case drip::Kind::SHATTER: return 0.15F;
            case drip::Kind::UNRAVEL: return 0.13F; // wool is opaque from the first stitch
            case drip::Kind::ECLIPSE: return 0.655F;
            case drip::Kind::SLEEVE: return 0.10F;  // and so is silk
            case drip::Kind::NIGHTCAP: return 0.42F; // before the sheet lets go of the window's edges
            case drip::Kind::SCATTER: return 0.6F;
            case drip::Kind::GLITCH_OUT: return 0.8F;
            default: return BURN_END * 0.9F;
        }
    }

    static float smooth01(float e0, float e1, float x) {
        const float t = std::clamp((x - e0) / (e1 - e0), 0.F, 1.F);
        return t * t * (3.F - 2.F * t);
    }

    CBurnManager::CBurnManager() : m_rng(std::random_device{}()) {
        using EventType = Event::CEventBus::CCustomEvent;
        auto event = makeShared<EventType>(BURN_EVENT, std::vector{EventType::TYPE_WINDOW});
        if (Event::bus()->addPluginEvent(event)) burnEvent = std::move(event);
    }

    CBurnManager::~CBurnManager() {
        if (burnEvent) {
            (void)Event::bus()->removePluginEvent(BURN_EVENT);
            burnEvent.reset();
        }
        // The timer's callback lives in our .so: it must be out of Hyprland's list before dlclose.
        if (m_timer) {
            if (g_pEventLoopManager)
                g_pEventLoopManager->removeTimer(m_timer);
            m_timer.reset();
        }
    }

    static bool frameLog() { // diagnostics for the nested tests (HYPRDRIP_FRAME_LOG)
        static const bool ON = std::getenv("HYPRDRIP_FRAME_LOG") != nullptr;
        return ON;
    }

    static unsigned drainGLErrors() {
        unsigned n = 0;
        while (glGetError() != GL_NO_ERROR && n < 32)
            n++;
        return n;
    }

    // ---------------------------------------------------------------------------------- helpers

    float CBurnManager::progressOf(const SBurn& b, Clock::time_point now) const {
        if (const float HOLD = config::debugHold(); HOLD >= 0.F)
            return HOLD; // tests: frozen, never finishes
        const float T = std::chrono::duration<float>(now - b.start).count();
        return std::max(0.F, T / std::max(b.duration, 0.05F));
    }

    static void silkFields(drip::FrameInput& in, bool quiet, const std::optional<Vector2D>& point) {
        in.quietSilk = quiet;
        in.pointed   = point.has_value();
        if (point) {
            in.point[0] = (float)point->x;
            in.point[1] = (float)point->y;
        }
    }

    CBox CBurnManager::boundsFor(const SBurn& b, const CBox& boxPx) const {
        drip::FrameInput in;
        in.box[0]    = boxPx.x;
        in.box[1]    = boxPx.y;
        in.box[2]    = boxPx.w;
        in.box[3]    = boxPx.h;
        in.fbSize[0] = b.monSize.x;
        in.fbSize[1] = b.monSize.y;
        in.scale     = b.monScale;
        in.force     = b.force;
        in.shatterReducedMotion = b.shatterReducedMotion;
        in.seed       = b.seed;
        in.slashAngle = b.slashAngle;
        in.impact[0]  = static_cast<float>(b.impact.x);
        in.impact[1]  = static_cast<float>(b.impact.y);
        in.plainKnit  = b.plainKnit;
        in.caught     = b.caught;
        in.pulled     = b.pulled;
        silkFields(in, b.quietSilk, b.silkPoint);
        float out[4] = {0, 0, 0, 0};
        drip::effectBounds(b.kind, in, out);
        return CBox{out[0], out[1], out[2], out[3]};
    }

    static void addDamagePx(const PHLMONITOR& mon, const CBox& px) {
        if (!mon || px.w <= 0 || px.h <= 0)
            return;
        // a little slack for linear filtering / rounding at the scissor edge
        mon->addDamage(px.copy().expand(2).round());
    }

    void CBurnManager::damageBurn(SBurn& b) {
        const auto MON = b.monitor.lock();
        if (!MON)
            return;
        addDamagePx(MON, boundsFor(b, b.burnPx));
        addDamagePx(MON, b.lastDrawnBounds);
    }

    void CBurnManager::kickTimer() {
        armTimer(true);
    }

    void CBurnManager::armTimer(bool soon) {
        if (!g_pEventLoopManager)
            return;

        if (!m_timer) {
            // safety net only: normally render.pre drives everything. This catches burns on monitors
            // that stopped rendering (DPMS off, disabled) so their snapshot FBs are released anyway.
            m_timer = makeShared<CEventLoopTimer>(
                std::nullopt,
                [](SP<CEventLoopTimer>, void*) {
                    try {
                        onTimer();
                    } catch (...) { goInert("exception in cleanup timer"); }
                },
                nullptr);
            g_pEventLoopManager->addTimer(m_timer);
        }

        float      longest = 0.F;
        const auto NOW     = Clock::now();
        for (const auto& b : m_burns)
            longest = std::max(longest, b.duration - std::chrono::duration<float>(NOW - b.start).count());

        const float SECONDS = soon ? 0.001F : std::max(longest, 0.F) + 0.25F;
        m_timer->updateTimeout(std::chrono::duration_cast<Time::steady_dur>(std::chrono::duration<float>(SECONDS)));
    }

    // ---------------------------------------------------------------------------------- sound

    // Fire-and-forget FWOOSH via pw-play. CProcess::runAsync double-forks, so nothing is left for us
    // to reap. Rate-limited so closing several windows at once doesn't stack the sound.
    static void playFwoosh() {
        static Clock::time_point last{};
        const auto NOW = Clock::now();
        if (NOW - last < std::chrono::milliseconds(150))
            return;
        if (!config::sound())
            return;
        const float VOL = config::soundVolume();
        if (VOL <= 0.001F)
            return;
        const std::string FILE = config::soundFile();
        struct stat st {};
        if (FILE.empty() || stat(FILE.c_str(), &st) != 0 || !S_ISREG(st.st_mode))
            return;
        last = NOW;
        try {
            Hyprutils::OS::CProcess proc("pw-play", {"--volume", std::format("{:.2f}", VOL), FILE});
            if (!proc.runAsync())
                LOG(Log::DEBUG, "[hypr-drip] could not start pw-play for the FWOOSH");
        } catch (...) { LOG(Log::DEBUG, "[hypr-drip] exception while starting pw-play"); }
    }

    // ------------------------------------------------------------------------------- adoption

    static constexpr auto POINTER_HISTORY = std::chrono::milliseconds(120);

    void CBurnManager::onPointerMove(const Vector2D& position) {
        if (!std::isfinite(position.x) || !std::isfinite(position.y) || position == m_pointer.position)
            return;
        const auto NOW = Clock::now();
        const auto AGE = NOW - m_pointer.time;
        const auto DELTA = position - m_pointer.position;
        // Weight the most recent motion and discard large jumps such as cross-monitor cursor warps.
        if (m_pointer.time == Clock::time_point{} || DELTA.size() >= 200.0)
            m_pointer.recentDelta = {};
        else if (AGE >= POINTER_HISTORY)
            m_pointer.recentDelta = DELTA;
        else {
            const double MS = std::chrono::duration<double, std::milli>(AGE).count();
            m_pointer.recentDelta = m_pointer.recentDelta * std::exp(-MS / 40.0) + DELTA;
        }
        m_pointer.position = position;
        m_pointer.time = NOW;
    }

    // Freeze the recent heading before the compositor's close path can refocus and warp the pointer.
    void CBurnManager::onWindowClose(const PHLWINDOW& window) {
        m_closeInput = {};
        if (!window || !Pointer::mgr() || !config::enabled() || config::shatterReducedMotion())
            return;
        const auto MON = window->m_monitor.lock();
        if (!MON)
            return;
        const Vector2D cursor = Pointer::mgr()->position();
        const CBox monitor{MON->m_position, MON->m_size};
        if (!std::isfinite(cursor.x) || !std::isfinite(cursor.y) || !monitor.containsPoint(cursor))
            return;
        const auto presentation = window->presentation().renderPresentation();
        const Vector2D origin = window->position(Desktop::View::IGeometric::GEOMETRIC_CURRENT)
                              + presentation.workspaceOffset + presentation.floatingOffset;
        m_closeInput.window = window;
        m_closeInput.position = cursor - origin;
        m_closeInput.size = window->size(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
        if (Clock::now() - m_pointer.time < POINTER_HISTORY && (cursor - m_pointer.position).size() < 3.0)
            m_closeInput.delta = m_pointer.recentDelta;
    }

    bool CBurnManager::adopt(const PHLWINDOW& window, const SP<Desktop::CWindowFadeout>& fadeout, float sourceAlpha) {
        // every "no" is logged at DEBUG so "why didn't this window burn?" is answerable from the log
        auto no = [](const std::string& why) {
            LOG(Log::DEBUG, "[hypr-drip] no close effect: {}", why);
            return false;
        };

        if (!isActive() || !window || !fadeout)
            return no("plugin inactive or no window");

        const auto INPUT = m_closeInput.window.lock() == window ? std::exchange(m_closeInput, {}) : decltype(m_closeInput){};
        const auto CHOICE = chooseClose(window);
        if (CHOICE.kind == drip::Kind::NONE)
            return no(CHOICE.why);
        fx::lib(); // before the effect's clock starts
        if (CHOICE.shatterReducedMotion && (!fx::lib() || !fx::lib()->ready(CHOICE.kind, true)))
            return no("Shatter crossfade is unavailable");

        if ((int)m_burns.size() >= config::maxConcurrent())
            return no("max_concurrent close effects already running");

        const auto MON = fadeout->monitor().lock();
        if (!MON || MON->isMirror() || !(MON->m_scale > 0.F) || MON->m_transformedSize.x < 1 || MON->m_transformedSize.y < 1)
            return no("no usable monitor");

        // Over-fullscreen fadeouts block direct scanout / solitary mode in Hyprland; if we hid them,
        // Hyprland could scan out the fullscreen client and never draw us. Keep the vanilla path there.
        const auto PLANE = fadeout->plane();
        if (PLANE != Desktop::FADEOUT_PLANE_WINDOW_TILED && PLANE != Desktop::FADEOUT_PLANE_WINDOW_FLOATING)
            return no("window is over a fullscreen window");

        const auto FB  = fadeout->framebuffer(); // the monitor-scene snapshot (window rendered at its spot)
        const auto TEX = FB ? FB->getTexture() : nullptr;
        if (!TEX || !TEX->m_texID)
            return no("no monitor snapshot (window was not visible / noanim)");
        // the snapshot must be a monitor-sized FB in monitor px, otherwise our uv math is wrong
        if (std::abs(TEX->m_size.x - MON->m_transformedSize.x) > 0.5 || std::abs(TEX->m_size.y - MON->m_transformedSize.y) > 0.5) {
            LOG(Log::WARN, "[hypr-drip] unexpected snapshot size {}x{} (monitor {}x{}), not burning", TEX->m_size.x, TEX->m_size.y, MON->m_transformedSize.x,
                MON->m_transformedSize.y);
            return false;
        }

        if (!(sourceAlpha > 0.01F))
            return no("window was already invisible");

        const Vector2D POS  = window->position(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
        const Vector2D SIZE = window->size(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
        const int      MIN  = config::minSize();
        if (!(SIZE.x >= 1 && SIZE.y >= 1) || SIZE.x < MIN || SIZE.y < MIN)
            return no("smaller than plugin:drip:min_size");

        const auto& META = window->metadata();

        // The burn rect: the window plus what was drawn around it into the snapshot (border, glow,
        // shadow), so decorations burn with the window instead of popping away. Capped per side.
        SBoxExtents ext;
        if (g_pDecorationPositioner)
            ext = g_pDecorationPositioner->getWindowDecorationExtents(window);
        const double BORDER = std::max(0, window->presentation().borderSize());
        auto         side   = [&](double v) { return std::clamp(std::isfinite(v) ? v : 0.0, BORDER, std::max(BORDER, MAX_DECO_EXTENT)); };
        const double L = side(ext.topLeft.x), T = side(ext.topLeft.y), R = side(ext.bottomRight.x), B = side(ext.bottomRight.y);

        const Vector2D LOCAL = POS - MON->m_position;
        const float    SCALE = MON->m_scale;

        SBurn          b;
        b.id           = m_nextId++;
        b.fadeout      = fadeout;
        b.monitor      = MON;
        b.workspace    = fadeout->workspace();
        b.hadWorkspace = !!fadeout->workspace();
        b.plane        = PLANE;
        b.source       = fadeout->source();
        b.zIndex       = fadeout->zIndex();
        b.burnPx       = CBox{(LOCAL.x - L) * SCALE, (LOCAL.y - T) * SCALE, (SIZE.x + L + R) * SCALE, (SIZE.y + T + B) * SCALE};
        b.winPx        = CBox{LOCAL.x * SCALE, LOCAL.y * SCALE, SIZE.x * SCALE, SIZE.y * SCALE};
        b.monSize      = MON->m_transformedSize;
        b.monScale     = SCALE;
        b.alpha        = std::clamp(sourceAlpha, 0.F, 1.F);

        const auto EFFECTS = fadeout->effects();
        // effects() already multiplies dim by Hyprland's (animating) fade alpha; undo that for the base
        const float FA = std::max(fadeout->alpha(), 0.0001F);
        b.dimAround    = std::clamp(EFFECTS.dimAroundAlpha / FA, 0.F, 1.F);
        if (EFFECTS.preBlur) {
            b.blurBehind    = true;
            b.rounding      = EFFECTS.preBlur->round;
            b.roundingPower = EFFECTS.preBlur->roundingPower;
            b.xray          = EFFECTS.preBlur->xray;
            // Alive, a tiled window on a normal workspace showed the precomputed blur (new_optimizations), but
            // Hyprland's fadeout only copies the xray rule / decoration:blur:xray, so the frosted rect under the
            // burn was blurred live every frame (docs/perf/drip.md finding 1: ~2 ms/frame for a maximized window).
            // blur_xray: keep the blur the window had while alive (the perf review's drip-burn-xray.diff; Hyprland
            // still blurs live where a blur variant requires it). The live blur also shows whatever is drawn under
            // the burn - the neighbors the layout slides into the freed space (neighbor hold) - which the
            // precomputed one cannot (measured, NOTES.md "blur_xray"): level 1 uses it only when no other tiled
            // window shares the workspace, so the pixels stay the same; level 2 for every tiled window.
            static auto PNEWOPT = CConfigValue<Config::INTEGER>("decoration:blur:new_optimizations");
            const int   XR      = config::blurXray();
            if (!b.xray && XR > 0 && *PNEWOPT && PLANE == Desktop::FADEOUT_PLANE_WINDOW_TILED && !window->onSpecialWorkspace() &&
                !(window->m_ruleApplicator->xray().hasValue() && !window->m_ruleApplicator->xray().valueOrDefault())) {
                bool alone = true;
                if (XR == 1 && Desktop::windowState()) {
                    for (const auto& w : Desktop::windowState()->windows()) {
                        if (w && w != window && w->mapped() && w->m_workspace == window->m_workspace && !w->isFloating()) {
                            alone = false; // something can slide (or a group member appear) under the burn
                            break;
                        }
                    }
                }
                b.xray = alone || XR == 2;
            }
        }

        b.seed     = std::uniform_real_distribution<float>(0.F, 1.F)(m_rng);
        b.seed     = std::min(b.seed, 0.99999F);
        if (const float DSEED = config::debugSeed(); DSEED >= 0.F)
            b.seed = DSEED; // tests: reproducible frames
        b.kind     = CHOICE.kind;
        b.shatterReducedMotion = CHOICE.shatterReducedMotion;
        if (b.kind == drip::Kind::SHATTER && !b.shatterReducedMotion) {
            b.force = config::shatterForce();
            const Vector2D paper{INPUT.size.x + L + R, INPUT.size.y + T + B};
            const Vector2D hit{INPUT.position.x + L, INPUT.position.y + T};
            if (INPUT.window && paper.x > 0.0 && paper.y > 0.0 && CBox{0,0,paper.x,paper.y}.containsPoint(hit))
                b.impact = {hit.x / paper.x, hit.y / paper.y};
            if (frameLog())
                LOG(Log::DEBUG, "[hypr-drip] shatter impact {:.3f},{:.3f} force {:.2f}", b.impact.x, b.impact.y, b.force);
        }
        if (b.kind == drip::Kind::SLIME) {
            const float fallback = (2.F * b.seed - 1.F) * std::numbers::pi_v<float>;
            b.slashAngle = INPUT.delta.size() >= 2.0 ? static_cast<float>(std::atan2(INPUT.delta.y, INPUT.delta.x)) : fallback;
            b.combo = config::combo();
            if (frameLog())
                LOG(Log::DEBUG, "[hypr-drip] slime close heading {:.3f} combo {}", b.slashAngle, b.combo);
        }
        if (b.kind == drip::Kind::ECLIPSE) {
            const bool over = INPUT.window && INPUT.size.x > 0.0 && INPUT.size.y > 0.0 && CBox{0, 0, INPUT.size.x, INPUT.size.y}.containsPoint(INPUT.position);
            b.seed = pickEclipse(false, over ? std::optional{INPUT.position / INPUT.size} : std::nullopt);
        }
        if (b.kind == drip::Kind::UNRAVEL) {
            b.plainKnit = config::plainKnit();
            if (b.plainKnit)
                b.seed = drip::plainKnitSeed;
            else {
                for (int i = 0; i < 24 && config::debugSeed() < 0.F && int(drip::wayOf(b.seed)) == m_lastWay; ++i)
                    b.seed = std::uniform_real_distribution<float>(0.F, .99999F)(m_rng);
                m_lastWay = int(drip::wayOf(b.seed));
                // The thread catches where the pointer is, and is pulled the way the hand was going.
                if (INPUT.window && INPUT.size.x > 0.0 && INPUT.size.y > 0.0 && CBox{0, 0, INPUT.size.x, INPUT.size.y}.containsPoint(INPUT.position)) {
                    b.caught = true;
                    b.impact = {INPUT.position.x / INPUT.size.x, INPUT.position.y / INPUT.size.y};
                }
                if (Clock::now() - m_swiped < std::chrono::milliseconds(300)) { // three fingers, up
                    b.pulled     = true;
                    b.slashAngle = -std::numbers::pi_v<float> / 2.F;
                } else if (INPUT.delta.size() >= 2.0) {
                    b.pulled     = true;
                    b.slashAngle = static_cast<float>(std::atan2(INPUT.delta.y, INPUT.delta.x));
                }
            }
        }
        float length = 1.F;
        if (b.kind == drip::Kind::SLEEVE) {
            // The cloth is the window and its border. The glow and the shadow around it only fade (they are not paper here).
            b.burnPx    = CBox{(LOCAL.x - BORDER) * SCALE, (LOCAL.y - BORDER) * SCALE, (SIZE.x + 2 * BORDER) * SCALE, (SIZE.y + 2 * BORDER) * SCALE};
            b.quietSilk = config::quietSilk();
            for (int i = 0; i < 24 && !b.quietSilk && config::debugSeed() < 0.F && int(drip::trickOf(b.seed, false, false)) == m_lastTrick; ++i)
                b.seed = std::uniform_real_distribution<float>(0.F, .99999F)(m_rng);
            m_lastTrick = int(drip::trickOf(b.seed, false, b.quietSilk));
            if (const auto POINT = config::silkPoint(MON->m_size))
                b.silkPoint = *POINT - LOCAL + Vector2D{BORDER, BORDER};
            if (INPUT.window && INPUT.size.x > 0.0 && INPUT.size.y > 0.0 && CBox{0, 0, INPUT.size.x, INPUT.size.y}.containsPoint(INPUT.position)) {
                b.caught = true;
                b.impact = {INPUT.position.x / INPUT.size.x, INPUT.position.y / INPUT.size.y};
            }
            if (Clock::now() - m_swiped < std::chrono::milliseconds(300)) { // three fingers, up
                b.pulled     = true;
                b.slashAngle = -std::numbers::pi_v<float> / 2.F;
            } else if (INPUT.delta.size() >= 2.0) {
                b.pulled     = true;
                b.slashAngle = static_cast<float>(std::atan2(INPUT.delta.y, INPUT.delta.x));
            }
            length = drip::silkLength(b.seed, false, b.quietSilk);
        }
        if (b.kind == drip::Kind::NIGHTCAP) {
            b.plainKnit = config::neat();
            b.seed      = b.plainKnit ? drip::neatSeed : pour::fresh(true, b.seed, m_rng);
            const bool     caught = INPUT.window && INPUT.size.x > 0.0 && INPUT.size.y > 0.0 && CBox{0, 0, INPUT.size.x, INPUT.size.y}.containsPoint(INPUT.position);
            const Vector2D hand   = caught ? Vector2D{INPUT.position.x / INPUT.size.x, INPUT.position.y / INPUT.size.y} : Vector2D{};
            b.impact = pour::spot(true, MON, fadeout->workspace().lock(), CBox{POS, SIZE}, b.seed, caught ? &hand : nullptr);
        }
        b.fire     = fx::fireForClose();
        if (frameLog() && b.kind == drip::Kind::BURN)
            LOG(Log::DEBUG, "[hypr-drip] close fire variant {} (requested {})", b.fire.variant, config::fire().variant);
        b.duration = CHOICE.duration * length;
        b.start    = Clock::now();
        b.what     = std::format("{}: {}", META.appID(), META.title());

        rememberEffect(false, b.kind);
        LOG(Log::DEBUG, "[hypr-drip] {} {} on {} (box {} px, scale {}, plane {}, {:.2f}s, frost {})", drip::kindName(b.kind), b.what, MON->m_name,
            str(b.burnPx.x, b.burnPx.y, b.burnPx.w, b.burnPx.h), SCALE, (int)PLANE, b.duration, !b.blurBehind ? "none" : b.xray ? "precomputed" : "live");

        const auto WSP  = fadeout->workspace().lock();
        const auto KIND = b.kind;
        const auto DUR  = b.duration;
        const bool reduced = b.shatterReducedMotion;
        m_burns.emplace_back(std::move(b));
        damageBurn(m_burns.back()); // also schedules the first frame
        armTimer();
        if (KIND == drip::Kind::BURN) {
            if (burnEvent) (void)burnEvent->emit({PHLWINDOWREF{window}});
            playFwoosh();
        }
        // the layout already re-tiled the neighbors: make them wait for the effect instead of rushing in
        // (the burn uses neighbor_delay as is; shorter effects hold proportionally shorter)
        if (!reduced && PLANE == Desktop::FADEOUT_PLANE_WINDOW_TILED) {
            const float HOLD = KIND == drip::Kind::BURN ? config::neighborDelay() : config::neighborDelay() * std::clamp(DUR / 1.8F, 0.3F, 1.F);
            hold::onBurnStarted(window, WSP, HOLD);
        }
        return true;
    }

    // ------------------------------------------------------------------------------ rendering

    void CBurnManager::addPassElements(Render::CRenderContext& ctx, const PHLMONITOR& monitor, Desktop::eFadeoutPlane plane, const PHLWORKSPACE& workspace,
                                       Render::eSceneMode mode) {
        if (!isActive() || m_burns.empty() || !monitor)
            return;
        if (mode != Render::eSceneMode::MONITOR && !workspace)
            return;

        // the pacer's frame time: every redraw between two steps shows the same instant (pacing.hpp)
        const auto          NOW = g_pacer ? g_pacer->frameTime(monitor) : Clock::now();
        std::vector<SBurn*> selected;

        for (auto& b : m_burns) {
            if (b.dead || !b.fadeout)
                continue;
            const auto MON = b.monitor.lock();
            if (!MON || MON != monitor)
                continue;

            // same selection rules as IHyprRenderer::renderFadeouts (0.57.2)
            if (!ctx.shouldRenderContent(b.source.noScreenShare))
                continue;
            if (Render::sceneFadeoutPlane(mode, b.plane, b.source.pinned) != plane)
                continue;
            if (mode == Render::eSceneMode::MONITOR) {
                const auto WS = b.workspace.lock();
                if (b.hadWorkspace && !WS) { // its workspace is gone: never draw it over another one
                    b.dead = true;
                    continue;
                }
                if (WS && WS != workspace)
                    continue;
            } else if (!Render::sceneSelectsFadeout(mode, b.source.type, b.source.workspace && b.source.workspace == workspace, b.source.pinned))
                continue;

            // a mode/scale change invalidates our px-space snapshot geometry
            if (MON->m_transformedSize != b.monSize || MON->m_scale != b.monScale) {
                b.dead = true;
                continue;
            }
            if (progressOf(b, NOW) >= 1.F) {
                b.dead = true;
                continue;
            }
            selected.push_back(&b);
        }

        if (frameLog() && plane == Desktop::FADEOUT_PLANE_WINDOW_TILED)
            LOG(Log::DEBUG, "[hypr-drip] burn pass {} mode {} ws {} selected {}/{}", monitor->m_name, (int)mode, workspace ? workspace->displayName() : std::string{"-"}, selected.size(), m_burns.size());
        if (selected.empty())
            return;

        std::ranges::stable_sort(selected, {}, [](const SBurn* b) { return b->zIndex; });

        const bool RMODACTIVE = ctx.m_data.renderModif.enabled && !ctx.m_data.renderModif.modifs.empty();

        for (auto* bp : selected) {
            auto& b = *bp;
            // Workspace scene renders (Kickflip's cube faces): Hyprland keeps a scene-mode snapshot of a closing
            // window only while a workspace screen-share runs, so the burn would stop on the face that turns away.
            // Fall back to the monitor snapshot - the window as it was on screen, at the same place in a face, which
            // shows its workspace at rest (offset 0).
            auto FB = b.fadeout->framebuffer(mode);
            if (!FB && mode != Render::eSceneMode::MONITOR)
                FB = b.fadeout->framebuffer(Render::eSceneMode::MONITOR);
            const auto TEX = FB ? FB->getTexture() : nullptr;
            if (!TEX || !TEX->m_texID)
                continue;

            const float P = std::min(progressOf(b, NOW), 1.F);
            const float T = config::debugHold() >= 0.F ? P * b.duration : std::max(0.F, std::chrono::duration<float>(NOW - b.start).count());

            // follow the workspace while it slides/fades (switching workspaces mid-burn); a workspace scene render
            // draws the workspace at rest (offset 0, full alpha)
            Vector2D offsetPx;
            float    wsAlpha = 1.F;
            if (const auto WS = b.workspace.lock(); WS && !b.source.pinned && mode == Render::eSceneMode::MONITOR) {
                if (WS->m_renderOffset)
                    offsetPx = WS->m_renderOffset->value() * b.monScale;
                if (WS->m_alpha)
                    wsAlpha = std::clamp(WS->m_alpha->value(), 0.F, 1.F);
            }
            const float ALPHA = b.alpha * wsAlpha;
            if (ALPHA <= 0.001F)
                continue;

            // dim_around windows: fade the dim out over the burn
            if (b.dimAround > 0.F && mode == Render::eSceneMode::MONITOR) {
                CRectPassElement::SRectData dim;
                dim.box   = {0, 0, monitor->m_transformedSize.x, monitor->m_transformedSize.y};
                dim.color = CHyprColor(0, 0, 0, b.dimAround * ALPHA * (1.F - smooth01(0.F, 1.F, P)));
                Render::IHyprRenderer::addPassElement(ctx, makeUnique<CRectPassElement>(dim));
            }

            // frosted background under the not-yet-burned surface, fading out as the front eats it
            if (b.blurBehind && config::blur() && mode == Render::eSceneMode::MONITOR) {
                float fade = b.shatterReducedMotion ? smooth01(0.F, 1.F, P) : smooth01(0.05F, goneAt(b.kind), P);
                if (b.kind == drip::Kind::ECLIPSE) {
                    // The glass stays whole up to the moon's edge, so the moon needs what was behind it.
                    fade = P < goneAt(b.kind) ? 0.F : 1.F;
                    if (fade < 1.F && !RMODACTIVE) {
                        SBurnDrawData ground;
                        ground.ground        = true;
                        ground.drawPx        = b.winPx.copy().translate(offsetPx);
                        ground.boundsLogical = ground.drawPx.copy().scale(1.0 / b.monScale).expand(2);
                        Render::IHyprRenderer::addPassElement(ctx, makeUnique<CDripPassElement>(std::move(ground)));
                    }
                }
                const float BLURA = std::sqrt(ALPHA) * (1.F - fade);
                if (BLURA > 0.003F) {
                    CRectPassElement::SRectData blur;
                    blur.box           = b.winPx.copy().translate(offsetPx);
                    blur.color         = CHyprColor(0, 0, 0, 0);
                    blur.blur          = true;
                    blur.blurA         = BLURA;
                    blur.round         = b.rounding;
                    blur.roundingPower = b.roundingPower;
                    blur.xray          = b.xray;
                    Render::IHyprRenderer::addPassElement(ctx, makeUnique<CRectPassElement>(blur));
                }
            }

            SBurnDrawData d;
            d.burnId   = b.id;
            d.kind     = b.kind;
            d.fire     = b.fire;
            d.fb       = FB;
            d.srcPx    = b.burnPx;
            d.drawPx   = b.burnPx.copy().translate(offsetPx);
            d.texSize  = TEX->m_size;
            d.alpha    = ALPHA;
            d.progress = P;
            d.time     = T;
            d.seed     = b.seed;
            d.scale    = b.monScale;
            d.slashAngle = b.slashAngle;
            d.combo      = b.combo;
            d.impact     = b.impact;
            d.plainKnit  = b.plainKnit;
            d.caught     = b.caught;
            d.pulled     = b.pulled;
            d.quietSilk  = b.quietSilk;
            d.silkPoint  = b.silkPoint;
            d.force      = b.force;
            d.shatterReducedMotion = b.shatterReducedMotion;
            d.frame         = {float(b.winPx.x - b.burnPx.x), float(b.winPx.y - b.burnPx.y), float(b.burnPx.x + b.burnPx.w - b.winPx.x - b.winPx.w), float(b.burnPx.y + b.burnPx.h - b.winPx.y - b.winPx.h)};
            d.rounding      = b.rounding;
            d.roundingPower = b.roundingPower;
            if (!RMODACTIVE) {
                const auto BPX  = boundsFor(b, d.drawPx);
                d.boundsLogical = BPX.copy().scale(1.0 / b.monScale).expand(2);
            } else
                d.boundsLogical = CBox{0, 0, monitor->m_size.x, monitor->m_size.y};

            Render::IHyprRenderer::addPassElement(ctx, makeUnique<CDripPassElement>(std::move(d)));
        }
    }

    void CBurnManager::drawBurn(Render::CRenderContext& ctx, const SBurnDrawData& d) {
        if (!isActive())
            return;

        // lazy init (plugin loaded before GL was up): we are inside Hyprland's frame, context is current
        const auto drawStarted = Clock::now();
        const bool coldLibrary = !fx::lib();
        std::string err;
        if (!fx::ensure(err)) {
            goInert("effects failed to initialize: " + err);
            return;
        }
        auto kind = d.kind;
        if (!d.shatterReducedMotion && !fx::ready(kind))
            kind = drip::Kind::BURN; // an effect that failed to build falls back to the burn

        if (d.ground) {
            GLint size[4] = {};
            glGetIntegerv(GL_VIEWPORT, size);
            if (size[0] || size[1] || size[2] <= 0 || size[3] <= 0)
                return;
            drip::FrameInput in;
            const auto       M = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
            for (int i = 0; i < 9; ++i)
                in.projection[i] = M[i % 3 * 3 + i / 3];
            in.fbSize[0] = size[2];
            in.fbSize[1] = size[3];
            const float BOX[4] = {(float)d.drawPx.x, (float)d.drawPx.y, (float)d.drawPx.w, (float)d.drawPx.h};
            std::copy(BOX, BOX + 4, in.box);
            CGLStateGuard guard;
            CGLStateGuard::prepareForEffect();
            fx::lib()->keepGround(in);
            return;
        }

        const auto TEX = d.fb ? d.fb->getTexture() : nullptr;
        if (!TEX || !TEX->m_texID || d.texSize.x < 1 || d.texSize.y < 1 || !ctx.m_data.pMonitor)
            return;

        GLint vp[4] = {0, 0, 0, 0};
        glGetIntegerv(GL_VIEWPORT, vp);
        // the effect derives its scissor from projection + fbSize and needs a full-FB viewport
        if (vp[0] != 0 || vp[1] != 0 || vp[2] <= 0 || vp[3] <= 0) {
            if (frameLog())
                LOG(Log::DEBUG, "[hypr-drip] burn draw skipped: viewport {},{} {}x{}", vp[0], vp[1], vp[2], vp[3]);
            return;
        }

        CBox box = d.drawPx;
        ctx.m_data.renderModif.applyToBox(box);
        if (std::abs(box.rot) > 1e-4 || box.w < 2 || box.h < 2) {
            if (frameLog())
                LOG(Log::DEBUG, "[hypr-drip] burn draw skipped: box {} rot {}", str(box.x, box.y, box.w, box.h), box.rot);
            return;
        }
        if (frameLog())
            LOG(Log::DEBUG, "[hypr-drip] burn draw p {:.3f} a {:.2f} box {} fb {}x{}", d.progress, d.alpha, str(box.x, box.y, box.w, box.h), vp[2], vp[3]);

        drip::FrameInput in;
        fx::fillCommon(in, kind == drip::Kind::BURN ? &d.fire : nullptr);
        in.windowTex = TEX->m_texID;

        // window-local uv (0..1, top-left) -> snapshot texture coords. Hyprland FB textures have row 0 =
        // logical top (it renders y-down into them and samples them with the same uv convention).
        in.texUV[0] = (float)(d.srcPx.w / d.texSize.x);
        in.texUV[1] = 0.F;
        in.texUV[2] = 0.F;
        in.texUV[3] = 0.F;
        in.texUV[4] = (float)(d.srcPx.h / d.texSize.y);
        in.texUV[5] = 0.F;
        in.texUV[6] = (float)(d.srcPx.x / d.texSize.x);
        in.texUV[7] = (float)(d.srcPx.y / d.texSize.y);
        in.texUV[8] = 1.F;

        // fb px (top-left origin) -> clip, exactly as Hyprland projects its own boxes onto the current
        // target (monitor transform, offscreen FB vs output, y-flip all included): projecting the unit
        // box gives the bare px->clip matrix. Hyprutils returns row-major; FrameInput is column-major.
        const auto M     = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
        in.projection[0] = M[0];
        in.projection[1] = M[3];
        in.projection[2] = M[6];
        in.projection[3] = M[1];
        in.projection[4] = M[4];
        in.projection[5] = M[7];
        in.projection[6] = M[2];
        in.projection[7] = M[5];
        in.projection[8] = M[8];

        in.fbSize[0] = (float)vp[2];
        in.fbSize[1] = (float)vp[3];
        in.box[0]    = (float)box.x;
        in.box[1]    = (float)box.y;
        in.box[2]    = (float)box.w;
        in.box[3]    = (float)box.h;
        in.scale     = d.scale * ctx.m_data.renderModif.combinedScale();
        in.progress  = std::clamp(d.progress, 0.F, 1.F);
        in.time      = d.time;
        in.seed      = d.seed;
        in.alpha     = std::clamp(d.alpha, 0.F, 1.F);

        if (kind == drip::Kind::NIGHTCAP)
            in.smokeTheme = config::smokeTheme();
        in.slashAngle = d.slashAngle;
        in.combo = d.combo;
        if (kind == drip::Kind::ECLIPSE) {
            const float K = ctx.m_data.renderModif.combinedScale();
            for (int i = 0; i < 4; ++i)
                in.frame[i] = d.frame[i] * K;
            in.radius     = d.rounding * K;
            in.roundPower = d.roundingPower;
        }
        in.impact[0] = static_cast<float>(d.impact.x);
        in.impact[1] = static_cast<float>(d.impact.y);
        in.force = d.force;
        in.plainKnit = d.plainKnit;
        in.caught = d.caught;
        in.pulled = d.pulled;
        silkFields(in, d.quietSilk, d.silkPoint);
        in.shatterReducedMotion = d.shatterReducedMotion;
        in.captureSlimeBackdrop = kind == drip::Kind::SLIME && config::refraction();

        if (!m_loggedFirstDraw) {
            m_loggedFirstDraw = true;
            LOG(Log::DEBUG, "[hypr-drip] first draw: fb {}x{} box {} tex {}x{} srcPx {} proj [{:.5f} {:.5f} {:.5f} | {:.5f} {:.5f} {:.5f}]", vp[2], vp[3],
                str(box.x, box.y, box.w, box.h), d.texSize.x, d.texSize.y, str(d.srcPx.x, d.srcPx.y, d.srcPx.w, d.srcPx.h), M[0], M[1], M[2], M[3], M[4], M[5]);
        }

        if (const auto PRE = drainGLErrors(); PRE)
            LOG(Log::TRACE, "[hypr-drip] {} pre-existing GL error(s) before draw (not ours)", PRE);

        {
            CGLStateGuard guard;
            CGLStateGuard::prepareForEffect();
            fx::lib()->draw(kind, in);
        }

        if (const GLenum ERR = glGetError(); ERR != GL_NO_ERROR) {
            drainGLErrors();
            goInert(std::format("GL error 0x{:x} while drawing {}", (unsigned)ERR, drip::kindName(kind)));
            return;
        }

        // Preserve the close clock if GL was unavailable at plugin load or
        // the driver still does one-time work on the first use of a program.
        const unsigned variant = kind == drip::Kind::BURN ? 1u << in.fire : 0;
        const bool firstFireDraw = variant & ~m_drawnFire;
        m_drawnFire |= variant;
        if (coldLibrary || firstFireDraw) {
            const auto warmup = Clock::now() - drawStarted;
            for (auto& burn : m_burns)
                burn.start += warmup;
            if (frameLog())
                LOG(Log::DEBUG, "[hypr-drip] close clocks paused for {:.1f}ms during first draw",
                    std::chrono::duration<float, std::milli>(warmup).count());
        }

        // the next step at the monitor's refresh, never faster (pacing.hpp; see open_manager.cpp). Same pixels per
        // frame as before; only when frames come is decided by the pacer.
        if (in.progress < 1.F && g_pacer)
            g_pacer->wantNext(ctx.m_data.pMonitor.lock());

        float bounds[4];
        drip::effectBounds(kind, in, bounds);
        for (auto& b : m_burns) {
            if (b.id == d.burnId) {
                if (frameLog() && kind == drip::Kind::BURN && b.lastDrawnBounds.w <= 0)
                    LOG(Log::DEBUG, "[hypr-drip] first close draw for {} variant {} took {:.2f}ms", b.what, in.fire,
                        std::chrono::duration<float, std::milli>(Clock::now() - drawStarted).count());
                b.lastDrawnBounds = CBox{bounds[0], bounds[1], bounds[2], bounds[3]};
                break;
            }
        }
    }

    // ---------------------------------------------------------------------------- lifecycle

    void CBurnManager::sweep() {
        hold::tick();
        const auto NOW = Clock::now();
        for (auto& b : m_burns) {
            const auto MON = b.monitor.lock();
            if (!b.dead && (!MON || progressOf(b, NOW) >= 1.F || (b.hadWorkspace && b.workspace.expired())))
                b.dead = true;
            if (b.dead && MON && (MON->m_transformedSize == b.monSize))
                damageBurn(b); // repaint where we drew last, without us
        }
        const auto BEFORE = m_burns.size();
        std::erase_if(m_burns, [](const SBurn& b) { return b.dead; });
        if (BEFORE != m_burns.size())
            LOG(Log::DEBUG, "[hypr-drip] finished {} burn(s), {} left", BEFORE - m_burns.size(), m_burns.size());

        if (m_burns.empty()) {
            fx::rest();
            if (m_timer)
                m_timer->updateTimeout(std::nullopt);
        } else
            armTimer();
    }

    void CBurnManager::onRenderPre(const PHLMONITOR& monitor) {
        hold::tick();
        if (m_burns.empty())
            return;
        sweep();
    }

    // drawn on a shown workspace of that monitor (addPassElements' own rules, approximately): pinned, or no
    // workspace, or the active/special one, or the one sliding out
    static bool burnShown(const SBurn& b) {
        if (b.dead)
            return false;
        if (b.source.pinned || !b.hadWorkspace)
            return true;
        const auto WS = b.workspace.lock();
        return WS && (WS->visible() || WS->m_forceRendering);
    }

    bool CBurnManager::visibleOn(const PHLMONITOR& monitor) const {
        for (const auto& b : m_burns) {
            if (burnShown(b) && b.monitor.lock() == monitor)
                return true;
        }
        return false;
    }

    void CBurnManager::damageOn(const PHLMONITOR& monitor) {
        for (auto& b : m_burns) {
            if (burnShown(b) && b.monitor.lock() == monitor)
                damageBurn(b);
        }
    }

    void CBurnManager::onMonitorGone(const PHLMONITOR& monitor) {
        bool any = false;
        for (auto& b : m_burns) {
            const auto MON = b.monitor.lock();
            if (!MON || MON == monitor) {
                b.dead = true;
                any    = true;
            }
        }
        if (any) {
            LOG(Log::DEBUG, "[hypr-drip] monitor {} went away, dropping its burns", monitor ? monitor->m_name : std::string{"?"});
            std::erase_if(m_burns, [](const SBurn& b) { return b.dead; });
        }
    }

    void CBurnManager::dropAll(const char* reason) {
        hold::restoreAll();
        if (!m_burns.empty())
            LOG(Log::DEBUG, "[hypr-drip] dropping {} burn(s): {}", m_burns.size(), reason);
        for (auto& b : m_burns)
            damageBurn(b);
        m_burns.clear();
        if (m_timer)
            m_timer->updateTimeout(std::nullopt);
    }
DRIP_NS_END

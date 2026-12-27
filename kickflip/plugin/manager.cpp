#include "manager.hpp"
#include "access.hpp"
#include "capture.hpp"
#include "config.hpp"
#include "pass.hpp"
#include "turn.hpp"

#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/desktop/state/FadingOutState.hpp>
#include <hyprland/src/desktop/state/FocusState.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/helpers/MiscFunctions.hpp>
#include <hyprland/src/ipc/s2/S2.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopTimer.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/gl/GLFramebuffer.hpp>
#include <hyprland/src/render/pass/RectPassElement.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/state/WorkspaceState.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <wlr-layer-shell-unstable-v1.hpp>

#include <algorithm>
#include <climits>
#include <cmath>
#include <cstring>
#include <ctime>
#include <numbers>
#include <sstream>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    CKickflip* g_kf = nullptr;

    namespace {
        using Clock = std::chrono::steady_clock;

        constexpr int    MAX_SPIN      = 6;    // faces a keyboard jump shows at most
        constexpr double OVERSHOOT_MAX = 0.08; // faces: visual bounce limit (~7 degrees)

        double seconds(const Time::steady_tp& a, const Time::steady_tp& b) {
            return std::chrono::duration<double>(b - a).count();
        }

        double nowSeconds() {
            return std::chrono::duration<double>(Clock::now().time_since_epoch()).count();
        }

        // the same clock the way a touchpad's events carry it
        uint32_t handMs(double seconds) {
            return (uint32_t)(std::fmod(seconds, 4000000.0) * 1000.0);
        }

        bool isSpecial(const PHLWORKSPACE& ws) {
            return ws && ws->type() == Workspace::eWorkspaceType::SPECIAL;
        }

        // a background/bottom layer of this monitor is fading out: the pre-blur's input changes every frame
        bool backgroundFading(const PHLMONITOR& mon) {
            const auto& STATE = Desktop::fadingOutState();
            if (!STATE)
                return false;
            for (const auto& f : STATE->fadeouts()) {
                if (!f || f->done() || f->monitor() != mon)
                    continue;
                if (f->plane() == Desktop::FADEOUT_PLANE_LAYER_BACKGROUND || f->plane() == Desktop::FADEOUT_PLANE_LAYER_BOTTOM)
                    return true;
            }
            return false;
        }

        std::string wsName(const PHLWORKSPACE& ws) {
            return ws ? ws->displayName() : std::string{"(gone)"};
        }

        void makeCurrent() {
            if (Render::GL::g_pHyprOpenGL)
                Render::GL::g_pHyprOpenGL->makeEGLCurrent();
        }

        float faceSeed(const PHLWORKSPACE& ws, int index) {
            if (ws && ws->numberedID())
                return (float)std::fmod(*ws->numberedID() * 0.2371, 1.0);
            return (float)std::fmod(index * 0.173 + 0.5, 1.0);
        }
    }

    CKickflip::CKickflip() = default;

    CKickflip::~CKickflip() {
        // shutdown() must have run (needs the GL context); nothing GL here
    }

    bool CKickflip::init(std::string& err) {
        m_walls.init();
        m_walls.onDecodePending = [this] {
            m_wallsNudge = true;
            armTimer(0.1);
        };
        // Have the programs ready before the first swipe, without holding up the session's first frame.
        // A failure here is not fatal: ensureGL() builds them on the first swipe and goes inert if it cannot.
        if (config::enabled() && Render::GL::g_pHyprOpenGL && Render::GL::g_pHyprOpenGL->m_eglContext) {
            makeCurrent();
            m_renderer.prepare();
        }
        m_timer = makeShared<CEventLoopTimer>(
            std::nullopt,
            [](SP<CEventLoopTimer>, void*) {
                if (!g_kf)
                    return;
                try {
                    g_kf->onTimer();
                } catch (const std::exception& e) { goInert(std::string("exception in timer: ") + e.what()); } catch (...) {
                    goInert("unknown exception in timer");
                }
            },
            nullptr);
        g_pEventLoopManager->addTimer(m_timer);
        initWindowDrag();
        using EventType = Event::CEventBus::CCustomEvent;
        std::vector ARGS(turn::FIELDS, EventType::TYPE_DOUBLE);
        ARGS[0] = EventType::TYPE_MONITOR, ARGS[1] = ARGS[2] = EventType::TYPE_INT;
        if (auto event = makeShared<EventType>(turn::TURN_EVENT, ARGS); Event::bus()->addPluginEvent(event))
            m_turnEvent = std::move(event);
        return true;
    }

    void CKickflip::shutdown() {
        shutdownWindowDrag();
        makeCurrent();
        while (!m_transitions.empty())
            endAt(m_transitions.size() - 1, "plugin unloading", true);
        if (m_turnEvent)
            (void)Event::bus()->removePluginEvent(turn::TURN_EVENT);
        m_turnEvent.reset();
        m_walls.shutdown();      // flag file away: bro-sendd switches the wallpaper client again
        m_wallpapers.shutdown(); // never unload with the decoder thread inside our code
        m_wallpapers.clear();    // textures, GL current
        m_wpEpoch = ~0ULL;
        m_wpSizes.clear();
        m_renderer.destroy();
        if (m_timer) {
            m_timer->cancel();
            if (g_pEventLoopManager)
                g_pEventLoopManager->removeTimer(m_timer);
            m_timer.reset();
        }
        m_testEvents.clear();
        m_lastActive.clear();
        m_lastActiveMon.clear();
    }

    void CKickflip::armTimer(double s) {
        if (m_timer)
            m_timer->updateTimeout(std::chrono::duration_cast<Time::steady_dur>(std::chrono::duration<double>(std::max(0.001, s))));
    }

    // ------------------------------------------------------------------------------------- lookup

    STransition* CKickflip::find(const PHLMONITOR& mon) {
        for (auto& t : m_transitions)
            if (t->monitor == mon)
                return t.get();
        return nullptr;
    }

    STransition* CKickflip::create(const PHLMONITOR& mon, const std::string& origin) {
        refreshWallpapers(); // `hyprctl eval` changes options without a config-reloaded event: decode ahead here too
        auto t      = makeUnique<STransition>();
        t->monitor     = mon;
        t->monitorName = mon->m_name;
        t->started   = Time::steadyNow();
        t->lastStep  = t->started;
        t->watchFrom = t->started;
        t->stillSince = t->started; // ambient light only after the cube has really been held still
        t->stillVis   = 1e9;
        t->origin    = origin;
        m_transitions.emplace_back(std::move(t));
        m_stats.transitions++;
        m_renderer.resetStats();
        // keyboard switches happen before the spin starts: the client's next commits are the new image
        armHandoff(*m_transitions.back(), mon);
        armTimer(0.25);
        return m_transitions.back().get();
    }

    std::vector<PHLWORKSPACE> CKickflip::order(const PHLMONITOR& mon) {
        // exactly the resolver's "m+N" order: named workspaces (reversed), then numbered by ID
        std::vector<PHLWORKSPACE> named, numbered;
        for (const auto& weak : State::Workspace::state()->workspaces()) {
            const auto WS = weak.lock();
            if (!WS || WS->type() == Workspace::eWorkspaceType::SPECIAL || WS->m_monitor != mon)
                continue;
            (WS->numberedID() ? numbered : named).emplace_back(WS);
        }
        std::ranges::reverse(named);
        std::ranges::sort(numbered, {}, [](const auto& w) { return *w->numberedID(); });
        named.insert(named.end(), numbered.begin(), numbered.end());
        return named;
    }

    int CKickflip::indexOf(const STransition& t, const PHLWORKSPACE& ws, int from, int dir) const {
        if (!ws)
            return -1;
        const int N = (int)t.faces.size();
        if (dir == 0)
            dir = 1;
        for (int i = from; i >= 0 && i < N; i += dir) {
            if (!t.faces[i].isNew && t.faces[i].ws.lock() == ws)
                return i;
        }
        return -1;
    }

    int CKickflip::faceIdx(const STransition& t, int i) const {
        const int N = (int)t.faces.size();
        if (N <= 0)
            return 0;
        if (t.wrap)
            return ((i % N) + N) % N;
        return std::clamp(i, 0, N - 1);
    }

    // wrap: signed number of strip steps from strip index `from` to the nearest representative of `ws`
    // (shortest way round; a tie goes the `prefer` way). INT_MIN if ws is not on the ring.
    int CKickflip::ringStepsTo(const STransition& t, const PHLWORKSPACE& ws, int from, int prefer) const {
        const int N = (int)t.faces.size();
        if (!ws || N <= 0)
            return INT_MIN;
        int j = -1;
        for (int i = 0; i < N; ++i)
            if (!t.faces[i].isNew && t.faces[i].ws.lock() == ws) {
                j = i;
                break;
            }
        if (j < 0)
            return INT_MIN;
        const int CUR = faceIdx(t, from);
        const int FWD = (j - CUR + N) % N, BWD = (CUR - j + N) % N;
        if (FWD == 0)
            return 0;
        if (FWD < BWD || (FWD == BWD && prefer >= 0))
            return FWD;
        return -BWD;
    }

    // infinite turning on this monitor? (needs a ring of at least 2 workspaces)
    bool CKickflip::wrapFor(const PHLMONITOR& mon, size_t ringSize) const {
        return mon && config::wrap() && ringSize >= 2;
    }

    bool CKickflip::ensureGL() {
        if (m_renderer.ready())
            return true;
        if (m_glFailed || !Render::GL::g_pHyprOpenGL || !Render::GL::g_pHyprOpenGL->m_eglContext)
            return false;
        makeCurrent();
        std::string err;
        if (!m_renderer.init(err)) {
            m_glFailed = true;
            goInert("GL init failed: " + err);
            return false;
        }
        logInfo(std::format("GL ready (gpu timers {})", m_renderer.timersSupported() ? "on" : "unsupported"));
        return true;
    }

    bool CKickflip::canTurn(const PHLMONITOR& mon, std::string& why) {
        if (!isActive()) {
            why = "inert";
            return false;
        }
        if (!config::enabled()) {
            why = "disabled";
            return false;
        }
        if (!ensureGL()) {
            why = "renderer not ready";
            return false;
        }
        if (!mon || !mon->m_enabled || !mon->m_output || mon->m_transformedSize.x < 2 || mon->m_transformedSize.y < 2) {
            why = "monitor not usable";
            return false;
        }
        if (mon->isMirror()) {
            why = "mirrored monitor";
            return false;
        }
        if (mon->inHDR()) {
            why = "HDR monitor (untested color path)";
            return false;
        }
        if (g_pSessionLockManager && g_pSessionLockManager->isSessionLocked()) {
            why = "session locked";
            return false;
        }
        return true;
    }

    void CKickflip::warpStock(const PHLWORKSPACE& ws) {
        if (!ws)
            return;
        if (ws->m_renderOffset && ws->m_renderOffset->isBeingAnimated())
            ws->m_renderOffset->warp();
        if (ws->m_alpha && ws->m_alpha->isBeingAnimated())
            ws->m_alpha->warp();
        ws->updateWindowDecos();
    }

    void CKickflip::damage(STransition& t) {
        if (const auto MON = t.monitor.lock(); MON)
            g_pHyprRenderer->damageMonitor(MON);
    }

    // Called from render.pre while a transition goes on. Damage added there does not schedule anything
    // (the frame being rendered already holds full damage, so CMonitor::addDamage sees no change), so ask
    // for the next frame the way renderMonitor itself does: m_pendingFrame makes it schedule one more frame
    // when this one is done, and m_forceFullFrames makes that frame render in full instead of early-out.
    void CKickflip::requestNextFrame(STransition& t) {
        const auto MON = t.monitor.lock();
        if (!MON)
            return;
        MON->m_pendingFrame    = true;
        MON->m_forceFullFrames = std::max(MON->m_forceFullFrames, 2);
    }

    // ------------------------------------------------------------------------------------ lifecycle

    void CKickflip::releaseResources(STransition& t) {
        makeCurrent();
        for (auto& f : t.faces) {
            if (f.fb)
                f.fb->release();
            f.fb.reset();
        }
        if (t.bgFb)
            t.bgFb->release();
        t.bgFb.reset();
        t.carryBefore.reset();
        t.blurSlots.clear();
    }

    void CKickflip::endAt(size_t i, const std::string& why, bool abort) {
        if (i >= m_transitions.size())
            return;
        auto       t   = std::move(m_transitions[i]);
        m_transitions.erase(m_transitions.begin() + (long)i);
        postEnd(*t, abort ? "aborted" : "settled");
        const auto MON = t->monitor.lock();
        postTurn(*t, MON, abort ? 0 : turn::SETTLED);
        const auto DUR = seconds(t->started, Time::steadyNow());
        m_stats.maxDurationS = std::max(m_stats.maxDurationS, DUR);
        m_stats.lastEnd      = std::format("{} on {} after {:.3f}s ({} frames): {}", abort ? "aborted" : "settled", MON ? MON->m_name : std::string{"?"}, DUR, t->frames, why);
        if (abort)
            m_stats.aborted++;
        if (config::debug() > 0)
            logInfo(m_stats.lastEnd);

        // No workspace change here (this may run inside a frame): the target of a transition is always the
        // monitor's active workspace already (switches are detected after the fact, swipes commit at release).
        if (m_dragMonitor && m_dragMonitor == t->monitor)
            m_dragMonitor.reset();
        releaseResources(*t);
        if (MON) {
            MON->recheckSolitary();
            g_pHyprRenderer->damageMonitor(MON);
        }
        m_backdropUsed = Time::steadyNow();
        armTimer(m_transitions.empty() ? 15.0 : 0.25); // drop the backdrop cache after a quiet while
    }

    void CKickflip::end(STransition& t, const std::string& why, bool abort) {
        for (size_t i = 0; i < m_transitions.size(); ++i)
            if (m_transitions[i].get() == &t) {
                endAt(i, why, abort);
                return;
            }
    }

    void CKickflip::dropAll(const std::string& why) {
        cancelEdgeDwell();
        while (!m_transitions.empty())
            endAt(m_transitions.size() - 1, why, true);
        // inert: walls stops too (flag file away, the wallpaper client draws again); the cube merely disabled: walls
        // keeps going
        if (m_wallsAvailable)
            m_walls.refresh();
    }

    void CKickflip::onMonitorGone(PHLMONITOR mon) {
        if (m_edgeDwell.monitor == mon)
            cancelEdgeDwell();
        m_walls.monitorGone(mon);
        m_wpSizes.erase(mon.get());
        for (size_t i = 0; i < m_transitions.size();) {
            if (m_transitions[i]->monitor == mon || m_transitions[i]->monitor.expired()) {
                endAt(i, "monitor removed", true);
                continue;
            }
            ++i;
        }
        m_lastActive.erase(mon.get());
        m_lastActiveMon.erase(mon.get());
    }

    void CKickflip::onConfigReloaded() {
        cancelEdgeDwell();
        if (!config::enabled())
            dropAll("disabled by config");
        for (auto& t : m_transitions)
            for (auto& [k, slot] : t->blurSlots)
                slot.blurValid = false; // blur size/passes/colors may have changed
        refreshWallpapers();
        if (m_wallsAvailable)
            m_walls.refresh();
    }

    void CKickflip::onTimer() {
        const auto NOW = Time::steadyNow();
        if (m_wallsNudge) {
            // walls waited for an image to decode: draw again (if it is still decoding, walls asks once more)
            m_wallsNudge = false;
            m_walls.pendingFrame();
            for (const auto& m : State::monitorState()->monitors())
                if (m)
                    g_pHyprRenderer->damageMonitor(m);
        }
        for (size_t i = 0; i < m_transitions.size();) {
            auto&      t        = *m_transitions[i];
            const auto MON      = t.monitor.lock();
            // watchdog: time since the cube was last let go (start, release, retarget) - a long hold-and-spin
            // session is not "stuck", and its release must still get the spring settle
            const auto AGE      = seconds(t.watchFrom, NOW);
            const auto SINCE    = seconds(t.lastStep, NOW);
            if (!MON) {
                endAt(i, "monitor gone", true);
                continue;
            }
            if (t.hand && t.dragging && seconds(t.lastSampleWall, NOW) > hand::GONE) {
                gestureEnd(handMs(nowSeconds()), true); // the helper is gone: the cube goes back
                if (i >= m_transitions.size() || m_transitions[i].get() != &t)
                    continue; // and that ended the turn
            }
            if (AGE > config::timeout() && !t.dragging && !t.posePos) {
                m_stats.watchdog++;
                endAt(i, std::format("watchdog: still turning after {:.1f}s", AGE), true);
                continue;
            }
            if (SINCE > 1.0 && !t.dragging) { // the monitor stopped rendering (DPMS, disabled...)
                endAt(i, "monitor stopped rendering", true);
                continue;
            }
            if (t.wakeAt && NOW >= *t.wakeAt) {
                t.wakeAt.reset();
                g_pHyprRenderer->damageMonitor(MON); // paced output: next frame now
            } else if (SINCE > 0.5)
                g_pHyprRenderer->damageMonitor(MON); // nudge a frame
            ++i;
        }
        feedTest();
        if (!m_testEvents.empty() && m_testIndex < m_testEvents.size()) {
            armTimer(0.004);
            return;
        }
        if (!m_transitions.empty()) {
            double next = 0.25;
            for (const auto& t : m_transitions)
                if (t->wakeAt)
                    next = std::min(next, std::max(0.001, seconds(NOW, *t->wakeAt)));
            armTimer(next);
            return;
        }
        if (m_renderer.hasBackdrop() && seconds(m_backdropUsed, NOW) > 10.0) {
            makeCurrent();
            m_renderer.dropBackdrop();
        } else if (m_renderer.hasBackdrop())
            armTimer(12.0);
    }

    // --------------------------------------------------------------------------- workspace switches

    void CKickflip::onWorkspaceSwitch(const PHLMONITOR& mon, const PHLWORKSPACE& from, const PHLWORKSPACE& to, int direction, int64_t leftNumber) {
        if (!to || isSpecial(to))
            return;

        STransition* t = find(mon);

        // our own commit (swipe release) or a no-op: already the target
        if (t && !t->faces.empty() && (t->wrap || (t->target >= 0 && t->target < (int)t->faces.size())) && !faceAt(*t, t->target).isNew &&
            faceAt(*t, t->target).ws.lock() == to) {
            warpStock(to);
            warpStock(from);
            return;
        }

        if (t)
            t->carryBefore.reset();

        // the stock slide tells us whether this switch animates and in which direction (Hyprland's own
        // wraparound rules included): the new workspace starts at +-XDISTANCE and slides to 0
        const auto& RO       = to->m_renderOffset;
        const bool  ANIMATED = RO && RO->isBeingAnimated();
        const auto  STYLE    = RO ? RO->getStyle() : std::string{};
        const bool  VERTICAL = STYLE.starts_with("slidevert") || STYLE.starts_with("slidefadevert");
        const double BEGUN   = RO ? RO->begun().x : 0.0;
        int          dir     = direction;
        if (!dir)
            dir = BEGUN > 1.0 ? 1 : BEGUN < -1.0 ? -1 : 0;

        std::string why;
        if (!canTurn(mon, why) || mon->m_activeSpecialWorkspace) {
            if (t)
                end(*t, "switch while unavailable: " + (why.empty() ? std::string{"special workspace open"} : why), true);
            return;
        }

        if (t) {
            if (t->dragging) {
                // a dispatcher switch while the fingers are down: let go of the drag, turn to the new target
                t->dragging = false;
                if (m_dragMonitor == t->monitor)
                    m_dragMonitor.reset();
            }
            if (dir == 0)
                dir = (t->target >= std::lround(t->pos)) ? 1 : -1;
            t->watchFrom = Time::steadyNow();
            armHandoff(*t, mon);
            // a new switch while still turning or settling: chained, critically damped
            t->chained     = std::abs(t->vel) > 0.05 || std::abs(t->pos - t->target) > 0.02;
            t->maxPast     = 0;
            t->swipeLogIdx = -1;
            if (t->wrap) {
                // the ring already holds every workspace: turn the shortest way to it
                if (const int STEPS = ringStepsTo(*t, to, t->target, dir); STEPS != INT_MIN) {
                    postEnd(*t, "retarget");
                    {
                        const int  NR   = (int)t->faces.size();
                        const int  NEWT = t->target + STEPS;
                        const bool SEAM = NR > 0 && (int)std::floor(t->pos / NR) != (int)std::floor((double)NEWT / NR);
                        postBegin(*t, from, to, STEPS >= 0 ? 1 : -1, SEAM, "key");
                    }
                    t->target += STEPS;
                    t->travelSign = (t->target >= t->pos) ? 1.0 : -1.0;
                    m_stats.retargets++;
                    warpStock(to);
                    warpStock(from);
                    damage(*t);
                    return;
                }
                // a workspace that did not exist when the ring was built: start over from here (rare)
                end(*t, "ring changed: new workspace", true);
                t = nullptr;
            }
        }
        if (t) {
            // retarget: look for the workspace in the strip in the switch direction, else extend the strip
            int idx = indexOf(*t, to, t->target + dir, dir);
            if (idx < 0)
                idx = indexOf(*t, to, std::clamp((int)std::lround(t->pos), 0, (int)t->faces.size() - 1), dir);
            if (idx < 0) {
                // path from the current target workspace to `to`, appended in the switch direction
                auto       ORDER = order(mon);
                const auto CUR   = t->faces[t->target].ws.lock();
                auto       itC   = std::ranges::find(ORDER, CUR);
                auto       itT   = std::ranges::find(ORDER, to);
                std::vector<PHLWORKSPACE> path;
                if (itC != ORDER.end() && itT != ORDER.end() && ORDER.size() > 1) {
                    const int N = (int)ORDER.size(), I = (int)(itC - ORDER.begin()), J = (int)(itT - ORDER.begin());
                    int       steps = dir > 0 ? (J - I + N) % N : (I - J + N) % N;
                    if (steps == 0)
                        steps = N;
                    steps = std::min(steps, MAX_SPIN);
                    for (int s = steps - 1; s >= 0; --s)
                        path.push_back(ORDER[((J - dir * s) % N + N) % N]);
                } else
                    path.push_back(to);
                if (dir > 0) {
                    // drop faces beyond the target first (stale direction), then append
                    while ((int)t->faces.size() > t->target + 1)
                        t->faces.pop_back();
                    for (const auto& ws : path)
                        t->faces.push_back(SFace{.ws = ws, .seed = faceSeed(ws, (int)t->faces.size())});
                    idx = (int)t->faces.size() - 1;
                } else {
                    int drop = t->target;
                    while (drop-- > 0) {
                        t->faces.erase(t->faces.begin());
                        t->pos -= 1.0;
                        t->target -= 1;
                        t->startPos -= 1.0;
                        t->base += 1;
                    }
                    for (const auto& ws : path) {
                        t->faces.insert(t->faces.begin(), SFace{.ws = ws, .seed = faceSeed(ws, 0)});
                        t->pos += 1.0;
                        t->target += 1;
                        t->startPos += 1.0;
                        t->base -= 1;
                    }
                    idx = 0;
                }
            }
            postEnd(*t, "retarget");
            postBegin(*t, from, to, idx >= t->pos ? 1 : -1, false, "key");
            t->target     = idx;
            t->travelSign = (t->target >= t->pos) ? 1.0 : -1.0;
            m_stats.retargets++;
            warpStock(to);
            warpStock(from);
            damage(*t);
            return;
        }

        if (!direction && (!ANIMATED || VERTICAL || dir == 0))
            return; // Hyprland does not slide this one horizontally either

        auto ORDER = order(mon);
        // wrap: the spin runs on the closed ring, the shortest way round (Hyprland's m+1 / m-1 already cycle this
        // ring, so a "next" at the last workspace continues forward onto the first)
        if (wrapFor(mon, ORDER.size()) && from && std::ranges::find(ORDER, from) != ORDER.end() && std::ranges::find(ORDER, to) != ORDER.end()) {
            t = create(mon, std::format("switch {} -> {} (ring)", wsName(from), wsName(to)));
            t->keyboard = true;
            t->wrap     = true;
            m_stats.keyboard++;
            for (const auto& ws : ORDER)
                t->faces.push_back(SFace{.ws = ws, .seed = faceSeed(ws, (int)t->faces.size())});
            const int I     = (int)(std::ranges::find(ORDER, from) - ORDER.begin());
            const int STEPS = ringStepsTo(*t, to, I, dir);
            t->pos          = I;
            t->target       = I + (STEPS == INT_MIN ? 0 : STEPS);
            t->startPos     = t->pos;
            t->visualPos    = t->pos;
            t->travelSign   = t->target >= t->pos ? 1.0 : -1.0;
            {
                const int NR = (int)t->faces.size();
                const bool SEAM = NR > 0 && (int)std::floor((double)I / NR) != (int)std::floor((double)t->target / NR);
                postBegin(*t, from, to, t->target >= I ? 1 : -1, SEAM, "key");
            }
            warpStock(to);
            warpStock(from);
            damage(*t);
            return;
        }

        // a fresh spin: [from, intermediates..., to]
        std::vector<PHLWORKSPACE> path;
        const auto                itF = from ? std::ranges::find(ORDER, from) : ORDER.end();
        const auto                itT = std::ranges::find(ORDER, to);
        if (itF != ORDER.end() && itT != ORDER.end() && ORDER.size() > 1) {
            const int N = (int)ORDER.size(), I = (int)(itF - ORDER.begin()), J = (int)(itT - ORDER.begin());
            int       steps = dir > 0 ? (J - I + N) % N : (I - J + N) % N;
            if (steps == 0)
                steps = 1;
            steps = std::min(steps, MAX_SPIN);
            for (int s = steps - 1; s >= 0; --s)
                path.push_back(ORDER[((J - dir * s) % N + N) % N]);
        } else
            path.push_back(to); // the old workspace is gone (empty and destroyed): one face, wallpaper

        t = create(mon, std::format("switch {} -> {}", wsName(from), wsName(to)));
        t->keyboard = true;
        m_stats.keyboard++;
        if (from)
            leftNumber = workspaceNumber(from);
        if (dir > 0) {
            t->faces.push_back(SFace{.ws = from, .number = leftNumber, .seed = faceSeed(from, 0)});
            for (const auto& ws : path)
                t->faces.push_back(SFace{.ws = ws, .seed = faceSeed(ws, (int)t->faces.size())});
            t->pos    = 0;
            t->target = (int)t->faces.size() - 1;
        } else {
            // path is in travel order [next after from, ..., to]; positions ascend [to, ..., next, from]
            for (auto it = path.rbegin(); it != path.rend(); ++it)
                t->faces.push_back(SFace{.ws = *it, .seed = faceSeed(*it, (int)t->faces.size())});
            t->faces.push_back(SFace{.ws = from, .number = leftNumber, .seed = faceSeed(from, (int)t->faces.size())});
            t->pos    = (double)t->faces.size() - 1;
            t->target = 0;
        }
        t->startPos   = t->pos;
        t->visualPos  = t->pos;
        t->travelSign = dir;
        postBegin(*t, from, to, dir, false, "key");
        warpStock(to);
        warpStock(from);
        damage(*t);
    }

    // ------------------------------------------------------------------------------------- physics

    void CKickflip::step(STransition& t, const Time::steady_tp& now) {
        const double DT = std::clamp(seconds(t.lastStep, now), 0.0, 0.05);
        t.lastStep      = now;
        const int N     = (int)t.faces.size();

        if (t.posePos) {
            t.pos       = *t.posePos;
            t.visualPos = t.pos;
            t.k         = t.poseK.value_or(1.0);
            t.vel       = 0;
            return;
        }

        if (!t.dragging) {
            // the cube's own settle (settle = tight | soft | pop); chained onto a settle still running: critical
            const auto       ST = config::settle();
            const auto       SP = t.chained && ST.chainCritical ? physics::chained(ST.spring) : ST.spring;
            double           x  = t.pos - t.target;
            // keyboard spins may run the same spring on a different time scale (spin_speed); swipes never do
            const double TS = t.keyboard ? config::spinSpeed() : 1.0;
            double       v  = t.vel / TS;
            physics::springStep(x, v, SP, DT * TS);
            t.vel = v * TS;
            t.pos = t.target + x;
            t.maxPast = std::max(t.maxPast, (t.pos - t.target) * t.travelSign);
            if (physics::springSettled(x, t.vel)) {
                t.pos = t.target;
                t.vel = 0;
            }
            t.visualPos = t.target + physics::limitOvershoot(t.pos - t.target, t.travelSign, OVERSHOOT_MAX);
        } else {
            if (t.hand) { // pictures come more slowly than frames: the cube moves on between them
                const double RAW = t.dragOrigin + hand::reach(t.hand->at(nowSeconds(), DT));
                t.pos            = t.wrap ? RAW : physics::rubberBand(RAW, 0.0, N - 1.0);
            }
            t.visualPos = t.pos;
        }
        if (!t.wrap)
            t.visualPos = std::clamp(t.visualPos, -0.49, N - 0.51);

        // presence (zoom + lighting): a pure function of the motion, so it can never lag behind a fast spring.
        //  - eases in as the cube leaves its start face, holds while more than a face is still to go
        //    (multi-face spins do not pump), eases out as it arrives on a face
        //  - the spring's overshoot only gets a fraction of it (the bounce should read as a wobble)
        auto sm = [](double a, double b, double x) {
            const double T = std::clamp((x - a) / (b - a), 0.0, 1.0);
            return T * T * (3.0 - 2.0 * T);
        };
        const double FRAC  = std::abs(t.visualPos - std::round(t.visualPos));
        const double TOGO  = t.dragging ? 0.0 : std::abs(t.pos - t.target);
        const double AWAY  = std::abs(t.visualPos - t.startPos);
        const bool   PAST  = !t.dragging && (t.pos - t.target) * t.travelSign > 0.0;
        double       want  = std::max(sm(0.0, 0.35, FRAC) * (PAST ? 0.2 : 1.0), sm(0.5, 1.0, TOGO));
        want               = std::min(want, sm(0.0, 0.22, AWAY + (t.dragging ? 0.0 : TOGO > 0.5 ? 0.0 : 0.22)));
        // a hold keeps the cube out while the fingers are down, wherever it points
        if (t.dragging && t.hold)
            want = 1.0;
        physics::followCritical(t.holdAmt, t.holdVel, (t.dragging && t.hold) ? 1.0 : 0.0, 0.07, DT);
        t.holdAmt = std::clamp(t.holdAmt, 0.0, 1.0);
        // light smoothing only absorbs jumps (retargets); it is ~10x faster than the motion itself
        physics::followCritical(t.k, t.kVel, std::clamp(want, 0.0, 1.0), 0.012, DT);
        t.k = std::clamp(t.k, 0.0, 1.0);
        // held still (hold mode, a paused swipe): the light shafts come alive after ~150 ms
        if (std::abs(t.visualPos - t.stillVis) > 0.0015) {
            t.stillVis   = t.visualPos;
            t.stillSince = now;
        }
    }

    // ------------------------------------------------------------------------------------ captures

    // What changed on this face since its last capture? (Also keeps the commit listeners in sync with the set of
    // surfaces the face shows.) ws == nullptr: the wallpaper-only face. backgroundOnly: only what Hyprland's
    // pre-blur sees (background + bottom layers minus excluded ones).
    eChange CKickflip::faceChanged(const PHLMONITOR& mon, const PHLWORKSPACE& ws, SChangeTrack& tr, bool backgroundOnly) {
        const bool RIDE = config::bar() == config::eBar::RIDE && !backgroundOnly;
        uint64_t   sig = 1469598103934665603ULL, set = 1469598103934665603ULL, alphaSig = 1469598103934665603ULL;
        auto       mix  = [](uint64_t& h, uint64_t v) {
            h ^= v + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2);
        };
        auto mixd = [&mix](uint64_t& h, double d) {
            uint64_t b = 0;
            std::memcpy(&b, &d, sizeof(b));
            mix(h, b);
        };
        std::vector<SP<CWLSurfaceResource>> surfaces;
        auto                                addTree = [&surfaces](const SP<CWLSurfaceResource>& root) {
            if (!root)
                return;
            root->breadthfirst([&surfaces](SP<CWLSurfaceResource> s, const Vector2D&, void*) { surfaces.push_back(s); }, nullptr);
        };

        // layers shown on faces: background + bottom (minus excluded), top when the bar rides along
        for (int layer : {0, 1, 2}) {
            if (layer == 2 && !RIDE)
                continue;
            for (const auto& weak : mon->m_layerSurfaceLayers[layer]) {
                const auto LS = weak.lock();
                // background layers are all drawn (Hyprland's renderMonitorBackground); exclusion is bottom/top only
                if (!LS || (layer != 0 && config::excludedLayer(LS->m_namespace)))
                    continue;
                mix(set, (uint64_t)(uintptr_t)LS.get());
                const auto POS = LS->position(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
                mixd(sig, POS.x), mixd(sig, POS.y), mixd(sig, LS->alpha()[Desktop::View::LS_ALPHA_FADE]->value());
                if (const auto WL = LS->wlSurface(); WL)
                    addTree(WL->resource());
            }
        }
        if (ws && !backgroundOnly) {
            for (const auto& w : Desktop::windowState()->windows()) {
                if (!w || w->m_workspace != ws || !w->mapped() || ((w->m_state & Desktop::View::WINDOW_STATE_PINNED) && w->isFloating()))
                    continue;
                mix(set, (uint64_t)(uintptr_t)w.get());
                const auto POS = w->position(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
                const auto SZ  = w->size(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
                mixd(sig, POS.x), mixd(sig, POS.y), mixd(sig, SZ.x), mixd(sig, SZ.y);
                mixd(sig, w->presentation().alphaValue(Desktop::View::WINDOW_ALPHA_FADE)); // open/close fades: content
                mixd(alphaSig, w->presentation().alphaValue(Desktop::View::WINDOW_ALPHA_ACTIVE)); // focus fade
                mix(sig, Fullscreen::controller()->isFullscreen(w) ? 1 : 0);
                if (const auto WL = w->wlSurface(); WL)
                    addTree(WL->resource());
            }
        }
        mix(sig, set);
        mixd(sig, mon->m_transformedSize.x), mixd(sig, mon->m_transformedSize.y);

        if (set != tr.listenSig || tr.listeners.empty()) {
            tr.listeners.clear();
            tr.listenSig = set;
            WP<uint64_t> epoch = tr.epoch;
            for (const auto& surf : surfaces)
                tr.listeners.emplace_back(surf->m_events.commit.listen([epoch] {
                    if (const auto E = epoch.lock(); E)
                        ++*E;
                }));
            ++*tr.epoch; // the surface set changed
        }
        tr.pendingSig      = sig;
        tr.pendingAlphaSig = alphaSig;
        if (*tr.epoch != tr.capturedEpoch || sig != tr.capturedSig)
            return CHANGE_OTHER;
        return alphaSig != tr.capturedAlphaSig ? CHANGE_ALPHA : CHANGE_NONE;
    }

    // a capture showed the state faceChanged() last saw (epoch: the commit counter read before the capture;
    // commits during the capture, e.g. frame callbacks, count for the next frame)
    void CKickflip::markCaptured(SChangeTrack& tr, uint64_t epoch) {
        tr.capturedEpoch    = epoch;
        tr.capturedSig      = tr.pendingSig;
        tr.capturedAlphaSig = tr.pendingAlphaSig;
    }

    // the per-face wallpaper of a face (round 2), "" = the real wallpaper layer
    std::string CKickflip::faceWallpaper(const SFace& face) const {
        if (config::wallpapers().empty() || face.isNew)
            return {};
        return config::wallpaperFor(face.number);
    }

    void CKickflip::refreshWallpapers() {
        // every frame (render.pre) and on config reloads: `hyprctl eval` changes options without a config-reloaded
        // event, and walls must already have a workspace's picture the first time it is switched to. A few compares
        // unless something changed.
        const uint64_t EPOCH = config::wallpapersEpoch();
        const auto     FIT   = config::wallpaperFit();
        const auto     BG    = config::bg();
        if (EPOCH != m_wpEpoch || FIT != m_wpFit || BG.r != m_wpBg.r || BG.g != m_wpBg.g || BG.b != m_wpBg.b) {
            // a new set (deck change): the old textures are freed (faces still drawing one keep it alive)
            m_wpEpoch = EPOCH, m_wpFit = FIT, m_wpBg = BG;
            makeCurrent();
            m_wallpapers.clear();
            m_wpSizes.clear();
        }
        if (config::wallpapers().empty())
            return;
        // decode ahead at every monitor's size (again when a monitor changes size: a new mode, scale or rotation), so
        // the first switch (walls) and the first spin (faces) already have them
        for (const auto& m : State::monitorState()->monitors()) {
            if (!m || m->m_transformedSize.x < 2 || m->m_transformedSize.y < 2)
                continue;
            auto& size = m_wpSizes[m.get()];
            if (size == m->m_transformedSize)
                continue;
            size = m->m_transformedSize;
            for (const auto& w : config::wallpapers())
                m_wallpapers.prefetch(w.path, (int)std::lround(size.x), (int)std::lround(size.y), FIT, BG);
        }
    }

    // Per-face wallpapers at the hand-off: the face shows the target's image, but the screen at rest shows whatever
    // the wallpaper client (driven by longboard) has up. If the image had to change and the client's layer has not
    // committed since the switch, keep the flat last frame (k = 0: pixel-for-pixel the resting layout) for up to
    // wallpaper_wait seconds so the hand-off does not flash the previous workspace's wallpaper.
    bool CKickflip::handoffWaits(STransition& t, const Time::steady_tp& now) {
        const double WAIT = config::wallpaperWait();
        // walls draws the at-rest wallpaper itself, in the same frame: nothing to wait for
        if (m_walls.activeOn(t.monitor.lock()))
            return false;
        auto why = [&](const char* r) {
            if (config::debug() > 0 && !t.wpWaiting)
                logInfo(std::format("hand-off: no wait ({})", r));
            return false;
        };
        if (WAIT <= 0.0 || t.faces.empty())
            return why("wallpaper_wait 0");
        auto& face = faceAt(t, t.target);
        if (face.useSharedBackground || face.capturedWp.empty())
            return why("the target face shows the real layer");
        const auto START = faceWallpaper(faceAt(t, (int)std::lround(t.startPos)));
        if (START == face.capturedWp)
            return why("same image as the start face");
        if (t.wpTrack.listeners.empty())
            return why("no wallpaper layer to watch");
        // The client's first commits after a switch are not necessarily the new picture (measured: unrelated
        // frames come first), so go by the contract instead: longboard switches ~50-90 ms after the workspace
        // event and crossfades for transition_ms, so the new image is complete wallpaper_wait (= transition_ms +
        // 150 ms, set by hooks/install) after the switch - then wait for the layer to be quiet for a few frames.
        const double SINCE = seconds(t.wpSwitchAt, now);
        const bool   QUIET = seconds(t.wpLastChange, now) > 0.06;
        if ((SINCE >= WAIT && QUIET) || SINCE >= WAIT + 0.5) {
            if (config::debug() > 0 && t.wpWaiting)
                logInfo(std::format("hand-off: waited {:.0f} ms ({} commits since the switch{})", seconds(t.wpWaitStart, now) * 1000.0, *t.wpTrack.epoch - t.wpEpochAtSwitch,
                                    QUIET ? "" : ", still animating: bound reached"));
            return false;
        }
        if (!t.wpWaiting) {
            t.wpWaiting   = true;
            t.wpWaitStart = now;
            m_stats.handoffWaits++;
        }
        return true;
    }

    // every switch (new spin, keyboard retarget, swipe commit) re-arms the hand-off: only the client's commits
    // after THIS switch can mean the new workspace's image is up
    void CKickflip::armHandoff(STransition& t, const PHLMONITOR& mon) {
        if (config::wallpapers().empty())
            return;
        trackWallpaperLayer(t, mon);
        t.wpEpochAtSwitch = *t.wpTrack.epoch;
        t.wpSwitchAt      = Time::steadyNow();
        t.wpWaiting       = false;
    }

    // the wallpaper client's own layer: its commits tell the hand-off when the new workspace's image is up
    void CKickflip::trackWallpaperLayer(STransition& t, const PHLMONITOR& mon) {
        if (!t.wpTrack.listeners.empty() || !mon)
            return;
        WP<uint64_t> epoch = t.wpTrack.epoch;
        for (const auto& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND]) {
            const auto LS = weak.lock();
            if (!LS || !config::wallpaperLayer(LS->m_namespace))
                continue;
            if (const auto WL = LS->wlSurface(); WL && WL->resource())
                t.wpTrack.listeners.emplace_back(WL->resource()->m_events.commit.listen([epoch] {
                    if (const auto E = epoch.lock(); E)
                        ++*E;
                }));
        }
    }

    bool CKickflip::ensureCaptured(STransition& t, SFace& face, bool live) {
        const auto MON = t.monitor.lock();
        if (!MON)
            return false;
        const auto WS      = face.isNew ? nullptr : face.ws.lock();
        const bool BAR     = config::bar() == config::eBar::RIDE;
        // per-face wallpaper: this workspace's own image (decoded off-thread; until it is ready the face shows the
        // real wallpaper layer)
        const auto           WPPATH = faceWallpaper(face);
        SP<Render::ITexture> WPTEX;
        if (!WPPATH.empty())
            WPTEX = m_wallpapers.get(WPPATH, (int)MON->m_transformedSize.x, (int)MON->m_transformedSize.y, config::wallpaperFit(), config::bg());
        const std::string WPKEY = WPTEX ? WPPATH : std::string{};
        // an empty, destroyed or not-yet-created workspace shows the shared wallpaper face, unless it has its own
        // wallpaper. (Closing windows cannot be drawn on faces anyway: in workspace-scene renders a fadeout only
        // has a framebuffer while a workspace screen-share is running - Hyprland 0.57 makeSnapshotFB - so stock
        // fades and hypr-burn's fire end at the start of a flip on that face.)
        const bool EMPTYWS = !WS || (WS->getWindowCount() == 0 && !Fullscreen::controller()->hasFullscreen(WS));
        const bool SHARED  = EMPTYWS && WPKEY.empty();

        face.useSharedBackground = SHARED;
        auto& fb    = SHARED ? t.bgFb : face.fb;
        auto& track = SHARED ? t.bgTrack : face.track;
        const bool HAVE = SHARED ? (t.bgFb && t.bgFrame) : (face.fb && face.everCaptured && face.capturedWp == WPKEY);
        if (HAVE) {
            if (!live)
                return true; // snapshot mode: one capture per face
            const uint64_t LAST = SHARED ? t.bgFrame : face.capturedFrame;
            if (LAST == t.frame)
                return true; // already this frame (shared wallpaper face)
            const auto CHANGE = faceChanged(MON, EMPTYWS ? nullptr : WS, track);
            if (CHANGE == CHANGE_NONE) {
                m_stats.capturesSkipped++;
                return true; // nothing on it changed: the last capture is still exact
            }
            // only the focus-opacity fade moved (it re-rendered the target face on nearly every cube frame): refresh
            // it every other frame while the cube is out. Never near the hand-off (k small), where the face must be
            // exactly what Hyprland itself draws next.
            if (CHANGE == CHANGE_ALPHA && t.k > 0.05 && LAST + 1 == t.frame) {
                m_stats.alphaDeferred++;
                return true;
            }
        } else
            faceChanged(MON, EMPTYWS ? nullptr : WS, track); // set up listeners, remember the state we are about to capture

        // Hyprland's pre-blur of the background (wallpaper + bottom layers, cursor plasma excluded) is the same for
        // every face with the same wallpaper, but beginRender marks the isolated scene's blur dirty on each capture,
        // so every capture of a face with glass windows re-blurred the whole monitor (perf review
        // docs/perf/kickflip.md, finding 1). Each background (the real one, each per-face image) has its own scene;
        // its blur is reused while nothing it shows changed: same commits, layer set, positions and fades, and no
        // background/bottom layer fading out (those animate every frame).
        auto&          slot      = t.blurSlots[WPKEY];
        const bool     BGCHANGED = faceChanged(MON, nullptr, slot.blurTrack, true) != CHANGE_NONE || backgroundFading(MON);
        const bool     REUSE     = slot.blurValid && !BGCHANGED;
        const uint64_t BLUREPOCH = *slot.blurTrack.epoch;

        const uint64_t EPOCH = *track.epoch;
        std::string    err;
        m_renderer.timerBegin(CCubeRenderer::TIMER_CAPTURE);
        const bool OK = captureFace(MON, EMPTYWS ? nullptr : WS, fb, slot.scene,
                                    SCaptureOptions{.withTopLayers = BAR, .feedback = live, .reuseBlur = REUSE, .wallpaper = WPTEX}, err);
        m_renderer.timerEnd(CCubeRenderer::TIMER_CAPTURE);
        m_stats.captures++;
        // a finished blur after this capture is either the reused one or a fresh pre-blur of the current background
        const bool BLURNOW = OK && slot.scene && !slot.scene->blurDirty();
        if (BLURNOW && !REUSE) {
            markCaptured(slot.blurTrack, BLUREPOCH);
            m_stats.preBlurs++;
        } else if (BLURNOW)
            m_stats.blurReused++;
        slot.blurValid = BLURNOW && !backgroundFading(MON);
        if (!OK) {
            m_stats.captureFailures++;
            logWarn(std::format("capture of {} failed: {}", EMPTYWS ? std::string{"the wallpaper"} : "workspace " + wsName(WS), err));
            return false;
        }
        markCaptured(track, EPOCH);
        if (SHARED)
            t.bgFrame = t.frame;
        else {
            face.capturedFrame = t.frame;
            face.everCaptured  = true;
            face.capturedWp    = WPKEY;
        }
        return true;
    }

    void CKickflip::captureVisible(STransition& t) {
        const int  N    = (int)t.faces.size();
        const bool LIVE = config::faces() == config::eFaces::LIVE;
        const int  F    = (int)std::floor(t.visualPos);
        const int  I0   = faceIdx(t, F);
        const int  I1   = faceIdx(t, F + 1);
        if (N <= 0)
            return;
        ensureCaptured(t, t.faces[I0], LIVE);
        if (I1 != I0 && std::abs(t.visualPos - F) > 1e-4)
            ensureCaptured(t, t.faces[I1], LIVE);
        // wallpaper backdrop wants the wallpaper capture too (once)
        if (config::backdrop() == config::eBackdrop::WALLPAPER && !t.bgFrame) {
            SFace dummy{.isNew = true};
            ensureCaptured(t, dummy, false);
        }
    }

    // ------------------------------------------------------------------------------------- per frame

    void CKickflip::onPreChecks(PHLMONITOR mon) {
        if (mon && isActive() && (find(mon) || m_edgeDwell.monitor == mon))
            mon->m_solitaryClient.reset(); // no direct scanout while the cube or edge cue is visible
    }

    void CKickflip::onRenderPre(PHLMONITOR mon) {
        if (!mon)
            return;
        ++m_frameCounter;

        // workspace switch detection (one pointer compare per frame when idle)
        const auto ACTIVE = mon->m_activeWorkspace;
        auto       it     = m_lastActive.find(mon.get());
        if (it == m_lastActive.end() || m_lastActiveMon[mon.get()] != mon) {
            m_lastActive[mon.get()]    = {ACTIVE};
            m_lastActiveMon[mon.get()] = mon;
        } else if (it->second.ws != ACTIVE) {
            const auto FROM   = it->second.ws.lock();
            const auto NUMBER = it->second.number;
            it->second        = {ACTIVE};
            if (isActive())
                onWorkspaceSwitch(mon, FROM, ACTIVE, 0, NUMBER);
        }

        if (!isActive())
            return;
        refreshWallpapers(); // decode ahead as soon as the set (or a monitor's size) changes
        // walls: the background moves with the workspaces - repaint the whole monitor this frame (render.pre runs before
        // Hyprland gathers the frame's damage) while one of them slides / fades, and once more when it lands
        if (m_wallsAvailable && m_walls.needsFullFrame(mon))
            g_pHyprRenderer->damageMonitor(mon);
        STransition* t = find(mon);
        if (!t)
            return;

        std::string why;
        if (!canTurn(mon, why)) {
            end(*t, "can't turn any more: " + why, true);
            return;
        }
        if (mon->m_transformedSize != (t->bgFb ? t->bgFb->m_size : mon->m_transformedSize) && t->bgFb) {
            end(*t, "monitor size changed", true);
            return;
        }
        if (t->faces.empty()) {
            end(*t, "no faces", true);
            return;
        }

        const auto NOW = Time::steadyNow();
        if (seconds(t->watchFrom, NOW) > config::timeout() && !t->dragging && !t->posePos) {
            m_stats.watchdog++;
            end(*t, std::format("watchdog: still turning {:.1f}s after it was let go", seconds(t->watchFrom, NOW)), true);
            return;
        }

        // Pacing: outputs without vblank (DisplayLink/evdi) render as fast as they are asked to. Never step +
        // capture faster than the mode's refresh: an early frame keeps the cube as it is (the hook redraws it
        // from the last captures) and a timer brings the next frame at the right time.
        const double PERIOD = 1.0 / (m_testPaceHz > 0 ? m_testPaceHz : std::clamp((double)mon->m_refreshRate, 30.0, 240.0));
        if (t->frame != 0 && !t->posePos && seconds(t->lastFrame, NOW) < PERIOD * 0.8) {
            t->wakeAt = t->lastFrame + std::chrono::duration_cast<Time::steady_dur>(std::chrono::duration<double>(PERIOD));
            armTimer(std::max(0.001, seconds(NOW, *t->wakeAt)));
            m_stats.pacedFrames++;
            return;
        }
        t->wakeAt.reset();
        t->lastFrame = NOW;

        t->frame = m_frameCounter;
        t->frames++;
        if (!t->wpTrack.listeners.empty() && *t->wpTrack.epoch != t->wpLastEpoch) {
            t->wpLastEpoch  = *t->wpTrack.epoch;
            t->wpLastChange = NOW;
        }
        step(*t, NOW);
        postProgress(*t);
        postTurn(*t, mon, turn::TURNING);
        if (config::debug() >= 2)
            logInfo(std::format("frame {} t={:.3f} pos {:.4f} vis {:.4f} vel {:.4f} target {} k {:.4f}{}", t->frame, seconds(t->started, NOW), t->pos, t->visualPos, t->vel,
                                t->target, t->k, t->dragging ? " drag" : ""));

        if (!t->dragging && !t->posePos && t->pos == t->target && t->vel == 0 && t->k < 0.004 && t->holdAmt < 0.004) {
            if (handoffWaits(*t, NOW)) {
                // per-face wallpapers: hold the flat last frame until the wallpaper client shows the new image
                captureVisible(*t);
                requestNextFrame(*t);
                return;
            }
            const double DEG = 360.0 / (t->wrap && config::prism() && t->faces.size() >= 2 && t->faces.size() <= 6 ? (double)t->faces.size() : 4.0);
            const double MS  = seconds(t->releasedAt, NOW) * 1000.0;
            if (t->swipeLogIdx >= 0 && t->releasedAt != Time::steady_tp{}) {
                auto& L        = m_swipeLog[t->swipeLogIdx];
                L.overshootDeg = std::max(0.0, t->maxPast) * DEG;
                L.settleMs     = MS;
            }
            end(*t, std::format("settled (overshoot {:.1f} deg)", std::max(0.0, t->maxPast) * DEG), false);
            return;
        }

        m_renderer.pollTimers();
        captureVisible(*t);
        requestNextFrame(*t);
    }

    // Where the cube stands this frame: what the renderer draws and what turn.hpp tells Little Bro.
    SCubeFrame CKickflip::geometry(const STransition& t, const PHLMONITOR& mon, double& step) const {
        const int N = (int)t.faces.size();
        // 90-degree turns (a cube, whatever the number of workspaces), or with wrap + prism a true N-sided
        // prism of the ring (360/N degrees per face; N = 2 is a card flipping over)
        const bool PRISM = t.wrap && config::prism() && N >= 2 && N <= 6;
        step             = PRISM ? 2.0 * std::numbers::pi / N : std::numbers::pi / 2.0;

        SCubeFrame f;
        f.W        = mon->m_transformedSize.x;
        f.H        = mon->m_transformedSize.y;
        f.k        = t.k;
        f.ringN    = PRISM ? N : 0;
        f.focal    = (f.H / 2.0) / std::tan(config::fov() * std::numbers::pi / 360.0);
        // pull-back: at full presence the edge nearest the camera (at 45 degrees) stays inside the screen
        f.pullback = t.k * config::zoom() * (0.42 * f.W / 2.0 + 0.16 * f.focal) * (1.0 + 0.7 * t.holdAmt);
        if (PRISM) {
            // a prism whose edges stick out further than a cube's (N = 2, 3) pulls back by the difference
            const double A_N = N == 2 ? 0.0 : (f.W / 2.0) / std::tan(std::numbers::pi / N), R_N = (f.W / 2.0) / std::sin(std::numbers::pi / N);
            const double EXTRA = std::max(0.0, (R_N - A_N) - (std::numbers::sqrt2 - 1.0) * f.W / 2.0);
            f.pullback += t.k * config::zoom() * EXTRA * 0.6;
        }
        return f;
    }

    bool CKickflip::onRenderWorkspace(Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const Time::steady_tp& now) {
        if (!isActive() || m_transitions.empty())
            return false;
        STransition* t = find(mon);
        if (!t || t->faces.empty())
            return false;

        const int  N  = (int)t->faces.size();
        const int  F0 = (int)std::floor(t->visualPos);
        double     STEP;
        SCubeFrame f = geometry(*t, mon, STEP);
        f.spin     = t->visualPos - t->startPos;
        f.time     = seconds(t->started, now);
        f.monitorId = (int)mon->m_id;
        f.holo      = config::holo();
        f.rays      = config::rays();
        f.raysMix   = config::raysMix();
        {
            // ambient light: fades in after ~150 ms of the cube held still (a hold, a paused swipe), gone while it turns
            const double STILL = seconds(t->stillSince, now);
            const double A     = std::clamp((STILL - 0.15) / 0.5, 0.0, 1.0);
            f.raysAmbient      = A * A * (3.0 - 2.0 * A) * std::clamp(t->k / 0.6, 0.0, 1.0) * config::raysAmbient();
        }
        f.scale     = mon->m_scale;
        const auto M = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
        for (int i = 0; i < 9; ++i)
            f.pxToClip[i] = M[i];

        std::vector<SP<Render::IFramebuffer>> keep;
        auto texOf = [&](SFace& face) -> unsigned {
            const auto& FB = face.useSharedBackground ? t->bgFb : face.fb;
            if (!FB)
                return 0;
            keep.push_back(FB);
            return faceTexture(FB);
        };
        for (int i = F0 - 1; i <= F0 + 2; ++i) {
            if (!t->wrap && (i < 0 || i >= N))
                continue;
            auto&          face = faceAt(*t, i);
            const unsigned TEX  = texOf(face);
            if (!TEX)
                continue;
            SFaceDraw draw{TEX, (i - t->visualPos) * STEP, face.seed};
            if (t->carryBefore && i == t->carryFrom) {
                const double PROGRESS = (t->visualPos - t->carryFrom) * (t->target - t->carryFrom);
                // Fade the departing copy after perspective reveals the arriving face.
                const double MIX = std::clamp((PROGRESS - 0.32) / 0.26, 0.0, 1.0);
                if (MIX < 1.0) {
                    draw.before = faceTexture(t->carryBefore);
                    draw.beforeMix = 1.0 - MIX * MIX * (3.0 - 2.0 * MIX);
                    keep.push_back(t->carryBefore);
                }
            }
            f.faces.push_back(draw);
        }
        if (f.faces.empty())
            return false; // nothing captured yet: Hyprland renders this frame normally
        if (t->bgFb)
            keep.push_back(t->bgFb), f.wallpaperTex = faceTexture(t->bgFb);

        Render::IHyprRenderer::addPassElement(ctx, makeUnique<CCubePassElement>(std::move(f), std::move(keep)));
        t->wasDrawn = true;
        m_stats.frames++;
        renderOverlays(ctx, mon, now);
        if (const auto DIR = config::dumpDir(); !DIR.empty())
            Render::IHyprRenderer::addPassElement(ctx, makeUnique<CDumpPassElement>(DIR));
        return true;
    }

    void CKickflip::renderOverlays(Render::CRenderContext& ctx, PHLMONITOR mon, const Time::steady_tp& now) {
        constexpr auto MON_MODE = Render::eSceneMode::MONITOR;

        // special workspace on top (opened mid-flip): Hyprland's own dim + blur + windows
        if (mon->m_specialDim && mon->m_specialDim->value() != 0.F) {
            CRectPassElement::SRectData d;
            d.box   = {0, 0, mon->m_transformedSize.x, mon->m_transformedSize.y};
            d.color = CHyprColor(0, 0, 0, mon->m_specialDim->value());
            Render::IHyprRenderer::addPassElement(ctx, makeUnique<CRectPassElement>(d));
        }
        if (mon->m_specialBlur && mon->m_specialBlur->value() != 0.F) {
            CRectPassElement::SRectData d;
            d.box   = {0, 0, mon->m_transformedSize.x, mon->m_transformedSize.y};
            d.color = CHyprColor(0, 0, 0, 0);
            d.blur  = true;
            d.blurA = mon->m_specialBlur->value();
            Render::IHyprRenderer::addPassElement(ctx, makeUnique<CRectPassElement>(d));
        }
        for (const auto& weak : State::Workspace::state()->workspaces()) {
            const auto WS = weak.lock();
            if (!WS || WS->type() != Workspace::eWorkspaceType::SPECIAL || WS->m_monitor != mon || WS->m_alpha->value() <= 0.F)
                continue;
            if (Fullscreen::controller()->hasFullscreen(WS))
                access::renderWorkspaceWindowsFullscreen(ctx, mon, WS, now, MON_MODE);
            else
                access::renderWorkspaceWindows(ctx, mon, WS, now, MON_MODE);
        }

        // pinned floating windows stay on the glass
        for (const auto& w : Desktop::windowState()->windows()) {
            if (!w || !w->mapped() || w->isHidden())
                continue;
            if (!(w->m_state & Desktop::View::WINDOW_STATE_PINNED) || !w->isFloating())
                continue;
            if (!g_pHyprRenderer->shouldRenderWindow(w, mon))
                continue;
            access::renderWindow(ctx, w, mon, w->presentation().renderPresentation(MON_MODE), now, true, Render::RENDER_PASS_ALL);
        }

        // Little Bro is on no face (config::excludedLayer) and is drawn once, in front of the cube: by his own module
        // while it rides along, else flat, here
        const bool RIDES = Event::bus()->m_events.plugin.contains(turn::RIDER_EVENT);
        auto       rider = [](const PHLLS& ls) { return ls->m_namespace == turn::RIDER_LAYER; };
        for (int layer = 0; !RIDES && layer < 4; ++layer) {
            for (auto const& weak : mon->m_layerSurfaceLayers[layer]) {
                if (const auto LS = weak.lock(); LS && rider(LS))
                    access::renderLayer(ctx, LS, mon, now, false, false, false);
            }
        }

        // shell above the cube: the bar (fixed mode), overlay layers, every popup, drag icon
        if (config::bar() == config::eBar::FIXED) {
            for (auto const& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_TOP]) {
                if (const auto LS = weak.lock(); LS && !rider(LS))
                    access::renderLayer(ctx, LS, mon, now, false, false, false);
            }
            access::renderFadeouts(ctx, mon, Desktop::FADEOUT_PLANE_LAYER_TOP, nullptr, MON_MODE);
        }
        for (auto const& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY]) {
            if (const auto LS = weak.lock(); LS && !rider(LS))
                access::renderLayer(ctx, LS, mon, now, false, false, false);
        }
        access::renderFadeouts(ctx, mon, Desktop::FADEOUT_PLANE_LAYER_OVERLAY, nullptr, MON_MODE);
        for (auto const& layer : mon->m_layerSurfaceLayers) {
            for (auto const& weak : layer) {
                if (const auto LS = weak.lock(); LS)
                    access::renderLayer(ctx, LS, mon, now, true, false, false);
            }
        }
        access::renderFadeouts(ctx, mon, Desktop::FADEOUT_PLANE_POPUP, nullptr, MON_MODE);
        access::renderDragIcon(ctx, mon, now);
    }

    // --------------------------------------------------------------------------------------- gestures

    bool CKickflip::gestureBegin(uint32_t timeMs, uint32_t fingers) {
        const auto MON = Desktop::focusState()->monitor();
        std::string why;
        if (!MON || !canTurn(MON, why) || MON->m_activeSpecialWorkspace || !MON->m_activeWorkspace || isSpecial(MON->m_activeWorkspace))
            return false;

        static auto PCREATENEW = CConfigValue<Config::INTEGER>("gestures:workspace_swipe_create_new");
        auto        ORDER      = order(MON);
        const bool  WRAP       = wrapFor(MON, ORDER.size());
        const bool  CREATENEW  = PCREATENEW.good() && *PCREATENEW && !WRAP; // a closed ring has no "past the end"
        if (ORDER.size() < 2 && !CREATENEW)
            return false;

        // the strip: every workspace of the monitor in m+1 order, plus a fresh one past the end the way the
        // stock swipe offers it (create_new, last workspace numbered and not empty). With wrap it is a ring.
        std::vector<SFace> faces;
        for (const auto& ws : ORDER)
            faces.push_back(SFace{.ws = ws, .seed = faceSeed(ws, (int)faces.size())});
        if (CREATENEW && !ORDER.empty() && ORDER.back()->numberedID() && ORDER.back()->getWindowCount() > 0)
            faces.push_back(SFace{.isNew = true, .seed = 0.77F});
        const auto ACTIVEIT = std::ranges::find(ORDER, MON->m_activeWorkspace);
        if (ACTIVEIT == ORDER.end())
            return false;
        const int ACTIVEIDX = (int)(ACTIVEIT - ORDER.begin());

        STransition* t = find(MON);
        double       startPos = ACTIVEIDX;
        // a flip started while the previous one still settles: its settle is critically damped (no stacked bounce)
        const bool CHAINED = t && !t->dragging && (std::abs(t->vel) > 0.05 || std::abs(t->pos - t->target) > 0.02);
        if (t) {
            // grab the turning cube: map its position onto the full strip, keep captures we can reuse
            const int  NEAR   = (int)std::lround(t->pos);
            const auto NEARWS = t->faces.empty() ? nullptr : faceAt(*t, NEAR).ws.lock();
            const auto ITN    = NEARWS ? std::ranges::find(ORDER, NEARWS) : ORDER.end();
            startPos          = ITN != ORDER.end() ? (double)(ITN - ORDER.begin()) + (t->pos - NEAR) : ACTIVEIDX;
            t->base += NEAR - (int)std::lround(startPos);
            for (auto& nf : faces) {
                for (auto& of : t->faces)
                    if (!of.isNew && !nf.isNew && of.ws == nf.ws && of.fb) {
                        nf.fb            = of.fb;
                        nf.useSharedBackground = of.useSharedBackground;
                        nf.capturedWp    = of.capturedWp;
                        nf.everCaptured  = of.everCaptured;
                        nf.capturedFrame = of.capturedFrame;
                        of.fb.reset();
                        break;
                    }
            }
            for (auto& of : t->faces)
                if (of.fb)
                    makeCurrent(), of.fb->release();
            t->faces = std::move(faces);
            t->carryBefore.reset(); // it belongs to a face of the old strip
            m_stats.retargets++;
        } else {
            t        = create(MON, WRAP ? "swipe (ring)" : "swipe");
            t->faces = std::move(faces);
        }
        m_stats.gestures++;
        t->dragWorkspace = ACTIVEIDX;
        t->chained    = CHAINED;
        t->wrap       = WRAP;
        t->keyboard   = false;
        t->dragging   = true;
        t->hand.reset(); // fingers take over from a hand, never the other way round
        t->hold       = config::holdFingers() > 0 && (int)fingers == config::holdFingers();
        t->pos        = WRAP ? startPos : std::clamp(startPos, -0.4, (double)t->faces.size() - 0.6);
        t->visualPos  = t->pos;
        t->startPos   = t->pos;
        t->dragOrigin = t->pos;
        t->dragUnits  = 0;
        t->vel        = 0;
        t->target     = WRAP ? (int)std::lround(t->pos) : std::clamp((int)std::lround(t->pos), 0, (int)t->faces.size() - 1);
        t->watchFrom  = Time::steadyNow();
        t->tracker.reset();
        t->tracker.add(timeMs / 1000.0, t->pos);
        t->lastSampleT    = timeMs / 1000.0;
        t->lastSampleWall = Time::steadyNow();
        m_dragStartT      = timeMs / 1000.0;
        m_dragFingers     = fingers;
        m_dragMonitor     = MON;
        postBegin(*t, MON->m_activeWorkspace, MON->m_activeWorkspace, 0, false, "swipe");
        damage(*t);
        return true;
    }

    void CKickflip::gestureUpdate(double units, uint32_t timeMs) {
        const auto   MON = m_dragMonitor.lock();
        STransition* t   = MON ? find(MON) : nullptr;
        if (!t || !t->dragging)
            return;
        t->dragUnits += units;
        const double RAW = t->dragOrigin + t->dragUnits / config::swipeDistance();
        t->pos           = t->wrap ? RAW : physics::rubberBand(RAW, 0.0, (double)t->faces.size() - 1.0); // 1:1, a ring has no ends
        t->tracker.add(timeMs / 1000.0, t->pos);
        t->lastSampleT    = timeMs / 1000.0;
        t->lastSampleWall = Time::steadyNow();
        damage(*t);
    }

    void CKickflip::gestureEnd(uint32_t timeMs, bool canceled) {
        const auto   MON = m_dragMonitor.lock();
        STransition* t   = MON ? find(MON) : nullptr;
        m_dragMonitor.reset();
        if (!t || !t->dragging)
            return;
        t->dragging  = false;
        t->watchFrom = Time::steadyNow();
        // velocity at lift-off (libinput's end event carries the lift time); robust: lift-off tail trimmed
        const double TEND = timeMs / 1000.0;
        const auto   REL  = canceled ? physics::SRelease{} : t->tracker.release(TEND);
        const double V    = std::clamp(t->hand && !canceled ? t->hand->velocity() : REL.vel, -40.0, 40.0);
        int          LO = 0, HI = (int)t->faces.size() - 1;
        if (t->wrap)
            LO = 1, HI = 0; // no ends
        // a flick never creates a workspace: the "new" face is only a target if the fingers, or the hand, dragged onto it
        else if (!t->faces.empty() && t->faces.back().isNew && (t->hand ? t->dragOrigin + hand::decide(t->hand->place()) : t->pos) < HI - 0.5)
            HI--;
        const bool              MOMENTUM = config::momentumFlick() && !t->hand;
        physics::SFlickDecision D;
        // a hand counts from the desktop in use, even while the cube is still on its way there
        const int TURNS = (int)t->faces.size();
        const int FROM  = !t->hand ? (int)std::lround(t->dragOrigin) :
            t->wrap                ? t->dragWorkspace + TURNS * (int)std::lround((t->dragOrigin - t->dragWorkspace) / TURNS) :
                                     t->dragWorkspace;
        if (canceled) {
            D.base = D.target = t->wrap ? FROM : std::clamp(FROM, LO, HI);
            D.why             = "canceled";
        } else if (t->hand) {
            D.base = D.target = FROM + hand::decide(t->hand->place());
            if (LO <= HI)
                D.target = std::clamp(D.target, LO, HI);
            D.projected = t->pos;
            D.why       = "hand";
        } else if (MOMENTUM)
            D = physics::flickDecide(t->pos, V, config::flickParams(), LO, HI);
        else
            D = physics::singleFlickDecide(t->pos, V, t->dragWorkspace, LO, HI);
        // the spring starts with the release velocity, softly limited so a hard flick lands without ringing (the
        // flick decision above used the real one)
        const auto ST = config::settle();
        t->vel        = physics::softClamp(V, ST.carryMax);
        t->target     = D.target;
        t->travelSign = t->target > t->pos ? 1.0 : t->target < t->pos ? -1.0 : (t->vel >= 0 ? 1.0 : -1.0);
        t->maxPast    = 0;
        t->releasedAt = Time::steadyNow();

        // the per-swipe record (hyprctl kickflip): what his swipes produce
        SSwipeLog L;
        {
            char       buf[16] = {0};
            const auto NOW     = std::time(nullptr);
            std::tm    tmv{};
            localtime_r(&NOW, &tmv);
            std::strftime(buf, sizeof(buf), "%H:%M:%S", &tmv);
            L.when = buf;
        }
        L.fingers    = m_dragFingers;
        L.duration   = std::max(0.0, TEND - m_dragStartT);
        L.travel     = t->pos - t->dragOrigin;
        L.releasePos = t->pos;
        L.rel        = REL;
        L.dec        = D;
        L.from       = MOMENTUM || canceled ? (int)std::lround(t->dragOrigin) : t->dragWorkspace;
        L.preset     = t->hand ? "hand" : MOMENTUM ? config::flickPresetName() : "one";
        L.canceled   = canceled;
        L.wrap       = t->wrap;
        L.carried    = t->vel;
        L.settle     = ST.name + (t->chained ? " (chained: critical)" : "");
        t->swipeLogIdx = (int)(m_swipeLogN % m_swipeLog.size());
        m_swipeLog[m_swipeLogN % m_swipeLog.size()] = L;
        m_swipeLogN++;
        if (config::debug() > 0)
            logInfo(std::format("swipe released at {:.3f} faces, v {:.2f} faces/s (raw {:.2f}, {} pts, {} trimmed{}) -> face {} ({})", t->pos, V, REL.rawVel, REL.used,
                                REL.trimmed, REL.held ? ", held" : "", t->target, D.why));
        {
            const int  NR   = (int)t->faces.size();
            const bool SEAM = t->wrap && NR > 0 && (int)std::floor(t->dragOrigin / NR + 1e-9) != (int)std::floor((double)t->target / NR);
            const auto FROMWS = MON->m_activeWorkspace;
            postEnd(*t, "retarget");
            postBegin(*t, FROMWS, t->faces.empty() ? nullptr : faceAt(*t, t->target).ws.lock(), t->target > t->dragOrigin + 1e-6 ? 1 : (t->target < t->dragOrigin - 1e-6 ? -1 : 0), SEAM,
                      "swipe");
        }
        commitTarget(*t);
        if (t = find(MON); t) // its desktop may have gone to another monitor meanwhile, which ends the turn
            damage(*t);
    }

    // "pick TIME" "move TIME FACES" "drop TIME FACES" "cancel", from High Five's helper (highfive/helper/main.cpp). TIME is
    // when the picture was taken, on the clock nowSeconds() reads; FACES is how far the hand has turned the cube, to the
    // person's right. The same way round as a finger on the touchpad, with the same setting to turn it around.
    std::string CKickflip::handCommand(const std::string& args) {
        std::istringstream in(args);
        std::string        what;
        double             taken = 0, faces = 0;
        in >> what >> taken >> faces;
        const bool PLACE = !in.fail() && std::isfinite(faces);
        const double NOW = nowSeconds();
        taken            = std::clamp(taken, NOW - 0.5, NOW);
        const auto   MON = m_dragMonitor.lock();
        STransition* t   = MON ? find(MON) : nullptr;
        if (what == "pick") {
            if (t && t->dragging)
                return "no: something else is turning the cube";
            if (!gestureBegin(handMs(taken), 0))
                return "no: there is nothing to turn here";
            t = find(m_dragMonitor.lock());
            t->hand.emplace();
            t->hand->sample(taken, 0);
            return "ok";
        }
        if (!t || !t->dragging || !t->hand)
            return "no: the hand does not hold the cube";
        if (what == "cancel") {
            gestureEnd(handMs(NOW), true);
            return "ok";
        }
        if (what == "move" || what == "drop") {
            static auto  PINVERT = CConfigValue<Config::INTEGER>("gestures:workspace_swipe_invert");
            const double X       = (PINVERT.good() && *PINVERT) ? -faces : faces;
            if (!PLACE)
                return "no: that is not a place";
            t->hand->sample(taken, X);
            t->lastSampleT    = taken;
            t->lastSampleWall = Time::steadyNow();
            damage(*t);
            if (what == "drop")
                gestureEnd(handMs(NOW), false);
        } else
            return "no: pick, move, drop or cancel";
        return "ok";
    }

    // switch the monitor to the face the cube settles on (like the stock swipe: at release)
    void CKickflip::commitTarget(STransition& t) {
        const auto MON = t.monitor.lock();
        if (!MON || t.faces.empty() || (!t.wrap && (t.target < 0 || t.target >= (int)t.faces.size())))
            return;
        auto&        face = faceAt(t, t.target);
        PHLWORKSPACE ws   = face.isNew ? nullptr : face.ws.lock();
        if (face.isNew) {
            // next free numbered id after the last workspace of this monitor
            uint32_t id = 1;
            for (int i = t.target - 1; i >= 0; --i) {
                if (const auto W = t.faces[i].ws.lock(); W && W->numberedID()) {
                    id = *W->numberedID() + 1;
                    break;
                }
            }
            auto taken = [](uint32_t candidate) {
                for (const auto& weak : State::Workspace::state()->workspaces()) {
                    const auto W = weak.lock();
                    if (W && W->numberedID() && *W->numberedID() == candidate)
                        return true;
                }
                return false;
            };
            while (taken(id))
                ++id;
            ws = State::Workspace::state()->createNumbered(Workspace::SWorkspaceNumberedID{id}, MON);
            if (!ws) {
                t.target = std::clamp(t.target - 1, 0, (int)t.faces.size() - 1);
                return commitTarget(t);
            }
            face.ws     = ws;
            face.number = workspaceNumber(ws);
            face.isNew  = false;
        }
        if (!ws || ws == MON->m_activeWorkspace)
            return;
        if (ws->m_monitor != MON) {
            end(t, "target workspace moved to another monitor", true);
            return;
        }
        const auto OLD = MON->m_activeWorkspace;
        armHandoff(t, MON);
        // A hand is nowhere near the mouse. Like a key, it leaves the display in use alone, wherever the pointer lies.
        MON->changeWorkspace(ws, false, t.hand.has_value());
        ws->ready();
        warpStock(ws);
        warpStock(OLD);
        m_lastActive[MON.get()] = {MON->m_activeWorkspace}; // our own switch: not a new spin
        g_pInputManager->unconstrainMouse();
        if (!t.hand)
            g_pInputManager->refocus();
    }

    // ------------------------------------------------------------------------------------- status

    // ---------------------------------------------------------------------------------------- socket2 events

    namespace {
        std::string wsLabel(const PHLWORKSPACE& ws) {
            if (!ws)
                return "-";
            return ws->numberedID() ? std::to_string(*ws->numberedID()) : ws->displayName();
        }
        void post(const std::string& data) {
            if (const auto& S2 = IPC::Socket2::sock(); S2)
                S2->postEvent(IPC::Socket2::SEvent{.event = "kickflip", .data = data});
        }
    }

    void CKickflip::postBegin(STransition& t, const PHLWORKSPACE& from, const PHLWORKSPACE& to, int dir, bool wrapSeam, const char* source) {
        const auto MON = t.monitor.lock();
        post(std::format("begin,{},{},{},{},{},{}", MON ? MON->m_name : std::string{"?"}, wsLabel(from), wsLabel(to), dir, wrapSeam ? 1 : 0, source));
        t.lastPostedPos = 1e9;
    }

    void CKickflip::postEnd(STransition& t, const char* outcome) {
        const auto MON = t.monitor.lock();
        const auto WS  = t.faces.empty() ? nullptr : faceAt(t, t.target).ws.lock();
        post(std::format("end,{},{},{}", MON ? MON->m_name : t.monitorName, wsLabel(WS ? WS : (MON ? MON->m_activeWorkspace : nullptr)), outcome));
    }

    // POS = the fractional position in the monitor's workspace order (0 = its first workspace; a ring wraps modulo
    // its size), at most once per cube frame and only when it moved
    void CKickflip::postProgress(STransition& t) {
        if (std::abs(t.visualPos - t.lastPostedPos) < 0.002 || t.faces.empty())
            return;
        t.lastPostedPos = t.visualPos;
        const auto MON  = t.monitor.lock();
        auto       ORDER = order(MON);
        // strip index -> position in the monitor's order (keyboard paths are partial strips)
        const int  F    = (int)std::floor(t.visualPos);
        const auto WS0  = faceAt(t, F).ws.lock();
        const auto IT   = WS0 ? std::ranges::find(ORDER, WS0) : ORDER.end();
        double     pos  = IT != ORDER.end() ? (double)(IT - ORDER.begin()) + (t.visualPos - F) : t.visualPos;
        if (t.wrap && !ORDER.empty())
            pos = std::fmod(std::fmod(pos, (double)ORDER.size()) + ORDER.size(), (double)ORDER.size());
        post(std::format("progress,{},{:.3f}", MON ? MON->m_name : std::string{"?"}, pos));
    }

    void CKickflip::postTurn(STransition& t, const PHLMONITOR& mon, int flags) const {
        if (!m_turnEvent)
            return;
        if (!mon || t.faces.empty()) {
            // The watchdog can find a dead monitor. Finish the last frame we actually
            // sent, without asking the missing display for its geometry.
            if (!(flags & turn::TURNING) && t.lastTurn.is(turn::TURNING)) {
                t.lastTurn.flags = 0;
                (void)m_turnEvent->emit(turn::pack<Event::CEventBus::CCustomEvent::ValidVariant>(t.monitor, t.lastTurn));
            }
            return;
        }
        auto&       out = t.lastTurn;
        const auto  F  = geometry(t, mon, out.step);
        const auto  ST = config::settle();
        const auto  SP = t.chained && ST.chainCritical ? physics::chained(ST.spring) : ST.spring;
        const double M = std::max(SP.mass, 0.0001), TS = t.keyboard ? config::spinSpeed() : 1.0;
        const bool  DRAG = t.dragging || t.posePos;
        out.flags     = flags | (DRAG ? turn::DRAGGING : 0) | (t.hold && DRAG ? turn::HOLD : 0) | (t.keyboard ? turn::KEYBOARD : 0);
        out.target    = t.target + t.base;
        out.pos       = t.pos + t.base;
        out.visual    = t.visualPos + t.base;
        out.vel       = t.vel;
        out.ring      = F.ringN;
        out.w         = F.W;
        out.h         = F.H;
        out.focal     = F.focal;
        out.pullback  = F.pullback;
        out.stiffness = SP.stiffness / M * TS * TS;
        out.damping   = SP.damping / M * TS;
        (void)m_turnEvent->emit(turn::pack<Event::CEventBus::CCustomEvent::ValidVariant>(PHLMONITORREF{mon}, out));
    }

    std::string CKickflip::statusJson() {
        const auto ST = config::settle();
        const auto FP = config::flickParams();
        const auto wp = m_wallpapers.status();
        const auto diagnostics = std::format(
            R"("faces":"{}","wallpapers":{{"ready":{},"decoding":{},"failed":{},"handoff_waits":{}}},"last":"{}","status":"{}")",
            config::faces() == config::eFaces::LIVE ? "live" : "snapshot", wp.ready, wp.decoding, wp.failed, m_stats.handoffWaits,
            escapeJSONStrings(m_stats.lastEnd), escapeJSONStrings(status()));
        return std::format("{{{},\"version\": \"{}\", \"active\": {}, \"enabled\": {}, \"wrap\": {}, \"prism\": {}, \"walls\": {}, \"settle\": {{\"name\": \"{}\", "
                           "\"stiffness\": {:.1f}, \"damping\": {:.2f}, \"mass\": {:.2f}, \"damping_ratio\": {:.2f}}}, \"spring\": {{\"stiffness\": {:.1f}, \"damping\": {:.2f}, "
                           "\"mass\": {:.2f}}}, \"flick\": {{\"mode\": \"{}\", \"preset\": \"{}\", \"velocity\": {:.2f}, \"projection\": {:.3f}}}, \"spinning\": {}}}\n",
                           diagnostics, KICKFLIP_VERSION, isActive() ? "true" : "false", config::enabled() ? "true" : "false", config::wrap() ? "true" : "false",
                           config::prism() ? "true" : "false", m_wallsAvailable && m_walls.wanted() ? "true" : "false", ST.name, ST.spring.stiffness, ST.spring.damping,
                           ST.spring.mass, physics::dampingRatio(ST.spring), ST.spring.stiffness, ST.spring.damping, ST.spring.mass,
                           config::momentumFlick() ? "momentum" : "one", config::flickPresetName(), FP.minVel,
                           FP.projection, m_transitions.empty() ? "false" : "true");
    }

    std::string CKickflip::status() {
        std::ostringstream o;
        o << std::format("kickflip {} {}\n", KICKFLIP_VERSION, isActive() ? (config::enabled() ? "active" : "disabled (plugin:kickflip:enabled)") : "INERT");
        const auto SP = config::spring();
        o << std::format("spring: mass {:.2f} stiffness {:.1f} damping {:.1f} ({})\n", SP.mass, SP.stiffness, SP.damping, SP.source);
        o << std::format("faces: {} | backdrop: {} | bar: {} | zoom {:.2f} fov {:.0f}\n", config::faces() == config::eFaces::LIVE ? "live" : "snapshot",
                         (int)config::backdrop(), config::bar() == config::eBar::FIXED ? "fixed" : "ride", config::zoom(), config::fov());
        o << std::format("transitions: {} total ({} switches, {} swipes, {} retargets, {} aborted, {} watchdog), longest {:.3f}s, cube frames {}\n", m_stats.transitions,
                         m_stats.keyboard, m_stats.gestures, m_stats.retargets, m_stats.aborted, m_stats.watchdog, m_stats.maxDurationS, m_stats.frames);
        o << std::format("captures: {} ({} failed), unchanged faces not re-rendered: {}, paced (early) frames skipped: {}\n", m_stats.captures, m_stats.captureFailures,
                         m_stats.capturesSkipped, m_stats.pacedFrames);
        o << std::format("background blur: {} computed, {} reused; opacity-only refreshes deferred: {}\n", m_stats.preBlurs, m_stats.blurReused, m_stats.alphaDeferred);
        {
            const auto ST = config::settle();
            o << std::format("settle: {} (stiffness {:.0f}, damping {:.1f}, mass {:.2f}: damping ratio {:.2f}; carry-in <= {}) | chained flips: {}\n", ST.source,
                             ST.spring.stiffness, ST.spring.damping, ST.spring.mass, physics::dampingRatio(ST.spring),
                             ST.carryMax > 0 ? std::format("{:.1f} faces/s", ST.carryMax) : std::string{"unlimited"},
                             ST.chainCritical ? "critically damped" : "the same spring (round 2)");
        }
        {
            const auto FP = config::flickParams();
            o << std::format("flick: {} / {} (flick_velocity {:.2f} faces/s, flick_projection {:.3f}s, max_flick {}) | wrap: {}{} | holo {:.2f} rays {:.2f} | swipe distance {:.0f}\n",
                             config::momentumFlick() ? "momentum" : "one", config::flickPresetName(), FP.minVel, FP.projection, FP.maxFlick, config::wrap() ? "on" : "off", config::wrap() && config::prism() ? " (prism)" : "",
                             config::holo(), config::rays(), config::swipeDistance());
        }
        if (!config::wallpapers().empty())
            o << m_wallpapers.status().line() << std::format(" | hand-off waits {}\n", m_stats.handoffWaits);
        o << (m_wallsAvailable ? m_walls.statusLine() : std::string{"walls: unavailable (background hook not installed)"}) << "\n";
        // who chose these values: the fragment says (deck, Send level, rig), so a weaker look on battery is explained
        if (const auto P = config::profile(); !P.empty())
            o << "set by: " << P << "\n";
        // the last swipes, newest first: how fast the fingers were going at lift-off and what that decided
        for (size_t k = 0; k < std::min(m_swipeLogN, m_swipeLog.size()); ++k) {
            const auto& L = m_swipeLog[(m_swipeLogN - 1 - k) % m_swipeLog.size()];
            o << std::format("swipe {} {}f {:.2f}s travel {:+.2f} | v {:+.2f} f/s (raw {:+.2f}, ref {:+.2f}, {} pts/{:.0f} ms, {} trimmed{}) | proj {:+.2f} -> {:+d} face{} ({}){} [{}] | settle {}: carried {:+.2f} f/s, {}\n",
                             L.when, L.fingers, L.duration, L.travel, L.rel.vel, L.rel.rawVel, L.rel.refVel, L.rel.used, L.rel.span * 1000.0, L.rel.trimmed,
                             L.rel.held ? ", held" : "", L.dec.projected - L.from, L.dec.target - L.from, std::abs(L.dec.target - L.from) == 1 ? "" : "s", L.dec.why,
                             L.wrap ? " ring" : "", L.preset, L.settle, L.carried,
                             L.overshootDeg >= 0 ? std::format("overshoot {:.1f} deg, settled in {:.0f} ms", L.overshootDeg, L.settleMs) : std::string{"still settling / grabbed"});
        }
        o << m_renderer.statsLine() << "\n";
        if (!m_stats.lastEnd.empty())
            o << "last: " << m_stats.lastEnd << "\n";
        for (const auto& t : m_transitions) {
            const auto MON = t->monitor.lock();
            o << std::format("running on {}: pos {:.3f} vel {:.3f} target {} / {} faces, k {:.3f}, {}{}\n", MON ? MON->m_name : "?", t->pos, t->vel, t->target, t->faces.size(), t->k,
                             t->dragging ? "dragging, " : "", t->origin);
        }
        o << (m_renderer.hasBackdrop() ? "backdrop cache: allocated\n" : "backdrop cache: none\n");
        return o.str();
    }

    // ------------------------------------------------------------------------------------ test driver

    void CKickflip::feedTest() {
        if (m_testEvents.empty() || m_testIndex >= m_testEvents.size())
            return;
        const double T = seconds(m_testStart, Time::steadyNow());
        while (m_testIndex < m_testEvents.size() && m_testEvents[m_testIndex].at <= T) {
            const auto&    E  = m_testEvents[m_testIndex++];
            const uint32_t MS = (uint32_t)(std::fmod(nowSeconds(), 4000000.0) * 1000.0);
            if (!g_pInputManager)
                break;
            if (E.kind == 0)
                g_pInputManager->onSwipeBegin(IPointer::SSwipeBeginEvent{.timeMs = MS, .fingers = E.fingers});
            else if (E.kind == 1)
                g_pInputManager->onSwipeUpdate(IPointer::SSwipeUpdateEvent{.timeMs = MS, .fingers = E.fingers, .delta = Vector2D{E.dx, 0.0}});
            else
                // `cancelled`: Hyprland's API field name (IPointer::SSwipeEndEvent), kept as is
                g_pInputManager->onSwipeEnd(IPointer::SSwipeEndEvent{.timeMs = MS, .cancelled = false});
        }
        if (m_testIndex >= m_testEvents.size()) {
            m_testEvents.clear();
            m_testIndex = 0;
        }
    }

    // "swipe FINGERS SEG[,SEG...]" with SEG = [m]DX:MS[:HOLDMS] (m = negative, i.e. fingers moving left =
    // next workspace with the default workspace_swipe_invert): move DX touchpad units over MS milliseconds
    // (events every 8 ms, like a 125 Hz touchpad), then hold; the end event follows the last segment.
    // "pose POS K" / "pose off": freeze a transition on the focused monitor (screenshots).
    std::string CKickflip::testCommand(const std::string& args) {
        std::istringstream in(args);
        std::string        cmd;
        in >> cmd;
        if (cmd == "swipe") {
            uint32_t    fingers = 3;
            std::string segs;
            in >> fingers >> segs;
            if (segs.empty())
                return "usage: kickflip test swipe FINGERS DX:MS[:HOLD],...";
            m_testEvents.clear();
            m_testIndex = 0;
            double t    = 0.0;
            m_testEvents.push_back({t, 0, 0, fingers});
            std::istringstream ss(segs);
            std::string        seg;
            while (std::getline(ss, seg, ',')) {
                double dx = 0, ms = 0, hold = 0;
                // "m" = minus: hyprctl would take a leading '-' for one of its own flags
                double sign = 1.0;
                if (!seg.empty() && (seg[0] == 'm' || seg[0] == 'M')) {
                    sign = -1.0;
                    seg  = seg.substr(1);
                }
                if (std::sscanf(seg.c_str(), "%lf:%lf:%lf", &dx, &ms, &hold) < 2)
                    return "bad segment: " + seg;
                dx *= sign;
                const int STEPS = std::max(1, (int)std::lround(ms / 8.0));
                for (int i = 0; i < STEPS; ++i) {
                    t += ms / 1000.0 / STEPS;
                    m_testEvents.push_back({t, 1, dx / STEPS, fingers});
                }
                t += hold / 1000.0;
            }
            t += 0.004;
            m_testEvents.push_back({t, 2, 0, fingers});
            m_testStart = Time::steadyNow();
            armTimer(0.001);
            return std::format("ok: {} events over {:.0f} ms", m_testEvents.size(), t * 1000.0);
        }
        if (cmd == "pose") {
            std::string a;
            in >> a;
            const auto MON = Desktop::focusState()->monitor();
            if (!MON)
                return "no monitor";
            auto* t = find(MON);
            if (a == "off") {
                if (t) {
                    t->posePos.reset();
                    t->poseK.reset();
                    damage(*t);
                }
                return "ok";
            }
            double pos = std::atof(a.c_str()), k = 1.0;
            in >> k;
            if (!t) {
                auto ORDER = order(MON);
                if (ORDER.empty())
                    return "no workspaces";
                t = create(MON, "pose");
                t->wrap = wrapFor(MON, ORDER.size());
                for (const auto& ws : ORDER)
                    t->faces.push_back(SFace{.ws = ws, .seed = faceSeed(ws, (int)t->faces.size())});
                const auto IT = std::ranges::find(ORDER, MON->m_activeWorkspace);
                t->startPos   = IT != ORDER.end() ? (double)(IT - ORDER.begin()) : 0.0;
                t->target     = (int)t->startPos;
            }
            t->posePos = t->startPos + pos;
            t->poseK   = k;
            damage(*t);
            return std::format("ok: pose {:.3f} k {:.2f}", *t->posePos, k);
        }
        if (cmd == "pace-hz") {
            in >> m_testPaceHz;
            return std::format("ok: pacing {}", m_testPaceHz > 0 ? std::format("{:.0f} Hz", m_testPaceHz) : std::string{"from the refresh rate"});
        }
        if (cmd == "drop") {
            dropAll("test drop");
            return "ok";
        }
        if (cmd == "reset-stats") {
            m_stats = {};
            m_renderer.resetStats();
            return "ok";
        }
        return "unknown test command (swipe, pose, pace-hz, drop, reset-stats)";
    }
}

#pragma GCC visibility pop

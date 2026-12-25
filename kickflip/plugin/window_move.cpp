#include "manager.hpp"

#include <hyprland/src/config/shared/actions/ConfigActions.hpp>
#include <hyprland/src/desktop/state/FocusState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/layout/LayoutManager.hpp>
#include <hyprland/src/layout/supplementary/DragController.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/pass/RectPassElement.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/state/WorkspaceState.hpp>
#include <hyprland/src/state/workspace/Resolver.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <algorithm>

#pragma GCC visibility push(hidden)

namespace kickflip {

    namespace {
        using namespace std::chrono_literals;
        constexpr double EDGE_THRESHOLD = 2.0; // logical pixels, including the last reachable pixel
        constexpr double GLOW_WIDTH = 12.0;
        constexpr double GLOW_HEIGHT = 112.0;

        PHLWORKSPACE adjacentWorkspace(const PHLMONITOR& mon, int direction) {
            const auto TARGET = State::Workspace::resolver()->getWorkspaceTargetFromString(direction < 0 ? "m-1" : "m+1", mon);
            if (!TARGET.valid())
                return nullptr;
            const auto WS = State::Workspace::state()->query().identity(*TARGET.id, TARGET.address, TARGET.type).run();
            return WS && WS->m_monitor == mon && WS != mon->m_activeWorkspace ? WS : nullptr;
        }

        bool hasMonitorBeyond(const PHLMONITOR& mon, int direction) {
            const auto POS = mon->position(), SIZE = mon->size();
            return std::ranges::any_of(State::monitorState()->monitors(), [&](const auto& other) {
                if (other == mon || !other->m_enabled || other->isMirror())
                    return false;
                const auto OTHER = other->position(), EXTENT = other->size();
                if (OTHER.y >= POS.y + SIZE.y || OTHER.y + EXTENT.y <= POS.y)
                    return false;
                return direction < 0 ? OTHER.x < POS.x : OTHER.x + EXTENT.x > POS.x + SIZE.x;
            });
        }

        CBox glowBox(const PHLMONITOR& mon, int direction, double width) {
            const auto SIZE = mon->size();
            const auto HEIGHT = std::min(GLOW_HEIGHT, SIZE.y);
            return {direction < 0 ? 0 : SIZE.x - width, (SIZE.y - HEIGHT) * 0.5, width, HEIGHT};
        }

        template <typename F>
        void guardedDrag(F&& action) {
            try {
                action();
            } catch (const std::exception& e) { goInert(std::string("window drag: ") + e.what()); } catch (...) {
                goInert("unknown exception during window drag");
            }
        }
    }

    bool CKickflip::moveFocusedWindow(int direction) {
        const auto MON = Desktop::focusState()->monitor();
        const auto WINDOW = Desktop::focusState()->window();
        if (!MON || !WINDOW)
            return true;

        if (!config::enabled() || MON->m_activeSpecialWorkspace || WINDOW->m_workspace != MON->m_activeWorkspace)
            return false; // let the stock action handle these cases

        const auto FROM = MON->m_activeWorkspace;
        const auto TO = adjacentWorkspace(MON, direction);
        if (!TO)
            return true;

        // Once Hyprland moves the window, the first frame would otherwise be a blank
        // departing face while perspective still hides the arriving one.
        SP<Render::IFramebuffer> before;
        std::string why;
        if (canTurn(MON, why) && !(WINDOW->m_state & Desktop::View::WINDOW_STATE_PINNED)) {
            STransition capture{.monitor = MON};
            SFace outgoing{.ws = FROM};
            if (ensureCaptured(capture, outgoing, false))
                before = std::move(outgoing.fb);
        }
        if (Config::Actions::moveToWorkspace(TO, false, WINDOW) && MON->m_activeWorkspace == TO) {
            carryWindow(MON, FROM, TO, direction);
            if (auto* transition = find(MON); transition && before) {
                const int SOURCE = transition->target - direction;
                if ((transition->wrap || (SOURCE >= 0 && SOURCE < (int)transition->faces.size())) && faceAt(*transition, SOURCE).ws == FROM) {
                    transition->carryFrom   = SOURCE;
                    transition->carryBefore = std::move(before);
                }
            }
        }
        return true;
    }

    void CKickflip::carryWindow(const PHLMONITOR& mon, const PHLWORKSPACE& from, const PHLWORKSPACE& to, int direction) {
        // The window already belongs to the arriving workspace. Invalidate both faces in case a
        // quickly repeated move reuses a snapshot from before that change.
        if (auto* transition = find(mon))
            for (auto& face : transition->faces)
                if (face.ws == from || face.ws == to)
                    face.everCaptured = false;

        m_lastActive[mon.get()] = {to};
        m_lastActiveMon[mon.get()] = mon;
        onWorkspaceSwitch(mon, from, to, direction);
    }

    void CKickflip::initWindowDrag() {
        m_edgeTimer = makeShared<CEventLoopTimer>(std::nullopt, [this](SP<CEventLoopTimer>, void*) {
            guardedDrag([&] { tickEdgeDwell(); });
        }, nullptr);
        g_pEventLoopManager->addTimer(m_edgeTimer);

        const auto& DRAG = g_layoutManager->dragController();
        m_dragMotion = DRAG->m_events.motion.listen([this] { guardedDrag([&] { onWindowDragMotion(); }); });
        m_dragEnded = DRAG->m_events.ended.listen([this] { guardedDrag([&] { cancelEdgeDwell(); }); });
    }

    void CKickflip::shutdownWindowDrag() {
        m_dragMotion.reset();
        m_dragEnded.reset();
        cancelEdgeDwell();
        if (m_edgeTimer) {
            m_edgeTimer->cancel();
            if (g_pEventLoopManager)
                g_pEventLoopManager->removeTimer(m_edgeTimer);
            m_edgeTimer.reset();
        }
    }

    void CKickflip::onWindowDragMotion() {
        const auto& DRAG = g_layoutManager->dragController();
        const auto TARGET = DRAG->target();
        const auto WINDOW = TARGET ? TARGET->window() : nullptr;
        const auto MON = WINDOW ? WINDOW->m_monitor.lock() : nullptr;

        if (!isActive() || !config::enabled() || !config::edgeFlip() || DRAG->mode() != MBIND_MOVE ||
            !validMapped(WINDOW) || !TARGET->floating() || (WINDOW->m_state & Desktop::View::WINDOW_STATE_PINNED) ||
            !MON || !MON->m_enabled || !MON->m_output || MON->isMirror() || MON->inHDR() || MON->m_activeSpecialWorkspace ||
            WINDOW->m_workspace != MON->m_activeWorkspace || (g_pSessionLockManager && g_pSessionLockManager->isSessionLocked())) {
            cancelEdgeDwell();
            return;
        }

        const auto CURSOR = g_pInputManager->getMouseCoordsInternal();
        const auto POS = MON->position(), SIZE = MON->size();
        int direction = 0;
        if (CURSOR.y >= POS.y && CURSOR.y < POS.y + SIZE.y) {
            if (CURSOR.x >= POS.x && CURSOR.x <= POS.x + EDGE_THRESHOLD)
                direction = -1;
            else if (CURSOR.x >= POS.x + SIZE.x - EDGE_THRESHOLD && CURSOR.x <= POS.x + SIZE.x)
                direction = 1;
        }
        const auto NEXT = direction && !hasMonitorBeyond(MON, direction) ? adjacentWorkspace(MON, direction) : nullptr;
        if (!NEXT) {
            cancelEdgeDwell();
            return;
        }
        if (m_edgeDwell.window == WINDOW && m_edgeDwell.monitor == MON && m_edgeDwell.direction == direction && m_edgeDwell.next == NEXT)
            return;

        cancelEdgeDwell();
        m_edgeDwell = {.monitor = MON, .window = WINDOW, .next = NEXT, .start = Time::steadyNow(), .direction = direction};
        damageEdge(MON, direction);
        m_edgeTimer->updateTimeout(16ms);
    }

    void CKickflip::cancelEdgeDwell() {
        if (!m_edgeDwell.direction)
            return;
        if (const auto MON = m_edgeDwell.monitor.lock())
            damageEdge(MON, m_edgeDwell.direction);
        m_edgeDwell = {};
        if (m_edgeTimer)
            m_edgeTimer->updateTimeout(std::nullopt);
    }

    void CKickflip::tickEdgeDwell() {
        onWindowDragMotion(); // also handles topology changes while the pointer is stationary
        const auto MON = m_edgeDwell.monitor.lock();
        const auto WINDOW = m_edgeDwell.window.lock();
        const auto NEXT = m_edgeDwell.next.lock();
        if (!MON || !WINDOW || !NEXT)
            return;

        const auto LEFT = m_edgeDwell.start + std::chrono::milliseconds(config::edgeFlipDelay()) - Time::steadyNow();
        if (LEFT > Time::steady_dur::zero()) {
            damageEdge(MON, m_edgeDwell.direction);
            m_edgeTimer->updateTimeout(std::min(LEFT, std::chrono::duration_cast<Time::steady_dur>(16ms)));
            return;
        }

        const int DIRECTION = m_edgeDwell.direction;
        cancelEdgeDwell();
        std::string why;
        if (!canTurn(MON, why))
            return;

        const auto FROM = MON->m_activeWorkspace;
        const auto TARGET = g_layoutManager->dragController()->target();
        const auto GEOMETRY = TARGET->position();
        // Use the same layout operation as a native drag onto another monitor. Keep the drag
        // controller's target and hotspot, and suppress the synthetic pointer motion during switch.
        TARGET->damageEntire();
        TARGET->assignToSpace(NEXT->space());
        TARGET->setPositionGlobal(GEOMETRY);
        TARGET->warpPositionSize();
        MON->changeWorkspace(NEXT, false, true);
        Desktop::focusState()->fullWindowFocus(WINDOW, Desktop::FOCUS_REASON_WORKSPACE_CHANGE);
        carryWindow(MON, FROM, NEXT, DIRECTION);
        onWindowDragMotion(); // staying at the edge starts a full new dwell
    }

    void CKickflip::damageEdge(const PHLMONITOR& mon, int direction) const {
        g_pHyprRenderer->damageBox(glowBox(mon, direction, GLOW_WIDTH).translate(mon->position()).expand(1).round());
    }

    void CKickflip::renderEdgeDwell(Render::CRenderContext& ctx, const PHLMONITOR& mon, const Time::steady_tp& now) const {
        if (!m_edgeDwell.direction || m_edgeDwell.monitor != mon)
            return;
        const double ELAPSED = std::chrono::duration<double, std::milli>(now - m_edgeDwell.start).count();
        const double PROGRESS = std::clamp(ELAPSED / config::edgeFlipDelay(), 0.0, 1.0);
        const auto COLOR = config::accent();
        for (const auto WIDTH : {GLOW_WIDTH, 7.0, 3.0, 1.5}) {
            auto box = glowBox(mon, m_edgeDwell.direction, WIDTH);
            if (WIDTH == GLOW_WIDTH) {
                Render::IHyprRenderer::addPassElement(ctx, makeUnique<CRectPassElement>(CRectPassElement::SRectData{
                    .box = box.copy().scale(mon->m_scale).round(),
                    .color = CHyprColor(COLOR.r, COLOR.g, COLOR.b, 0.09F),
                }));
            }
            const double HEIGHT = box.height * PROGRESS;
            box.y += box.height - HEIGHT;
            box.height = HEIGHT;
            if (HEIGHT * mon->m_scale >= 1.0) {
                Render::IHyprRenderer::addPassElement(ctx, makeUnique<CRectPassElement>(CRectPassElement::SRectData{
                    .box = box.scale(mon->m_scale).round(),
                    .color = CHyprColor(COLOR.r, COLOR.g, COLOR.b, WIDTH <= 1.5 ? 0.85F : 0.16F),
                }));
            }
        }
    }
}

#pragma GCC visibility pop

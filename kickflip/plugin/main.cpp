// hypr-kickflip: Hyprland 0.57 plugin entry points, the two drawing points, event wiring.
//
//   points a monitor's workspace (pass-through unless a cube transition runs on that monitor) and its background
//          (walls). Halfpipe calls them (<hyprland/src/plugins/Halfpipe.hpp>); on stock Hyprland they are function
//          hooks on Render::IHyprRenderer::renderWorkspace(ctx, PHLMONITOR, PHLWORKSPACE, now, CBox), whose only
//          caller is CMonitorScene::draw, and on renderMonitorBackground.
//   events render.preChecks (block direct scanout while turning), render.pre (switch detection, physics,
//          face captures), render.stage (debug dumps), monitor removal, config reload, swipe begin (re-wrap
//          gestures lazily).
//   gestures: wrapper objects in Hyprland's gesture list (gesture.cpp), no hooks.
#include <cstdio>
#include "globals.hpp"

#include "access.hpp"
#include "config.hpp"
#include "gesture.hpp"
#include "manager.hpp"
#include "pass.hpp"
#include "safety.hpp"

#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/ipc/s1/S1.hpp>
#include <hyprland/src/state/MonitorState.hpp>

#include <cstdlib>
#include <lua.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    HANDLE PHANDLE = nullptr;

    namespace {
        enum class eState : uint8_t {
            NOT_LOADED,
            ACTIVE,
            INERT,
        };

        eState         g_state    = eState::NOT_LOADED;
        bool           g_testMode = false;

        struct {
            CHyprSignalListener preChecks, renderPre, monitorRemoved, monitorDestroyed, configReloaded, swipeBegin;
        } g_listeners;

        SP<IPC::Socket1::SCommand> g_hyprctl;

        bool        g_notified = false;
        std::string g_pendingNotification;
        bool        g_dropPending = false;

        void notifyNow(const std::string& why) {
            if (g_notified)
                return;
            g_notified = true;
            HyprlandAPI::addNotification(PHANDLE, "[kickflip] cube is off: " + why + ". Workspaces use Hyprland's normal slide.", CHyprColor{1.0F, 0.55F, 0.2F, 1.0F}, 10000.F);
        }

        // deferred work queued by goInert(); only executed from safe points (render.pre, timer)
        void servicePending() {
            if (g_dropPending) {
                g_dropPending = false;
                if (g_kf)
                    g_kf->dropAll("plugin went inert");
            }
            if (!g_pendingNotification.empty()) {
                const auto WHY = std::move(g_pendingNotification);
                g_pendingNotification.clear();
                notifyNow(WHY);
            }
        }

        template <typename F>
        void guarded(const char* what, F&& f) {
            try {
                f();
            } catch (const std::exception& e) { goInert(std::format("exception in {}: {}", what, e.what())); } catch (...) {
                goInert(std::format("unknown exception in {}", what));
            }
        }

        // ------------------------------------------------------------------------------------ points

        // One monitor's workspace: the cube, or `ordinary` (Hyprland's own drawing), then what goes on top.
        template <typename F>
        void drawWorkspace(Render::CRenderContext& ctx, const PHLMONITOR& mon, const PHLWORKSPACE& ws, const Time::steady_tp& now, const CBox& box, F&& ordinary) {
            // Both effects belong only to the plain full-monitor scene.
            const bool FULL_MONITOR = mon && box.x == 0 && box.y == 0 &&
                std::abs(box.width - mon->m_transformedSize.x) < 1 && std::abs(box.height - mon->m_transformedSize.y) < 1;
            bool drew = false;
            if (g_state == eState::ACTIVE && g_kf && FULL_MONITOR && !g_kf->idle()) {
                try {
                    drew = g_kf->onRenderWorkspace(ctx, mon, ws, now);
                } catch (const std::exception& e) {
                    goInert(std::string("exception in render hook: ") + e.what());
                    drew = false;
                } catch (...) {
                    goInert("unknown exception in render hook");
                    drew = false;
                }
            }
            if (!drew)
                ordinary();

            if (g_state == eState::ACTIVE && g_kf && FULL_MONITOR)
                guarded("edge glow", [&] { g_kf->renderEdgeDwell(ctx, mon, now); });
            if (drew)
                return;
            // debug 3 + debug_dump: every normal frame too (walls tests: the first frame after a switch)
            if (g_state == eState::ACTIVE && config::debug() >= 3)
                if (const auto DIR = config::dumpDir(); !DIR.empty())
                    Render::IHyprRenderer::addPassElement(ctx, makeUnique<CDumpPassElement>(DIR));
        }

        // walls: the background stage of every normal (MONITOR scene) frame. Anything else - the cube's faces, other
        // scene modes, walls off or unable (false) - is Hyprland's own function.
        bool drawBackground(Render::CRenderContext& ctx, PHLMONITOR mon, const Time::steady_tp& now, PHLWORKSPACE ws) {
            if (g_state != eState::ACTIVE || !g_kf)
                return false;
            try {
                return g_kf->walls().drawBackground(ctx, mon, now, ws);
            } catch (const std::exception& e) { goInert(std::string("exception in the walls hook: ") + e.what()); } catch (...) {
                goInert("unknown exception in the walls hook");
            }
            return false;
        }

#ifdef HALFPIPE_CALL_POINTS
        bool pointWorkspace(Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const Time::steady_tp& now, const CBox& box) {
            drawWorkspace(ctx, mon, ws, now, box, [&] { access::renderWorkspace(ctx, mon, ws, now, box); });
            return true;
        }

        void removeHook() {
            Halfpipe::release(PHANDLE);
        }

        bool installHook(std::string& err) {
            if (Halfpipe::drawWorkspace.claim(PHANDLE, &pointWorkspace))
                return true;
            err = "another module draws the workspaces";
            return false;
        }

        // optional: without it walls stays off and everything else works
        bool installBackgroundHook(std::string& err) {
            if (Halfpipe::drawBackground.claim(PHANDLE, &drawBackground))
                return true;
            err = "another module draws the background";
            return false;
        }
#else
        CFunctionHook* g_wsHook = nullptr;
        CFunctionHook* g_bgHook = nullptr; // walls (round 3): IHyprRenderer::renderMonitorBackground
        using FMonitorBackground = void (*)(Render::IHyprRenderer*, Render::CRenderContext&, PHLMONITOR, const Time::steady_tp&, PHLWORKSPACE, Render::eSceneMode);

        void hkRenderWorkspace(Render::IHyprRenderer* self, Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const Time::steady_tp& now, const CBox& box) {
            drawWorkspace(ctx, mon, ws, now, box, [&] {
                if (const auto ORIG = g_wsHook ? (access::FRenderWorkspace)g_wsHook->m_original : nullptr; ORIG)
                    ORIG(self, ctx, mon, ws, now, box);
            });
        }

        void hkMonitorBackground(Render::IHyprRenderer* self, Render::CRenderContext& ctx, PHLMONITOR mon, const Time::steady_tp& now, PHLWORKSPACE ws,
                                 Render::eSceneMode mode) {
            if (mode == Render::eSceneMode::MONITOR && drawBackground(ctx, mon, now, ws))
                return;
            if (const auto ORIG = g_bgHook ? (FMonitorBackground)g_bgHook->m_original : nullptr; ORIG)
                ORIG(self, ctx, mon, now, ws, mode);
        }

        void removeHook() {
            if (g_wsHook)
                HyprlandAPI::removeFunctionHook(PHANDLE, g_wsHook);
            g_wsHook = nullptr;
            if (g_bgHook)
                HyprlandAPI::removeFunctionHook(PHANDLE, g_bgHook);
            g_bgHook = nullptr;
        }

        // optional: without it walls stays off and everything else works
        bool installBackgroundHook(std::string& err) {
            void* addr = access::renderMonitorBackgroundAddress();
            if (!addr) {
                err = "IHyprRenderer::renderMonitorBackground address not found";
                return false;
            }
            bool matched = false;
            for (const auto& f : HyprlandAPI::findFunctionsByName(PHANDLE, "renderMonitorBackground")) {
                if (f.address == addr && f.demangled.starts_with("Render::IHyprRenderer::renderMonitorBackground(Render::CRenderContext&"))
                    matched = true;
            }
            if (!matched) {
                err = "IHyprRenderer::renderMonitorBackground not found in Hyprland's symbols";
                return false;
            }
            g_bgHook = HyprlandAPI::createFunctionHook(PHANDLE, addr, (void*)&hkMonitorBackground);
            if (!g_bgHook || !g_bgHook->hook() || !g_bgHook->m_original) {
                if (g_bgHook)
                    HyprlandAPI::removeFunctionHook(PHANDLE, g_bgHook);
                g_bgHook = nullptr;
                err = "could not hook IHyprRenderer::renderMonitorBackground (hooked by another plugin?)";
                return false;
            }
            return true;
        }

        bool installHook(std::string& err) {
            void* addr = access::renderWorkspaceAddress();
            if (!addr) {
                err = "IHyprRenderer::renderWorkspace address not found";
                return false;
            }
            // cross-check with Hyprland's own symbol table: the address must be the 5-argument overload
            bool matched = false;
            for (const auto& f : HyprlandAPI::findFunctionsByName(PHANDLE, "renderWorkspace")) {
                if (f.address == addr && f.demangled.starts_with("Render::IHyprRenderer::renderWorkspace(Render::CRenderContext&, Hyprutils::Memory::CSharedPointer<Monitor::CMonitor>"))
                    matched = true;
            }
            if (!matched) {
                err = "IHyprRenderer::renderWorkspace (5-arg) not found in Hyprland's symbols";
                return false;
            }
            g_wsHook = HyprlandAPI::createFunctionHook(PHANDLE, addr, (void*)&hkRenderWorkspace);
            if (!g_wsHook || !g_wsHook->hook() || !g_wsHook->m_original) {
                removeHook();
                err = "could not hook IHyprRenderer::renderWorkspace (hooked by another plugin?)";
                return false;
            }
            return true;
        }
#endif

        void failInit(const std::string& why) {
            logErr("init failed: " + why);
            g_state     = eState::INERT;
            g_listeners = {};
            removeHook();
            if (g_kf) {
                g_kf->shutdown();
                delete g_kf;
                g_kf = nullptr;
            }
            notifyNow(why);
        }

        std::string runningVersion() {
            auto tag = HyprlandAPI::getHyprlandVersion(PHANDLE).tag;
            if (tag.empty())
                tag = GIT_TAG;
            if (!tag.empty() && (tag[0] == 'v' || tag[0] == 'V'))
                tag.erase(0, 1);
            return tag;
        }

        int luaMoveWindow(lua_State* lua) {
            const std::string_view DIRECTION = luaL_checkstring(lua, 1);
            bool handled = false;
            if (g_state == eState::ACTIVE && g_kf && (DIRECTION == "l" || DIRECTION == "r")) {
                // If the action throws after moving the window, don't move it a second time.
                handled = true;
                guarded("move window", [&] { handled = g_kf->moveFocusedWindow(DIRECTION == "l" ? -1 : 1); });
            }
            lua_pushboolean(lua, handled);
            return 1;
        }

        IPC::Socket1::SResponse hyprctl(const IPC::Socket1::SRequest& req) {
            try {
                std::string args = req.command;
                // "kickflip ..." -> "..."
                if (const auto SP = args.find(' '); SP != std::string::npos)
                    args = args.substr(SP + 1);
                else
                    args.clear();
                while (!args.empty() && args.front() == ' ')
                    args.erase(0, 1);
                if (args.starts_with("test")) {
                    if (!g_testMode)
                        return IPC::Socket1::SResponse{"test commands are disabled (start Hyprland with KICKFLIP_TEST=1)\n"};
                    if (!g_kf || g_state != eState::ACTIVE)
                        return IPC::Socket1::SResponse{"kickflip is not active\n"};
                    return IPC::Socket1::SResponse{g_kf->testCommand(args.substr(4)) + "\n"};
                }
                if (args.starts_with("hand "))
                    return IPC::Socket1::SResponse{g_kf && isActive() ? g_kf->handCommand(args.substr(5)) : std::string{"no: the cube is off"}};
                if (req.format == IPC::Socket1::FORMAT_JSON) {
                    if (!g_kf)
                        return IPC::Socket1::SResponse{std::format("{{\"version\": \"{}\", \"active\": false}}\n", KICKFLIP_VERSION)};
                    return IPC::Socket1::SResponse{g_kf->statusJson()};
                }
                if (!g_kf)
                    return IPC::Socket1::SResponse{std::format("kickflip {} {}\n", KICKFLIP_VERSION, g_state == eState::INERT ? "INERT" : "not loaded")};
                return IPC::Socket1::SResponse{g_kf->status()};
            } catch (const std::exception& e) { return IPC::Socket1::SResponse{std::string("error: ") + e.what() + "\n"}; }
        }
    }

    bool isActive() {
        return g_state == eState::ACTIVE;
    }

    void goInert(const std::string& why) {
        if (g_state != eState::ACTIVE)
            return;
        logErr("going inert: " + why);
        g_state       = eState::INERT; // everything is pass-through from here on
        g_dropPending = true;
        if (!g_notified && g_pendingNotification.empty())
            g_pendingNotification = why;
        // cleanup happens at the next render.pre / timer, never inside a render pass
        for (const auto& m : State::monitorState()->monitors())
            g_pHyprRenderer->damageMonitor(m);
    }

    void logInfo(const std::string& s) {
        LOG(Log::DEBUG, "[kickflip] {}", s);
    }
    void logWarn(const std::string& s) {
        LOG(Log::WARN, "[kickflip] {}", s);
    }
    void logErr(const std::string& s) {
        LOG(Log::ERR, "[kickflip] {}", s);
    }
}

using namespace kickflip;

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    PHANDLE                            = handle;
    const PLUGIN_DESCRIPTION_INFO INFO = {"hypr-kickflip", "Outside 3D cube workspace switching", "HyprBro", KICKFLIP_VERSION};

    // 1. ABI first: never touch anything else if these headers are not the running Hyprland's
    if (const std::string SERVER = __hyprland_api_get_hash(), CLIENT = __hyprland_api_get_client_hash(); SERVER != CLIENT) {
        g_state = eState::INERT;
        std::fprintf(stderr, "[hypr-kickflip] standing down: built for compositor %s, running %s\n", CLIENT.c_str(), SERVER.c_str());
        HyprlandAPI::addNotification(handle, "[kickflip] cube is off: built for a different Hyprland build (hash mismatch). Rebuild the plugin.",
                                     CHyprColor{1.0F, 0.55F, 0.2F, 1.0F}, 10000.F);
        g_notified = true;
        return INFO;
    }

    try {
        g_testMode = std::getenv("KICKFLIP_TEST") && std::string{std::getenv("KICKFLIP_TEST")} == "1";

        // 2. config, so hl.config{plugin.kickflip...} stays valid even when inert
        std::string err;
        if (!config::registerValues(err)) {
            failInit(err);
            return INFO;
        }

        // 3. version gate
        const std::string VERSION = runningVersion();
        std::string       why;
        if (!hbsafety::versionAllowed(VERSION, why)) {
            failInit("Hyprland " + VERSION + " is not allowed (" + why + ")");
            return INFO;
        }

        // 4. state machine and cube renderer
        g_kf = new CKickflip();
        if (!g_kf->init(err)) {
            failInit("init failed: " + err);
            return INFO;
        }

        // 5. the workspace point
        if (!installHook(err)) {
            failInit(err);
            return INFO;
        }
        // 5b. walls (optional, fail soft: the wallpaper client keeps drawing the background)
        if (!installBackgroundHook(err)) {
            logWarn("walls unavailable: " + err);
            g_kf->setWallsAvailable(false);
        } else
            g_kf->setWallsAvailable(true);

        // 6. events
        auto& EV                     = Event::bus()->m_events;
        g_listeners.preChecks        = EV.render.preChecks.listen([](PHLMONITOR m) {
            if (g_state == eState::ACTIVE && g_kf)
                guarded("render.preChecks", [&] { g_kf->onPreChecks(m); });
        });
        g_listeners.renderPre        = EV.render.pre.listen([](PHLMONITOR m) {
            guarded("render.pre", [&] {
                servicePending();
                if (g_kf)
                    g_kf->onRenderPre(m);
            });
        });
        g_listeners.monitorRemoved   = EV.monitor.removed.listen([](PHLMONITOR m) {
            if (g_kf)
                guarded("monitor.removed", [&] { g_kf->onMonitorGone(m); });
        });
        g_listeners.monitorDestroyed = EV.monitor.destroyMon.listen([](PHLMONITOR m) {
            if (g_kf)
                guarded("monitor.destroy", [&] { g_kf->onMonitorGone(m); });
        });
        g_listeners.configReloaded   = EV.config.reloaded.listen([] {
            guarded("config.reloaded", [] {
                config::onConfigReloaded();
                wrapGestures(); // Hyprland rebuilt its gesture list
                if (g_kf)
                    g_kf->onConfigReloaded();
            });
        });
        // lazily (re)wrap gestures added at runtime (hyprctl eval hl.gesture...) before the manager sees the swipe
        g_listeners.swipeBegin = EV.gesture.swipe.begin.listen([](IPointer::SSwipeBeginEvent, Event::SCallbackInfo&) {
            if (g_state == eState::ACTIVE)
                guarded("swipe.begin", [] { wrapGestures(); });
        });

        // 7. gestures + hyprctl
        const int WRAPPED = wrapGestures();
        g_hyprctl         = HyprlandAPI::registerHyprCtlCommand(PHANDLE, IPC::Socket1::SCommand{.name = "kickflip", .match = IPC::Socket1::COMMAND_MATCH_PREFIX, .handler = hyprctl});

        if (!HyprlandAPI::addLuaFunction(PHANDLE, "kickflip", "move_window", luaMoveWindow))
            logWarn("smart window moves use the stock workspace move");

        g_state = eState::ACTIVE;
        LOG(Log::DEBUG, "[kickflip] {} active on Hyprland {} ({} swipe gesture(s) wrapped{})", KICKFLIP_VERSION, VERSION, WRAPPED, g_testMode ? ", TEST MODE" : "");
    } catch (const std::exception& e) { failInit(std::string("exception during init: ") + e.what()); } catch (...) {
        failInit("unknown exception during init");
    }
    return INFO;
}

APICALL EXPORT void PLUGIN_EXIT() {
    // Unload mid-flip: the monitor already shows its target workspace (the stock slide was warped to its
    // end), so dropping the transition just hands the frame back to Hyprland. Nothing of ours (hook,
    // listener, timer, gesture wrapper, hyprctl command) may be reachable after dlclose.
    try {
        g_state     = eState::NOT_LOADED;
        g_listeners = {};
        unwrapGestures();
        removeHook();
        if (g_hyprctl)
            HyprlandAPI::unregisterHyprCtlCommand(PHANDLE, g_hyprctl);
        g_hyprctl.reset();
        if (g_kf) {
            g_kf->shutdown();
            delete g_kf;
            g_kf = nullptr;
        }
        config::release();
        for (const auto& m : State::monitorState()->monitors())
            g_pHyprRenderer->damageMonitor(m);
    } catch (...) {
        // never throw into Hyprland's unload path
    }
}

#pragma GCC visibility pop

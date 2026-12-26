// hypr-drip: HyprBro's window FX plugin for Hyprland 0.57 - entry points, hooks and event wiring.
//
// Close effects (burn, scatter, glitch-out) - hypr-burn's design, unchanged. Halfpipe calls these three at its
// call points (<hyprland/src/plugins/Halfpipe.hpp>); on stock Hyprland a function hook does the same:
//   1. adoptClosing, from Desktop::CWindowFadeout::create - when Hyprland turns a closing window into a fadeout we
//      decide whether it gets a close effect. If yes we keep the fadeout (and so its snapshot FB) ourselves and
//      Hyprland gets none, so it never adds it to Desktop::fadingOutState() and never runs its own fade for it.
//   2. addEffects, after Render::IHyprRenderer::renderFadeouts(ctx, monitor, plane, workspace, eSceneMode) - after
//      Hyprland's own fadeouts for that plane we add one render-pass element per matching effect, at the same
//      z-position.
//   3. restoreSwipeFade, before CCloseTrackpadGesture::end (optional) - restores the fade alpha so swipe-closes get
//      the effect.
//   They are OPTIONAL as a group: if another module has them (e.g. hypr-burn is still loaded), close effects are
//   off and drop-ins still work.
// Open effects ("drop-ins") need none of this: window.openLate event + Hyprland's public window-transformer
// API (see open_manager.hpp).
// Everything else is public API: config values V2, notifications, the event bus (render.pre for damage,
// monitor removal, config reload), an event-loop timer as a cleanup safety net and the frame pacer's timer
// (pacing.hpp: effects step at each monitor's refresh, never faster, also on unpaced DisplayLink outputs).
#include "globals.hpp"

#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/desktop/state/FocusState.hpp>
#include <hyprland/src/desktop/state/WindowFadeout.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowMetadata.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/managers/input/trackpad/gestures/ITrackpadGesture.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#if __has_include(<hyprland/src/plugins/Halfpipe.hpp>)
#include <hyprland/src/plugins/Halfpipe.hpp>
#endif

#include "close_manager.hpp"
#include "config.hpp"
#include "fx.hpp"
#include "neighbor_hold.hpp"
#include "open_manager.hpp"
#include "pacing.hpp"
#include "safety.hpp"
#include "select.hpp"

#include <chrono>
#include <cstdlib>
#include <dlfcn.h>
#include <type_traits>

#ifndef HALFPIPE_CALL_POINTS
// The public static we hook must keep exactly this signature; if Hyprland changes it, fail the BUILD.
static_assert(std::is_same_v<decltype(&Desktop::CWindowFadeout::create),
                             SP<Desktop::CWindowFadeout> (*)(PHLWINDOW, SP<Render::IFramebuffer>, float, SP<Render::IFramebuffer>)>,
              "Desktop::CWindowFadeout::create changed signature: re-check the hook in plugin/main.cpp");
#endif

DRIP_NS_BEGIN

    HANDLE PHANDLE = nullptr;

    namespace {
        enum class eState : uint8_t {
            NOT_LOADED,
            ACTIVE,
            INERT,
        };

        eState         g_state       = eState::NOT_LOADED;
        bool           g_closeHooked = false;   // close effects available

        struct {
            CHyprSignalListener renderPre, monitorRemoved, monitorDestroyed, configReloaded, windowOpen, windowClose, pointerMove;
        } g_listeners;

        bool        g_notified = false;
        std::string g_pendingNotification;
        bool        g_dropPending = false;

        void postNotificationNow(const std::string& text) {
            if (g_notified)
                return;
            g_notified = true;
            HyprlandAPI::addNotification(PHANDLE, text, CHyprColor{1.0F, 0.45F, 0.1F, 1.0F}, 12000.F);
        }

        void postOffNotification(const std::string& why) {
            postNotificationNow("[hypr-drip] window effects are off: " + why + ". Windows open and close with Hyprland's normal animations.");
        }

        // Pending work queued by goInert() from inside a hook; executed only from safe points (render.pre before
        // the frame begins, or our timer), never from inside a render pass.
        void servicePending() {
            if (g_dropPending) {
                g_dropPending = false;
                if (g_open)
                    g_open->dropAll("plugin went inert");
                if (g_burns)
                    g_burns->dropAll("plugin went inert");
            }
            if (!g_pendingNotification.empty()) {
                const auto WHY = std::move(g_pendingNotification);
                g_pendingNotification.clear();
                postOffNotification(WHY);
            }
        }

        // ------------------------------------------------------------------------------ close effects

        // true: ours now, Hyprland's fadingOutState never sees it
        bool adoptClosing(const PHLWINDOW& window, const SP<Desktop::CWindowFadeout>& fadeout, float sourceAlpha) {
            LOG(Log::DEBUG, "[hypr-drip] window closing: alpha {:.2f} (fadeout alpha {:.2f})", sourceAlpha, fadeout->alpha());
            if (g_state != eState::ACTIVE || !g_burns)
                return false;
            try {
                return g_burns->adopt(window, fadeout, sourceAlpha);
            } catch (const std::exception& e) { goInert(std::string("exception while adopting a window: ") + e.what()); } catch (...) {
                goInert("unknown exception while adopting a window");
            }
            return false;
        }

        void addEffects(Render::CRenderContext& ctx, PHLMONITOR monitor, Desktop::eFadeoutPlane plane, PHLWORKSPACE workspace, Render::eSceneMode mode) {
            if (g_state != eState::ACTIVE || !g_burns || g_burns->count() == 0)
                return;

            try {
                g_burns->addPassElements(ctx, monitor, plane, workspace, mode);
            } catch (const std::exception& e) { goInert(std::string("exception in render hook: ") + e.what()); } catch (...) {
                goInert("unknown exception in render hook");
            }
        }

        void restoreSwipeFade() {
            try {
                if (g_state == eState::ACTIVE && (config::enabled() || config::shatterReducedMotion())) {
                    const auto W = Desktop::focusState()->window();
                    const auto choice = W && W->mapped() ? chooseClose(W, true) : SChoice{};
                    if (choice.kind != drip::Kind::NONE &&
                        (!choice.shatterReducedMotion || (fx::lib() && fx::lib()->ready(choice.kind, true)))) {
                        auto& FADE = W->presentation().alpha(Desktop::View::WINDOW_ALPHA_FADE);
                        if (FADE && FADE->value() < 1.F)
                            FADE->setValueAndWarp(1.F);
                        g_burns->onSwipeClose();
                    }
                }
            } catch (...) { goInert("exception in swipe-close hook"); }
        }

        // -------------------------------------------------------------------------------- events

        // the effects' damage on one monitor: from render.pre on a paced step, and from the pacer's timer
        void damageEffectsOn(const PHLMONITOR& monitor) {
            if (!monitor || g_state != eState::ACTIVE)
                return;
            if (g_open)
                g_open->damageOn(monitor);
            if (g_burns)
                g_burns->damageOn(monitor);
        }

        void onRenderPre(const PHLMONITOR& monitor) {
            static const bool FRAMELOG = std::getenv("HYPRDRIP_FRAME_LOG") != nullptr;
            if (FRAMELOG) { // diagnostics (nested tests): frame pacing per monitor
                static std::chrono::steady_clock::time_point last{};
                static unsigned                              n = 0;
                const auto                                   NOW = std::chrono::steady_clock::now();
                LOG(Log::DEBUG, "[hypr-drip] render.pre {} #{} +{:.1f}ms (open {}, close {})", monitor ? monitor->m_name : "?", n++,
                    std::chrono::duration<float, std::milli>(NOW - last).count(), g_open ? g_open->count() : 0, g_burns ? g_burns->count() : 0);
                last = NOW;
            }
            try {
                servicePending();
                if (g_open)
                    g_open->sweep();
                if (g_burns)
                    g_burns->onRenderPre(monitor); // neighbor hold + sweep
                if (!monitor)
                    return;
                // nothing of ours shown on this monitor: no damage, no frames (invisible workspaces cost nothing)
                if (!(g_open && g_open->visibleOn(monitor)) && !(g_burns && g_burns->visibleOn(monitor))) {
                    if (g_pacer)
                        g_pacer->idle(monitor);
                    return;
                }
                // a paced step: damage the effects so this frame draws them at the new frame time. An early frame
                // (unpaced output, other damage) adds nothing; the pacer brings the next step at the right time.
                if (!g_pacer || g_pacer->beginFrame(monitor))
                    damageEffectsOn(monitor);
            } catch (const std::exception& e) { goInert(std::string("exception in render.pre: ") + e.what()); } catch (...) {
                goInert("unknown exception in render.pre");
            }
        }

        void onMonitorGone(const PHLMONITOR& monitor) {
            try {
                if (g_burns)
                    g_burns->onMonitorGone(monitor);
                if (g_open)
                    g_open->sweep();
            } catch (...) { goInert("exception while handling monitor removal"); }
        }

        void onWindowOpen(const PHLWINDOW& w) {
            if (g_state != eState::ACTIVE || !g_open)
                return;
            try {
                g_open->onWindowOpen(w);
            } catch (const std::exception& e) { goInert(std::string("exception while starting a drop-in: ") + e.what()); } catch (...) {
                goInert("unknown exception while starting a drop-in");
            }
        }

        void onWindowClose(const PHLWINDOW& w) {
            try {
                if (g_state == eState::ACTIVE && g_closeHooked && g_burns)
                    g_burns->onWindowClose(w);
                if (g_open)
                    g_open->onWindowClose(w);
            } catch (...) { goInert("exception while retiring a drop-in"); }
        }

        // ------------------------------------------------------------------------------ init/exit

#ifdef HALFPIPE_CALL_POINTS
        void removeHooks() {
            Halfpipe::release(PHANDLE);
            g_closeHooked = false;
        }

        // Failure is not fatal: drop-ins keep working.
        bool installCloseHooks(std::string& err) {
#ifdef HYPRDRIP_TEST_BAD_SYMBOL // failure-injection build only (plugin/dev-build.sh --variant bad-symbol)
            err = "no call point in this test build";
            return false;
#endif
            // the drawing point first: a window adopted without it would vanish
            if (!Halfpipe::afterFadeouts.claim(PHANDLE, &addEffects) || !Halfpipe::windowClosing.claim(PHANDLE, &adoptClosing)) {
                err = "another module has the close effects";
                removeHooks();
                return false;
            }
            Halfpipe::swipeCloseEnding.claim(PHANDLE, &restoreSwipeFade);
            g_closeHooked = true;
            return true;
        }
#else
        // Stock Hyprland has no call points: hook the three functions.
        CFunctionHook* g_createHook  = nullptr;
        CFunctionHook* g_renderHook  = nullptr;
        CFunctionHook* g_gestureHook = nullptr; // optional: swipe-to-close support

        using GestureEndFn = void (*)(void*, const ITrackpadGesture::STrackpadGestureEnd&);
        constexpr const char* SYM_GESTURE_END = "_ZN21CCloseTrackpadGesture3endERKN16ITrackpadGesture19STrackpadGestureEndE";

        using CreateFn         = SP<Desktop::CWindowFadeout> (*)(PHLWINDOW, SP<Render::IFramebuffer>, float, SP<Render::IFramebuffer>);
        using RenderFadeoutsFn = void (*)(void*, Render::CRenderContext&, PHLMONITOR, Desktop::eFadeoutPlane, PHLWORKSPACE, Render::eSceneMode);

        // Exact (mangled) symbols for Hyprland 0.57.x. The mangled name encodes every parameter type, so a
        // signature change in a future release makes the lookup fail -> close effects off, never a mismatched call.
        constexpr const char* SYM_CREATE = "_ZN7Desktop14CWindowFadeout6createEN9Hyprutils6Memory14CSharedPointerINS_4View7CWindowEEENS3_IN6Render12IFramebufferEEEfS9_";
        constexpr const char* SYM_RENDER_FADEOUTS = "_ZN6Render13IHyprRenderer14renderFadeoutsERNS_14CRenderContextEN9Hyprutils6Memory14CSharedPointerIN7Monitor8CMonitorEEEN7"
                                                    "Desktop13eFadeoutPlaneENS5_IN9Workspace12CHLWorkspaceEEENS_10eSceneModeE";

#ifdef HYPRDRIP_TEST_BAD_SYMBOL // failure-injection build only (plugin/dev-build.sh --variant bad-symbol)
        constexpr const char* SYM_CREATE_LOOKUP = "_ZN7Desktop14CWindowFadeout6createEv_does_not_exist";
#else
        constexpr const char* SYM_CREATE_LOOKUP = SYM_CREATE;
#endif

        void* findSymbol(const char* mangled, std::string& err) {
            if (void* p = dlsym(RTLD_DEFAULT, mangled); p)
                return p;
            for (const auto& f : HyprlandAPI::findFunctionsByName(PHANDLE, mangled)) {
                if (f.signature == mangled && f.address)
                    return f.address;
            }
            err = std::string("Hyprland symbol not found (API changed?): ") + mangled;
            return nullptr;
        }

        SP<Desktop::CWindowFadeout> hkCreate(PHLWINDOW window, SP<Render::IFramebuffer> snapshot, float sourceAlpha, SP<Render::IFramebuffer> workspaceSnapshot) {
            const auto ORIG    = g_createHook ? (CreateFn)g_createHook->m_original : nullptr;
            auto       fadeout = ORIG ? ORIG(window, snapshot, sourceAlpha, workspaceSnapshot) : SP<Desktop::CWindowFadeout>{};
            return fadeout && adoptClosing(window, fadeout, sourceAlpha) ? nullptr : fadeout;
        }

        void hkRenderFadeouts(void* thisptr, Render::CRenderContext& ctx, PHLMONITOR monitor, Desktop::eFadeoutPlane plane, PHLWORKSPACE workspace, Render::eSceneMode mode) {
            if (const auto ORIG = g_renderHook ? (RenderFadeoutsFn)g_renderHook->m_original : nullptr; ORIG)
                ORIG(thisptr, ctx, monitor, plane, workspace, mode);
            addEffects(ctx, monitor, plane, workspace, mode);
        }

        void hkGestureEnd(void* thisptr, const ITrackpadGesture::STrackpadGestureEnd& e) {
            restoreSwipeFade();
            if (const auto ORIG = g_gestureHook ? (GestureEndFn)g_gestureHook->m_original : nullptr; ORIG)
                ORIG(thisptr, e);
        }

        void removeHooks() {
            if (g_gestureHook)
                HyprlandAPI::removeFunctionHook(PHANDLE, g_gestureHook);
            g_gestureHook = nullptr;
            if (g_createHook)
                HyprlandAPI::removeFunctionHook(PHANDLE, g_createHook);
            if (g_renderHook)
                HyprlandAPI::removeFunctionHook(PHANDLE, g_renderHook);
            g_createHook  = nullptr;
            g_renderHook  = nullptr;
            g_closeHooked = false;
        }

        // Close-effect hooks. Failure is not fatal: drop-ins keep working.
        bool installCloseHooks(std::string& err) {
            void* createAddr = findSymbol(SYM_CREATE_LOOKUP, err);
            if (!createAddr)
                return false;
            void* renderAddr = findSymbol(SYM_RENDER_FADEOUTS, err);
            if (!renderAddr)
                return false;

            g_createHook = HyprlandAPI::createFunctionHook(PHANDLE, createAddr, (void*)&hkCreate);
            g_renderHook = HyprlandAPI::createFunctionHook(PHANDLE, renderAddr, (void*)&hkRenderFadeouts);
            if (!g_createHook || !g_renderHook) {
                err = "could not create function hooks";
                removeHooks();
                return false;
            }
            // render hook first: if create were hooked alone for a moment, an adopted window would vanish
            if (!g_renderHook->hook() || !g_renderHook->m_original) {
                err = "could not hook renderFadeouts (is hypr-burn still loaded?)";
                removeHooks();
                return false;
            }
            if (!g_createHook->hook() || !g_createHook->m_original) {
                err = "could not hook CWindowFadeout::create (is hypr-burn still loaded?)";
                removeHooks();
                return false;
            }
            g_closeHooked = true;
            // optional: swipe-to-close. Never fatal - without it, gesture closes use the normal animation.
            std::string gerr;
            if (void* gestureAddr = findSymbol(SYM_GESTURE_END, gerr); gestureAddr) {
                g_gestureHook = HyprlandAPI::createFunctionHook(PHANDLE, gestureAddr, (void*)&hkGestureEnd);
                if (!g_gestureHook || !g_gestureHook->hook() || !g_gestureHook->m_original) {
                    if (g_gestureHook)
                        HyprlandAPI::removeFunctionHook(PHANDLE, g_gestureHook);
                    g_gestureHook = nullptr;
                    LOG(Log::WARN, "[hypr-drip] could not hook the close gesture; swipe-closes get the normal animation");
                }
            } else
                LOG(Log::WARN, "[hypr-drip] {}; swipe-closes get the normal animation", gerr);
            return true;
        }
#endif

        void teardown() {
            g_listeners = {};
            delete g_pacer; // removes its event-loop timer (its callback is in this .so)
            g_pacer = nullptr;
            if (g_open) {
                g_open->dropAll("plugin unloading");
                delete g_open;
                g_open = nullptr;
            }
            if (g_burns) {
                g_burns->dropAll("plugin unloading");
                delete g_burns; // also removes our event-loop timer
                g_burns = nullptr;
            }
            if (Render::GL::g_pHyprOpenGL)
                Render::GL::g_pHyprOpenGL->makeEGLCurrent();
            fx::destroy();
            removeHooks();
        }

        void failInit(const std::string& why) {
            LOG(Log::ERR, "[hypr-drip] init failed: {}", why);
            g_state = eState::INERT;
            teardown();
            postOffNotification(why);
        }

        std::string runningVersion() {
            auto tag = HyprlandAPI::getHyprlandVersion(PHANDLE).tag;
            if (tag.empty())
                tag = GIT_TAG; // the hash check guarantees running == headers
            if (!tag.empty() && (tag[0] == 'v' || tag[0] == 'V'))
                tag.erase(0, 1);
            return tag;
        }
    }

    bool isActive() {
        return g_state == eState::ACTIVE;
    }

    void goInert(const std::string& why) {
        if (g_state != eState::ACTIVE)
            return;
        LOG(Log::ERR, "[hypr-drip] going inert: {}", why);
        g_state       = eState::INERT; // hooks are pass-through, transformers inactive from now on
        g_dropPending = true;
        if (!g_notified && g_pendingNotification.empty())
            g_pendingNotification = why;
        // cleanup + notification happen from the timer / next render.pre, outside any render pass
        if (g_burns)
            g_burns->kickTimer();
    }

    void onTimer() {
        servicePending();
        if (g_burns)
            g_burns->sweep();
        if (g_open)
            g_open->sweep();
    }

DRIP_NS_END

using namespace hyprdrip;

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    PHANDLE = handle;
    const PLUGIN_DESCRIPTION_INFO INFO = {"hypr-drip", "HyprBro window FX: burn & co on close, drop-ins on open", "HyprBro", HYPRDRIP_VERSION};

    // 1. ABI: never touch anything else if these headers are not the running Hyprland's
    if (const std::string SERVER = __hyprland_api_get_hash(), CLIENT = __hyprland_api_get_client_hash(); SERVER != CLIENT) {
        g_state = eState::INERT;
        HyprlandAPI::addNotification(handle, "[hypr-drip] window effects are off: built for a different Hyprland build (hash mismatch). Rebuild the plugin.",
                                     CHyprColor{1.0F, 0.45F, 0.1F, 1.0F}, 12000.F);
        g_notified = true;
        return INFO;
    }

    try {
        // 2. config first, so the user's hl.config{plugin.drip...} keys stay valid even when inert
        std::string err;
        initializeSelection();
        if (!config::registerValues(err)) {
            failInit(err);
            return INFO;
        }

        // 3. version gate (allowlist + ABI hash, plugin/safety.cpp)
        const std::string VERSION = runningVersion();
        std::string       why;
        if (!hbsafety::versionAllowed(VERSION, why)) {
            failInit("Hyprland " + VERSION + " is not allowed (" + why + ")");
            return INFO;
        }

        // 4. the effects, on Hyprland's own EGL context (made current the Hyprland way)
        g_burns = new CBurnManager();
        g_open  = new COpenManager();
        g_pacer = new CFramePacer([](const PHLMONITOR& m) {
            // finished effects retire (and repaint) instead of being damaged again
            if (g_open)
                g_open->sweep();
            if (g_burns)
                g_burns->sweep();
            damageEffectsOn(m);
        });
        if (Render::GL::g_pHyprOpenGL && Render::GL::g_pHyprOpenGL->m_eglContext) {
            Render::GL::g_pHyprOpenGL->makeEGLCurrent();
            // the programs are built beside the start of the session, not before its first frame
            if (!fx::begin([](const std::string& why) { goInert(why); }) && !fx::ensure(err)) {
                failInit("effects failed to initialize: " + err);
                return INFO;
            }
        } else
            LOG(Log::WARN, "[hypr-drip] no GL context yet, the effects will initialize on first use");

        // 5. close hooks (optional: drop-ins need none)
        std::string hookErr;
        if (!installCloseHooks(hookErr)) {
            LOG(Log::ERR, "[hypr-drip] close effects are off: {}", hookErr);
            postNotificationNow("[hypr-drip] close effects are off (" + hookErr + "); open effects still work.");
        }

        // 6. events
        g_listeners.renderPre        = Event::bus()->m_events.render.pre.listen([](const PHLMONITOR& m) { onRenderPre(m); });
        g_listeners.monitorRemoved   = Event::bus()->m_events.monitor.removed.listen([](const PHLMONITOR& m) { onMonitorGone(m); });
        g_listeners.monitorDestroyed = Event::bus()->m_events.monitor.destroyMon.listen([](const PHLMONITOR& m) { onMonitorGone(m); });
        g_listeners.windowOpen       = Event::bus()->m_events.window.openLate.listen([](PHLWINDOW w) { onWindowOpen(w); });
        g_listeners.windowClose      = Event::bus()->m_events.window.close.listen([](PHLWINDOW w) { onWindowClose(w); });
        if (g_closeHooked)
            g_listeners.pointerMove = Event::bus()->m_events.input.mouse.move.listen([](const Vector2D& pos, Event::SCallbackInfo& info) {
                if (!info.cancelled && g_state == eState::ACTIVE && g_burns)
                    g_burns->onPointerMove(pos);
            });
        g_listeners.configReloaded   = Event::bus()->m_events.config.reloaded.listen([] {
            config::onConfigReloaded();
            fx::requestFire(config::fire().variant);
            hold::onConfigReloaded();
        });

        HyprlandAPI::registerHyprCtlCommand(handle, {.name = "dripfire", .handler = [](const auto&) {
            return IPC::Socket1::SResponse(fx::fireStatus());
        }});
        g_state = eState::ACTIVE;
        LOG(Log::DEBUG, "[hypr-drip] {} active on Hyprland {} (close effects {})", HYPRDRIP_VERSION, VERSION, g_closeHooked ? "on" : "off");
    } catch (const std::exception& e) { failInit(std::string("exception during init: ") + e.what()); } catch (...) {
        failInit("unknown exception during init");
    }

    return INFO;
}

APICALL EXPORT void PLUGIN_EXIT() {
    // Unload mid-effect: closing windows simply disappear (their area is damaged so it repaints), opening
    // windows show up plain; every transformer of ours is removed from its window (Hyprland owns them, and
    // their code is in this .so), our GL objects are freed on Hyprland's context, and nothing of ours
    // (listener, timer, hook, pass element, transformer) can be reached once Hyprland dlclose()s us.
    try {
        g_state = eState::NOT_LOADED;
        teardown();
        config::release();
    } catch (...) {
        // never throw into Hyprland's unload path
    }
}

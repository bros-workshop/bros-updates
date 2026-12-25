#include "Pacer.hpp"

#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/ipc/s1/S1.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/pointer/PointerManager.hpp>

#include <cstdlib>
#include <filesystem>
#include <format>
#include <fstream>
#include <sstream>
#include <vector>

using namespace Pacer;

// Minor releases this source has been tested on, baked in from install/tested-minors.
#ifndef PACER_ALLOWED_MINORS
#define PACER_ALLOWED_MINORS ""
#endif

namespace {
    std::vector<CHyprSignalListener> g_listeners;
    SP<IPC::Socket1::SCommand>       g_command;
    SP<IPC::Socket1::SCommand>       g_preblurCommand;
    std::string                      g_inactiveReason = "not initialized";
    bool                             g_abiTrusted     = false; // Hyprland's C++ ABI matches this build

    // Captured in PLUGIN_INIT: on shutdown Hyprland unsets HYPRLAND_INSTANCE_SIGNATURE
    // (CCompositor::cleanEnvironment) before it unloads plugins.
    std::string                      g_sessionSig;
    std::filesystem::path            g_markerPath;

    const CHyprColor                 COLOR_WARN{1.F, 0.75F, 0.2F, 1.F};
    const CHyprColor                 COLOR_ERR{1.F, 0.3F, 0.3F, 1.F};

    template <typename F>
    void guarded(const char* what, F&& fn) noexcept {
        try {
            fn();
        } catch (const std::exception& e) { PLOG(Log::ERR, "{}: {}", what, e.what()); } catch (...) {
            PLOG(Log::ERR, "{}: unknown exception", what);
        }
    }

    std::string minorOf(std::string v) {
        if (v.starts_with('v'))
            v.erase(0, 1);
        const auto FIRST = v.find('.');
        if (FIRST == std::string::npos)
            return v;
        const auto SECOND = v.find('.', FIRST + 1);
        return SECOND == std::string::npos ? v : v.substr(0, SECOND);
    }

    bool minorAllowed(const std::string& minor) {
        std::string list = PACER_ALLOWED_MINORS, cur;
        list += ' ';
        for (char c : list) {
            if (c == ' ' || c == ',' || c == '\t' || c == '\n') {
                if (!cur.empty() && cur == minor)
                    return true;
                cur.clear();
            } else
                cur += c;
        }
        return false;
    }

    // Crash guard: install/pacer-loader.lua writes "loaded <instance signature>" to this file
    // right before hl.plugin.load(). A clean exit (exit dispatcher, SIGTERM, plugin unload)
    // runs PLUGIN_EXIT and removes it; after a crash it is left behind and the loader skips
    // the plugin for the next session. Only the instance that wrote it removes it, so nested
    // test instances never touch the live session's marker.
    std::filesystem::path guardMarkerPath() {
        const char* xdg  = std::getenv("XDG_STATE_HOME");
        const char* home = std::getenv("HOME");
        if (xdg && *xdg)
            return std::filesystem::path{xdg} / "hypr-pacer" / "session";
        if (home && *home)
            return std::filesystem::path{home} / ".local/state/hypr-pacer/session";
        return {};
    }

    void clearGuardMarker() {
        const auto& SIG  = g_sessionSig;
        const auto& PATH = g_markerPath;
        if (SIG.empty() || PATH.empty())
            return;

        std::string line;
        {
            std::ifstream f(PATH);
            if (!f.good())
                return;
            std::getline(f, line);
        }

        if (line == "loaded " + SIG) {
            std::error_code ec;
            std::filesystem::remove(PATH, ec);
            if (g_abiTrusted)
                PLOG(Log::DEBUG, "crash guard marker cleared");
        }
    }

    // `abiTrusted` = false on a hash mismatch: then only the C-linkage notification API is
    // used, never Hyprland's C++ objects (logger, config, hooks).
    void refuse(const std::string& why, bool abiTrusted = true) {
        g_inactiveReason = why;
        if (abiTrusted)
            PLOG(Log::ERR, "not activating: {}", why);
        HyprlandAPI::addNotification(g_handle, std::format("[{}] disabled: {}", PACER_NAME, why), COLOR_ERR, 10000);
    }

    void registerConfig() {
        using namespace Config::Values;

        g_config.enabled      = makeShared<CBoolValue>("plugin:pacer:enabled", "hypr-pacer: rotate multi-color border gradients at border_fps", true);
        g_config.borderFps    = makeShared<CIntValue>("plugin:pacer:border_fps", "hypr-pacer: border repaint rate while a gradient rotates", 15,
                                                      SIntValueOptions{.min = 1, .max = 240});
        g_config.borderPeriod = makeShared<CFloatValue>("plugin:pacer:border_period", "hypr-pacer: seconds per border revolution, 0 = static", 8.F,
                                                        SFloatValueOptions{.min = 0.F, .max = 3600.F});
        g_config.frameCap     = makeShared<CBoolValue>("plugin:pacer:frame_cap", "hypr-pacer: cap the render rate of frame_cap_monitors", false);
        g_config.frameCapMonitors =
            makeShared<CStringValue>("plugin:pacer:frame_cap_monitors", "hypr-pacer: 'auto' (evdi/DisplayLink outputs) and/or monitor names, comma separated", "auto");
        g_config.frameCapFps      = makeShared<CIntValue>("plugin:pacer:frame_cap_fps", "hypr-pacer: cap fps, 0 = the output's refresh rate", 0,
                                                          SIntValueOptions{.min = 0, .max = 1000});
        g_config.frameCapMarginUs = makeShared<CIntValue>("plugin:pacer:frame_cap_margin_us", "hypr-pacer: allow a render this many us before 1/fps", 500,
                                                          SIntValueOptions{.min = 0, .max = 20000});

        g_config.glowBand = makeShared<CBoolValue>("plugin:pacer:glow_band", "hypr-pacer: draw the inner glow only in the edge band where it is visible (same pixels, far fewer shaded)",
                                                   true);

        g_config.tightDamage = makeShared<CBoolValue>("plugin:pacer:tight_damage",
                                                      "hypr-pacer: per rotation tick repaint only the border's own pixels (edge strips + corners) instead of a ring as deep as the corner radius",
                                                      true);

        g_config.syncToFrames = makeShared<CBoolValue>("plugin:pacer:sync_to_frames",
                                                       "hypr-pacer: when something else is already rendering (plasma, animations), turn the border inside those frames instead of adding frames of its own",
                                                       true);

        g_config.syncToCursor = makeShared<CBoolValue>("plugin:pacer:sync_to_cursor",
                                                       "hypr-pacer: while an animated cursor ticks at least as often as the border, turn the border inside the cursor's frames",
                                                       true);

        g_config.exactDamage = makeShared<CBoolValue>("plugin:pacer:exact_damage",
                                                      "hypr-pacer: with tight_damage, damage exactly the physical pixels the border shader can change (its band and corner zones)", true);

        g_config.opaqueBand = makeShared<CBoolValue>("plugin:pacer:opaque_band",
                                                     "hypr-pacer: mark the border's straight band (painted with alpha 1) as opaque so nothing below it is drawn there; only applies to fully opaque windows (opacity 1)", false);

        g_config.cursorPlaneCache = makeShared<CBoolValue>("plugin:pacer:cursor_plane_cache",
                                                           "hypr-pacer: reuse the rendered hardware cursor plane buffer of each animated-cursor frame instead of re-rendering it every tick",
                                                           true);

        g_config.cursorPlaneCacheClient = makeShared<CBoolValue>(
            "plugin:pacer:cursor_plane_cache_client",
            "hypr-pacer: with cursor_plane_cache, also reuse plane buffers of client cursor surfaces (apps animating their own cursor), keyed by the surface's exact pixels", true);

        g_config.idlePauseSeconds = makeShared<CIntValue>("plugin:pacer:idle_pause_seconds",
                                                          "hypr-pacer: stop rotating the border after this many seconds without input (it holds its angle and resumes on the next input); 0 = never",
                                                          60, SIntValueOptions{.min = 0, .max = 86400});

        g_config.idlePauseCursor = makeShared<CBoolValue>("plugin:pacer:idle_pause_cursor",
                                                          "hypr-pacer: while the border is idle-paused, also hold Hyprland's animated theme cursor on its current frame (resumes on input)", true);

        g_config.coveredCull = makeShared<CBoolValue>("plugin:pacer:covered_cull",
                                                      "hypr-pacer: while an opaque top/overlay layer covers a whole monitor, skip rendering its windows and its pre-blur (like under a session lock)",
                                                      false);

        g_config.opaqueFix = makeShared<CBoolValue>("plugin:pacer:opaque_fix",
                                                    "hypr-pacer: treat a window as opaque when its opaque region covers the surface in logical coordinates (Hyprland compares against buffer pixels, which fails at fractional scale and blocks direct scanout)",
                                                    false);

        g_config.partialPreblur = makeShared<CBoolValue>(
            "plugin:pacer:partial_preblur",
            "hypr-pacer: when only a background/bottom layer's own damage changed, re-blur and repaint just that area (plus the blur radius) instead of the whole monitor",
            false);
        g_config.partialPreblurMaxPct = makeShared<CIntValue>("plugin:pacer:partial_preblur_max_pct",
                                                              "hypr-pacer: partial pre-blur only while its repaint (damage + 2x blur radius) stays under this % of the monitor", 90,
                                                              SIntValueOptions{.min = 1, .max = 100});
        g_config.partialPreblurExtraPct = makeShared<CIntValue>("plugin:pacer:partial_preblur_extra_pct",
                                                                "hypr-pacer: extra margin, in % of the blur radius, around each partial re-blur (0 can leave 1-level rounding differences at its edges)", 25,
                                                                SIntValueOptions{.min = 0, .max = 200});

        g_config.liveBlurCache = makeShared<CBoolValue>("plugin:pacer:live_blur_cache",
                                                        "hypr-pacer: keep the blur behind each floating or acrylic surface and reuse it while nothing behind it changes (same pixels)", true);

        for (const SP<IValue>& v : std::initializer_list<SP<IValue>>{g_config.enabled, g_config.borderFps, g_config.borderPeriod, g_config.frameCap, g_config.frameCapMonitors,
                                                                      g_config.frameCapFps, g_config.frameCapMarginUs, g_config.glowBand, g_config.tightDamage, g_config.syncToFrames,
                                                                      g_config.syncToCursor, g_config.exactDamage, g_config.opaqueBand, g_config.cursorPlaneCache, g_config.cursorPlaneCacheClient,
                                                                      g_config.partialPreblur, g_config.partialPreblurMaxPct, g_config.partialPreblurExtraPct, g_config.liveBlurCache, g_config.opaqueFix, g_config.idlePauseSeconds, g_config.idlePauseCursor, g_config.coveredCull}) {
            if (!HyprlandAPI::addConfigValueV2(g_handle, v))
                PLOG(Log::ERR, "failed to register {}", v->name());
        }
    }

    void registerEvents() {
        auto& ev = Event::bus()->m_events;

        const auto KICK = [] { guarded("border kick", [] { Border::kick(); }); };
        g_listeners.emplace_back(ev.window.active.listen(KICK));
        g_listeners.emplace_back(ev.window.open.listen(KICK));
        g_listeners.emplace_back(ev.window.fullscreen.listen(KICK));
        g_listeners.emplace_back(ev.window.moveToWorkspace.listen(KICK));
        g_listeners.emplace_back(ev.window.minimize.listen(KICK));
        g_listeners.emplace_back(ev.window.updateRules.listen(KICK));
        g_listeners.emplace_back(ev.workspace.active.listen(KICK));
        g_listeners.emplace_back(ev.workspace.specialActive.listen(KICK));

        // Runtime settings can change without a reload or a rotating border.
        g_listeners.emplace_back(ev.config.props_refreshed.listen([KICK] {
            guarded("blur settings", [] { BlurCache::reset(); });
            KICK();
        }));
        g_listeners.emplace_back(ev.config.reloaded.listen([] {
            guarded("config reloaded", [] {
                PreBlur::reset();
                BlurCache::reset();
                FrameCap::sync();
                Border::kick();
            });
        }));

        const auto MONCHANGED = [] {
            guarded("monitor change", [] {
                PreBlur::reset();
                BlurCache::reset();
                FrameCap::onMonitorChanged();
                CursorPlane::onMonitorChanged();
                Border::kick();
            });
        };
        g_listeners.emplace_back(ev.monitor.added.listen(MONCHANGED));
        g_listeners.emplace_back(ev.monitor.removed.listen(MONCHANGED));
        g_listeners.emplace_back(ev.monitor.destroyMon.listen(MONCHANGED));

        // any input resets the border's idle-pause timer (cheap: a timestamp; never cancels the event)
        const auto INPUT = [] { Border::onInput(); };
        g_listeners.emplace_back(ev.input.mouse.move.listen(INPUT));
        g_listeners.emplace_back(ev.input.mouse.button.listen(INPUT));
        g_listeners.emplace_back(ev.input.mouse.axis.listen(INPUT));
        g_listeners.emplace_back(ev.input.keyboard.key.listen(INPUT));
        g_listeners.emplace_back(ev.input.touch.down.listen(INPUT));
        g_listeners.emplace_back(ev.input.touch.motion.listen(INPUT));
        g_listeners.emplace_back(ev.input.tablet.axis.listen(INPUT));
        g_listeners.emplace_back(ev.input.tablet.tip.listen(INPUT));

        g_listeners.emplace_back(ev.render.pre.listen([](PHLMONITOR mon) { guarded("render pre", [&] {
            Covered::update(mon);
            Border::onRenderPre(mon);
        }); }));

        if (Pointer::mgr())
            g_listeners.emplace_back(Pointer::mgr()->m_events.cursorChanged.listen([] { guarded("cursor changed", [] { Border::onCursorChanged(); }); }));
        g_listeners.emplace_back(ev.render.stage.listen([](const Event::SRenderStageEvent& e) {
            if (e.stage == RENDER_POST)
                guarded("render post", [&] { PreBlur::onRenderPost(e.monitor); });
        }));

        g_listeners.emplace_back(ev.monitor.preCommit.listen([](PHLMONITOR mon) { guarded("preCommit", [&] { FrameCap::onPreCommit(mon); }); }));
    }

    IPC::Socket1::SResponse hyprctlStatus(const IPC::Socket1::SRequest& req) {
        std::string out;
        guarded("hyprctl pacer", [&] {
            const bool JSON = req.format == IPC::Socket1::FORMAT_JSON;
            if (JSON)
                out = std::format(R"({{"version":"{}","active":{},"inactive_reason":"{}","border":{},"glow":{},"frame_cap":{},"cursor_plane":{},"partial_preblur":{},"live_blur_cache":{}}})", PACER_VERSION, g_active,
                                  g_active ? "" : g_inactiveReason, g_active ? Border::status(true) : "null", g_active ? Glow::status(true) : "null",
                                  g_active ? FrameCap::status(true) : "null", g_active ? CursorPlane::status(true) : "null",
                                  g_active ? PreBlur::status(true) : "null", g_active ? BlurCache::status(true) : "null");
            else {
                out = std::format("{} {} ({})\n", PACER_NAME, PACER_VERSION, g_active ? "active" : "inactive: " + g_inactiveReason);
                if (g_active)
                    out += Border::status(false) + Glow::status(false) + FrameCap::status(false) + CursorPlane::status(false) + PreBlur::status(false) + Backdrop::status() + BlurCache::status(false) + OpaqueFix::status(false) + Covered::status(false);
            }
        });
        return IPC::Socket1::SResponse{out};
    }

    // `hyprctl pacerpreblur refresh`: re-blur every monitor the stock way (tests: reference screenshots)
    // `pacerpreblur changed LAYER X Y W H...` and `forget`: hypr-outline calls these for the mouse effect, whose
    // subsurface commits never reach the hooks here (PreBlur::changed)
    IPC::Socket1::SResponse hyprctlPreBlur(const IPC::Socket1::SRequest& req) {
        std::string out = "usage: pacerpreblur refresh\n";
        guarded("hyprctl pacerpreblur", [&] {
            if (g_active && req.command.find("refresh") != std::string::npos) {
                PreBlur::refreshAll();
                out = "ok\n";
            } else if (const auto AT = req.command.find("changed "); g_active && AT != std::string::npos) {
                std::istringstream in(req.command.substr(AT + 8));
                uintptr_t          layer = 0;
                CRegion            region;
                in >> std::hex >> layer >> std::dec;
                for (double x, y, w, h; in >> x >> y >> w >> h;)
                    region.add(CBox{x, y, w, h});
                out = PreBlur::changed(rc<const void*>(layer), region) ? "ok\n" : "no\n";
            } else if (g_active && req.command.find("forget") != std::string::npos) {
                PreBlur::forgetReported();
                out = "ok\n";
            }
        });
        return IPC::Socket1::SResponse{out};
    }
}

void* Pacer::findFunction(const std::string& mangledFragment, const std::string& demangledPrefix, std::string& err) {
    void*  found = nullptr;
    size_t n     = 0;
    for (const auto& m : HyprlandAPI::findFunctionsByName(g_handle, mangledFragment)) {
        if (m.demangled.starts_with(demangledPrefix)) {
            found = m.address;
            n++;
        }
    }

    if (n == 1)
        return found;

    err = n == 0 ? std::format("{} not found (signature changed?)", demangledPrefix) : std::format("{} is ambiguous ({} matches)", demangledPrefix, n);
    return nullptr;
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    g_handle = handle;

    try {
        if (const char* sig = std::getenv("HYPRLAND_INSTANCE_SIGNATURE"))
            g_sessionSig = sig;
        g_markerPath = guardMarkerPath();
    } catch (...) {}

    const PLUGIN_DESCRIPTION_INFO INFO = {PACER_NAME, "Low-rate rotating border driver, edge-band glow and DisplayLink/evdi frame cap", "hypr-pacer", PACER_VERSION};

    // 1. ABI gate: nothing below may run against a Hyprland this file wasn't compiled for.
    const std::string SERVERHASH = __hyprland_api_get_hash();
    const std::string CLIENTHASH = __hyprland_api_get_client_hash();
    if (SERVERHASH != CLIENTHASH) {
        refuse(std::format("built for {} but running {}; rebuild against the installed headers", CLIENTHASH, SERVERHASH), false);
        return INFO;
    }
    g_abiTrusted = true;

    guarded("init", [&] {
        const auto VERSION = HyprlandAPI::getHyprlandVersion(handle);
        if (VERSION.hash != GIT_COMMIT_HASH) {
            refuse(std::format("Hyprland commit {} differs from the build's {}", VERSION.hash, GIT_COMMIT_HASH));
            return;
        }

        // 2. Minor-release allowlist: untested minors stay off even if the build succeeded.
        const auto MINOR = minorOf(GIT_TAG);
        if (!minorAllowed(MINOR)) {
            refuse(std::format("Hyprland {} is not in the tested list ({}); add it to install/tested-minors after testing", MINOR, PACER_ALLOWED_MINORS));
            return;
        }

        registerConfig();

        std::string err;
        if (!Border::init(err)) {
            Border::shutdown();
            refuse("border driver: " + err);
            return;
        }

        if (!Glow::init(err))
            PLOG(Log::WARN, "glow band unavailable: {}", err); // stock glow, everything else works
        err.clear();

        if (!FrameCap::init(err))
            PLOG(Log::WARN, "frame cap unavailable: {}", err); // border driver still works
        err.clear();

        if (!CursorPlane::init(err))
            PLOG(Log::WARN, "cursor plane cache unavailable: {}", err); // stock cursor rendering
        err.clear();

        if (!PreBlur::init(err))
            PLOG(Log::WARN, "partial pre-blur unavailable: {}", err); // stock pre-blur, everything else works
        err.clear();

        if (!BlurCache::init(err))
            PLOG(Log::WARN, "live blur cache unavailable: {}", err); // stock live blur
        err.clear();

        if (!OpaqueFix::init(err))
            PLOG(Log::WARN, "opaque fix unavailable: {}", err); // stock opaque check
        err.clear();

        if (!Covered::init(err))
            PLOG(Log::WARN, "covered cull unavailable: {}", err); // stock rendering under overlays
        err.clear();

        if (!Border::initCursorPause(err))
            PLOG(Log::WARN, "cursor animation pause unavailable: {}", err); // cursor keeps animating while idle

        registerEvents();

        g_command = HyprlandAPI::registerHyprCtlCommand(handle, IPC::Socket1::SCommand{.name = "pacer", .match = IPC::Socket1::COMMAND_MATCH_EXACT, .handler = hyprctlStatus});
        g_preblurCommand =
            HyprlandAPI::registerHyprCtlCommand(handle, IPC::Socket1::SCommand{.name = "pacerpreblur", .match = IPC::Socket1::COMMAND_MATCH_PREFIX, .handler = hyprctlPreBlur});

        g_active = true;
        g_inactiveReason.clear();
        FrameCap::sync();

        PLOG(Log::DEBUG, "{} {} active", PACER_NAME, PACER_VERSION);
    });

    if (!g_active && g_inactiveReason == "not initialized")
        refuse("initialization failed (see log)");

    return INFO;
}

APICALL EXPORT void PLUGIN_EXIT() {
    // Clean exit (exit dispatcher, SIGTERM, `hyprctl plugin unload`): drop the crash-guard
    // marker even if the plugin refused to activate. Only libstdc++ is used here.
    if (!g_abiTrusted) {
        try {
            clearGuardMarker();
        } catch (...) {}
        return;
    }

    guarded("exit", [] {
        g_active = false; // hooks turn into pure pass-through right away

        g_listeners.clear();
        Covered::shutdown();
        Border::shutdownCursorPause();
        OpaqueFix::shutdown();
        BlurCache::shutdown();
        PreBlur::shutdown();
        FrameCap::shutdown();
        CursorPlane::shutdown();
        Glow::shutdown();
        Border::shutdown();

        if (g_command) {
            HyprlandAPI::unregisterHyprCtlCommand(g_handle, g_command);
            g_command.reset();
        }
        if (g_preblurCommand) {
            HyprlandAPI::unregisterHyprCtlCommand(g_handle, g_preblurCommand);
            g_preblurCommand.reset();
        }

        g_config = {};
    });

    guarded("crash guard", [] { clearGuardMarker(); });
}

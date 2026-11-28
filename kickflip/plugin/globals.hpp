// Shared plugin-wide declarations. Everything of ours lives in namespace kickflip with hidden visibility:
// a hot-reloaded build can never bind to a previous build's globals/vtables (same-name symbols across
// dlopen'ed builds), while Hyprland's own header-inline globals (g_pHyprRenderer, ...) still bind to the
// executable's copies because they are outside our namespace.
#pragma once

#ifndef WLR_USE_UNSTABLE
#define WLR_USE_UNSTABLE
#endif

#include <hyprland/src/plugins/PluginAPI.hpp>

#include <format>
#include <string>

#ifndef KICKFLIP_VERSION
#define KICKFLIP_VERSION "0.1.0-dev"
#endif

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

#define KF_LOCAL __attribute__((visibility("hidden")))

namespace kickflip KF_LOCAL {

    extern HANDLE PHANDLE;

    // Switch the whole plugin to "inert": every hook/listener becomes pass-through (Hyprland's normal slide),
    // running transitions are dropped from a safe point and ONE notification explains why.
    // Safe to call from anywhere (hooks, pass elements, timers).
    void goInert(const std::string& why);

    // true while the plugin may do cube work (init succeeded and nothing failed since)
    bool isActive();

    // log helpers (Hyprland's logger, prefixed)
    void logInfo(const std::string& s);
    void logWarn(const std::string& s);
    void logErr(const std::string& s);
}

#pragma GCC visibility pop

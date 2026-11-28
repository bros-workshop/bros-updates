// Shared plugin-wide declarations. Everything of ours lives in namespace hyprdrip, declared with hidden
// visibility: none of our symbols are exported, so a newly loaded build of this plugin can never bind to a
// still-mapped older build's globals (or the other way round), and nothing of ours can be confused with a
// Hyprland symbol. Hyprland's own headers are always included BEFORE our namespace opens, so references to
// Hyprland's inline globals (g_pHyprRenderer, ...) keep default visibility and bind to the compositor's copies.
#pragma once

#ifndef WLR_USE_UNSTABLE
#define WLR_USE_UNSTABLE
#endif

#include <hyprland/src/plugins/PluginAPI.hpp>

#include <format>
#include <string>

#ifndef HYPRDRIP_VERSION
#define HYPRDRIP_VERSION "0.3.0" // round 2: frame pacing, blur_xray, budget, scanlines
#endif

#define DRIP_NS_BEGIN namespace hyprdrip __attribute__((visibility("hidden"))) {
#define DRIP_NS_END }

DRIP_NS_BEGIN

    extern HANDLE PHANDLE;

    // Switch the whole plugin to "inert": hooks become pass-through (Hyprland's normal animations), running
    // effects are dropped and ONE notification explains why. Safe to call from any hook/event.
    void goInert(const std::string& why);

    // true while hooks may do effect work (init succeeded and nothing has failed since)
    bool isActive();

    // called by the cleanup timer: runs deferred inert cleanup/notification, then sweeps finished effects
    void onTimer();

    // "x,y wxh" for logs (Hyprutils' CBox/Vector2D have no std::formatter here)
    inline std::string str(double x, double y, double w, double h) {
        return std::format("{:.1f},{:.1f} {:.1f}x{:.1f}", x, y, w, h);
    }

DRIP_NS_END

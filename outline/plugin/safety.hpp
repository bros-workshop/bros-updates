// HyprBro plugin safety gate + crash-guard session sentinel. Reusable: kickflip (or any HyprBro plugin) can
// copy plugin/safety.{hpp,cpp} verbatim and configure it at compile time (see the SAFETY_* macros at the top
// of safety.cpp; drip's plugin.mk passes them with -D). Origin: hypr-burn's plugin/safety.* (same logic).
//
// HOW A PLUGIN USES IT - call it in PLUGIN_INIT, before registering hooks:
//
//     std::string why;
//     if (!hbsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(handle).tag, why)) { ...stay inert, notify... }
//
// Version string format: SVersionInfo::tag, e.g. "v0.57.2"; also "0.57.2", "v0.57.2-12-gdeadbee", "0.57". If it is
// empty/unparseable and the ABI hash matches, the tag the headers were generated with (GIT_TAG) is used.
//
// What it checks (all must pass):
//  1. major.minor is on the compiled-in allowlist (SAFETY_ALLOWLIST, e.g. "0.57"): "0.57" allows every 0.57.x,
//     "0.58.1" exactly that release.
//  2. ABI: __hyprland_api_get_hash() (running Hyprland) == __hyprland_api_get_client_hash() (the headers this .so
//     was compiled against). Hyprland 0.57.2 itself only compares the API version string "0.2" when loading a
//     plugin, so without this a .so built for another Hyprland build would load and could crash the compositor.
// On failure it returns false and sets `why` to a one-line, human-readable reason (fit for a notification).
//
// The sentinel: while the .so is mapped into a Hyprland process, that process has a line in
//   ${SAFETY_ENV_PREFIX}_STATE_DIR  or  $HYPRBRO_STATE  or  ${XDG_STATE_HOME:-~/.local/state}/hyprbro   /armed
// (HyprBro's loader, hypr/hyprbro.lua, reads that file for its crash ladder; several plugins share it: each
// removes only its own line, matched by process key AND .so path)
// "<boot_id> <pid> <starttime> <unix_time> <so_path>", added at dlopen (static constructor, before pluginInit) and
// removed at dlclose / clean exit (static destructor). A crash, SIGKILL, power loss or freeze leaves it behind;
// HyprBro's loader then benches the plugins for a session (2 unclean ends in 10 min: bail).
// Env: HYPRBRO_SENTINEL=off|force (all HyprBro plugins) or ${SAFETY_ENV_PREFIX}_SENTINEL=off|force (this one).
#pragma once

#include <string>

namespace hbsafety __attribute__((visibility("hidden"))) {
    bool versionAllowed(const std::string& hyprlandVersion, std::string& why);
    const char* buildInfo();  // "<TAG> commit=... tag=... allow=... ;"
}

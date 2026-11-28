// Build-system smoke test (owner: build & safety). NOT part of hypr-burn.so (files starting with '_'
// are excluded by plugin/plugin.mk). Built by `make -f plugin/plugin.mk buildtest` into
// build/_buildtest.so to prove the include/flag set can compile a Hyprland 0.57 plugin, including the
// heavy render/compositor headers the adapter is likely to need, and that safety.cpp links in.
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/config/ConfigManager.hpp>

#include "safety.hpp"

#include <stdexcept>

static HANDLE g_handle = nullptr;

// Do NOT change this function.
APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    g_handle = handle;

    // The recommended first thing an adapter does (see plugin/safety.hpp).
    std::string why;
    if (!burnsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(g_handle).tag, why)) {
        HyprlandAPI::addNotification(g_handle, "[hypr-burn buildtest] " + why, CHyprColor{1.0, 0.3, 0.2, 1.0}, 8000);
        throw std::runtime_error("[hypr-burn buildtest] " + why);
    }

    // Touch a few things so the compiler has to resolve real types from the headers.
    const bool safeMode = g_pCompositor && g_pCompositor->m_safeMode;
    (void)safeMode;

    return {"hypr-burn-buildtest", "build-system smoke test, does nothing", "hypr-burn", "0.0"};
}

APICALL EXPORT void PLUGIN_EXIT() {}

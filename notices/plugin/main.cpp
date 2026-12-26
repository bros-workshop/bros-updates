#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/ipc/s2/S2.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>

#include "safety.hpp"

#include <memory>
#include <string_view>
#include <unordered_map>

// Halfpipe hands its messages to the desktop shell itself (src/notification/Shell.cpp there), also when a broken settings
// file has unloaded every module. What is left here is one event for the session recorder.

#pragma GCC visibility push(hidden)

namespace {
    class Resizes {
      public:
        Resizes() {
            // Socket2 has no split-resize event. Send no window metadata.
            // The receiver coalesces these with move/open/close before taking a snapshot.
            auto watch = [this](PHLWINDOW w) {
                m_resizes[w.get()] = w->m_events.resize.listen([] {
                    if (const auto& socket = IPC::Socket2::sock())
                        socket->postEvent({.event = "brosresize", .data = ""});
                });
            };
            m_open = Event::bus()->m_events.window.open.listen(watch);
            m_close = Event::bus()->m_events.window.close.listen([this](PHLWINDOW w) { m_resizes.erase(w.get()); });
            for (const auto& w : Desktop::windowState()->windows())
                watch(w);
        }

      private:
        std::unordered_map<const void*, CHyprSignalListener> m_resizes;
        CHyprSignalListener m_open, m_close;
    };

    std::unique_ptr<Resizes> resizes;
}

#pragma GCC visibility pop

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    const PLUGIN_DESCRIPTION_INFO info{"hypr-notices", "BrOS session events", "HyprBro", "0.2.0"};
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        return info;

    try {
        std::string why;
        if (hbsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(handle).tag, why))
            resizes = std::make_unique<Resizes>();
    } catch (...) {
        // Without it a reopened window has its opening size.
    }
    return info;
}

APICALL EXPORT void PLUGIN_EXIT() {
    resizes.reset();
}

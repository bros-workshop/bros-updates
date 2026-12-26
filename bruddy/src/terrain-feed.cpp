// SPDX-License-Identifier: MIT
// Publish geometry and host the private, compositor-local terrain classifier.
#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/desktop/state/FocusState.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/ipc/s1/S1.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/screenshare/ScreenshareManager.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/render/WindowRenderPresentation.hpp>
#include <hyprland/src/state/MonitorState.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <format>
#include <fstream>
#include <string>
#include <unordered_map>
#include <unistd.h>

#include "../../drip/plugin/safety.hpp"
#include "world-view.hpp"
#include "world-rider.hpp"

namespace {
using Clock = std::chrono::steady_clock;
std::string path, previous;
bool enabled;
Clock::time_point sampled;
CHyprSignalListener render, layerOpen, layerClose, destroyed, newPluginEvent, burn;
CHyprSignalListener layout, focusedMonitor, reloaded, opened;
SP<IPC::Socket1::SCommand> watch, worldCommand, contextCommand, speechCommand, turnCommand;
CHyprSignalListener worldFrame;
bruddy::WorldView worldView;
bruddy::Rider rider;
HANDLE plugin;
unsigned layerVersion, nextId, burned;
std::unordered_map<const void*, unsigned> names;

unsigned id(const PHLWINDOW& window) {
    if (!window) return 0;
    const auto [found, fresh] = names.try_emplace(window.get(), nextId + 1);
    if (fresh) ++nextId;
    return found->second;
}

bool speechClear(const PHLMONITOR& monitor, bool checkApps = false) {
    if (!monitor || !monitor->m_dpmsStatus || monitor->isMirror() || !monitor->m_mirrors.empty() ||
        !g_pSessionLockManager || g_pSessionLockManager->isSessionLocked() ||
        Fullscreen::controller()->getFullscreenWindow(monitor) ||
        !Screenshare::mgr() || Screenshare::mgr()->isOutputBeingSSd(monitor) ||
        Screenshare::mgr()->outputCopyFBState(monitor).activeSessions)
        return false;
    const auto focus = Desktop::focusState()->window();
    if (Desktop::focusState()->surface() && (!focus || Desktop::focusState()->surface() != focus->resource()))
        return false;
    if (!checkApps) return true;
    for (const auto& w : Desktop::windowState()->windows()) {
        if (!w || !w->mapped() || w->isHidden() || !w->presentation().visibleOnMonitor(monitor)) continue;
        if (w->getContentType() == NContentType::CONTENT_TYPE_GAME) return false;
        // Dedicated meeting and slide-show clients can present without a
        // microphone. Use application identity only, never titles or pixels.
        std::string app = w->metadata().appID();
        std::ranges::transform(app, app.begin(), [](unsigned char c) { return char(std::tolower(c)); });
        for (const auto name : {"zoom", "us.zoom.zoom", "zoom workplace", "teams", "teams-for-linux",
                                "com.microsoft.teams", "webex", "org.jitsi.jitsi-meet", "libreoffice-impress",
                                "soffice.bin:impress", "org.kde.calligrastage", "obs", "com.obsproject.studio"})
            if (app == name) return false;
    }
    return true;
}

void publish(bool immediate) {
    if (!enabled) return;
    const auto time = Clock::now();
    if (!immediate && time - sampled < std::chrono::milliseconds(30)) return;
    sampled = time;
    auto monitor = Desktop::focusState()->monitor();
    if (!monitor) {
        for (const auto& output : State::monitorState()->monitors()) {
            if (output && output->m_enabled && output->m_dpmsStatus && !output->isMirror()) {
                monitor = output;
                break;
            }
        }
    }
    const auto focus = Desktop::focusState()->window();
    std::string json = "{}";
    if (monitor && monitor->m_dpmsStatus && !monitor->isMirror()) {
        static const CConfigValue<Config::INTEGER> animations("animations:enabled");
        // Only to tell one page from another. A workspace's name can be the person's own words, and stays here.
        const auto page = monitor->m_activeWorkspace ? std::hash<std::string>{}(monitor->m_activeWorkspace->addressableName()) : 0;
        json = std::format(R"({{"monitor":{},"workspace":{},"focus":{},"layers":{},"burn":{},"animations":{},"windows":[)",
                           monitor->m_id, page, id(focus), layerVersion, burned, animations.good() && *animations);
        const auto full = Fullscreen::controller()->getFullscreenWindow(monitor);
        bool first = true;
        auto stacking = Desktop::windowState()->windows();
        std::erase_if(stacking, [](const PHLWINDOW& window) { return !window; });
        std::stable_partition(stacking.begin(), stacking.end(), [](const PHLWINDOW& window) { return !window->isFloating(); });
        for (const auto& window : stacking) {
            if (!window || !window->mapped() || window->isHidden() ||
                !window->presentation().visibleOnMonitor(monitor))
                continue;
            using Geometric = Desktop::View::IGeometric;
            const auto drawn = window->presentation().renderPresentation();
            const auto p = window->position(Geometric::GEOMETRIC_CURRENT) + drawn.workspaceOffset + drawn.floatingOffset;
            const auto s = window->size(Geometric::GEOMETRIC_CURRENT);
            if (!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(s.x) ||
                !std::isfinite(s.y) || s.x < 1 || s.y < 1)
                continue;
            json += std::format(R"({}{{"id":{},"box":[{:.2f},{:.2f},{:.2f},{:.2f}],"fullscreen":{}}})",
                                first ? "" : ",", id(window), p.x, p.y, s.x, s.y, window == full);
            first = false;
        }
        const bool clear = speechClear(monitor);
        json += std::format(R"(],"speech_clear":{}}})", clear);
    }
    if (json == previous) return;
    const auto incoming = path + ".new";
    std::ofstream file(incoming, std::ios::trunc);
    file << json;
    file.close();
    if (!file) return;
    if (rename(incoming.c_str(), path.c_str()) == 0)
        previous = std::move(json);
}

void changedLayer(const PHLLS& layer, bool opened) {
    if (layer && layer->m_namespace == "hyprbro-bruddy") return rider.layer(layer, opened);
    ++layerVersion;
    publish(true);
}

void listenForBurn(const SP<Event::CEventBus::CCustomEvent>& event) {
    if (event->m_name != "hyprbro:drip:burn") return;
    burn = event->m_event.listen([](const std::vector<Event::CEventBus::CCustomEvent::ValidVariant>& args) {
        if (!enabled || args.size() != 1) return;
        const auto window = std::get_if<PHLWINDOWREF>(&args.front());
        if (!window) return;
        burned = id(window->lock());
        publish(true);
    });
}

// Per-frame work exists only while he is on. A GPU read still in flight at "off" is dropped on the next "on".
void watchFrames() {
    auto& events = Event::bus()->m_events;
    render = events.render.pre.listen([](const PHLMONITOR&) { publish(false); });
    worldFrame = events.render.stage.listen([](const Event::SRenderStageEvent& e) {
        worldView.landing = rider.moving();
        worldView.frame(e, id);
        rider.frame(e);
    });
}

void disable() {
    render.reset();
    worldFrame.reset();
    worldView.disable();
    rider.off();
    enabled = false;
    previous.clear();
    names.clear();
    burned = 0;
    if (!path.empty()) {
        unlink(path.c_str());
        unlink((path + ".new").c_str());
    }
}
}

APICALL EXPORT std::string PLUGIN_API_VERSION() { return HYPRLAND_API_VERSION; }

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    const PLUGIN_DESCRIPTION_INFO info{"hypr-bruddy", "Window terrain for Little Bro", "BrOS", "0.2"};
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        return info;
    std::string why;
    if (!hbsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(handle).tag, why))
        return info;
    plugin = handle;
    path = g_pCompositor->m_instancePath + "/bruddy-terrain.json";
    disable();
    watch = HyprlandAPI::registerHyprCtlCommand(handle, {
        .name = "bruddywatch",
        .match = IPC::Socket1::COMMAND_MATCH_PREFIX,
        .handler = [](const IPC::Socket1::SRequest& request) -> IPC::Socket1::SResponse {
            if (request.command == "bruddywatch on") {
                enabled = true;
                watchFrames();
                previous.clear(); // Recreate a lost feed even when the desktop is unchanged.
                publish(true);
                return "ok";
            }
            if (request.command == "bruddywatch off") {
                disable();
                return "ok";
            }
            return "expected on or off";
        },
    });
    auto& events = Event::bus()->m_events;
    worldView.start();
    rider.start();
    turnCommand = HyprlandAPI::registerHyprCtlCommand(handle, {
        .name = "bruddyturn",
        .match = IPC::Socket1::COMMAND_MATCH_PREFIX,
        .handler = [](const IPC::Socket1::SRequest& request) -> IPC::Socket1::SResponse {
            return enabled ? rider.command(request.command) : "Little Bro is off";
        },
    });
    worldCommand = HyprlandAPI::registerHyprCtlCommand(handle, {
        .name = "bruddyworld",
        .match = IPC::Socket1::COMMAND_MATCH_PREFIX,
        .handler = [](const IPC::Socket1::SRequest& request) -> IPC::Socket1::SResponse {
            return enabled ? worldView.command(request.command) : "Little Bro is off";
        },
    });
    speechCommand = HyprlandAPI::registerHyprCtlCommand(handle, {
        .name = "bruddyspeech",
        .match = IPC::Socket1::COMMAND_MATCH_PREFIX,
        .handler = [](const IPC::Socket1::SRequest& request) -> IPC::Socket1::SResponse {
            const auto mon = Desktop::focusState()->monitor();
            const auto focus = Desktop::focusState()->window();
            if (!enabled || !mon || request.command != std::format("bruddyspeech {} {}", mon->m_id, id(focus)) ||
                !speechClear(mon, true)) return "{}";
            return worldView.speech(focus, mon);
        },
    });
    contextCommand = HyprlandAPI::registerHyprCtlCommand(handle, {
        .name = "bruddycontext",
        .match = IPC::Socket1::COMMAND_MATCH_PREFIX,
        .handler = [](const IPC::Socket1::SRequest& request) -> IPC::Socket1::SResponse {
            const auto focus = Desktop::focusState()->window();
            if (!enabled || !focus || request.command != std::format("bruddycontext {}", id(focus)))
                return "{}";
            return worldView.context(focus, Desktop::focusState()->monitor());
        },
    });
    // The first frame after mapping a window may also be the last on a quiet desktop.
    opened = events.window.open.listen([](const PHLWINDOW&) { sampled = {}; });
    layerOpen = events.layer.opened.listen([](const PHLLS& layer) { changedLayer(layer, true); });
    layerClose = events.layer.closed.listen([](const PHLLS& layer) { changedLayer(layer, false); });
    layout = events.monitor.layoutChanged.listen([] {
        ++layerVersion;
        publish(true);
    });
    focusedMonitor = events.monitor.focused.listen([](const PHLMONITOR&) { publish(true); });
    reloaded = events.config.reloaded.listen([] {
        ++layerVersion;
        publish(true);
    });
    destroyed = events.window.destroy.listen([](const PHLWINDOWREF& window) {
        if (const auto live = window.lock()) names.erase(live.get());
    });
    newPluginEvent = events.pluginEventAdded.listen(listenForBurn);
    if (const auto event = events.plugin.find("hyprbro:drip:burn"); event != events.plugin.end())
        listenForBurn(event->second);
    return info;
}

APICALL EXPORT void PLUGIN_EXIT() {
    if (!plugin) return;
    disable();
    worldView.stop();
    rider.stop();
    if (turnCommand) HyprlandAPI::unregisterHyprCtlCommand(plugin, turnCommand);
    if (worldCommand) HyprlandAPI::unregisterHyprCtlCommand(plugin, worldCommand);
    if (speechCommand) HyprlandAPI::unregisterHyprCtlCommand(plugin, speechCommand);
    if (contextCommand) HyprlandAPI::unregisterHyprCtlCommand(plugin, contextCommand);
    opened.reset();
    layerOpen.reset();
    layerClose.reset();
    layout.reset();
    focusedMonitor.reset();
    reloaded.reset();
    destroyed.reset();
    newPluginEvent.reset();
    burn.reset();
    if (watch) HyprlandAPI::unregisterHyprCtlCommand(plugin, watch);
}

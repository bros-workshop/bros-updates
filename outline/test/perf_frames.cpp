// Frame counters for the private compositor used by perf.sh.
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>

#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace {
    CHyprSignalListener stage, presented;
    bool rebuildingBlur;
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE) {
    const char* sandbox = std::getenv("HYPRBRO_NO_LIVE");
    if (sandbox && std::string_view(sandbox) == "1" && std::string_view(__hyprland_api_get_hash()) == __hyprland_api_get_client_hash()) {
        stage = Event::bus()->m_events.render.stage.listen([](const Event::SRenderStageEvent& event) {
            if (!event.monitor || event.monitor->m_name != "WLC")
                return;
            if (event.stage == RENDER_PRE) {
                rebuildingBlur = event.monitor->m_blurFBDirty && event.monitor->m_blurFBShouldRender;
                // Outline loads first, so this includes the dependency and manual redraw damage.
                size_t pixels = 0;
                event.monitor->m_damage.getBufferDamage(1).forEachRect([&](const auto& r) {
                    pixels += size_t(r.x2 - r.x1) * (r.y2 - r.y1);
                });
                std::fprintf(stderr, "perf pending %zu\n", pixels);
            }
            if (event.stage != RENDER_POST)
                return;
            if (rebuildingBlur && !event.monitor->m_blurFBDirty)
                std::fputs("perf blur rebuilt\n", stderr);
            if (!presented)
                presented = event.monitor->m_events.presented.listen([](const Time::steady_tp&) { std::fputs("perf presented\n", stderr); });
            std::fputs("perf rendered\n", stderr);
        });
    }
    return {"outline-perf-frames", "Private benchmark frame counters", "BrOS", "1"};
}

APICALL EXPORT void PLUGIN_EXIT() {
    presented.reset();
    stage.reset();
}

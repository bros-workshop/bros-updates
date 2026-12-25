#pragma once

#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/config/values/types/BoolValue.hpp>
#include <hyprland/src/config/values/types/FloatValue.hpp>
#include <hyprland/src/config/values/types/IntValue.hpp>
#include <hyprland/src/config/values/types/StringValue.hpp>
#include <hyprland/src/debug/log/Logger.hpp>

#include <functional>
#include <string>

namespace Render {
    class CRenderContext;
    class CRenderPass;
    class IFramebuffer;
}
class IPassElement;

#define PACER_NAME    "hypr-pacer"
#define PACER_VERSION "0.1.0"

namespace Pacer {
    // PACER_LOCAL: these must not become STB_GNU_UNIQUE symbols. A unique symbol binds to the first
    // definition loaded into the process, so a newer build hot-loaded after an older one (whose
    // code stays mapped after unload) would share the older build's variables, with the older
    // struct layout. Hidden visibility keeps each build's globals its own.
#define PACER_LOCAL __attribute__((visibility("hidden")))
    PACER_LOCAL inline HANDLE g_handle = nullptr;

    // true only after the version gate passed and init finished; every hook checks it.
    PACER_LOCAL inline bool g_active = false;

    struct SConfig {
        // plugin:pacer:enabled           master switch for the border driver
        SP<Config::Values::CBoolValue> enabled;
        // plugin:pacer:border_fps        border repaint rate while something rotates
        SP<Config::Values::CIntValue> borderFps;
        // plugin:pacer:border_period     seconds per revolution (<= 0: static gradient)
        SP<Config::Values::CFloatValue> borderPeriod;
        // plugin:pacer:frame_cap         cap the render rate of listed / evdi outputs
        SP<Config::Values::CBoolValue> frameCap;
        // plugin:pacer:frame_cap_monitors  "auto" (evdi outputs) and/or monitor names, comma separated
        SP<Config::Values::CStringValue> frameCapMonitors;
        // plugin:pacer:frame_cap_fps     0 = the output's own refresh rate
        SP<Config::Values::CIntValue> frameCapFps;
        // plugin:pacer:frame_cap_margin_us  allow renders this much earlier than 1/fps
        SP<Config::Values::CIntValue> frameCapMarginUs;
        // plugin:pacer:glow_band         draw the inner glow only in the edge band where it shows
        SP<Config::Values::CBoolValue> glowBand;
        // plugin:pacer:tight_damage      per tick, repaint only the pixels the border covers
        SP<Config::Values::CBoolValue> tightDamage;
        // plugin:pacer:sync_to_frames    advance the border inside frames that render anyway
        SP<Config::Values::CBoolValue> syncToFrames;
        // plugin:pacer:sync_to_cursor    turn the border inside animated-cursor ticks (one frame serves both)
        SP<Config::Values::CBoolValue> syncToCursor;
        // plugin:pacer:exact_damage      tight_damage in exact physical pixels (the border's band + corner zones)
        SP<Config::Values::CBoolValue> exactDamage;
        // plugin:pacer:opaque_band       tell the render pass the border's straight band is opaque (nothing under it is drawn)
        SP<Config::Values::CBoolValue> opaqueBand;
        // plugin:pacer:cursor_plane_cache  keep the rendered hw cursor plane buffer of each animation frame
        SP<Config::Values::CBoolValue> cursorPlaneCache;
        // plugin:pacer:cursor_plane_cache_client  also keep plane buffers of client (wl_pointer.set_cursor) shm cursor surfaces, keyed by pixel content
        SP<Config::Values::CBoolValue> cursorPlaneCacheClient;
        // plugin:pacer:partial_preblur   re-blur only what a background/bottom layer commit changed
        SP<Config::Values::CBoolValue> partialPreblur;
        // plugin:pacer:live_blur_cache   keep each live-blurred surface's blur while nothing behind it changes
        SP<Config::Values::CBoolValue> liveBlurCache;
        // plugin:pacer:opaque_fix        opaque check that works at fractional scale (enables direct scanout)
        SP<Config::Values::CBoolValue> opaqueFix;
        // plugin:pacer:idle_pause_seconds  stop the border rotation after this long without input (0 = never)
        SP<Config::Values::CIntValue> idlePauseSeconds;
        // plugin:pacer:idle_pause_cursor   also hold Hyprland's animated theme cursor while idle-paused
        SP<Config::Values::CBoolValue> idlePauseCursor;
        // plugin:pacer:covered_cull      skip windows + pre-blur under an opaque full-monitor top/overlay layer
        SP<Config::Values::CBoolValue> coveredCull;
        // plugin:pacer:partial_preblur_max_pct  above this share of the monitor (damage incl. 2x blur radius): stock full pre-blur
        SP<Config::Values::CIntValue> partialPreblurMaxPct;
        // plugin:pacer:partial_preblur_extra_pct  extra margin (% of the blur radius) around each partial re-blur
        SP<Config::Values::CIntValue> partialPreblurExtraPct;
    };
    PACER_LOCAL inline SConfig g_config;

    namespace Border {
        bool        init(std::string& err); // find + install the draw hook, start the timer
        void        shutdown();             // remove timer + hook, repaint rotated borders at their base angle
        void        kick();                 // tick soon (focus / workspace / fullscreen changes)
        void        onRenderPre(PHLMONITOR mon); // a frame is about to render: advance here if a tick is (nearly) due
        void        onCursorChanged();           // the cursor image changed (animation tick): a frame follows on its monitor
        void        onInput();                   // user input: resets the idle-pause timer, resumes a paused border
        bool        initCursorPause(std::string& err); // hook CCursorManager::tickAnimatedCursor (optional)
        void        shutdownCursorPause();
        std::string status(bool json);
    }

    namespace CursorPlane {
        bool        init(std::string& err); // hook CPointerManager::renderHWCursorBuffer (optional)
        void        shutdown();             // drop cached buffers, remove the hook
        void        onMonitorChanged();     // hotplug: drop entries of removed monitors
        std::string status(bool json);
    }

    namespace Glow {
        bool        init(std::string& err); // hook renderInnerGlow (optional: failure leaves the stock glow)
        void        shutdown();
        std::string status(bool json);
    }

    namespace FrameCap {
        bool        init(std::string& err); // find onFrame; the hook is only installed while frame_cap is on
        void        shutdown();             // flush deferred frames, remove timers + hook
        void        sync();                 // apply frame_cap / frame_cap_monitors changes (cheap, call often)
        void        onPreCommit(PHLMONITOR mon);
        void        onMonitorChanged();     // hotplug: drop cached decisions and dead monitors
        std::string status(bool json);
    }

    namespace Covered {
        bool        init(std::string& err);
        void        shutdown();
        void        update(PHLMONITOR mon); // render.pre: recompute for this frame
        bool        isCovered(Monitor::CMonitor* mon);
        void        noteSkippedBlur();
        void        reset();
        std::string status(bool json);
    }

    namespace OpaqueFix {
        bool        init(std::string& err);
        void        shutdown();
        std::string status(bool json);
    }

    namespace PreBlur {
        bool        init(std::string& err); // install the hooks (optional: failure leaves stock behavior)
        void        shutdown();             // hand every monitor back to the full pre-blur, remove hooks
        void        reset();                // config reload / monitor change: drop all partial state (full pre-blur next)
        void        onRenderPost(PHLMONITOR mon);
        bool        hooked();
        // `region` (monitor pixels) of what this background or bottom layer shows changed through its subsurface.
        // True: only that part of the pre-blur will be made again. False: mark the whole pre-blur dirty instead.
        bool        changed(const void* layer, const Hyprutils::Math::CRegion& region);
        void        forgetReported();
        void        refreshAll();           // debug/tests: dirty every blurFB like a stock layer commit + damage everything
        std::string status(bool json);
    }

    // the picture below the windows, kept while a partial pre-blur runs often
    namespace Backdrop {
        bool ready(Monitor::CMonitor* mon); // a partial pre-blur needs only D + R on the screen
        void queued(const PHLMONITOR& mon, const IPassElement* element, const Hyprutils::Math::CRegion& changed); // a partial pre-blur for `changed` is in this frame's pass
        void apply(Render::CRenderPass* pass, Render::CRenderContext& ctx, const PHLMONITOR& mon, bool usable);   // before the pass renders
        SP<Render::IFramebuffer> source(Monitor::CMonitor* mon); // what this frame's pre-blur reads, or nullptr: the screen, as ever
        void        forget(Monitor::CMonitor* mon);
        void        shutdown(); // forget all
        std::string status();
    }

    namespace BlurCache {
        bool        init(std::string& err); // after PreBlur::init, whose blurMainFramebuffer hook calls blur()
        void        shutdown();
        void        reset(); // blur settings, monitors: keep nothing from before
        bool        on();    // live_blur_cache
        bool        hooked();
        // the live blur of ctx's current surface: kept from an earlier frame, or original(region) where it is out of date (then kept)
        SP<Render::IFramebuffer> blur(Render::CRenderContext& ctx, const Hyprutils::Math::CRegion& damage,
                                      const std::function<SP<Render::IFramebuffer>(const Hyprutils::Math::CRegion&)>& original);
        void frameStarts(Monitor::CMonitor* mon); // right before the monitor's collected damage is taken for a frame
        std::string status(bool json);
    }

    // Shared hook lookup: exactly one exported function whose demangled name starts with `demangledPrefix`.
    void* findFunction(const std::string& mangledFragment, const std::string& demangledPrefix, std::string& err);
}

#define PLOG(level, fmt, ...) LOG(level, "[" PACER_NAME "] " fmt __VA_OPT__(, ) __VA_ARGS__)

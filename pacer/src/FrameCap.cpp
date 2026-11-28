// Frame cap: limits how often Hyprland renders outputs whose page flips complete
// faster than their refresh rate (evdi / DisplayLink: a flip "completes" as soon as
// DisplayLinkManager grabs the frame, so animations render at hundreds of fps).
//
// Mechanism: a hook on Monitor::CMonitorFrameScheduler::onFrame. For a capped output,
// if its last render began less than (1/fps - margin) ago, the call is deferred with a
// per-monitor one-shot timer; frame events that arrive while one is pending are
// coalesced. When the timer fires, the original onFrame runs unchanged, so everything
// it does (tearing bookkeeping, new_render_scheduling, direct scanout, frame
// callbacks / presentation feedback via renderMonitor) still happens, only later.
//
// Safety rules
//  * The hook is only installed the first time frame_cap is turned on; with the
//    default config the function is never patched.
//  * Pass-through (no cap) while the output is tearing or doing direct scanout.
//  * Timers capture a weak monitor ref and look up monitor->m_frameScheduler when they
//    fire; nothing holds a raw monitor/scheduler pointer across event-loop turns.
//  * Turning the cap off, changing the monitor list, unloading, or a monitor going
//    away flushes pending deferrals with a normal scheduleFrame(), so no frame is lost.

#include "Pacer.hpp"
#include "Access.hpp"

#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/state/MonitorState.hpp>

#include <algorithm>
#include <chrono>
#include <filesystem>
#include <format>
#include <ranges>

using namespace Pacer;

namespace {
    using FOnFrame = void (*)(Monitor::CMonitorFrameScheduler*);

    struct SMonState {
        PHLMONITORREF       mon;
        std::string         name;

        bool                resolved = false;
        bool                capped   = false;
        std::string         reason;

        Time::steady_tp     lastBegin{};
        bool                hasLast = false;

        SP<CEventLoopTimer> timer;
        bool                pending = false;

        // stats
        uint64_t        passed = 0, deferred = 0, coalesced = 0, bypassed = 0;
        uint64_t        windowCommits = 0;
        uint64_t        totalCommits  = 0; // monotonic, for benchmarks (bro lift)
        Time::steady_tp windowStart{};
        float           commitRate = 0.F; // commits/s over the last ~1 s window
        Time::steady_tp lastCommit{};
    };

    struct SCapState {
        void*                     onFrameAddr = nullptr;
        CFunctionHook*            hook        = nullptr; // created on first enable, kept until unload
        bool                      wanted      = false;   // frame_cap value at the last sync
        std::string               lastList;
        bool                      listInit = false;
        std::vector<UP<SMonState>> mons;
    } g;

    bool isEvdiConnector(const std::string& connector) {
        // /sys/class/drm/card<N>-<connector>/device is the DRM card; its device is the
        // evdi platform device, whose driver link ends in "evdi".
        std::error_code ec;
        for (const auto& entry : std::filesystem::directory_iterator("/sys/class/drm", ec)) {
            const auto NAME = entry.path().filename().string();
            if (!NAME.starts_with("card"))
                continue;

            const auto DASH = NAME.find('-');
            if (DASH == std::string::npos || DASH == 4 || NAME.substr(DASH + 1) != connector)
                continue;

            if (!std::ranges::all_of(NAME.substr(4, DASH - 4), [](char c) { return c >= '0' && c <= '9'; }))
                continue;

            for (const char* rel : {"device/device/driver", "device/driver"}) {
                std::error_code ec2;
                const auto      DRIVER = std::filesystem::canonical(entry.path() / rel, ec2);
                if (!ec2 && DRIVER.filename() == "evdi")
                    return true;
            }
        }
        return false;
    }

    std::vector<std::string> listTokens(const std::string& list) {
        std::vector<std::string> out;
        std::string              cur;
        for (char c : list) {
            if (c == ',' || c == ' ' || c == '\t') {
                if (!cur.empty())
                    out.emplace_back(std::move(cur));
                cur.clear();
            } else
                cur += c;
        }
        if (!cur.empty())
            out.emplace_back(std::move(cur));
        return out;
    }

    void resolve(SMonState& st, const PHLMONITOR& mon) {
        st.resolved = true;
        st.capped   = false;
        st.reason   = "";
        st.name     = mon->m_name;

        for (const auto& tok : listTokens(g_config.frameCapMonitors->value())) {
            if (tok == "auto") {
                if (isEvdiConnector(mon->m_name)) {
                    st.capped = true;
                    st.reason = "evdi";
                    break;
                }
            } else if (tok == mon->m_name) {
                st.capped = true;
                st.reason = "listed";
                break;
            }
        }

        PLOG(Log::DEBUG, "frame cap: {} -> {}{}", st.name, st.capped ? "capped" : "not capped", st.reason.empty() ? "" : " (" + st.reason + ")");
    }

    SMonState* find(const PHLMONITORREF& ref) {
        for (auto& s : g.mons) {
            if (s->mon == ref)
                return s.get();
        }
        return nullptr;
    }

    SMonState* findOrCreate(const PHLMONITOR& mon) {
        for (auto& s : g.mons) {
            if (s->mon == mon)
                return s.get();
        }
        auto& st = g.mons.emplace_back(makeUnique<SMonState>());
        st->mon  = mon;
        st->name = mon->m_name;
        return st.get();
    }

    std::chrono::microseconds minInterval(const Monitor::CMonitor& mon) {
        const auto FPSOVERRIDE = g_config.frameCapFps->value();
        const auto FPS         = FPSOVERRIDE > 0 ? sc<double>(FPSOVERRIDE) : sc<double>(mon.m_refreshRate);
        const auto MARGIN      = std::clamp<int64_t>(g_config.frameCapMarginUs->value(), 0, 20'000);
        const auto US          = sc<int64_t>(1'000'000.0 / std::clamp(FPS, 1.0, 1000.0)) - MARGIN;
        return std::chrono::microseconds(std::max<int64_t>(US, 1000));
    }

    void callOriginal(SMonState* st, Monitor::CMonitorFrameScheduler* sched) {
        if (st) {
            st->lastBegin = Time::steadyNow();
            st->hasLast   = true;
        }
        rc<FOnFrame>(g.hook->m_original)(sched);
    }

    // a deferred frame is dropped; ask the output for a normal frame instead
    void flush(SMonState& st) {
        if (!st.pending)
            return;

        st.pending = false;
        if (st.timer)
            st.timer->updateTimeout(std::nullopt);

        if (const auto MON = st.mon.lock(); MON && MON->m_enabled)
            MON->scheduleFrame(Aquamarine::IOutput::AQ_SCHEDULE_NEEDS_FRAME);
    }

    void onDeferredFire(const PHLMONITORREF& ref) {
        auto* st = find(ref);
        if (!st || !st->pending)
            return;

        st->pending = false;

        const auto MON = ref.lock();
        if (!MON || !MON->m_frameScheduler || !g.hook || !g.hook->m_original)
            return;

        callOriginal(st, MON->m_frameScheduler.get());
    }

    void arm(SMonState& st, std::chrono::microseconds delay) {
        if (!st.timer) {
            st.timer = makeShared<CEventLoopTimer>(std::nullopt, [ref = st.mon](SP<CEventLoopTimer>, void*) { onDeferredFire(ref); }, nullptr);
            g_pEventLoopManager->addTimer(st.timer);
        }
        st.timer->updateTimeout(delay);
    }

    void hkOnFrame(Monitor::CMonitorFrameScheduler* self) {
        const auto ORIGINAL = rc<FOnFrame>(g.hook->m_original);

        if (!g_active || !g.wanted) {
            ORIGINAL(self);
            return;
        }

        const auto MON = Access::monitor(*self).lock();
        if (!MON) {
            ORIGINAL(self);
            return;
        }

        auto* st = findOrCreate(MON);
        if (!st->resolved)
            resolve(*st, MON);

        if (!st->capped) {
            ORIGINAL(self);
            return;
        }

        if (MON->m_tearingState.activelyTearing || MON->m_directScanoutIsActive) {
            st->bypassed++;
            callOriginal(st, self);
            return;
        }

        if (st->pending) {
            st->coalesced++;
            return;
        }

        const auto NOW = Time::steadyNow();
        const auto MIN = minInterval(*MON);
        const auto AGO = std::chrono::duration_cast<std::chrono::microseconds>(NOW - st->lastBegin);

        if (!st->hasLast || AGO >= MIN) {
            st->passed++;
            callOriginal(st, self);
            return;
        }

        st->pending = true;
        st->deferred++;
        arm(*st, MIN - AGO);
    }

    void dropDeadMonitors() {
        std::erase_if(g.mons, [](const UP<SMonState>& s) {
            if (!s->mon.expired())
                return false;
            if (s->timer) {
                s->timer->cancel();
                g_pEventLoopManager->removeTimer(s->timer);
            }
            return true;
        });
    }
}

bool FrameCap::init(std::string& err) {
    g.onFrameAddr = findFunction("CMonitorFrameScheduler7onFrame", "Monitor::CMonitorFrameScheduler::onFrame()", err);
    return g.onFrameAddr;
}

void FrameCap::sync() {
    if (!g_active || !g.onFrameAddr)
        return;

    const bool WANT = g_config.frameCap->value();

    if (WANT && !g.hook) {
        g.hook = HyprlandAPI::createFunctionHook(g_handle, g.onFrameAddr, rc<void*>(&hkOnFrame));
        if (!g.hook || !g.hook->hook()) {
            PLOG(Log::ERR, "could not hook CMonitorFrameScheduler::onFrame; frame cap unavailable");
            HyprlandAPI::addNotification(g_handle, "[hypr-pacer] could not hook the frame scheduler; frame cap stays off", CHyprColor{1.F, 0.3F, 0.3F, 1.F}, 8000);
            if (g.hook)
                HyprlandAPI::removeFunctionHook(g_handle, g.hook);
            g.hook        = nullptr;
            g.onFrameAddr = nullptr; // don't retry every tick
            g.wanted      = false;
            return;
        }
        PLOG(Log::DEBUG, "frame cap hook installed");
    }

    if (g.wanted && !WANT) {
        for (auto& s : g.mons)
            flush(*s);
    }
    g.wanted = WANT && g.hook;

    const auto LIST = g_config.frameCapMonitors->value();
    if (!g.listInit || LIST != g.lastList) {
        g.listInit = true;
        g.lastList = LIST;
        for (auto& s : g.mons) {
            flush(*s);
            s->resolved = false;
        }
    }

    dropDeadMonitors();
}

void FrameCap::onMonitorChanged() {
    for (auto& s : g.mons) {
        flush(*s);
        s->resolved = false;
        s->hasLast  = false;
    }
    dropDeadMonitors();
}

void FrameCap::onPreCommit(PHLMONITOR mon) {
    if (!mon)
        return;

    // stats only; cheap enough to keep for every output
    auto*      st  = findOrCreate(mon);
    const auto NOW = Time::steadyNow();
    st->lastCommit = NOW;
    if (st->windowCommits == 0 && st->windowStart == Time::steady_tp{})
        st->windowStart = NOW;

    st->windowCommits++;
    st->totalCommits++;
    const auto SPAN = std::chrono::duration<float>(NOW - st->windowStart).count();
    if (SPAN >= 1.F) {
        st->commitRate    = st->windowCommits / SPAN;
        st->windowCommits = 0;
        st->windowStart   = NOW;
    }
}

void FrameCap::shutdown() {
    g.wanted = false;

    // flush first (scheduleFrame), then unhook: the next onFrame goes straight to Hyprland
    for (auto& s : g.mons) {
        flush(*s);
        if (s->timer) {
            s->timer->cancel();
            g_pEventLoopManager->removeTimer(s->timer);
            s->timer.reset();
        }
    }
    g.mons.clear();

    if (g.hook) {
        HyprlandAPI::removeFunctionHook(g_handle, g.hook);
        g.hook = nullptr;
    }
}

std::string FrameCap::status(bool json) {
    const bool ON     = g_config.frameCap && g_config.frameCap->value();
    const auto MARGIN = g_config.frameCapMarginUs ? g_config.frameCapMarginUs->value() : 0;
    const auto NOW    = Time::steadyNow();

    std::string mons;
    for (const auto& s : g.mons) {
        const auto MON = s->mon.lock();
        if (!MON)
            continue;

        // a rate older than 2 s is stale (output idle)
        const float RATE = std::chrono::duration<float>(NOW - s->lastCommit).count() > 2.F ? 0.F : s->commitRate;
        const auto  MINUS = std::chrono::duration<double, std::micro>(minInterval(*MON)).count();

        if (json)
            mons += std::format(R"({}{{"name":"{}","refresh":{:.3f},"capped":{},"reason":"{}","min_interval_us":{:.0f},"commits_per_s":{:.1f},"commits_total":{},"passed":{},"deferred":{},"coalesced":{},"bypassed":{},"pending":{}}})",
                                mons.empty() ? "" : ",", MON->m_name, MON->m_refreshRate, s->resolved && s->capped, s->reason, MINUS, RATE, s->totalCommits, s->passed, s->deferred, s->coalesced,
                                s->bypassed, s->pending);
        else
            mons += std::format("  {}: {:.2f} Hz, {} commits/s={:.1f} passed={} deferred={} coalesced={} bypassed={}\n", MON->m_name, MON->m_refreshRate,
                                !s->resolved ? "cap not evaluated" : (s->capped ? std::format("capped ({}, min interval {:.0f}us)", s->reason, MINUS) : std::string{"not capped"}),
                                RATE, s->passed, s->deferred, s->coalesced, s->bypassed);
    }

    const auto LIST = g_config.frameCapMonitors ? g_config.frameCapMonitors->value() : std::string{};
    if (json)
        return std::format(R"({{"enabled":{},"hooked":{},"monitors_setting":"{}","margin_us":{},"monitors":[{}]}})", ON, g.hook != nullptr, LIST, MARGIN, mons);

    return std::format("frame cap: {} (hook {}), frame_cap_monitors=\"{}\", margin={}us\n{}", ON ? "on" : "off", g.hook ? "installed" : "not installed", LIST, MARGIN, mons);
}

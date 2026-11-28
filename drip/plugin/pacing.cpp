#include "pacing.hpp"

#include "config.hpp"

#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopTimer.hpp>
#include <hyprland/src/output/Monitor.hpp>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <format>
#include <optional>

DRIP_NS_BEGIN

    CFramePacer* g_pacer = nullptr;

    namespace {
        using Clock = CFramePacer::Clock;

        double secs(Clock::time_point a, Clock::time_point b) {
            return std::chrono::duration<double>(b - a).count();
        }

        Clock::duration dur(double s) {
            return std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(s));
        }

        bool frameLog() { // diagnostics for the nested tests: one line per frame on monitors with effects
            static const bool ON = std::getenv("HYPRDRIP_FRAME_LOG") != nullptr;
            return ON;
        }

        // /sys/class/drm/card<N>-<connector>: the card's device is the evdi platform device (its driver link ends
        // in "evdi"). The same test as hypr-pacer's frame cap (frame_cap_monitors = auto).
        bool isEvdiConnector(const std::string& connector) {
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
    }

    CFramePacer::CFramePacer(std::function<void(const PHLMONITOR&)> damage) : m_damage(std::move(damage)) {}

    CFramePacer::~CFramePacer() {
        // the timer's callback lives in this .so: it must be out of Hyprland's list before dlclose
        if (m_timer) {
            m_timer->cancel();
            if (g_pEventLoopManager)
                g_pEventLoopManager->removeTimer(m_timer);
            m_timer.reset();
        }
    }

    CFramePacer::SMon* CFramePacer::find(const PHLMONITOR& mon) {
        for (auto& s : m_mons) {
            if (s.mon.lock() == mon)
                return &s;
        }
        return nullptr;
    }

    const CFramePacer::SMon* CFramePacer::find(const PHLMONITOR& mon) const {
        for (const auto& s : m_mons) {
            if (s.mon.lock() == mon)
                return &s;
        }
        return nullptr;
    }

    CFramePacer::SMon& CFramePacer::get(const PHLMONITOR& mon) {
        if (auto* s = find(mon); s)
            return *s;
        std::erase_if(m_mons, [](const SMon& s) { return s.mon.expired(); });
        auto& s    = m_mons.emplace_back();
        s.mon      = mon;
        s.evdi     = isEvdiConnector(mon->m_name);
        s.resolved = true;
        LOG(Log::DEBUG, "[hypr-drip] pacing {}: {:.2f} Hz, {}", mon->m_name, mon->m_refreshRate,
            s.evdi ? "evdi (DisplayLink): no vblank, timer-paced" : "vblank-paced unless frames prove otherwise");
        return s;
    }

    double CFramePacer::refreshPeriod(const PHLMONITOR& mon) const {
        if (const int DEBUGHZ = config::debugPaceHz(); DEBUGHZ > 0)
            return 1.0 / DEBUGHZ; // tests: pretend this is the refresh (emulates an output that is faster than it says)
        double hz = mon ? mon->m_refreshRate : 60.0;
        if (!std::isfinite(hz) || hz < 1.0)
            hz = 60.0;
        return 1.0 / std::clamp(hz, 24.0, 500.0);
    }

    int CFramePacer::periodsPerStep(double refresh) const {
        const int CAP = config::maxFps();
        if (CAP <= 0)
            return 1;
        // whole refresh periods (a 45 fps cap on 60 Hz steps every 2nd vblank: never faster than the cap);
        // 5% slack so 60 on a 60.02 Hz panel is not rounded up to 30
        return std::max(1, (int)std::ceil((1.0 / CAP) / refresh - 0.05));
    }

    bool CFramePacer::timerMode(const SMon& s, int n) const {
        return s.evdi || s.unpaced || n > 1;
    }

    bool CFramePacer::beginFrame(const PHLMONITOR& mon) {
        if (!mon)
            return true;
        auto&        s   = get(mon);
        const auto   NOW = Clock::now();
        const double R   = refreshPeriod(mon);
        const int    N   = periodsPerStep(R);
        const double DT  = s.hasLast ? secs(s.last, NOW) : 1e9;
        s.st.frames++;

        // timing verdict: did the frame we asked for come much sooner than one refresh after the step?
        if (s.requested && s.hasLast && !s.evdi) {
            if (DT < 0.75 * R) {
                s.fast = std::min(s.fast + 1, 1000);
                if (s.fast >= 3 && !s.unpaced) {
                    s.unpaced = true;
                    LOG(Log::DEBUG, "[hypr-drip] pacing {}: frames arrive {:.1f} ms apart on a {:.0f} Hz output -> timer pacing", mon->m_name, DT * 1000.0, 1.0 / R);
                }
            } else {
                s.fast = 0;
                if (s.unpaced) {
                    s.unpaced = false;
                    LOG(Log::DEBUG, "[hypr-drip] pacing {}: frames follow the refresh again -> vblank pacing", mon->m_name);
                }
            }
        }
        s.requested = false;
        s.probing   = false;

        const bool TIMER = timerMode(s, N);
        if (TIMER != s.timerMode) {
            s.timerMode = TIMER;
            s.hasDue    = false;
        }

        bool stepNow = false;
        if (!TIMER) {
            // vblank-paced: frames come once per refresh; one that comes in under half a refresh (jitter after a
            // late frame) keeps its pixels, and the wake-up makes sure the next step happens
            stepNow = DT >= 0.5 * R;
            if (!stepNow)
                armWake(s, s.last + dur(R));
        } else {
            const double P = N * R;
            if (!s.hasDue) {
                s.due    = s.hasLast ? s.last + dur(P) : NOW;
                s.hasDue = true;
            }
            if (secs(s.due, NOW) > P) // fell behind (stall, idle): restart the grid here
                s.due = NOW;
            // a frame within a quarter period of the tick takes the step (saves our own frame for it)
            stepNow = secs(NOW, s.due) <= 0.25 * P;
            if (stepNow) {
                s.due += dur(P);
                if (s.unpaced && N == 1 && ++s.sinceProbe >= 32) { // re-check the timing verdict now and then
                    s.sinceProbe = 0;
                    s.probing    = true;
                }
            } else
                armWake(s, s.due);
        }

        if (frameLog())
            LOG(Log::DEBUG, "[hypr-drip] pace {} {} t={:.6f} dt={:.2f}ms mode={}", mon->m_name, stepNow ? "step" : "early", secs(m_epoch, NOW), std::min(DT, 99.0) * 1000.0,
                TIMER ? (s.evdi ? "evdi" : s.unpaced ? "unpaced" : "capped") : "vsync");

        if (!stepNow) {
            s.st.early++;
            return false;
        }
        if (!TIMER)
            s.wake = false; // the step replaces a pending wake-up (rearmed lazily: a stale wake only damages)
        s.hasLast = true;
        s.last    = NOW;
        s.st.steps++;
        return true;
    }

    void CFramePacer::wantNext(const PHLMONITOR& mon) {
        if (!mon)
            return;
        auto&        s = get(mon);
        const double R = refreshPeriod(mon);
        const int    N = periodsPerStep(R);
        if (!timerMode(s, N)) {
            // Hyprland schedules one more frame when this one is done; the output delivers it at its next vblank
            mon->m_pendingFrame = true;
            s.requested         = true;
            return;
        }
        if (!s.hasDue) {
            s.due    = (s.hasLast ? s.last : Clock::now()) + dur(N * R);
            s.hasDue = true;
        }
        if (!s.wake || s.wakeAt != s.due)
            armWake(s, s.due);
        if (s.probing && !s.requested) { // probe: does a requested frame come at the refresh after all?
            s.requested         = true;
            mon->m_pendingFrame = true;
            s.st.probes++;
        }
    }

    CFramePacer::Clock::time_point CFramePacer::frameTime(const PHLMONITOR& mon) const {
        const auto  NOW = Clock::now();
        const auto* s   = find(mon);
        // no recent step on this monitor (an effect drawn where it was not expected): draw it as of now
        if (!s || !s->hasLast || NOW - s->last > std::chrono::milliseconds(250))
            return NOW;
        return s->last;
    }

    void CFramePacer::idle(const PHLMONITOR& mon) {
        auto* s = find(mon);
        if (!s || (!s->wake && !s->hasDue && !s->requested))
            return;
        s->wake      = false;
        s->hasDue    = false;
        s->requested = false;
        s->probing   = false;
        rearm();
    }

    void CFramePacer::clear() {
        m_mons.clear();
        if (m_timer)
            m_timer->updateTimeout(std::nullopt);
    }

    CFramePacer::SStats CFramePacer::stats(const PHLMONITOR& mon) const {
        const auto* s = find(mon);
        return s ? s->st : SStats{};
    }

    std::string CFramePacer::describe(const PHLMONITOR& mon) const {
        const auto* s = find(mon);
        if (!mon)
            return "no monitor";
        const double R = refreshPeriod(mon);
        const int    N = periodsPerStep(R);
        if (!s)
            return std::format("{}: {:.0f} Hz, no effect yet", mon->m_name, 1.0 / R);
        return std::format("{}: {:.0f} Hz{} mode {} | frames {} steps {} early {} wakes {} probes {}", mon->m_name, 1.0 / R, N > 1 ? std::format(" (cap: every {} refreshes)", N) : "",
                           timerMode(*s, N) ? (s->evdi ? "evdi-timer" : s->unpaced ? "unpaced-timer" : "capped-timer") : "vsync", s->st.frames, s->st.steps, s->st.early,
                           s->st.wakes, s->st.probes);
    }

    void CFramePacer::armWake(SMon& s, Clock::time_point at) {
        s.wake   = true;
        s.wakeAt = at;
        rearm();
    }

    void CFramePacer::rearm() {
        if (!g_pEventLoopManager)
            return;
        std::optional<Clock::time_point> next;
        for (const auto& s : m_mons) {
            if (s.wake && (!next || s.wakeAt < *next))
                next = s.wakeAt;
        }
        if (!next) {
            if (m_timer)
                m_timer->updateTimeout(std::nullopt);
            return;
        }
        if (!m_timer) {
            m_timer = makeShared<CEventLoopTimer>(
                std::nullopt,
                [](SP<CEventLoopTimer>, void*) {
                    try {
                        if (g_pacer)
                            g_pacer->onTimer();
                    } catch (const std::exception& e) { goInert(std::string("exception in the frame pacer: ") + e.what()); } catch (...) {
                        goInert("unknown exception in the frame pacer");
                    }
                },
                nullptr);
            g_pEventLoopManager->addTimer(m_timer);
        }
        const double IN = std::max(0.0, secs(Clock::now(), *next));
        m_timer->updateTimeout(std::chrono::duration_cast<Time::steady_dur>(std::chrono::duration<double>(IN)));
    }

    void CFramePacer::onTimer() {
        const auto              NOW = Clock::now() + std::chrono::microseconds(200); // timerfd slack
        std::vector<PHLMONITOR> due;
        for (auto& s : m_mons) {
            if (!s.wake || s.wakeAt > NOW)
                continue;
            s.wake = false;
            s.st.wakes++;
            if (const auto MON = s.mon.lock(); MON && MON->m_enabled)
                due.push_back(MON);
        }
        // damage outside the loop: the callback may (via a sweep) end effects, never touch m_mons
        for (const auto& MON : due) {
            if (frameLog())
                LOG(Log::DEBUG, "[hypr-drip] pace {} wake t={:.6f}", MON->m_name, secs(m_epoch, Clock::now()));
            m_damage(MON);
        }
        rearm();
    }

DRIP_NS_END

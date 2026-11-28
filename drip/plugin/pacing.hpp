// Frame pacing for every running effect (drop-ins and close effects), per monitor.
//
// Effects are time-based; the pacer decides WHEN a frame steps them (adds their damage, advances the time they
// are drawn at) and how the next frame is asked for. Never faster than the monitor's refresh:
//
//  * VSYNC (normal outputs: their page flips complete at vblank): render.pre steps the effects; while an
//    unfinished effect is drawn we set m_pendingFrame, so Hyprland schedules exactly one more frame when this
//    one ends and the output delivers it at the next vblank: one step per refresh, locked to the vblank.
//  * TIMER (unpaced outputs - DisplayLink/evdi, whose flips "complete" as soon as DisplayLinkManager grabs the
//    frame, so asking for the next frame from every frame runs at 270-550 fps - and caps below the refresh,
//    plugin:drip:max_fps, e.g. 30 at `chill`): steps sit on a fixed grid (no drift), our event-loop timer adds
//    the damage when the next one is due, and frames that come early for other reasons add no effect damage.
//    An output is unpaced if its DRM device is evdi (sysfs, like hypr-pacer's frame cap), or if the frames we
//    asked for keep arriving in under 3/4 of a refresh (three in a row). The timing verdict is re-checked every
//    32 steps (one probe frame), so a load spike can never leave a normal output on the timer for good.
//
// Effects are drawn at frameTime() - the time of the last step on that monitor - so a frame that only
// repaints part of an effect between two steps (a cursor, a terminal under it) shows the same instant.
#pragma once

#include "globals.hpp"

#include <hyprland/src/desktop/DesktopTypes.hpp>

#include <chrono>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

class CEventLoopTimer;

DRIP_NS_BEGIN

    class CFramePacer {
      public:
        using Clock = std::chrono::steady_clock;

        // damage = add the damage of every effect visible on that monitor (called from the pacer's timer)
        explicit CFramePacer(std::function<void(const PHLMONITOR&)> damage);
        ~CFramePacer();

        // render.pre on `mon` while effects are visible on it. true = step: damage them now (they are drawn at
        // a new frameTime); false = too early, nothing to add (the pacer already arranged the next step)
        bool              beginFrame(const PHLMONITOR& mon);
        // from inside rendering: an effect that is not finished yet was drawn on `mon` - arrange the next step
        void              wantNext(const PHLMONITOR& mon);
        // the time effects on `mon` are drawn at
        Clock::time_point frameTime(const PHLMONITOR& mon) const;
        // nothing visible on `mon` any more: drop its wake-up
        void              idle(const PHLMONITOR& mon);
        void              clear();

        struct SStats {
            uint64_t frames = 0, steps = 0, early = 0, wakes = 0, probes = 0;
        };
        SStats      stats(const PHLMONITOR& mon) const;
        std::string describe(const PHLMONITOR& mon) const; // one line: mode, rates, counters (logs, doctor)

      private:
        struct SMon {
            PHLMONITORREF     mon;
            bool              resolved = false, evdi = false;
            bool              unpaced  = false; // timing verdict
            int               fast     = 0;     // consecutive too-fast frame arrivals (VSYNC mode)
            bool              hasLast  = false;
            Clock::time_point last{};           // render.pre time of the last step (= frameTime)
            bool              requested = false; // m_pendingFrame set during the last step's frame
            bool              hasDue    = false;
            Clock::time_point due{};             // TIMER mode: the next grid tick
            bool              wake = false;      // our timer should damage this monitor at `wakeAt`
            Clock::time_point wakeAt{};
            uint64_t          wantFrame  = ~0ULL; // frames counter at the last wantNext (once per frame)
            unsigned          sinceProbe = 0;
            bool              probing    = false;
            bool              timerMode  = false; // mode of the last frame (for logs)
            SStats            st;
        };

        SMon*       find(const PHLMONITOR& mon);
        const SMon* find(const PHLMONITOR& mon) const;
        SMon&       get(const PHLMONITOR& mon);
        double      refreshPeriod(const PHLMONITOR& mon) const; // seconds
        int         periodsPerStep(double refreshPeriod) const; // max_fps cap, in whole refresh periods
        bool        timerMode(const SMon& s, int n) const;
        void        step(SMon& s, Clock::time_point now);
        void        armWake(SMon& s, Clock::time_point at);
        void        rearm();
        void        onTimer();

        std::vector<SMon>                      m_mons;
        SP<CEventLoopTimer>                    m_timer;
        std::function<void(const PHLMONITOR&)> m_damage;
        Clock::time_point                      m_epoch = Clock::now();
    };

    extern CFramePacer* g_pacer;

DRIP_NS_END

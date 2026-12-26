// A hand in front of the camera turns the cube (highfive/). Header-only and Hyprland-free, like physics.hpp.
//
// The camera sees the hand 30 times a second and each picture is some 40 ms old when it arrives. The screen draws two to
// five times as often. So between pictures the cube goes on the way the hand was going, never further than one picture
// ahead, and a very short spring takes out what is left of the steps. That leaves it about 70 ms behind the hand. Looking
// further ahead saves 10 ms and doubles how far it runs past a hand that stops (test/hand_test.cpp shows both).
//
// Unit: faces from where the hand picked the cube up, in the direction of the strip.
#pragma once

#include "physics.hpp"

#include <algorithm>
#include <cmath>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::hand {

    inline constexpr double AHEAD  = 0.045; // seconds the cube may run ahead of the last picture
    inline constexpr double SPRING = 0.022; // seconds the spring takes to close most of a step
    inline constexpr double GONE   = 0.5;   // seconds without a word from the helper: the hand is gone

    class CFollow {
      public:
        // The hand was at `x` when the picture was taken, at `t` seconds.
        void sample(double t, double x) {
            const double DT = t - m_t;
            if (m_seen && DT < 0.004)
                return;
            if (m_seen)
                m_v += std::min(1.0, DT / 0.045) * ((x - m_x) / DT - m_v);
            m_seen = true;
            m_t    = t;
            m_x    = x;
        }
        // Where the cube is drawn `dt` after the last frame.
        double at(double now, double dt) {
            const double GOAL = m_seen ? m_x + m_v * std::clamp(now - m_t, 0.0, AHEAD) : 0.0;
            physics::followCritical(m_pos, m_vel, GOAL, SPRING, dt);
            return m_pos;
        }
        double velocity() const { return m_v; }
        double place() const { return m_x; }

      private:
        bool   m_seen = false;
        double m_t = 0, m_x = 0, m_v = 0; // the hand
        double m_pos = 0, m_vel = 0;      // the cube
    };

    // One side of the cube at most: past it the hand pulls on a rubber band.
    inline double reach(double x) {
        return physics::rubberBand(x, -1.0, 1.0);
    }

    // Which side it comes to rest on: -1, 0 or 1 from the one it left. High Five has judged the swipe by then, so this goes
    // by the hand's last place alone. The cube on screen can still be well behind a quick one.
    inline int decide(double place) {
        return (int)std::lround(std::clamp(place, -1.0, 1.0));
    }
}

#pragma GCC visibility pop

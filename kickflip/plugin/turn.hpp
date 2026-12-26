// The turning cube, for the one who stands on it. Kickflip posts this once per cube frame as a one-way event
// (TURN_EVENT); nothing is posted while the cube is still, and nothing comes back. Hyprland-free, like physics.hpp:
// Little Bro's module and both unit tests include it.
//
// Faces are numbered by how far they sit along the strip. A face keeps its number for as long as the cube turns, also
// when a retarget rebuilds the strip under it.
#pragma once

#include "physics.hpp"

#include <algorithm>
#include <cmath>
#include <numbers>
#include <variant>
#include <vector>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::turn {

    inline constexpr auto TURN_EVENT = "hyprbro:kickflip:turn";
    // Little Bro's module registers this name while it draws him on the cube. Without it Kickflip draws his layer
    // flat, once, like any other part of the shell.
    inline constexpr auto RIDER_EVENT = "hyprbro:bruddy:rider";
    inline constexpr auto RIDER_LAYER = "hyprbro-bruddy";

    enum eFlags : int {
        TURNING  = 1,  // false: the cube is over, this frame is drawn the ordinary way
        SETTLED  = 2,  // ... because it came to rest (not aborted)
        DRAGGING = 4,  // fingers are down
        HOLD     = 8,  // ... and hold the cube
        KEYBOARD = 16, // a workspace switch started it, not a swipe
    };

    struct STurn {
        int    flags  = 0;
        int    target = 0;                             // the face it comes to rest on (dragging: the nearest one)
        double pos = 0, visual = 0, vel = 0;           // faces, faces/s; `visual` is where the cube is drawn
        double step = std::numbers::pi / 2, ring = 0;  // angle between two faces; ring = N for a prism, 0 for a cube
        double w = 0, h = 0, focal = 0, pullback = 0;  // monitor pixels
        double stiffness = 400, damping = 34;          // the settle's spring, per unit of mass, in real time

        bool   is(int flag) const {
            return (flags & flag) == flag;
        }
        double inradius() const {
            return ring >= 3 ? (w / 2) / std::tan(std::numbers::pi / ring) : ring == 2 ? 0.0 : w / 2;
        }
        double distance() const { // eye to the axis
            return focal + pullback + inradius();
        }
        double angle(int face) const {
            return (face - visual) * step;
        }
    };

    // Where a point of a face is on the glass, in monitor pixels, and how large things look there (1 = at rest).
    struct SSpot {
        double x = 0, y = 0, scale = 1;
    };

    inline SSpot project(const STurn& t, int face, double gx, double gy) {
        const double PHI = t.angle(face), X = gx - t.w / 2, Y = gy - t.h / 2, A = t.inradius();
        const double DEPTH = std::max(1.0, t.distance() - A * std::cos(PHI) + X * std::sin(PHI));
        const double S     = t.focal / DEPTH;
        return {t.w / 2 + S * (A * std::sin(PHI) + X * std::cos(PHI)), t.h / 2 + S * Y, S};
    }

    // How far a face still is from turning edge-on, in radians. Negative: it cannot be seen.
    inline double showing(const STurn& t, int face) {
        const double A = t.inradius(), D = t.distance();
        return std::acos(std::clamp(A / std::max(D, 1.0), -1.0, 1.0)) - std::abs(t.angle(face));
    }

    // Seconds until the cube comes to rest from this frame. The spring is deterministic, so this is exact unless
    // somebody touches the cube again.
    inline double settlesIn(const STurn& t) {
        const physics::SSpring SP{1.0, t.stiffness, t.damping};
        constexpr double       DT = 0.001;
        double                 x = t.pos - t.target, v = t.vel;
        for (int i = 0; i < 4000; ++i) {
            if (physics::springSettled(x, v))
                return i * DT;
            physics::springStep(x, v, SP, DT);
        }
        return 4.0;
    }

    template <typename Value, typename Monitor>
    std::vector<Value> pack(const Monitor& monitor, const STurn& t) {
        return {Value{monitor}, Value{t.flags}, Value{t.target}, Value{t.pos}, Value{t.visual}, Value{t.vel}, Value{t.step}, Value{t.ring}, Value{t.w}, Value{t.h},
                Value{t.focal}, Value{t.pullback}, Value{t.stiffness}, Value{t.damping}};
    }

    inline constexpr size_t FIELDS = 14, INTS = 2;

    template <typename Value>
    bool unpack(const std::vector<Value>& args, STurn& t) {
        if (args.size() != FIELDS)
            return false;
        int*    ints[]    = {&t.flags, &t.target};
        double* doubles[] = {&t.pos, &t.visual, &t.vel, &t.step, &t.ring, &t.w, &t.h, &t.focal, &t.pullback, &t.stiffness, &t.damping};
        for (size_t i = 1; i < args.size(); ++i) {
            if (i <= INTS) {
                const auto* V = std::get_if<int>(&args[i]);
                if (!V)
                    return false;
                *ints[i - 1] = *V;
            } else {
                const auto* V = std::get_if<double>(&args[i]);
                if (!V || !std::isfinite(*V))
                    return false;
                *doubles[i - 1 - INTS] = *V;
            }
        }
        return t.w >= 2 && t.h >= 2 && t.focal > 0;
    }
}

#pragma GCC visibility pop

// kickflip physics: spring, velocity tracking, flick targets. Header-only and Hyprland-free so
// test/physics_test.cpp can exercise it without a compositor.
//
// Units: "faces". The cube angle is pos * 90 degrees; velocity is faces per second.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <string_view>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::physics {

    struct SSpring {
        double mass = 1.0, stiffness = 320.0, damping = 17.0;
    };

    // Advance a damped harmonic oscillator. x = displacement from the rest point (pos - target), v = dx/dt.
    // Same closed-form solution as hyprutils 0.14.4 Animation::advanceSpring (BSD-3-Clause, Hypr
    // Development), which Hyprland 0.57 uses for `hl.curve(..., { type = "spring" })`. hyprutils integrates
    // a normalized progress (displacement -1 -> 0); the system is linear, so integrating the displacement
    // in face units directly is the same motion. Double precision here: multi-face spins.
    inline void springStep(double& x, double& v, const SSpring& s, double dt) {
        if (!(dt > 0.0))
            return;
        const double M     = std::max(s.mass, 0.0001);
        const double K     = std::max(s.stiffness, 0.0001);
        const double C     = std::max(s.damping, 0.0);
        const double W0    = std::sqrt(K / M);
        const double GAMMA = C / (2.0 * M);

        if (GAMMA < W0) {
            const double WD  = std::sqrt(W0 * W0 - GAMMA * GAMMA);
            const double EXP = std::exp(-GAMMA * dt);
            const double SIN = std::sin(WD * dt);
            const double COS = std::cos(WD * dt);
            const double NX  = EXP * (x * COS + ((v + GAMMA * x) / WD) * SIN);
            const double NV  = EXP * (v * COS - ((GAMMA * v + W0 * W0 * x) / WD) * SIN);
            x                = NX;
            v                = NV;
            return;
        }

        const double CRIT_EPS = std::max(W0, 1.0) * 0.0001;
        if (std::abs(GAMMA - W0) <= CRIT_EPS) {
            const double EXP = std::exp(-GAMMA * dt);
            const double B   = v + GAMMA * x;
            const double NX  = EXP * (x + B * dt);
            const double NV  = EXP * (v - GAMMA * B * dt);
            x                = NX;
            v                = NV;
            return;
        }

        const double ROOT = std::sqrt(GAMMA * GAMMA - W0 * W0);
        const double R1   = -GAMMA + ROOT;
        const double R2   = -GAMMA - ROOT;
        const double A    = (v - R2 * x) / (R1 - R2);
        const double B    = x - A;
        const double E1   = std::exp(R1 * dt);
        const double E2   = std::exp(R2 * dt);
        x                 = A * E1 + B * E2;
        v                 = A * R1 * E1 + B * R2 * E2;
    }

    // Is the spring at rest? Tolerances in face units (1/2000 of a face is ~1 px on a 1920 px wide face).
    inline bool springSettled(double x, double v) {
        return std::abs(x) < 5e-4 && std::abs(v) < 5e-3;
    }

    // Visual overshoot limiter: the spring may carry a multi-face spin well past its target (overshoot
    // scales with distance); the eye wants the same small bounce for 1 face and for 5. Displacement on the
    // far side of the target is compressed smoothly (tanh: slope 1 at the target, so velocity is continuous).
    // travelSign = direction the cube was traveling towards the target (+1/-1).
    inline double limitOvershoot(double x, double travelSign, double limit) {
        const double PAST = x * travelSign; // > 0: past the target
        if (PAST <= 0.0 || limit <= 0.0)
            return x;
        return travelSign * limit * std::tanh(PAST / limit);
    }

    // Rubber band beyond the strip ends: displacement past [lo, hi] is compressed (iOS-like, ~1/3 rate,
    // asymptote at 0.35 face).
    inline double rubberBand(double pos, double lo, double hi) {
        constexpr double LIMIT = 0.35;
        if (pos < lo) {
            const double D = lo - pos;
            return lo - LIMIT * (1.0 - std::exp(-D / (LIMIT * 3.0)));
        }
        if (pos > hi) {
            const double D = pos - hi;
            return hi + LIMIT * (1.0 - std::exp(-D / (LIMIT * 3.0)));
        }
        return pos;
    }

    // What the release looked like (logged per swipe: `hyprctl kickflip`).
    struct SRelease {
        double vel     = 0;     // faces/s the flick decision uses (robust estimate)
        double rawVel  = 0;     // round-1 estimator (weighted LSQ over the last 80 ms, tail included), for comparison
        double refVel  = 0;     // median segment speed before the lift-off tail (signed)
        int    used    = 0;     // samples in the fit
        int    trimmed = 0;     // lift-off tail / spike samples dropped
        double span    = 0;     // seconds the fit covers
        bool   held    = false; // the fingers rested before lifting: no flick
    };

    // Velocity of the fingers, from libinput event timestamps (ms resolution, ~7-10 ms apart on laptop pads).
    class CVelocityTracker {
      public:
        void reset() {
            m_count = 0;
            m_head  = 0;
        }

        void add(double tSeconds, double pos) {
            m_samples[m_head] = {tSeconds, pos};
            m_head            = (m_head + 1) % N;
            m_count           = std::min(m_count + 1, N);
        }

        // round 1 (kept for comparison in the log): weighted least squares over the last 80 ms; 0 after a
        // 60 ms rest before lift-off
        double estimate(double tNow) const {
            constexpr double WINDOW = 0.080, HOLD = 0.060;
            if (m_count < 2)
                return 0.0;
            if (tNow - at(0).t > HOLD)
                return 0.0;
            return fit(0, m_count, WINDOW, 0.6, nullptr, nullptr);
        }

        // Round 2: the velocity the fingers had while they were still moving deliberately.
        //   * rest before lift-off (no sample for 60 ms, or < 0.01 face of travel in the last 50 ms): 0
        //   * the lift-off tail is dropped: the newest samples (<= 3 within 25 ms) while they are a spike
        //     (> 2.5x the median speed: a finger leaving the pad moves the centroid) or decelerating / reversing
        //     (< 0.5x the median speed or against it)
        //   * least squares over the 70 ms before the first kept sample, mild recency weighting
        SRelease release(double tEnd) const {
            constexpr double HOLD = 0.060, REST_SPAN = 0.050, REST_TRAVEL = 0.010, TAIL_SPAN = 0.025, WINDOW = 0.070, REF_SPAN = 0.120;
            constexpr int    TAIL_MAX = 3;
            SRelease         r;
            r.rawVel = estimate(tEnd);
            if (m_count < 2)
                return r;
            const auto& NEWEST = at(0);
            if (tEnd - NEWEST.t > HOLD) {
                r.held = true;
                return r;
            }
            // travel over the last REST_SPAN: a finger resting (with sensor jitter) before lifting
            {
                double oldest = NEWEST.pos;
                for (size_t i = 1; i < m_count && NEWEST.t - at(i).t <= REST_SPAN; ++i)
                    oldest = at(i).pos;
                size_t n = 0;
                for (size_t i = 0; i < m_count && NEWEST.t - at(i).t <= REST_SPAN; ++i)
                    ++n;
                if (n >= 3 && std::abs(NEWEST.pos - oldest) < REST_TRAVEL) {
                    r.held = true;
                    return r;
                }
            }
            // segment velocities, newest first
            std::array<double, N> segV{};
            std::array<double, N> segAge{};
            size_t                nSeg = 0;
            for (size_t i = 0; i + 1 < m_count; ++i) {
                const auto& A  = at(i);
                const auto& B  = at(i + 1);
                const double DT = A.t - B.t;
                if (NEWEST.t - B.t > REF_SPAN)
                    break;
                segV[nSeg]   = DT > 1e-4 ? (A.pos - B.pos) / DT : 0.0;
                segAge[nSeg] = NEWEST.t - A.t;
                ++nSeg;
            }
            // reference: median speed of the segments before the tail zone (all of them if the swipe was short)
            std::array<double, N> ref{};
            size_t                nRef = 0;
            for (size_t i = 0; i < nSeg; ++i)
                if (segAge[i] >= TAIL_SPAN * 0.6)
                    ref[nRef++] = segV[i];
            if (nRef < 2)
                for (size_t i = 0; i < nSeg; ++i)
                    ref[nRef++] = segV[i];
            if (nRef == 0)
                return r;
            std::sort(ref.begin(), ref.begin() + (long)nRef);
            const double MED = nRef % 2 ? ref[nRef / 2] : 0.5 * (ref[nRef / 2 - 1] + ref[nRef / 2]);
            r.refVel          = MED;
            // trim the lift-off tail
            size_t first = 0; // index of the newest kept sample
            while ((int)first < TAIL_MAX && first < nSeg && segAge[first] <= TAIL_SPAN && m_count - first > 3) {
                const double V      = segV[first];
                const bool   SPIKE  = std::abs(V) > 2.5 * std::abs(MED) + 0.5;
                const bool   AGAINST = MED != 0.0 && V * MED < 0.0;
                const bool   SLOW   = std::abs(V) < 0.5 * std::abs(MED);
                if (!(SPIKE || AGAINST || SLOW))
                    break;
                ++first;
                ++r.trimmed;
            }
            const double SPAN0 = at(first).t;
            int          used  = 0;
            r.vel              = fit(first, m_count, WINDOW, 0.4, &used, nullptr);
            r.used             = used;
            for (size_t i = first; i < m_count; ++i)
                if (SPAN0 - at(i).t <= WINDOW)
                    r.span = SPAN0 - at(i).t;
            return r;
        }

      private:
        struct SSample {
            double t = 0, pos = 0;
        };
        static constexpr size_t N = 48;
        std::array<SSample, N>  m_samples{};
        size_t                  m_count = 0, m_head = 0;

        const SSample&          at(size_t age) const { // 0 = newest
            return m_samples[(m_head + N - 1 - age) % N];
        }

        // weighted linear regression pos = a + b t over samples [from, to) newer than `window` before sample
        // `from`; newer samples weigh more (1 - fall * age / window)
        double fit(size_t from, size_t to, double window, double fall, int* usedOut, double*) const {
            if (to - from < 2)
                return 0.0;
            const auto& NEWEST = at(from);
            double      sw = 0, st = 0, sp = 0, stt = 0, stp = 0;
            int         used = 0;
            for (size_t i = from; i < to; ++i) {
                const auto&  S   = at(i);
                const double AGE = NEWEST.t - S.t;
                if (AGE > window)
                    break;
                const double W = 1.0 - fall * (AGE / window);
                const double T = S.t - NEWEST.t;
                sw += W;
                st += W * T;
                sp += W * S.pos;
                stt += W * T * T;
                stp += W * T * S.pos;
                ++used;
            }
            if (usedOut)
                *usedOut = used;
            if (used < 2)
                return 0.0;
            const double DEN = sw * stt - st * st;
            if (std::abs(DEN) < 1e-12)
                return 0.0;
            const double B = (sw * stp - st * sp) / DEN;
            return std::isfinite(B) ? B : 0.0;
        }
    };

    // Flick tunables. minVel 0 = round 1's behavior (projection only).
    struct SFlickParams {
        double minVel     = 1.5;  // faces/s: below this the release position alone decides; the k-th extra face needs k x
        double projection = 0.12; // s: how far the motion is projected forward
        int    maxFlick   = 3;    // never more faces than this beyond the release position
    };

    // the presets (flick_preset): A/B-able live with one eval
    inline bool flickPreset(const std::string_view name, SFlickParams& p) {
        if (name == "current") // original flick threshold
            p.minVel = 0.0, p.projection = 0.16;
        else if (name == "calmer") // round 2 default
            p.minVel = 1.5, p.projection = 0.12;
        else if (name == "calmest")
            p.minVel = 2.5, p.projection = 0.09;
        else
            return false;
        return true;
    }

    struct SFlickDecision {
        int         target    = 0;
        int         base      = 0;   // where the release position alone goes (nearest face)
        double      projected = 0;   // pos + vel * projection
        int         allowed   = 0;   // faces the speed allows beyond base
        const char* why       = "";
    };

    // Where should a released cube settle?
    //   * |vel| < minVel: the nearest face (a slow drag released at 45 % reverts, at 55 % commits)
    //   * otherwise the motion is projected `projection` seconds ahead and rounded to a face, but the k-th face
    //     beyond the nearest one needs k x minVel: crossing a boundary takes clear intent, multi-face flicks
    //     proportionally more
    //   * never more than maxFlick beyond the release position; [lo, hi] unless wrapping (lo > hi)
    inline SFlickDecision flickDecide(double pos, double vel, const SFlickParams& p, int lo, int hi) {
        SFlickDecision d;
        d.base      = (int)std::lround(pos);
        d.projected = pos + vel * std::max(p.projection, 0.0);
        const int MAXF = std::max(p.maxFlick, 0);
        if (p.minVel <= 0.0) { // round 1
            d.target  = std::clamp((int)std::lround(d.projected), d.base - MAXF, d.base + MAXF);
            d.allowed = MAXF;
            d.why     = "projection (round 1)";
        } else if (std::abs(vel) < p.minVel) {
            d.target = d.base;
            d.why    = "position (slower than flick_velocity)";
        } else {
            const int DIR   = vel > 0 ? 1 : -1;
            const int WANT  = std::max(0, DIR * ((int)std::lround(d.projected) - d.base));
            d.allowed       = std::min((int)std::floor(std::abs(vel) / p.minVel), MAXF);
            const int STEPS = std::min(WANT, d.allowed);
            d.target        = d.base + DIR * STEPS;
            d.why           = STEPS == 0 ? "position (projection stays)" : (STEPS < WANT ? "flick (speed-limited)" : "flick");
        }
        if (lo <= hi)
            d.target = std::clamp(d.target, lo, hi);
        return d;
    }

    // Fast releases move one face from the workspace that was active at grab.
    // Slow releases settle where the fingers left the cube, even after dragging across several faces.
    inline SFlickDecision singleFlickDecide(double pos, double vel, int from, int lo, int hi) {
        constexpr double MIN_VELOCITY = 1.5; // faces/s, the existing calmer speed gate
        SFlickDecision d;
        d.base = d.target = (int)std::lround(pos);
        d.projected = pos;
        d.why = "position (slow release)";
        if (std::abs(vel) >= MIN_VELOCITY) {
            d.target = from + (vel > 0 ? 1 : -1);
            d.allowed = 1;
            d.why = "one-face flick";
        }
        if (lo <= hi)
            d.target = std::clamp(d.target, lo, hi);
        return d;
    }

    // round-1 API (tests): projection 0.16 s * flick, no speed gate
    inline int flickTarget(double pos, double vel, double flick, int maxFlick, int lo, int hi) {
        const SFlickParams P{.minVel = 0.0, .projection = 0.16 * std::max(flick, 0.0), .maxFlick = maxFlick};
        return flickDecide(pos, vel, P, lo, hi).target;
    }

    // The cube's own settle (round 3). Round 2 borrowed the windows' pop spring (mass 1, stiffness 320, damping 17:
    // damping ratio 0.48, ~18 % overshoot), which rings for a whole-screen turn ("a little too springy to play twice
    // in a row"). tight: the same snappy onset (natural frequency 20 vs 17.9 rad/s), damping ratio 0.85 (one small,
    // quick overshoot at most); soft: slower, critically damped. carryMax softly limits the release velocity the
    // spring starts with (a hard flick must not ring); 0 = none.
    struct SSettleParams {
        SSpring spring;
        double  carryMax = 0.0;
    };
    inline bool settlePreset(std::string_view name, SSettleParams& p) {
        if (name == "tight")
            p.spring = {1.0, 400.0, 34.0}, p.carryMax = 6.0;
        else if (name == "soft")
            p.spring = {1.0, 170.0, 26.1}, p.carryMax = 4.0;
        else
            return false;
        return true;
    }
    inline double dampingRatio(const SSpring& s) {
        return s.damping / (2.0 * std::sqrt(std::max(s.stiffness, 1e-6) * std::max(s.mass, 1e-6)));
    }
    // soft clamp: unchanged for small values, never beyond vmax
    inline double softClamp(double v, double vmax) {
        return vmax > 0.0 ? vmax * std::tanh(v / vmax) : v;
    }
    // a flip chained onto one still settling: critically damped (no second bounce stacked on the first)
    inline SSpring chained(SSpring s) {
        s.damping = std::max(s.damping, 2.0 * std::sqrt(std::max(s.stiffness, 1e-6) * std::max(s.mass, 1e-6)));
        return s;
    }
    // simulate a settle from displacement x0 (faces, target at 0) and velocity v0 (faces/s): overshoot (faces past the
    // target, >= 0) and settle time (s) to springSettled; dt = 1/240 s
    struct SSettleSim {
        double overshoot = 0, seconds = 0;
    };
    inline SSettleSim simulateSettle(double x0, double v0, const SSpring& s) {
        SSettleSim r;
        double     x = x0, v = v0;
        const double SIGN = x0 != 0.0 ? (x0 > 0 ? 1.0 : -1.0) : (v0 > 0 ? -1.0 : 1.0); // the side we come from
        for (int i = 0; i < 240 * 5; ++i) {
            springStep(x, v, s, 1.0 / 240.0);
            r.overshoot = std::max(r.overshoot, -x * SIGN);
            if (std::abs(x) < 5e-4 && std::abs(v) < 5e-3) {
                r.seconds = (i + 1) / 240.0;
                return r;
            }
        }
        r.seconds = 5.0;
        return r;
    }

    // Smooth follower for the zoom/"presence" envelope: critically damped, time constant tau seconds.
    inline void followCritical(double& x, double& v, double target, double tau, double dt) {
        if (!(dt > 0.0) || tau <= 0.0) {
            x = target;
            v = 0;
            return;
        }
        const double W = 1.0 / tau;
        double       d = x - target;
        const double E = std::exp(-W * dt);
        const double B = v + W * d;
        const double ND = E * (d + B * dt);
        const double NV = E * (v - W * B * dt);
        x               = target + ND;
        v               = NV;
    }
}

#pragma GCC visibility pop

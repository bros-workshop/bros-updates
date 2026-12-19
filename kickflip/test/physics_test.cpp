// Unit tests for plugin/physics.hpp (no Hyprland needed). Built with ASan+UBSan by `make test`.
#include "physics.hpp"

#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>

using namespace kickflip::physics;

static int g_fail = 0;
#define CHECK(cond, ...)                                                                                                                                                       \
    do {                                                                                                                                                                       \
        if (!(cond)) {                                                                                                                                                         \
            std::printf("FAIL %s:%d: %s — ", __FILE__, __LINE__, #cond);                                                                                                       \
            std::printf(__VA_ARGS__);                                                                                                                                          \
            std::printf("\n");                                                                                                                                                 \
            ++g_fail;                                                                                                                                                          \
        }                                                                                                                                                                      \
    } while (0)

// Reference: the exact formula hyprutils 0.14.4 uses (float, normalized progress 0 -> 1). Our double
// version in face units must trace the same curve: pos(t) = from + (to - from) * progress(t).
static void refAdvance(float& value, float& velocity, float m, float k, float c, float dt) {
    const float DISPLACEMENT = value - 1.F;
    const float OMEGA0       = std::sqrt(k / m);
    const float GAMMA        = c / (2.F * m);
    if (GAMMA < OMEGA0) {
        const float OMEGAD = std::sqrt(OMEGA0 * OMEGA0 - GAMMA * GAMMA);
        const float EXP = std::exp(-GAMMA * dt), SIN = std::sin(OMEGAD * dt), COS = std::cos(OMEGAD * dt);
        const float ND = EXP * (DISPLACEMENT * COS + ((velocity + GAMMA * DISPLACEMENT) / OMEGAD) * SIN);
        const float NV = EXP * (velocity * COS - ((GAMMA * velocity + OMEGA0 * OMEGA0 * DISPLACEMENT) / OMEGAD) * SIN);
        value          = 1.F + ND;
        velocity       = NV;
        return;
    }
    // (only the underdamped branch is used by the springs tested here)
}

static void testSpringMatchesHyprutils() {
    const SSpring POP{1.0, 320.0, 17.0};
    for (double faces : {1.0, 3.0, -2.0}) {
        double x = -faces, v = 0.0; // start `faces` before the target
        float  ref = 0.F, rv = 0.F; // hyprutils progress
        for (int i = 0; i < 120; ++i) {
            springStep(x, v, POP, 1.0 / 60.0);
            refAdvance(ref, rv, 1.F, 320.F, 17.F, 1.F / 60.F);
            const double POS_REF = -faces + faces * ref; // displacement from target via progress
            CHECK(std::abs(x - POS_REF) < 2e-4 * std::abs(faces), "faces %.1f step %d: ours %.6f hyprutils %.6f", faces, i, x, POS_REF);
        }
    }
}

static void testSpringOvershootAndSettle() {
    const SSpring POP{1.0, 320.0, 17.0};
    double        x = -1.0, v = 0.0, minx = 0.0, t = 0.0, settledAt = -1.0, arrival = -1.0;
    for (int i = 0; i < 400; ++i) {
        springStep(x, v, POP, 1.0 / 240.0);
        t += 1.0 / 240.0;
        if (arrival < 0 && x >= 0)
            arrival = t;
        minx = std::max(minx, x); // overshoot past the target is x > 0
        if (settledAt < 0 && springSettled(x, v))
            settledAt = t;
    }
    std::printf("  pop: arrives %.0f ms, overshoot %.1f %%, settled (5e-4) %.0f ms\n", arrival * 1000, minx * 100, settledAt * 1000);
    CHECK(arrival > 0.10 && arrival < 0.16, "pop arrival %.3f s", arrival);
    CHECK(minx > 0.15 && minx < 0.21, "pop overshoot %.3f", minx);
    CHECK(settledAt > 0 && settledAt < 1.0, "pop settles %.3f s", settledAt);

    // a spin of N faces takes the same time (linear system), only faster
    double x3 = -3.0, v3 = 0.0, arr3 = -1.0;
    t         = 0;
    for (int i = 0; i < 400 && arr3 < 0; ++i) {
        springStep(x3, v3, POP, 1.0 / 240.0);
        t += 1.0 / 240.0;
        if (x3 >= 0)
            arr3 = t;
    }
    CHECK(std::abs(arr3 - arrival) < 0.01, "3-face arrival %.3f vs 1-face %.3f", arr3, arrival);

    // overdamped and critically damped branches stay finite and converge
    for (SSpring s : {SSpring{1, 500, 60}, SSpring{1, 400, 40}}) {
        double xx = -2, vv = 5;
        for (int i = 0; i < 600; ++i)
            springStep(xx, vv, s, 1.0 / 120.0);
        CHECK(std::isfinite(xx) && std::abs(xx) < 1e-3, "branch k=%.0f c=%.0f ends at %.6f", s.stiffness, s.damping, xx);
    }
    // dt <= 0 is a no-op
    double a = 0.3, b = 1.0;
    springStep(a, b, POP, 0.0);
    springStep(a, b, POP, -1.0);
    CHECK(a == 0.3 && b == 1.0, "dt<=0 changed state");
}

static void testOvershootLimiter() {
    CHECK(limitOvershoot(-0.4, 1.0, 0.1) == -0.4, "approach side untouched");
    const double L = limitOvershoot(0.5, 1.0, 0.1);
    CHECK(L > 0.09 && L <= 0.1, "big overshoot compressed to %.4f", L);
    const double S = limitOvershoot(0.01, 1.0, 0.1);
    CHECK(std::abs(S - 0.01) < 0.0005, "small overshoot almost linear %.5f", S);
    CHECK(limitOvershoot(-0.5, -1.0, 0.1) < -0.09, "mirrored for negative travel");
}

static void testRubberBand() {
    CHECK(rubberBand(1.5, 0, 3) == 1.5, "inside untouched");
    CHECK(rubberBand(-0.1, 0, 3) > -0.1 && rubberBand(-0.1, 0, 3) < 0, "resists below");
    CHECK(rubberBand(-100, 0, 3) > -0.36, "bounded below");
    CHECK(rubberBand(3.2, 0, 3) < 3.2 && rubberBand(3.2, 0, 3) > 3.0, "resists above");
}

static void testVelocityTracker() {
    CVelocityTracker tr;
    // 3 faces/s, 125 Hz samples
    for (int i = 0; i <= 20; ++i)
        tr.add(10.0 + i * 0.008, 0.2 + 3.0 * i * 0.008);
    const double V = tr.estimate(10.0 + 20 * 0.008);
    CHECK(std::abs(V - 3.0) < 0.05, "steady 3 faces/s estimated %.3f", V);
    // fingers stopped 100 ms before lift-off -> 0
    CHECK(tr.estimate(10.0 + 20 * 0.008 + 0.1) == 0.0, "held -> 0");
    // reversal: the newest motion wins
    CVelocityTracker r;
    double           p = 0, t = 0;
    for (int i = 0; i < 15; ++i) {
        p += 0.03;
        t += 0.008;
        r.add(t, p);
    }
    for (int i = 0; i < 12; ++i) {
        p -= 0.03;
        t += 0.008;
        r.add(t, p);
    }
    CHECK(r.estimate(t) < -2.0, "reversal gives negative velocity %.3f", r.estimate(t));
    CVelocityTracker e;
    CHECK(e.estimate(1.0) == 0.0, "empty tracker");
}

static void testFlick() {
    // slow drag: cancel ratio 0.5
    CHECK(flickTarget(0.45, 0.0, 1.0, 3, 0, 5) == 0, "45%% slow reverts");
    CHECK(flickTarget(0.55, 0.0, 1.0, 3, 0, 5) == 1, "55%% slow commits");
    // a quick 20 % flick commits
    CHECK(flickTarget(0.2, 5.0, 1.0, 3, 0, 5) == 1, "short fast flick");
    // a hard flick carries more than one face, but at most maxFlick beyond the release face
    CHECK(flickTarget(0.3, 15.0, 1.0, 3, 0, 9) == 3, "hard flick -> 3 (got %d)", flickTarget(0.3, 15.0, 1.0, 3, 0, 9));
    CHECK(flickTarget(0.3, 60.0, 1.0, 3, 0, 9) == 3, "capped at maxFlick");
    CHECK(flickTarget(0.3, 15.0, 1.0, 3, 0, 1) == 1, "clamped to the strip");
    CHECK(flickTarget(1.6, -12.0, 1.0, 3, 0, 5) == 0, "backwards flick");
    CHECK(flickTarget(0.3, 15.0, 0.0, 3, 0, 9) == 0, "flick 0 = nearest face only");
}

static void testOneFaceFlick() {
    CHECK(singleFlickDecide(0.45, 0.6, 0, 0, 5).target == 0, "slow 45%% reverts");
    CHECK(singleFlickDecide(0.55, 0.6, 0, 0, 5).target == 1, "slow 55%% commits");
    CHECK(singleFlickDecide(2.55, 0.6, 0, 0, 5).target == 3, "slow multi-face drag tracks the fingers");
    CHECK(singleFlickDecide(0.32, 3.0, 0, 0, 5).target == 1, "normal short flick");
    CHECK(singleFlickDecide(1.28, 40.0, 0, 0, 5).target == 1, "hard flick from the starting face");
    CHECK(singleFlickDecide(2.70, -40.0, 4, 0, 5).target == 3, "hard backward flick");
    CHECK(singleFlickDecide(-0.2, -40.0, 0, 0, 5).target == 0, "one-face strip edge clamps");
    CHECK(singleFlickDecide(5.2, 40.0, 5, 1, 0).target == 6, "one-face ring crosses the seam");
}

// ---- round 2: "the flick is slightly too eager"

static SFlickParams preset(const char* n) {
    SFlickParams p;
    flickPreset(n, p);
    return p;
}

static void testFlickPresets() {
    const auto CUR = preset("current"), CALMER = preset("calmer"), CALMEST = preset("calmest");
    // "current" is exactly round 1
    for (double pos = -0.4; pos <= 2.4; pos += 0.05)
        for (double v = -15.0; v <= 15.0; v += 0.25)
            CHECK(flickDecide(pos, v, CUR, 0, 5).target == flickTarget(pos, v, 1.0, 3, 0, 5), "current == round 1 at pos %.2f v %.2f", pos, v);
    // calmer never goes further than round 1, calmest never further than calmer (same direction, fewer faces)
    int calmerFewer = 0, calmestFewer = 0, n = 0;
    for (double pos = 0.0; pos < 1.0; pos += 0.02)
        for (double v = -12.0; v <= 12.0; v += 0.1) {
            const int B  = (int)std::lround(pos);
            const int T0 = flickDecide(pos, v, CUR, -9, 9).target, T1 = flickDecide(pos, v, CALMER, -9, 9).target, T2 = flickDecide(pos, v, CALMEST, -9, 9).target;
            CHECK(std::abs(T1 - B) <= std::abs(T0 - B) && (T1 - B) * (T0 - B) >= 0, "calmer more eager than round 1 at pos %.2f v %.2f (%d vs %d)", pos, v, T1, T0);
            CHECK(std::abs(T2 - B) <= std::abs(T1 - B) && (T2 - B) * (T1 - B) >= 0, "calmest more eager than calmer at pos %.2f v %.2f (%d vs %d)", pos, v, T2, T1);
            calmerFewer += T1 != T0;
            calmestFewer += T2 != T1;
            ++n;
        }
    CHECK(calmerFewer > n / 50 && calmestFewer > n / 50, "the presets differ (%d / %d of %d)", calmerFewer, calmestFewer, n);
    // slow drags: the release position decides, exactly like before
    CHECK(flickDecide(0.45, 0.3, CALMER, 0, 5).target == 0, "45%% slow reverts");
    CHECK(flickDecide(0.55, 0.3, CALMER, 0, 5).target == 1, "55%% slow commits");
    // A 30 % drag still moving at 1.25 faces/s carried over in round 1, not any more
    CHECK(flickDecide(0.30, 1.25, CUR, 0, 5).target == 1 && flickDecide(0.30, 1.25, CALMER, 0, 5).target == 0, "30%% @1.25 f/s: round 1 flicks, calmer stays");
    // a clear flick still goes
    CHECK(flickDecide(0.25, 3.0, CALMER, 0, 5).target == 1, "25%% @3 f/s flicks");
    CHECK(flickDecide(0.05, 4.5, CALMER, 0, 5).target == 1, "quick short flick @4.5 f/s");
    // multi-face flicks need proportionally more: from 0.8, round 1 took 2 faces at 5 f/s, calmer needs more
    CHECK(flickDecide(0.8, 5.0, CUR, 0, 9).target == 2 && flickDecide(0.8, 5.0, CALMER, 0, 9).target == 1, "0.8 @5: round 1 two faces, calmer one");
    CHECK(flickDecide(0.8, 7.0, CALMER, 0, 9).target == 2, "0.8 @7 f/s: two faces");
    CHECK(flickDecide(0.5, 30.0, CALMER, 0, 9).target == 4, "a hard flick still caps at max_flick beyond the nearest face (%d)", flickDecide(0.5, 30.0, CALMER, 0, 9).target);
    // backwards flicks, and a flick back against the drag
    CHECK(flickDecide(0.7, -2.0, CALMER, 0, 5).target == 0, "flick back from 70%%");
    CHECK(flickDecide(1.6, -12.0, CALMER, 0, 5).target == 0, "hard backwards flick");
    // wrap: no ends (lo > hi)
    CHECK(flickDecide(2.7, 0.2, CALMER, 1, 0).target == 3, "ring: past the last face");
    CHECK(flickDecide(-0.6, -0.2, CALMER, 1, 0).target == -1, "ring: before the first face");
    CHECK(flickDecide(2.7, 0.2, CALMER, 0, 2).target == 2, "strip: clamped");
}

static void testRelease() {
    // steady 3 faces/s at 125 Hz, then lifted
    {
        CVelocityTracker tr;
        for (int i = 0; i <= 20; ++i)
            tr.add(10.0 + i * 0.008, 3.0 * i * 0.008);
        const auto R = tr.release(10.0 + 20 * 0.008 + 0.004);
        CHECK(std::abs(R.vel - 3.0) < 0.05 && R.trimmed == 0 && !R.held, "steady: %.3f (trimmed %d)", R.vel, R.trimmed);
    }
    // the fingers decelerate over the last 2 samples (lift-off): the tail is dropped, round 1 under-read it
    {
        CVelocityTracker tr;
        double           p = 0, t = 10.0;
        for (int i = 0; i <= 15; ++i, t += 0.008, p += 3.0 * 0.008)
            tr.add(t, p);
        tr.add(t, p += 0.6 * 0.008);
        t += 0.008;
        tr.add(t, p += 0.3 * 0.008);
        const auto R = tr.release(t + 0.002);
        CHECK(R.trimmed >= 1 && R.vel > 2.6 && R.vel < 3.2, "decelerating tail trimmed: v %.3f raw %.3f trimmed %d", R.vel, R.rawVel, R.trimmed);
    }
    // a finger leaving the pad jolts the centroid: one huge last delta is not a flick
    {
        CVelocityTracker tr;
        double           p = 0, t = 10.0;
        for (int i = 0; i <= 15; ++i, t += 0.008, p += 1.0 * 0.008)
            tr.add(t, p);
        tr.add(t, p += 0.12); // 15 faces/s for one sample
        const auto R = tr.release(t + 0.002);
        CHECK(R.trimmed == 1 && std::abs(R.vel - 1.0) < 0.15, "lift-off spike ignored: v %.3f raw %.3f", R.vel, R.rawVel);
        CHECK(R.rawVel > 1.5, "round 1 was fooled by it: raw %.3f", R.rawVel);
    }
    // the fingers rested (no events) before lifting: no flick
    {
        CVelocityTracker tr;
        for (int i = 0; i <= 10; ++i)
            tr.add(10.0 + i * 0.008, 4.0 * i * 0.008);
        CHECK(tr.release(10.0 + 10 * 0.008 + 0.08).held, "rest 80 ms -> held");
    }
    // resting with sensor jitter (tiny back-and-forth) before lifting: held
    {
        CVelocityTracker tr;
        double           t = 10.0, p = 0;
        for (int i = 0; i <= 10; ++i, t += 0.008, p += 0.03)
            tr.add(t, p);
        for (int i = 0; i < 8; ++i, t += 0.008)
            tr.add(t, p + ((i % 2) ? 0.002 : -0.002));
        const auto R = tr.release(t);
        CHECK(R.held && R.vel == 0.0, "jittery rest -> held (v %.3f)", R.vel);
    }
    // a short, quick flick (6 samples) is measured
    {
        CVelocityTracker tr;
        for (int i = 0; i <= 6; ++i)
            tr.add(10.0 + i * 0.007, 5.0 * i * 0.007);
        const auto R = tr.release(10.0 + 6 * 0.007 + 0.003);
        CHECK(std::abs(R.vel - 5.0) < 0.3, "short flick: %.3f", R.vel);
    }
    CVelocityTracker e;
    CHECK(e.release(1.0).vel == 0.0, "empty tracker");
}

// ---- round 3: the cube's own settle
static void testSettle() {
    SSettleParams TIGHT, SOFT;
    settlePreset("tight", TIGHT);
    settlePreset("soft", SOFT);
    const SSpring POP{1.0, 320.0, 17.0}; // the windows' spring the cube used to borrow
    CHECK(dampingRatio(POP) < 0.5 && dampingRatio(TIGHT.spring) > 0.8 && dampingRatio(SOFT.spring) >= 0.99, "damping ratios %.2f %.2f %.2f", dampingRatio(POP),
          dampingRatio(TIGHT.spring), dampingRatio(SOFT.spring));
    // the synthetic release table: a release 0.3 face before the target face, moving towards it at v faces/s
    std::printf("  settle table (release 0.3 face before the target; overshoot deg / settle ms; tight/soft carry-in soft-clamped):\n");
    std::printf("    %-12s %16s %16s %16s %18s\n", "release v", "pop (round 2)", "tight", "soft", "tight chained");
    for (double v : {0.0, 1.0, 2.0, 4.0, 7.0, 12.0}) {
        const auto P  = simulateSettle(0.3, -v, POP);
        const auto T  = simulateSettle(0.3, -softClamp(v, TIGHT.carryMax), TIGHT.spring);
        const auto S  = simulateSettle(0.3, -softClamp(v, SOFT.carryMax), SOFT.spring);
        const auto TC = simulateSettle(0.3, -softClamp(v, TIGHT.carryMax), chained(TIGHT.spring));
        std::printf("    %5.1f f/s    %6.1f / %4.0f    %6.1f / %4.0f    %6.1f / %4.0f    %6.1f / %4.0f\n", v, P.overshoot * 90, P.seconds * 1000, T.overshoot * 90, T.seconds * 1000,
                    S.overshoot * 90, S.seconds * 1000, TC.overshoot * 90, TC.seconds * 1000);
        // tight: at most one small overshoot, always well under the old pop, settles faster than pop's wiggle
        CHECK(T.overshoot * 90 <= std::max(3.0, P.overshoot * 90 * 0.35), "tight overshoot %.1f deg at %.0f f/s (pop %.1f)", T.overshoot * 90, v, P.overshoot * 90);
        CHECK(T.seconds <= P.seconds, "tight settles no slower than pop at %.0f f/s (%.0f vs %.0f ms)", v, T.seconds * 1000, P.seconds * 1000);
        CHECK(TC.overshoot * 90 <= T.overshoot * 90 + 1e-9, "chained is never bouncier");
        CHECK(S.overshoot * 90 < 2.5, "soft hardly overshoots (%.1f deg at %.0f f/s)", S.overshoot * 90, v);
    }
    // same snappy onset: tight reaches half way about as fast as pop
    auto halfTime = [](const SSpring& s) {
        double x = 1.0, v = 0.0;
        for (int i = 0; i < 2400; ++i) {
            springStep(x, v, s, 1.0 / 240.0);
            if (x <= 0.5)
                return (i + 1) / 240.0;
        }
        return 10.0;
    };
    CHECK(halfTime(TIGHT.spring) < halfTime(POP) * 1.35, "tight onset %.0f ms vs pop %.0f ms", halfTime(TIGHT.spring) * 1000, halfTime(POP) * 1000);
    std::printf("  onset (half way, from rest): pop %.0f ms, tight %.0f ms, soft %.0f ms\n", halfTime(POP) * 1000, halfTime(TIGHT.spring) * 1000, halfTime(SOFT.spring) * 1000);
    CHECK(std::abs(softClamp(0.5, 6.0) - 0.5) < 0.01 && softClamp(40.0, 6.0) < 6.0, "soft clamp");
}

static void testFollower() {
    double x = 0, v = 0;
    for (int i = 0; i < 60; ++i)
        followCritical(x, v, 1.0, 0.012, 1.0 / 60.0);
    CHECK(std::abs(x - 1.0) < 1e-3, "follower converges %.5f", x);
    double y = 0.5, w = 0;
    followCritical(y, w, 0.0, 0.0, 0.016);
    CHECK(y == 0.0 && w == 0.0, "tau 0 snaps");
}

int main() {
    testOneFaceFlick();
    testSpringMatchesHyprutils();
    testSpringOvershootAndSettle();
    testOvershootLimiter();
    testRubberBand();
    testVelocityTracker();
    testFlick();
    testFlickPresets();
    testRelease();
    testSettle();
    testFollower();
    if (g_fail) {
        std::printf("physics_test: %d FAILED\n", g_fail);
        return 1;
    }
    std::printf("physics_test: all passed\n");
    return 0;
}

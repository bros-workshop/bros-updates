// How the cube follows a hand it sees 30 times a second: smooth, close behind, and calm when the hand stops.
#include "hand.hpp"

#include <cstdio>
#include <random>
#include <vector>

using namespace kickflip;

namespace {
    int  bad = 0;
    void check(bool good, const char* what) {
        if (!good)
            std::printf("WRONG %s\n", what);
        bad += !good;
    }

    // A hand's own way of moving: slow, fast, slow. One face out over `time`, a rest, then back.
    double hand(double t, double time) {
        const auto ease = [](double u) {
            u = std::clamp(u, 0.0, 1.0);
            return u * u * u * (10 - 15 * u + 6 * u * u);
        };
        return ease((t - 0.2) / time) - ease((t - 0.7 - time) / time);
    }

    struct Ride {
        double behind = 0, rough = 0, over = 0, rest = 0; // ms, jumps in speed (share of the top speed), faces, faces
    };

    Ride ride(double hz, double time, double age, unsigned seed) {
        std::mt19937                     r(seed);
        std::normal_distribution<>       shake(0, 0.004); // what High Five's own smoothing leaves, 0.36 mm of 9 cm
        std::uniform_real_distribution<> late(-0.004, 0.012);
        hand::CFollow                    f;
        struct Seen {
            double arrives, taken, x;
        };
        std::vector<Seen> seen;
        const double      END = 1.1 + 2 * time;
        for (double t = 0; t < END; t += 1 / 30.0)
            seen.push_back({t + age + late(r), t, hand(t - 0.012, time) + shake(r)}); // High Five trails by about this much
        Ride   out;
        size_t next = 0;
        double before = 0, speed = 0, sum = 0, weight = 0, jumps = 0, top = 0;
        int    frames = 0;
        for (double t = 0; t < END; t += 1 / hz) {
            while (next < seen.size() && seen[next].arrives <= t) {
                f.sample(seen[next].taken, seen[next].x);
                ++next;
            }
            const double X = f.at(t, 1 / hz), V = (X - before) * hz, H = hand(t, time), HV = (hand(t + 1e-3, time) - hand(t - 1e-3, time)) / 2e-3;
            sum += (H - X) * HV; // least squares: how long ago was the hand where the cube is now
            weight += HV * HV;
            jumps += (V - speed) * (V - speed);
            top      = std::max(top, std::abs(HV));
            out.over = std::max(out.over, std::max(X - 1.0, -X));
            if (H == 0 || H == 1)
                out.rest = std::max(out.rest, t > 0.2 + time + 0.35 && t < 0.7 + time ? std::abs(X - 1) : 0);
            before = X;
            speed  = V;
            ++frames;
        }
        out.behind = 1000 * sum / weight;
        out.rough  = std::sqrt(jumps / frames) / top;
        return out;
    }
}

int main(int argc, char**) {
    for (double hz : {60.0, 120.0, 165.0})
        for (double time : {0.35, 0.6, 0.9}) {
            Ride   sum;
            double over = 0, rest = 0;
            for (unsigned s = 1; s <= 20; ++s) {
                const auto R = ride(hz, time, 0.040, s);
                sum.behind += R.behind / 20;
                sum.rough += R.rough / 20;
                over = std::max(over, R.over);
                rest = std::max(rest, R.rest);
            }
            if (argc > 1)
                std::printf("%3.0f Hz, one face in %.2f s: %3.0f ms behind, speed changes %.1f%% a frame, runs over by %.3f, at rest off by %.3f\n", hz, time, sum.behind, 100 * sum.rough, over, rest);
            check(sum.behind < 80 && sum.behind > 0, "the cube is close behind the hand");
            check(over < 0.09, "it does not run past where the hand stopped");
            check(rest < 0.02, "it rests with the hand");
            check(sum.rough < (hz < 100 ? 0.12 : 0.07), "no steps between pictures");
        }

    hand::CFollow f;
    check(f.at(0, 0.016) == 0, "still before the first picture");
    f.sample(1.0, 0.0);
    f.sample(1.033, 0.1);
    f.sample(1.033, 5.0);
    double x = 0;
    for (int i = 0; i < 60; ++i)
        x = f.at(1.04 + i / 60.0, 1 / 60.0);
    check(x < 0.1 + 0.045 * 3.1 && x > 0.1, "a lost hand does not carry it away, and one picture counts once");
    check(hand::reach(0.7) == 0.7 && hand::reach(3) < 1.36 && hand::reach(-9) > -1.36, "one side at most");
    check(hand::decide(0.5) == 1 && hand::decide(0.4) == 0 && hand::decide(-1.2) == -1, "it goes to the nearest side, one at most");
    hand::CFollow quick; // over within two pictures: the cube has hardly set off, and it is a turn all the same
    quick.sample(1.0, 0.0);
    quick.at(1.01, 0.01);
    quick.sample(1.033, 1.1);
    check(hand::decide(quick.place()) == 1 && quick.velocity() > 5, "a quick swipe counts from the hand, not from the cube");
    std::puts(bad ? "hand test FAILED" : "hand test OK");
    return bad != 0;
}

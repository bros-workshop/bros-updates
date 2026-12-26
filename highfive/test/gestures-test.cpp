// gestures-test [ROUNDS] [FIRST] [RATE]: runs the gestures over thousands of pretend clips, as joints rather than pictures.
// The joints get the errors the networks really make (measured on drawn pictures) and some pictures lose the hand.
#include "../engine/gestures.hpp"
#include "pretend.hpp"

#include <cstdio>
#include <cstdlib>
#include <algorithm>
#include <map>
#include <random>

using namespace highfive;

namespace {
    constexpr int W = 640, H = 480;

    std::optional<Hand> seen(const pretend::Pose& p, std::mt19937& r, double lose, double jitter) {
        const pretend::Look look;
        const auto          j = pretend::joints(p);
        Hand                h{};
        double              x = 0, y = 0;
        pretend::V3         mid;
        for (const auto& q : j)
            mid = mid + q * (1 / 21.0);
        const double                 scale = 0.5 / std::tan(look.fov * 3.14159265 / 360) * W / -mid.z;
        std::normal_distribution<>   g(0, 1);
        const double                 off = jitter * scale * p.size;
        for (int i = 0; i < 21; ++i) {
            const auto s = pretend::onScreen(j[i], W, H, look);
            h.at[i]      = {(float)(s[0] * W + off * g(r)), (float)(s[1] * H + off * g(r)), (float)((mid.z - j[i].z) * scale)};
            h.bones[i]   = {(float)(j[i].x - mid.x + 0.03 * p.size * g(r)), (float)(mid.y - j[i].y + 0.03 * p.size * g(r)), (float)(mid.z - j[i].z + 0.08 * p.size * g(r))};
            x += s[0] / 21;
            y += s[1] / 21;
        }
        float px = 0, py = 0;
        for (int i : {0, 5, 9, 13, 17}) {
            px += h.at[i].x / 5;
            py += h.at[i].y / 5;
        }
        h.edge = std::min({px, W - px, py, H - py});
        h.tips  = tipsInside(h, W, H);
        h.sure  = 0.95f;
        h.right = p.left ? 0.04f : 0.96f;
        if (!p.shown || x < 0.04 || x > 0.96 || y < 0.04 || y > 0.94 || std::uniform_real_distribution<>(0, 1)(r) < lose)
            return {};
        return h;
    }

    double rate = 30; // pictures a second. Many cameras give 15 in a dim room
    int    skip(int every) { // the next picture the helper looks at
        return std::max(1, (int)std::lround(every * rate / 30));
    }

    struct Tally {
        int                        clips = 0, good = 0, meant = 0, missed = 0, wrong = 0, turns = 0, picks = 0, stops = 0, after = 0;
        double                     seconds = 0;
        std::string                bad;
        std::map<std::string, int> whys;
    };

    void play(const pretend::Clip& c, unsigned seed, Tally& t) {
        std::mt19937     r(seed);
        Gestures         g;
        std::vector<int> turns;
        bool             swiped = false;
        for (int n = 0; n / rate < c.seconds; n += skip(g.every())) {
            const double now = n / rate + std::uniform_real_distribution<>(-0.002, 0.002)(r);
            const Event  e   = g.see(seen(c.at(now), r, 0.02, 0.018), now);
            t.picks += e.kind == Event::PICK;
            t.stops += e.kind == Event::SHOW;
            swiped |= e.kind == Event::PICK;
            t.after += e.kind == Event::SHOW && swiped;
            if (e.kind == Event::CANCEL && !c.turns.empty())
                ++t.whys[e.why];
            if (e.kind == Event::DROP)
                turns.push_back(e.side > 0 ? 1 : -1);
        }
        // Turns that were meant and came, in order. The rest of either list was missed, or nobody meant it.
        size_t hit = 0;
        for (int turn : turns)
            hit += hit < c.turns.size() && turn == c.turns[hit];
        ++t.clips;
        t.seconds += c.seconds;
        t.turns += turns.size();
        t.meant += c.turns.size();
        t.missed += c.turns.size() - hit;
        t.wrong += turns.size() - hit;
        const bool good = turns == c.turns;
        t.good += good;
        if (!good && t.bad.size() < 60)
            t.bad += " " + std::to_string(seed);
    }

    Tally print(const char* title, const std::map<std::string, Tally>& group) {
        Tally all;
        std::printf("%-22s right      picked up   turned   missed   not meant   stops Big Bro\n", title);
        for (const auto& [name, t] : group) {
            std::printf("  %-10s %6d/%-6d %9d %8d %8d %11d %15d %s%s\n", name.c_str(), t.good, t.clips, t.picks, t.turns, t.missed, t.wrong, t.stops, t.bad.empty() ? "" : " seeds", t.bad.c_str());
            for (const auto& [why, n] : t.whys)
                std::printf("             put back, %s: %d\n", why.c_str(), n);
            all.clips += t.clips, all.good += t.good, all.meant += t.meant, all.missed += t.missed, all.wrong += t.wrong, all.picks += t.picks, all.seconds += t.seconds, all.after += t.after;
        }
        return all;
    }
}

int main(int argc, char** argv) {
    const int                    rounds = argc > 1 ? std::atoi(argv[1]) : 400;
    const int                    first = argc > 2 ? std::atoi(argv[2]) : 1;
    std::map<std::string, Tally> meant, undone, idle, tricky;
    rate = argc > 3 ? std::atof(argv[3]) : 30;
    for (int s = first; s < first + rounds; ++s) {
        for (const auto& [clips, group] : {std::pair{pretend::deliberate(s), &meant}, std::pair{pretend::undone(s), &undone}, std::pair{pretend::everyday(s), &idle}, std::pair{pretend::tricky(s), &tricky}})
            for (const auto& c : clips)
                play(c, s, (*group)[c.name]);
    }
    const Tally a = print("swipes", meant), b = print("begun and taken back", undone), c = print("everyday", idle), d = print("looks like a swipe", tricky);
    const auto  hours = [](const Tally& t) { return t.seconds / 3600; };
    std::printf("%d of %d swipes missed (%.1f%%), %d turns the wrong way or one too many\n", a.missed, a.meant, 100.0 * a.missed / a.meant, a.wrong);
    std::printf("%d of %d turned though they were taken back\n", b.wrong, b.clips);
    std::printf("everyday: %d turns nobody meant in %.1f hours, %.1f in ten hours (%d times the cube only stirred)\n", c.wrong, hours(c), 10 * c.wrong / hours(c), c.picks - c.wrong);
    std::printf("looks like a swipe: %d turns nobody meant in %.1f hours\n", d.wrong, hours(d));
    std::printf("%d swipes stopped Big Bro\n", a.after);
    int        bad   = 0;
    const auto check = [&](bool good, const char* what) {
        if (!good)
            std::printf("WRONG %s\n", what);
        bad += !good;
    };
    check(a.missed < a.meant * (rate < 30 ? 0.15 : 0.10), "a swipe turns the cube");
    check(a.wrong < a.meant / 100, "the hand comes back without turning it");
    check(b.wrong < b.clips / 100, "stopping short, coming back and leaving put it back");
    check(a.after < a.clips / 100, "a swipe does not stop Big Bro");
    check(idle["wait"].stops > idle["wait"].clips * (rate < 30 ? 0.8 : 0.9) && !idle["wait"].wrong, "a palm held up stops him and turns nothing");
    check(idle["wave"].wrong <= idle["wave"].clips / (rate < 30 ? 10 : 50) && idle["wave"].stops <= idle["wave"].clips / 50, "a wave does neither");
    check(idle["talk"].stops < idle["talk"].clips / 2, "talking hands stop him in fewer than half of the clips");
    check(c.wrong < hours(c) * (rate < 30 ? 8 : 4), "everyday movement turns next to nothing");
    return bad != 0;
}

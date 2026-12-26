// The cloth of Silk and Sleeve, without a screen: every trick, at every size, stays a cloth from start to end.
#include "../effect/Silk.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

namespace {
int failures = 0;
void check(bool ok, const std::string& what) {
    if (ok) return;
    ++failures;
    std::printf("FAIL %s\n", what.c_str());
}

drip::FrameInput window(float w, float h, float seed, float px, float py) {
    drip::FrameInput in;
    in.box[0] = 60.f;
    in.box[1] = 60.f;
    in.box[2] = w;
    in.box[3] = h;
    in.fbSize[0] = w + 120.f;
    in.fbSize[1] = h + 120.f;
    in.seed = seed;
    in.pointed = true;
    in.point[0] = px * w;
    in.point[1] = py * h;
    return in;
}
} // namespace

int main() {
    using drip::Kind;
    using drip::SilkCloth;
    using drip::Trick;
    constexpr float sizes[][2] = {{120.f, 90.f}, {420.f, 900.f}, {1100.f, 660.f}, {2500.f, 1400.f}};
    bool            seen[2][int(Trick::COUNT)] = {};
    std::vector<float> now;
    int             n = 0;
    for (float seed = .02f; seed < 1.f; seed += .07f)
        for (const Kind kind : {Kind::SILK, Kind::SLEEVE}) {
            const bool  open = kind == Kind::SILK;
            const auto* size = sizes[n++ % 4];
            auto        in = window(size[0], size[1], seed, n % 3 ? 1.2f : .1f, n % 2 ? .1f : .9f);
            in.quietSilk = n % 9 == 0;
            SilkCloth cloth(drip::silkRun(kind, in));
            seen[open][int(drip::trickOf(seed, open, in.quietSilk))] = true;
            cloth.start();
            cloth.wait();
            const std::string name = std::string(drip::kindName(kind)) + " seed " + std::to_string(seed) + " " + std::to_string(int(size[0])) + "x" + std::to_string(int(size[1]));
            const auto& s = cloth.sheets()[0];
            const float dx = s.w / float(s.nx - 1), dy = s.h / float(s.ny - 1);
            for (float t = 0.f; t <= cloth.run().seconds; t += .025f) {
                cloth.at(t, now);
                double wide = 0, tall = 0;
                int    across = 0, down = 0, shows = 0;
                bool   sound = true;
                float  bounds[4];
                cloth.reach(t, true, bounds);
                for (int j = 0; j < s.ny; ++j)
                    for (int i = 0; i < s.nx; ++i) {
                        const float *p = &now[size_t(j * s.row + i) * 4], *right = p + 4, *below = p + size_t(s.row) * 4;
                        for (int c = 0; c < 4; ++c) sound = sound && std::isfinite(p[c]);
                        if (p[3] > .9f) continue;
                        ++shows;
                        if (i + 1 < s.nx && right[3] < .9f) { wide += std::hypot(right[0] - p[0], right[1] - p[1], right[2] - p[2]); ++across; }
                        if (j + 1 < s.ny && below[3] < .9f) { tall += std::hypot(below[0] - p[0], below[1] - p[1], below[2] - p[2]); ++down; }
                    }
                check(sound, name + ": not a number at " + std::to_string(t));
                if (!sound) break;
                // The last scraps bunch up in the point; until then no thread may visibly stretch. Silk gathered into a
                // pinch does get shorter, so there is more room on that side.
                const bool most = shows * 3 > s.nx * s.ny;
                if (most) check(wide / across / dx < 1.25 && wide / across / dx > .60, name + ": threads stretch across, " + std::to_string(wide / across / dx) + " at " + std::to_string(t));
                if (most) check(tall / down / dy < 1.25 && tall / down / dy > .60, name + ": threads stretch down, " + std::to_string(tall / down / dy) + " at " + std::to_string(t));
                if (t >= cloth.gone() + .02f) check(!shows, name + ": something is left at " + std::to_string(t));
                if (shows) check(bounds[2] >= bounds[0] && bounds[3] >= bounds[1], name + ": no bounds at " + std::to_string(t));
            }
            // It begins as the window, exactly.
            cloth.at(0.f, now);
            float off = 0.f;
            for (int j = 0; j < s.ny; ++j)
                for (int i = 0; i < s.nx; ++i) {
                    const float* p = &now[size_t(j * s.row + i) * 4];
                    off = std::max({off, std::abs(p[0] - dx * float(i)), std::abs(p[1] - dy * float(j)), std::abs(p[2])});
                }
            check(off < .01f, name + ": does not start as the window");
        }
    for (int t = 0; t < int(Trick::COUNT); ++t) {
        check(seen[0][t], "closing trick " + std::to_string(t) + " never came up");
        if (Trick(t) != Trick::DOVE) check(seen[1][t], "opening trick " + std::to_string(t) + " never came up");
    }
    // Calm: the same every time, whatever was drawn.
    {
        std::vector<float> a, b;
        for (auto* out : {&a, &b}) {
            auto in = window(900.f, 600.f, out == &a ? .2f : .8f, .9f, .1f);
            in.quietSilk = true;
            SilkCloth cloth(drip::silkRun(Kind::SLEEVE, in));
            cloth.start();
            cloth.wait();
            cloth.at(.3f, *out);
        }
        check(a == b, "the calm one differs between runs");
    }
    std::printf("silk: %s\n", failures ? "FAILED" : "ok");
    return failures != 0;
}

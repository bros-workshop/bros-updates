// How one Freestyle close comes undone: the page's stitches, one or two panels of them with a thread each, and how
// it ends. A pure function of the window's rect, the seed and where the page caught, so any frame can be drawn alone.
#pragma once

#include "Effects.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <numbers>

namespace drip {

enum class Way : int {
    ROWS,    // a corner thread, row by row, from any corner
    COLUMNS, // a corner thread, down the columns
    BOTH,    // from both ends, and the last two stitches meet
    SNAG,    // a hole opens, a run goes up and down from it, and the halves come apart
    BALL,    // the yarn winds itself up, bounces once and rolls off
    HOLD,    // the last stitch holds on: the thread goes taut, hums and lets go
    WRITE,   // rare: the last of the yarn writes a word before it goes
    COUNT
};

struct Weave {
    struct Panel {
        float origin[2], along[2], down[2], exit[2];
        float knit[2];              // stitches along a row, rows
        float cellAlong[3], cellRow[3];
        float tempo[4];             // first stitch, last stitch, speeding up, time in the air
        bool  torn = false;
    };
    Way                  way = Way::ROWS;
    float                fabric[2] = {};
    float                catchAt[2] = {};
    float                mood[4] = {1, 1, 1, 1};
    std::array<Panel, 2> panel;
    int                  panels = 1;
    float                split = .5f;   // SNAG: where the run is, across the page
    bool                 lash = false;  // the loose end cracks like a whip as it goes
    bool                 moth = false;  // SNAG: once in a while there is a reason for the hole
};

// Plain knit closes the same way every time: this seed, whatever was drawn.
inline constexpr float plainKnitSeed = .37f;

// A few numbers out of one seed.
struct Luck {
    float seed;
    float operator()(int i) const {
        const double x = std::sin((double(seed) + 1.) * (i * 127.1 + 311.7)) * 43758.5453;
        return float(x - std::floor(x));
    }
    float in(int i, float a, float b) const { return a + (b - a) * (*this)(i); }
};

[[gnu::visibility("hidden")]] inline Way wayOf(float seed) {
    // One close in twenty writes; the rest share what is left.
    constexpr float upTo[] = {.20f, .37f, .55f, .74f, .85f, .95f, 1.01f};
    for (int i = 0; i < int(Way::COUNT); ++i)
        if (seed < upTo[i]) return Way(i);
    return Way::ROWS;
}

inline Weave weave(const FrameInput& in) {
    const Luck  luck{in.seed};
    const float x = in.box[0], y = in.box[1], w = in.box[2], h = in.box[3], s = std::max(in.scale, .25f), size = std::min(w, h);
    Weave       v;
    v.way = wayOf(in.seed);
    if (v.way == Way::WRITE && size < 200.f * s) v.way = Way::HOLD; // too small to read
    float rows = std::clamp(std::round(h / (14.5f * s)), 8.f, 46.f);
    float cols = std::clamp(std::round(w / (1.2f * h / rows)), 8.f, 110.f);
    if (v.way == Way::HOLD) rows = 2.f * std::floor(rows / 2.f) + 1.f; // it ends in the corner farthest from the pull
    if (v.way == Way::BOTH) {
        // An odd count: the two threads start at opposite corners and still end on the same stitch.
        rows = 2.f * std::floor(rows / 2.f) + 1.f;
        cols = 2.f * std::floor(cols / 2.f) + 1.f;
    }
    v.fabric[0] = cols;
    v.fabric[1] = rows;
    v.moth = v.way == Way::SNAG && luck(17) < .25f;
    v.mood[0] = luck.in(1, .70f, 1.35f);
    v.mood[1] = luck.in(2, .60f, 1.45f);
    v.mood[2] = luck.in(3, .60f, 1.40f);
    v.mood[3] = luck.in(4, .60f, 1.40f);

    // Where it caught: under the pointer if that is on the window, or anywhere sensible.
    const bool  met = in.caught;
    const float px = met ? std::clamp(in.impact[0], 0.f, 1.f) : luck.in(5, .24f, .76f);
    const float py = met ? std::clamp(in.impact[1], 0.f, 1.f) : luck.in(6, .24f, .70f);
    // The nearest corner, or either one from the middle.
    bool right = v.way == Way::WRITE || (met && std::abs(px - .5f) > .12f ? px > .5f : luck(7) < .5f), bottom = met && (py < .35f || py > .75f) ? py > .5f : luck(8) < .28f;
    if (in.pulled) { // the way the hand was going
        const float dx = std::cos(in.slashAngle), dy = std::sin(in.slashAngle);
        if (std::abs(dx) > .35f && v.way != Way::WRITE) right = dx > 0.f;
        if (std::abs(dy) > .35f) bottom = dy > 0.f;
    }

    const float first = luck.in(10, .085f, .11f), last = luck.in(11, .585f, .645f), pace = luck.in(12, 1.65f, 2.25f), air = luck.in(13, .205f, .25f);
    // Stitches c0..c1 of the page's columns and r0..r1 of its rows, pulled from one of their corners.
    auto piece = [&](float c0, float c1, float r0, float r1, bool fromRight, bool fromBottom, bool columns) {
        Weave::Panel p;
        const float  cw = w / cols, rh = h / rows;
        const float  x0 = x + c0 * cw, x1 = x + c1 * cw, y0 = y + r0 * rh, y1 = y + r1 * rh;
        p.origin[0] = fromRight ? x1 : x0;
        p.origin[1] = fromBottom ? y1 : y0;
        const float across[2] = {fromRight ? x0 - x1 : x1 - x0, 0.f}, down[2] = {0.f, fromBottom ? y0 - y1 : y1 - y0};
        const float cx[3] = {fromRight ? -1.f : 1.f, 0.f, fromRight ? c1 - 1.f : -c0};
        const float cy[3] = {0.f, fromBottom ? -1.f : 1.f, fromBottom ? r1 - 1.f : -r0};
        for (int i = 0; i < 2; ++i) {
            p.along[i] = columns ? down[i] : across[i];
            p.down[i] = columns ? across[i] : down[i];
        }
        for (int i = 0; i < 3; ++i) {
            p.cellAlong[i] = columns ? cy[i] : cx[i];
            p.cellRow[i] = columns ? cx[i] : cy[i];
        }
        p.knit[0] = columns ? r1 - r0 : c1 - c0;
        p.knit[1] = columns ? c1 - c0 : r1 - r0;
        // Away from the first row and a little past the pulled side: off the screen, or gone in the air above a small window.
        const float reach = std::hypot(p.down[0], p.down[1]), wide = std::hypot(p.along[0], p.along[1]);
        const float out[2] = {-p.down[0] / reach, -p.down[1] / reach};
        const float room = out[0] > .5f ? in.fbSize[0] - p.origin[0] : out[0] < -.5f ? p.origin[0] : out[1] > .5f ? in.fbSize[1] - p.origin[1] : p.origin[1];
        const float far = std::max(std::min(std::max(room, 0.f) + 90.f * s, .55f * size + 260.f * s), .36f * size + 110.f * s);
        for (int i = 0; i < 2; ++i) p.exit[i] = p.origin[i] + out[i] * far - p.along[i] / wide * luck.in(14, .03f, .14f) * wide;
        p.tempo[0] = first;
        p.tempo[1] = last;
        p.tempo[2] = pace;
        p.tempo[3] = air;
        return p;
    };

    switch (v.way) {
        case Way::COLUMNS: v.panel[0] = piece(0, cols, 0, rows, right, bottom, true); break;
        case Way::BOTH:
            v.panels = 2;
            if (luck(15) < .62f) {
                const float half = std::floor(rows / 2);
                v.panel[0] = piece(0, cols, 0, half, right, false, false);
                v.panel[1] = piece(0, cols, half, rows, !right, true, false);
            } else {
                const float half = std::floor(cols / 2);
                v.panel[0] = piece(0, half, 0, rows, false, bottom, true);
                v.panel[1] = piece(half, cols, 0, rows, true, !bottom, true);
            }
            break;
        case Way::SNAG: {
            v.panels = 2;
            const float at = std::clamp(std::round(px * cols), std::ceil(.2f * cols), std::floor(.8f * cols));
            v.split = at / cols;
            v.panel[0] = piece(0, at, 0, rows, true, false, true);
            v.panel[1] = piece(at, cols, 0, rows, false, true, true);
            for (int i = 0; i < 2; ++i) {
                auto& p = v.panel[i];
                p.torn = true;
                p.tempo[0] = .22f;
                p.tempo[1] = last + .03f;
                // Both threads leave through the gap, one up and one down.
                const float up = i == 0 ? -1.f : 1.f;
                p.exit[0] = x + v.split * w + (i == 0 ? -.05f : .05f) * w;
                const float room = i == 0 ? y : in.fbSize[1] - y - h;
                p.exit[1] = (i == 0 ? y : y + h) + up * std::max(std::min(std::max(room, 0.f) + 90.f * s, .55f * size + 260.f * s), .30f * size + 110.f * s);
            }
            break;
        }
        default: v.panel[0] = piece(0, cols, 0, rows, right, v.way == Way::ROWS || v.way == Way::HOLD ? bottom : false, false); break;
    }
    if (v.way == Way::WRITE) v.panel[0].tempo[1] = .555f; // time to read it
    // Nothing follows but the loose end cracking like a whip: that takes the rest of the time.
    v.lash = v.way == Way::ROWS || v.way == Way::COLUMNS || v.way == Way::SNAG;
    if (v.lash)
        for (auto& k : v.panel) k.tempo[1] += .075f;
    // A corner thread catches at its corner unless the pointer has hold of the page.
    v.catchAt[0] = met || v.way == Way::SNAG ? x + px * w : v.panel[0].origin[0];
    v.catchAt[1] = met || v.way == Way::SNAG ? y + py * h : v.panel[0].origin[1];
    if (v.way == Way::SNAG) v.catchAt[0] = x + v.split * w;
    return v;
}

} // namespace drip

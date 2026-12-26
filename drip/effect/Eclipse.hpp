// How one window goes behind the moon: which way the shadow comes, how big the moon is, which corner keeps the last
// light, and who turns up. A pure function of the window's rect, the seed and the progress, so any frame stands alone.
#pragma once

#include "Effects.hpp"
#include "Weave.hpp"

#include <algorithm>
#include <cmath>

namespace drip {

enum class Guest : int {
    NONE,
    TWIN,  // the last two valleys hold out together: a double diamond
    BIRDS, // it gets dark, so the birds go home
    FLARE, // an arch lets go of the sun
    STAR,  // a shooting star, now that it is dark enough to see one
    HARE,  // rare: somebody runs along the edge of the moon
    COUNT
};

// Steady eclipses go the same way every time: this seed, whatever was drawn. It ends in the top right corner, and nobody turns up.
inline constexpr float steadyEclipseSeed = .295f;

struct Eclipse {
    float moon[3] = {};         // center and radius, fb px
    float way[2] = {1, 0};      // where the moon is going
    float unit = 1;             // one logical px, smaller on a small window
    float covered = 0;          // 0 a whole window, 1 the last bead goes out, more while the crown fades
    float last[2] = {};         // where the last bead sits
    float reach = 1;            // how far along the edge the crown stands
    float crown = 0, flash = 0;
    float twin[2] = {}, twinFlash = 0;
    float dusk = 0;             // how dark it has become
    float quiet = 0;            // 0..1: a quiet sun has long streamers, a busy one short rays all round
    Guest guest = Guest::NONE;
    float visit = -1;           // 0..1 while the guest is there, always forward in time
};

// 0 bottom right, 1 bottom left, 2 top left, 3 top right
inline int eclipseCorner(float seed) { return std::min(3, int(Luck{seed}(0) * 4.f)); }
inline Guest eclipseGuest(float seed) {
    const float draw = Luck{seed}(1);
    return draw < .40f ? Guest::NONE : draw < .56f ? Guest::TWIN : draw < .70f ? Guest::BIRDS : draw < .83f ? Guest::FLARE : draw < .94f ? Guest::STAR : Guest::HARE;
}
// The light goes out, and comes back, in the corner the pointer is nearest to.
inline int nearestCorner(float x, float y) { return y > .5f ? (x > .5f ? 0 : 1) : (x > .5f ? 3 : 2); }

inline Eclipse eclipse(const FrameInput& in, bool opening) {
    const auto  step = [](float a, float b, float x) { x = std::clamp((x - a) / (b - a), 0.f, 1.f); return x * x * (3.f - 2.f * x); };
    const Luck  luck{in.seed};
    const float s = std::max(in.scale, .25f), w = in.box[2], h = in.box[3], half = .5f * std::hypot(w, h);
    Eclipse     e;
    e.guest = eclipseGuest(in.seed);
    e.quiet = luck(2);
    e.unit = s * std::clamp(half / (760.f * s), .40f, 1.f);

    float p;
    if (opening) {
        const float a = std::clamp(in.progress, 0.f, 1.f);
        p = a < .24f ? 1.004f + .36f * (1.f - a / .24f) : 1.004f * std::pow(1.f - std::pow((a - .24f) / .76f, 1.25f), .9f);
    } else {
        const float b = std::clamp(in.progress, 0.f, 1.f) * 1.18f;
        p = b < .74f ? .985f * std::pow(b / .74f, 1.35f) : .985f + (b - .74f) / .44f * .345f;
    }
    e.covered = p;
    e.visit = opening ? (in.progress - .03f) / .50f : (in.progress - .52f) / .47f;
    if (e.guest != Guest::BIRDS && e.guest != Guest::STAR && e.guest != Guest::HARE) e.visit = -1.f;

    const float c[2] = {in.box[0] + .5f * w, in.box[1] + .5f * h};
    const float grown = luck(3);
    float       R = half * (1.04f + .42f * grown * grown);
    const float turn = (eclipseCorner(in.seed) * 90.f + luck.in(4, 20.f, 62.f)) * std::numbers::pi_v<float> / 180.f; // never square on, so one corner goes last
    const float u[2] = {std::cos(turn), std::sin(turn)};
    const float inset = std::min(78.f * e.unit, .16f * std::min(w, h)); // far enough in to be seen
    const float far[2] = {(u[0] > 0 ? .5f * w - inset : inset - .5f * w), (u[1] > 0 ? .5f * h - inset : inset - .5f * h)};
    const float near = -(std::abs(u[0]) * .5f * w + std::abs(u[1]) * .5f * h);
    const float need = far[0] * u[0] + far[1] * u[1], side = std::hypot(far[0] - need * u[0], far[1] - need * u[1]);
    const auto  stopFor = [&](float r) { return need - std::sqrt(std::max(r * r - side * side, 0.f)) + 7.f * e.unit; };
    for (int i = 0; i < 40; ++i) { // no other corner may still be out when the last bead goes
        const float at = stopFor(R), room = R - 30.f * e.unit;
        bool        all = true;
        for (const float x : {-.5f * w, .5f * w})
            for (const float y : {-.5f * h, .5f * h}) all &= (x * u[0] > 0 && y * u[1] > 0) || std::hypot(x - u[0] * at, y - u[1] * at) < room;
        if (all) break;
        R *= 1.05f;
    }
    const float stop = stopFor(R);
    const float start = near - R - 14.f * e.unit;
    const float at = start + (stop - start) * std::min(p, 1.f);
    e.moon[0] = c[0] + u[0] * at;
    e.moon[1] = c[1] + u[1] * at;
    e.moon[2] = R;
    e.way[0] = u[0];
    e.way[1] = u[1];
    { // the last bead rides the moon's edge to where it goes out
        const float dx = c[0] + far[0] - e.moon[0], dy = c[1] + far[1] - e.moon[1], d = std::max(std::hypot(dx, dy), 1.f);
        const float ride = d > R ? (R + 5.f * e.unit) / d : 1.f;
        e.last[0] = e.moon[0] + dx * ride;
        e.last[1] = e.moon[1] + dy * ride;
    }
    e.reach = std::max(.55f * half, 160.f * e.unit);
    const auto  spark = [&](float t, float rise, float fall) { const float d = (p - t) / (p < t ? rise : fall); return std::exp(-d * d); };
    e.flash = spark(.985f, .035f, .085f);
    e.crown = step(.55f, .98f, p) * (1.f - step(1.f, 1.33f, p));
    e.dusk = step(.12f, .92f, p);
    if (e.guest == Guest::TWIN) {
        // The second valley: a little way along the same edge.
        const float turned = std::atan2(e.last[1] - e.moon[1], e.last[0] - e.moon[0]) + (luck(5) < .5f ? -1.f : 1.f) * luck.in(6, 90.f, 150.f) * e.unit / R;
        e.twin[0] = e.moon[0] + R * std::cos(turned);
        e.twin[1] = e.moon[1] + R * std::sin(turned);
        e.twinFlash = .8f * spark(.968f, .035f, .05f);
        e.flash = spark(1.f, .035f, .085f);
    }
    return e;
}

} // namespace drip

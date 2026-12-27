// drip effect kinds: names, directions, default durations, margins. Pure (no GL), shared by the plugin,
// the harness and the unit tests.
#include "Effects.hpp"

#include <algorithm>

namespace drip {

// ------------------------------------------------------------------------------------------------ kinds

namespace {
struct SKindInfo {
    Kind        kind;
    const char* name;
    bool        open;
    bool        glitch;
    float       duration;
};
constexpr SKindInfo kInfo[] = {
    {Kind::BURN, "burn", false, false, 1.8f},       {Kind::SCATTER, "scatter", false, false, 1.1f},
    {Kind::GLITCH_OUT, "glitch-out", false, true, 0.55f}, {Kind::STARDUST, "stardust", true, false, 0.9f},
    {Kind::LIQUID, "liquid", true, false, 1.0f},     {Kind::PORTAL, "portal", true, false, 0.85f},
    {Kind::SPIRAL, "spiral", true, false, .96f},
    {Kind::SMOKE, "smoke", true, false, .86f},
    {Kind::SLIME, "slime", false, false, .80f},
    {Kind::SHATTER, "shatter", false, false, .89f},
    {Kind::WEAVE, "weave", true, false, 1.15f},
    {Kind::UNRAVEL, "unravel", false, false, 1.3f},
    {Kind::ECLIPSE, "eclipse", false, false, 1.45f},
    {Kind::DAYBREAK, "daybreak", true, false, 1.1f},
    {Kind::SILK, "silk", true, false, .65f},
    {Kind::SLEEVE, "sleeve", false, false, 1.40f},
    {Kind::GLITCH, "glitch", true, true, 0.5f},
    {Kind::POUR, "pour", true, false, 1.15f},        {Kind::NIGHTCAP, "nightcap", false, false, 1.25f},
};
const SKindInfo* info(Kind k) {
    for (const auto& i : kInfo)
        if (i.kind == k) return &i;
    return nullptr;
}
} // namespace

const char* kindName(Kind k) {
    const auto* i = info(k);
    return i ? i->name : "none";
}
Kind kindFromName(const std::string& name) {
    for (const auto& i : kInfo)
        if (name == i.name) return i.kind;
    if (name == "pebbles") return Kind::SPIRAL;
    if (name == "ink") return Kind::SMOKE;
    if (name == "glitchout" || name == "glitch_out") return Kind::GLITCH_OUT;
    return Kind::NONE;
}
bool isOpenKind(Kind k) {
    const auto* i = info(k);
    return i && i->open;
}
bool isCloseKind(Kind k) {
    const auto* i = info(k);
    return i && !i->open;
}
bool isGlitchKind(Kind k) {
    const auto* i = info(k);
    return i && i->glitch;
}
float defaultDuration(Kind k, bool plain) {
    if (plain && k == Kind::UNRAVEL) return 1.1f;
    if (plain && (k == Kind::POUR || k == Kind::NIGHTCAP)) return .95f;
    const auto* i = info(k);
    return i ? i->duration : 1.f;
}

void effectMargins(Kind k, float w, float h, float s, float out[4]) {
    float l = 0, t = 0, r = 0, b = 0;
    switch (k) {
        case Kind::BURN: // must match burn::effectBounds
            l = r = 0.20f * w + 60.f * s;
            t = 0.85f * h + 160.f * s;
            b = 0.08f * h + 30.f * s;
            break;
        case Kind::SHATTER:
            l = r = .22f*w + 18.f*s;
            t = .12f*h + 12.f*s;
            b = .44f*h + 18.f*s;
            break;
        case Kind::WEAVE: // two loose ends curl above the row being made
            l = r = .12f * std::min(w, h) + 32.f * s;
            t = .26f * std::min(w, h) + 32.f * s;
            b = .06f * std::min(w, h) + 32.f * s;
            break;
        case Kind::UNRAVEL: // the thread leaves up and to one side
            l = r = .16f*w + 60.f*s;
            t = .42f*h + 150.f*s;
            b = .05f*h + 14.f*s;
            break;
        case Kind::ECLIPSE:
        case Kind::DAYBREAK: // the crown stands on the moon's edge, past the window's last corner
            l = r = t = b = .05f*std::max(w, h) + 130.f*s;
            break;
        case Kind::SILK:
        case Kind::SLEEVE: // room to swing; the point it goes to comes on top (silkBounds)
            l = r = t = b = .16f*std::min(w, h) + 90.f*s;
            break;
        case Kind::POUR:
        case Kind::NIGHTCAP: // folds swing out past the window
            l = r = t = b = .26f * std::min(w, h) + 40.f * s;
            break;
        case Kind::SPIRAL:
            l = r = .12f*w + 48.f*s;
            t = .15f*h + 48.f*s;
            b = 48.f*s;
            break;
        case Kind::SMOKE:
            l = r = .045f * w + 32.f * s;
            t = .19f * h + 32.f * s;
            b = .06f * h + 32.f * s;
            break;
        case Kind::STARDUST: // stars start up to SD_REACH (1.34) box half-sizes from the center
            l = r = 0.17f * w + 34.f * s;
            t = b = 0.17f * h + 34.f * s;
            break;
        case Kind::SCATTER: // and fly out to ~1.5
            l = r = 0.26f * w + 34.f * s;
            t = b = 0.26f * h + 34.f * s;
            break;
        case Kind::PORTAL: { // sparks fling off the ring
            const float m = 0.05f * std::max(w, h) + 70.f * s;
            l = r = t = b = m;
            break;
        }
        case Kind::LIQUID: {
            const float m = 0.02f * std::max(w, h) + 18.f * s;
            l = r = t = b = m;
            break;
        }
        case Kind::GLITCH:
        case Kind::GLITCH_OUT: // blocks and tears shift sideways
            l = r = 0.05f * w + 26.f * s;
            t = b = 10.f * s;
            break;
        default: break;
    }
    out[0] = l;
    out[1] = t;
    out[2] = r;
    out[3] = b;
}

} // namespace drip

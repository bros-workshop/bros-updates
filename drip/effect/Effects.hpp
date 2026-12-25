// drip effect library: every window effect HyprBro's Drip plugin can play, Hyprland-agnostic.
//
//   close effects (window snapshot, after it closed): burn (the approved hypr-burn fire), scatter, glitch-out
//   open effects ("drop-ins", the LIVE window from Hyprland's window-transformer canvas):
//       stardust (default), liquid, portal, glitch, spiral, smoke
// glitch and glitch-out look like breakage: they are opt-in only (never default, never picked by `random`
// unless glitch_opt_in is set) - the plugin enforces that, this library just draws.
//
// Contract (same as the burn): FrameInput (effect/BurnEffect.hpp) carries the window texture, the window rect
// in framebuffer px, a px->clip projection, progress 0..1, time, seed. Everything is a pure function of those
// (no per-frame state, no readback), so the offscreen harness can render any frame of any effect.
#pragma once

#include "BurnEffect.hpp"

#include <functional>
#include <string>

namespace drip {

using FrameInput = burn::FrameInput;

enum class Kind : int {
    NONE = -1,
    BURN = 0,    // close: fire (hypr-burn)
    SCATTER,     // close: the window dissolves into stars (reverse stardust)
    GLITCH_OUT,  // close: glitches out, CRT collapse (opt-in)
    STARDUST,    // open: stars swirl in and coalesce into the window (default)
    LIQUID,      // open: liquid glass condenses into the window
    PORTAL,      // open: a spark tears open a ring portal the window appears through
    GLITCH,      // open: RGB split, block displacement, tears, smear, snap clean (opt-in)
    SPIRAL,
    SMOKE,
    SLIME,
    SHATTER,
    COUNT
};
constexpr int kKinds = (int)Kind::COUNT;

const char* kindName(Kind k);
Kind        kindFromName(const std::string& name);  // Kind::NONE if unknown
bool        isOpenKind(Kind k);                     // drop-ins (live window)
bool        isCloseKind(Kind k);                    // closing window snapshot
bool        isGlitchKind(Kind k);                   // opt-in only
constexpr float shatterReducedDuration = .14f;
float       defaultDuration(Kind k);                // seconds, full-send

// How far effect k draws beyond the window box, in fb px: left, top, right, bottom.
void effectMargins(Kind k, float boxW, float boxH, float scale, float out[4]);
// Everything effect k draws stays inside this rect (fb px): the box plus margins, clamped to fbSize.
void effectBounds(Kind k, const FrameInput& in, float out[4]);

class StardustFx;
class PortalFx;
class LiquidFx;
class GlitchFx;
class PebbleMesh;
class ShatterMesh;

class EffectLibrary {
  public:
    EffectLibrary();
    ~EffectLibrary();
    EffectLibrary(const EffectLibrary&)            = delete;
    EffectLibrary& operator=(const EffectLibrary&) = delete;

    // Requires a current GLES 3.x context. The burn (inferno) must build, otherwise init fails. Any other
    // effect that fails to build is disabled on its own and listed in `warnings` (one line each).
    bool init(std::string& err, std::string& warnings, bool burnOnly = false);
    void destroy();  // same context
    // Optional, before init(): build init()'s programs on another context of the share group, so that init()
    // only has to make its meshes and textures. Returns early when stop() says so. Two threads may share the
    // work: each program is built once, and a thread returns when none is left to start on.
    static void prebuild(const std::function<bool()>& stop);
    bool ready(Kind k, bool shatterReducedMotion = false) const;
    bool prepareFire(int fire, std::string& err);  // build a burn color variant (lazy otherwise)

    // Draw one frame of effect k into the bound framebuffer (viewport = the whole framebuffer, premultiplied
    // blending set here). GL state is NOT restored: callers wrap this in their own state guard.
    void draw(Kind k, const FrameInput& in);

    burn::BurnEffect& burnEffect() { return *m_burn; }

    bool benchParticles = true; // harness --bench only: false skips the stars / sparks pass (per-part timing)

  private:
    void captureSlimeBackdrop(FrameInput& in);

    PebbleMesh*       m_grains = nullptr;
    GLuint            m_fade = 0, m_spiral = 0, m_smoke = 0;
    burn::BurnEffect* m_burn     = nullptr;
    StardustFx*       m_stardust = nullptr;
    PortalFx*         m_portal   = nullptr;
    LiquidFx*         m_liquid   = nullptr;
    GlitchFx*         m_glitch   = nullptr;
    ShatterMesh*      m_shards = nullptr;
    GLuint            m_shatter = 0, m_slime = 0;
    GLuint            m_slimeBackdropFbo = 0, m_slimeBackdrop = 0;
    int               m_slimeBackdropSize[2] = {};
    bool              m_ok[kKinds] = {};
    bool              m_ready      = false;
};

} // namespace drip

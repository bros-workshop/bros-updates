// kickflip config values (Hyprland 0.57 V2 plugin config API). Lua: hl.config({ plugin = { kickflip = { ... } } })
#pragma once

#include "globals.hpp"
#include "physics.hpp"

#include <array>
#include <cstdint>
#include <string>
#include <vector>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::config {

    bool registerValues(std::string& err); // PLUGIN_INIT only
    void release();                        // PLUGIN_EXIT
    void onConfigReloaded();               // drop caches (palette, regex, spring)

    enum class eFaces : uint8_t {
        LIVE,     // re-render the visible faces every frame (full-send)
        SNAPSHOT, // one capture per face per transition (chill)
    };
    enum class eBackdrop : uint8_t {
        STARFIELD,
        AURORA,
        GRID,
        WALLPAPER,
        SOLID,
        EMBERS, // hellfire deck: rising sparks over molten cracks
        RAIN,   // root-access deck: phosphor glyph rain
    };
    enum class eFit : uint8_t {
        COVER,   // fill the monitor, crop the overflow (centered)
        CONTAIN, // whole image, bars in the backdrop color
        STRETCH,
    };
    struct SWallpaper {
        int64_t     workspace = 0; // numbered workspace id; 0 = by position in the list (1st = workspace 1, ...)
        std::string path;
    };
    enum class eBar : uint8_t {
        FIXED, // top layers (the bar) stay on screen above the cube
        RIDE,  // top layers are part of every face and turn with it
    };

    struct SSpringParams {
        double mass = 1.0, stiffness = 320.0, damping = 17.0;
        std::string source = "built-in pop";
    };

    struct SColor {
        float r = 0, g = 0, b = 0;
    };

    bool          enabled();
    bool          edgeFlip();
    int           edgeFlipDelay();
    eFaces        faces();
    eBackdrop     backdrop();
    eBar          bar();
    double        zoom();      // pull-back multiplier (0 = none, 1 = default)
    double        fov();       // vertical field of view in degrees
    double        glow();      // edge glow intensity multiplier (0 = off)
    double        shine();     // specular sweep intensity multiplier
    double        reflection(); // floor reflection strength (0 = off)
    double        flick();     // momentum projection multiplier (0 = a release never carries past the nearest face)
    double        spinSpeed(); // time scale of the spring for keyboard/dispatcher spins (1 = exactly the curve)
    int           maxFlick();  // max faces a flick may carry beyond the release position
    int           holdFingers(); // swipes with this many fingers "hold" the cube: pulled back further, spin freely (0 = off)
    double        timeout();   // watchdog seconds
    double        swipeDistance(); // touchpad units per face (0 = gestures:workspace_swipe_distance)
    int           debug();
    std::string   dumpDir();   // debug: write every cube frame as PPM here (empty = off)
    SSpringParams spring();
    // palette: up to 8 rainbow stops (edge glow) + accent, accent2, bg (backdrop)
    const std::array<SColor, 8>& rainbow(int& count);
    SColor        accent();
    SColor        accent2();
    SColor        bg();
    bool          excludedLayer(const std::string& ns);

    // ---- round 2
    bool                  momentumFlick();   // false: one face per fast release
    physics::SFlickParams flickParams();     // flick_preset, else flick_velocity / flick_projection (x flick), max_flick
    std::string           flickPresetName(); // "calmer", "custom", ...
    bool                  wrap();            // a closed ring: past the last workspace the cube turns on to the first
    bool                  prism();           // wrapping 2-6 faces: a true N-sided prism (360/N degrees per face) instead of 90-degree turns
    double                holo();            // holographic foil on turned faces (0 = off)
    double                rays();            // light shafts bursting from the edges (0 = off)
    double                raysMix();         // 0 = soft neon bloom only ... 1 = streaming shafts only
    double                raysAmbient();     // the light's slow movement while the cube is held still (0 = none)
    // per-face wallpapers: each workspace's own image as its face's background during a spin
    const std::vector<SWallpaper>& wallpapers();
    uint64_t              wallpapersEpoch(); // changes whenever the parsed `wallpapers` list changes (not on a reload of the same list)
    std::string           wallpaperFor(int64_t workspaceId); // "" = none (the face shows the real wallpaper layer)
    eFit                  wallpaperFit();
    bool                  wallpaperLayer(const std::string& ns); // background layers replaced by a per-face wallpaper
    double                wallpaperWait();   // s: the settle waits this long for the wallpaper client to show the new image
    // ---- round 3
    bool                  walls();           // native per-workspace wallpapers (needs `wallpapers`); works with the cube off
    struct SSettle {
        physics::SSpring spring;
        double           carryMax      = 0;
        bool             chainCritical = true; // a flip chained onto a settling one lands critically damped (not pop: round 2 as it was)
        std::string      name, source;
    };
    SSettle               settle();          // the cube's settle: settle preset (tight/soft/pop) + spring_* overrides
    std::string           profile();         // what the fragment says set these values (deck / Send level / rig), for status
}

#pragma GCC visibility pop

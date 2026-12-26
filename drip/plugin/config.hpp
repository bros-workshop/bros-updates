// hypr-drip config values (Hyprland 0.57 "V2" plugin config API). Namespace plugin:drip:*.
//
// Lua names are the Hyprland names with ':' -> '.', so `plugin:drip:open` is set from Lua as
//   hl.config({ plugin = { drip = { open = "stardust" } } })
#pragma once

#include "globals.hpp"

#include "../effect/Effects.hpp"
#include "rules.hpp"

#include <optional>
#include <regex>
#include <string>
#include <vector>

DRIP_NS_BEGIN namespace config {

    // Registers every value. Only valid inside PLUGIN_INIT. Returns false + err if Hyprland refused one.
    bool registerValues(std::string& err);
    // Drops our references (PLUGIN_EXIT). Hyprland removes the values from its own tables itself.
    void release();

    // ---- current values, sanitized (clamped, defaults on garbage). Cheap; safe to call every frame.
    bool        enabled();
    const SEffectSelection& selection(bool open);
    const SFire& fire();
    float       openDuration();  // seconds, 0 = the effect's own default
    float       closeDuration();
    bool        glitchOptIn();   // glitch / glitch-out may be picked by `random`
    int         minSize();       // logical px: windows narrower OR shorter than this get no effect
    int         maxConcurrent(); // per direction (open / close)
    bool        blur();          // burn & co: keep the frosted background under the not-yet-gone part
    float       neighborDelay(); // close: seconds the re-tiling neighbors take to slide in (0 = Hyprland's own)
    bool        sound();
    float       soundVolume();
    std::string soundFile();
    bool        keepPopin();      // open: play on top of Hyprland's windowsIn animation instead of replacing it
    bool        openFullscreen(); // open: also for windows that map fullscreen (default off: games, video)
    float       quality();        // 1 full-send .. 0.25 (send hook: chill = 0.5)
    bool        refraction();     // liquid, spiral, and slime use backdrop refraction
    float       shatterForce();
    bool        shatterReducedMotion();
    int         combo();          // Slime: 1..3 cuts
    bool        steadyEclipse();  // Eclipse and Daybreak: the same quiet one every time
    bool        plainKnit();      // Unravel: the same calm close every time
    bool        quietSilk();      // Silk, Sleeve: one calm pull, the same every time
    std::optional<Vector2D> silkPoint(const Vector2D& screen); // where the deck says silk comes from and goes to, on a screen this big
    bool        neat();           // Pour, Nightcap: the same calm version every time
    std::string pourSpots();      // where the light in the Deck's pictures is (pour.cpp)
    bool        scanlines();      // house-style CRT scanlines on portal's ring and glitch-out's power-off
    int         maxFps();         // effects never step faster than this (0 = the monitor's refresh; chill = 30)
    int         blurXray();       // close: frosted background from the precomputed blur (0 never, 1 when nothing can slide under, 2 tiled)

    // test-only knobs (nested tests, A/B captures); all off by default
    int         debugPaceHz(); // > 0: pace as if every monitor refreshed at this rate
    float       debugHold();   // >= 0: draw every effect at this progress and never finish it
    float       debugSeed();   // >= 0: seed of new effects (otherwise random)

    // deck palette (sRGB 0..1); n = 2..8 stops (type in rules.hpp)
    const SPalette& palette();
    const drip::SmokeTheme& smokeTheme();

    // exclusions: games, launcher, ... (exclude_class / exclude_title regexes, partial match)
    bool excluded(const std::string& windowClass, const std::string& windowTitle);

    // per-app rules (plugin:drip:per_app), first match wins (types + parsers in rules.hpp)
    // nullptr if no rule matches
    const SAppRule* ruleFor(const std::string& windowClass, const std::string& windowTitle);

    // random pools (glitch entries only when glitchOptIn())
    const std::vector<SWeighted>& randomOpen();
    const std::vector<SWeighted>& randomClose();

    // Call when the config was reloaded so cached parses are rebuilt lazily.
    void onConfigReloaded();

    inline constexpr const char* DEFAULT_EXCLUDE_CLASS = "^(steam_app_.*|steam_proton|gamescope|.*\\.exe|hypr-search)$";
} DRIP_NS_END

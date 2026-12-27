#include "config.hpp"
#include "fx.hpp"
#include "rules.hpp"

#include <hyprland/src/config/values/types/BoolValue.hpp>
#include <hyprland/src/config/values/types/FloatValue.hpp>
#include <hyprland/src/config/values/types/IntValue.hpp>
#include <hyprland/src/config/values/types/StringValue.hpp>
#include <hyprland/src/debug/log/Logger.hpp>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cstdlib>

DRIP_NS_BEGIN namespace config {

    namespace {
        struct SValues {
            SP<Config::Values::CBoolValue>   enabled;
            SP<Config::Values::CStringValue> open, close, fire, randomOpen, randomClose, perApp, palette, smokeTheme, unravel, eclipse, silk, silkPoint, pour, pourSpots;
            SP<Config::Values::CFloatValue>  openDuration, closeDuration;
            SP<Config::Values::CBoolValue>   glitchOptIn;
            SP<Config::Values::CStringValue> excludeClass, excludeTitle;
            SP<Config::Values::CIntValue>    minSize, maxConcurrent;
            SP<Config::Values::CBoolValue>   blur;
            SP<Config::Values::CFloatValue>  neighborDelay;
            SP<Config::Values::CBoolValue>   sound;
            SP<Config::Values::CFloatValue>  soundVolume;
            SP<Config::Values::CStringValue> soundFile;
            SP<Config::Values::CBoolValue>   keepPopin, openFullscreen, refraction;
            SP<Config::Values::CFloatValue>  quality, shatterForce;
            SP<Config::Values::CBoolValue>   shatterReducedMotion;
            SP<Config::Values::CIntValue>    maxFps, debugPaceHz, combo;
            SP<Config::Values::CIntValue>    blurXray;
            SP<Config::Values::CBoolValue>   scanlines;
            SP<Config::Values::CFloatValue>  debugHold, debugSeed;
        } g_values;

        // compiled regex cache; recompiled when the source string changes
        struct SRegexCache {
            std::string source = "\x01<unset>";
            bool        valid  = false; // false = empty or failed to compile -> matches nothing
            std::regex  re;
        };
        SRegexCache g_classRe, g_titleRe;

        struct SRulesCache {
            std::string           source = "\x01<unset>";
            std::vector<SAppRule> rules;
        } g_rules;

        struct SWeightsCache {
            std::string            source = "\x01<unset>";
            bool                   optIn  = false;
            std::vector<SWeighted> list;
        } g_wOpen, g_wClose;

        struct SSelectionCache {
            std::optional<std::string> source;
            SEffectSelection selection;
        } g_openSelection, g_closeSelection;

        struct SPaletteCache {
            std::string source = "\x01<unset>";
            SPalette    pal;
        } g_palette;

        std::optional<std::string> g_fireSource;
        SFire g_fire;

        struct SSmokeThemeCache {
            std::string source;
            drip::SmokeTheme theme;
        } g_smokeTheme;

        constexpr const char* DEFAULT_RANDOM_OPEN  = "stardust:3 liquid:2 portal:2 glitch:1";
        constexpr const char* DEFAULT_RANDOM_CLOSE = "burn:3 scatter:2 glitch-out:1";
        constexpr const char* DEFAULT_PALETTE      = "#ff4545 #ff922b #ffdf44 #45da72 #38d9de #5185ff #b669ff";

        bool isEmptyStr(const std::string& s) {
            return s.empty() || s == "[[EMPTY]]";
        }

        bool matches(SRegexCache& cache, const std::string& source, const std::string& subject, const char* what) {
            if (source != cache.source) {
                cache.source = source;
                cache.valid  = false;
                if (!isEmptyStr(source)) {
                    try {
                        cache.re    = std::regex(source, std::regex::ECMAScript | std::regex::optimize);
                        cache.valid = true;
                    } catch (const std::regex_error& e) {
                        LOG(Log::ERR, "[hypr-drip] invalid plugin:drip:{} regex \"{}\": {} (nothing is excluded by it)", what, source, e.what());
                    }
                }
            }
            if (!cache.valid)
                return false;
            try {
                return std::regex_search(subject, cache.re);
            } catch (const std::exception& e) {
                LOG(Log::ERR, "[hypr-drip] regex match failed for \"{}\": {}", subject, e.what());
                return false;
            }
        }

        std::string strValue(const SP<Config::Values::CStringValue>& v, const char* def) {
            std::string s = v ? v->value() : std::string{def};
            return isEmptyStr(s) ? std::string{} : s;
        }

        float floatValue(const SP<Config::Values::CFloatValue>& v, float def, float lo, float hi) {
            float f = v ? v->value() : def;
            if (!std::isfinite(f))
                f = def;
            return std::clamp(f, lo, hi);
        }

    }

    bool registerValues(std::string& err) {
        using namespace Config::Values;
        auto& v        = g_values;
        v.enabled      = makeShared<CBoolValue>("plugin:drip:enabled", "window effects on/off (open and close)", true);
        v.open         = makeShared<CStringValue>("plugin:drip:open", "open effect: stardust liquid portal glitch spiral smoke daybreak silk pour weave shuffle random none or a pipe-delimited set", "stardust");
        v.close        = makeShared<CStringValue>("plugin:drip:close", "close effect: burn scatter glitch-out slime shatter unravel eclipse sleeve nightcap shuffle random none or a pipe-delimited set", "burn");
        v.fire         = makeShared<CStringValue>("plugin:drip:fire", "burn colors: inferno, spirit, hellfire, palette, rainbow, or 2–4 #RRGGBB stops", "inferno",
            SStringValueOptions{.validator = [](const std::string& value) -> std::expected<void, std::string> {
                if (const auto fire = parseFire(value))
                    fx::requestFire(fire->variant);
                return {};
            }});
        v.openDuration = makeShared<CFloatValue>("plugin:drip:open_duration", "open effect length in seconds (0 = the effect's own)", 0.F,
                                                 SFloatValueOptions{.min = 0.F, .max = 10.F});
        v.closeDuration = makeShared<CFloatValue>("plugin:drip:close_duration", "close effect length in seconds (0 = the effect's own; burn 1.8)", 0.F,
                                                  SFloatValueOptions{.min = 0.F, .max = 10.F});
        v.randomOpen  = makeShared<CStringValue>("plugin:drip:random_open", "weights for open = random, e.g. \"stardust:3 liquid:2 portal:2 glitch:1\"",
                                                DEFAULT_RANDOM_OPEN);
        v.randomClose = makeShared<CStringValue>("plugin:drip:random_close", "weights for close = random, e.g. \"burn:3 scatter:2 glitch-out:1\"",
                                                 DEFAULT_RANDOM_CLOSE);
        v.glitchOptIn = makeShared<CBoolValue>("plugin:drip:glitch_opt_in", "let random pick glitch / glitch-out (they look like breakage)", false);
        v.perApp      = makeShared<CStringValue>("plugin:drip:per_app", "per-app rules: \"<class regex | class:re | title:re> => open=<fx> close=<fx> duration=<s> | none ; ...\"",
                                                 "");
        v.palette      = makeShared<CStringValue>("plugin:drip:palette", "deck colors for stardust/portal/palette fire: 2-8 hex colors", DEFAULT_PALETTE);
        v.smokeTheme   = makeShared<CStringValue>("plugin:drip:smoke_theme", "Smoke deck colors: muted, surface, accent (#rrggbb)", "");
        v.excludeClass = makeShared<CStringValue>("plugin:drip:exclude_class", "regex: windows whose class matches get no effects (games, launcher...)",
                                                  DEFAULT_EXCLUDE_CLASS);
        v.excludeTitle = makeShared<CStringValue>("plugin:drip:exclude_title", "regex: windows whose title matches get no effects (empty = off)", "");
        v.minSize = makeShared<CIntValue>("plugin:drip:min_size", "windows smaller than this (logical px, either side) get no effects", 100, SIntValueOptions{.min = 0, .max = 100000});
        v.maxConcurrent = makeShared<CIntValue>("plugin:drip:max_concurrent", "max simultaneous effects per direction; more use Hyprland's animation", 4,
                                                SIntValueOptions{.min = 1, .max = 32});
        v.blur          = makeShared<CBoolValue>("plugin:drip:blur", "close effects: keep the window's background blur under the part not yet gone", true);
        v.neighborDelay = makeShared<CFloatValue>("plugin:drip:neighbor_delay", "close: seconds the neighbors take to slide into the freed space (0 = normal)", 0.8F,
                                                  SFloatValueOptions{.min = 0.F, .max = 3.F});
        v.sound       = makeShared<CBoolValue>("plugin:drip:sound", "play a sound when a window starts burning (needs plugin:drip:sound_file)", false);
        v.soundVolume = makeShared<CFloatValue>("plugin:drip:sound_volume", "sound volume (0..2)", 0.7F, SFloatValueOptions{.min = 0.F, .max = 2.F});
        v.soundFile   = makeShared<CStringValue>("plugin:drip:sound_file", "sound file for the burn (empty = ~/.local/share/hyprbro/drip/fwoosh.wav)", "");
        v.keepPopin   = makeShared<CBoolValue>("plugin:drip:keep_popin", "open effects play on top of Hyprland's windowsIn animation instead of replacing it", false);
        v.openFullscreen = makeShared<CBoolValue>("plugin:drip:open_fullscreen", "also play open effects for windows that open fullscreen", false);
        v.quality        = makeShared<CFloatValue>("plugin:drip:quality", "1 = full-send, 0.5 = chill (fewer particles, shorter)", 1.F, SFloatValueOptions{.min = 0.25F, .max = 1.F});
        v.refraction     = makeShared<CBoolValue>("plugin:drip:refraction", "liquid, spiral, and slime refract what is behind the window", true);
        v.maxFps         = makeShared<CIntValue>("plugin:drip:max_fps", "effects never step faster than this (0 = each monitor's refresh rate; chill = 30)", 0,
                                                 SIntValueOptions{.min = 0, .max = 500});
        v.blurXray       = makeShared<CIntValue>("plugin:drip:blur_xray",
                                                 "close effects: frosted background from the precomputed blur instead of a live blur per frame: 0 never, 1 when no other "
                                                 "tiled window shares the workspace (nothing can slide under it: same pixels), 2 every tiled window (neighbors sliding in "
                                                 "under the burn no longer show through the frost)",
                                                 1, SIntValueOptions{.min = 0, .max = 2});
        v.scanlines      = makeShared<CBoolValue>("plugin:drip:scanlines", "house-style CRT scanlines on portal's ring and glitch-out's power-off", true);
        v.debugPaceHz    = makeShared<CIntValue>("plugin:drip:debug_pace_hz", "test only: pace effects as if every monitor refreshed at this rate (0 = off)", 0,
                                                 SIntValueOptions{.min = 0, .max = 1000});
        v.debugHold      = makeShared<CFloatValue>("plugin:drip:debug_hold", "test only: freeze every effect at this progress, 0..1 (-1 = off)", -1.F,
                                                   SFloatValueOptions{.min = -1.F, .max = 1.F});
        v.shatterForce = makeShared<CFloatValue>("plugin:drip:shatter_force", "Shatter force from calm (0) to violent (1)", .5F,
                                               SFloatValueOptions{.min = 0.F, .max = 1.F});
        v.shatterReducedMotion = makeShared<CBoolValue>("plugin:drip:shatter_reduced_motion", "Shatter-only reduced-motion crossfade", false);
        v.combo          = makeShared<CIntValue>("plugin:drip:combo", "slime: number of cuts", 1, SIntValueOptions{.min = 1, .max = 3});
        v.unravel        = makeShared<CStringValue>("plugin:drip:unravel", "unravel: freestyle (every close comes undone another way) or plain", "freestyle");
        v.eclipse        = makeShared<CStringValue>("plugin:drip:eclipse", "eclipse and daybreak: changing (every one is different) or steady", "changing");
        v.silk           = makeShared<CStringValue>("plugin:drip:silk", "silk and sleeve: showtime (another trick every time) or sleight (one quiet pull)", "showtime");
        v.silkPoint      = makeShared<CStringValue>("plugin:drip:silk_point", "silk and sleeve: where the silk comes from and goes to, as \"x y\" on the deck's wallpaper, 0..1 (empty = by the window)", "");
        v.pour           = makeShared<CStringValue>("plugin:drip:pour", "pour and nightcap: freestyle (other folds every time) or neat", "freestyle");
        v.pourSpots      = makeShared<CStringValue>("plugin:drip:pour_spots", "pour and nightcap: from x y, to x y in each picture of the Deck, 0..1", "");
        v.debugSeed      = makeShared<CFloatValue>("plugin:drip:debug_seed", "test only: seed of new effects, 0..1 (-1 = random)", -1.F,
                                                   SFloatValueOptions{.min = -1.F, .max = 1.F});

        const SP<IValue> all[] = {v.enabled,      v.open,          v.close,         v.fire,        v.openDuration, v.closeDuration, v.randomOpen,
                                  v.randomClose,  v.glitchOptIn,   v.perApp,        v.palette,     v.smokeTheme,     v.excludeClass, v.excludeTitle,  v.minSize,
                                  v.maxConcurrent, v.blur,         v.neighborDelay, v.sound,       v.soundVolume,  v.soundFile,     v.keepPopin,
                                  v.openFullscreen, v.quality,     v.refraction,    v.maxFps,      v.blurXray,     v.debugPaceHz,   v.debugHold,
                                  v.debugSeed,     v.scanlines, v.combo, v.unravel, v.eclipse, v.silk, v.silkPoint, v.pour, v.pourSpots, v.shatterForce, v.shatterReducedMotion};
        for (const auto& val : all) {
            if (!HyprlandAPI::addConfigValueV2(PHANDLE, val)) {
                err = std::string("could not register config value ") + val->name();
                return false;
            }
        }
        return true;
    }

    void release() {
        g_values  = {};
        g_classRe = {};
        g_titleRe = {};
        g_rules   = {};
        g_wOpen   = {};
        g_wClose  = {};
        g_palette = {};
        g_smokeTheme = {};
        g_openSelection = {};
        g_closeSelection = {};
    }

    bool enabled() {
        return g_values.enabled && g_values.enabled->value();
    }

    const SEffectSelection& selection(bool open) {
        auto& cache = open ? g_openSelection : g_closeSelection;
        const auto fallback = open ? "stardust" : "burn";
        const auto source = strValue(open ? g_values.open : g_values.close, fallback);
        if (cache.source != source) {
            cache.source = source;
            auto parsed = parseSelection(source, open);
            if (!parsed) {
                LOG(Log::ERR, "[hypr-drip] invalid plugin:drip:{} selection \"{}\", using {}", open ? "open" : "close", source, fallback);
                parsed = parseSelection(fallback, open);
            }
            cache.selection = std::move(*parsed);
        }
        return cache.selection;
    }

    const SFire& fire() {
        const auto source = strValue(g_values.fire, "inferno");
        if (source != g_fireSource) {
            g_fireSource = source;
            const auto parsed = parseFire(source);
            if (!parsed)
                LOG(Log::ERR, "[hypr-drip] invalid plugin:drip:fire \"{}\", using inferno", source);
            g_fire = parsed.value_or(SFire{});
        }
        return g_fire;
    }

    float openDuration() {
        const float D = floatValue(g_values.openDuration, 0.F, 0.F, 10.F);
        return D <= 0.F ? 0.F : std::max(D, 0.15F);
    }

    float closeDuration() {
        const float D = floatValue(g_values.closeDuration, 0.F, 0.F, 10.F);
        return D <= 0.F ? 0.F : std::max(D, 0.15F);
    }

    bool glitchOptIn() {
        return g_values.glitchOptIn && g_values.glitchOptIn->value();
    }

    int minSize() {
        const auto v = g_values.minSize ? g_values.minSize->value() : 100;
        return (int)std::clamp<int64_t>(v, 0, 100000);
    }

    int maxConcurrent() {
        const auto v = g_values.maxConcurrent ? g_values.maxConcurrent->value() : 4;
        return (int)std::clamp<int64_t>(v, 1, 32);
    }

    bool blur() {
        return g_values.blur && g_values.blur->value();
    }

    float neighborDelay() {
        return floatValue(g_values.neighborDelay, 0.8F, 0.F, 3.F);
    }

    bool sound() {
        return g_values.sound && g_values.sound->value();
    }

    float soundVolume() {
        return floatValue(g_values.soundVolume, 0.7F, 0.F, 2.F);
    }

    std::string soundFile() {
        std::string f    = strValue(g_values.soundFile, "");
        const char* home = getenv("HOME");
        if (f.empty())
            f = std::string(home ? home : "") + "/.local/share/hyprbro/drip/fwoosh.wav";
        else if (f.starts_with("~/"))
            f = std::string(home ? home : "") + f.substr(1);
        return f;
    }

    bool keepPopin() {
        return g_values.keepPopin && g_values.keepPopin->value();
    }

    bool openFullscreen() {
        return g_values.openFullscreen && g_values.openFullscreen->value();
    }

    float quality() {
        return floatValue(g_values.quality, 1.F, 0.25F, 1.F);
    }

    int combo() {
        return g_values.combo ? std::clamp<int>(g_values.combo->value(), 1, 3) : 1;
    }

    bool steadyEclipse() {
        return strValue(g_values.eclipse, "changing") == "steady";
    }

    bool plainKnit() {
        return strValue(g_values.unravel, "freestyle") == "plain";
    }

    bool quietSilk() {
        return strValue(g_values.silk, "showtime") == "sleight";
    }

    std::optional<Vector2D> silkPoint(const Vector2D& screen) {
        const auto  TEXT = strValue(g_values.silkPoint, "");
        float       x = 0.F, y = 0.F;
        if (TEXT.empty() || std::sscanf(TEXT.c_str(), "%f %f", &x, &y) != 2 || !(x >= 0.F && x <= 1.F && y >= 0.F && y <= 1.F))
            return std::nullopt;
        // Deck pictures are 16:9 and cover the screen from the middle.
        const double PART = std::max(screen.x / 16.0, screen.y / 9.0);
        return Vector2D{std::clamp(screen.x / 2.0 + (x - 0.5) * 16.0 * PART, 24.0, std::max(24.0, screen.x - 24.0)),
                        std::clamp(screen.y / 2.0 + (y - 0.5) * 9.0 * PART, 24.0, std::max(24.0, screen.y - 24.0))};
    }

    bool neat() {
        return strValue(g_values.pour, "freestyle") == "neat";
    }

    std::string pourSpots() {
        return strValue(g_values.pourSpots, "");
    }

    bool refraction() {
        return !g_values.refraction || g_values.refraction->value();
    }

    int maxFps() {
        const auto v = g_values.maxFps ? g_values.maxFps->value() : 0;
        return (int)std::clamp<int64_t>(v, 0, 500);
    }

    bool scanlines() {
        return !g_values.scanlines || g_values.scanlines->value();
    }

    int blurXray() {
        const auto v = g_values.blurXray ? g_values.blurXray->value() : 1;
        return (int)std::clamp<int64_t>(v, 0, 2);
    }

    float shatterForce() {
        return floatValue(g_values.shatterForce, .5F, 0.F, 1.F);
    }

    bool shatterReducedMotion() {
        return g_values.shatterReducedMotion && g_values.shatterReducedMotion->value();
    }

    int debugPaceHz() {
        const auto v = g_values.debugPaceHz ? g_values.debugPaceHz->value() : 0;
        return (int)std::clamp<int64_t>(v, 0, 1000);
    }

    float debugHold() {
        const float h = floatValue(g_values.debugHold, -1.F, -1.F, 1.F);
        return h < 0.F ? -1.F : std::min(h, 0.999F); // never 1: a held effect must not finish
    }

    float debugSeed() {
        const float v = floatValue(g_values.debugSeed, -1.F, -1.F, 1.F);
        return v < 0.F ? -1.F : std::min(v, 0.99999F);
    }

    const SPalette& palette() {
        const std::string SRC = strValue(g_values.palette, DEFAULT_PALETTE);
        if (SRC != g_palette.source) {
            g_palette.source = SRC;
            if (!parsePalette(SRC.empty() ? DEFAULT_PALETTE : SRC, g_palette.pal)) {
                LOG(Log::ERR, "[hypr-drip] invalid plugin:drip:palette \"{}\" (need 2-8 hex colors), using the default", SRC);
                parsePalette(DEFAULT_PALETTE, g_palette.pal);
            }
        }
        return g_palette.pal;
    }

    const drip::SmokeTheme& smokeTheme() {
        const std::string source = strValue(g_values.smokeTheme, "");
        if (source != g_smokeTheme.source) {
            g_smokeTheme = {source, {}};
            if (!source.empty() && !drip::SmokeTheme::parse(source, g_smokeTheme.theme))
                LOG(Log::ERR, "[hypr-drip] invalid plugin:drip:smoke_theme, using Golden Era colors");
        }
        return g_smokeTheme.theme;
    }

    bool excluded(const std::string& windowClass, const std::string& windowTitle) {
        const std::string CLS   = g_values.excludeClass ? g_values.excludeClass->value() : std::string{DEFAULT_EXCLUDE_CLASS};
        const std::string TITLE = g_values.excludeTitle ? g_values.excludeTitle->value() : std::string{};
        return matches(g_classRe, CLS, windowClass, "exclude_class") || matches(g_titleRe, TITLE, windowTitle, "exclude_title");
    }

    const SAppRule* ruleFor(const std::string& windowClass, const std::string& windowTitle) {
        const std::string SRC = strValue(g_values.perApp, "");
        if (SRC != g_rules.source) {
            g_rules.source = SRC;
            std::string err;
            g_rules.rules = parseRules(SRC, err);
            if (!err.empty())
                LOG(Log::ERR, "[hypr-drip] plugin:drip:per_app: {}", err);
        }
        return matchRule(g_rules.rules, windowClass, windowTitle);
    }

    static const std::vector<SWeighted>& weights(SWeightsCache& c, const SP<Config::Values::CStringValue>& v, const char* def, bool open) {
        const std::string SRC   = strValue(v, def);
        const bool        OPTIN = glitchOptIn();
        if (SRC != c.source || OPTIN != c.optIn) {
            c.source = SRC;
            c.optIn  = OPTIN;
            std::string err;
            c.list = randomPool(SRC, def, open, OPTIN, err);
            if (!err.empty())
                LOG(Log::ERR, "[hypr-drip] plugin:drip:random_{}: {}", open ? "open" : "close", err);
        }
        return c.list;
    }

    const std::vector<SWeighted>& randomOpen() {
        return weights(g_wOpen, g_values.randomOpen, DEFAULT_RANDOM_OPEN, true);
    }

    const std::vector<SWeighted>& randomClose() {
        return weights(g_wClose, g_values.randomClose, DEFAULT_RANDOM_CLOSE, false);
    }

    void onConfigReloaded() {
        // force re-parsing on next use (cheap; also re-reports a still-invalid regex once per reload)
        g_classRe.source = "\x01<unset>";
        g_titleRe.source = "\x01<unset>";
        g_rules.source   = "\x01<unset>";
        g_wOpen.source   = "\x01<unset>";
        g_wClose.source  = "\x01<unset>";
        g_palette.source = "\x01<unset>";
    }
} DRIP_NS_END

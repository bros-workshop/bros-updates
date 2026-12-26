#include "config.hpp"
#include "turn.hpp"

#include <hyprland/src/animation/AnimationManager.hpp>
#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/config/shared/animation/AnimationTree.hpp>
#include <hyprland/src/config/values/types/BoolValue.hpp>
#include <hyprland/src/config/values/types/FloatValue.hpp>
#include <hyprland/src/config/values/types/IntValue.hpp>
#include <hyprland/src/config/values/types/StringValue.hpp>
#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprutils/animation/AnimationManager.hpp>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <optional>
#include <regex>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip::config {

    namespace {
        using namespace Config::Values;

        struct SValues {
            SP<CBoolValue>   enabled, edgeFlip;
            SP<CStringValue> faces, backdrop, bar, spring, palette, accent, accent2, bg, excludeLayers, dumpDir;
            SP<CFloatValue>  zoom, fov, glow, shine, reflection, flick, spinSpeed, timeout, swipeDistance, stiffness, damping, mass;
            SP<CIntValue>    maxFlick, debug, holdFingers, edgeFlipDelay;
            // round 2
            SP<CStringValue> flickMode, flickPreset, wallpapers, wallpaperFit, wallpaperLayers;
            SP<CFloatValue>  flickVelocity, flickProjection, holo, rays, raysMix, raysAmbient, wallpaperWait;
            SP<CBoolValue>   wrap, prism;
            // round 3
            SP<CBoolValue>   walls;
            SP<CStringValue> profile, settle;
            SP<CFloatValue>  springStiffness, springDamping;
        } g_v;

        // golden-era deck defaults (longboard/decks/golden-era)
        constexpr const char* DEFAULT_PALETTE = "#ff4545 #ff922b #ffdf44 #45da72 #38d9de #5185ff #b669ff";
        constexpr const char* DEFAULT_ACCENT  = "#38d9de";
        constexpr const char* DEFAULT_ACCENT2 = "#b669ff";
        constexpr const char* DEFAULT_BG      = "#0b0d12";
        constexpr const char* DEFAULT_EXCLUDE = "^(cursor-fluid|hyprbro-rain)$";
        // wallpaper clients' background layers (noctalia, hyprpaper, swww, swaybg, wpaperd, mpvpaper, waypaper...)
        constexpr const char* DEFAULT_WP_LAYERS = "^(noctalia-wallpaper.*|hyprpaper|swww.*|wallpaper.*|swaybg|wpaperd.*|mpvpaper.*|waypaper.*)$";

        struct SCache {
            std::string           paletteSrc = "\x01";
            std::array<SColor, 8> rainbow{};
            int                   rainbowCount = 0;
            std::string           excludeSrc   = "\x01";
            std::optional<std::regex> excludeRe;
            std::string           wpLayerSrc = "\x01";
            std::optional<std::regex> wpLayerRe;
            std::string           wallpaperSrc = "\x01";
            std::vector<SWallpaper> wallpapers;
        } g_cache;
        uint64_t g_wallpaperEpoch = 1; // bumped whenever the parsed `wallpapers` list changes (never reset)

        bool emptyStr(const std::string& s) {
            return s.empty() || s == "[[EMPTY]]";
        }

        std::string lower(std::string s) {
            std::ranges::transform(s, s.begin(), [](unsigned char c) { return std::tolower(c); });
            return s;
        }

        std::string str(const SP<CStringValue>& v, const char* def) {
            if (!v)
                return def;
            auto s = v->value();
            return emptyStr(s) ? std::string{def} : s;
        }

        double num(const SP<CFloatValue>& v, double def, double lo, double hi) {
            double x = v ? v->value() : def;
            if (!std::isfinite(x))
                x = def;
            return std::clamp(x, lo, hi);
        }

        // "#rrggbb", "rrggbb", "0xrrggbb", "rgb(rrggbb)", "rgba(rrggbbaa)"
        std::optional<SColor> parseColor(std::string s) {
            s = lower(s);
            if (s.starts_with("rgba(") && s.ends_with(")"))
                s = s.substr(5, s.size() - 6);
            else if (s.starts_with("rgb(") && s.ends_with(")"))
                s = s.substr(4, s.size() - 5);
            if (s.starts_with("#"))
                s = s.substr(1);
            else if (s.starts_with("0x"))
                s = s.substr(2);
            if (s.size() != 6 && s.size() != 8)
                return std::nullopt;
            for (char c : s)
                if (!std::isxdigit((unsigned char)c))
                    return std::nullopt;
            const auto V = std::stoul(s.substr(0, 6), nullptr, 16);
            return SColor{((V >> 16) & 0xff) / 255.F, ((V >> 8) & 0xff) / 255.F, (V & 0xff) / 255.F};
        }

        SColor colorOr(const SP<CStringValue>& v, const char* def) {
            if (auto c = parseColor(str(v, def)); c)
                return *c;
            return *parseColor(def);
        }

        void rebuildPalette() {
            const auto SRC = str(g_v.palette, DEFAULT_PALETTE);
            if (SRC == g_cache.paletteSrc)
                return;
            g_cache.paletteSrc   = SRC;
            g_cache.rainbowCount = 0;
            std::string tok;
            auto        flush = [&] {
                if (tok.empty())
                    return;
                if (auto c = parseColor(tok); c && g_cache.rainbowCount < 8)
                    g_cache.rainbow[g_cache.rainbowCount++] = *c;
                tok.clear();
            };
            for (char c : SRC) {
                if (c == ' ' || c == ',' || c == ';' || c == '\t')
                    flush();
                else
                    tok += c;
            }
            flush();
            if (g_cache.rainbowCount == 0) {
                g_cache.paletteSrc = "\x01";
                if (SRC != DEFAULT_PALETTE) {
                    logWarn(std::format("plugin:kickflip:palette \"{}\" has no valid colors, using the default", SRC));
                    // parse the default without caching the bad source as "good"
                    g_cache.rainbowCount = 0;
                    std::string d = DEFAULT_PALETTE, t;
                    for (char c : d + " ") {
                        if (c == ' ') {
                            if (auto col = parseColor(t); col && g_cache.rainbowCount < 8)
                                g_cache.rainbow[g_cache.rainbowCount++] = *col;
                            t.clear();
                        } else
                            t += c;
                    }
                }
            }
        }

        std::optional<SSpringParams> springFromCurveName(const std::string& curveName, const std::string& source) {
            std::string name = curveName;
            if (name.starts_with("spring:"))
                name = name.substr(7);
            if (name.empty() || !Animation::mgr())
                return std::nullopt;
            if (!Animation::mgr()->springExists(name))
                return std::nullopt;
            const auto S = Animation::mgr()->getSpring(name);
            if (!S)
                return std::nullopt;
            return SSpringParams{S->mass, S->stiffness, S->damping, std::format("{} spring \"{}\"", source, name)};
        }

        std::optional<SSpringParams> springOfLeaf(const std::string& leaf) {
            if (!Config::animationTree())
                return std::nullopt;
            const auto CFG = Config::animationTree()->getAnimationPropertyConfig(leaf);
            if (!CFG)
                return std::nullopt;
            const auto VALS = CFG->pValues.lock();
            const auto& BEZ = VALS ? VALS->internalBezier : CFG->internalBezier;
            if (!BEZ.starts_with("spring:"))
                return std::nullopt;
            return springFromCurveName(BEZ, std::format("animation \"{}\"", leaf));
        }
    }

    bool registerValues(std::string& err) {
        g_v.enabled  = makeShared<CBoolValue>("plugin:kickflip:enabled", "turn horizontal workspace switches into an outside cube", true);
        g_v.faces    = makeShared<CStringValue>("plugin:kickflip:faces", "live = re-render visible faces every frame, snapshot = one capture per face", "live");
        g_v.backdrop = makeShared<CStringValue>("plugin:kickflip:backdrop", "behind the cube: starfield | aurora | grid | wallpaper | solid", "starfield");
        g_v.bar      = makeShared<CStringValue>("plugin:kickflip:bar", "top layers (the bar): fixed = stay on screen, ride = turn with the faces", "fixed");
        g_v.spring   = makeShared<CStringValue>("plugin:kickflip:spring", "settle spring: auto (windowsIn/windows animation spring), or a hl.curve spring name", "auto");
        g_v.palette  = makeShared<CStringValue>("plugin:kickflip:palette", "edge glow gradient, 1-8 colors (#rrggbb, space separated)", DEFAULT_PALETTE);
        g_v.accent   = makeShared<CStringValue>("plugin:kickflip:accent", "backdrop color 1", DEFAULT_ACCENT);
        g_v.accent2  = makeShared<CStringValue>("plugin:kickflip:accent2", "backdrop color 2", DEFAULT_ACCENT2);
        g_v.bg       = makeShared<CStringValue>("plugin:kickflip:bg", "backdrop base color", DEFAULT_BG);
        g_v.excludeLayers =
            makeShared<CStringValue>("plugin:kickflip:exclude_layers", "regex: layer namespaces never drawn on faces (default: cursor plasma and live rain)", DEFAULT_EXCLUDE);
        g_v.dumpDir    = makeShared<CStringValue>("plugin:kickflip:debug_dump", "debug: directory to write every cube frame to as PPM (empty = off)", "");
        g_v.zoom       = makeShared<CFloatValue>("plugin:kickflip:zoom", "how far the view pulls back while turning (0 = not at all)", 1.F, SFloatValueOptions{.min = 0.F, .max = 3.F});
        g_v.fov        = makeShared<CFloatValue>("plugin:kickflip:fov", "vertical field of view, degrees", 40.F, SFloatValueOptions{.min = 10.F, .max = 100.F});
        g_v.glow       = makeShared<CFloatValue>("plugin:kickflip:edge_glow", "rainbow edge glow strength (0 = off)", 1.F, SFloatValueOptions{.min = 0.F, .max = 4.F});
        g_v.shine      = makeShared<CFloatValue>("plugin:kickflip:shine", "specular sweep strength (0 = off)", 1.F, SFloatValueOptions{.min = 0.F, .max = 4.F});
        g_v.reflection = makeShared<CFloatValue>("plugin:kickflip:reflection", "floor reflection strength (0 = off)", 1.F, SFloatValueOptions{.min = 0.F, .max = 2.F});
        g_v.flick      = makeShared<CFloatValue>("plugin:kickflip:flick", "how far a fast release carries (0 = settle on the nearest face)", 1.F, SFloatValueOptions{.min = 0.F, .max = 4.F});
        g_v.spinSpeed  = makeShared<CFloatValue>("plugin:kickflip:spin_speed", "time scale of the spring for keyboard spins (1 = exactly the windows' spring)", 1.F,
                                                 SFloatValueOptions{.min = 0.2F, .max = 3.F});
        g_v.timeout    = makeShared<CFloatValue>("plugin:kickflip:timeout", "watchdog: abort a transition after this many seconds", 4.F, SFloatValueOptions{.min = 1.F, .max = 30.F});
        g_v.swipeDistance =
            makeShared<CFloatValue>("plugin:kickflip:swipe_distance", "touchpad units per face (0 = gestures:workspace_swipe_distance)", 0.F, SFloatValueOptions{.min = 0.F, .max = 5000.F});
        g_v.stiffness = makeShared<CFloatValue>("plugin:kickflip:stiffness", "spring override (0 = from the curve)", 0.F, SFloatValueOptions{.min = 0.F, .max = 5000.F});
        g_v.damping   = makeShared<CFloatValue>("plugin:kickflip:damping", "spring override (0 = from the curve)", 0.F, SFloatValueOptions{.min = 0.F, .max = 1000.F});
        g_v.mass      = makeShared<CFloatValue>("plugin:kickflip:mass", "spring override (0 = from the curve)", 0.F, SFloatValueOptions{.min = 0.F, .max = 100.F});
        g_v.maxFlick  = makeShared<CIntValue>("plugin:kickflip:max_flick", "max faces a flick may carry", 3, SIntValueOptions{.min = 1, .max = 8});
        g_v.debug     = makeShared<CIntValue>("plugin:kickflip:debug", "debug logging (0 = off)", 0, SIntValueOptions{.min = 0, .max = 3});
        g_v.holdFingers = makeShared<CIntValue>("plugin:kickflip:hold_fingers", "swipes with this many fingers hold the cube out to spin it freely (0 = off)", 4,
                                                SIntValueOptions{.min = 0, .max = 5});
        // round 2
        g_v.flickMode     = makeShared<CStringValue>("plugin:kickflip:flick_mode", "one | momentum", "one");
        g_v.flickPreset   = makeShared<CStringValue>("plugin:kickflip:flick_preset", "current | calmer | calmest (empty = flick_velocity + flick_projection)", "");
        g_v.flickVelocity = makeShared<CFloatValue>("plugin:kickflip:flick_velocity", "faces/s a release needs before it may carry past the nearest face (k faces: k x; 0 = round 1)",
                                                    1.5F, SFloatValueOptions{.min = 0.F, .max = 20.F});
        g_v.flickProjection = makeShared<CFloatValue>("plugin:kickflip:flick_projection", "seconds a release is projected ahead", 0.12F, SFloatValueOptions{.min = 0.F, .max = 0.5F});
        g_v.wrap  = makeShared<CBoolValue>("plugin:kickflip:wrap", "infinite turning: past the last workspace the cube continues to the first (Hyprland's m+1 ring)", false);
        g_v.prism = makeShared<CBoolValue>("plugin:kickflip:prism", "with wrap and 2-6 workspaces: a true N-sided prism (360/N degrees per face)", false);
        g_v.holo  = makeShared<CFloatValue>("plugin:kickflip:holo", "holographic foil on turned faces (0 = off)", 0.7F, SFloatValueOptions{.min = 0.F, .max = 2.F});
        g_v.rays  = makeShared<CFloatValue>("plugin:kickflip:rays", "light bursting from the cube's edges (0 = off)", 0.7F, SFloatValueOptions{.min = 0.F, .max = 2.F});
        g_v.raysMix = makeShared<CFloatValue>("plugin:kickflip:rays_mix", "0 = soft neon bloom only, 1 = streaming light shafts only", 0.6F, SFloatValueOptions{.min = 0.F, .max = 1.F});
        g_v.raysAmbient = makeShared<CFloatValue>("plugin:kickflip:rays_ambient", "the light's slow movement while the cube is held still (0 = none, 1 = default)", 1.F,
                                                  SFloatValueOptions{.min = 0.F, .max = 2.F});
        g_v.wallpapers = makeShared<CStringValue>("plugin:kickflip:wallpapers",
                                                  "per-face wallpapers: image paths separated by ';' (1st = workspace 1, ...; '<id>=path' to pin one)", "");
        g_v.wallpaperFit = makeShared<CStringValue>("plugin:kickflip:wallpaper_fit", "cover | contain | stretch (match your wallpaper client)", "cover");
        g_v.wallpaperLayers =
            makeShared<CStringValue>("plugin:kickflip:wallpaper_layers", "regex: background layers a per-face wallpaper replaces on faces", DEFAULT_WP_LAYERS);
        g_v.wallpaperWait = makeShared<CFloatValue>("plugin:kickflip:wallpaper_wait", "s the settle may wait for the wallpaper client to show the new workspace's image",
                                                    0.4F, SFloatValueOptions{.min = 0.F, .max = 2.F});
        g_v.walls   = makeShared<CBoolValue>("plugin:kickflip:walls", "draw each workspace's own wallpaper natively (needs wallpapers; works with the cube off)", true);
        g_v.profile = makeShared<CStringValue>("plugin:kickflip:profile", "set by the HyprBro fragment: which deck / Send level / rig chose these values (shown by hyprctl kickflip)", "");
        g_v.settle  = makeShared<CStringValue>("plugin:kickflip:settle", "how the cube lands: tight (default) | soft | pop (the windows' springy pop)", "tight");
        g_v.springStiffness =
            makeShared<CFloatValue>("plugin:kickflip:spring_stiffness", "settle override: stiffness (0 = the preset's)", 0.F, SFloatValueOptions{.min = 0.F, .max = 5000.F});
        g_v.springDamping =
            makeShared<CFloatValue>("plugin:kickflip:spring_damping", "settle override: damping (0 = the preset's)", 0.F, SFloatValueOptions{.min = 0.F, .max = 1000.F});

        g_v.edgeFlip      = makeShared<CBoolValue>("plugin:kickflip:edge_flip", "carry a dragged window through an outer screen edge", true);
        g_v.edgeFlipDelay = makeShared<CIntValue>("plugin:kickflip:edge_flip_delay", "milliseconds to hold a dragged window at the edge", 450,
                                                SIntValueOptions{.min = 150, .max = 1500});

        const SP<IValue> ALL[] = {g_v.enabled,    g_v.faces,  g_v.backdrop, g_v.bar,     g_v.spring,        g_v.palette,   g_v.accent,   g_v.accent2,
                                  g_v.bg,         g_v.excludeLayers, g_v.dumpDir, g_v.zoom, g_v.fov,        g_v.glow,      g_v.shine,    g_v.reflection,
                                  g_v.flick,      g_v.spinSpeed, g_v.timeout, g_v.swipeDistance, g_v.stiffness, g_v.damping, g_v.mass, g_v.maxFlick, g_v.debug, g_v.holdFingers,
                                  g_v.flickMode, g_v.flickPreset, g_v.flickVelocity, g_v.flickProjection, g_v.wrap, g_v.prism, g_v.holo, g_v.rays, g_v.raysMix, g_v.raysAmbient, g_v.wallpapers, g_v.wallpaperFit,
                                  g_v.wallpaperLayers, g_v.wallpaperWait, g_v.walls, g_v.profile, g_v.settle, g_v.springStiffness, g_v.springDamping, g_v.edgeFlip, g_v.edgeFlipDelay};
        for (const auto& v : ALL) {
            if (!HyprlandAPI::addConfigValueV2(PHANDLE, v)) {
                err = std::string("could not register config value ") + v->name();
                return false;
            }
        }
        return true;
    }

    void release() {
        g_v     = {};
        g_cache = {};
    }

    void onConfigReloaded() {
        g_cache.paletteSrc   = "\x01";
        g_cache.excludeSrc   = "\x01";
        g_cache.wpLayerSrc   = "\x01";
        g_cache.wallpaperSrc = "\x01";
    }

    bool enabled() {
        return g_v.enabled && g_v.enabled->value();
    }

    bool edgeFlip() {
        return g_v.edgeFlip && g_v.edgeFlip->value();
    }

    int edgeFlipDelay() {
        return g_v.edgeFlipDelay ? std::clamp<int>(g_v.edgeFlipDelay->value(), 150, 1500) : 450;
    }

    eFaces faces() {
        const auto S = lower(str(g_v.faces, "live"));
        return S == "snapshot" || S == "snap" || S == "static" ? eFaces::SNAPSHOT : eFaces::LIVE;
    }

    eBackdrop backdrop() {
        const auto S = lower(str(g_v.backdrop, "starfield"));
        if (S == "aurora")
            return eBackdrop::AURORA;
        if (S == "grid" || S == "synthwave")
            return eBackdrop::GRID;
        if (S == "wallpaper" || S == "wallpaper-dimmed" || S == "dimmed")
            return eBackdrop::WALLPAPER;
        if (S == "solid" || S == "plain" || S == "black")
            return eBackdrop::SOLID;
        if (S == "embers" || S == "fire" || S == "hellfire")
            return eBackdrop::EMBERS;
        if (S == "rain" || S == "matrix" || S == "glyphs")
            return eBackdrop::RAIN;
        return eBackdrop::STARFIELD;
    }

    eBar bar() {
        const auto S = lower(str(g_v.bar, "fixed"));
        return S == "ride" || S == "face" || S == "rides" ? eBar::RIDE : eBar::FIXED;
    }

    double zoom() {
        return num(g_v.zoom, 1.0, 0.0, 3.0);
    }
    double fov() {
        return num(g_v.fov, 40.0, 10.0, 100.0);
    }
    double glow() {
        return num(g_v.glow, 1.0, 0.0, 4.0);
    }
    double shine() {
        return num(g_v.shine, 1.0, 0.0, 4.0);
    }
    double reflection() {
        return num(g_v.reflection, 1.0, 0.0, 2.0);
    }
    double flick() {
        return num(g_v.flick, 1.0, 0.0, 4.0);
    }
    double spinSpeed() {
        return num(g_v.spinSpeed, 1.0, 0.2, 3.0);
    }
    int maxFlick() {
        return g_v.maxFlick ? (int)std::clamp<int64_t>(g_v.maxFlick->value(), 1, 8) : 3;
    }
    double timeout() {
        return num(g_v.timeout, 4.0, 1.0, 30.0);
    }
    int holdFingers() {
        return g_v.holdFingers ? (int)std::clamp<int64_t>(g_v.holdFingers->value(), 0, 5) : 4;
    }
    int debug() {
        return g_v.debug ? (int)std::clamp<int64_t>(g_v.debug->value(), 0, 3) : 0;
    }
    std::string dumpDir() {
        return g_v.dumpDir ? (emptyStr(g_v.dumpDir->value()) ? std::string{} : g_v.dumpDir->value()) : std::string{};
    }

    double swipeDistance() {
        const double OWN = num(g_v.swipeDistance, 0.0, 0.0, 5000.0);
        if (OWN >= 1.0)
            return OWN;
        static auto PDIST = CConfigValue<Config::INTEGER>("gestures:workspace_swipe_distance");
        const double D    = PDIST.good() ? (double)*PDIST : 300.0;
        return std::clamp(D, 1.0, 100000.0);
    }

    SSpringParams spring() {
        SSpringParams p;
        const auto    NAME = lower(str(g_v.spring, "auto"));
        std::optional<SSpringParams> found;
        if (NAME == "auto" || NAME.empty()) {
            found = springOfLeaf("windowsIn");
            if (!found)
                found = springOfLeaf("windows");
            if (!found)
                found = springFromCurveName("pop", "curve");
        } else
            found = springFromCurveName(str(g_v.spring, "pop"), "curve");
        if (found)
            p = *found;
        // overrides
        if (const double S = num(g_v.stiffness, 0, 0, 5000); S > 0.5) {
            p.stiffness = S;
            p.source += " (stiffness override)";
        }
        if (const double D = num(g_v.damping, 0, 0, 1000); D > 0.5) {
            p.damping = D;
            p.source += " (damping override)";
        }
        if (const double M = num(g_v.mass, 0, 0, 100); M > 0.05) {
            p.mass = M;
            p.source += " (mass override)";
        }
        p.mass      = std::clamp(p.mass, 0.05, 100.0);
        p.stiffness = std::clamp(p.stiffness, 1.0, 5000.0);
        p.damping   = std::clamp(p.damping, 0.0, 1000.0);
        return p;
    }

    const std::array<SColor, 8>& rainbow(int& count) {
        rebuildPalette();
        count = std::max(1, g_cache.rainbowCount);
        return g_cache.rainbow;
    }

    SColor accent() {
        return colorOr(g_v.accent, DEFAULT_ACCENT);
    }
    SColor accent2() {
        return colorOr(g_v.accent2, DEFAULT_ACCENT2);
    }
    SColor bg() {
        return colorOr(g_v.bg, DEFAULT_BG);
    }

    bool excludedLayer(const std::string& ns) {
        // whatever the setting says: he is drawn once, in front of the cube (manager.cpp, renderOverlays)
        if (ns == turn::RIDER_LAYER)
            return true;
        const auto SRC = str(g_v.excludeLayers, DEFAULT_EXCLUDE);
        if (SRC != g_cache.excludeSrc) {
            g_cache.excludeSrc = SRC;
            g_cache.excludeRe.reset();
            try {
                g_cache.excludeRe = std::regex(SRC, std::regex::ECMAScript | std::regex::optimize);
            } catch (const std::regex_error& e) { logWarn(std::format("invalid plugin:kickflip:exclude_layers regex \"{}\": {}", SRC, e.what())); }
        }
        if (!g_cache.excludeRe)
            return false;
        try {
            return std::regex_search(ns, *g_cache.excludeRe);
        } catch (...) { return false; }
    }

    // ---------------------------------------------------------------------------------------- round 2

    bool momentumFlick() {
        return lower(str(g_v.flickMode, "one")) == "momentum";
    }

    physics::SFlickParams flickParams() {
        physics::SFlickParams p;
        p.maxFlick = maxFlick();
        if (!physics::flickPreset(lower(str(g_v.flickPreset, "")), p)) {
            p.minVel     = num(g_v.flickVelocity, 1.5, 0.0, 20.0);
            p.projection = num(g_v.flickProjection, 0.12, 0.0, 0.5);
        }
        p.projection *= flick(); // round-1 multiplier, still honored (1 = as configured)
        return p;
    }

    std::string flickPresetName() {
        physics::SFlickParams p;
        const auto            NAME = lower(str(g_v.flickPreset, ""));
        if (physics::flickPreset(NAME, p))
            return NAME;
        const double V = num(g_v.flickVelocity, 1.5, 0.0, 20.0), P = num(g_v.flickProjection, 0.12, 0.0, 0.5);
        for (const char* n : {"calmer", "current", "calmest"}) {
            physics::SFlickParams q;
            physics::flickPreset(n, q);
            if (std::abs(q.minVel - V) < 1e-3 && std::abs(q.projection - P) < 1e-3)
                return std::format("{} (by value)", n);
        }
        return "custom";
    }

    bool wrap() {
        return g_v.wrap && g_v.wrap->value();
    }
    bool prism() {
        return g_v.prism && g_v.prism->value();
    }
    double holo() {
        return num(g_v.holo, 0.7, 0.0, 2.0);
    }
    double rays() {
        return num(g_v.rays, 0.7, 0.0, 2.0);
    }
    double raysMix() {
        return num(g_v.raysMix, 0.6, 0.0, 1.0);
    }
    double raysAmbient() {
        return num(g_v.raysAmbient, 1.0, 0.0, 2.0);
    }

    const std::vector<SWallpaper>& wallpapers() {
        const auto SRC = str(g_v.wallpapers, "");
        if (SRC == g_cache.wallpaperSrc)
            return g_cache.wallpapers;
        g_cache.wallpaperSrc = SRC;
        const auto OLD = std::move(g_cache.wallpapers);
        g_cache.wallpapers.clear();
        // ';' or newline separated; an entry may be "<workspace id>=<path>"; '~/' expands to $HOME
        std::string tok;
        auto        flush = [&] {
            auto b = tok.find_first_not_of(" \t");
            auto e = tok.find_last_not_of(" \t");
            std::string t = b == std::string::npos ? std::string{} : tok.substr(b, e - b + 1);
            tok.clear();
            if (t.empty())
                return;
            SWallpaper w;
            if (const auto EQ = t.find('='); EQ != std::string::npos && EQ > 0 && std::all_of(t.begin(), t.begin() + (long)EQ, [](char c) { return std::isdigit((unsigned char)c); })) {
                w.workspace = std::stoll(t.substr(0, EQ));
                t           = t.substr(EQ + 1);
            }
            if (t.starts_with("~/")) {
                if (const char* H = std::getenv("HOME"); H && *H)
                    t = std::string{H} + t.substr(1);
            }
            w.path = t;
            if (!w.path.empty())
                g_cache.wallpapers.push_back(w);
        };
        for (char c : SRC) {
            if (c == ';' || c == '\n')
                flush();
            else
                tok += c;
        }
        flush();
        if (OLD.size() != g_cache.wallpapers.size() ||
            !std::equal(OLD.begin(), OLD.end(), g_cache.wallpapers.begin(), [](const SWallpaper& a, const SWallpaper& b) { return a.workspace == b.workspace && a.path == b.path; }))
            ++g_wallpaperEpoch;
        return g_cache.wallpapers;
    }

    uint64_t wallpapersEpoch() {
        wallpapers();
        return g_wallpaperEpoch;
    }

    std::string wallpaperFor(int64_t workspaceId) {
        const auto& L = wallpapers();
        if (L.empty() || workspaceId <= 0)
            return {};
        for (const auto& w : L)
            if (w.workspace == workspaceId)
                return w.path;
        // positional entries: 1st = workspace 1, 2nd = workspace 2, ... cycling for higher workspaces
        std::vector<const SWallpaper*> pos;
        for (const auto& w : L)
            if (w.workspace == 0)
                pos.push_back(&w);
        if (pos.empty())
            return {};
        return pos[(size_t)((workspaceId - 1) % (int64_t)pos.size())]->path;
    }

    eFit wallpaperFit() {
        const auto S = lower(str(g_v.wallpaperFit, "cover"));
        if (S == "contain" || S == "fit")
            return eFit::CONTAIN;
        if (S == "stretch" || S == "fill")
            return eFit::STRETCH;
        return eFit::COVER;
    }

    bool wallpaperLayer(const std::string& ns) {
        const auto SRC = str(g_v.wallpaperLayers, DEFAULT_WP_LAYERS);
        if (SRC != g_cache.wpLayerSrc) {
            g_cache.wpLayerSrc = SRC;
            try {
                g_cache.wpLayerRe = std::regex(SRC, std::regex::ECMAScript | std::regex::optimize);
            } catch (const std::exception& e) {
                logWarn(std::format("plugin:kickflip:wallpaper_layers is not a valid regex ({}), using the default", e.what()));
                g_cache.wpLayerRe = std::regex(DEFAULT_WP_LAYERS, std::regex::ECMAScript | std::regex::optimize);
            }
        }
        if (!g_cache.wpLayerRe)
            return false;
        try {
            return std::regex_search(ns, *g_cache.wpLayerRe);
        } catch (...) { return false; }
    }

    double wallpaperWait() {
        return num(g_v.wallpaperWait, 0.4, 0.0, 2.0);
    }

    bool walls() {
        return g_v.walls && g_v.walls->value();
    }
    std::string profile() {
        return str(g_v.profile, "");
    }

    SSettle settle() {
        SSettle out;
        out.name = lower(str(g_v.settle, "tight"));
        physics::SSettleParams p;
        if (out.name == "pop" || out.name == "windows" || !physics::settlePreset(out.name, p)) {
            if (out.name != "pop" && out.name != "windows")
                out.name = "tight";
            if (out.name == "tight") {
                physics::settlePreset("tight", p);
                out.spring   = p.spring;
                out.carryMax = p.carryMax;
                out.source   = "tight";
            } else {
                const auto SP = spring(); // the windows' spring (round 1/2 behavior), with its own overrides
                out.spring    = {SP.mass, SP.stiffness, SP.damping};
                out.carryMax  = 0.0;
                out.chainCritical = false; // pop is round 2 exactly, for A/B: chained flips ring as they did
                out.source    = "pop: " + SP.source;
            }
        } else {
            out.spring   = p.spring;
            out.carryMax = p.carryMax;
            out.source   = out.name;
        }
        if (const double K = num(g_v.springStiffness, 0, 0, 5000); K > 0.5)
            out.spring.stiffness = K, out.source += " +stiffness";
        if (const double D = num(g_v.springDamping, 0, 0, 1000); D > 0.05)
            out.spring.damping = D, out.source += " +damping";
        return out;
    }
}

#pragma GCC visibility pop

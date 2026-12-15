// Pure parsers for hypr-drip's string options (no Hyprland headers: unit-tested by tools/test_rules.cpp).
//   per_app      "<class regex | class:<re> | title:<re>> => open=<fx> close=<fx> duration=<s> | none ; ..."
//   random_*     "stardust:3 liquid:2 portal:2 glitch:1"
//   palette      "#ff4545 #ff922b ..." (2-8 colors; also rgb(...), 0x..., aarrggbb)
#pragma once

#include "../effect/Effects.hpp"

#include <optional>
#include <regex>
#include <string>
#include <vector>

namespace hyprdrip __attribute__((visibility("hidden"))) {
    namespace config {
        struct SPalette {
            int   n = 7;
            float rgb[8][3] = {};
        };

        struct SFire {
            int variant = 0; // GLSL variant; Rainbow and Deck colors share variant 3.
            bool rainbow = false;
            SPalette stops;
        };

        std::optional<SFire> parseFire(const std::string& src);

        struct SWeighted {
            drip::Kind kind;
            float      weight;
        };

        struct SEffectSelection {
            std::vector<SWeighted> pool; // empty = none, one = single, more = shuffle
            bool legacyRandom = false;  // use the existing random_* weights
        };

        struct SAppRule {
            std::string                     classSrc, titleSrc; // regex sources (empty = any)
            std::regex                      classRe, titleRe;
            bool                            none = false;
            std::optional<SEffectSelection> open, close;
            float                           openDuration = 0.F, closeDuration = 0.F;
        };

        // A single name, a pipe-delimited set, "shuffle", or the legacy "random" spelling.
        std::optional<SEffectSelection> parseSelection(const std::string& src, bool open);
        drip::Kind pickEffect(const std::vector<SWeighted>& pool, drip::Kind previous, double roll);

        // Errors are appended to err (one line each); bad entries are skipped, the rest is kept.
        std::vector<SAppRule>  parseRules(const std::string& src, std::string& err);
        std::vector<SWeighted> parseWeights(const std::string& src, bool open, std::string& err);
        bool                   parsePalette(const std::string& src, SPalette& out);
        // A `random` pool: parse src (falls back to fallbackSrc when nothing usable is left) and drop glitch
        // effects unless optIn: glitch is opt-in only, never picked by random without glitch_opt_in.
        std::vector<SWeighted> randomPool(const std::string& src, const std::string& fallbackSrc, bool open, bool optIn, std::string& err);
        // first matching rule or nullptr
        const SAppRule* matchRule(const std::vector<SAppRule>& rules, const std::string& windowClass, const std::string& windowTitle);
    }
    namespace rules {
        std::string              trim(const std::string& s);
        std::string              lower(std::string s);
        std::vector<std::string> splitAny(const std::string& s, const char* seps);
        bool                     parseSeconds(const std::string& s, float& out);
    }
}

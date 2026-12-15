// Unit tests for hypr-drip's pure option parsers (plugin/rules.cpp) and effect kinds (effect/Kinds.cpp).
// No Hyprland, no GL. Built + run by tools/run_tests.sh.
#include "../plugin/rules.hpp"

#include <cmath>
#include <cstdio>
#include <string>

using namespace hyprdrip::config;
using drip::Kind;

static int g_fail = 0, g_pass = 0;
#define CHECK(cond, what)                                                                                                                                                  \
    do {                                                                                                                                                                   \
        if (cond) {                                                                                                                                                        \
            g_pass++;                                                                                                                                                      \
        } else {                                                                                                                                                           \
            g_fail++;                                                                                                                                                      \
            std::printf("FAIL %s (%s:%d)\n", what, __FILE__, __LINE__);                                                                                                  \
        }                                                                                                                                                                  \
    } while (0)

static bool has(const std::vector<SWeighted>& l, Kind k) {
    for (const auto& w : l)
        if (w.kind == k)
            return true;
    return false;
}

int main() {
    // ---- kinds
    CHECK(drip::kindFromName("stardust") == Kind::STARDUST, "kind stardust");
    CHECK(drip::kindFromName("glitch-out") == Kind::GLITCH_OUT && drip::kindFromName("glitch_out") == Kind::GLITCH_OUT, "kind glitch-out aliases");
    CHECK(drip::kindFromName("spiral") == Kind::SPIRAL && drip::kindFromName("pebbles") == Kind::SPIRAL,
          "Spiral and the old Pebbles selector resolve to Spiral");
    CHECK(drip::kindFromName("smoke") == Kind::SMOKE && drip::kindFromName("ink") == Kind::SMOKE,
          "Smoke and the old Ink selector resolve to Smoke");
    CHECK(drip::kindFromName("shatter") == Kind::SHATTER && drip::kindFromName("slime") == Kind::SLIME,
          "Shatter and Slime are both available closing effects");
    drip::SmokeTheme smokeTheme;
    CHECK(drip::SmokeTheme::parse("#ff0000 #001100 #0000ff", smokeTheme)
              && smokeTheme.muted[0] == 1.f && smokeTheme.surface[1] == 17.f / 255.f && smokeTheme.accent[2] == 1.f,
          "Smoke theme parses the deck's muted, surface and accent colors");
    CHECK(!drip::SmokeTheme::parse("#ffffff #000000 #beige0", smokeTheme) && smokeTheme.muted[0] == 1.f,
          "an invalid Smoke theme preserves the prior colors");
    CHECK(drip::kindFromName("nope") == Kind::NONE, "unknown kind");
    CHECK(drip::isOpenKind(Kind::PORTAL) && !drip::isOpenKind(Kind::BURN), "open/close split");
    CHECK(drip::isGlitchKind(Kind::GLITCH) && drip::isGlitchKind(Kind::GLITCH_OUT) && !drip::isGlitchKind(Kind::STARDUST), "glitch kinds");
    CHECK(std::fabs(drip::defaultDuration(Kind::BURN) - 1.8F) < 1e-6, "burn keeps 1.8 s");
    for (int k = 0; k < drip::kKinds; k++) {
        float m[4];
        drip::effectMargins((Kind)k, 1100, 660, 1.5F, m);
        CHECK(m[0] >= 0 && m[1] >= 0 && m[2] >= 0 && m[3] >= 0, "margins non-negative");
    }

    // ---- per_app rules
    std::string err;
    auto        r = parseRules("kitty => open=portal ; title:^Picture-in-Picture$ => none ; firefox => close=scatter duration=1.2 ; foot => liquid", err);
    CHECK(err.empty(), "rules parse without errors");
    CHECK(r.size() == 4, "4 rules");
    const auto* k = matchRule(r, "kitty", "~");
    CHECK(k && k->open && k->open->pool.front().kind == Kind::PORTAL && !k->close, "kitty -> open portal only");
    const auto* pip = matchRule(r, "firefox", "Picture-in-Picture");
    CHECK(pip == matchRule(r, "x", "Picture-in-Picture") && pip && pip->none, "title rule wins first, none");
    const auto* ff = matchRule(r, "firefox", "Mozilla");
    CHECK(ff && ff->close && ff->close->pool.front().kind == Kind::SCATTER && std::fabs(ff->closeDuration - 1.2F) < 1e-5 && std::fabs(ff->openDuration - 1.2F) < 1e-5,
          "firefox close=scatter, duration both ways");
    const auto* ft = matchRule(r, "foot", "");
    CHECK(ft && ft->open && ft->open->pool.front().kind == Kind::LIQUID, "bare effect name goes to its direction");
    CHECK(matchRule(r, "thunar", "") == nullptr, "no match");

    err.clear();
    r = parseRules("kitty => open=burn ; ([ => none ; nope ; good => close=glitch-out", err);
    CHECK(!err.empty(), "errors reported");
    CHECK(r.size() == 1 && r[0].close && r[0].close->pool.front().kind == Kind::GLITCH_OUT, "bad rules skipped, the good one kept (explicit glitch-out = opt-in)");
    err.clear();
    r = parseRules("kitty => open=none close=none", err);
    CHECK(err.empty() && r.size() == 1 && r[0].open && r[0].open->pool.empty() && r[0].close->pool.empty(), "per-direction none");
    const auto safe = parseSelection("shuffle", true);
    const auto opted = parseSelection("portal|glitch|portal", true);
    CHECK(safe && safe->pool.size() == 3 && pickEffect(safe->pool, Kind::STARDUST, 0) == Kind::LIQUID,
          "implicit shuffle contains three safe open effects and skips the last effect");
    CHECK(opted && opted->pool.size() == 2 && pickEffect(opted->pool, Kind::PORTAL, 0.5) == Kind::GLITCH,
          "explicit pool deduplicates effects and can include glitch");
    CHECK(!parseSelection("glitch|scatter", true), "pool members must match the effect direction");
    CHECK(pickEffect(parseSelection("glitch-out", false)->pool, Kind::GLITCH_OUT, 0) == Kind::GLITCH_OUT,
          "single effect repeats");
    err.clear();
    r = parseRules("kitty => open=portal|glitch close=shuffle", err);
    CHECK(err.empty() && r.size() == 1 && r[0].open && r[0].open->pool.size() == 2 &&
          r[0].close && r[0].close->pool.size() == 2, "per-app overrides accept both forms of shuffle");

    err.clear();
    r = parseRules("", err);
    CHECK(r.empty() && err.empty(), "empty rules");

    // ---- random pools: glitch is opt-in only
    err.clear();
    auto pool = randomPool("stardust:3 glitch:5 portal:1", "stardust:3 liquid:2 portal:2 glitch:1", true, false, err);
    CHECK(has(pool, Kind::STARDUST) && has(pool, Kind::PORTAL) && !has(pool, Kind::GLITCH), "no glitch in random without opt-in");
    pool = randomPool("stardust:3 glitch:5 portal:1", "stardust:3", true, true, err);
    CHECK(has(pool, Kind::GLITCH), "glitch in random with opt-in");
    pool = randomPool("glitch:1", "stardust:3 liquid:2 portal:2 glitch:1", true, false, err);
    CHECK(!pool.empty() && !has(pool, Kind::GLITCH) && has(pool, Kind::LIQUID), "glitch-only pool without opt-in falls back to the default pool minus glitch");
    pool = randomPool("burn:3 scatter:2 glitch-out:1", "burn:3", false, false, err);
    CHECK(!has(pool, Kind::GLITCH_OUT) && has(pool, Kind::SCATTER), "close pool: no glitch-out without opt-in");
    err.clear();
    pool = randomPool("burn:3 stardust:1", "burn:3", false, false, err);
    CHECK(!err.empty() && pool.size() == 1, "open effect in a close pool is rejected");
    err.clear();
    pool = randomPool("stardust:0 portal:2", "stardust:1", true, false, err);
    CHECK(pool.size() == 1 && pool[0].kind == Kind::PORTAL, "zero weight dropped");

    // ---- palette
    SPalette p;
    CHECK(parsePalette("#ff4545 #ff922b #ffdf44 #45da72 #38d9de #5185ff #b669ff", p) && p.n == 7, "7-color palette");
    CHECK(std::fabs(p.rgb[0][0] - 1.F) < 1e-6 && std::fabs(p.rgb[0][1] - 0x45 / 255.F) < 1e-6, "palette values");
    CHECK(parsePalette("rgb(ff0000), 0x00ff00 ff0000ff", p) && p.n == 3 && p.rgb[2][0] < 0.01F && p.rgb[2][2] > 0.99F, "rgb()/0x/aarrggbb forms");
    CHECK(!parsePalette("#ff0000", p), "one color is not a palette");
    CHECK(!parsePalette("#ff0000 banana", p), "garbage refused");

    const auto rainbow = parseFire("rainbow");
    const auto deck = parseFire("palette");
    const auto custom = parseFire("#00E8FF #FF2BD6");
    CHECK(rainbow && rainbow->variant == 3 && rainbow->rainbow, "fixed Rainbow");
    CHECK(deck && deck->variant == 3 && !deck->rainbow, "deck palette keeps its own stops");
    CHECK(custom && custom->variant == 4 && custom->stops.n == 2 &&
          custom->stops.rgb[0][0] == 0.F && custom->stops.rgb[1][0] == 1.F, "custom core then edge");
    const auto four = parseFire("#000000 #222222 #bbbbbb #ffffff");
    CHECK(four && four->variant == 4 && four->stops.n == 4, "four stops");
    CHECK(!parseFire("#ff0000") && !parseFire("#ff0000 #ff0000ff") &&
          !parseFire("#000000 #222222 #bbbbbb #ffffff #888888"), "reject invalid custom stops");

    std::printf("%s: %d passed, %d failed\n", g_fail ? "RULES TEST FAILED" : "RULES TEST PASSED", g_pass, g_fail);
    return g_fail ? 1 : 0;
}

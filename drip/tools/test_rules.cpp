// Unit tests for hypr-drip's pure option parsers (plugin/rules.cpp) and effect kinds (effect/Kinds.cpp).
// No Hyprland, no GL. Built + run by tools/run_tests.sh.
#include "../effect/Eclipse.hpp"
#include "../effect/Weave.hpp"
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
    CHECK(drip::kindFromName("weave") == Kind::WEAVE && drip::isOpenKind(Kind::WEAVE) && !drip::isGlitchKind(Kind::WEAVE)
              && !parseSelection("weave", false), "Weave is available only for opening");
    CHECK(drip::kindFromName("unravel") == Kind::UNRAVEL && drip::isCloseKind(Kind::UNRAVEL) && !drip::isGlitchKind(Kind::UNRAVEL),
          "Unravel is a closing effect anyone can pick");
    CHECK(drip::kindFromName("eclipse") == Kind::ECLIPSE && drip::isCloseKind(Kind::ECLIPSE) && drip::kindFromName("daybreak") == Kind::DAYBREAK
              && drip::isOpenKind(Kind::DAYBREAK) && !drip::isGlitchKind(Kind::ECLIPSE) && !drip::isGlitchKind(Kind::DAYBREAK),
          "Eclipse closes, Daybreak opens, and anyone can pick them");
    CHECK(drip::kindFromName("silk") == Kind::SILK && drip::isOpenKind(Kind::SILK) && drip::kindFromName("sleeve") == Kind::SLEEVE && drip::isCloseKind(Kind::SLEEVE),
          "Silk opens and Sleeve closes");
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
    CHECK(drip::kindFromName("pour") == Kind::POUR && drip::isOpenKind(Kind::POUR) && drip::kindFromName("nightcap") == Kind::NIGHTCAP && drip::isCloseKind(Kind::NIGHTCAP),
          "Pour opens and Nightcap closes");
    CHECK(drip::defaultDuration(Kind::POUR, true) < drip::defaultDuration(Kind::POUR), "a neat pour is quicker");
    CHECK(drip::defaultDuration(Kind::UNRAVEL) <= 1.4F && std::fabs(drip::defaultDuration(Kind::UNRAVEL, true) - 1.1F) < 1e-6,
          "Unravel stays short, and the plain knit keeps its own 1.1 s");
    for (int k = 0; k < drip::kKinds; k++) {
        float m[4];
        drip::effectMargins((Kind)k, 1100, 660, 1.5F, m);
        CHECK(m[0] >= 0 && m[1] >= 0 && m[2] >= 0 && m[3] >= 0, "margins non-negative");
    }

    // ---- Unravel's plans
    {
        int  seen[int(drip::Way::COUNT)] = {}, corners = 0, moths = 0;
        bool sound = true, same = true;
        for (int i = 0; i < 2000; i++) {
            drip::FrameInput in;
            const float w = 180.F + 60.F * (i % 41), h = 130.F + 50.F * (i % 29);
            const float box[4] = {40, 60, w, h};
            std::copy(box, box + 4, in.box);
            in.fbSize[0] = 2700;
            in.fbSize[1] = 1700;
            in.scale     = 1.6F;
            in.seed      = (i + .5F) / 2000.F;
            in.caught    = i % 3 == 0;
            in.impact[0] = (i % 7) / 6.F;
            in.impact[1] = (i % 5) / 4.F;
            in.pulled    = i % 4 == 0;
            in.slashAngle = i * .1F;
            const auto v = drip::weave(in), again = drip::weave(in);
            same &= v.way == again.way && v.panel[0].exit[0] == again.panel[0].exit[0] && v.catchAt[1] == again.catchAt[1];
            seen[int(v.way)]++;
            moths += v.moth;
            corners |= 1 << ((v.panel[0].origin[0] > 40 + w / 2) + 2 * (v.panel[0].origin[1] > 60 + h / 2));
            float cloth = 0;
            for (int p = 0; p < v.panels; p++) {
                const auto& k = v.panel[p];
                cloth += std::fabs(k.along[0] + k.down[0]) * std::fabs(k.along[1] + k.down[1]);
                for (int c = 0; c < 2; c++) { // every corner of a panel is on the window
                    const float a = k.origin[c], b = k.origin[c] + k.along[c] + k.down[c];
                    sound &= std::min(a, b) > box[c] - .1F && std::max(a, b) < box[c] + box[c + 2] + .1F;
                }
                sound &= k.tempo[0] < k.tempo[1] && k.tempo[1] + k.tempo[3] < 1.F && k.knit[0] >= 1 && k.knit[1] >= 1;
            }
            sound &= std::fabs(cloth / (w * h) - 1.F) < .001F;
        }
        CHECK(same, "the same close is planned the same way in every frame");
        CHECK(sound, "the panels cover the window once and are all gone before the end");
        CHECK(corners == 15, "a thread can start at any corner");
        CHECK(std::all_of(std::begin(seen), std::end(seen), [](int n) { return n > 0; }), "every way comes up");
        CHECK(seen[int(drip::Way::WRITE)] <= 100 && moths > 20 && moths < 140, "the rare ones stay rare");
        CHECK(drip::wayOf(0.F) == drip::Way::ROWS && drip::wayOf(.99999F) == drip::Way::WRITE, "both ends of the draw are used");
    }

    // ---- Eclipse's plans
    {
        int  guests[int(drip::Guest::COUNT)] = {}, corners[4] = {};
        bool same = true, whole = true, gone = true, last = true, forward = true;
        for (int i = 0; i < 2000; i++) {
            drip::FrameInput in;
            const float w = 180.F + 60.F * (i % 41), h = 130.F + 50.F * (i % 29);
            const float box[4] = {40, 60, w, h};
            std::copy(box, box + 4, in.box);
            in.fbSize[0] = 2700;
            in.fbSize[1] = 1700;
            in.scale     = 1.6F;
            in.seed      = (i + .5F) / 2000.F;
            guests[int(drip::eclipseGuest(in.seed))]++;
            const int corner = drip::eclipseCorner(in.seed);
            corners[corner]++;
            const auto out = [&](const drip::Eclipse& e, int c) { // is this corner still in the light?
                const float x = c == 0 || c == 3 ? box[0] + w : box[0], y = c < 2 ? box[1] + h : box[1];
                return std::hypot(x - e.moon[0], y - e.moon[1]) > e.moon[2];
            };
            float before = -1.F;
            for (int k = 0; k <= 40; k++) {
                in.progress = k / 40.F;
                const auto e = drip::eclipse(in, false), again = drip::eclipse(in, false);
                same &= e.moon[0] == again.moon[0] && e.last[1] == again.last[1] && e.visit == again.visit;
                forward &= e.covered > before;
                before = e.covered;
                if (k == 0) for (int c = 0; c < 4; c++) whole &= out(e, c);
                if (e.covered >= 1.F) for (int c = 0; c < 4; c++) last &= c == corner || !out(e, c);
            }
            in.progress = 1.F;
            gone &= drip::eclipse(in, false).crown < .01F && drip::eclipse(in, false).flash < .01F;
            for (int c = 0; c < 4; c++) whole &= out(drip::eclipse(in, true), c);
        }
        CHECK(same && forward, "the same eclipse is planned the same way in every frame, and only goes forward");
        CHECK(whole, "the window is whole before the moon comes and after it leaves");
        CHECK(last, "when the last bead goes out, every other corner is already behind the moon");
        CHECK(gone, "no crown and no flash are left when the window is gone");
        CHECK(std::all_of(std::begin(guests), std::end(guests), [](int n) { return n > 0; }) && guests[int(drip::Guest::HARE)] < 180,
              "every guest turns up, the hare seldom");
        CHECK(std::all_of(std::begin(corners), std::end(corners), [](int n) { return n > 300; }), "the light can go out in any corner");
        CHECK(drip::eclipseGuest(drip::steadyEclipseSeed) == drip::Guest::NONE, "the steady eclipse has no guests");
        CHECK(drip::nearestCorner(.9F, .9F) == 0 && drip::nearestCorner(.1F, .9F) == 1 && drip::nearestCorner(.1F, .1F) == 2 && drip::nearestCorner(.9F, .1F) == 3,
              "the pointer names its own corner");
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
    r = parseRules("kitty => open=weave|silk close=unravel", err);
    CHECK(err.empty() && r.size() == 1 && r[0].open && has(r[0].open->pool, Kind::WEAVE) && r[0].close && has(r[0].close->pool, Kind::UNRAVEL),
          "an app can open with Weave and close with Unravel");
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

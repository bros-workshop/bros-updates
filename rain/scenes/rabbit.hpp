// SPDX-License-Identifier: MIT
// Abracadabro's rabbit. He watches the pointer, blinks, looks to his wand when a window comes or goes, and falls asleep
// when nobody is there. Each picture of the set has its own trick after a window vanished: in the first his floppy ear
// stands up, in the second he comes up out of the hat to see (and ducks when you reach for him), in the third he winks.
// When the Deck's own sparkles pass close by, the picture winks back: light runs off the rim of the hat, the wand answers,
// and something twinkles in his eye. His pictures are cut from the same renders as the wallpapers. Numbers in 3840 x 2160 pixels unless they say otherwise.
#pragma once
#include "../living.hpp"

struct RabbitScene : LivingScene {
    struct Cut {
        Sprite art;
        double x, y;  // where its top-left corner lies on the picture
    };
    struct Eyes {
        Cut left, right;
        double lx, ly, rx, ry; // the middle of each eye
        double midX() const { return (lx + rx) / 2; }
        double midY() const { return (ly + ry) / 2; }
        double swing, lift;  // how far they can look to the sides, and up or down
        double restX, restY; // where the picture has them looking, -1 to 1
    };
    static constexpr double TIP_X = 3418, TIP_Y = 852;            // the tip of the wand
    static constexpr double SUNK = 366, SUNK_X = -20, GONE = 640; // act two: how far below his highest he sits, and hides
    static constexpr double RIM_X = 2755.5, RIM_Y = 607.7, RIM_R = 931.4; // the opening of the hat

    // The bright edge of the opening, seen from its middle: how far out it lies, every 20 degrees from 20 above the right.
    static constexpr double LIP[] = {959, 966, 960, 948, 938, 932, 932.5, 932.5, 927.5, 914, 893, 871, 854};

    static constexpr double WINK = .55;                           // seconds

    const int panel;
    Eyes eyes;
    Cut face, empty, rabbit, flare;
    std::vector<Cut> ears;
    std::mt19937 rng;

    // What he is doing. Times count down in seconds.
    double lookX, lookY, wantX = 0, wantY = 0;   // -1 to 1
    double blink = 0, blinkIn = 3, wink = 0;     // 0 open, 1 shut
    double watching = 0;                         // eyes on the wand
    double alone = 0;                            // since anybody was there
    double drowse = 0;                           // 0 awake, 1 asleep
    double flash = 0, flashIn = -1;              // the wand
    double perk = 0, perkFor = 0, perkIn = -1;   // the ear, or his height in act two: 0 at rest, 1 all the way up
    double duck = 0, duckFor = 0;                // act two: down in the hat
    double tickle = 0;                           // since he was last poked
    double practiceIn = 0;                       // a small spark when he thinks nobody is looking
    double lastX = 0, lastY = 0;                 // the pointer
    bool seen = false, resting = false;

    // What the sparkles leave on the picture: a star on the rim, or one at the corner of an eye.
    struct Glint {
        double x, y, angle, size, life, age = 0;  // in picture pixels. The rim's own light bends along it at this angle
        bool rim;
    };
    std::vector<Glint> glints;
    bool sparkles = false;
    double rimIn = 0, wandIn = 0, eyeIn = 0;      // seconds until each may answer again

    // What is on screen now, rounded, and what the parts draw from.
    enum What { FACE, EYE_LEFT, EYE_RIGHT, EAR, EMPTY, BODY, FLARE, GLINT };
    struct Shown {
        What what;
        double x = 0, y = 0, open = 1, amount = 1;
        size_t glint = 0;
    };
    std::vector<Shown> shown;

    double pick(double lo, double hi) { return std::uniform_real_distribution<double>(lo, hi)(rng); }

    RabbitScene(int w, int h, const LivingLook &look) : LivingScene(w, h), panel(std::clamp(look.panel, 1, 3)), rng(look.seed + 77) {
        auto cut = [&](const std::string &name, double x, double y, double drawnAt = 1) { return Cut{load(look.art + "/" + name + ".png", drawnAt), x, y}; };
        auto light = [&](const std::string &name, double x, double y, double drawnAt = 1) {
            Cut c = cut(name, x, y, drawnAt);
            for (auto &p : c.art.pixels)
                p &= 0xffffff;
            return c;
        };
        flare = light("flare", 2942, 414, 2);
        if (panel == 1) {
            face = cut("face-1", 2252, 914, 2);
            eyes = {light("eye-1-left", 2339, 1007), light("eye-1-right", 2426, 1005), 2545, 1207, 2705.4, 1207.6, 30, 23, -.35, -.5};
            for (int i = 1; i <= 7; ++i)
                ears.push_back(cut("ear-" + std::to_string(i), 2212, 252, 2));
        } else if (panel == 2) {
            empty = cut("empty", 2202, 806, 2);
            rabbit = cut("rabbit", 2274, 452, 2);
            eyes = {light("eye-2-left", 2292, 1130, 2), light("eye-2-right", 2416, 1120, 2), 2532, 1367, 2688, 1367, 30, 23, 0, 0};
        } else {
            face = cut("face-3", 2070, 964, 2);
            eyes = {light("eye-3-left", 2151, 1037), light("eye-3-right", 2279, 1047), 2407, 1279, 2619, 1333.4, 40, 31, -.35, -1.17};
        }
        lookX = wantX = eyes.restX, lookY = wantY = eyes.restY;
        practiceIn = pick(40, 80);
    }

    bool watchesPointer() const override { return true; }

    void lookAt(double x, double y) {
        // Quick to follow what is near, and never further than his eyes go.
        const double cx = artX(eyes.midX()), cy = artY(eyes.midY()), dx = (x - cx) / artScale, dy = (y - cy) / artScale;
        const double far = std::hypot(dx, dy) + 1, k = std::min(1., far / 840);
        wantX = dx / far * k, wantY = -dy / far * k;
    }
    static double lip(double angle) {
        const double at = std::clamp(angle / (M_PI / 9) + 1, 0., 11.999);
        return LIP[int(at)] + (LIP[int(at) + 1] - LIP[int(at)]) * (at - int(at));
    }
    void trail(const std::string &effect) override { sparkles = effect == "sparkles"; }
    // The sparkles went from (x0, y0) to (x1, y1), in picture pixels. Light finds what they passed.
    void passed(double x0, double y0, double x1, double y1) {
        const int looks = std::clamp(int(std::hypot(x1 - x0, y1 - y0) / 110) + 1, 1, 12);
        for (int i = 1; i <= looks; ++i) {
            const double x = x0 + (x1 - x0) * i / looks, y = y0 + (y1 - y0) * i / looks;
            const double out = std::hypot(x - RIM_X, y - RIM_Y);
            double angle = std::atan2(y - RIM_Y, x - RIM_X);
            if (angle < -M_PI / 2)
                angle += 2 * M_PI;
            if (rimIn <= 0 && glints.size() < 5 && angle > -.6 && angle < 3.95 && std::abs(out - lip(angle)) < 210) {
                angle += pick(-.09, .09);
                const double near = 1 - std::abs(out - lip(angle)) / 420;
                glints.push_back({RIM_X + std::cos(angle) * lip(angle), RIM_Y + std::sin(angle) * lip(angle), angle, pick(54, 96) * near, pick(.38, .6), 0, true});
                rimIn = pick(.07, .2);
            }
            if (wandIn <= 0 && std::hypot(x - TIP_X, y - TIP_Y) < 300)
                flash = std::max(flash, .6), wandIn = pick(2.4, 4.5);
            const bool up = panel != 2 || (perk > .9 && duck <= 0);
            if (eyeIn <= 0 && up && std::hypot(x - eyes.midX(), y - eyes.midY()) < 520) {
                const bool left = rng() % 2;
                glints.push_back({(left ? eyes.lx - 26 : eyes.rx + 26), (left ? eyes.ly : eyes.ry) - 50, 0, pick(70, 94), .6, 0, false});
                eyeIn = pick(3, 7);
            }
        }
    }
    void pointer(double x, double y) override {
        resting = false;
        if (sparkles && seen && alone < 1) {
            auto px = [&](double v) { return (v - w / 2.) / artScale + 1920; };
            auto py = [&](double v) { return (v - h / 2.) / artScale + 1080; };
            passed(px(lastX), py(lastY), px(x), py(y));
        }
        seen = true, lastX = x, lastY = y;
        alone = 0;
        practiceIn = pick(40, 80);
        if (watching <= 0)
            lookAt(x, y);
        const double ax = (x - w / 2.) / artScale + 1920, ay = (y - h / 2.) / artScale + 1080;
        if (tickle > 0)
            return;
        if (panel == 2) {
            // Nobody catches a rabbit that is still in the hat.
            if (ax > 2280 && ax < 2860 && ay > 780 - 330 * perk && ay < 1290)
                duckFor = pick(1.6, 2.6), perkFor = 0, perkIn = duckFor + 1.2, tickle = 7;
        } else if (std::hypot(ax - eyes.midX(), ay - eyes.midY()) < (panel == 1 ? 210 : 270))
            blink = std::max(blink, .01), blinkIn = .22, wink = panel == 3 ? WINK : 0, tickle = 4;
    }
    void window(bool opened, double, double, double, double) override {
        resting = false;
        alone = 0;
        lookAt(artX(TIP_X), artY(TIP_Y));
        if (opened)
            flash = 1.15, watching = .9;
        else
            // The last of the silk reaches the wand just before the window is gone.
            flashIn = .85, watching = 1.7, perkIn = 1.25;
    }
    void covered() override { resting = true; }

    double step(double dt, std::vector<Part> &parts) override {
        const bool slept = dt > .5;
        const double t = std::min(dt, .1), quick = 1 / 30.;
        auto toward = [&](double &v, double goal, double perSecond) { v += std::clamp(goal - v, -perSecond * t, perSecond * t); };
        auto ease = [&](double &v, double goal, double rate) { v += (goal - v) * (1 - std::exp(-rate * t)); if (std::abs(goal - v) < .012) v = goal; };

        // Everything that waits goes on waiting while the program sleeps.
        auto count = [&](double &v) { const bool was = v > 0; v = std::max(0., v - dt); return was && v == 0; };
        alone += dt;
        count(tickle), count(rimIn), count(wandIn), count(eyeIn);
        for (auto &g : glints)
            g.age += t;
        glints.erase(std::remove_if(glints.begin(), glints.end(), [&](const Glint &g) { return resting || g.age >= g.life; }), glints.end());
        flash = flash > .02 ? flash * std::exp((resting ? -9 : -4) * std::min(t, quick)) : 0;
        if (resting)
            flashIn = perkIn = -1, perkFor = duckFor = watching = wink = 0;
        if (flashIn >= 0 && (flashIn -= dt) < 0)
            flash = 1.15;
        if (perkIn >= 0 && (perkIn -= dt) < 0) {
            if (panel == 3)
                wink = WINK, blinkIn = 3;
            else
                perkFor = panel == 2 ? pick(2.4, 3.4) : 1.0;
        }
        if (count(watching)) {
            if (panel == 2)
                wantX = -.5, wantY = -.7;   // then he looks at you
            else if (seen)
                lookAt(lastX, lastY);
            else
                wantX = eyes.restX, wantY = eyes.restY;
        }
        count(perkFor);
        count(duckFor);

        // He practices when he thinks nobody is looking.
        const bool asleep = alone > 95;
        if (!asleep && !resting && alone > 15 && (practiceIn -= dt) < 0)
            practiceIn = pick(40, 80), flash = .34, watching = .8, lookAt(artX(TIP_X), artY(TIP_Y));

        const bool drowsy = asleep && !resting && panel != 2;
        if (slept && !drowsy && drowse > 0)
            blinkIn = .3;
        toward(drowse, drowsy ? 1 : 0, drowsy ? .8 : 7);
        if (resting)
            blink = 0, blinkIn = 3, wantX = eyes.restX, wantY = eyes.restY;
        else if (blink > 0) {
            blink += t / .17;
            if (blink >= 1)
                blink = 0;
        } else if (!drowsy && (blinkIn -= dt) <= 0)
            blink = .01, blinkIn = rng() % 5 ? pick(2.6, 7.5) : .28;   // now and then twice in a row
        if (alone > 25 && watching <= 0)
            wantX = eyes.restX, wantY = eyes.restY;
        ease(lookX, wantX, resting ? 9 : 13);
        ease(lookY, wantY, resting ? 9 : 13);
        toward(wink, 0, 1);

        double due = NOTHING_DUE;
        const auto until = [&](double seconds) { due = std::min(due, std::max(seconds, 1 / 60.)); };
        shown.clear();
        auto shut = [](double b) { return b <= 0 ? 0. : std::pow(std::sin(M_PI * std::min(b, 1.)), .7); };
        const double lid = std::max(shut(blink), drowse), left = std::max(lid, wink > 0 ? std::min(1., 2.4 * std::sin(M_PI * wink / WINK)) : 0.);
        // Whole pixels: a smaller step is not seen, and each one would be another picture for the screen.
        const double ex = std::round((lookX - eyes.restX) * eyes.swing * artScale), ey = -std::round((lookY - eyes.restY) * eyes.lift * artScale);

        if (panel == 2) {
            // Up out of the hat, or down into it. He starts and lands softly.
            ease(perk, perkFor > 0 && duckFor <= 0 ? 1 : 0, perkFor > 0 ? 9 : 5);
            ease(duck, duckFor > 0 ? 1 : 0, duckFor > 0 ? 16 : resting ? 6 : 3);
            const double down = SUNK * (1 - perk) + (GONE - SUNK) * duck;
            if (perk > 0 || duck > 0) {
                const double y = std::round(down * artScale * 4) / 4, x = std::round(SUNK_X * (1 - perk) * artScale * 4) / 4;
                shown.push_back({EMPTY});
                shown.push_back({BODY, x, y});
                if (perk > .3) {
                    shown.push_back({EYE_LEFT, x + ex, y + ey, 1 - std::round(left * 24) / 24});
                    shown.push_back({EYE_RIGHT, x + ex, y + ey, 1 - std::round(lid * 24) / 24});
                    if (lid > 0 || left > 0)
                        until(quick);
                    else
                        until(blinkIn);
                }
                const bool moves = perk != (perkFor > 0 && duckFor <= 0 ? 1 : 0) || duck != (duckFor > 0 ? 1 : 0) || lookX != wantX || lookY != wantY;
                until(moves ? quick : std::min(perkFor > 0 ? perkFor : 9, duckFor > 0 ? duckFor : 9));
            }
        } else {
            if (ex != 0 || ey != 0 || lid > 0 || left > 0) {
                shown.push_back({FACE});
                shown.push_back({EYE_LEFT, ex, ey, 1 - std::round(left * 24) / 24});
                shown.push_back({EYE_RIGHT, ex, ey, 1 - std::round(lid * 24) / 24});
            }
            if (blink > 0 || wink > 0 || (drowse > 0 && drowse < 1))
                until(quick);
            else if (lookX != wantX || lookY != wantY)
                until(1 / 20.);
            else if (!drowsy && !resting)
                until(blinkIn);
            if (panel == 1) {
                // Up at once, down like something soft: it falls past its fold and comes back.
                if (perkFor > 0)
                    toward(perk, 1, 6.5);
                else if (perk > 0)
                    toward(perk, 0, perk > .35 ? 3 : 1.3);
                if (perk > 0) {
                    const double f = std::round(earAt() * 8) / 8;
                    if (f != 0)
                        shown.push_back({EAR, 0, 0, 1, f});
                    until(perk < 1 || perkFor <= 0 ? quick : perkFor);
                }
            }
        }
        const double glow = std::round(std::min(flash, 1.) * 40) / 40;
        if (glow > 0)
            shown.push_back({FLARE, 0, 0, 1, glow});
        for (size_t i = 0; i < glints.size(); ++i) {
            // Up at once, one more flash on the way out, and gone.
            const double at = glints[i].age / glints[i].life, up = std::min(1., (glints[i].age + .02) / .05);
            const double much = std::round(up * std::pow(std::cos(at * M_PI * 1.5), 2) * (1 - .35 * at) * 16) / 16;
            if (much > 0)
                shown.push_back({GLINT, glints[i].x, glints[i].y, 1, much, i});
        }
        if (flash > 0)
            until(quick);
        else if (!glints.empty())
            until(1 / 20.);  // On the same beat as his eyes, so both make one picture.
        if (watching > 0)
            until(watching);
        if (flashIn >= 0)
            until(flashIn);
        if (perkIn >= 0)
            until(perkIn);
        if (!asleep && !resting) {
            until(95.5 - alone);
            if (alone < 25)
                until(25.1 - alone);
            until(std::max(practiceIn, 15 - alone));
        }

        for (const auto &s : shown)
            parts.push_back({box(s), look(s)});
        return due;
    }

    // The ear's pictures, all cut to one shape: 0 to 5 are folded to upright, 6 has dropped too far. Below 0 is on the way to 6.
    double earAt() const {
        if (perkFor > 0 || perk > .35)
            return 1 + 5 * std::clamp((perk - (perkFor > 0 ? 0 : .35)) / (perkFor > 0 ? 1 : .65), 0., 1.);
        return -std::sin(M_PI * std::clamp(perk / .35, 0., 1.));
    }

    const Cut &cutOf(What what) const {
        switch (what) {
        case FACE: return face;
        case EYE_LEFT: return eyes.left;
        case EYE_RIGHT: return eyes.right;
        case EMPTY: return empty;
        case BODY: return rabbit;
        default: return flare;
        }
    }
    Rect box(const Shown &s) const {
        if (s.what == GLINT) {
            const Glint &g = glints[s.glint];
            const double reach = (g.rim ? std::max(g.size, 158.) : g.size) * artScale + 2;
            return {int(artX(g.x) - reach), int(artY(g.y) - reach), int(2 * reach) + 2, int(2 * reach) + 2};
        }
        if (s.what == EAR)   // one box for all of them
            return {int(artX(ears[0].x)), int(artY(ears[0].y)), ears[0].art.w + 2, ears[0].art.h + 2};
        const Cut &c = cutOf(s.what);
        return {int(std::floor(artX(c.x) + s.x)), int(std::floor(artY(c.y) + s.y)), c.art.w + 2, c.art.h + 2};
    }
    static uint64_t look(const Shown &s) {
        return uint64_t(s.what) | uint64_t(std::lround(s.x * 4) & 0xfff) << 4 | uint64_t(std::lround(s.y * 4) & 0x3fff) << 16 |
            uint64_t(std::lround(s.open * 24)) << 30 | uint64_t(std::lround((s.amount + 2) * 40)) << 36;
    }

    void paint(size_t part, Canvas &to) override {
        const Shown &s = shown[partOf(part)];
        if (s.what == GLINT)
            return star(to, glints[s.glint], s.amount);
        if (s.what == EAR) {
            // Between two pictures of the ear, the next one shows through.
            auto put = [&](int i, double much) { to.sprite(ears[i].art, artX(ears[i].x), artY(ears[i].y), much); };
            if (s.amount < 0)
                put(6, -s.amount);
            else if (s.amount < 1)
                put(0, s.amount);
            else {
                const int i = std::min(5, int(s.amount) - 1);
                const double f = s.amount - 1 - i;
                put(i, 1);
                if (f > 0 && i < 5)
                    put(i + 1, f);
            }
            return;
        }
        const Cut &c = cutOf(s.what);
        const double x = artX(c.x) + s.x, y = artY(c.y) + s.y;
        const bool eye = s.what == EYE_LEFT || s.what == EYE_RIGHT;
        const double middle = artY(s.what == EYE_LEFT ? eyes.ly : eyes.ry) + s.y;
        // Act two: he is behind the brim, so only what the opening shows of him is drawn.
        const double cx = artX(RIM_X), cy = artY(RIM_Y), rim = RIM_R * artScale;
        const bool behind = s.what == BODY || (eye && panel == 2);
        auto inside = [&](double px, double py) { return behind ? std::clamp(rim - std::hypot(px - cx, py - cy) + .5, 0., 1.) : 1.; };
        if (eye && s.open < 1) {
            // Its glow goes first, so what is left last is a short bright line.
            const double at = artX(s.what == EYE_LEFT ? eyes.lx : eyes.rx) + s.x, half = eyes.swing * artScale;
            squeezed(to, c.art, x, y, s.open, middle, [&](double px, double py) {
                return inside(px, py) * (s.open + (1 - s.open) * std::clamp(2 - std::abs(px - at) / half, 0., 1.));
            });
        } else if (behind)
            squeezed(to, c.art, x, y, 1, middle, inside);
        else
            to.sprite(c.art, x, y, s.amount);
    }

  private:
    // Parts that lie outside the screen are left out of the painter's list, in order.
    size_t partOf(size_t part) const {
        for (size_t i = 0; i < shown.size(); ++i) {
            const Rect on = overlap(box(shown[i]), {0, 0, w, h});
            if (on.w * on.h != 0 && part-- == 0)
                return i;
        }
        return 0;
    }
    // A white star with thin points, sharp to the pixel, as the sparkles have them. On the rim its light runs along the edge.
    void star(Canvas &to, const Glint &g, double much) const {
        const double cx = std::floor(artX(g.x)) + .5, cy = std::floor(artY(g.y)) + .5, size = std::max(1.5, g.size * artScale * (.3 + .7 * much));
        const double wide = std::max(.7, size * .1), bright = std::min(1., much * 2);
        const double nx = std::cos(g.angle), ny = std::sin(g.angle), run = 150 * artScale, edge = 6.5 * artScale, metal = 38 * artScale, round = 13 * artScale;
        const double r0 = lip(g.angle) * artScale, bend = (lip(g.angle + .05) - lip(g.angle - .05)) * artScale / .1 / r0;
        for (int py = to.clip.y; py < to.clip.y + to.clip.h; ++py)
            for (int px = to.clip.x; px < to.clip.x + to.clip.w; ++px) {
                const double dx = px + .5 - cx, dy = py + .5 - cy, ax = std::abs(dx), ay = std::abs(dy);
                if (const double along = dy * nx - dx * ny; g.rim && std::abs(along) < run) {
                    // How far outside the edge: it curves away to both sides.
                    const double out = dx * nx + dy * ny + along * along / (2 * r0) - bend * along;
                    if (out > -3 * edge - 1 && out < metal + 3 * round) {
                        const double fall = (1 - std::abs(along) / run) * (1 - std::abs(along) / run) * much, on = out / (edge + .6), off = (out - metal) / round;
                        const double glow = fall * (.9 * std::exp(-on * on) + .42 * std::exp(-off * off));
                        if (glow > .004)
                            to.blend(px, py, 0, int(255 * glow), int(248 * glow), int(232 * glow));
                    }
                }
                if (std::min(ax, ay) > wide + 1 || std::max(ax, ay) > size + 1)
                    continue;
                auto point = [&](double along, double across, double length) {
                    const double k = std::max(0., 1 - along / length), half = wide * k * k;
                    return std::clamp(half + .5 - across, 0., 1.) * std::min(1., half * 2.4);
                };
                const double ink = std::max({point(ay, ax, size), point(ax, ay, size * .66), std::clamp(wide + .4 - std::hypot(dx, dy), 0., 1.)}) * bright;
                if (const int a = int(ink * 255 + .5))
                    to.blend(px, py, a, a, a, a);
            }
    }
    // An eye closing: its picture pressed flat around its middle line, a bright slit last of all.
    template <class Mask> void squeezed(Canvas &to, const Sprite &s, double x, double y, double open, double middle, Mask mask) const {
        const double k = std::max(open, .07);
        const int x0 = std::max(to.clip.x, int(x)), x1 = std::min(to.clip.x + to.clip.w, int(x) + s.w + 1);
        const int y0 = std::max(to.clip.y, int(y)), y1 = std::min(to.clip.y + to.clip.h, int(y) + s.h + 1);
        const double bright = open < .07 ? std::max(0., open / .07) * .8 : 1;
        if (bright <= 0)
            return;
        for (int py = y0; py < y1; ++py) {
            const double sy = middle - y + (py + .5 - middle) / k - .5, fy = sy - std::floor(sy);
            const int iy = int(std::floor(sy));
            for (int px = x0; px < x1; ++px) {
                const double sx = px - x, fx = sx - std::floor(sx);
                const int ix = int(std::floor(sx));
                const uint32_t a = s.at(ix, iy), b = s.at(ix + 1, iy), c = s.at(ix, iy + 1), d = s.at(ix + 1, iy + 1);
                if (!(a | b | c | d))
                    continue;
                const double m = mask(px + .5, py + .5) * bright;
                if (m <= 0)
                    continue;
                auto mix = [&](int shift) {
                    return int((((a >> shift & 255) * (1 - fx) + (b >> shift & 255) * fx) * (1 - fy) + ((c >> shift & 255) * (1 - fx) + (d >> shift & 255) * fx) * fy) * m + .5);
                };
                to.blend(px, py, mix(24), mix(16), mix(8), mix(0));
            }
        }
    }
};

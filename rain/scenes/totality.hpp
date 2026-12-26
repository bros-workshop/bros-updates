// SPDX-License-Identifier: MIT
// Totality's three pictures, alive. Nothing here is painted anew: the Deck's own picture is bent a little, in one place at a
// time, so what moves is the engraving itself.
//
//   a breeze    Now and then a breath goes through one wing of the crown (panel 1), over the light on the water (2) or
//               through the leaves (3), and dies down again. In between nothing is drawn.
//   the pointer The field lines bow around it, the way iron filings bow around a magnet, and close behind it.
//   a pulse     When a window closes, its last light goes home: the bead flares and a ring runs out along the crown.
//   a black hole (the Deck's mouse effect) The sea rises toward it and shines gold below it (2), the leaves lean in and the
//               crescents go dark around it (3). The crown's own answer (1) is drawn by the effect. When it stands in the
//               middle of the sun, that is one eclipse inside another: a pulse.
//   the hare    Look into the black sun long enough and there is a hare in it. It comes sooner to a pointer that waits there.
#pragma once
#include "../living.hpp"
#include <array>
#include <cstdio>
#include <dlfcn.h>
#include <emmintrin.h>
#include <random>

struct TotalityScene : LivingScene {
    static constexpr int TILE = 64, STEP = 16, SIDE = TILE / STEP + 1;
    struct Bend { float x, y, gain, there; };  // how far the picture is pulled here, how much brighter it is, how much of it shows
    struct Wind { double x, y, wide, tall, age = 0, life = 0, turn = 0, power = 0, time = 0; };

    const int panel, across, down;
    const double unit;  // one pixel of a 1080-line screen
    std::vector<uint32_t> still;
    std::vector<uint8_t> drawn, gold;  // how much there is to see in each tile, and how much of it is gold
    Sprite hare;
    std::mt19937 dice;
    Wind wind;
    double clock = 0, nextWind, nextHare, calm = 1, goal = 1;
    double px = 0, py = 0, tx = 0, ty = 0, pull = 0, moved = -9, waited = 0;
    double pulse = -1, ringX = 0, ringY = 0, shown = -1;
    uint64_t turn = 0, gust = 0;
    std::vector<Part> bands;
    std::vector<Rect> windows;
    bool hareDrawn = false;
    bool hole = false, inside = false;             // a black hole follows the pointer; it stands in the sun
    double hx = 0, hy = 0, near = 0, tide = 0;     // where it is, how much of it is there, and how far the picture gave way
    double sx = 0, sy = 0, st = 0;                 // the same, as the picture shows it now
    uint64_t shift = 0;                            // goes up when the picture has to bend another way

    TotalityScene(int width, int height, const LivingLook &look)
        : LivingScene(width, height), panel(look.panel), across((width + TILE - 1) / TILE), down((height + TILE - 1) / TILE), unit(2 * artScale), dice(look.seed ^ 0x707) {
        static const char *const names[] = {"wallpaper.jpg", "wallpaper-2.jpg", "wallpaper-3.jpg"};
        read(look.art + "/../../../longboard/decks/totality/" + names[std::clamp(panel, 1, 3) - 1]);
        drawn.assign(size_t(across) * down, 0), gold = drawn;
        std::vector<uint8_t> least(drawn.size(), 255);
        for (int y = 0; y < h; ++y)
            for (int x = 0; x < w; ++x) {
                const size_t t = size_t(y / TILE) * across + x / TILE;
                const uint32_t p = still[size_t(y) * w + x];
                const int red = p >> 16 & 255;
                least[t] = std::min<int>(least[t], red), drawn[t] = std::max<int>(drawn[t], red), gold[t] = std::max<int>(gold[t], red - int(p & 255));
            }
        for (size_t t = 0; t < drawn.size(); ++t)
            drawn[t] -= least[t];
        if (panel == 1)
            hare = load(look.art + "/hare.png");
        nextWind = draw(2, 6), nextHare = draw(45, 110);
    }

    double draw(double a, double b) { return a + (b - a) * (dice() % 100000 / 1e5); }
    static double ease(double a, double b, double x) { x = std::clamp((x - a) / (b - a), 0., 1.); return x * x * (3 - 2 * x); }
    // Spots on the picture, in heights of it, from its left edge.
    double spotX(double x) const { return artX(x * 2160); }
    double spotY(double y) const { return artY(y * 2160); }
    double sunX() const { return spotX(panel == 1 ? 1.13 : 1.02); }
    double sunY() const { return spotY(panel == 1 ? .485 : .405); }
    double sunR() const { return (panel == 1 ? .172 : .098) * 2160 * artScale; }

    bool sun(double &x, double &y, double &r) const override {
        x = sunX(), y = sunY(), r = sunR();
        return panel != 3;
    }
    void trail(const std::string &effect) override { hole = effect == "blackhole"; }
    bool watchesLights() const override { return hole; }
    void lights(const std::vector<AirLight> &now) override {
        near = 0;
        if (hole && !now.empty())
            hx = now[0].x, hy = now[0].y, near = now[0].glow;
        const bool in = near > .5 && panel != 3 && std::hypot(hx - sunX(), hy - sunY()) < .5 * sunR();
        if (in && !inside && pulse == -1)
            pulse = 1e-3, ringX = sunX(), ringY = sunY();
        inside = in;
    }
    bool watchesPointer() const override { return true; }
    void pointer(double x, double y) override {
        for (const auto &r : windows)
            if (x >= r.x && y >= r.y && x < r.x + r.w && y < r.y + r.h)
                return;  // over a window: the picture below it stays as it is
        if (pull < .02)
            px = x, py = y;
        tx = x, ty = y, moved = clock, waited = 0, goal = 1;
    }
    void window(bool opened, double x, double y, double width, double height) override {
        const Rect r{int(x), int(y), int(width), int(height)};
        goal = 1;
        if (opened) {
            windows.push_back(r);
            return;
        }
        windows.erase(std::remove_if(windows.begin(), windows.end(), [&](const Rect &o) { return std::abs(o.x - r.x) < 3 && std::abs(o.y - r.y) < 3; }), windows.end());
        pulse = -.90;  // the last bead of the window goes out about now
        ringX = panel == 3 ? x + width / 2 : sunX(), ringY = panel == 3 ? y + height / 2 : sunY();
    }
    void covered() override { goal = 0; }

    void blow() {
        wind = {};
        wind.life = draw(5.5, 8), wind.power = draw(.6, 1) * (dice() % 2 ? 1 : -1);
        if (panel == 1) {  // one wing, or one of the plumes
            static const std::array<std::array<double, 2>, 6> ways{{{-1.62, 3.5}, {1.40, 3.2}, {-1.15, 3.4}, {.62, 2.9}, {2.75, 2.8}, {-2.55, 2.9}}};
            const auto &to = ways[dice() % ways.size()];
            wind.turn = to[0] + draw(-.15, .15), wind.wide = to[1];
        } else if (panel == 2) {
            wind.x = spotX(1.02), wind.y = spotY(.86), wind.wide = 330 * unit, wind.tall = 190 * unit;
        } else {
            wind.x = spotX(draw(.30, .85)), wind.y = spotY(draw(.35, .72)), wind.wide = 330 * unit, wind.tall = 230 * unit;
        }
    }

    // What happens at one spot of the screen now.
    Bend at(double x, double y, bool windy = true, bool quick = true) const {
        double bx = 0, by = 0, gain = 0;
        if (windy && wind.life > 0) {
            const double u = wind.time / wind.life, breath = std::sin(M_PI * u), swing = breath * breath * std::sin(2 * M_PI * u * 1.25) * wind.power * calm;
            if (panel == 1) {
                const double dx = x - sunX(), dy = y - sunY(), r = std::hypot(dx, dy) / sunR(), way = std::atan2(dx, -dy);
                const double off = std::remainder(way - wind.turn, 2 * M_PI), open = ease(1.03, 1.9, r) * ease(1.5 + wind.wide, 2.2, r);
                // the light at the edge of the moon stays put, the far end of a streamer goes furthest
                const double k = swing * std::exp(-off * off / .22) * open * (17 * unit) * std::sin(2.1 - .55 * r + 1.2 * u) / std::max(r, 1.) / sunR();
                bx = -dy * k, by = dx * k;
            } else {
                const double dx = (x - wind.x) / wind.wide, dy = (y - wind.y) / wind.tall, here = ease(1, .35, std::hypot(dx, dy)) * swing;
                if (panel == 2) {
                    const double deep = std::max(0., (y - spotY(.665)) / (400 * unit));
                    bx = here * 15 * unit * std::sin(y / (13 * unit) - wind.time * 1.9) * deep;
                    by = here * 8 * unit * std::sin(x / (60 * unit) + y / (30 * unit) + wind.time * 1.5) * deep;
                } else {
                    bx = here * 13 * unit * (.7 + .5 * std::sin(x / (90 * unit) + wind.time * 1.1));
                    by = here * 5 * unit * std::sin(x / (70 * unit) - y / (120 * unit) + wind.time * 1.4);
                }
            }
        }
        if (quick && pull > 0) {
            const double dx = x - px, dy = y - py, near = (dx * dx + dy * dy) / (128 * 128 * unit * unit);
            if (near < 1) {
                double k = pull * calm * .42 * (1 - near) * (1 - near) * (1 - near);
                if (panel == 1)  // the moon itself is not iron
                    k *= ease(1.0, 1.12, std::hypot(x - sunX(), y - sunY()) / sunR());
                bx += dx * k, by += dy * k;
            }
        }
        if (quick && st > 0 && panel == 2) {
            // the moon pulls the water up: a hill of it that follows, and the light of the crown on its slope
            const double sea = spotY(.6545), dx = (x - sx) / (170 * unit), high = ease(700 * unit, 40 * unit, sea - sy) * ease(-260 * unit, 0, sea - sy);
            const double lift = 40 * unit * st * calm * high * std::exp(-dx * dx), deep = y - (sea - lift);
            if (lift > .05) {
                by -= lift * (deep > 0 ? ease(330 * unit, 0, deep) : ease(-95 * unit, 0, deep));
                gain += 1.5 * st * calm * high * std::exp(-dx * dx * 3) * ease(0, 70 * unit, deep) * ease(420 * unit, 60 * unit, deep);
            }
        }
        if (quick && st > 0 && panel == 3) {
            const double dx = x - sx, dy = y - sy, far = std::hypot(dx, dy) / unit;
            if (far < 330) {
                const double k = -.17 * st * calm * ease(330, 60, far) * ease(20, 90, far);
                bx += dx * k, by += dy * k;
                gain -= .88 * st * calm * ease(250, 50, far);
            }
        }
        if (quick && pulse > 0) {
            const double r = std::hypot(x - ringX, y - ringY) / (185 * unit), far = 1 + 5.2 * std::pow(pulse, .8), wide = .35 + 1.1 * pulse, d = (r - far) / wide;
            gain = 1.7 * ease(0, .12, pulse) * ease(2.1, .5, pulse) * std::exp(-d * d) * calm;
            if (panel == 2)  // only the water answers
                gain *= ease(.658, .672, (y - spotY(0)) / (2160 * artScale));
            if (panel == 1) {
                const double beadX = x - (sunX() - .731 * sunR()), beadY = y - (sunY() - .682 * sunR());
                gain += 2.2 * ease(0, .10, pulse) * ease(1.3, .15, pulse) * std::exp(-(beadX * beadX + beadY * beadY) / (2600 * unit * unit)) * calm;
            }
        }
        return {float(bx), float(by), float(gain), float(ease(.03, .45, std::hypot(bx, by)))};
    }

    double step(double dt, std::vector<Part> &parts) override {
        dt = std::clamp(dt, 0., 20.);
        clock += dt, ++turn;
        calm = goal > calm ? std::min(goal, calm + dt / .4) : std::max(goal, calm - dt / .6);
        if (calm <= 0) {
            wind = {}, pull = tide = 0, pulse = shown = -1;
            nextWind = clock + draw(3, 7);
            return NOTHING_DUE;
        }
        double due = goal > 0 ? 60 : 1 / 30.;
        bool fast = false, slow = false;
        if (wind.life > 0 && (wind.age += std::min(dt, .2)) >= wind.life)
            wind = {}, nextWind = clock + draw(8, 22);
        if (wind.life <= 0 && clock >= nextWind && goal > 0)
            blow();
        slow = wind.life > 0;
        const double big = std::max(1., h / 1440.);  // four times the pixels, half as often
        if (wind.age - wind.time > .9 * big / 10 || calm < 1)
            wind.time = wind.age, ++gust;
        if (!slow)
            due = std::min(due, nextWind - clock);

        const double idle = clock - moved, want = idle < .25 && !hole ? 1 : 0;
        pull += (want - pull) * (1 - std::exp(-std::min(dt, .1) / (want ? .16 : .34)));
        px += (tx - px) * (1 - std::exp(-std::min(dt, .1) / .07)), py += (ty - py) * (1 - std::exp(-std::min(dt, .1) / .07));
        if (pull < .015 && !want)
            pull = 0;
        tide += (near - tide) * (1 - std::exp(-std::min(dt, .1) / .22));
        if (near <= 0 && tide < .02)
            tide = 0;
        fast = pull > 0;
        bool waiting = false;  // the hole stands still, and the picture with it
        if (tide > 0 && panel > 1) {
            waiting = std::hypot(hx - sx, hy - sy) < .5 && std::abs(near - tide) < .01 && std::abs(tide - st) < .01;
            if (!waiting)
                sx = hx, sy = hy, st = tide, fast = true;
        } else
            st = 0;

        if (pulse > -1) {
            pulse = pulse < 0 ? std::min(pulse + dt, 1e-3) : pulse + std::min(dt, .1);
            if (pulse > 2.1)
                pulse = -1;
            if (pulse > -1 && pulse <= 0)
                due = std::min(due, std::max(1 / 60., -pulse));
            fast |= pulse > 0;
        }
        shift += fast;
        if (waiting)
            due = std::min(due, .25);

        if (panel == 1 && shown < 0 && goal > 0) {
            const bool looking = moved > 0 && std::hypot(tx - sunX(), ty - sunY()) < .85 * sunR() && idle > .3;
            if (looking && nextHare - clock > 4 && waited == 0)
                nextHare = std::max(clock + 3.5, nextHare - 240), waited = 1;
            due = std::min(due, std::max(1 / 60., nextHare - clock));
            if (clock >= nextHare)
                shown = 0, nextHare = clock + draw(240, 560);
        } else if (shown >= 0 && (shown += std::min(dt, .2) / 1.25) > 2.95)
            shown = -1;

        // The spots that move now, joined into a few wide bands. The breeze has its own slow count, so a spot that only
        // sways is not painted again because the pointer moves elsewhere.
        bands.clear();
        if (fast || slow || waiting)
            for (int row = 0; row < down; ++row) {
                int kind = 0, from = 0;
                for (int col = 0; col <= across; ++col) {
                    const size_t t = size_t(row) * across + col;
                    int now = 0;
                    if (col < across && drawn[t] >= 16)  // plain night looks the same bent
                        for (int i = 0; i < 5 && now < 2; ++i) {
                            const double x = (col + (i == 4 ? .5 : i & 1)) * TILE, y = (row + (i == 4 ? .5 : i >> 1)) * TILE;
                            if (fast || waiting)
                                if (const Bend b = at(x, y, false); b.there > 0 || (std::abs(b.gain) > .03 && gold[t] > (b.gain > 0 ? 24 : 6)))
                                    now = 2;
                            if (!now && slow && at(x, y, true, false).there > 0)
                                now = 1;
                        }
                    if (now == kind)
                        continue;
                    if (kind) {
                        const Rect r{from * TILE, row * TILE, std::min(col * TILE, w) - from * TILE, std::min(TILE, h - row * TILE)};
                        const uint64_t look = kind == 2 ? shift << 1 | 1 : gust << 1;
                        auto above = std::find_if(bands.begin(), bands.end(), [&](const Part &p) { return p.look == look && p.box.x == r.x && p.box.w == r.w && p.box.y + p.box.h == r.y; });
                        if (above != bands.end())
                            above->box.h += r.h;
                        else
                            bands.push_back({r, look});
                    }
                    kind = now, from = col;
                }
            }
        parts = bands;
        hareDrawn = shown > 0 && calm > 0;
        if (hareDrawn)
            parts.push_back({{int(hareX()), int(hareY()), hare.w + 1, hare.h + 1}, turn});
        if (fast)
            return (pull > 0 ? 1 / 30. : 1 / 24.) * big;
        if (shown >= 0)
            return 1 / 20.;
        return slow ? std::min(big / 10., due) : std::max(due, 1 / 60.);
    }

    double hareX() const { return std::floor(sunX() - hare.w * .5 + 4 * unit); }
    double hareY() const { return std::floor(sunY() - hare.h * .5 + 6 * unit); }

    void paint(size_t part, Canvas &to) override {
        if (part >= bands.size())
            return paintHare(to);
        const Rect all = to.clip;
        for (int y = all.y / TILE * TILE; y < all.y + all.h; y += TILE)
            for (int x = all.x / TILE * TILE; x < all.x + all.w; x += TILE)
                paintTile({x, y, TILE, TILE}, overlap(all, {x, y, TILE, TILE}), to);
    }

    void paintTile(const Rect &box, const Rect &clip, Canvas &to) const {
        Bend grid[SIDE][SIDE];
        float most = 0;
        for (int j = 0; j < SIDE; ++j)
            for (int i = 0; i < SIDE; ++i) {
                grid[j][i] = at(box.x + i * STEP, box.y + j * STEP);
                most = std::max({most, grid[j][i].there, std::abs(grid[j][i].gain)});
            }
        if (most <= 0)
            return;
        // Inside a cell everything changes evenly from corner to corner, so it is counted along in 1/65536.
        struct Side { int at, down, end, more; };  // the left edge of the cell and how it changes per row, then the right one
        for (int j = (clip.y - box.y) / STEP; j < SIDE - 1; ++j)
            for (int i = (clip.x - box.x) / STEP; i < SIDE - 1; ++i) {
                const Bend &a = grid[j][i], &b = grid[j][i + 1], &c = grid[j + 1][i], &d = grid[j + 1][i + 1];
                const bool lit = std::abs(a.gain) + std::abs(b.gain) + std::abs(c.gain) + std::abs(d.gain) > 0;
                if (!lit && a.there + b.there + c.there + d.there <= 0)
                    continue;
                const int left = box.x + i * STEP, top = box.y + j * STEP;
                const int x0 = std::max(left, clip.x), x1 = std::min(left + STEP, clip.x + clip.w), y0 = std::max(top, clip.y), y1 = std::min(top + STEP, clip.y + clip.h);
                auto side = [&](float Bend::*m) { return Side{int(a.*m * 65536), int((c.*m - a.*m) * (65536 / STEP)), int(b.*m * 65536), int((d.*m - b.*m) * (65536 / STEP))}; };
                const Side sideX = side(&Bend::x), sideY = side(&Bend::y), sideThere = side(&Bend::there), sideGain = side(&Bend::gain);
                for (int y = y0; y < y1; ++y) {
                    auto first = [&](const Side &s) { const int l = s.at + s.down * (y - top), by = (s.end + s.more * (y - top) - l) / STEP; return std::pair<int, int>(l + by * (x0 - left), by); };
                    auto [bx, bxBy] = first(sideX);
                    auto [by, byBy] = first(sideY);
                    auto [there, thereBy] = first(sideThere);
                    uint32_t *out = to.pixels + size_t(y) * to.w;
                    int x = x0;
                    // Where the bend hardly changes from one pixel to the next, four at a time are within a twentieth of a pixel.
                    if (!lit && std::max(std::abs(bxBy), std::abs(byBy)) < 65536 / 30)
                        for (; x + 4 <= x1; x += 4, there += thereBy * 4, bx += bxBy * 4, by += byBy * 4)
                            bent4(out + x, (x << 8) - ((bx + bxBy + bxBy / 2) >> 8), (y << 8) - ((by + byBy + byBy / 2) >> 8), (there + thereBy + thereBy / 2) >> 8);
                    if (x == x1)
                        continue;
                    const uint32_t *row = still.data() + size_t(y) * w;
                    auto [gain, gainBy] = first(sideGain);
                    for (gain += gainBy * (x - x0); x < x1; ++x, gain += gainBy, there += thereBy, bx += bxBy, by += byBy) {
                        const int k = there >> 8, more = gain >> 8;
                        if (more < 0) {  // its light is gone
                            const uint32_t from = bent((x << 8) - (bx >> 8), (y << 8) - (by >> 8), 256);
                            const int left = 256 + (std::max(-256, more) * std::clamp((int(from >> 16 & 255) - int(from & 255)) * 8, 0, 256) >> 8);
                            out[x] = 0xff000000 | ((from & 0xff00ff) * left >> 8 & 0xff00ff) | ((from & 0xff00) * left >> 8 & 0xff00);
                            continue;
                        }
                        const uint32_t p = k > 0 ? bent((x << 8) - (bx >> 8), (y << 8) - (by >> 8), k) : 0;
                        // light for the gold, none for the night behind it
                        const int warm = more > 0 ? std::max(0, int(row[x] >> 16 & 255) - int(row[x] & 255)) * more >> 8 : 0;
                        if (!warm) {
                            out[x] = p;
                            continue;
                        }
                        const int R = std::min(255, int(p >> 16 & 255) + warm), G0 = p >> 8 & 255;  // brighter gold stays gold, it does not turn yellow
                        out[x] = (p & 0xff000000) | R << 16 | std::max(G0, std::min(R * 200 >> 8, G0 + (warm * 175 >> 8))) << 8 | std::min(255, int(p & 255) + (warm * 70 >> 8));
                    }
                }
            }
    }

    // The picture between its pixels, x and y in 1/256, and `k` of 256 parts of it.
    uint32_t bent(int x, int y, int k) const {
        const int fx = std::clamp(x, 0, (w - 2) * 256), fy = std::clamp(y, 0, (h - 2) * 256), u = fx & 255, v = fy & 255;
        const uint32_t *p = still.data() + size_t(fy >> 8) * w + (fx >> 8);
        const __m128i none = _mm_setzero_si128();
        const __m128i top = _mm_unpacklo_epi8(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(p)), none);
        const __m128i low = _mm_unpacklo_epi8(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(p + w)), none);
        __m128i two = _mm_srli_epi16(_mm_add_epi16(_mm_mullo_epi16(top, _mm_set1_epi16(256 - v)), _mm_mullo_epi16(low, _mm_set1_epi16(v))), 8);
        two = _mm_mullo_epi16(two, _mm_unpacklo_epi64(_mm_set1_epi16(256 - u), _mm_set1_epi16(u)));
        const __m128i one = _mm_srli_epi16(_mm_add_epi16(two, _mm_unpackhi_epi64(two, two)), 8);
        return _mm_cvtsi128_si32(_mm_packus_epi16(_mm_srli_epi16(_mm_mullo_epi16(one, _mm_set1_epi16(std::min(k, 256))), 8), none));
    }

    // Four neighbors that moved the same way.
    void bent4(uint32_t *out, int x, int y, int k) const {
        const int fx = std::clamp(x, 0, (w - 5) * 256), fy = std::clamp(y, 0, (h - 2) * 256);
        const uint32_t *p = still.data() + size_t(fy >> 8) * w + (fx >> 8);
        const __m128i none = _mm_setzero_si128(), much = _mm_set1_epi16(std::clamp(k, 0, 256));
        const __m128i right = _mm_set1_epi16(fx & 255), left = _mm_set1_epi16(256 - (fx & 255)), below = _mm_set1_epi16(fy & 255), above = _mm_set1_epi16(256 - (fy & 255));
        auto mix = [](__m128i a, __m128i some, __m128i b, __m128i more) { return _mm_srli_epi16(_mm_add_epi16(_mm_mullo_epi16(a, some), _mm_mullo_epi16(b, more)), 8); };
        auto four = [](const uint32_t *from) { return _mm_loadu_si128(reinterpret_cast<const __m128i *>(from)); };
        const __m128i a = four(p), b = four(p + 1), c = four(p + w), d = four(p + w + 1);
        const __m128i one = mix(mix(_mm_unpacklo_epi8(a, none), above, _mm_unpacklo_epi8(c, none), below), left, mix(_mm_unpacklo_epi8(b, none), above, _mm_unpacklo_epi8(d, none), below), right);
        const __m128i two = mix(mix(_mm_unpackhi_epi8(a, none), above, _mm_unpackhi_epi8(c, none), below), left, mix(_mm_unpackhi_epi8(b, none), above, _mm_unpackhi_epi8(d, none), below), right);
        _mm_storeu_si128(reinterpret_cast<__m128i *>(out), _mm_packus_epi16(_mm_srli_epi16(_mm_mullo_epi16(one, much), 8), _mm_srli_epi16(_mm_mullo_epi16(two, much), 8)));
    }

    // hare.png: red says when along the hare a hair is drawn, green how much light it gets. A bright front runs through
    // from tail to nose and leaves ink blue behind, which goes the same way.
    void paintHare(Canvas &to) const {
        const int x0 = int(hareX()), y0 = int(hareY());
        for (int y = to.clip.y; y < std::min(to.clip.y + to.clip.h, y0 + hare.h); ++y)
            for (int x = to.clip.x; x < std::min(to.clip.x + to.clip.w, x0 + hare.w); ++x) {
                const uint32_t s = hare.at(x - x0, y - y0);
                const double light = (s >> 8 & 255) / 255.;
                if (light < .012)
                    continue;
                const double when = (s >> 16 & 255) / 255., d = (shown - when - .10) / .11, head = std::exp(-d * d);
                const double ink = (1 - head) * ease(when - .10, when + .16, shown) * ease(when + 1.75, when + 1.35, shown);
                const double k = light * calm * 255;
                to.blend(x, y, 0, int(k * (.17 * ink + 1.00 * head)), int(k * (.21 * ink + .74 * head)), int(k * (.54 * ink + .34 * head)));
            }
    }

    // The Deck's own JPEG, at this screen's size. The lock screen reads it with the same library.
    void read(const std::string &path) {
        std::vector<unsigned char> file, rgb;
        if (FILE *f = std::fopen(path.c_str(), "rb")) {
            unsigned char part[65536];
            for (size_t n; (n = std::fread(part, 1, sizeof part, f)) > 0;)
                file.insert(file.end(), part, part + n);
            std::fclose(f);
        }
        void *lib = dlopen("libturbojpeg.so.0", RTLD_NOW | RTLD_LOCAL);
        auto start = lib ? reinterpret_cast<void *(*)()>(dlsym(lib, "tjInitDecompress")) : nullptr;
        auto head = lib ? reinterpret_cast<int (*)(void *, unsigned char *, unsigned long, int *, int *, int *)>(dlsym(lib, "tjDecompressHeader2")) : nullptr;
        auto decode = lib ? reinterpret_cast<int (*)(void *, const unsigned char *, unsigned long, unsigned char *, int, int, int, int, int)>(dlsym(lib, "tjDecompress2")) : nullptr;
        auto stop = lib ? reinterpret_cast<int (*)(void *)>(dlsym(lib, "tjDestroy")) : nullptr;
        int fw = 0, fh = 0, sub = 0;
        void *jpeg = start && head && decode && stop ? start() : nullptr;
        if (!jpeg || file.empty() || head(jpeg, file.data(), file.size(), &fw, &fh, &sub))
            throw std::runtime_error("cannot read " + path);
        int pw = fw, ph = fh;
        for (int eighths = 1; eighths < 8; ++eighths)  // the smallest size the decoder can give that is not too small
            if (fw * eighths % 8 == 0 && fw * eighths / 8 >= int(3840 * artScale + .5)) {
                pw = fw * eighths / 8, ph = (fh * eighths + 7) / 8;
                break;
            }
        rgb.resize(size_t(pw) * ph * 4);
        const int bad = decode(jpeg, file.data(), file.size(), rgb.data(), pw, 0, ph, 3 /* BGRX */, 0);
        stop(jpeg);
        dlclose(lib);
        if (bad)
            throw std::runtime_error("cannot read " + path);
        auto from = cairo_image_surface_create_for_data(rgb.data(), CAIRO_FORMAT_RGB24, pw, ph, pw * 4);
        still.assign(size_t(w) * h, 0);
        auto onto = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(still.data()), CAIRO_FORMAT_RGB24, w, h, w * 4);
        auto ctx = cairo_create(onto);
        cairo_translate(ctx, artX(0), artY(0));
        cairo_scale(ctx, 3840 * artScale / pw, 2160 * artScale / ph);
        cairo_set_source_surface(ctx, from, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(ctx), pw == int(3840 * artScale + .5) ? CAIRO_FILTER_NEAREST : CAIRO_FILTER_GOOD);
        cairo_paint(ctx);
        cairo_destroy(ctx);
        cairo_surface_flush(onto);
        cairo_surface_destroy(onto);
        for (auto &p : still)
            p |= 0xff000000;
        cairo_surface_destroy(from);
    }
};

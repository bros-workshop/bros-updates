// SPDX-License-Identifier: MIT
#pragma once
#include "scene.hpp"
#include <array>
#include <cstring>
#include <memory>

// Fireworks for New Year's Eve, drawn on the processor like the rain and the petals.
//
// Every spark leaves light in a sky made of 32-pixel tiles. The light fades by itself, which is what draws the trails.
// Only lit tiles exist: a dark sky holds no memory, needs no drawing and reports no damage.
// Lengths are parts of the screen's height, so x runs from 0 to its width over its height. Seconds count from midnight
// in the show and from the first launch in a far-off volley.

struct Tint {
    float r = 0, g = 0, b = 0;
    Tint operator*(float k) const { return {r * k, g * k, b * k}; }
    Tint operator+(Tint o) const { return {r + o.r, g + o.g, b + o.b}; }
};
inline Tint mix(Tint a, Tint b, float t) { return a * (1 - t) + b * t; }

// Where a picture has its sky: far-off fireworks rise from behind its hills and shine again in its water.
struct Sky {
    struct Zone {
        double left, right, top, bottom;
    };
    std::vector<Zone> zones{{.06, .94, .12, .42}};
    double water = 0, shine = 0;            // the waterline, and how much of the light it gives back
    std::vector<std::pair<double, double>> ridge;  // the hills, from left to right
    double yearX = .5, yearY = .33, yearSize = 1;  // the middle of the new year, and how large it is

    // LEFT,RIGHT,TOP,BOTTOM[:...]/WATER,SHINE/X,Y[:...]/X,Y[,SIZE] as rain/holidays.py writes it. Any part can be empty.
    static Sky read(const std::string &text) {
        Sky out;
        std::vector<std::vector<double>> found[4];
        size_t part = 0;
        std::string number;
        for (size_t i = 0; i <= text.size() && part < 4; ++i) {
            const char c = i < text.size() ? text[i] : '/';
            if (c != ',' && c != ':' && c != '/') {
                number += c;
                continue;
            }
            if (found[part].empty())
                found[part].emplace_back();
            if (!number.empty())
                found[part].back().push_back(std::stod(number));
            number.clear();
            if (c == ':')
                found[part].emplace_back();
            if (c == '/')
                ++part;
        }
        std::vector<Zone> zones;
        for (const auto &z : found[0])
            if (z.size() == 4 && z[0] < z[1] && z[2] < z[3])
                zones.push_back({z[0], z[1], z[2], z[3]});
        if (!zones.empty())
            out.zones = zones;
        if (!found[1].empty() && found[1][0].size() == 2)
            out.water = found[1][0][0], out.shine = found[1][0][1];
        for (const auto &p : found[2])
            if (p.size() == 2)
                out.ridge.push_back({p[0], p[1]});
        if (!found[3].empty() && found[3][0].size() >= 2) {
            const auto &spot = found[3][0];
            out.yearX = spot[0], out.yearY = spot[1], out.yearSize = spot.size() > 2 ? std::clamp(spot[2], .4, 1.) : 1;
        }
        return out;
    }
};

namespace glare {
constexpr int Tile = 32, Cell = 4, Side = Tile / Cell, Area = Tile * Tile;
typedef float Eight __attribute__((vector_size(32)));
#define BROS_FAST __attribute__((target_clones("arch=x86-64-v3", "default")))

// Dims a run of light and says how bright its brightest point still is. n is a multiple of eight.
BROS_FAST inline float cool(float *p, int n, float keep, float less) {
    Eight top{}, none{};
    for (int i = 0; i < n; i += 8) {
        Eight now;
        std::memcpy(&now, p + i, sizeof now);
        now = now * keep - less;
        now = now > none ? now : none;
        std::memcpy(p + i, &now, sizeof now);
        top = top > now ? top : now;
    }
    float most = 0;
    for (int i = 0; i < 8; ++i)
        most = std::max(most, top[i]);
    return most;
}

// One tile of light as finished pixels. `light` is null where only a glow reaches.
BROS_FAST inline uint32_t bake(const float *light, const float *const soft[3], size_t stride, const float *noise,
                               int nx, int ny, float veil, uint32_t *out) {
    uint32_t seen = 0;
    for (int y = 0; y < Tile; ++y) {
        const float gy = (y + .5f) / Cell + .5f;
        const int cy = int(gy);
        const float fy = gy - cy;
        float line[3][Tile];
        for (int c = 0; c < 3; ++c) {
            const float *a = soft[c] + cy * stride, *b = a + stride;
            float row[Side + 2], wide[Tile + Cell];
            for (int i = 0; i < Side + 2; ++i)
                row[i] = a[i] + (b[i] - a[i]) * fy;
            for (int i = 0; i <= Side; ++i)
                for (int k = 0; k < Cell; ++k)
                    wide[i * Cell + k] = row[i] + (row[i + 1] - row[i]) * (k * .25f + .125f);
            if (light)
                for (int x = 0; x < Tile; ++x)
                    wide[x + Cell / 2] += light[c * Area + y * Tile + x];
            for (int x = 0; x < Tile; ++x) {
                const float v = wide[x + Cell / 2];
                line[c][x] = (1 - 1 / (1 + v * (1 + v * (.48f + v * .22f)))) * veil;  // Close to 1 - exp(-v).
            }
        }
        const float *grain = noise + ((ny + y) & 63) * 64 + nx;
        for (int x = 0; x < Tile; ++x) {
            const int r = int(line[0][x] + grain[x]), g = int(line[1][x] + grain[x]), b = int(line[2][x] + grain[x]);
            const int a = r > g ? (r > b ? r : b) : (g > b ? g : b);
            out[y * Tile + x] = uint32_t(a) << 24 | uint32_t(r) << 16 | uint32_t(g) << 8 | uint32_t(b);
            seen |= uint32_t(a);
        }
    }
    return seen;
}
}  // namespace glare

class Fireworks {
  public:
    static constexpr int Tile = glare::Tile, Cell = glare::Cell, Side = glare::Side, Area = glare::Area;
    struct Buffer {
        std::vector<uint8_t> drawn;
    };
    int w, h;
    double now = 0, end = 0;

    Fireworks(int width, int height, unsigned seed, const std::vector<uint32_t> &colors, Sky place)
        : w(width), h(height), aspect(double(width) / height), rng(seed), sky(std::move(place)),
          across((width + Tile - 1) / Tile), down((height + Tile - 1) / Tile), cellsX(across * Side + 2),
          cellsY(down * Side + 2) {
        for (auto color : colors)
            palette.push_back(tint(color));
        if (palette.empty())
            palette.push_back({1, .8f, .5f});
        pale = *std::max_element(palette.begin(), palette.end(), [](Tint a, Tint b) { return sum(a) < sum(b); });
        pale = mix(pale, {1, .82f, .52f}, .35f);
        tiles.resize(across * down);
        warm.resize(tiles.size());
        near.resize(tiles.size());
        shown.resize(tiles.size());
        for (auto &plane : glow)
            plane.resize(size_t(cellsX) * cellsY);
        for (auto &plane : halo)
            plane.resize(size_t(cellsX) * cellsY);
        hills.assign(w, h * 4);
        if (sky.ridge.size() > 1)
            for (int x = 0; x < w; ++x) {
                double at = (x + .5) / w;
                size_t i = 1;
                while (i + 1 < sky.ridge.size() && sky.ridge[i].first < at)
                    ++i;
                auto a = sky.ridge[i - 1], b = sky.ridge[i];
                double t = std::clamp((at - a.first) / std::max(1e-6, b.first - a.first), 0.0, 1.0);
                hills[x] = int((a.second + (b.second - a.second) * t) * h);
            }
        std::mt19937 grain(9);
        for (auto &g : noise)
            g = std::generate_canonical<float, 24>(grain) * .999f;
        for (int sy = 0; sy < Sub; ++sy)
            for (int sx = 0; sx < Sub; ++sx)
                for (int size = 0; size < Sizes; ++size) {
                    auto &k = kernels[size][sy * Sub + sx];
                    double s = .52 + .17 * size, all = 0;
                    for (int y = 0; y < 5; ++y)
                        for (int x = 0; x < 5; ++x) {
                            double dx = x - 2 - (sx + .5) / Sub + .5, dy = y - 2 - (sy + .5) / Sub + .5;
                            all += k[y * 5 + x] = std::exp(-(dx * dx + dy * dy) / (2 * s * s));
                        }
                    for (auto &v : k)
                        v /= all;
                }
    }

    // One or a few small ones, a long way off. The rest of the sky stays dark.
    void volley(int count) {
        far = true;
        double at = 0;
        // A wide piece of sky gets more of them than a narrow one.
        double wide = 0;
        for (const auto &z : sky.zones)
            wide += z.right - z.left;
        double mark = unit() * wide;
        size_t which = 0;
        while (which + 1 < sky.zones.size() && mark > sky.zones[which].right - sky.zones[which].left)
            mark -= sky.zones[which].right - sky.zones[which].left, ++which;
        const auto zone = sky.zones[which];
        floor = zone.bottom;
        const double home = between(zone.left, zone.right) * aspect;
        for (int i = 0; i < count; ++i) {
            const double x = std::clamp(home + between(-.16, .16) * (i > 0), zone.left * aspect, zone.right * aspect);
            const double size = between(.050, .092);
            const double y = between(zone.top + size, std::max(zone.top + size, zone.bottom - size * .6));
            const double roll = unit();
            launch(at + between(1.1, 1.5), roll < .46 ? Peony : roll < .64 ? Willow : roll < .8 ? Ring : roll < .92 ? Dahlia : Glitter, x, y, size);
            at += between(.35, 1.7);
        }
        std::sort(shells.begin(), shells.end(), [](auto &a, auto &b) { return a.at < b.at; });
        end = shells.back().at + 5.5;
    }

    // Midnight. With enough time left, one spark climbs through the last ten seconds and breaks into the new year.
    void show(int year, double lead) {
        now = -lead;
        number = std::to_string(year);
        // Where the picture has room for it, and always whole on the screen.
        const double side = wide() / 2 + .04, high = tall() / 2;
        const double x = std::clamp(sky.yearX * aspect, side, aspect - side), y = std::clamp(sky.yearY, high + .07, .95 - high);
        shells.push_back({lead >= 2 ? 0. : 1.6 - lead, Year, x, y, .31, pick(), pale, lead >= 2 ? std::min(10., lead) : 1.6, unsigned(rng())});
        const double from = shells.back().at;
        double t = from + 5.4;
        bool left = unit() < .5;
        std::vector<Kind> bag;
        const auto draw = [&](std::vector<Kind> kinds) {
            if (bag.empty()) {
                bag = kinds;
                std::shuffle(bag.begin(), bag.end(), rng);
            }
            auto kind = bag.back();
            bag.pop_back();
            return kind;
        };
        const auto place = [&](double wide) { return aspect * (left ? between(.5 - wide, .40) : between(.60, .5 + wide)); };
        // One after another, from side to side.
        while (t < from + 17) {
            launch(t, draw({Peony, Dahlia, Ring, Peony, Chrysanthemum}), place(.36), between(.18, .36), between(.20, .29));
            left = !left;
            t += between(1.15, 1.75);
        }
        bag.clear();
        t += .5;
        // Pairs that answer each other.
        while (t < from + 31) {
            const auto kind = draw({Crossette, Palm, Ring, Dahlia, Crossette});
            const double off = between(.17, .33) * aspect, y = between(.20, .36), size = between(.18, .26);
            const Tint a = pick(), b = pick();
            launch(t, kind, aspect / 2 - off, y, size, &a, &b);
            launch(t + (unit() < .5 ? 0 : between(.18, .4)), kind, aspect / 2 + off, y + between(-.02, .02), size, &a, &b);
            t += between(1.9, 2.7);
        }
        // A breath: slow gold, falling a long way.
        t += .3;
        launch(t, Willow, aspect * between(.24, .38), .23, .30);
        launch(t + between(1.5, 2.0), Willow, aspect * between(.62, .76), .20, .32);
        launch(t + between(3.6, 4.1), Glitter, aspect * between(.42, .58), .30, .24);
        t += 6.6;
        bag.clear();
        // Then all of it.
        double gap = 1.0;
        const double last = t + 12.5;
        while (t < last) {
            launch(t, draw({Peony, Chrysanthemum, Peony, Dahlia, Ring, Peony, Crossette, Palm}), aspect * between(.10, .90),
                   between(.13, .46), between(.15, .28));
            t += gap * between(.7, 1.25);
            gap = std::max(.27, gap * .92);
        }
        launch(last + .9, Crown, aspect * .24, .25, .33);
        launch(last + 1.15, Crown, aspect * .76, .25, .33);
        launch(last + 1.75, Crown, aspect * .50, .20, .40);
        std::sort(shells.begin(), shells.end(), [](auto &a, auto &b) { return a.at < b.at; });
        end = last + 9.5;
    }

    bool done() const { return now >= end && !anyLit; }

    void step(double dt) {
        dt = std::clamp(dt, 0., .1);
        const int n = std::max(1, int(std::ceil(dt * 110)));
        fade(dt);
        for (int i = 0; i < n; ++i)
            advance(dt / n, i == n - 1 ? dt : 0);
    }

    std::vector<Rect> paint(uint32_t *pixels, Buffer &buffer, bool fresh, int alpha) {
        if (fresh) {
            std::fill_n(pixels, size_t(w) * h, 0);
            buffer.drawn.assign(tiles.size(), 0);
        }
        halos();
        anyLit = false;
        std::vector<uint8_t> dirty(size_t(across + 3) / 4 * ((down + 3) / 4));
        for (int ty = 0; ty < down; ++ty)
            for (int tx = 0; tx < across; ++tx) {
                const int i = ty * across + tx;
                const bool holds = tiles[i] || warm[i] || near[i], draws = holds && compose(pixels, tx, ty, alpha);
                if (!draws && buffer.drawn[i])
                    wipe(pixels, tx, ty);
                if (draws || shown[i])
                    dirty[ty / 4 * ((across + 3) / 4) + tx / 4] = 1;
                buffer.drawn[i] = shown[i] = draws;
                anyLit |= holds;
            }
        return boxes(dirty);
    }

  private:
    static constexpr double Pitch = .86;  // from one figure of the year to the next
    enum Kind { Peony, Chrysanthemum, Willow, Crown, Ring, Palm, Crossette, Dahlia, Glitter, Year };
    static constexpr int Sub = 4, Sizes = 6;
    struct Shell {
        double at;
        Kind kind;
        double x, y, size;
        Tint a, b;
        double climb;
        unsigned seed;
        bool lit = false, broke = false;
        double from = 0, bend = 0;
    };
    struct Star {
        double x, y, vx, vy;
        float age, life, drag, fall, bright, embers;
        Tint a, b;
        uint8_t size;
        Kind kind;
        bool ember = false, split = false;
        float phase = 0, tx = 0, ty = 0;
    };
    struct Flash {
        double x, y, r;
        float age, power;
        Tint color;
    };

    double aspect, floor = 1;
    std::mt19937 rng;
    Sky sky;
    int across, down, cellsX, cellsY;
    bool far = false, anyLit = false;
    std::vector<Tint> palette;
    Tint pale;
    std::string number;
    std::vector<std::unique_ptr<std::array<float, Area * 3>>> tiles;
    std::vector<uint8_t> warm, near, shown;  // A glow lies on it; a halo reaches it; it is on the screen now.
    std::vector<float> glow[3], halo[3];
    std::vector<int> hills;
    std::array<float, 64 * 64> noise;
    std::array<float, 25> kernels[Sizes][Sub * Sub];
    std::vector<Shell> shells;
    std::vector<Star> stars;
    std::vector<Flash> flashes;
    size_t lastColor = 99;

    static float sum(Tint t) { return t.r * .3f + t.g * .59f + t.b * .11f; }
    static Tint tint(uint32_t c) {
        const auto part = [&](int s) { return std::pow(float(c >> s & 255) / 255, 2.0f); };
        Tint t{part(16), part(8), part(0)};
        const float most = std::max({t.r, t.g, t.b, .05f});
        t = t * (1 / most);
        // Blue and violet look dim beside green and yellow, so they start a little paler.
        const float dim = std::max(0.f, .42f - sum(t));
        return mix(t, {1, 1, 1}, dim * .5f) * (1 + dim * 1.4f);
    }
    double unit() { return std::generate_canonical<double, 24>(rng); }
    double between(double a, double b) { return a + (b - a) * unit(); }
    Tint pick() {
        size_t i = rng() % palette.size();
        if (i == lastColor)
            i = (i + 1) % palette.size();
        return palette[lastColor = i];
    }
    void launch(double at, Kind kind, double x, double y, double size, const Tint *a = nullptr, const Tint *b = nullptr) {
        Tint one = a ? *a : pick(), two = b ? *b : pick();
        if (kind == Willow || kind == Crown)
            one = two = pale;
        shells.push_back({at, kind, x, y, size, one, two, far ? 1.25 : between(1.15, 1.6), unsigned(rng())});
        shells.back().bend = between(-.05, .05) * (far ? .25 : 1);
    }

    // ---- light
    float *tile(int tx, int ty) {
        auto &t = tiles[ty * across + tx];
        if (!t) {
            t = std::make_unique<std::array<float, Area * 3>>();
            t->fill(0);
        }
        return t->data();
    }
    void dot(double x, double y, Tint c, int size) {
        const double px = x * h, py = y * h;
        const int ix = int(std::floor(px)), iy = int(std::floor(py));
        if (ix < 2 || iy < 2 || ix >= w - 3 || iy >= h - 3)
            return;
        const auto &k = kernels[size][int((py - iy) * Sub) * Sub + int((px - ix) * Sub)];
        const int x0 = ix - 2, y0 = iy - 2, tx = x0 / Tile, ty = y0 / Tile;
        if ((x0 + 4) / Tile == tx && (y0 + 4) / Tile == ty) {
            float *t = tile(tx, ty);
            int at = (y0 - ty * Tile) * Tile + x0 - tx * Tile;
            for (int r = 0; r < 5; ++r, at += Tile)
                for (int i = 0; i < 5; ++i) {
                    const float v = k[r * 5 + i];
                    t[at + i] += c.r * v;
                    t[Area + at + i] += c.g * v;
                    t[2 * Area + at + i] += c.b * v;
                }
            return;
        }
        for (int r = 0; r < 5; ++r)
            for (int i = 0; i < 5; ++i) {
                const int qx = x0 + i, qy = y0 + r;
                float *t = tile(qx / Tile, qy / Tile);
                const int at = qy % Tile * Tile + qx % Tile;
                const float v = k[r * 5 + i];
                t[at] += c.r * v;
                t[Area + at] += c.g * v;
                t[2 * Area + at] += c.b * v;
            }
    }
    void bloom(double x, double y, Tint c) {
        const double gx = x * h / Cell + .5, gy = y * h / Cell + .5;
        const int ix = int(gx), iy = int(gy);
        if (ix < 3 || iy < 3 || ix >= cellsX - 4 || iy >= cellsY - 4)
            return;
        static constexpr float ring[7] = {.03f, .12f, .24f, .30f, .24f, .12f, .03f};
        for (int r = -3; r <= 3; ++r)
            for (int i = -3; i <= 3; ++i) {
                const float v = ring[r + 3] * ring[i + 3];
                const size_t at = size_t(iy + r) * cellsX + ix + i;
                glow[0][at] += c.r * v;
                glow[1][at] += c.g * v;
                glow[2][at] += c.b * v;
            }
        for (int ty : {(iy - 5) / Side, (iy + 3) / Side})
            for (int tx : {(ix - 5) / Side, (ix + 3) / Side})
                if (tx >= 0 && ty >= 0 && tx < across && ty < down)
                    warm[ty * across + tx] = 1;
    }
    // One spark for one moment: its light, its bloom, and both again in the water.
    void shine(double x, double y, Tint c, int size, float halo) {
        const int px = int(x * h);
        if (px < 0 || px >= w || y * h >= hills[px])
            return;
        const double look = h / 810.;  // The same light over more pixels.
        const Tint lit = c * float(look * look);
        dot(x, y, lit, size);
        if (halo > 0)
            bloom(x, y, c * halo);
        if (sky.shine > 0 && y < sky.water) {
            const double deep = (sky.water - y) * .94, below = sky.water + deep;
            const double wave = .0035 * std::sin(below * 310 + now * 2.1) + .002 * std::sin(below * 130 - now * 1.3);
            const float back = float(sky.shine * std::exp(-deep * 1.6));
            dot(x + wave, below, lit * (back * .9f), std::min(size + 2, Sizes - 1));
            dot(x - wave * .6 + .0012, below + .0012, lit * (back * .55f), std::min(size + 2, Sizes - 1));
            if (halo > 0)
                bloom(x + wave, below, c * (halo * back));
        }
    }

    void fade(double dt) {
        // Red leaves last, so a trail cools as it goes.
        const float keep[3] = {float(std::exp(-dt / .235)), float(std::exp(-dt / .20)), float(std::exp(-dt / .185))};
        const float soft = float(std::exp(-dt / .16));
        for (int ty = 0; ty < down; ++ty)
            for (int tx = 0; tx < across; ++tx) {
                const int i = ty * across + tx;
                if (tiles[i]) {
                    float most = 0;
                    for (int c = 0; c < 3; ++c)
                        most = std::max(most, glare::cool(tiles[i]->data() + c * Area, Area, keep[c], .0004f));
                    if (most < .0025f)
                        tiles[i].reset();
                }
                if (warm[i]) {
                    float most = 0;
                    const size_t at = size_t(ty * Side + 1) * cellsX + tx * Side + 1;
                    for (auto &plane : glow)
                        for (int y = 0; y < Side; ++y)
                            most = std::max(most, glare::cool(plane.data() + at + y * cellsX, Side, soft, .0002f));
                    if (most < .0025f) {
                        warm[i] = 0;
                        for (auto &plane : glow)
                            for (int y = 0; y < Side; ++y)
                                std::fill_n(plane.data() + at + y * cellsX, Side, 0.f);
                    }
                }
            }
    }

    // The sky lights up around a fresh burst. Kept faint: many of these come close together at the end.
    void halos() {
        for (auto &plane : halo)
            std::fill(plane.begin(), plane.end(), 0.f);
        std::fill(near.begin(), near.end(), 0);
        for (const auto &f : flashes) {
            const float power = f.power * std::exp(-f.age / .42f) * std::min(1.f, f.age / .05f + .3f);
            if (power < .008f)
                continue;
            for (int twin = 0; twin < (sky.shine > 0 && f.y < sky.water ? 2 : 1); ++twin) {
                const double y = twin ? sky.water + (sky.water - f.y) * .94 : f.y;
                const float much = twin ? power * float(sky.shine) * .8f : power;
                if (much < .005f)
                    continue;
                // It ends where it would be fainter than one step of the screen's own brightness.
                const double full = f.r * h / Cell, r = full * std::sqrt(1 - std::cbrt(.004 / much));
                const double cx = f.x * h / Cell + .5, cy = y * h / Cell + .5;
                const int x0 = std::max(1, int(cx - r)), x1 = std::min(cellsX - 2, int(cx + r));
                const int y0 = std::max(1, int(cy - r)), y1 = std::min(cellsY - 2, int(cy + r));
                for (int gy = y0; gy <= y1; ++gy)
                    for (int gx = x0; gx <= x1; ++gx) {
                        const float d = float(((gx - cx) * (gx - cx) + (gy - cy) * (gy - cy)) / (full * full));
                        if (d >= 1)
                            continue;
                        const float v = much * (1 - d) * (1 - d) * (1 - d);
                        const size_t at = size_t(gy) * cellsX + gx;
                        halo[0][at] += f.color.r * v;
                        halo[1][at] += f.color.g * v;
                        halo[2][at] += f.color.b * v;
                    }
                for (int ty = std::max(0, (y0 - 1) / Side); ty <= std::min(down - 1, y1 / Side); ++ty)
                    for (int tx = std::max(0, (x0 - 1) / Side); tx <= std::min(across - 1, x1 / Side); ++tx)
                        near[ty * across + tx] = 1;
            }
        }
    }

    // ---- sparks
    void burst(const Shell &s) {
        rng.seed(s.seed);
        const double pi = std::acos(-1.), scale = far ? s.size / .2 : 1;
        const uint8_t core = far ? 0 : 2;
        const auto star = [&](double dx, double dy, double speed, float drag, float life, float bright, Tint a, Tint b) -> Star & {
            Star one{s.x, s.y, dx * speed, dy * speed, 0, life * float(between(.86, 1.1)), drag, float(.105 * scale), bright, 0, a, b, core, s.kind};
            one.phase = float(unit() * 6.28);
            stars.push_back(one);
            return stars.back();
        };
        const auto ball = [&](int n, double r, float drag, float life, float bright, Tint a, Tint b, double spread) {
            const double turn = unit() * 6.28;
            for (int i = 0; i < n; ++i) {
                // Even over a sphere seen from the side, with a little of the hand that packed it.
                const double z = 1 - 2 * (i + .5) / n, ring = std::sqrt(1 - z * z), angle = turn + i * 2.399963 + between(-.09, .09);
                star(std::cos(angle) * ring, z, r * drag * between(1 - spread, 1 + spread), drag, life, bright, a, b);
            }
            return stars.end() - n;
        };
        const int few = far ? 2 : 1;
        float power = .15f;
        switch (s.kind) {
        case Peony:
            ball(132 / few, s.size, 2.5f, 1.75f, 1.f, s.a, s.a, .045);
            if (unit() < .6)
                ball(42 / few, s.size * .46, 2.5f, 1.45f, 1.1f, s.b, s.b, .05);
            break;
        case Chrysanthemum: {
            auto it = ball(96 / few, s.size * 1.08, 2.2f, 2.1f, .9f, s.a, s.b, .05);
            for (; it != stars.end(); ++it)
                it->embers = 34;
            break;
        }
        case Willow: {
            auto it = ball(84 / few, s.size, 1.55f, 3.5f, .72f, s.a, s.a, .10);
            for (; it != stars.end(); ++it)
                it->embers = 46, it->fall *= 1.25f;
            power = .12f;
            break;
        }
        case Crown: {
            auto it = ball(118 / few, s.size, 1.7f, 3.9f, .74f, s.a, s.a, .07);
            for (; it != stars.end(); ++it)
                it->embers = 40;
            power = .13f;
            break;
        }
        case Ring: {
            const double tilt = between(.25, .85), lean = between(-.7, .7);
            const int n = 52 / few;
            for (int i = 0; i < n; ++i) {
                const double a = i * 2 * pi / n, x = std::cos(a), y = std::sin(a) * tilt;
                star(x * std::cos(lean) - y * std::sin(lean), x * std::sin(lean) + y * std::cos(lean), s.size * 2.4 * 1.05, 2.4f, 1.8f, 1.15f, s.a, s.a);
            }
            ball(46 / few, s.size * .42, 2.6f, 1.6f, 1.f, s.b, s.b, .05);
            break;
        }
        case Palm: {
            const int n = far ? 7 : 12;
            const double turn = unit() * 6.28;
            for (int i = 0; i < n; ++i) {
                const double a = turn + i * 2 * pi / n + between(-.12, .12), r = between(.72, 1.);
                auto &one = star(std::cos(a) * r, std::sin(a) * r * .9 - .12, s.size * 1.9 * 1.1, 1.9f, 2.3f, 1.5f, s.a, s.a);
                one.embers = 130;
                one.size = far ? 1 : 5;
            }
            break;
        }
        case Crossette: {
            const int n = far ? 8 : 16;
            const double turn = unit() * 6.28;
            for (int i = 0; i < n; ++i) {
                const double a = turn + i * 2 * pi / n, r = i % 2 ? 1 : .62;
                auto &one = star(std::cos(a) * r, std::sin(a) * r, s.size * 2.1, 2.1f, 1.02f, 1.2f, s.a, s.b);
                one.life = .92f;
                one.embers = 26;
            }
            break;
        }
        case Dahlia: {
            auto it = ball(46 / few, s.size * 1.05, 2.f, 2.2f, 1.45f, s.a, s.b, .10);
            for (; it != stars.end(); ++it)
                it->size = far ? 1 : 5;
            break;
        }
        case Glitter:
            ball(120 / few, s.size, 2.3f, 3.1f, .95f, s.a, pale, .16);
            break;
        case Year: {
            ball(150, s.size * 1.35, 2.6f, 1.5f, .9f, s.a, s.b, .04);
            const auto points = numerals();
            for (auto [tx, ty] : points) {
                auto &one = star(0, 0, 0, 0, 4.6f, 1.5f, pale, mix(pale, s.a, .3f));
                one.kind = Year;
                one.life = float(between(4.3, 4.9));
                one.tx = float(s.x + tx);
                one.ty = float(s.y + ty);
                one.size = 3;
            }
            power = .2f;
            break;
        }
        }
        if (!far || s.kind != Ring)
            flashes.push_back({s.x, s.y, s.size * (far ? 2.6 : 1.8), 0, far ? power * .8f : power, mix(s.a, {1, .95f, .9f}, .25f)});
    }

    double tall() const { return std::min(.23, aspect * .15) * sky.yearSize; }
    double wide() const { return (Pitch * (number.size() - 1) + .62) * tall(); }

    // The new year in single sparks, spaced evenly along each stroke.
    std::vector<std::pair<double, double>> numerals() {
        using Line = std::vector<std::pair<double, double>>;
        const double pi = std::acos(-1.);
        const auto arc = [&](Line &to, double x, double y, double rx, double ry, double a, double b) {
            for (int i = 0; i <= 40; ++i) {
                const double t = (a + (b - a) * i / 40) * pi / 180;
                to.push_back({x + rx * std::cos(t), y + ry * std::sin(t)});
            }
        };
        const auto strokes = [&](char digit) {
            std::vector<Line> out(1);
            auto &one = out[0];
            switch (digit) {
            case '0': arc(one, .3, .5, .3, .5, -90, 270); break;
            case '1': one = {{.10, .20}, {.36, 0}, {.36, 1}}; break;
            case '2': arc(one, .3, .29, .29, .29, -170, 25); one.push_back({.02, 1}); one.push_back({.62, 1}); break;
            case '3': arc(one, .28, .26, .27, .26, -160, 80); arc(one, .28, .73, .31, .27, -80, 160); break;
            case '4': one = {{.46, 1}, {.46, 0}, {0, .68}, {.62, .68}}; break;
            case '5': one = {{.56, 0}, {.10, 0}, {.06, .44}}; arc(one, .28, .68, .31, .32, -125, 150); break;
            case '6': arc(one, .52, .62, .50, .62, -88, -178); arc(one, .3, .69, .29, .31, 180, -180); break;
            case '7': one = {{0, 0}, {.60, 0}, {.20, 1}}; break;
            case '8': arc(one, .3, .25, .25, .25, 90, 450); arc(one, .3, .74, .30, .26, -90, 270); break;
            default: arc(one, .3, .31, .29, .31, 0, 360); arc(one, .09, .36, .50, .64, 0, 85); break;
            }
            return out;
        };
        const double tall = this->tall(), wide = this->wide();
        std::vector<std::pair<double, double>> points;
        for (size_t d = 0; d < number.size(); ++d)
            for (const auto &line : strokes(number[d])) {
                double left = 0;
                for (size_t i = 1; i < line.size(); ++i) {
                    const double dx = line[i].first - line[i - 1].first, dy = line[i].second - line[i - 1].second;
                    const double length = std::hypot(dx, dy);
                    for (; left < length; left += .062) {
                        const double t = left / length;
                        points.push_back({(line[i - 1].first + dx * t + d * Pitch) * tall - wide / 2 + between(-.0011, .0011),
                                          (line[i - 1].second + dy * t - .5) * tall + between(-.0011, .0011)});
                    }
                    left -= length;
                }
            }
        return points;
    }

    void ember(const Star &from, float bright) {
        Star one{from.x, from.y, from.vx * .16 + between(-.012, .012) * (far ? .25 : 1), from.vy * .16 + between(-.012, .012) * (far ? .25 : 1),
                 0, float(between(.35, 1.05)), 1.6f, from.fall * .55f, bright, 0, mix(from.a, pale, .35f), from.a, uint8_t(far ? 0 : 1), from.kind};
        one.ember = true;
        one.phase = float(unit() * 6.28);
        stars.push_back(one);
    }

    // Embers are slow and many, so they move once a frame, by `rest`. Everything else takes small steps.
    void advance(double small, double rest) {
        now += small;
        double dt = small;
        float step = float(dt);
        const double wind = far ? .0015 : .010;
        for (auto &s : shells) {
            if (s.broke)
                continue;
            if (now >= s.at) {
                s.broke = true;
                burst(s);
                continue;
            }
            const double t = 1 - (s.at - now) / s.climb;
            if (t < 0)
                continue;
            // Up from the bottom of the screen, or from behind the hills, slowing as it arrives.
            const double ground = far ? std::min({floor + .09, sky.water > 0 ? sky.water - .005 : 2., 1.}) : 1.02;
            const double rise = s.kind == Year && s.climb > 5 ? 1 - std::pow(1 - t, 1.35) : 1 - (1 - t) * (1 - t);
            Star head{s.x + s.bend * (1 - rise) + (far ? .0006 : .0022) * std::sin(now * 9 + s.seed % 7), ground + (s.y - ground) * rise,
                      0, 0, 0, 1, 1, float(far ? .02 : .09), 1, 0, pale, pale, uint8_t(far ? 0 : 2), Peony};
            const float glare = far ? 5.f : s.kind == Year ? 11.f : 6.f;
            shine(head.x, head.y, mix(pale, {1, 1, 1}, .3f) * (glare * step), head.size, far ? 1.f : 2.4f);
            if (unit() < dt * (far ? 16 : s.kind == Year ? 75 : 42))
                ember(head, far ? .4f : .5f);
        }
        const size_t count = stars.size();  // Splits and embers added here move from the next step on.
        for (size_t i = 0; i < count; ++i) {
            dt = stars[i].ember ? rest : small;
            if (dt == 0)
                continue;
            step = float(dt);
            stars[i].age += step;
            Star s = stars[i];
            if (s.age >= s.life) {
                if (s.kind == Crossette && !s.ember && !s.split) {
                    const double turn = unit() * 1.57;
                    for (int k = 0; k < 4; ++k) {
                        Star one = s;
                        const double a = turn + k * 1.5708, v = far ? .05 : .235;
                        one.vx = s.vx + std::cos(a) * v, one.vy = s.vy + std::sin(a) * v;
                        one.age = .12f, one.life = float(between(.75, .95)), one.a = s.b, one.split = true, one.embers = 20, one.drag = 2.6f;
                        stars.push_back(one);
                    }
                }
                continue;
            }
            const double keep = std::exp(-double(s.drag) * dt);
            if (s.kind == Year && !s.ember && s.tx) {
                if (s.age < 3.2f) {
                    const double reach = 1 - std::exp(-3.6 * dt);
                    s.x += (s.tx - s.x) * reach, s.y += (s.ty - s.y) * reach;
                } else {  // It lets go, and falls like the rest.
                    s.drag = 1.5f;
                    s.vx = s.vx * std::exp(-1.5 * dt) + wind * dt + .05 * std::sin(s.phase) * dt;
                    s.vy = s.vy * std::exp(-1.5 * dt) + (.12 + .05 * std::sin(s.phase * 3)) * dt;
                    s.x += s.vx * dt, s.y += s.vy * dt;
                }
            } else {
                s.vx = s.vx * keep + wind * dt;
                s.vy = s.vy * keep + s.fall * dt;
                s.x += s.vx * dt, s.y += s.vy * dt;
            }
            const float t = s.age / s.life;
            float bright = s.bright;
            Tint color = mix(s.a, s.b, std::clamp((t - .35f) * 3, 0.f, 1.f));
            if (s.ember) {
                bright *= (1 - t) * (.72f + .28f * std::sin(s.age * 31 + s.phase));
            } else {
                const float hot = std::exp(-s.age * 5.5f);  // White at first, then its own color.
                color = mix(color, {1, .96f, .9f}, hot * .85f);
                bright *= (1 + 5 * hot) * std::min(1.f, .06f + s.age * 6);  // They all start in one place, so gently.
                bright *= t < .62f ? 1.f : std::max(0.f, 1 - (t - .62f) / .38f);
                if (s.kind == Glitter && t > .3f)
                    bright *= std::sin(s.age * 26 + s.phase * 5) > .45f ? 2.3f : .12f;
                else if (t > .6f)
                    bright *= .7f + .3f * std::sin(s.age * 38 + s.phase);
                if (s.kind == Year && s.tx)
                    bright *= .82f + .18f * std::sin(s.age * 7 + s.phase);
            }
            const float strength = far ? 21.f : 30.f;
            shine(s.x, s.y, color * (bright * strength * step * (1 + .25f * s.size)), s.size, s.ember ? 0.f : far ? .6f : .95f);
            stars[i] = s;
            if (s.embers > 0 && t < .8f && unit() < dt * s.embers)
                ember(s, s.bright * (s.kind == Palm ? .52f : .40f));
        }
        std::erase_if(stars, [](const Star &s) { return s.age >= s.life; });
        for (auto &f : flashes)
            f.age += float(small);
        std::erase_if(flashes, [](const Flash &f) { return f.age > 2.4f; });
    }

    // ---- pixels
    void wipe(uint32_t *pixels, int tx, int ty) const {
        const int x0 = tx * Tile, y0 = ty * Tile, wide = std::min(Tile, w - x0);
        for (int y = y0; y < std::min(h, y0 + Tile); ++y)
            std::fill_n(pixels + size_t(y) * w + x0, wide, 0);
    }
    bool compose(uint32_t *pixels, int tx, int ty, int alpha) {
        const int x0 = tx * Tile, y0 = ty * Tile, i = ty * across + tx;
        const size_t at = size_t(ty * Side) * cellsX + tx * Side;
        // The glow and the halos meet here, one cell past the tile on every side.
        std::array<float, (Side + 2) * (Side + 2)> soft[3];
        for (int c = 0; c < 3; ++c)
            for (int y = 0; y < Side + 2; ++y)
                for (int x = 0; x < Side + 2; ++x)
                    soft[c][y * (Side + 2) + x] = glow[c][at + y * cellsX + x] + (near[i] ? halo[c][at + y * cellsX + x] : 0);
        const float *planes[3] = {soft[0].data(), soft[1].data(), soft[2].data()};
        std::array<uint32_t, Area> done;
        const auto seen = glare::bake(tiles[i] ? tiles[i]->data() : nullptr, planes, Side + 2, noise.data(), x0 & 63, y0,
                                      float(alpha), done.data());
        const int wide = std::min(Tile, w - x0);
        for (int y = 0; y < std::min(Tile, h - y0); ++y)
            std::copy_n(done.data() + y * Tile, wide, pixels + size_t(y0 + y) * w + x0);
        return seen;
    }
    // Whole neighborhoods of four tiles by four, so the compositor gets a few large boxes.
    std::vector<Rect> boxes(const std::vector<uint8_t> &dirty) const {
        const int nx = (across + 3) / 4, ny = (down + 3) / 4, size = Tile * 4;
        std::vector<Rect> out;
        for (int y = 0; y < ny; ++y)
            for (int x = 0; x < nx;) {
                if (!dirty[y * nx + x]) {
                    ++x;
                    continue;
                }
                const int from = x;
                while (x < nx && dirty[y * nx + x])
                    ++x;
                Rect r{from * size, y * size, std::min(w, x * size) - from * size, std::min(h, (y + 1) * size) - y * size};
                bool grew = false;
                for (auto &up : out)
                    if (up.x == r.x && up.w == r.w && up.y + up.h == r.y) {
                        up.h += r.h;
                        grew = true;
                        break;
                    }
                if (!grew)
                    out.push_back(r);
            }
        return out;
    }
};

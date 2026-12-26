// SPDX-License-Identifier: MIT
#pragma once
#include "scene.hpp"
#include <array>
#include <cstring>
#include <map>

// Snow for Christmas, behind the windows. It comes in flurries with long rests between them, and it settles where nobody
// looks for it: along the top edges of the windows, in the gap above them. Nobody sees it grow, but it is deeper after
// lunch. A window that closes or moves lets its snow fall. One on another workspace keeps it.
// The picture behind it notices, where it has something that would: a lake, a neon floor, a lantern (Wink, below).
// Lengths are pixels of the buffer. `unit` is how many of them make one pixel of the desktop.

class Snow {
  public:
    struct Window {
        std::string id;
        double x, y, w, h;
        bool here;  // On this screen now. Otherwise it only keeps its snow.
        bool sits(const Window &o) const { return x == o.x && y == o.y && w == o.w && h == o.h; }
    };
    // What the picture does with snow. rain/skies.json says where, and winks() in rain/holidays.py says it here.
    struct Wink {
        // Ring: water. A flake meets its reflection there and leaves a ring. Glow: a neon floor lights up under it.
        // Light: a line of light colors what passes. Slip: a line that glitches moves it sideways. Lamp: a warm light.
        // Ledge: something it settles on. Eclipse: a dark sun swallows it, and each flake goes out as a bead on its rim.
        // Crescent: under the leaves, during an eclipse, every spot of light has the shape of the sun.
        enum Kind { Ring, Glow, Light, Slip, Lamp, Ledge, Eclipse, Crescent } kind;
        uint32_t color, close;  // far away, and close by
        double n[5];            // Ring, Glow: left, right, top, bottom, reflection. Light, Slip: how wide. Lamp, Eclipse: x, y, reach.
                                // Ledge: how deep. Crescent: left, right, top, bottom.
        std::vector<std::pair<double, double>> line;
        double at(double x) const {
            for (size_t i = 1; i < line.size(); ++i)
                if (x <= line[i].first) {
                    const auto &[ax, ay] = line[i - 1];
                    const auto &[bx, by] = line[i];
                    const double t = bx > ax ? std::clamp((x - ax) / (bx - ax), 0., 1.) : 1;
                    return ay + (by - ay) * t;
                }
            return line.empty() ? 9 : line.back().second;
        }
    };
    struct Buffer {
        std::vector<Rect> drawn;
        std::vector<Rect> late;  // Drifts that changed while the other buffer was on the screen.
        bool fresh = true;
    };
    // Falls. Rests: the drifts stay and grow, and nothing falls. Hides: all of it fades, and the drifts are remembered.
    enum Mood { Falls, Rests, Hides } mood = Falls;
    int w, h;

    // `hurry` is for Studio's page, which shows an hour in a minute and never rests.
    Snow(int width, int height, double unit, unsigned seed, uint32_t tint, bool melts, double hurry = 1)
        : w(width), h(height), unit(unit), hurry(hurry), rng(seed), melts(melts) {
        // White, with a little of the Deck in it.
        for (int c = 0; c < 3; ++c)
            color[c] = float(.86 + .14 * std::pow((tint >> (16 - 8 * c) & 255) / 255., .8));
        const int most = std::clamp(int(double(w) / h * 74), 60, 170);
        for (int i = 0; i < most; ++i) {
            const double depth = std::pow(unit_(), 1.9);  // Most of it is far away.
            flakes.push_back({unit_() * w, unit_() * h * 1.06 - h * 1.06, depth, unit_() * 6.28, .5 + unit_(), unit_()});
        }
        turn = between(150, 260);
        if (hurry > 1)
            for (int i = 0; i < 400; ++i)
                step(.1, 0);
    }

    // What rain/holidays.py says: "WIDTH;MOOD;=WINK;ID,HERE,X,Y,W,H;...", in pixels of a desktop WIDTH wide. Without any
    // "=" the picture is still the same one.
    static double width(const std::string &line) { return std::max(1., std::atof(line.c_str())); }
    void hear(const std::string &line) {
        const double each = w / width(line);
        std::vector<Window> found;
        std::string seen;
        size_t at = line.find(';');
        if (at == std::string::npos)
            return;
        mood = line[at + 1] == 'f' ? Falls : line[at + 1] == 'r' ? Rests : Hides;
        for (at = line.find(';', at + 1); at != std::string::npos; at = line.find(';', at + 1)) {
            if (line[at + 1] == '=') {
                seen += line.substr(at, line.find(';', at + 1) - at);
                continue;
            }
            char id[40];
            int here;
            double x, y, ww, hh;
            if (sscanf(line.c_str() + at + 1, "%39[^,;],%d,%lf,%lf,%lf,%lf", id, &here, &x, &y, &ww, &hh) == 6)
                found.push_back({id, std::round(x * each), std::round(y * each), std::round(ww * each), std::round(hh * each), here != 0});
        }
        if (!seen.empty() && seen != picture)
            behold(picture = seen);
        windows(found);
    }

    bool gone() const { return mood == Hides && alpha == 0; }
    bool drifting() const {
        return std::any_of(drifts.begin(), drifts.end(), [](const auto &d) { return d.second.on.here && d.second.full < .999; });
    }
    // Seconds until something is worth drawing again, or less than 0 for never.
    double rest() const {
        if (flurry > .004 || !powder.empty() || !marks.empty() || alpha != (mood == Hides ? 0 : 255))
            return 0;
        if (mood == Hides)
            return -1;
        double soon = mood == Falls ? turn - air : 1e9;
        if (!melts && drifting())
            soon = std::min(soon, (next - now) / hurry);
        return soon > 1e8 ? -1 : std::max(.05, soon);
    }

    // `dt` moves what falls. `passed` is the time that went by, also with the lid closed: what settles is that much deeper.
    void step(double dt, double passed) {
        now += passed * hurry;
        if (now >= next) {
            const int times = 1 + int((now - next) / Often);
            next += times * Often;
            for (auto &[_, d] : drifts)
                grow(d, times);
        }
        if (mood == Falls) {
            air += passed;
            if (air >= turn) {
                falls = hurry > 1 || !falls;
                turn = air + (falls ? between(120, 240) : between(150, 420));
            }
        }
        // It begins and ends slowly by itself. When it has to go, it goes.
        const double want = mood == Falls && falls ? 1 : 0;
        flurry += std::clamp(want - flurry, -dt / (mood == Falls ? 14 : 1.2), dt / 9);
        alpha = std::clamp(alpha + int(std::lround((mood == Hides ? -1 : 1) * dt * 400)), 0, 255);
        for (auto &p : powder) {
            p.age += dt;
            p.vy += 130 * unit * dt;
            p.x += p.vx * dt;
            p.y += p.vy * dt;
        }
        std::erase_if(powder, [&](const Powder &p) { return p.age > p.life || p.y > h; });
        for (auto &m : marks)
            m.age += dt / m.life();
        std::erase_if(marks, [](const Mark &m) { return m.age >= 1; });
        if (flurry <= .004)
            return;
        breeze += dt;
        const double wind = std::sin(breeze * .11) * .55 + std::sin(breeze * .037 + 2) * .45;
        const int active = int(std::lround(flurry * flakes.size()));
        for (size_t i = 0; i < flakes.size(); ++i) {
            auto &f = flakes[i];
            if (f.y < -1e5) {
                if (int(i) < active)
                    f.y = -between(8, h / unit * .7) * unit;
                continue;
            }
            const double speed = (14 + 46 * f.depth) * (.55 + .45 * f.pace) * unit;
            const double was = f.y;
            f.y += speed * dt;
            f.x += (wind * (6 + 17 * f.depth) + std::sin(breeze * (.5 + f.pace * .6) + f.phase) * (4 + 7 * f.depth)) * unit * dt;
            if (f.x < -8 * unit)
                f.x += w + 16 * unit;
            if (f.x > w + 8 * unit)
                f.x -= w + 16 * unit;
            bool down = f.y > h + 8 * unit;
            if (melts) {
                const double here = (Melt + .16 * f.kind - .05) * h;
                if (was < here && f.y >= here && !hidden(f.x, here, 0))
                    marks.push_back({'s', f.x, here, f.depth, f.kind, 0, 0});
            } else if (const Wink *g = ground(f.x)) {
                const double here = landing(f, *g);
                if (here < h && was < here && f.y >= here) {
                    if (!hidden(f.x, here, 0))
                        marks.push_back({g->kind == Wink::Ring ? 'r' : 'g', f.x, here, f.depth, f.kind,
                                         blend(g->color, g->close, std::clamp((here / h - g->n[2]) / (g->n[3] - g->n[2]) * 1.5, 0., 1.)), 0});
                    down = true;
                }
            }
            for (const auto &k : winks) {
                if (k.kind != Wink::Eclipse)
                    continue;
                const double cx = k.n[0] * w, cy = k.n[1] * h, r = k.n[2] * h, off = std::hypot(f.x - cx, f.y - cy);
                if (off >= r)
                    continue;
                const double x = cx + (f.x - cx) / std::max(off, 1.) * r, y = cy + (f.y - cy) / std::max(off, 1.) * r;
                if (off > r * .9 && !hidden(x, y, 0))
                    marks.push_back({'b', x, y, f.depth, f.kind, blend(k.color, k.close, f.depth), 0});
                down = true;
            }
            if (down) {
                f.y = int(i) < active ? -between(8, 60) * unit : -1e6;
                f.x = unit_() * w;
            }
        }
    }

    // Draws into this buffer what changed since it was last on the screen. -> what changed since the last frame.
    std::vector<Rect> paint(uint32_t *pixels, Buffer &buffer, Buffer &other, std::vector<Rect> &shown) {
        if (buffer.fresh) {
            std::fill_n(pixels, size_t(w) * h, 0);
            buffer.drawn.clear();
            buffer.late.clear();
        }
        if (alpha != painted)
            for (auto &[_, d] : drifts)
                if (d.on.here)
                    changed.push_back(bounds(d));
        painted = alpha;
        other.late.insert(other.late.end(), changed.begin(), changed.end());
        std::vector<Rect> dirty = buffer.drawn;
        dirty.insert(dirty.end(), buffer.late.begin(), buffer.late.end());
        dirty.insert(dirty.end(), changed.begin(), changed.end());
        if (buffer.fresh)
            for (auto &[_, d] : drifts)
                if (d.on.here)
                    dirty.push_back(bounds(d));
        buffer.late.clear();
        for (const auto &r : dirty)
            for (int y = r.y; y < r.y + r.h; ++y)
                std::fill_n(pixels + size_t(y) * w + r.x, r.w, 0);
        for (const auto &[_, d] : drifts)
            if (d.on.here)
                for (const auto &r : dirty)
                    lay(pixels, d, r);
        std::vector<Rect> drawn;
        for (const auto &m : marks)
            mark(pixels, m, drawn);
        const double melt = melts ? Melt : 9;
        for (size_t i = 0; i < flakes.size(); ++i) {
            const auto &f = flakes[i];
            if (f.y < -20 * unit || flurry <= .004)
                continue;
            double size = (.8 + 2.9 * f.depth) * unit * (.8 + .4 * f.kind);
            // On a hot Deck it doesn't get all the way down.
            const double left = std::clamp((melt + .16 * f.kind - f.y / h) / .14, 0., 1.);
            double strong = (.50 + .26 * f.kind - .10 * f.depth) * std::min(1., flurry * 1.6) * left;
            if (strong <= .01 || hidden(f.x, f.y, size + 2))
                continue;
            const double soft = 1.0 + 2.6 * f.depth * f.depth;
            double x = f.x, crescent = 0;
            Tone tone = color;
            for (const auto &k : winks) {
                double b = 0;
                if (k.kind == Wink::Light) {
                    // The light falls down from the line, so it stays on a flake a little longer below it.
                    const double off = f.y - k.at(f.x / w) * h;
                    b = 1 - std::abs(off) / (k.n[0] * h * (off < 0 ? 1 : 4));
                } else if (k.kind == Wink::Lamp)
                    b = 1 - std::hypot(f.x - k.n[0] * w, f.y - k.n[1] * h) / (k.n[2] * h);
                if (b > 0) {
                    static constexpr uint32_t rainbow[] = {0xff6b5f, 0xffb04a, 0xffe066, 0x6fe08a, 0x57c7ff, 0xb48cff};
                    b = b * b * (3 - 2 * b);
                    const Tone lit = tint(k.color ? k.color : rainbow[i % 6]);
                    for (int c = 0; c < 3; ++c)
                        tone[c] += float((lit[c] - tone[c]) * b * .9);
                    strong = std::min(1., strong * (1 + .9 * b));
                    size *= 1 + .3 * b;
                }
                if (k.kind == Wink::Crescent) {
                    const double in = std::min({f.x / w - k.n[0], k.n[1] - f.x / w, f.y / h - k.n[2], k.n[3] - f.y / h}) / .09 - .5 * f.kind;
                    if (in > 0) {
                        crescent = std::min(1., in);
                        crescent *= crescent * (3 - 2 * crescent);
                        sliver(pixels, f.x, f.y, (3.2 + 5.6 * f.depth) * unit * (.8 + .4 * f.kind), soft, .85 * crescent * std::min(1., flurry * 1.6) * alpha / 255, drawn, tint(blend(k.color, k.close, f.kind)));
                    }
                }
                if (k.kind == Wink::Slip && std::abs(f.y - k.at(f.x / w) * h) < k.n[0] * h) {
                    uint32_t q = uint32_t(i) * 2654435761u ^ uint32_t(f.y / (3.5 * unit)) * 40503u;
                    q = (q ^ q >> 13) * 0x5bd1e995u;
                    x += ((q >> 22) / 1023. - .5) * 46 * unit;
                    dot(pixels, x - 2.4 * unit, f.y, size, soft, strong * alpha / 255, drawn, tint(0x19f0ff));
                    dot(pixels, x + 2.4 * unit, f.y, size, soft, strong * alpha / 255, drawn, tint(0xff2d8f));
                }
            }
            if (const Wink *g = melts ? nullptr : ground(f.x); g && g->n[4] > 0) {
                // Its reflection rises to meet it.
                const double here = landing(f, *g), left_ = here - f.y, reach = (22 + 70 * f.depth) * unit;
                if (here < h && left_ > 0 && left_ < reach && here + left_ < h)
                    dot(pixels, f.x, here + left_ * .92, size * .95, soft + .8, strong * g->n[4] * (1 - left_ / reach) * alpha / 255, drawn, tone);
            }
            if (crescent < 1)
                dot(pixels, x, f.y, size * (.5 + .5 * left), soft, strong * (1 - crescent) * alpha / 255, drawn, tone);
        }
        for (const auto &p : powder)
            dot(pixels, p.x, p.y, p.size, .8, p.strong * (1 - p.age / p.life) * alpha / 255, drawn, color);
        std::vector<Rect> damage = buffer.fresh ? std::vector<Rect>{{0, 0, w, h}} : shown;
        damage.insert(damage.end(), drawn.begin(), drawn.end());
        damage.insert(damage.end(), changed.begin(), changed.end());
        changed.clear();
        buffer.fresh = false;
        buffer.drawn = shown = drawn;
        return damage;
    }

  private:
    struct Flake {
        double x, y, depth, phase, pace, kind;
    };
    struct Powder {
        double x, y, vx, vy, size, strong, age, life;
    };
    // What a flake leaves where it lands: a ring, a glow, a wisp of steam, or a bead of light on the rim of a dark sun.
    struct Mark {
        char kind;
        double x, y, depth, other;
        uint32_t color;
        double age;
        double life() const { return kind == 'r' ? 1.8 : kind == 'g' ? 1.7 : 1.3; }
    };
    struct Drift {
        Window on;
        std::vector<float> shape, height;
        std::vector<float> base;  // For a ledge in the picture: how far below on.y it is. A window's edge is straight.
        double deep, full;
    };
    static constexpr double Often = 20;  // Seconds between two looks at the drifts.
    double unit, hurry;
    std::mt19937 rng;
    bool melts, falls = true;
    using Tone = std::array<float, 3>;
    static constexpr double Melt = .72;  // How far down it gets on a hot Deck.
    Tone color;
    std::string picture;
    std::vector<Wink> winks;
    std::vector<Mark> marks;
    double flurry = 1, turn, now = 0, next = 2, air = 0, breeze = 0;
    int alpha = 0, painted = 0;
    std::vector<Flake> flakes;
    std::vector<Powder> powder;
    std::map<std::string, Drift> drifts;
    std::vector<Rect> changed;

    double unit_() { return std::generate_canonical<double, 24>(rng); }
    double between(double a, double b) { return a + (b - a) * unit_(); }

    static Tone tint(uint32_t c) { return {(c >> 16 & 255) / 255.f, (c >> 8 & 255) / 255.f, (c & 255) / 255.f}; }
    static uint32_t blend(uint32_t a, uint32_t b, double t) {
        uint32_t out = 0;
        for (int s = 0; s < 24; s += 8)
            out |= uint32_t(std::lround((a >> s & 255) * (1 - t) + (b >> s & 255) * t)) << s;
        return out;
    }
    const Wink *ground(double x) const {
        for (const auto &k : winks)
            if (k.kind <= Wink::Glow && x >= k.n[0] * w && x <= k.n[1] * w)
                return &k;
        return nullptr;
    }
    // Small flakes are far away and come down near the horizon. The closest pass in front of all of it.
    double landing(const Flake &f, const Wink &g) const { return h * (g.n[2] + (g.n[3] - g.n[2]) * (.02 + 1.2 * std::pow(f.depth, .8))); }

    // Another picture: "=KIND,COLOR,CLOSE,N,N,N,N,N/X:Y,X:Y,...", each after a ";".
    void behold(const std::string &said) {
        winks.clear();
        marks.clear();
        std::erase_if(drifts, [&](const auto &d) {
            if (d.first[0] == '=')
                changed.push_back(bounds(d.second));
            return d.first[0] == '=';
        });
        for (size_t at = said.find('='); at != std::string::npos; at = said.find('=', at + 1)) {
            static const char *kinds[] = {"ring", "glow", "light", "slip", "lamp", "ledge", "eclipse", "crescent"};
            char kind[12];
            int used = 0;
            Wink k{};
            const char *from = said.c_str() + at + 1;
            if (sscanf(from, "%11[^,;],%x,%x,%lf,%lf,%lf,%lf,%lf/%n", kind, &k.color, &k.close, k.n, k.n + 1, k.n + 2, k.n + 3, k.n + 4, &used) != 8)
                continue;
            const auto known = std::find_if(std::begin(kinds), std::end(kinds), [&](const char *name) { return !strcmp(name, kind); });
            if (known == std::end(kinds) || !used)
                continue;
            k.kind = Wink::Kind(known - std::begin(kinds));
            double x, y;
            for (from += used; sscanf(from, "%lf:%lf%n", &x, &y, &used) == 2; from += *from == ',') {
                k.line.push_back({x, y});
                from += used;
            }
            if (k.kind != Wink::Ledge)
                winks.push_back(std::move(k));
            else if (k.line.size() > 1)
                ledge("=" + std::to_string(at), k);
        }
    }
    void ledge(const std::string &id, const Wink &k) {
        const int x0 = std::max(0, int(k.line.front().first * w)), x1 = std::min(w, int(k.line.back().first * w));
        double top = 1e9;
        for (const auto &[_, y] : k.line)
            top = std::min(top, y * h);
        if (x1 - x0 < 4 || top < 0 || top >= h)
            return;
        Drift d{{id, double(x0), std::floor(top), double(x1 - x0), 0, true}, {}, {}, {}, k.n[0], 0};
        for (int i = 0; i < x1 - x0; ++i) {
            const double end = std::clamp((std::min(i, x1 - x0 - 1 - i) / unit) / 5, 0., 1.);
            d.shape.push_back(float((.8 + .2 * std::sin(i / unit / 6.1 + x0)) * end * (2 - end)));
            d.base.push_back(float(k.at((x0 + i + .5) / w) * h - d.on.y));
        }
        d.height.resize(d.shape.size());
        drifts.emplace(id, std::move(d));
    }

    void windows(const std::vector<Window> &found) {
        for (auto it = drifts.begin(); it != drifts.end();) {
            if (it->first[0] == '=') {
                ++it;
                continue;
            }
            auto &d = it->second;
            const auto now = std::find_if(found.begin(), found.end(), [&](const Window &o) { return o.id == it->first; });
            if (now != found.end() && (!now->here || now->sits(d.on))) {
                if (now->here != d.on.here)
                    changed.push_back(bounds(d));
                d.on.here = now->here;
                ++it;
                continue;
            }
            if (d.on.here) {
                shed(d);
                changed.push_back(bounds(d));
            }
            it = drifts.erase(it);
        }
        for (const auto &one : found) {
            const int n = std::min<int>(w, one.x + one.w) - std::max<int>(0, one.x);
            if (!one.here || n < 80 * unit || one.y < 4 * unit || one.y > h || drifts.count(one.id))
                continue;
            // Soft uneven heaps, a little higher in some places, down to nothing at the round corners.
            double room = one.y / unit;
            for (const auto &o : found)
                if (o.here && o.y + o.h <= one.y && o.x < one.x + one.w && one.x < o.x + o.w)
                    room = std::min(room, (one.y - o.y - o.h) / unit - Border);
            Drift d{one, {}, {}, {}, std::clamp(room - Border - 1, 1., Deep), 0};
            const double a = unit_() * 40, b = unit_() * 40, lean = between(-.25, .25);
            d.shape.resize(n);
            d.height.resize(n);
            for (int i = 0; i < n; ++i) {
                const double x = i / unit, end = std::clamp((std::min(i, n - 1 - i) / unit - 9) / 26, 0., 1.);
                const double heaps = .62 + .20 * std::sin(x / 61 + a) + .13 * std::sin(x / 23.7 + b) + .05 * std::sin(x / 7.3 + a * b);
                d.shape[i] = float(heaps * (1 + lean * (2. * i / n - 1)) * end * (2 - end));
            }
            drifts.emplace(one.id, std::move(d));
        }
    }
    // It lies on the window's border, which is drawn over us, and never fills the gap to what is above.
    static constexpr double Border = 2, Deep = 9;

    Rect bounds(const Drift &d) const {
        const int x = std::max(0, int(d.on.x)), top = std::max(0, int(d.on.y - (d.deep + Border + 2) * unit));
        const double low = d.base.empty() ? 0 : *std::max_element(d.base.begin(), d.base.end());
        return {x, top, int(d.height.size()), std::min(h, int(d.on.y + low + 2 * unit)) - top};
    }
    void grow(Drift &d, int times) {
        if (melts || d.full > .999)
            return;
        // Quick at first, then slower: about half after twenty minutes and nearly all of it after an hour and a half.
        for (; times > 0 && d.full < .06; --times)
            d.full += .06;
        d.full = 1 - (1 - d.full) * std::pow(1 - .0115, times);
        bool grew = false;
        for (size_t i = 0; i < d.height.size(); ++i) {
            const float to = float(d.shape[i] * d.full * d.deep * unit);
            grew |= int(to * 8) != int(d.height[i] * 8);
            d.height[i] = to;
        }
        if (grew && d.on.here)
            changed.push_back(bounds(d));
    }
    void shed(const Drift &d) {
        double heap = 0;
        for (float v : d.height)
            heap += v;
        const int n = std::min(130, int(heap / unit / unit / 9));
        for (int i = 0; i < n; ++i) {
            const size_t at = rng() % d.height.size();
            if (d.height[at] < .4)
                continue;
            powder.push_back({std::max(0., d.on.x) + at, d.on.y - Border * unit - d.height[at] * unit_(), between(-9, 9) * unit, between(2, 26) * unit,
                              between(.55, 1.35) * unit, between(.5, .95), 0, between(.7, 1.5)});
        }
    }
    bool hidden(double x, double y, double r) const {
        for (const auto &[_, d] : drifts)
            if (d.on.here && d.base.empty() && x - r > d.on.x && x + r < d.on.x + d.on.w && y - r > d.on.y && y + r < d.on.y + d.on.h)
                return true;
        return false;
    }
    static uint32_t mix(double a, const Tone &tone, double shade = 0) {
        // In the shade snow turns blue.
        const auto part = [&](int c) { return uint32_t(std::lround(255 * a * tone[c] * (1 - shade * (.40 - .15 * c)))); };
        return uint32_t(std::lround(255 * a)) << 24 | part(0) << 16 | part(1) << 8 | part(2);
    }
    static uint32_t over(uint32_t top, uint32_t under) {
        const uint32_t k = 255 - (top >> 24);
        uint32_t out = 0;
        for (int s = 0; s < 32; s += 8)
            out |= std::min(255u, (top >> s & 255) + ((under >> s & 255) * k + 127) / 255) << s;
        return out;
    }
    void lay(uint32_t *pixels, const Drift &d, const Rect &r) const {
        const Rect all = bounds(d);
        const int x0 = std::max(all.x, r.x), x1 = std::min(all.x + all.w, r.x + r.w);
        const int y0 = std::max(all.y, r.y), y1 = std::min(all.y + all.h, r.y + r.h);
        for (int x = x0; x < x1; ++x) {
            const double height = d.height[x - all.x], lies = std::min(1., height / 1.2);
            const bool window = d.base.empty();  // It covers what is below its edge.
            const double foot = window ? h : d.on.y + d.base[x - all.x], top = (window ? d.on.y - Border * unit * lies : foot) - height;
            if (height < .15)
                continue;
            for (int y = std::max(y0, int(top) - 1); y < std::min<double>(y1, foot + 1); ++y) {
                const double much = std::clamp(y + 1 - top, 0., 1.) * std::clamp(foot + .5 - y, 0., 1.) * lies;
                const double depth = std::clamp((y - top) / (Deep * unit), 0., 1.);
                if (much > 0)
                    pixels[size_t(y) * w + x] = mix(much * .97 * alpha / 255, color, depth);
            }
        }
    }
    void mark(uint32_t *pixels, const Mark &m, std::vector<Rect> &drawn) const {
        const double left = 1 - m.age, open = 1 - left * left, much = alpha / 255.;
        if (m.kind == 's')
            return dot(pixels, m.x + std::sin(m.age * 5 + m.other * 6) * 2.5 * unit, m.y - (9 + 15 * m.other) * open * unit, (1 + 3.2 * open + 2 * m.depth) * unit, 3.2,
                       .46 * std::sin(3.1416 * std::sqrt(m.age)) * much, drawn, color);
        const Tone tone = tint(m.color);
        if (m.kind == 'b') {
            const double shine = std::min(1., m.age / .12) * std::pow(left, 1.6) * much, size = .6 + .8 * m.depth;
            dot(pixels, m.x, m.y, 2.6 * size * unit, 15 * size, .9 * shine, drawn, tone);
            dot(pixels, m.x, m.y, (1.5 + 2 * size) * unit, 1.4, shine, drawn, tint(0xfffbef));
            return;
        }
        if (m.kind == 'r')
            return oval(pixels, m, (2 + (8 + 26 * m.depth) * open) * unit, .27, drawn, [&](double u, double v, double rx, double ry) {
                const double q = std::hypot(u, v), slope = q > .1 ? std::hypot(u / rx, v / ry) / q : 1;
                return .62 * much * std::pow(left, 1.4) * std::clamp(std::max(.5, .62 * unit) + .5 - std::abs(q - 1) / slope, 0., 1.);
            }, tone);
        // The spot, and the line of the floor that runs through it.
        oval(pixels, m, (15 + 60 * m.depth) * (.7 + .5 * open) * unit, .26, drawn, [&](double u, double v, double, double) {
            const double spot = std::max(0., 1 - (u * u + v * v) * 4), streak = std::max(0., 1 - u * u) * std::max(0., 1 - v * v * 30);
            return much * std::pow(left, 1.5) * std::max(.8 * spot * spot, .95 * streak * streak);
        }, tone);
        dot(pixels, m.x, m.y, (.7 + 1.6 * m.depth) * unit, 1.2, .8 * left * left * left * much, drawn, color);
    }
    template <class Much> void oval(uint32_t *pixels, const Mark &m, double rx, double flat, std::vector<Rect> &drawn, Much &&much, const Tone &tone) const {
        const double ry = std::max(1., rx * flat);
        const int x0 = std::max(0, int(m.x - rx - 1)), y0 = std::max(0, int(m.y - ry - 1));
        const int x1 = std::min(w, int(m.x + rx) + 2), y1 = std::min(h, int(m.y + ry) + 2);
        if (x0 >= x1 || y0 >= y1)
            return;
        for (int py = y0; py < y1; ++py)
            for (int px = x0; px < x1; ++px) {
                const double a = much((px + .5 - m.x) / rx, (py + .5 - m.y) / ry, rx, ry);
                if (a > .004) {
                    auto &out = pixels[size_t(py) * w + px];
                    out = over(mix(a, tone), out);
                }
            }
        drawn.push_back({x0, y0, x1 - x0, y1 - y0});
    }
    // A thin moon, lit from below on the left. Far ones are small and soft.
    void sliver(uint32_t *pixels, double x, double y, double r, double soft, double strong, std::vector<Rect> &drawn, const Tone &tone) const {
        const double edge = std::max(1., .45 * soft * unit), reach = r + edge;
        const int x0 = std::max(0, int(x - reach)), y0 = std::max(0, int(y - reach));
        const int x1 = std::min(w, int(x + reach) + 2), y1 = std::min(h, int(y + reach) + 2);
        if (x0 >= x1 || y0 >= y1)
            return;
        for (int py = y0; py < y1; ++py)
            for (int px = x0; px < x1; ++px) {
                const double dx = px + .5 - x, dy = py + .5 - y;
                const double lit = std::clamp((r - std::hypot(dx, dy)) / edge + .5, 0., 1.);
                const double dark = std::clamp((r * 1.02 - std::hypot(dx - r * .34, dy + r * .34)) / edge + .5, 0., 1.);
                const double a = strong * lit * (1 - dark);
                if (a > .004) {
                    auto &out = pixels[size_t(py) * w + px];
                    out = over(mix(a, tone), out);
                }
            }
        drawn.push_back({x0, y0, x1 - x0, y1 - y0});
    }
    void dot(uint32_t *pixels, double x, double y, double r, double soft, double strong, std::vector<Rect> &drawn, const Tone &tone) const {
        const double reach = r + soft * unit;
        const int x0 = std::max(0, int(x - reach)), y0 = std::max(0, int(y - reach));
        const int x1 = std::min(w, int(x + reach) + 2), y1 = std::min(h, int(y + reach) + 2);
        if (x0 >= x1 || y0 >= y1)
            return;
        for (int py = y0; py < y1; ++py)
            for (int px = x0; px < x1; ++px) {
                const double d = std::hypot(px + .5 - x, py + .5 - y);
                const double edge = std::clamp((reach - d) / (reach - std::max(0., r - soft * unit)), 0., 1.);
                const double a = strong * edge * edge * (3 - 2 * edge);
                if (a > .004) {
                    auto &out = pixels[size_t(py) * w + px];
                    out = over(mix(a, tone), out);
                }
            }
        drawn.push_back({x0, y0, x1 - x0, y1 - y0});
    }
};

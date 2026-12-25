// SPDX-License-Identifier: MIT
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <random>
#include <stdexcept>
#include <vector>
#include <string>

struct Rect {
    int x, y, w, h;
};
// The compositor draws its scene once for every damage box, so a commit names a
// few larger boxes. Boxes join when that adds no area, then nearest first.
inline void joinRects(std::vector<Rect> &q, size_t most = 12) {
    auto both = [](const Rect &a, const Rect &b) {
        int x = std::min(a.x, b.x), y = std::min(a.y, b.y);
        return Rect{x, y, std::max(a.x + a.w, b.x + b.w) - x, std::max(a.y + a.h, b.y + b.h) - y};
    };
    auto area = [](const Rect &r) { return long(r.w) * r.h; };
    while (q.size() > 1) {
        size_t first = 0, second = 1;
        long best = area(both(q[0], q[1])) - area(q[0]) - area(q[1]);
        for (size_t i = 0; i < q.size(); ++i)
            for (size_t j = i + 1; j < q.size(); ++j)
                if (long g = area(both(q[i], q[j])) - area(q[i]) - area(q[j]); g < best)
                    best = g, first = i, second = j;
        if (q.size() <= most && best > 0)
            break;
        q[first] = both(q[first], q[second]);
        q[second] = q.back();
        q.pop_back();
    }
}
struct Column {
    int x, offset, depth, size, head, length, phase, period, first, count;
    std::vector<int> glyph;
};

struct Scene {
    int w, h, tick = 0;
    std::mt19937 rng;
    std::vector<uint8_t> atlas;
    // All columns in one depth sample the same atlas coordinates.
    std::vector<int> sampleX[3], sampleY[3];
    std::vector<Column> columns;
    std::vector<int> cells;
    std::vector<uint32_t> paper;
    uint32_t accent, headColor;
    int glyphs;
    int pick(int n) { return rng() % n; }

    Scene(int width, int height, const char *file, unsigned seed, uint32_t accent, uint32_t bg,
          uint32_t headColor)
        : w(width), h(height), rng(seed), accent(accent), headColor(headColor) {
        std::ifstream in(file, std::ios::binary);
        atlas.assign(std::istreambuf_iterator<char>(in), {});
        glyphs = atlas.size() / (52 * 64 * 3);
        if (!glyphs || atlas.size() != size_t(glyphs) * 52 * 64 * 3)
            throw std::runtime_error("invalid rain glyph atlas");
        paper.resize(h);
        for (int y = 0; y < h; ++y)
            paper[y] = 0xff000000 | (bg & 0xff00ff) | (std::min(255, int((bg >> 8) & 255) + y * 6 / h) << 8);
        for (int x = 0; x < w;) {
            int roll = pick(100), d = roll < 57 ? 0 : roll < 84 ? 1 : 2;
            int s = std::max(7, int(h * (d == 0 ? .016 : d == 1 ? .024 : .036)));
            if (sampleX[d].empty()) {
                int width = std::max(1, s * 4 / 5);
                for (int i = 0; i < width; ++i)
                    sampleX[d].push_back(i * 52 / width);
                for (int i = 0; i < s; ++i)
                    sampleY[d].push_back((i * 64 / s) * 52);
            }
            int len = 16 + pick(19) + 3 * d, count = h / s + 2;
            int period = (d == 0 ? 6 : d == 1 ? 3 : 2) + pick(3);
            Column c{x,      -pick(s),          d,     s, pick(count + len), len, pick(period),
                     period, int(cells.size()), count, {}};
            c.glyph.resize(count);
            for (int &g : c.glyph)
                g = pick(glyphs);
            cells.resize(cells.size() + count);
            columns.push_back(std::move(c));
            x += std::max(1, s * 4 / 5) + pick(std::max(2, s / 2));
        }
        step();
    }

    void step() {
        ++tick;
        for (auto &c : columns) {
            if ((tick + c.phase) % c.period == 0) {
                if (++c.head > c.count + c.length) {
                    c.head = -pick(12);
                    c.length = 15 + pick(20) + 3 * c.depth;
                    c.period = (c.depth == 0 ? 6 : c.depth == 1 ? 3 : 2) + pick(3);
                }
                if (c.head >= 0 && c.head < c.count)
                    c.glyph[c.head] = pick(glyphs);
            }
            for (int r = 0; r < c.count; r++) {
                int age = c.head - r, cell = 0;
                if (age >= 0 && age < c.length) {
                    if (age > 1 && pick(140) == 0)
                        c.glyph[r] = pick(glyphs);
                    // Smooth decay makes advancing columns one contiguous damage run.
                    int light = age == 0 ? 255 : 8 + 186 * (c.length - age) / c.length;
                    cell = c.glyph[r] * 256 + light;
                }
                // Interleave the two halves of the output. The head moves at most once
                // in two ticks, so no glyph step is skipped. Pacer can now keep a
                // frame's pre-blur damage on one side of the desktop.
                if (tick == 1 || (c.x < w / 2) == bool(tick % 2))
                    cells[c.first + r] = cell;
            }
        }
    }

    // Each buffer remembers its own contents. Damage is relative to the last *presented* frame.
    // Clip right and bottom cells before indexing either shared memory or the atlas.
    std::vector<Rect> paint(uint32_t *pixels, std::vector<int> &bufferCells,
                            const std::vector<int> &presented, int alpha = 255) {
        bool fresh = bufferCells.empty() || alpha != 255;
        if (fresh) {
            for (int y = 0; y < h; y++)
                std::fill_n(pixels + y * w, w, paper[y]);
            bufferCells.assign(cells.size(), -1);
        }
        std::vector<Rect> damage;
        for (auto &c : columns) {
            const auto &xs = sampleX[c.depth], &ys = sampleY[c.depth];
            int width = int(xs.size());
            for (int row = 0; row < c.count; row++) {
                int i = c.first + row;
                int value = cells[i];
                const bool changed = !presented.empty() && value != presented[i];
                const bool repaint = bufferCells[i] != value && !(fresh && !value);
                if (!changed && !repaint)
                    continue;
                int top = c.offset + row * c.size;
                Rect b{c.x, std::max(0, top), std::min(width, w - c.x),
                       std::min(h, top + c.size) - std::max(0, top)};
                if (b.h <= 0)
                    continue;
                if (changed) {
                    if (!damage.empty() && damage.back().x == b.x && damage.back().y + damage.back().h == b.y)
                        damage.back().h += b.h;
                    else
                        damage.push_back(b);
                }
                if (!repaint)
                    continue;
                int level = value & 255;
                uint32_t color = level == 255 ? headColor : accent;
                int light = (c.depth == 0 ? 132 : c.depth == 1 ? 195 : 252) * level / 255;
                auto mask = atlas.data() + ((value >> 8) * 3 + c.depth) * 52 * 64;
                for (int y = b.y; y < b.y + b.h; y++) {
                    auto dst = pixels + y * w + b.x;
                    if (!value) {
                        std::fill_n(dst, b.w, paper[y]);
                        continue;
                    }
                    int gain = light * (y % 3 == 0 ? 225 : 255) / 255;
                    auto line = mask + ys[y - top];
                    for (int x = 0; x < b.w; x++) {
                        int intensity = line[xs[x]] * gain / 255;
                        int red = ((color >> 16) * intensity >> 8) + ((paper[y] >> 16) & 255);
                        int green = (((color >> 8) & 255) * intensity >> 8) + ((paper[y] >> 8) & 255);
                        int blue = ((color & 255) * intensity >> 8) + (paper[y] & 255);
                        dst[x] = 0xff000000 | (std::min(255, red) << 16) | (std::min(255, green) << 8) |
                                 std::min(255, blue);
                    }
                }
            }
        }
        bufferCells = cells;
        if (alpha != 255) {
            for (int i = 0; i < w * h; i++) {
                uint32_t v = pixels[i];
                pixels[i] = (uint32_t(alpha) << 24) | (((v >> 16 & 255) * alpha / 255) << 16) |
                            (((v >> 8 & 255) * alpha / 255) << 8) | ((v & 255) * alpha / 255);
            }
            bufferCells.clear();
        }
        if (presented.empty() || alpha != 255)
            return {{0, 0, w, h}};
        return damage;
    }
};

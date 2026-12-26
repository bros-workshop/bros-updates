// SPDX-License-Identifier: MIT
// Moonshine: the moth breathes now and then, lends a window its light, flares when it gets it back, and leans towards the
// pointer the way moths do. On the shelf the ones still corked sleep, each in its own time, and stir when a window closes.
// Under the moon the light runs over the moon instead.
//
// It also sees the gold dust the pointer sheds (fluid/effects/fairydust.c), every light of it where it really is: the wet
// floor and the water mirror it, each facet of a bottle that faces it catches a glint, and a moth it lands on shakes it off.
//
// Nothing here is a picture of its own. A Patch is a piece of the Deck's wallpaper, drawn again a little bent and a little
// brighter or darker. How the wings move comes from small maps made with the real moth (longboard/tools/moonshine/motion.py).
#pragma once
#include "../living.hpp"
#include <csetjmp>
#include <cstdio>
#include <functional>
#include <immintrin.h>
#include <jpeglib.h>
#include <random>

namespace moonshine {

inline double ease(double x) { return x = std::clamp(x, 0., 1.), x * x * (3 - 2 * x); }
inline double bump(double x) { return std::exp(-x * x); }

// Sixteen pixels of a row: where in the source they start and how they go on (16.16 texels a pixel), and how bright they
// are (blue, green, red, in 512ths), first and per four pixels.
struct Block {
    int u, w, du, dw;
    int16_t light[3], brighter[3];
};
struct Source {
    const uint32_t *pixels;
    int wide, lastX, lastY;
};

// `Adds` lays light over what is there and covers nothing, so two patches can share a place.
template <bool Adds> inline void block(uint32_t *out, const Block &b, const Source &s) {
    const __m128i zero = _mm_setzero_si128(), solid = _mm_set1_epi32(int(0xff000000));
    for (int i = 0; i < 16; ++i) {
        auto light = [&](int c) { return short((b.light[c] + (i >> 2) * b.brighter[c]) >> 2); };
        const int cu = std::clamp(b.u + i * b.du, 0, s.lastX), cw = std::clamp(b.w + i * b.dw, 0, s.lastY), fu = cu >> 8 & 255, fw = cw >> 8 & 255;
        const uint32_t *at = s.pixels + size_t(cw >> 16) * s.wide + (cu >> 16);
        const __m128i above = _mm_unpacklo_epi8(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(at)), zero);
        const __m128i below = _mm_unpacklo_epi8(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(at + s.wide)), zero);
        __m128i t = _mm_srli_epi16(_mm_add_epi16(_mm_mullo_epi16(above, _mm_set1_epi16(short(256 - fw))), _mm_mullo_epi16(below, _mm_set1_epi16(short(fw)))), 8);
        t = _mm_mullo_epi16(t, _mm_unpacklo_epi64(_mm_set1_epi16(short(256 - fu)), _mm_set1_epi16(short(fu))));
        t = _mm_srli_epi16(_mm_add_epi16(t, _mm_srli_si128(t, 8)), 8);
        t = _mm_srli_epi16(_mm_mullo_epi16(t, _mm_setr_epi16(light(0), light(1), light(2), 0, 0, 0, 0, 0)), 7);
        t = _mm_packus_epi16(t, t);
        out[i] = uint32_t(_mm_cvtsi128_si32(Adds ? _mm_adds_epu8(_mm_cvtsi32_si128(int(out[i])), t) : _mm_or_si128(t, solid)));
    }
}
// The same, four pixels at a time, in steps of a 64th of a pixel.
template <bool Adds> __attribute__((target("avx2"))) inline void block4(uint32_t *out, const Block &b, const Source &s) {
    const __m256i pairs = _mm256_setr_epi8(0, 4, 1, 5, 2, 6, 3, 7, 8, 12, 9, 13, 10, 14, 11, 15, 0, 4, 1, 5, 2, 6, 3, 7, 8, 12, 9, 13, 10, 14, 11, 15);
    const auto channels = [](const int16_t *c) { return int64_t(uint16_t(c[0])) | int64_t(uint16_t(c[1])) << 16 | int64_t(uint16_t(c[2])) << 32; };
    __m256i light = _mm256_set1_epi64x(channels(b.light));
    const __m256i brighter = _mm256_set1_epi64x(channels(b.brighter));
    const __m128i lastX = _mm_set1_epi32(s.lastX), lastY = _mm_set1_epi32(s.lastY), zero = _mm_setzero_si128(), wide = _mm_set1_epi32(s.wide), low = _mm_set1_epi32(63);
    const __m128i du = _mm_set1_epi32(4 * b.du), dw = _mm_set1_epi32(4 * b.dw), solid = _mm_set1_epi32(int(0xff000000));
    __m128i u = _mm_setr_epi32(b.u, b.u + b.du, b.u + 2 * b.du, b.u + 3 * b.du), w = _mm_setr_epi32(b.w, b.w + b.dw, b.w + 2 * b.dw, b.w + 3 * b.dw);
    for (int i = 0; i < 16; i += 4, u = _mm_add_epi32(u, du), w = _mm_add_epi32(w, dw), light = _mm256_add_epi16(light, brighter)) {
        const __m128i cu = _mm_min_epi32(_mm_max_epi32(u, zero), lastX), cw = _mm_min_epi32(_mm_max_epi32(w, zero), lastY);
        alignas(16) int at[4];
        _mm_store_si128(reinterpret_cast<__m128i *>(at), _mm_add_epi32(_mm_mullo_epi32(_mm_srli_epi32(cw, 16), wide), _mm_srli_epi32(cu, 16)));
        // One by one: the instruction that gathers them is slow on processors with the fix for Downfall.
        const auto two = [](const uint32_t *p, int a, int b) { return _mm_unpacklo_epi64(_mm_loadl_epi64(reinterpret_cast<const __m128i *>(p + a)), _mm_loadl_epi64(reinterpret_cast<const __m128i *>(p + b))); };
        const auto row = [&](const uint32_t *p) __attribute__((target("avx2"))) { return _mm256_inserti128_si256(_mm256_castsi128_si256(two(p, at[0], at[1])), two(p, at[2], at[3]), 1); };
        const __m128i fu = _mm_and_si128(_mm_srli_epi32(cu, 10), low), fw = _mm_and_si128(_mm_srli_epi32(cw, 10), low);
        // Each lane holds two texels side by side: their channels in turn, left and right, weighed by where between them we are.
        __m256i weigh = _mm256_cvtepu32_epi64(_mm_or_si128(_mm_sub_epi32(_mm_set1_epi32(64), fu), _mm_slli_epi32(fu, 8)));
        weigh = _mm256_or_si256(weigh, _mm256_slli_epi64(weigh, 16)), weigh = _mm256_or_si256(weigh, _mm256_slli_epi64(weigh, 32));
        const __m256i top = _mm256_maddubs_epi16(_mm256_shuffle_epi8(row(s.pixels), pairs), weigh);
        const __m256i foot = _mm256_maddubs_epi16(_mm256_shuffle_epi8(row(s.pixels + s.wide), pairs), weigh);
        __m256i down = _mm256_slli_epi64(_mm256_cvtepu32_epi64(fw), 9);
        down = _mm256_or_si256(down, _mm256_slli_epi64(down, 16)), down = _mm256_or_si256(down, _mm256_slli_epi64(down, 32));
        const __m256i t = _mm256_mulhrs_epi16(_mm256_add_epi16(top, _mm256_mulhrs_epi16(_mm256_sub_epi16(foot, top), down)), light);
        const __m128i four = _mm_packus_epi16(_mm256_castsi256_si128(t), _mm256_extracti128_si256(t, 1));
        const auto place = reinterpret_cast<__m128i *>(out + i);
        _mm_storeu_si128(place, Adds ? _mm_adds_epu8(_mm_loadu_si128(place), four) : _mm_or_si128(four, solid));
    }
}

// Up to sixteen rows of it. Everything in a block changes evenly on the way down, so a row is the one above plus `step`.
struct Tile {
    int u, w, du, dw, light[3], brighter[3];  // the light in 256ths of the above
    Block row() const { return {u, w, du, dw, {int16_t(light[0] >> 8), int16_t(light[1] >> 8), int16_t(light[2] >> 8)}, {int16_t(brighter[0] >> 8), int16_t(brighter[1] >> 8), int16_t(brighter[2] >> 8)}}; }
    void down(const Tile &by) {
        u += by.u, w += by.w, du += by.du, dw += by.dw;
        for (int c = 0; c < 3; ++c)
            light[c] += by.light[c], brighter[c] += by.brighter[c];
    }
};
template <bool Adds> void tile(uint32_t *out, int stride, int rows, Tile t, const Tile &step, const Source &s) {
    for (; rows--; out += stride, t.down(step))
        block<Adds>(out, t.row(), s);
}
template <bool Adds> __attribute__((target("avx2"))) void tile4(uint32_t *out, int stride, int rows, Tile t, const Tile &step, const Source &s) {
    for (; rows--; out += stride, t.down(step))
        block4<Adds>(out, t.row(), s);
}

struct Patch {
    struct Node {
        float x, y, xx, yy, here;  // moved by one radian of lift, by its square; how much of the thing is here
    };
    Rect at{};              // in the buffer
    bool adds = false;      // only extra light: for a flare over something that may be moving
    int gw = 0, gh = 0;
    double cell = 8;        // buffer pixels between nodes
    std::vector<Node> nodes;
    std::vector<uint32_t> source;
    std::vector<uint8_t> brightest;  // in and around each block: where it is dark, before and after, there is nothing to draw
    int across() const { return at.w / 16; }
    int down() const { return at.h / 16; }

    // One piece of the wallpaper (picture pixels), at this screen's size.
    void cut(const LivingScene &scene, const std::string &path, Rect piece) {
        at = {int(std::floor(scene.artX(piece.x))), int(std::floor(scene.artY(piece.y))), int(piece.w * scene.artScale) / 16 * 16, int(piece.h * scene.artScale) / 16 * 16};
        const int shrink = scene.artScale <= .5 ? 2 : 1;
        const Rect want = overlap({piece.x / shrink, piece.y / shrink, piece.w / shrink, piece.h / shrink}, {0, 0, 3840 / shrink, 2160 / shrink});
        std::vector<uint32_t> raw;
        int left = 0, width = 0;
        read(path, shrink, want, raw, left, width);
        source.assign(size_t(at.w + 1) * (at.h + 1), 0xff000000);
        const auto from = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(raw.data()), CAIRO_FORMAT_RGB24, width, want.h, width * 4);
        const auto to = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(source.data()), CAIRO_FORMAT_RGB24, at.w + 1, at.h + 1, (at.w + 1) * 4);
        const auto ctx = cairo_create(to);
        cairo_translate(ctx, scene.artX(left * shrink) - at.x, scene.artY(want.y * shrink) - at.y);
        cairo_scale(ctx, scene.artScale * shrink, scene.artScale * shrink);
        cairo_set_source_surface(ctx, from, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(ctx), CAIRO_FILTER_GOOD);
        cairo_pattern_set_extend(cairo_get_source(ctx), CAIRO_EXTEND_PAD);
        cairo_paint(ctx);
        cairo_destroy(ctx);
        cairo_surface_flush(to);
        cairo_surface_destroy(to);
        cairo_surface_destroy(from);
        // Past the edge of the picture its night goes on: the last row without its stars, not that row stretched out.
        if (piece.y <= 0) {
            const std::vector<uint32_t> row(source.begin() + at.w + 1, source.begin() + 2 * (at.w + 1));
            const int around = int(48 * scene.artScale);
            std::vector<uint8_t> near;
            for (int x = 0; x <= at.w; ++x) {
                source[x] = 0xff000000;
                for (int shift : {0, 8, 16}) {
                    near.clear();
                    for (int k = std::max(0, x - around); k <= std::min(at.w, x + around); ++k)
                        near.push_back(row[k] >> shift & 255);
                    std::nth_element(near.begin(), near.begin() + near.size() / 2, near.end());
                    source[x] |= uint32_t(near[near.size() / 2]) << shift;
                }
            }
        }
    }
    // motion.py's map: the plain part on the left, the squared part on the right.
    void map(const LivingScene &scene, const std::string &path) {
        const auto png = cairo_image_surface_create_from_png(path.c_str());
        if (cairo_surface_status(png) != CAIRO_STATUS_SUCCESS)
            throw std::runtime_error("cannot read " + path);
        gw = cairo_image_surface_get_width(png) / 2, gh = cairo_image_surface_get_height(png);
        cell = 16 * scene.artScale;
        const auto data = cairo_image_surface_get_data(png);
        const int stride = cairo_image_surface_get_stride(png);
        nodes.resize(size_t(gw) * gh);
        for (int y = 0; y < gh; ++y)
            for (int x = 0; x < gw; ++x) {
                const auto row = reinterpret_cast<const uint32_t *>(data + y * stride);
                const uint32_t a = row[x], b = row[x + gw];
                auto part = [&](uint32_t v, int shift, double span) { return float((int(v >> shift & 255) - 128) / 127. * span * scene.artScale); };
                nodes[size_t(y) * gw + x] = {part(a, 16, 1300), part(a, 8, 1300), part(b, 16, 1000), part(b, 8, 1000), (a & 255) / 255.f};
            }
        cairo_surface_destroy(png);
        look();
    }
    // Without a map: `here` for every node, 0 to 1 across the patch.
    void shape(const LivingScene &scene, const std::function<Node(double, double)> &of) {
        cell = std::max(6., 24 * scene.artScale);
        gw = std::max(2, int(at.w / cell) + 2), gh = std::max(2, int(at.h / cell) + 2);
        nodes.resize(size_t(gw) * gh);
        for (int y = 0; y < gh; ++y)
            for (int x = 0; x < gw; ++x)
                nodes[size_t(y) * gw + x] = of((x + .5) * cell / at.w, (y + .5) * cell / at.h);
        look();
    }

    void look() {
        brightest.assign(size_t(across()) * down(), 0);
        for (int j = 0; j < down(); ++j)
            for (int i = 0; i < across(); ++i) {
                uint32_t most = 0;
                for (int y = std::max(0, 16 * j - 8); y < std::min(at.h, 16 * j + 24); ++y)
                    for (int x = std::max(0, 16 * i - 8); x < std::min(at.w, 16 * i + 24); ++x) {
                        const uint32_t p = source[size_t(y) * (at.w + 1) + x];
                        most = std::max({most, p >> 16 & 255, p >> 8 & 255});
                    }
                brightest[size_t(j) * across() + i] = uint8_t(most);
            }
    }

    Node node(double x, double y) const {
        x = std::clamp(x, 0., gw - 1.001), y = std::clamp(y, 0., gh - 1.001);
        const int i = int(x), j = int(y);
        const float u = float(x - i), v = float(y - j);
        const Node &a = nodes[size_t(j) * gw + i], &b = nodes[size_t(j) * gw + i + 1], &c = nodes[size_t(j + 1) * gw + i], &d = nodes[size_t(j + 1) * gw + i + 1];
        auto mix = [&](float Node::*m) { return (a.*m * (1 - u) + b.*m * u) * (1 - v) + (c.*m * (1 - u) + d.*m * u) * v; };
        return {mix(&Node::x), mix(&Node::y), mix(&Node::xx), mix(&Node::yy), mix(&Node::here)};
    }

    struct Now {
        float x, y, light[3];
    };
    std::vector<Now> now;          // at the corners of the blocks
    std::vector<uint8_t> lively;   // which blocks have something to show
    std::vector<uint8_t> rim;      // which corners touch a block that has nothing to show

    // Bend it: the wings lifted by `lift`, leaning by (x, y) pixels, and `glow` times as bright. `glint` can make it
    // brighter here and there: it gets a place in the patch, 0 to 1. Lists the strips that have something to show.
    void bend(std::vector<Rect> &strips, double lift, double x, double y, double glow, const std::function<double(double, double)> &glint = {}) {
        // A little more or less light shows even in the haze around the wings. Motion does not.
        const int dark = std::abs(glow - 1) > .06 ? 14 : 26, w = across(), h = down();
        now.resize(size_t(w + 1) * (h + 1));
        lively.assign(size_t(w) * h, 0);
        for (int j = 0; j <= h; ++j)
            for (int i = 0; i <= w; ++i) {
                const double px = 16 * i / cell - .5, py = 16 * j / cell - .5;
                auto move = [&](const Node &k, double &dx, double &dy) { dx = k.x * lift + k.xx * lift * lift + x * k.here, dy = k.y * lift + k.yy * lift * lift + y * k.here; };
                const Node n = node(px, py);
                double dx, dy;
                move(n, dx, dy);
                if (dx != 0 || dy != 0)
                    move(node(px - dx / cell, py - dy / cell), dx, dy);  // what lands here started over there
                const double g = std::clamp((adds ? 0 : 1) + (glow - 1) * n.here + (glint ? glint(16. * i / at.w, 16. * j / at.h) * n.here : 0), 0., 1.98);
                // Less light goes warmer, the way embers do: blue and green leave first.
                now[size_t(j) * (w + 1) + i] = {float(dx), float(dy), {float(512 * (g < 1 && !adds ? std::pow(g, 2.1) : g)), float(512 * (g < 1 && !adds ? std::pow(g, 1.28) : g)), float(512 * g)}};
            }
        for (int j = 0; j < h; ++j)
            for (int i = 0; i < w; ++i) {
                bool moved = false;
                int most = brightest[size_t(j) * w + i];
                for (int c = 0; c < 4; ++c) {
                    const int ci = i + (c & 1), cj = j + (c >> 1);
                    const Now &n = now[size_t(cj) * (w + 1) + ci];
                    if (std::abs(n.x) + std::abs(n.y) < .06f && std::abs(n.light[2] - (adds ? 0 : 512)) < 2)
                        continue;
                    moved = true;
                    const int si = std::clamp(int(ci - n.x / 16), 0, w - 1), sj = std::clamp(int(cj - n.y / 16), 0, h - 1);
                    most = std::max(most, int(brightest[size_t(sj) * w + si]));
                }
                lively[size_t(j) * w + i] = moved && most >= dark;
            }
        // What moves fades into what doesn't, across one block. Otherwise the haze would end in steps.
        rim.assign(now.size(), 0);
        for (int j = 0; j < h && !adds; ++j)
            for (int i = 0; i < w; ++i)
                if (!lively[size_t(j) * w + i])
                    for (int c = 0; c < 4; ++c)
                        rim[size_t(j + (c >> 1)) * (w + 1) + i + (c & 1)] = 1;
        // One strip for each band, as wide as what is in it. The painter keeps up to eight boxes apart, so none overlap.
        const int side = (h + 7) / 8;
        for (int top = 0; top < h; top += side) {
            int first = w, last = -1;
            for (int j = top; j < std::min(h, top + side); ++j)
                for (int i = 0; i < w; ++i)
                    if (lively[size_t(j) * w + i])
                        first = std::min(first, i), last = std::max(last, i);
            if (last >= first)
                strips.push_back({at.x + 16 * first, at.y + 16 * top, 16 * (last - first + 1), 16 * (std::min(h, top + side) - top)});
        }
    }
    void draw(Canvas &to) const {
        static const bool four = __builtin_cpu_supports("avx2");
        const auto run = adds ? (four ? tile4<true> : tile<true>) : four ? tile4<false> : tile<false>;
        const Rect r = overlap(to.clip, at);
        const int w = across();
        const Source from{source.data(), at.w + 1, (at.w - 1) << 16, (at.h - 1) << 16};
        for (int j = (r.y - at.y) >> 4; j < (r.y + r.h - at.y + 15) >> 4; ++j) {
            const int y = at.y + 16 * j, y0 = std::max(y, r.y), rows = std::min(y + 16, r.y + r.h) - y0;
            for (int i = (r.x - at.x) >> 4; i < (r.x + r.w - at.x + 15) >> 4; ++i) {
                if (!lively[size_t(j) * w + i])
                    continue;
                const Now *top = &now[size_t(j) * (w + 1) + i], *foot = top + w + 1;
                auto row = [&](float v) {
                    auto mix = [&](int side, auto part) { return part(top[side]) + (part(foot[side]) - part(top[side])) * v; };
                    const float x0 = mix(0, [](const Now &n) { return n.x; }), x1 = mix(1, [](const Now &n) { return n.x; });
                    const float y0 = mix(0, [](const Now &n) { return n.y; }), y1 = mix(1, [](const Now &n) { return n.y; });
                    const float sx = (x1 - x0) * 4096, sy = (y1 - y0) * 4096;  // a sixteenth of the way, 16 bits below the point
                    Tile t;
                    t.du = (1 << 16) - int(sx), t.dw = -int(sy);
                    t.u = (16 * i << 16) - int(x0 * 65536 + .5f * sx), t.w = int((16 * j - .5f + 16 * v) * 65536) - int(y0 * 65536 + .5f * sy);
                    for (int c = 0; c < 3; ++c) {
                        const float l0 = mix(0, [c](const Now &n) { return n.light[c]; }), l1 = mix(1, [c](const Now &n) { return n.light[c]; });
                        t.brighter[c] = int((l1 - l0) * 64), t.light[c] = int((l0 + (l1 - l0) / 8 + .5f) * 256);
                    }
                    return t;
                };
                const float v0 = (y0 - y + .5f) / 16;
                // Counted from the top of the block, so a part of one comes out the same as the whole.
                Tile first = row(.5f / 16);
                const Tile last = row(16.5f / 16);
                Tile step{(last.u - first.u) / 16, (last.w - first.w) / 16, (last.du - first.du) / 16, (last.dw - first.dw) / 16, {}, {}};
                for (int c = 0; c < 3; ++c)
                    step.light[c] = (last.light[c] - first.light[c]) / 16, step.brighter[c] = (last.brighter[c] - first.brighter[c]) / 16;
                for (int k = y; k < y0; ++k)
                    first.down(step);
                const int x = at.x + 16 * i, left = std::max(0, r.x - x), right = std::min(16, r.x + r.w - x);
                uint32_t *out = to.pixels + size_t(y0) * to.w + x;
                const uint8_t *edge = &rim[size_t(j) * (w + 1) + i];
                const bool fades = edge[0] | edge[1] | edge[w + 1] | edge[w + 2];
                if (!fades && left == 0 && right == 16) {
                    run(out, to.w, rows, first, step, from);
                    continue;
                }
                uint32_t moved[16 * 16] = {};
                if (!fades)
                    for (int k = 0; k < rows; ++k)
                        std::copy(out + k * to.w + left, out + k * to.w + right, moved + 16 * k + left);
                run(moved, 16, rows, first, step, from);
                for (int q = 0; q < rows; ++q) {
                    uint32_t *line = out + q * to.w;
                    const uint32_t *in_ = moved + 16 * q;
                    if (!fades) {
                        std::copy(in_ + left, in_ + right, line + left);
                        continue;
                    }
                    const float v = v0 + q / 16.f, k0 = 256 * (1 - edge[0] + (edge[0] - edge[w + 1]) * v), k1 = 256 * (1 - edge[1] + (edge[1] - edge[w + 2]) * v);
                    for (int k = left; k < right; ++k) {
                        const uint32_t in = uint32_t(k0 + (k1 - k0) * (k + .5f) / 16), under = line[k], over = in_[k];
                        auto mixed = [&](uint32_t a, uint32_t b) { return ((a & 0xff00ff) * in + (b & 0xff00ff) * (256 - in) + 0x800080) >> 8 & 0xff00ff; };
                        line[k] = mixed(over >> 8, under >> 8) << 8 | mixed(over, under);
                    }
                }
            }
        }
    }

    static void read(const std::string &path, int shrink, Rect want, std::vector<uint32_t> &pixels, int &left, int &width) {
        struct Failed {
            jpeg_error_mgr pub;
            jmp_buf back;
        } failed;
        jpeg_decompress_struct jpeg;
        FILE *file = fopen(path.c_str(), "rb");
        if (!file)
            throw std::runtime_error("cannot read " + path);
        jpeg.err = jpeg_std_error(&failed.pub);
        failed.pub.error_exit = [](j_common_ptr c) { longjmp(reinterpret_cast<Failed *>(c->err)->back, 1); };
        jpeg_create_decompress(&jpeg);
        if (setjmp(failed.back)) {
            jpeg_destroy_decompress(&jpeg);
            fclose(file);
            throw std::runtime_error("cannot read " + path);
        }
        jpeg_stdio_src(&jpeg, file);
        jpeg_read_header(&jpeg, TRUE);
        jpeg.scale_num = 1, jpeg.scale_denom = unsigned(shrink);
        jpeg.out_color_space = JCS_EXT_BGRX;  // cairo's own order
        jpeg_start_decompress(&jpeg);
        JDIMENSION from = JDIMENSION(want.x), across = JDIMENSION(want.w);
        jpeg_crop_scanline(&jpeg, &from, &across);
        left = int(from), width = int(across);
        pixels.resize(size_t(width) * want.h);
        jpeg_skip_scanlines(&jpeg, JDIMENSION(want.y));
        for (int y = 0; y < want.h; ++y) {
            auto line = reinterpret_cast<JSAMPROW>(pixels.data() + size_t(y) * width);
            jpeg_read_scanlines(&jpeg, &line, 1);
        }
        jpeg_destroy_decompress(&jpeg);
        fclose(file);
    }
};

}  // namespace moonshine

struct MoonshineScene : LivingScene {
    using Patch = moonshine::Patch;
    // Seconds since something began; below zero while it is still to come, `none` when it is over.
    static constexpr double none = 1e9;
    // The six facets of a bottle that look this way, and how much of the light each one has caught.
    struct Facets {
        double x, top, foot, half;  // on the picture: middle, body from top to foot, half its width
        double lit[6] = {};
    };
    struct Sleeper {
        double x, foot, tall, half;  // on the picture: middle, foot, height, half its width
        double stir = none, how = 0;
        Patch patch;
        Facets cut{};
    };
    struct Dust {
        double x, y, vx, vy, age, life, size;
    };
    struct Gleam {
        double x, y, across, down, k;  // on the picture
        bool pale;
    };

    const int panel;
    std::mt19937 dice;
    Patch moth, moon, glass;
    std::vector<Sleeper> shelf;
    std::vector<Dust> dust;
    std::vector<AirLight> air;  // on the picture
    std::vector<Gleam> gleams[4];  // by quarter of the picture, so each is one box
    Facets cut{2915, 1600, 1990, 185};
    double landed = 0, patience = 1, shimmer = 0;
    static constexpr int wide = 480;  // the picture's floor, an eighth of its size: where it is wet
    int wetTop = 0;
    std::vector<uint8_t> wet;
    std::vector<float> pool;  // the glow lying in it now, on the same grid
    Rect pools[4]{};          // where it is, by quarter
    double breath = none, deep = .12, next = 3, quiet = 0, flare = none, lent = 0, wait = 0, shiver = none, pour = none, sway = 0;
    bool owed = false, stop = false;
    double toX = 0, toY = 0, leanX = 0, leanY = 0, wasX = -1, wasY = -1;
    std::vector<Rect> strips;
    struct Drawn {
        int kind;  // 0 the moth, 1 a sleeper, 2 the moon, 3 the bottle, 4 a speck of dust, 5 the pointer's dust mirrored
        size_t which;
    };
    std::vector<Drawn> drawn;

    MoonshineScene(int w, int h, const LivingLook &look) : LivingScene(w, h), panel(std::clamp(look.panel, 1, 3)), dice(look.seed + unsigned(look.panel)) {
        const std::string picture = look.art + "/../../../longboard/decks/moonshine/wallpaper" + (panel == 1 ? "" : "-" + std::to_string(panel)) + ".jpg";
        auto soft = [](double x, double y, double inner) { return Patch::Node{0, 0, 0, 0, float(moonshine::ease((1 - std::hypot(2 * x - 1, 2 * y - 1)) / (1 - inner)))}; };
        if (panel != 3) {
            std::vector<uint32_t> floor;
            int left = 0, width = 0;
            wetTop = panel == 1 ? 220 : 180;
            Patch::read(picture, 8, {0, wetTop, wide, 270 - wetTop}, floor, left, width);
            for (uint32_t p : floor)
                wet.push_back(uint8_t(std::min(110u, p >> 16 & 255)));
            pool.assign(wet.size(), 0);
        }
        if (panel == 1) {
            moth.cut(*this, picture, {736, 0, 2528, 1776});
            moth.map(*this, look.art + "/moth.png");
            glass.cut(*this, picture, {2440, 1290, 860, 870});
            glass.adds = true;
            glass.shape(*this, [&](double x, double y) { return soft(x, y, .35); });
        } else if (panel == 3) {
            moth.cut(*this, picture, {656, 32, 1600, 2128});
            moth.map(*this, look.art + "/away.png");
            moon.cut(*this, picture, {1720, 80, 1572, 1572});
            moon.adds = true;
            moon.shape(*this, [&](double x, double y) { return soft(x, y, .93); });
            glass.cut(*this, picture, {1900, 1836, 1660, 324});  // the water: rows of light slide against each other
            glass.shape(*this, [&](double x, double y) {
                const double in = moonshine::ease(5 * y) * moonshine::ease(5 * x) * moonshine::ease(5 * (1 - x));
                return Patch::Node{float(10 * artScale * in * std::sin(31 * y)), float(3 * artScale * in * std::sin(19 * x + 9 * y)), 0, 0, float(in)};
            });
        } else {
            for (const auto &s : {Sleeper{3087, 1982, 1184, 312, none, 0, {}}, {1291, 1688, 771, 203, none, 0, {}}, {823, 1567, 619, 163, none, 0, {}}, {428, 1476, 503, 132, none, 0, {}}, {56, 1402, 408, 107, none, 0, {}}}) {
                shelf.push_back(s);
                auto &p = shelf.back().patch;
                const Rect all{int(s.x - 1.7 * s.half), int(s.foot - .72 * s.tall), int(3.4 * s.half), int(1.12 * s.tall)};
                p.cut(*this, picture, all);
                p.shape(*this, [&](double x, double y) { return soft(x, y, .25); });
                shelf.back().cut = {s.x, s.foot - .56 * s.tall, s.foot - .06 * s.tall, s.half};
            }
        }
    }

    // The longer nobody comes by, the deeper they sleep.
    double later(double low, double high) { return roll(low, high) * (1 + std::min(2., quiet / 90)); }
    double roll(double low, double high) { return std::uniform_real_distribution<double>(low, high)(dice); }
    bool watchesPointer() const override { return true; }
    bool watchesLights() const override { return true; }

    void lights(const std::vector<AirLight> &now) override {
        air.clear();
        if (!stop)
            for (const auto &l : now)
                air.push_back({(l.x - w / 2.) / artScale + 1920, (l.y - h / 2.) / artScale + 1080, l.glow, l.soft / artScale});
    }
    void pointer(double x, double y) override {
        stop = false, quiet = 0;
        if (panel == 2)
            return;
        const double cx = artX(panel == 1 ? 1950 : 1420), cy = artY(panel == 1 ? 730 : 680), far = std::hypot(x - cx, y - cy) / artScale;
        // It leans to the light in your hand, more the nearer it is, and lets go when that is far off.
        const double pull = 22 * artScale * moonshine::ease((1500 - far) / 900) * std::min(1., far / 200);
        toX = pull * (x - cx) / std::max(1., far * artScale), toY = pull * (y - cy) / std::max(1., far * artScale);
        if (far < 620 && wasX >= 0 && std::hypot(x - wasX, y - wasY) > 90 * artScale && shiver > 1.6)
            shiver = 0;
        wasX = x, wasY = y;
    }
    void window(bool opened, double, double, double, double) override {
        stop = false, quiet = 0;
        if (opened) {
            owed = true, wait = 0, pour = 0;
            breath = none, next = roll(5, 9);
        } else {
            if (!owed)
                lent = 1;  // the program was not running while the window had its light
            owed = false, wait = .44, flare = 0, next = roll(5, 9);
        }
        if (panel == 2)
            for (size_t i = 0; i < shelf.size(); ++i)
                if (!opened || i == 0)
                    shelf[i].stir = opened ? none : -.94 - .16 * double(i), shelf[i].how = i ? .45 : .75;
    }
    void covered() override { stop = true, breath = flare = shiver = pour = none, dust.clear(), air.clear(), toX = toY = 0; }

    double step(double dt, std::vector<Part> &parts) override {
        drawn.clear();
        quiet += dt;
        const double slow = std::min(dt, .1);  // a long sleep is not a jump
        double due = NOTHING_DUE;
        auto soon = [&](double s) { due = std::min(due, s); };
        auto age = [&](double &t, double end) {
            if (t >= none)
                return false;
            t += slow;
            if (t > end)
                t = none;
            return t < none;
        };
        // What it has lent, on the way out or on the way back.
        wait = std::max(0., wait - slow);
        const double had = lent;
        if (wait == 0)
            lent = std::clamp(lent + (owed ? slow / 1.15 : -slow / 1.), 0., 1.);
        if (stop)
            lent = 0;
        if (lent != had || wait > 0)
            soon(1 / 24.);

        if (mirror(slow))
            soon(1 / 20.);  // the beat it leans on, so both make one picture
        if (panel == 2) {
            next -= dt;
            if (next <= 0 && !stop) {
                auto &s = shelf[std::uniform_int_distribution<size_t>(0, shelf.size() - 1)(dice)];
                if (s.stir >= none)
                    s.stir = 0, s.how = roll(.16, .30);
                next = later(4, 9);
            }
            if (!stop)
                soon(next);
            for (size_t i = 0; i < shelf.size(); ++i) {
                auto &s = shelf[i];
                if (age(s.stir, 3.2))
                    soon(1 / 12.);
                const double g = glowOf(i);
                const uint64_t caught = catches(s.cut);
                if (std::abs(g - 1) > .004 || caught) {
                    s.patch.bend(strips, 0, 0, 0, std::round(g * 128) / 128, caught ? shine(s.cut, {s.x - 1.7 * s.half, s.foot - .72 * s.tall, 3.4 * s.half, 1.12 * s.tall}) : nullptr);
                    show(parts, 1, i, uint64_t(std::lround(g * 128)) << 40 | caught);
                }
            }
            reflections(parts);
            return due;
        }

        next -= dt;
        if (next <= 0 && !stop && flare >= none) {
            breath = 0, deep = roll(.09, .15) * (roll(0, 1) < .5 ? 1 : -1), next = later(13, 24);
        }
        double b = 0, g = 1 - .34 * moonshine::ease(lent);
        if (age(breath, 5.2)) {
            const double s = std::floor(breath * 12) / 12 / 5.2, in = std::sin(M_PI * s);
            b += deep * std::sin(2 * M_PI * s) * in * 1.25, g += .05 * in * in;
            soon(1 / 12.);
        }
        if (age(flare, 3.)) {
            const double x = (flare - .94) / 1.1, back = moonshine::bump((x - .35) / .30);
            b += .26 * back * std::sin((flare * 1.15 + .4) * 3.1), g += .30 * back;
            soon(1 / 30.);
            if (flare > 1.25 && flare - slow <= 1.25)
                shed();
        }
        if (!stop && breath >= none)
            soon(std::max(.05, next));  // the next breath
        if (age(shiver, 1.6))
            b += .032 * std::sin(34 * shiver) * std::exp(-3 * shiver), soon(1 / 30.);
        const double follow = 1 - std::exp(-slow * 2.6);
        leanX += (toX - leanX) * follow, leanY += (toY - leanY) * follow;
        if (std::abs(toX - leanX) + std::abs(toY - leanY) > .25)
            soon(1 / 20.);
        else
            leanX = toX, leanY = toY;
        const double lift = std::round(b * 1500) / 1500, glow = std::round(g * 128) / 128;
        const int lx = int(std::lround(leanX * 8)), ly = int(std::lround(leanY * 8));
        if (lift != 0 || glow != 1 || lx || ly) {
            moth.bend(strips, lift, lx / 8., ly / 8., glow);
            show(parts, 0, 0, uint64_t(std::lround(lift * 1500) + 4096) << 40 | uint64_t(std::lround(glow * 128)) << 24 | uint64_t(lx + 2048) << 12 | uint64_t(ly + 2048));
        }
        if (panel == 3 && flare < none && flare > .8 && flare < 2.4) {  // the light runs over the moon from where the moth is
            const double front = flare - .8, last = moonshine::ease((2.4 - flare) / .5);
            moon.bend(strips, 0, 0, 0, 1, [&](double x, double y) { return .75 * last * moonshine::bump((std::hypot(x + .02, y - .40) - front) / .16); });
            show(parts, 2, 0, uint64_t(flare * 1000));
        }
        if (age(pour, 1.8))
            soon(1 / 20.);
        if (const uint64_t caught = panel == 1 ? catches(cut) : 0; caught || (panel == 1 && pour < none)) {
            const double k = std::round(bottle() * 128) / 128;
            glass.bend(strips, 0, 0, 0, k, caught ? shine(cut, {2440, 1290, 860, 870}) : nullptr);
            show(parts, 3, 0, uint64_t(k * 128) << 40 | caught);
        }
        if (panel == 3 && (breath < none || flare < none || pour < none)) {
            sway += slow;
            glass.bend(strips, std::sin(sway * 2.1) * moonshine::ease(sway), 0, 0, 1);
            show(parts, 3, 0, uint64_t(sway * 1000));
        }
        reflections(parts);
        for (auto &d : dust)
            d.age += slow, d.x += d.vx * slow, d.y += d.vy * slow, d.vy += 60 * slow;
        dust.erase(std::remove_if(dust.begin(), dust.end(), [](const Dust &d) { return d.age > d.life; }), dust.end());
        for (size_t i = 0; i < dust.size(); ++i) {
            const auto &d = dust[i];
            const int r = std::max(2, int(std::ceil(d.size * artScale)));
            parts.push_back({{int(artX(d.x)) - r, int(artY(d.y)) - r, 2 * r + 1, 2 * r + 1}, uint64_t(d.age * 1000)}), drawn.push_back({4, i});
        }
        if (!dust.empty())
            soon(1 / 30.);
        return due;
    }

    void paint(size_t part, Canvas &to) override {
        const auto [kind, i] = drawn[part];
        if (kind == 5) {
            if (pools[i].w)
                paintPool(pools[i], to);
            for (const auto &g : gleams[i]) {
                const double x = artX(g.x), y = artY(g.y), rx = std::max(1.2, g.across * artScale), ry = std::max(1.2, g.down * artScale);
                const Rect r = overlap(to.clip, {int(std::floor(x - rx)), int(std::floor(y - ry)), int(2 * rx) + 3, int(2 * ry) + 3});
                const double red = 255 * g.k, green = (g.pale ? 196 : 158) * g.k, blue = (g.pale ? 104 : 44) * g.k;
                for (int py = r.y; py < r.y + r.h; ++py)
                    for (int px = r.x; px < r.x + r.w; ++px) {
                        const double u = (px + .5 - x) / rx, v = (py + .5 - y) / ry, d = 1 - u * u - v * v;
                        if (d <= 0)
                            continue;
                        to.blend(px, py, 0, int(red * d * d + .5), int(green * d * d + .5), int(blue * d * d + .5));
                    }
            }
        } else if (kind < 4)
            (kind == 0 ? moth : kind == 1 ? shelf[i].patch : kind == 2 ? moon : glass).draw(to);
        else {
            const auto &d = dust[i];
            const double k = std::sin(M_PI * std::min(1., d.age / d.life * 1.15 + .12)) * (.6 + .4 * std::sin(d.age * 9 + d.x));
            if (k > 0)
                to.light(artX(d.x), artY(d.y), std::max(1.6, d.size * artScale), k, .72 * k, .26 * k);
        }
    }

  private:
    void paintPool(const Rect &p, Canvas &to) const {
        const double cell = 8 * artScale, left = artX(p.x * 8 + 4), top = artY((p.y + wetTop) * 8 + 4);
        const Rect r = overlap(to.clip, {int(std::floor(left - cell)), int(std::floor(top - cell)), int((p.w + 1) * cell) + 2, int((p.h + 1) * cell) + 2});
        std::vector<float> row(size_t(p.w) + 3);  // nothing on either side, so two quarters meet without a seam
        for (int py = r.y; py < r.y + r.h; ++py) {
            const double at = (py + .5 - top) / cell + 1;
            const int j = int(at);
            const float v = float(at - j);
            auto cells = [&](int k) { return k > 0 && k <= p.h ? &pool[size_t(p.y + k - 1) * wide + p.x] : nullptr; };
            const float *a = at >= 0 ? cells(j) : nullptr, *b = at >= 0 ? cells(j + 1) : nullptr;
            for (int i = 0; i < p.w; ++i)
                row[size_t(i) + 1] = (a ? a[i] * (1 - v) : 0) + (b ? b[i] * v : 0);
            const float per = float(1 / cell);
            float x = float((r.x + .5 - left) / cell + 1);
            for (int px = r.x; px < r.x + r.w; ++px, x += per) {
                if (x < 0 || x >= float(p.w + 1))
                    continue;
                const int i = int(x);
                const float k = std::min(1.f, row[size_t(i)] + (row[size_t(i) + 1] - row[size_t(i)]) * (x - float(i)));
                if (k > .003f)
                    to.blend(px, py, 0, int(255 * k + .5f), int(158 * k + .5f), int(44 * k + .5f));
            }
        }
    }
    // Over everything the scene moves: some of it is what they lie on.
    void reflections(std::vector<Part> &parts) {
        for (size_t q = 0; q < 4; ++q) {
            int x0 = w, y0 = h, x1 = 0, y1 = 0;
            for (const auto &g : gleams[q]) {
                x0 = std::min(x0, int(std::floor(artX(g.x - g.across))) - 1), x1 = std::max(x1, int(std::ceil(artX(g.x + g.across))) + 2);
                y0 = std::min(y0, int(std::floor(artY(g.y - g.down))) - 1), y1 = std::max(y1, int(std::ceil(artY(g.y + g.down))) + 2);
            }
            if (const Rect &p = pools[q]; p.w) {
                x0 = std::min(x0, int(std::floor(artX(p.x * 8 - 4)))), x1 = std::max(x1, int(std::ceil(artX((p.x + p.w) * 8 + 4))));
                y0 = std::min(y0, int(std::floor(artY((p.y + wetTop) * 8 - 4)))), y1 = std::max(y1, int(std::ceil(artY((p.y + wetTop + p.h) * 8 + 4))));
            }
            if (x1 > x0)
                parts.push_back({{x0, y0, x1 - x0, y1 - y0}, uint64_t(shimmer * 1000)}), drawn.push_back({5, q});
        }
    }
    void show(std::vector<Part> &parts, int kind, size_t which, uint64_t look) {
        for (const auto &t : strips)
            parts.push_back({t, look}), drawn.push_back({kind, which});
        strips.clear();
    }
    // How much the floor shines at a place in the picture: a third where it is dry, twice in its brightest streaks.
    double wetness(double x, double y) const {
        return .35 + wet[size_t(std::clamp(y / 8 - wetTop, 0., double(wet.size() / wide) - 1)) * wide + size_t(std::clamp(x / 8, 0., wide - 1.))] / 60.;
    }
    // All the glows of a cloud lie over each other in the floor, so they are added up here and painted once.
    void spread(double x, double y, double across, double down, double k) {
        const int rows = int(wet.size() / wide);
        for (int j = std::max(0, int((y - down) / 8 - wetTop)); j < std::min(rows, int((y + down) / 8 - wetTop) + 1); ++j)
            for (int i = std::max(0, int((x - across) / 8)); i < std::min(wide, int((x + across) / 8) + 1); ++i) {
                const double u = (i * 8 + 4 - x) / across, v = ((j + wetTop) * 8 + 4 - y) / down, d = 1 - u * u - v * v;
                if (d <= 0)
                    continue;
                const size_t c = size_t(j) * wide + i;
                pool[c] += float(k * d * d * (.35 + wet[c] / 60.));
                Rect &in = pools[i / 120];
                in = in.w ? hull(in, {i, j, 1, 1}) : Rect{i, j, 1, 1};
            }
    }
    static Rect hull(const Rect &a, const Rect &b) {
        const int x = std::min(a.x, b.x), y = std::min(a.y, b.y);
        return {x, y, std::max(a.x + a.w, b.x + b.w) - x, std::max(a.y + a.h, b.y + b.h) - y};
    }
    void gleam(double x, double y, double across, double down, double k, bool pale) {
        if (k > .02 && y - down < 2160)
            gleams[std::clamp(int(x / 960), 0, 3)].push_back({x, y, across, down, std::min(1., k), pale});
    }
    // A light shows in the facet that faces it, sliding across and on to the next one as it moves.
    void face(Facets &c, const AirLight &l, double (&lit)[6], double strength) {
        const double turn = std::atan2(l.x - c.x, 3.2 * c.half);
        for (int i = 0; i < 6; ++i) {
            const double off = (turn - (i - 2.5) * .44) / .30, k = strength * l.glow * std::exp(-off * off);
            if (l.soft > 0)
                lit[i] += .10 * k;
            else if (std::abs(off) < .74 && k > .2) {  // a point of light: one spark, in one facet
                const double at = (i - 2.5) / 3 * .92 + off * .16, high = (i * 7 % 3 - 1) * .07 + .14 + .66 * std::clamp(l.y / 2160, 0., 1.);
                gleam(c.x + at * c.half, c.top + (c.foot - c.top) * high, 3.4 + .014 * c.half, 5 + .03 * c.half, .95 * k, true);
            }
        }
    }
    void settle(Facets &c, const double (&lit)[6], double slow) {
        for (int i = 0; i < 6; ++i)
            c.lit[i] += (std::min(.62, lit[i]) - c.lit[i]) * (1 - std::exp(-slow * 6)), c.lit[i] = c.lit[i] < .01 ? 0 : c.lit[i];
    }
    // What the facets hold, as one number. 0 = nothing.
    static uint64_t catches(const Facets &c) {
        uint64_t all = 0;
        for (double k : c.lit)
            all = all << 6 | uint64_t(k * 60);
        return all;
    }
    // The cut glass answers with its own light: brighter where the picture already is, one facet at a time.
    struct Place { double x, y, w, h; };
    static std::function<double(double, double)> shine(const Facets &c, const Place &patch) {
        return [c, patch](double x, double y) {
            const double at = (patch.x + x * patch.w - c.x) / c.half, high = (patch.y + y * patch.h - c.top) / (c.foot - c.top);
            if (std::abs(at) > 1.15 || high < -.25 || high > 1.1)
                return 0.;
            double k = 0;
            for (int i = 0; i < 6; ++i)
                k += c.lit[i] * moonshine::bump((at - (i - 2.5) / 3 * .92) / .17);
            return k * moonshine::ease((high + .25) / .3) * moonshine::ease((1.1 - high) / .2);
        };
    }
    // The dust in the wet floor, the glass and on the wings. True while there is any of it.
    bool mirror(double slow) {
        for (auto &q : gleams)
            q.clear();
        for (auto &q : pools) {
            for (int j = q.y; j < q.y + q.h; ++j)
                std::fill_n(pool.begin() + j * wide + q.x, q.w, 0.f);
            q = {};
        }
        double lit[6] = {};
        shimmer += slow, patience -= slow;
        const double floor = panel == 1 ? 1812 : panel == 2 ? 1470 : 1838, deep = panel == 1 ? .165 : panel == 2 ? .40 : .155;
        for (const auto &l : air) {
            // In still water a light hangs as far below the edge as it is above. This picture has less floor than sky, so the
            // way down is shorter, and what is low over the floor is lost in its own light.
            const double under = floor + 26 + std::max(0., floor - l.y) * deep, dry = std::clamp(1 - (l.y - floor) / 160, 0., 1.) * l.glow;
            const double far = (under - floor) / (2160 - floor);  // 0 at the back, 1 at your feet
            const double wave = std::sin(under * .11 + shimmer * 2.3) * std::sin(under * .043 - shimmer * 1.1 + l.x * .004);
            if (dry > .02 && panel == 3)  // water breaks a light into bands that slide against each other
                for (int row = l.soft > 0 ? -3 : 0; row <= (l.soft > 0 ? 3 : 1); ++row) {
                    const double y = std::round((under + row * (l.soft > 0 ? 11 + 20 * far : 17 + 21 * far)) / 8) * 8;
                    const double ripple = std::sin(y * 91.7) * 4375.85, own = ripple - std::floor(ripple);  // no two ripples are alike
                    const double slide = std::sin(y * .37 + shimmer * (1.6 + own)) * (8 + 26 * far) + (own - .5) * 90 * (l.soft > 0);
                    const double k = l.soft > 0 ? .52 * std::exp(-.14 * row * row) * (.25 + .75 * own) * (.55 + .45 * std::sin(y * .9 + shimmer * 3.1 + l.x * .01)) : (row ? .4 : .8) * std::pow(.5 + .5 * std::sin(shimmer * 4 + l.x * .05 + row * 2), 2);
                    gleam(l.x + slide, y, l.soft > 0 ? (30 + 80 * own) * (1 + far) : 9 + 14 * far, 3 + 3.4 * far + (l.soft > 0 ? 2 * own : 0), dry * k, !l.soft);
                }
            else if (dry > .02) {
                // A glow draws out towards you in a wet floor. It never starts above the floor's own edge.
                const double k = l.soft > 0 ? .105 : .62 * std::pow(.5 + .5 * std::sin(shimmer * 5 + under * .3 + l.x * .02), 2), deeper = l.soft > 0 ? 40 + 80 * far : 7 + 14 * far;
                const double x = l.x + wave * (4 + 16 * far), y = std::max(under, floor + 34) + deeper;
                if (l.soft > 0)
                    spread(x, y, 74 + 70 * far, deeper, dry * k);
                else
                    gleam(x, y, 3.4 + 2.6 * far, deeper, dry * k * std::min(1.2, .7 * wetness(x, y)), true);
            }
            if (panel == 1)
                face(cut, l, lit, .9);
            if (panel != 2) {
                const double cx = panel == 1 ? 1950 : 1420, cy = panel == 1 ? 730 : 680, wide = panel == 1 ? 880 : 560;
                if (std::hypot((l.x - cx) / wide, (l.y - cy) / (.62 * wide)) < 1)
                    landed += slow * l.glow;
            }
        }
        bool any = !air.empty();
        if (panel == 2)
            for (auto &s : shelf) {
                double here[6] = {};
                for (const auto &l : air) {
                    face(s.cut, l, here, std::max(0., 1 - std::hypot(l.x - s.x, .7 * (l.y - s.foot + .5 * s.tall)) / (7 * s.half + 500)));
                    // One that sleeps stirs when gold comes down close by.
                    if (s.stir >= none && patience <= 0 && std::hypot(l.x - s.x, l.y - s.foot + .35 * s.tall) < 1.25 * s.half + 90)
                        s.stir = 0, s.how = .36, patience = roll(1.2, 3);
                }
                settle(s.cut, here, slow), any |= catches(s.cut) != 0;
            }
        else if (panel == 1)
            settle(cut, lit, slow), any |= catches(cut) != 0;
        // Enough on its wings, and the moth shakes it off.
        landed = std::max(0., landed - (air.empty() ? slow * .4 : 0));
        if (landed > 6 && patience <= 0 && panel != 2 && flare >= none && !owed)
            landed = 0, patience = roll(7, 15), shiver = 0, shed();
        return any;
    }
    // The liquid lights up as it gives.
    double bottle() const { return 1 + .55 * moonshine::bump((pour - .35) / .24) + .16 * moonshine::bump((pour - 1.05) / .30); }
    double glowOf(size_t i) const {
        const auto &s = shelf[i];
        double g = i == 0 ? 1 - .34 * moonshine::ease(lent) : 1;
        if (s.stir < none && s.stir > 0)
            g += s.how * (s.how > .4 ? moonshine::bump((s.stir - .45) / .32) : std::pow(std::sin(M_PI * s.stir / 3.2), 2));
        return g;
    }
    // Flaring shakes a little dust off the wings.
    void shed() {
        const double cx = panel == 1 ? 1950 : 1420, cy = panel == 1 ? 730 : 700, wide = panel == 1 ? 760 : 460;
        for (int i = std::uniform_int_distribution<int>(9, 16)(dice); i > 0; --i)
            dust.push_back({cx + roll(-wide, wide), cy + roll(-.3 * wide, .45 * wide), roll(-50, 50), roll(-30, 40), 0, roll(.9, 2.4), roll(6, 11)});
    }
};

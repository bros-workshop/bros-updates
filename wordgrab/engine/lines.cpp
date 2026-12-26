#include "lines.hpp"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <numeric>

namespace wordgrab {

    void Box::add(const Box& o) {
        x0 = std::min(x0, o.x0), y0 = std::min(y0, o.y0), x1 = std::max(x1, o.x1), y1 = std::max(y1, o.y1);
    }

    float middle(std::vector<float> v) {
        std::nth_element(v.begin(), v.begin() + (ptrdiff_t)v.size() / 2, v.end());
        return v[v.size() / 2];
    }

    namespace {
        // One size of the picture in shades of gray. Bigger text is looked for in a smaller copy.
        struct Plane {
            int                  w, h, shrink;
            std::vector<uint8_t> gray;
        };

        // Closer to equal parts than the eye's own weights, so blue on black still shows.
        int shade(const uint8_t* p) { return (p[0] * 85 + p[1] * 115 + p[2] * 56) >> 8; }

        Plane shades(const Picture& p, int shrink) {
            Plane out{p.w / shrink, p.h / shrink, shrink, {}};
            out.gray.resize((size_t)out.w * out.h);
            for (int y = 0; y < out.h; ++y)
                for (int x = 0; x < out.w; ++x) {
                    int sum = 0;
                    for (int dy = 0; dy < shrink; ++dy) {
                        const uint8_t* at = p.rgba + (size_t)(y * shrink + dy) * p.stride + (size_t)x * shrink * 4;
                        for (int dx = 0; dx < shrink; ++dx)
                            sum += shade(at + (size_t)dx * 4);
                    }
                    out.gray[(size_t)y * out.w + x] = (uint8_t)(sum / (shrink * shrink));
                }
            return out;
        }

        constexpr int AROUND = 11; // half the window a pixel is compared with

        // 1 where a pixel is clearly darker than most around it, 2 where it is clearly lighter. Letters are the smaller part of
        // what surrounds them, so the ground between them is neither.
        std::vector<uint8_t> marks(const Plane& p) {
            const int             w = p.w, h = p.h;
            std::vector<uint8_t>  mark((size_t)w * h);
            std::vector<uint32_t> sum(w), square(w);
            const auto            row = [&](int y, int sign) {
                const uint8_t* g = &p.gray[(size_t)y * w];
                for (int x = 0; x < w; ++x) {
                    sum[x] += sign * g[x];
                    square[x] += sign * g[x] * g[x];
                }
            };
            for (int y = 0; y < std::min(AROUND, h); ++y)
                row(y, 1);
            for (int y = 0; y < h; ++y) {
                if (y + AROUND < h)
                    row(y + AROUND, 1);
                if (y - AROUND - 1 >= 0)
                    row(y - AROUND - 1, -1);
                const int rows = std::min(h, y + AROUND + 1) - std::max(0, y - AROUND);
                uint64_t  s = 0, q = 0;
                for (int x = 0; x < std::min(AROUND, w); ++x)
                    s += sum[x], q += square[x];
                for (int x = 0; x < w; ++x) {
                    if (x + AROUND < w)
                        s += sum[x + AROUND], q += square[x + AROUND];
                    if (x - AROUND - 1 >= 0)
                        s -= sum[x - AROUND - 1], q -= square[x - AROUND - 1];
                    const float n    = (float)(rows * (std::min(w, x + AROUND + 1) - std::max(0, x - AROUND)));
                    const float mean = (float)s / n, spread = std::sqrt(std::max(0.F, (float)q / n - mean * mean));
                    const float off  = (float)p.gray[(size_t)y * w + x] - mean, need = std::max(9.F, .85F * spread);
                    mark[(size_t)y * w + x] = off < -need ? 1 : off > need ? 2 : 0;
                }
            }
            return mark;
        }

        // Connected pieces of one mark, corners count.
        std::vector<Ink> pieces(const std::vector<uint8_t>& mark, int w, int h, uint8_t which) {
            struct Run {
                int x0, x1, y, set;
            };
            std::vector<Run> runs;
            std::vector<int> parent;
            const auto       root = [&](int i) {
                while (parent[i] != i)
                    i = parent[i] = parent[parent[i]];
                return i;
            };
            size_t above = 0, here = 0;
            for (int y = 0; y < h; ++y) {
                const size_t   start = runs.size();
                const uint8_t* m     = &mark[(size_t)y * w];
                size_t         up    = above;
                for (int x = 0; x < w; ++x) {
                    if (m[x] != which)
                        continue;
                    int e = x + 1;
                    while (e < w && m[e] == which)
                        ++e;
                    const int id = (int)runs.size();
                    parent.push_back(id);
                    runs.push_back({x, e, y, id});
                    while (up < here && runs[up].x1 < x)
                        ++up;
                    for (size_t u = up; u < here && runs[u].x0 <= e; ++u) {
                        const int a = root((int)u), b = root(id);
                        parent[std::max(a, b)] = std::min(a, b);
                    }
                    x = e;
                }
                above = start, here = runs.size();
            }
            std::vector<int> place(runs.size(), -1);
            std::vector<Ink> found;
            for (size_t i = 0; i < runs.size(); ++i) {
                const Run& r  = runs[i];
                const int  id = root((int)i);
                const Box  b{r.x0, r.y, r.x1, r.y + 1};
                if (place[id] < 0) {
                    place[id] = (int)found.size();
                    found.push_back({b, 0, {}});
                }
                Ink& ink = found[place[id]];
                ink.box.add(b);
                ink.pixels += r.x1 - r.x0;
            }
            return found;
        }

        constexpr int SMALL = 5, LARGE = 34; // heights of a letter looked for in one size of the picture

        bool letterish(const Ink& i) {
            const int w = i.box.w(), h = i.box.h();
            // A frame is nearly all hole. A letter fills a tenth of its box or more, even a thin one.
            return h >= SMALL && h <= LARGE && w <= h * 40 && i.pixels * 11 >= w * h && !(w >= h * 3 && i.pixels * 20 > w * h * 19);
        }

        struct Row {
            Box              box;
            std::vector<int> ink;
        };

        // Pieces that stand side by side at about the same height belong to one line.
        std::vector<Row> rows(const std::vector<Ink>& all, const std::vector<int>& letters, int h) {
            constexpr int                 BAND = 16;
            std::vector<std::vector<int>> bands(h / BAND + 1);
            for (int i : letters)
                for (int b = all[i].box.y0 / BAND; b <= (all[i].box.y1 - 1) / BAND; ++b)
                    bands[b].push_back(i);
            std::vector<int> parent(all.size());
            std::iota(parent.begin(), parent.end(), 0);
            const auto root = [&](int i) {
                while (parent[i] != i)
                    i = parent[i] = parent[parent[i]];
                return i;
            };
            for (auto& band : bands) {
                std::sort(band.begin(), band.end(), [&](int a, int b) { return all[a].box.x0 < all[b].box.x0; });
                for (size_t i = 0; i < band.size(); ++i) {
                    const Box& a = all[band[i]].box;
                    for (size_t j = i + 1; j < band.size(); ++j) {
                        const Box& b = all[band[j]].box;
                        if (b.x0 > a.x1 + LARGE * 2)
                            break;
                        const int big = std::max(a.h(), b.h()), little = std::min(a.h(), b.h());
                        const int both = std::min(a.y1, b.y1) - std::max(a.y0, b.y0);
                        if (b.x0 - a.x1 > big * 2 + 1 || both * 2 < little || big > little * 3 || (big > little * 2 && both * 10 < little * 8))
                            continue;
                        parent[root(band[j])] = root(band[i]);
                    }
                }
            }
            std::vector<int> place(all.size(), -1);
            std::vector<Row> found;
            for (int i : letters) {
                const int id = root(i);
                if (place[id] < 0) {
                    place[id] = (int)found.size();
                    found.push_back({all[i].box, {}});
                }
                found[place[id]].box.add(all[i].box);
                found[place[id]].ink.push_back(i);
            }
            return found;
        }

        // Where the letters stand and how tall a capital is. Two heights tell it, one leaves a guess.
        void measure(Line& l) {
            std::vector<float> feet, tops;
            for (const Ink& i : l.ink)
                feet.push_back((float)i.box.y1);
            // Letters that hang below the line are fewer than those that stand on it, commas and quotes are off it.
            float most = 0;
            for (float f : feet) {
                float n = 0;
                for (size_t k = 0; k < feet.size(); ++k)
                    n += std::abs(feet[k] - f) <= std::max(1.F, (float)l.box.h() * .06F) ? (float)l.ink[k].box.w() : 0;
                if (n > most)
                    most = n, l.base = f;
            }
            for (const Ink& i : l.ink)
                if ((float)i.box.y0 < l.base - (float)l.box.h() * .3F && std::abs((float)i.box.y1 - l.base) < (float)l.box.h() * .45F)
                    tops.push_back(l.base - (float)i.box.y0);
            if (tops.empty()) {
                l.tall  = (float)l.box.h();
                l.guess = true;
                return;
            }
            std::sort(tops.begin(), tops.end());
            const float high = tops[tops.size() - 1 - tops.size() / 12], low = tops[tops.size() / 5];
            l.tall  = high;
            l.guess = low > high * .87F;
        }

        void colors(const Picture& p, const std::vector<uint8_t>& mark, const Plane& plane, uint8_t which, Ink& ink) {
            // The strongest third of its pixels, away from the soft edges.
            struct Dot {
                int shade, r, g, b;
            };
            static thread_local std::vector<Dot> dots;
            dots.clear();
            const int s = plane.shrink, skip = std::max(1, ink.pixels / 400);
            int       n = 0;
            for (int y = ink.box.y0; y < ink.box.y1; ++y)
                for (int x = ink.box.x0; x < ink.box.x1; ++x)
                    if (mark[(size_t)y * plane.w + x] == which && n++ % skip == 0) {
                        const uint8_t* c = p.rgba + (size_t)(y * s + s / 2) * p.stride + (size_t)(x * s + s / 2) * 4;
                        dots.push_back({which == 1 ? shade(c) : -shade(c), c[0], c[1], c[2]});
                    }
            if (dots.empty())
                return;
            const size_t keep = std::max<size_t>(1, dots.size() / 3);
            std::nth_element(dots.begin(), dots.begin() + (ptrdiff_t)keep - 1, dots.end(), [](const Dot& a, const Dot& b) { return a.shade < b.shade; });
            float sum[3] = {};
            for (size_t i = 0; i < keep; ++i)
                sum[0] += (float)dots[i].r, sum[1] += (float)dots[i].g, sum[2] += (float)dots[i].b;
            for (int c = 0; c < 3; ++c)
                ink.color[c] = sum[c] / (float)keep;
        }

        // Light behind glass can be as large as letters and has no edge anywhere. Letters have one, even in a blown-up video.
        bool soft(const Picture& p, const Line& l) {
            const int step = std::max(2, (int)(l.tall / 8)), skip = std::max(1, l.box.h() / 24);
            int       low = 255, high = 0, edge = 0;
            for (int y = l.box.y0; y < std::min(l.box.y1, p.h); y += skip) {
                const uint8_t* row = p.rgba + (size_t)y * p.stride;
                for (int x = std::max(0, l.box.x0 - step); x + step < std::min(l.box.x1 + step, p.w); ++x) {
                    const int a = shade(row + (size_t)x * 4);
                    low = std::min(low, a), high = std::max(high, a), edge = std::max(edge, std::abs(shade(row + (size_t)(x + step) * 4) - a));
                }
            }
            return edge * 5 < (high - low) * 2;
        }

        void look(const Picture& p, int shrink, std::vector<Line>& out) {
            const Plane plane = shades(p, shrink);
            if (plane.w < 3 || plane.h < SMALL)
                return;
            const auto mark = marks(plane);
            for (uint8_t which = 1; which <= 2; ++which) {
                auto             all = pieces(mark, plane.w, plane.h, which);
                std::vector<int> letters, specks;
                for (int i = 0; i < (int)all.size(); ++i) {
                    if (letterish(all[i]))
                        letters.push_back(i);
                    else if (all[i].box.h() < LARGE / 2 && all[i].box.w() < LARGE * 2 && all[i].pixels >= 1)
                        specks.push_back(i);
                }
                auto found = rows(all, letters, plane.h);
                // Dots, commas and dashes join the line they sit in. A large comma looks like a letter with no neighbor at its height.
                for (const Row& r : found)
                    if (r.ink.size() == 1 && all[r.ink[0]].box.h() < LARGE / 2)
                        specks.push_back(r.ink[0]);
                std::sort(specks.begin(), specks.end(), [&](int a, int b) { return all[a].box.y0 < all[b].box.y0; });
                const auto usually = [&](const Row& r) {
                    std::vector<float> heights;
                    for (int i : r.ink)
                        heights.push_back((float)all[i].box.h());
                    return middle(heights);
                };
                std::vector<float> size;
                std::vector<Box>   bare;
                for (Row& r : found) {
                    const float usual = usually(r);
                    size.push_back(usual), bare.push_back(r.box);
                    const int   room  = (int)(usual * .9F) + 1;
                    const Box   core  = r.box;
                    auto        s     = std::lower_bound(specks.begin(), specks.end(), core.y0 - room / 2, [&](int i, int y) { return all[i].box.y0 < y; });
                    std::vector<int> near;
                    for (; s != specks.end() && all[*s].box.y0 < core.y1 + room / 3; ++s) {
                        const Box& b = all[*s].box;
                        const float dot = usual * .13F; // smaller than the dot of these letters is grain in a photo
                        if ((float)all[*s].pixels + .5F >= dot * dot && b.y1 <= core.y1 + room / 2 && (float)b.h() < usual && b.x1 > core.x0 - room * 4 && b.x0 < core.x1 + room * 4 && (float)b.w() < usual * 3)
                            near.push_back(*s);
                    }
                    std::sort(near.begin(), near.end(), [&](int a, int b) { return all[a].box.x0 < all[b].box.x0; });
                    // A dash or an equals sign is a word of its own, with a whole space beside it.
                    const auto reach = [&](int i) { return all[i].box.w() > all[i].box.h() * 2 && (float)all[i].box.w() > usual * .4F ? std::max(room, (int)(usual * 1.7F)) : room; };
                    // Outward from the line, so a row of dots at its end is followed to its last one.
                    for (int i : near)
                        if (all[i].box.x0 >= core.x0 && all[i].box.x0 - r.box.x1 <= reach(i) && i != r.ink[0])
                            r.ink.push_back(i), r.box.add(all[i].box);
                    for (auto i = near.rbegin(); i != near.rend(); ++i)
                        if (all[*i].box.x0 < core.x0 && r.box.x0 - all[*i].box.x1 <= reach(*i))
                            r.ink.push_back(*i), r.box.add(all[*i].box);
                }
                // A quote, a comma and a space in a row leave more room than two words do. With the marks in place the rest is near.
                std::vector<int> across(found.size());
                std::iota(across.begin(), across.end(), 0);
                std::sort(across.begin(), across.end(), [&](int a, int b) { return found[a].box.x0 < found[b].box.x0; });
                for (size_t i = 0; i < across.size(); ++i)
                    for (size_t j = i + 1; j < across.size(); ++j) {
                        Row &     a = found[across[i]], &b = found[across[j]];
                        const int big = (int)std::max(size[across[i]], size[across[j]]), little = (int)std::min(size[across[i]], size[across[j]]);
                        if (b.box.x0 > a.box.x1 + big * 2)
                            break;
                        const int both = std::min(a.box.y1, b.box.y1) - std::max(a.box.y0, b.box.y0);
                        if (a.ink.empty() || b.ink.empty() || bare[across[j]].x0 - bare[across[i]].x1 <= little * 2 || both * 10 < std::min(a.box.h(), b.box.h()) * 7 || big > little * 2)
                            continue;
                        a.ink.insert(a.ink.end(), b.ink.begin(), b.ink.end());
                        std::sort(a.ink.begin(), a.ink.end());
                        a.ink.erase(std::unique(a.ink.begin(), a.ink.end()), a.ink.end());
                        a.box.add(b.box);
                        b.ink.clear();
                    }
                // The larger copy has a line sharper when its capitals fit there too, not only its small letters.
                const auto sharper = [&](const Row& r) {
                    std::vector<int> heights;
                    for (int i : r.ink)
                        heights.push_back(all[i].box.h());
                    std::sort(heights.begin(), heights.end());
                    return shrink > 1 && size[(size_t)(&r - found.data())] * 3 < (float)LARGE * .85F && heights[heights.size() - 1 - heights.size() / 12] * 3 <= LARGE;
                };
                for (Row& r : found) {
                    if (r.ink.empty() || sharper(r))
                        continue;
                    Line l;
                    l.light = which == 2;
                    std::sort(r.ink.begin(), r.ink.end(), [&](int a, int b) { return all[a].box.x0 < all[b].box.x0; });
                    for (int i : r.ink) {
                        colors(p, mark, plane, which, all[i]);
                        Ink ink = all[i];
                        ink.box = {ink.box.x0 * shrink, ink.box.y0 * shrink, ink.box.x1 * shrink, ink.box.y1 * shrink};
                        ink.pixels *= shrink * shrink;
                        l.ink.push_back(ink);
                    }
                    l.box = l.ink.front().box;
                    for (const Ink& i : l.ink)
                        l.box.add(i.box);
                    if (l.box.w() < l.box.h() / 3 && l.ink.size() < 2)
                        continue;
                    measure(l);
                    if (shrink == 1 || !soft(p, l))
                        out.push_back(std::move(l));
                }
            }
        }
    }

    std::vector<Line> findLines(const Picture& p) {
        std::vector<Line> found;
        look(p, 1, found);
        if (p.h >= 40)
            look(p, 3, found);
        if (p.h >= 160)
            look(p, 9, found);
        // Letters of one height are capitals and digits, or small letters whose capitals would be taller. The other lines may tell.
        std::vector<float> known;
        for (const Line& l : found)
            if (!l.guess && l.ink.size() >= 4)
                known.push_back(l.tall);
        for (Line& l : found)
            if (l.guess) {
                const auto like  = [&](float tall) { return std::count_if(known.begin(), known.end(), [&](float k) { return std::abs(k - tall) < tall * .07F; }); };
                const auto large = like(l.tall), small = like(l.tall * 1.37F);
                if (large > 0 && small == 0)
                    l.guess = false;
                else if (small > 0 && large == 0)
                    l.guess = false, l.tall *= 1.37F;
            }
        return found;
    }

    Strip cut(const Picture& p, const Line& l, float tall, int height) {
        // A capital takes 21 of 36 rows, with room for what hangs below and a rim.
        Strip       s;
        const float rows = (float)height / 36;
        s.scale          = 21.F * rows / std::max(3.F, tall);
        const float top  = l.base - 28.F * rows / s.scale;
        const int   rim  = (int)std::ceil(5 / s.scale) + 1;
        s.left           = (float)(l.box.x0 - rim);
        s.width          = std::max(12, (int)std::lround((float)(l.box.w() + 2 * rim) * s.scale));
        s.gray.assign((size_t)s.width * height, 255);

        // The part of the picture that matters, and the ground's color near each place in it.
        const int   reach = 2 + (int)std::ceil(1 / s.scale);
        const Box   a{l.box.x0 - rim - reach, (int)std::floor(top) - reach, l.box.x1 + rim + reach, (int)std::ceil(top + (float)height / s.scale) + reach};
        const int   w = a.w(), h = a.h();
        const auto  pixel = [&](int x, int y) {
            return p.rgba + (size_t)std::clamp(y + a.y0, 0, p.h - 1) * p.stride + (size_t)std::clamp(x + a.x0, 0, p.w - 1) * 4;
        };
        // Which ink a column belongs to: its own, or the nearest.
        std::vector<int> owner(w, 0);
        for (int x = 0, i = 0; x < w; ++x) {
            const auto far = [&](int k) { return std::max({0, l.ink[k].box.x0 - (x + a.x0), x + a.x0 - l.ink[k].box.x1 + 1}); };
            while (i + 1 < (int)l.ink.size() && far(i + 1) <= far(i))
                ++i;
            owner[x] = i;
        }
        // The ground: the middle of what lies above and below the ink in the columns near it, and between the letters.
        const int                  cell = std::max(4, (int)(tall * 1.5F));
        const int                  cells = w / cell + 1;
        std::vector<float>         ground((size_t)cells * 3);
        for (int c = 0; c < cells; ++c) {
            // The ground is the larger part: the shade most pixels have, on the far side from the ink.
            int       count[64] = {};
            const int from = std::max(0, (c - 1) * cell), to = std::min(w, (c + 2) * cell);
            for (int y = std::max(0, l.box.y0 - a.y0 - 2); y < std::min(h, l.box.y1 - a.y0 + 2); ++y)
                for (int x = from; x < to; ++x)
                    ++count[shade(pixel(x, y)) >> 2];
            const float*        ink  = l.ink[owner[std::clamp((from + to) / 2, 0, w - 1)]].color;
            const uint8_t       tone[3] = {(uint8_t)ink[0], (uint8_t)ink[1], (uint8_t)ink[2]};
            const int           inkShade = shade(tone);
            int                 best = 0;
            float               score = -1;
            for (int k = 0; k < 64; ++k) {
                const float n   = (float)(count[k] * 2 + (k ? count[k - 1] : 0) + (k < 63 ? count[k + 1] : 0));
                const int   off = l.light ? inkShade - k * 4 : k * 4 - inkShade;
                if (off > 6 && n > score)
                    score = n, best = k;
            }
            float sum[3] = {}, n = 0;
            for (int y = std::max(0, l.box.y0 - a.y0 - 2); y < std::min(h, l.box.y1 - a.y0 + 2); ++y)
                for (int x = from; x < to; ++x) {
                    const uint8_t* q = pixel(x, y);
                    if (std::abs((shade(q) >> 2) - best) <= 1)
                        sum[0] += q[0], sum[1] += q[1], sum[2] += q[2], ++n;
                }
            for (int k = 0; k < 3; ++k)
                ground[(size_t)c * 3 + k] = n > 0 ? sum[k] / n : l.light ? 0.F : 255.F;
        }
        // How much of each pixel is ink, 0 to 1.
        std::vector<float> cover((size_t)w * h);
        for (int x = 0; x < w; ++x) {
            const float  at = std::clamp((float)x / (float)cell - .5F, 0.F, (float)cells - 1);
            const int    c0 = (int)at, c1 = std::min(cells - 1, c0 + 1);
            const float* ink = l.ink[owner[x]].color;
            float        g[3], d[3], len = 0;
            for (int k = 0; k < 3; ++k) {
                g[k] = ground[(size_t)c0 * 3 + k] + (ground[(size_t)c1 * 3 + k] - ground[(size_t)c0 * 3 + k]) * (at - (float)c0);
                d[k] = ink[k] - g[k];
                len += d[k] * d[k];
            }
            if (len < 30)
                continue;
            for (int y = 0; y < h; ++y) {
                const uint8_t* q = pixel(x, y);
                cover[(size_t)y * w + x] = std::clamp((((float)q[0] - g[0]) * d[0] + ((float)q[1] - g[1]) * d[1] + ((float)q[2] - g[2]) * d[2]) / len, 0.F, 1.F);
            }
        }
        // Larger text is averaged down, smaller text is drawn up along a smooth curve.
        const auto weigh = [&](float t) { // cubic, or a tent as wide as one new pixel
            t = std::abs(t);
            if (s.scale < 1)
                return std::max(0.F, 1 - t * s.scale) * s.scale;
            return t < 1 ? (1.5F * t - 2.5F) * t * t + 1 : t < 2 ? ((-.5F * t + 2.5F) * t - 4) * t + 2 : 0.F;
        };
        const int span = s.scale < 1 ? (int)std::ceil(1 / s.scale) : 2;
        std::vector<float> flat((size_t)s.width * h);
        for (int x = 0; x < s.width; ++x) {
            const float at = ((float)x + .5F) / s.scale - .5F + s.left - (float)a.x0;
            const int   c  = (int)std::floor(at);
            float       all = 0;
            for (int k = c - span + 1; k <= c + span; ++k) {
                const float f = weigh(at - (float)k);
                if (f == 0 || k < 0 || k >= w)
                    continue;
                all += f;
                for (int y = 0; y < h; ++y)
                    flat[(size_t)y * s.width + x] += f * cover[(size_t)y * w + k];
            }
            if (all > 0)
                for (int y = 0; y < h; ++y)
                    flat[(size_t)y * s.width + x] /= all;
        }
        std::vector<float> row(s.width);
        for (int y = 0; y < height; ++y) {
            const float at = ((float)y + .5F) / s.scale - .5F + top - (float)a.y0;
            const int   c  = (int)std::floor(at);
            float       all = 0;
            std::fill(row.begin(), row.end(), 0.F);
            for (int k = c - span + 1; k <= c + span; ++k) {
                const float f = weigh(at - (float)k);
                if (f == 0 || k < 0 || k >= h)
                    continue;
                all += f;
                for (int x = 0; x < s.width; ++x)
                    row[x] += f * flat[(size_t)k * s.width + x];
            }
            for (int x = 0; x < s.width; ++x)
                s.gray[(size_t)y * s.width + x] = (uint8_t)std::lround(255 * (1 - std::clamp(all > 0 ? row[x] / all : 0.F, 0.F, 1.F)));
        }
        return s;
    }
}

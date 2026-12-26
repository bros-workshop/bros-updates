#include "letters.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <immintrin.h>
#include <iterator>

namespace wordgrab {
    namespace {
        enum Kind : uint32_t { CONV = 1, POOL, DOWN, ALONG, BACK, CHOOSE };
        constexpr int   PAD  = 32; // bytes in one register
        constexpr float FULL = 127;

        using Sums = void (*)(const int8_t* weights, int rows, int step, const int8_t* in, int32_t* out);

        void sumsPlain(const int8_t* weights, int rows, int step, const int8_t* in, int32_t* out) {
            for (int r = 0; r < rows; ++r, weights += step) {
                int32_t sum = 0;
                for (int i = 0; i < step; ++i)
                    sum += weights[i] * in[i];
                out[r] = sum;
            }
        }

        // The sign of each input moves to its weight, because the instruction wants one side without signs. No weight is -128.
        __attribute__((target("avx2"))) void sumsAvx2(const int8_t* weights, int rows, int step, const int8_t* in, int32_t* out) {
            const __m256i ones = _mm256_set1_epi16(1);
            for (int r = 0; r < rows; ++r, weights += step) {
                __m256i sum = _mm256_setzero_si256();
                for (int i = 0; i < step; i += PAD) {
                    const __m256i u = _mm256_loadu_si256((const __m256i*)(in + i)), w = _mm256_loadu_si256((const __m256i*)(weights + i));
                    sum = _mm256_add_epi32(sum, _mm256_madd_epi16(_mm256_maddubs_epi16(_mm256_abs_epi8(u), _mm256_sign_epi8(w, u)), ones));
                }
                const __m128i half = _mm_add_epi32(_mm256_castsi256_si128(sum), _mm256_extracti128_si256(sum, 1));
                const __m128i two  = _mm_add_epi32(half, _mm_unpackhi_epi64(half, half));
                out[r]             = _mm_cvtsi128_si32(_mm_add_epi32(two, _mm_shuffle_epi32(two, 1)));
            }
        }

        const Sums SUMS = __builtin_cpu_supports("avx2") ? sumsAvx2 : sumsPlain;

        // tanh and the logistic curve, from a table with a straight line between its points.
        struct Curves {
            static constexpr int   SIZE = 4096;
            static constexpr float STEP = 256;
            float                  tanh[SIZE + 1], gate[SIZE + 1];
            Curves() {
                for (int i = 0; i <= SIZE; ++i) {
                    tanh[i] = std::tanh(i / STEP);
                    gate[i] = 1 / (1 + std::exp(-i / STEP));
                }
            }
            static float look(const float* table, float x) {
                x *= STEP;
                const int i = (int)x;
                return i >= SIZE ? 1.F : table[i] + (table[i + 1] - table[i]) * (x - (float)i);
            }
            float bend(float x) const { return x < 0 ? -look(tanh, -x) : look(tanh, x); }
            float open(float x) const { return x < 0 ? 1 - look(gate, -x) : look(gate, x); }
        };
        const Curves CURVES;

        int8_t whole(float x) { return (int8_t)std::clamp((int)std::lround(x * FULL), -127, 127); }

        struct File {
            std::string data;
            size_t      at = 0;
            bool        ok = true;
            const char* take(size_t size) {
                if (!ok || size > data.size() - at) {
                    ok = false;
                    return nullptr;
                }
                at += size;
                return data.data() + at - size;
            }
            uint32_t number() {
                uint32_t v = 0;
                if (const char* p = take(4))
                    std::memcpy(&v, p, 4);
                return v;
            }
        };
    }

    std::unique_ptr<Letters> Letters::load(const std::string& path, std::string& why) {
        std::ifstream in(path, std::ios::binary);
        File          f{std::string(std::istreambuf_iterator<char>(in), {})};
        if (!in.good() && f.data.empty()) {
            why = "The reading network is missing: " + path;
            return nullptr;
        }
        why               = "The reading network is damaged: " + path;
        const char* magic = f.take(11);
        if (!magic || std::memcmp(magic, "BROSWORDS1\n", 11) != 0)
            return nullptr;
        std::unique_ptr<Letters> n(new Letters);
        n->m_height          = (int)f.number();
        const uint32_t count = f.number();
        n->m_blank           = (int)f.number();
        const uint32_t depth = f.number();
        if (!f.ok || n->m_height < 8 || n->m_height > 96 || count < 2 || count > 1024 || (uint32_t)n->m_blank >= count || depth < 2 || depth > 32)
            return nullptr;
        for (uint32_t i = 0; i < count; ++i) {
            const char* size = f.take(1);
            const char* text = size ? f.take((uint8_t)*size) : nullptr;
            if (!text)
                return nullptr;
            n->m_alphabet.emplace_back(text, (uint8_t)*size);
        }
        uint32_t depthNow = 1, tall = (uint32_t)n->m_height;
        for (uint32_t i = 0; i < depth; ++i) {
            Layer l{f.number(), f.number(), f.number(), f.number(), f.number(), {}};
            const uint32_t tables = f.number();
            f.number();
            const bool cell = l.kind == DOWN || l.kind == ALONG || l.kind == BACK;
            if (!f.ok || l.kind < CONV || l.kind > CHOOSE || l.out == 0 || l.out > 4096 || tables != (cell ? 4U : l.kind == POOL ? 0U : 1U) ||
                l.in != (l.kind == CONV ? depthNow * 9 : depthNow) || (tall > 1 && (l.kind == ALONG || l.kind == BACK || l.kind == CHOOSE)))
                return nullptr;
            const uint32_t columns = l.in + (cell ? l.out : 0);
            for (uint32_t t = 0; t < tables; ++t) {
                Table w;
                w.rows           = (int)f.number();
                const uint32_t c = f.number();
                if (!f.ok || (uint32_t)w.rows != l.out || c != columns + 1)
                    return nullptr;
                w.columns           = (int)columns;
                w.step              = (w.columns + PAD - 1) / PAD * PAD;
                const char* scales  = f.take(4UL * l.out);
                const char* weights = f.take((size_t)l.out * c);
                if (!weights)
                    return nullptr;
                w.scale.resize(l.out);
                std::memcpy(w.scale.data(), scales, 4UL * l.out);
                w.weights.resize((size_t)w.rows * w.step);
                w.bias.resize(l.out);
                for (int r = 0; r < w.rows; ++r) {
                    std::memcpy(&w.weights[(size_t)r * w.step], weights + (size_t)r * c, columns);
                    w.bias[r] = 127 * (int8_t)weights[(size_t)r * c + columns];
                    w.scale[r] /= FULL;
                }
                l.tables.push_back(std::move(w));
            }
            if (l.kind == POOL) {
                if (l.a < 1 || l.a > 8 || l.b < 1 || l.b > tall || l.out != l.in)
                    return nullptr;
                tall /= l.b;
            } else if (l.kind == DOWN)
                tall = 1;
            depthNow = l.out;
            n->m_layers.push_back(std::move(l));
        }
        if (n->m_layers.back().kind != CHOOSE || depthNow != count || f.at != f.data.size())
            return nullptr;
        why.clear();
        return n;
    }

    bool Letters::knows(const std::string& letter) const {
        return std::find(m_alphabet.begin(), m_alphabet.end(), letter) != m_alphabet.end();
    }

    void Letters::apply(const Table& t, const int8_t* in, int32_t* sums, float* out) const {
        SUMS(t.weights.data(), t.rows, t.step, in, sums);
        for (int r = 0; r < t.rows; ++r)
            out[r] = (float)(sums[r] + t.bias[r]) * t.scale[r];
    }

    void Letters::remember(const Layer& l, const int8_t* in, int steps, bool back, bool lastOnly, int8_t* out) const {
        const int            n = (int)l.out;
        std::vector<int8_t>  seen((size_t)l.tables[0].step + PAD);
        std::vector<int32_t> sums(n);
        std::vector<float>   value(n), add(n), keep(n), show(n), state(n);
        for (int s = 0; s < steps; ++s) {
            const int t = back ? steps - 1 - s : s;
            std::memcpy(seen.data(), in + (size_t)t * l.in, l.in);
            apply(l.tables[0], seen.data(), sums.data(), value.data());
            apply(l.tables[1], seen.data(), sums.data(), add.data());
            apply(l.tables[2], seen.data(), sums.data(), keep.data());
            apply(l.tables[3], seen.data(), sums.data(), show.data());
            int8_t* said = &seen[l.in];
            for (int i = 0; i < n; ++i) {
                state[i] = std::clamp(state[i] * CURVES.open(keep[i]) + CURVES.bend(value[i]) * CURVES.open(add[i]), -100.F, 100.F);
                said[i]  = whole(CURVES.bend(state[i]) * CURVES.open(show[i]));
            }
            if (!lastOnly)
                std::memcpy(out + (size_t)t * n, said, n);
        }
        if (lastOnly)
            std::memcpy(out, &seen[l.in], n);
    }

    std::vector<Letter> Letters::read(const uint8_t* gray, int width) const {
        // Rows of steps: at(y, x) holds `deep` numbers.
        int                 wide = width, tall = m_height, deep = 1, shrunk = 1;
        std::vector<int8_t> now((size_t)wide * tall), next;
        for (size_t i = 0; i < now.size(); ++i)
            now[i] = (int8_t)std::clamp((int)std::lround((gray[i] / 127.5F - 1) * 128), -127, 127);

        std::vector<float> odds;
        for (const Layer& l : m_layers) {
            const int out = (int)l.out;
            if (l.kind == CONV) {
                const Table&         w = l.tables[0];
                std::vector<int8_t>  seen(w.step);
                std::vector<int32_t> sums(out);
                std::vector<float>   value(out);
                next.assign((size_t)wide * tall * out, 0);
                for (int y = 0; y < tall; ++y)
                    for (int x = 0; x < wide; ++x) {
                        int8_t* to = seen.data();
                        for (int dx = -1; dx <= 1; ++dx)
                            for (int dy = -1; dy <= 1; ++dy, to += deep)
                                std::memcpy(to, &now[((size_t)std::clamp(y + dy, 0, tall - 1) * wide + std::clamp(x + dx, 0, wide - 1)) * deep], deep);
                        apply(w, seen.data(), sums.data(), value.data());
                        for (int i = 0; i < out; ++i)
                            next[((size_t)y * wide + x) * out + i] = whole(CURVES.bend(value[i]));
                    }
            } else if (l.kind == POOL) {
                const int w = wide / (int)l.a, h = tall / (int)l.b;
                next.assign((size_t)w * h * deep, -127);
                for (int y = 0; y < h * (int)l.b; ++y)
                    for (int x = 0; x < w * (int)l.a; ++x)
                        for (int i = 0; i < deep; ++i) {
                            int8_t& best = next[((size_t)(y / (int)l.b) * w + x / (int)l.a) * deep + i];
                            best         = std::max(best, now[((size_t)y * wide + x) * deep + i]);
                        }
                wide = w, tall = h, shrunk *= (int)l.a;
            } else if (l.kind == DOWN) {
                std::vector<int8_t> column((size_t)tall * deep);
                next.assign((size_t)wide * out, 0);
                for (int x = 0; x < wide; ++x) {
                    for (int y = 0; y < tall; ++y)
                        std::memcpy(&column[(size_t)y * deep], &now[((size_t)y * wide + x) * deep], deep);
                    remember(l, column.data(), tall, false, true, &next[(size_t)x * out]);
                }
                tall = 1;
            } else if (l.kind == ALONG || l.kind == BACK) {
                next.assign((size_t)wide * out, 0);
                remember(l, now.data(), wide, l.kind == BACK, false, next.data());
            } else {
                const Table&         w = l.tables[0];
                std::vector<int8_t>  seen(w.step);
                std::vector<int32_t> sums(out);
                odds.assign((size_t)wide * out, 0);
                for (int x = 0; x < wide; ++x) {
                    std::memcpy(seen.data(), &now[(size_t)x * deep], deep);
                    float* to = &odds[(size_t)x * out];
                    apply(w, seen.data(), sums.data(), to);
                    const float top = *std::max_element(to, to + out);
                    float       all = 0;
                    for (int i = 0; i < out; ++i)
                        all += to[i] = std::exp(to[i] - top);
                    for (int i = 0; i < out; ++i)
                        to[i] /= all;
                }
            }
            now.swap(next);
            deep = out;
        }

        // The best code at each step. The same one twice in a row is one letter, a blank parts two.
        std::vector<Letter> letters;
        int                 last = m_blank;
        float               sum = 0, peak = 0;
        int                 count = 0;
        for (int x = 0; x < wide; ++x) {
            const float* o    = &odds[(size_t)x * deep];
            const int    code = (int)(std::max_element(o, o + deep) - o);
            if (code != m_blank) {
                const float at = ((float)x + .5F) * (float)shrunk;
                if (code != last) {
                    letters.push_back({m_alphabet[code], at, o[code]});
                    sum = 0, peak = 0, count = 0;
                }
                sum += at, ++count, peak = std::max(peak, o[code]);
                letters.back().at   = sum / (float)count;
                letters.back().sure = peak;
            }
            last = code;
        }
        return letters;
    }
}

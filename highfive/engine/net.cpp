#include "net.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include <sys/mman.h>

namespace highfive {

    const Kernels& pick(const char* name) {
        const std::string want = name ? name : "";
#if defined(__x86_64__)
        const bool six = __builtin_cpu_supports("avx512f") && __builtin_cpu_supports("avx512vl") && __builtin_cpu_supports("avx512dq") && __builtin_cpu_supports("avx512bw");
        const bool two = __builtin_cpu_supports("avx2") && __builtin_cpu_supports("fma");
        if (six && (want.empty() || want == "avx512"))
            return kernelsAvx512;
        if (two && (want.empty() || want == "avx2"))
            return kernelsAvx2;
#endif
        return kernelsPlain;
    }

    // ------------------------------------------------------------------------------------------ threads

    Crew::Crew(int threads) {
        for (int i = 1; i < std::clamp(threads, 1, 8); ++i)
            m_threads.emplace_back([this] { help(); });
    }

    Crew::~Crew() {
        m_done = true;
        ++m_round;
        m_round.notify_all();
        for (auto& t : m_threads)
            t.join();
    }

    void Crew::take() {
        for (int i; (i = m_next.fetch_add(1, std::memory_order_acq_rel)) < m_parts;)
            (*m_job)(i);
    }

    void Crew::help() {
        unsigned seen = 0;
        while (true) {
            // The next layer usually follows within microseconds, so look a moment before sleeping.
            for (int i = 0; i < 4000 && m_round.load(std::memory_order_acquire) == seen; ++i)
                __builtin_ia32_pause();
            m_round.wait(seen, std::memory_order_acquire);
            seen = m_round.load(std::memory_order_acquire);
            if (m_done)
                return;
            take();
            m_busy.fetch_sub(1, std::memory_order_acq_rel);
        }
    }

    void Crew::run(int parts, const std::function<void(int)>& job) {
        if (m_threads.empty() || parts <= 1) {
            for (int i = 0; i < parts; ++i)
                job(i);
            return;
        }
        m_job   = &job;
        m_parts = parts;
        m_next.store(0, std::memory_order_relaxed);
        m_busy.store((int)m_threads.size(), std::memory_order_relaxed);
        m_round.fetch_add(1, std::memory_order_release);
        m_round.notify_all();
        take();
        while (m_busy.load(std::memory_order_acquire))
            __builtin_ia32_pause();
    }

    // ------------------------------------------------------------------------------------------ loading

    namespace {
        enum Kind { CONV = 1, DEPTH, ADD, POOL, GROW, MEAN, FULL };

        float half(uint16_t h) {
            const uint32_t sign = (uint32_t)(h & 0x8000) << 16;
            uint32_t       exp = (h >> 10) & 31, frac = h & 1023, bits;
            if (!exp) {
                const float tiny = std::ldexp((float)frac, -24);
                return sign ? -tiny : tiny;
            }
            bits = sign | (exp == 31 ? 0x7f800000u : (exp + 112) << 23) | frac << 13;
            float f;
            std::memcpy(&f, &bits, 4);
            return f;
        }

        struct Reader {
            const std::vector<uint8_t>& data;
            size_t                      at = 0;
            bool                        ok = true;
            bool                        has(size_t n) { return ok = ok && n <= data.size() && at <= data.size() - n; }
            int32_t                     num() {
                int32_t v = 0;
                if (has(4)) {
                    std::memcpy(&v, &data[at], 4);
                    at += 4;
                }
                return v;
            }
        };

        struct Blob {
            uint32_t kind, scales, count, at;
        };

        // Any stored form to floats. Kind 2 has a scale per row (first axis), kind 3 a scale per column (last axis).
        bool unpack(const std::vector<uint8_t>& data, size_t base, const Blob& b, std::vector<float>& out) {
            const size_t   at    = base + b.at;
            const uint64_t bytes = b.kind == 0 ? 4ull * b.count : b.kind == 1 ? 2ull * b.count : 4ull * b.scales + b.count;
            if (at > data.size() || bytes > data.size() - at || b.kind > 3 || (b.kind > 1 && (!b.scales || b.count % b.scales)))
                return false;
            const uint8_t* p = &data[at];
            out.resize(b.count);
            if (b.kind == 0) {
                std::memcpy(out.data(), p, bytes);
            } else if (b.kind == 1) {
                for (uint32_t i = 0; i < b.count; ++i) {
                    uint16_t h;
                    std::memcpy(&h, p + 2 * i, 2);
                    out[i] = half(h);
                }
            } else {
                std::vector<float> scale(b.scales);
                std::memcpy(scale.data(), p, 4 * b.scales);
                const int8_t*  q   = (const int8_t*)p + 4 * b.scales;
                const uint32_t row = b.count / b.scales;
                for (uint32_t i = 0; i < b.count; ++i)
                    out[i] = q[i] * scale[b.kind == 2 ? i / row : i % b.scales];
            }
            return true;
        }
    }

    bool Net::share(const Net& other) {
        if (other.m_size < m_size)
            return false;
        m_memory = other.m_memory;
        m_size   = other.m_size;
        return true;
    }

    bool Net::hold() const {
        return mlock(m_memory.get(), m_size * 4) == 0;
    }

    void Net::wipe() const {
        explicit_bzero(m_memory.get(), m_size * 4);
    }

    size_t Net::bytes() const {
        size_t n = m_size;
        for (const auto& s : m_steps)
            n += s.weights.size() + s.bias.size() + s.slope.size();
        return 4 * n;
    }

    std::unique_ptr<Net> Net::load(const std::string& path, Crew& crew, std::string& why, const char* kernels) {
        std::vector<uint8_t> data;
        if (FILE* f = std::fopen(path.c_str(), "rb")) {
            uint8_t chunk[65536];
            for (size_t n; (n = std::fread(chunk, 1, sizeof chunk, f)) && data.size() < (32u << 20);)
                data.insert(data.end(), chunk, chunk + n);
            std::fclose(f);
        }
        const auto fail = [&](const char* what) {
            why = path + ": " + what;
            return nullptr;
        };
        if (data.empty())
            return fail("not there");
        if (data.size() < 32 || std::memcmp(data.data(), "BROSNET1", 8))
            return fail("not a High Five network");
        std::unique_ptr<Net> net(new Net(crew));
        net->m_k = &pick(kernels);
        Reader    r{data, 8};
        const int tensors = r.num(), steps = r.num(), blobs = r.num(), outputs = r.num(), memory = r.num();
        r.num();
        if (tensors < 1 || tensors > 4096 || steps < 1 || steps > 4096 || blobs < 0 || blobs > 4096 || outputs < 1 || outputs > 16 || memory < 1 || memory > (64 << 20))
            return fail("damaged");
        for (int i = 0; i < tensors; ++i) {
            Tensor t{r.num(), r.num(), r.num(), r.num()};
            if (t.h < 1 || t.w < 1 || t.c < 1 || t.h > 4096 || t.w > 4096 || t.c > 4096 || t.at < 0 || t.at + (int64_t)t.h * t.w * t.c > memory)
                return fail("damaged");
            net->m_tensors.push_back(t);
        }
        std::vector<std::array<int, 16>> rows(steps);
        for (auto& row : rows)
            for (int& v : row)
                v = r.num();
        for (int i = 0; i < outputs; ++i)
            net->m_outputs.push_back(r.num());
        std::vector<Blob> stored(blobs);
        for (auto& b : stored)
            b = {(uint32_t)r.num(), (uint32_t)r.num(), (uint32_t)r.num(), (uint32_t)r.num()};
        const size_t base = r.at;
        const auto   good = [&](int t) { return t >= 0 && t < tensors; };
        if (!r.ok || !std::ranges::all_of(net->m_outputs, good))
            return fail("damaged");

        const int P = 2 * net->m_k->width;
        size_t    spare = 0; // room for conv() to lay its rows out in, for each of its six parts
        for (const auto& row : rows) {
            Step s{row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9], {}, {}, {}};
            if (!good(s.a) || !good(s.out) || (s.kind == ADD ? !good(s.b) : s.b != -1))
                return fail("damaged");
            const Tensor &in = net->m_tensors[s.a], &out = net->m_tensors[s.out];
            const auto    fetch = [&](int blob, std::vector<float>& to, size_t want) {
                return blob >= 0 && blob < blobs && stored[blob].count == want && unpack(data, base, stored[blob], to);
            };
            const auto widen = [&](std::vector<float>& v) { v.resize((v.size() + P - 1) / P * P); };
            bool       ok    = true;
            if (s.kind == CONV || s.kind == FULL) {
                if (s.kind == FULL)
                    s.kh = s.kw = s.stride = 1;
                std::vector<float> flat;
                const int          k = s.kh * s.kw * in.c;
                ok = s.kh > 0 && s.kh < 8 && s.kw > 0 && s.kw < 8 && s.stride > 0 && s.stride < 4 && fetch(row[10], flat, (size_t)k * out.c) && fetch(row[11], s.bias, out.c);
                if (ok) {
                    if (s.kind == CONV && (s.kh > 1 || s.kw > 1 || s.stride > 1))
                        spare = std::max(spare, 6 * (size_t)out.w * k);
                    // [out][k] to [group of P][k][P], the order the inner loop reads.
                    s.weights.resize((size_t)(out.c + P - 1) / P * P * k);
                    for (int c = 0; c < out.c; ++c)
                        for (int i = 0; i < k; ++i)
                            s.weights[(size_t)(c / P) * P * k + (size_t)i * P + c % P] = flat[(size_t)c * k + i];
                    widen(s.bias);
                }
            } else if (s.kind == DEPTH) {
                ok = in.c == out.c && s.kh > 0 && s.kh < 8 && s.kw > 0 && s.kw < 8 && s.stride > 0 && s.stride < 4 &&
                     fetch(row[10], s.weights, (size_t)s.kh * s.kw * in.c) && fetch(row[11], s.bias, out.c);
            } else if (s.kind == ADD) {
                const Tensor& b = net->m_tensors[s.b];
                ok              = in.c == out.c && b.c <= out.c && in.h == out.h && in.w == out.w && b.h == out.h && b.w == out.w;
            } else if (s.kind == POOL) {
                ok = in.c == out.c && in.h == 2 * out.h && in.w == 2 * out.w && in.c % 16 == 0;
            } else if (s.kind == GROW) {
                ok = in.c == out.c && 2 * in.h == out.h && 2 * in.w == out.w && in.c % 16 == 0;
            } else if (s.kind == MEAN) {
                ok = in.c == out.c;
            } else
                ok = false;
            if (ok && row[12] >= 0 && (ok = fetch(row[12], s.slope, out.c)))
                widen(s.slope);
            if (!ok || (s.act == PRELU) == s.slope.empty())
                return fail("damaged");
            net->m_steps.push_back(std::move(s));
        }
        net->m_spare = (size_t)(memory + 15) / 16 * 16;
        net->m_size  = net->m_spare + (spare + 15) / 16 * 16;
        net->m_memory.reset((float*)std::aligned_alloc(64, net->m_size * 4), std::free);
        if (!net->m_memory)
            return fail("not enough memory");
        std::memset(net->m_memory.get(), 0, net->m_size * 4);
        return net;
    }

    // ------------------------------------------------------------------------------------------ layers

    void Net::run() {
        for (const auto& s : m_steps) {
            switch (s.kind) {
                case CONV: conv(s); break;
                case DEPTH: depth(s); break;
                case ADD: sum(s); break;
                case POOL: pool(s); break;
                case GROW: grow(s); break;
                case MEAN: mean(s); break;
                case FULL: full(s); break;
            }
        }
    }

    void Net::conv(const Step& s) {
        const Tensor &in = m_tensors[s.a], &out = m_tensors[s.out];
        const float*  from  = &m_memory[in.at];
        float*        to    = &m_memory[out.at];
        const float*  slope = s.slope.empty() ? nullptr : s.slope.data();
        if (s.kh == 1 && s.kw == 1 && s.stride == 1) {
            const int pixels = out.h * out.w;
            const int groups = (out.c + 2 * m_k->width - 1) / (2 * m_k->width);
            if (pixels < 16 * m_k->tiles && groups >= 8) {
                // Few pixels, many channels: share out the channels.
                const int parts = std::min(groups, 6);
                m_crew.run(parts, [&](int i) {
                    const int g0 = groups * i / parts, g1 = groups * (i + 1) / parts;
                    const int c0 = g0 * 2 * m_k->width, c1 = std::min(out.c, g1 * 2 * m_k->width);
                    m_k->mix(from, in.c, pixels, in.c, s.weights.data() + (size_t)c0 * in.c, s.bias.data() + c0, slope ? slope + c0 : slope, s.act, to + c0, out.c, c1 - c0);
                });
                return;
            }
            const int tiles = (pixels + m_k->tiles - 1) / m_k->tiles, parts = std::min(tiles, 6);
            m_crew.run(parts, [&](int i) {
                const int p0 = tiles * i / parts * m_k->tiles, p1 = std::min(pixels, tiles * (i + 1) / parts * m_k->tiles);
                m_k->mix(from + (size_t)p0 * in.c, in.c, p1 - p0, in.c, s.weights.data(), s.bias.data(), slope, s.act, to + (size_t)p0 * out.c, out.c, out.c);
            });
            return;
        }
        // A real convolution (only the first layer is one): lay each pixel's neighborhood out in a row, then mix.
        const int depth = s.kh * s.kw * in.c, parts = std::min(out.h, 6);
        m_crew.run(parts, [&](int i) {
            float* rows = &m_memory[m_spare + (size_t)i * out.w * depth]; // a piece of the picture, so in the place that is held and wiped
            for (int y = out.h * i / parts; y < out.h * (i + 1) / parts; ++y) {
                for (int x = 0; x < out.w; ++x) {
                    float* row = &rows[(size_t)x * depth];
                    for (int v = 0; v < s.kh; ++v) {
                        const int sy = y * s.stride - s.top + v;
                        const int sx = x * s.stride - s.left;
                        const int u0 = std::max(0, -sx), u1 = std::min(s.kw, in.w - sx);
                        float*    line = row + (size_t)v * s.kw * in.c;
                        if (sy < 0 || sy >= in.h || u0 > 0 || u1 < s.kw)
                            std::fill(line, line + s.kw * in.c, 0.f);
                        if (sy >= 0 && sy < in.h && u1 > u0)
                            std::memcpy(line + u0 * in.c, from + ((size_t)sy * in.w + sx + u0) * in.c, sizeof(float) * (u1 - u0) * in.c);
                    }
                }
                m_k->mix(rows, depth, out.w, depth, s.weights.data(), s.bias.data(), slope, s.act, to + (size_t)y * out.w * out.c, out.c, out.c);
            }
        });
    }

    void Net::depth(const Step& s) {
        const Tensor &in = m_tensors[s.a], &out = m_tensors[s.out];
        const float*  from  = &m_memory[in.at];
        float*        to    = &m_memory[out.at];
        const float*  slope = s.slope.empty() ? nullptr : s.slope.data();
        const int     parts = std::min(out.h, 6);
        m_crew.run(parts, [&](int i) {
            ptrdiff_t at[64];
            int       row[64];
            for (int y = out.h * i / parts; y < out.h * (i + 1) / parts; ++y) {
                const int sy = y * s.stride - s.top;
                int       lastU0 = -1, lastU1 = -1, taps = 0;
                for (int x = 0; x < out.w; ++x) {
                    const int sx = x * s.stride - s.left;
                    const int u0 = std::max(0, -sx), u1 = std::min(s.kw, in.w - sx);
                    if (u0 != lastU0 || u1 != lastU1) {
                        taps = 0;
                        for (int v = std::max(0, -sy); v < std::min(s.kh, in.h - sy); ++v)
                            for (int u = u0; u < u1; ++u, ++taps) {
                                at[taps]  = ((ptrdiff_t)(sy + v) * in.w + u) * in.c;
                                row[taps] = v * s.kw + u;
                            }
                        lastU0 = u0;
                        lastU1 = u1;
                    }
                    m_k->sift(from + (ptrdiff_t)sx * in.c, at, s.weights.data(), row, taps, in.c, s.bias.data(), slope, s.act, to + ((size_t)y * out.w + x) * out.c);
                }
            }
        });
    }

    void Net::sum(const Step& s) {
        const Tensor &in = m_tensors[s.a], &b = m_tensors[s.b], &out = m_tensors[s.out];
        const float * pa = &m_memory[in.at], *pb = &m_memory[b.at];
        float*        to    = &m_memory[out.at];
        const float*  slope = s.slope.empty() ? nullptr : s.slope.data();
        for (int p = 0; p < out.h * out.w; ++p, pa += in.c, pb += b.c, to += out.c) {
            m_k->join(pa, pb, slope, s.act, to, b.c);
            if (b.c < out.c)
                m_k->join(pa + b.c, nullptr, slope ? slope + b.c : slope, s.act, to + b.c, out.c - b.c);
        }
    }

    void Net::pool(const Step& s) {
        const Tensor &in = m_tensors[s.a], &out = m_tensors[s.out];
        for (int y = 0; y < out.h; ++y)
            for (int x = 0; x < out.w; ++x) {
                const float* a = &m_memory[in.at] + ((size_t)2 * y * in.w + 2 * x) * in.c;
                m_k->peak(a, a + in.c, a + (size_t)in.w * in.c, a + (size_t)(in.w + 1) * in.c, &m_memory[out.at] + ((size_t)y * out.w + x) * out.c, in.c);
            }
    }

    void Net::grow(const Step& s) {
        const Tensor &in = m_tensors[s.a], &out = m_tensors[s.out];
        for (int y = 0; y < out.h; ++y)
            for (int x = 0; x < out.w; ++x) {
                // Pixel centers line up: output pixel x sits at x / 2 - 1/4 in the input.
                const float  fy = std::max(0.f, y * 0.5f - 0.25f), fx = std::max(0.f, x * 0.5f - 0.25f);
                const int    y0 = (int)fy, x0 = (int)fx, y1 = std::min(y0 + 1, in.h - 1), x1 = std::min(x0 + 1, in.w - 1);
                const float  dy = fy - y0, dx = fx - x0;
                const float* p = &m_memory[in.at];
                const auto   at = [&](int v, int u) { return p + ((size_t)v * in.w + u) * in.c; };
                m_k->blend(at(y0, x0), at(y0, x1), at(y1, x0), at(y1, x1), (1 - dy) * (1 - dx), (1 - dy) * dx, dy * (1 - dx), dy * dx,
                           &m_memory[out.at] + ((size_t)y * out.w + x) * out.c, in.c);
            }
    }

    void Net::mean(const Step& s) {
        const Tensor &in = m_tensors[s.a], &out = m_tensors[s.out];
        const float*  from = &m_memory[in.at];
        float*        to   = &m_memory[out.at];
        std::vector<float> total(in.c, 0.f);
        for (int p = 0; p < in.h * in.w; ++p, from += in.c)
            for (int c = 0; c < in.c; ++c)
                total[c] += from[c];
        for (int c = 0; c < in.c; ++c)
            to[c] = total[c] / (float)(in.h * in.w);
    }

    void Net::full(const Step& s) {
        const Tensor &in = m_tensors[s.a], &out = m_tensors[s.out];
        float*        to = &m_memory[out.at];
        m_k->mix(&m_memory[in.at], in.c, 1, in.c, s.weights.data(), s.bias.data(), nullptr, PLAIN, to, out.c, out.c);
        if (s.act == SIGMOID)
            for (int c = 0; c < out.c; ++c)
                to[c] = 1 / (1 + std::exp(-to[c]));
    }
}

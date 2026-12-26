// Compiled once per instruction set; the Makefile sets KERNEL_SET and the matching compiler flags.
// Nothing here may include a standard header with inline functions: a copy built for AVX-512 could
// otherwise be the one the linker keeps for everybody.
#include "kernels.hpp"

#include <immintrin.h>

namespace highfive {
    namespace {
#if defined(__AVX512F__)
        constexpr int W = 16, TILES = 14;
        using V         = __m512;
        inline V    load(const float* p) { return _mm512_loadu_ps(p); }
        inline void store(float* p, V v) { _mm512_storeu_ps(p, v); }
        inline V    all(float x) { return _mm512_set1_ps(x); }
        inline V    fma(V a, V b, V c) { return _mm512_fmadd_ps(a, b, c); }
        inline V    add(V a, V b) { return _mm512_add_ps(a, b); }
        inline V    mul(V a, V b) { return _mm512_mul_ps(a, b); }
        inline V    most(V a, V b) { return _mm512_max_ps(a, b); }
        inline V    least(V a, V b) { return _mm512_min_ps(a, b); }
        inline V    leak(V x, V slope) { return _mm512_mask_mul_ps(x, _mm512_cmp_ps_mask(x, _mm512_setzero_ps(), _CMP_LT_OQ), x, slope); }
#elif defined(__AVX2__)
        constexpr int W = 8, TILES = 6;
        using V         = __m256;
        inline V    load(const float* p) { return _mm256_loadu_ps(p); }
        inline void store(float* p, V v) { _mm256_storeu_ps(p, v); }
        inline V    all(float x) { return _mm256_set1_ps(x); }
        inline V    fma(V a, V b, V c) { return _mm256_fmadd_ps(a, b, c); }
        inline V    add(V a, V b) { return _mm256_add_ps(a, b); }
        inline V    mul(V a, V b) { return _mm256_mul_ps(a, b); }
        inline V    most(V a, V b) { return _mm256_max_ps(a, b); }
        inline V    least(V a, V b) { return _mm256_min_ps(a, b); }
        inline V    leak(V x, V slope) { return _mm256_blendv_ps(x, mul(x, slope), x); }
#else
        constexpr int W = 4, TILES = 3;
        using V         = __m128;
        inline V    load(const float* p) { return _mm_loadu_ps(p); }
        inline void store(float* p, V v) { _mm_storeu_ps(p, v); }
        inline V    all(float x) { return _mm_set1_ps(x); }
        inline V    fma(V a, V b, V c) { return _mm_add_ps(_mm_mul_ps(a, b), c); }
        inline V    add(V a, V b) { return _mm_add_ps(a, b); }
        inline V    mul(V a, V b) { return _mm_mul_ps(a, b); }
        inline V    most(V a, V b) { return _mm_max_ps(a, b); }
        inline V    least(V a, V b) { return _mm_min_ps(a, b); }
        inline V    leak(V x, V slope) {
            const V low = _mm_cmplt_ps(x, _mm_setzero_ps());
            return _mm_or_ps(_mm_and_ps(low, mul(x, slope)), _mm_andnot_ps(low, x));
        }
#endif
        constexpr int PANEL = 2 * W;

        inline V finish(V x, int act, const float* slope) {
            if (act == RELU6)
                return least(most(x, all(0)), all(6));
            if (act == PRELU)
                return leak(x, load(slope));
            if (act == RELU)
                return most(x, all(0));
            return x;
        }
        inline float finish1(float x, int act, const float* slope) {
            if (act == RELU6)
                return x < 0 ? 0 : x > 6 ? 6 : x;
            if (act == PRELU)
                return x < 0 ? x * *slope : x;
            if (act == RELU)
                return x < 0 ? 0 : x;
            return x;
        }

        template <int N>
        inline void tile(const float* in, size_t inStep, int depth, const float* w, const float* bias, const float* slope, int act, float* out, size_t outStep, int channels) {
            V lo[N], hi[N];
            const V bl = load(bias), bh = load(bias + W);
#pragma GCC unroll 16
            for (int n = 0; n < N; ++n) {
                lo[n] = bl;
                hi[n] = bh;
            }
            for (int k = 0; k < depth; ++k, w += PANEL) {
                const V wl = load(w), wh = load(w + W);
#pragma GCC unroll 16
                for (int n = 0; n < N; ++n) {
                    const V x = all(in[n * inStep + k]);
                    lo[n]     = fma(x, wl, lo[n]);
                    hi[n]     = fma(x, wh, hi[n]);
                }
            }
#pragma GCC unroll 16
            for (int n = 0; n < N; ++n) {
                const V a = finish(lo[n], act, slope), b = finish(hi[n], act, slope ? slope + W : slope);
                float*  to = out + n * outStep;
                if (channels >= PANEL) {
                    store(to, a);
                    store(to + W, b);
                } else {
                    alignas(64) float part[PANEL];
                    store(part, a);
                    store(part + W, b);
                    for (int c = 0; c < channels; ++c)
                        to[c] = part[c];
                }
            }
        }

        using Tile = void (*)(const float*, size_t, int, const float*, const float*, const float*, int, float*, size_t, int);
        template <int N>
        struct Table {
            static Tile get(int n) { return n == N ? &tile<N> : Table<N - 1>::get(n); }
        };
        template <>
        struct Table<0> {
            static Tile get(int) { return nullptr; }
        };

        void mix(const float* in, size_t inStep, int pixels, int depth, const float* panels, const float* bias, const float* slope, int act, float* out, size_t outStep,
                 int channels) {
            // Enough pixels at a time that their inputs stay in the nearest cache while every group of weights passes over them.
            for (int p = 0; p < pixels; p += TILES) {
                const int    n    = pixels - p < TILES ? pixels - p : TILES;
                const Tile   run  = Table<TILES>::get(n);
                const float* from = in + p * inStep;
                for (int c = 0; c < channels; c += PANEL)
                    run(from, inStep, depth, panels + (size_t)c * depth, bias + c, slope ? slope + c : slope, act, out + p * outStep + c, outStep, channels - c);
            }
        }

        template <int N>
        inline void sieve(const float* in, const ptrdiff_t* at, const float* weights, const int* row, int taps, int channels, const float* bias, const float* slope, int act,
                          float* out) {
            V sum[N];
#pragma GCC unroll 8
            for (int n = 0; n < N; ++n)
                sum[n] = load(bias + n * W);
            for (int t = 0; t < taps; ++t) {
                const float* x = in + at[t];
                const float* w = weights + (size_t)row[t] * channels;
#pragma GCC unroll 8
                for (int n = 0; n < N; ++n)
                    sum[n] = fma(load(x + n * W), load(w + n * W), sum[n]);
            }
#pragma GCC unroll 8
            for (int n = 0; n < N; ++n)
                store(out + n * W, finish(sum[n], act, slope ? slope + n * W : slope));
        }

        void sift(const float* in, const ptrdiff_t* at, const float* weights, const int* row, int taps, int channels, const float* bias, const float* slope, int act, float* out) {
            int c = 0;
            for (; c + 8 * W <= channels; c += 8 * W)
                sieve<8>(in + c, at, weights + c, row, taps, channels, bias + c, slope ? slope + c : slope, act, out + c);
            const auto rest = [&]<int N>() {
                for (; c + N * W <= channels; c += N * W)
                    sieve<N>(in + c, at, weights + c, row, taps, channels, bias + c, slope ? slope + c : slope, act, out + c);
            };
            rest.template operator()<4>();
            rest.template operator()<2>();
            rest.template operator()<1>();
            if (c == channels)
                return;
#if defined(__AVX512F__)
            if (channels - c == 8 && act == RELU6) {
                __m256 sum = _mm256_loadu_ps(bias + c);
                for (int t = 0; t < taps; ++t)
                    sum = _mm256_fmadd_ps(_mm256_loadu_ps(in + c + at[t]), _mm256_loadu_ps(weights + c + (size_t)row[t] * channels), sum);
                _mm256_storeu_ps(out + c, _mm256_min_ps(_mm256_max_ps(sum, _mm256_setzero_ps()), _mm256_set1_ps(6)));
                return;
            }
#endif
            float     sum[W]{};
            const int left = channels - c;
            for (int i = 0; i < left; ++i)
                sum[i] = bias[c + i];
            for (int t = 0; t < taps; ++t) {
                const float* x = in + c + at[t];
                const float* w = weights + c + (size_t)row[t] * channels;
                for (int i = 0; i < left; ++i)
                    sum[i] += x[i] * w[i];
            }
            for (int i = 0; i < left; ++i)
                out[c + i] = finish1(sum[i], act, slope ? slope + c + i : slope);
        }

        void join(const float* a, const float* b, const float* slope, int act, float* out, int channels) {
            int c = 0;
            for (; c + W <= channels; c += W) {
                V x = load(a + c);
                if (b)
                    x = add(x, load(b + c));
                store(out + c, finish(x, act, slope ? slope + c : slope));
            }
            for (; c < channels; ++c)
                out[c] = finish1(a[c] + (b ? b[c] : 0), act, slope ? slope + c : slope);
        }

        void peak(const float* a, const float* b, const float* c, const float* d, float* out, int channels) {
            for (int i = 0; i + W <= channels; i += W)
                store(out + i, most(most(load(a + i), load(b + i)), most(load(c + i), load(d + i))));
        }

        void blend(const float* a, const float* b, const float* c, const float* d, float wa, float wb, float wc, float wd, float* out, int channels) {
            const V va = all(wa), vb = all(wb), vc = all(wc), vd = all(wd);
            for (int i = 0; i + W <= channels; i += W)
                store(out + i, fma(load(d + i), vd, fma(load(c + i), vc, fma(load(b + i), vb, mul(load(a + i), va)))));
        }
    }

#define SET_NAME_(x) #x
#define SET_NAME(x) SET_NAME_(x)
#define SET_JOIN_(x) kernels##x
#define SET_JOIN(x) SET_JOIN_(x)
    extern const Kernels SET_JOIN(KERNEL_SET);
    const Kernels        SET_JOIN(KERNEL_SET) = {SET_NAME(KERNEL_SET), W, TILES, mix, sift, join, peak, blend};
}

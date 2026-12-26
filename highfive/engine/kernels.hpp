// The inner loops, built three times from kernels.cpp: for any 64-bit PC, for AVX2 and for AVX-512.
// pick() returns the best set this processor can run.
#pragma once

#include <cstddef>

namespace highfive {

    enum Act { PLAIN = 0, RELU = 1, RELU6 = 3, PRELU = 4, SIGMOID = 5 };

    struct Kernels {
        const char* name;
        int         width; // floats in one register
        int         tiles; // pixels one inner loop takes at a time

        // out[pixel][to] = sum over k of in[pixel][k] * weight[k][to] + bias[to], then the activation.
        // `panels` holds the weights in groups of 2 * width output channels: [group][k][2 * width].
        void (*mix)(const float* in, size_t inStep, int pixels, int depth, const float* panels, const float* bias, const float* slope, int act, float* out,
                    size_t outStep, int channels);
        // One pixel of a depthwise layer: `taps` inputs, each at in + at[t], with their own row of weights.
        void (*sift)(const float* in, const ptrdiff_t* at, const float* weights, const int* row, int taps, int channels, const float* bias, const float* slope, int act,
                     float* out);
        // out = a + b (b may be missing), then the activation. Works in place.
        void (*join)(const float* a, const float* b, const float* slope, int act, float* out, int channels);
        void (*peak)(const float* a, const float* b, const float* c, const float* d, float* out, int channels);
        // out = a * wa + b * wb + c * wc + d * wd
        void (*blend)(const float* a, const float* b, const float* c, const float* d, float wa, float wb, float wc, float wd, float* out, int channels);
    };

    extern const Kernels kernelsPlain, kernelsAvx2, kernelsAvx512;
    // `name` forces one set ("plain", "avx2", "avx512") for tests; null picks by processor.
    const Kernels& pick(const char* name = nullptr);
}

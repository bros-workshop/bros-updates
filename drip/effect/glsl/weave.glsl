// Weave and Unravel use the same two-ply yarn. Here it arrives from both sides
// and catches on a rising row of loops. Everything follows the window's clock.
#include "unravel_layout.glsl"

float span() { return min(uBox.z, uBox.w); }

// A little slack in the middle, then a traveling pull, then a straight bound edge.
// x and the return value are window coordinates, 0..1. Both ends are exact.
float hem(float x) {
    float t = sat((uProgress - .045) / .775);
    float lift = mix(t, ease3(t), .48);
    float slack = sin(PI * t);
    float bow = .066 * sin(TAU * (x * .94 + uSeed - .72 * t)) - .10 * sin(PI * x);
    return 1. - lift + slack * bow * span() / uBox.w;
}

float shuttle(float side) {
    float t = smoothstep(0., .91, uProgress);
    return .5 - side * (.39 * cos(TAU * t) + .052 * sin(3. * PI * t + 5. * uSeed));
}

float tension() { return smoothstep(.0, .065, uProgress) * (1. - smoothstep(.79, .91, uProgress)); }
vec3 dye(float x) { return paletteAt(.78 * x + .17 * uSeed + .10 * uProgress); }

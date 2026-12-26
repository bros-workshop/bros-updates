// eclipse_bead.frag - the last point of sun, with its rays engraved instead of blurred
#include "fx_common.glsl"
#include "eclipse_common.glsl"
in vec2 vPx;
out vec4 fragColor;

vec3 bead(vec2 k, float D, float salt) {
    if (D < 0.002) return vec3(0.0);
    float l = length(k), th = atan(k.y, k.x) / TAU + 0.5;
    float ends = smoothstep(290.0, 60.0, l);
    vec3 c = D * (vec3(1.0, 0.86, 0.58) * exp(-l * l / 380.0) * 34.0 + (vec3(1.0, 0.74, 0.40) * exp(-l / 34.0) * 1.1 + vec3(1.0, 0.52, 0.14) * exp(-l / 70.0) * 0.12) * ends * ends);
    const float n = 48.0;
    float i = floor(th * n + 0.5), f = abs(th * n - i) * TAU / n * l, id = mod(i, n) + salt;
    float len = (30.0 + 150.0 * pow(ecHash(id * 1.7 + 4.0), 2.0) + step(0.9, ecHash(id * 3.1)) * 230.0) * sqrt(D);
    float v = clamp(1.0 - l / max(len, 1.0), 0.0, 1.0);
    return c + vec3(1.0, 0.74, 0.32) * smoothstep(1.7 * v + 0.7, 0.1, f) * v * v * D * 2.6;
}

void main() {
    vec3 c = bead((vPx - uLast.xy) / uWay.z, uTwin.w, 0.0);
    if (uTwin.z > 0.0) c += bead((vPx - uTwin.xy) / uWay.z, uTwin.z, 100.0) * 0.8;
    // the moon keeps its own face dark
    float e = (length(vPx - uMoon.xy) - uMoon.z) / uWay.z;
    c *= mix(0.45, 1.0, smoothstep(-6.0, 4.0, e));
    c = max(c - 0.0012, 0.0);
    if (c.r <= 0.0) discard;
    fragColor = ecLight(c, vPx);
}

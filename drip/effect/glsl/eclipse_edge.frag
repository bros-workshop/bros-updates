// eclipse_edge.frag - the light along the moon's edge: a thread, beads in the valleys, arches, and the engraved crown
#include "fx_common.glsl"
#include "eclipse_common.glsl"
uniform vec4 uArch[3];  // place along the edge (fb px), half its width, its height, how bright
in vec2 vPx;
out vec4 fragColor;

void main() {
    float p = uTell.x, unit = uWay.z;
    vec2 d = vPx - uMoon.xy;
    float arc = ecArc(d), hill = ecHills(arc), e = (length(d) - uMoon.z - hill) / unit + 4.0, x = arc / unit;
    hill /= unit;
    float inside = 1.0 - smoothstep(-uScale, uScale, ecWindow(vPx));
    float near = smoothstep(0.45, 0.93, p), left = 1.0 - smoothstep(0.97, 1.0, p);
    float along = exp(-pow(length(vPx - uLast.xy) / uLast.z, 2.0));
    vec3 c = vec3(0.0);
    if (inside * left > 0.0 && e < 70.0) {
        float valley = pow(1.0 - clamp(hill / 9.0, 0.0, 1.0), 3.0), out_ = step(0.0, e);
        float thread = exp(-abs(e) / 1.5) * (0.55 + 2.2 * near) + out_ * (exp(-e / 14.0) * 0.20 * (0.3 + near) + exp(-e / 30.0) * 0.030 * near * smoothstep(68.0, 24.0, e));
        float beads = smoothstep(0.30, 0.62, valley) * near * exp(-abs(e) / (e < 0.0 ? 1.7 : 3.4)) * 9.0;
        c += (vec3(1.0, 0.62, 0.16) * thread * 0.8 + vec3(1.0, 0.84, 0.52) * beads) * inside * left;
        // the thin red layer that only shows now
        c += vec3(1.0, 0.03, 0.06) * exp(-abs(e - 3.0) / 4.0) * smoothstep(-9.0, 0.0, e) * pow(ecNoise(x / 26.0 + 90.0), 6.0) * 5.0 * inside * left * near * (0.1 + along);
    }
    float crown = uLast.w;
    if (crown > 0.0 && e > -2.0) {
        // burin strokes standing on the edge, longest by the last corner
        float q = x / 8.5 + ecNoise(e * 0.012 + x / 133.0 + 50.0) * 1.3, id = floor(q), f = abs(fract(q) - 0.5);
        float plume = ecNoise(id * 0.06 + 20.0), long_ = pow(ecHash(id * 0.37 + 5.0), mix(1.6, 2.8, uTell.y));
        float len = min((26.0 + 230.0 * long_ * (0.4 + plume * 1.2)) * (0.25 + along * mix(1.25, 1.75, uTell.y)), 400.0) * crown;
        float v = clamp(1.0 - max(e, 0.0) / max(len, 1.0), 0.0, 1.0) * smoothstep(-0.9, 0.9, e), wide = 0.05 + (0.17 + 0.13 * ecHash(id * 1.9 + 11.0)) * v * v;
        float dash = v > 0.34 ? 1.0 : step(abs(fract(e / 9.0 + ecHash(id) * 7.0 - uTime * 1.2) - 0.5) * 2.0, v * 2.6);
        float aa = 0.075 / max(unit * 0.8, 0.5);
        c += mix(vec3(0.9, 0.26, 0.02), vec3(1.0, 0.66, 0.24), v) * smoothstep(wide + aa, wide - aa * 0.7, f) * v * dash * (0.25 + along) * crown * (0.8 + 0.9 * ecHash(id * 2.3 + 31.0));
        c += vec3(1.0, 0.55, 0.14) * exp(-max(e, 0.0) / 34.0) * 0.045 * crown * along;
        // arches of red fire standing on the limb, a few strokes each
        for (int i = 0; i < 3; i++) {
            vec4 a = uArch[i];
            if (a.w <= 0.0) continue;
            vec2 k = vec2(x - a.x / unit, max(e, 0.0)) / vec2(a.y, a.z);
            k.x -= 0.35 * k.y * k.y * (ecHash(float(i) * 3.0) - 0.5) * 2.0;
            float rho = length(k), n = a.z / 5.5;
            if (rho > 1.05) continue;
            float line = rho * n + 0.6 * ecNoise(k.x * 3.0 + float(i) * 9.0), wide_ = 0.10 + 0.16 * ecHash(floor(line) + float(i) * 13.0);
            float s = smoothstep(wide_ + 0.12, wide_ - 0.06, abs(fract(line) - 0.5)) * smoothstep(1.02, 0.94, rho) * smoothstep(0.22, 0.60, rho);
            s *= (0.35 + 0.65 * ecHash(floor(line) * 1.7 + float(i))) * (0.35 + 0.65 * k.y);
            c = mix(c, vec3(1.0, 0.03, 0.055) * a.w * 1.1 + vec3(0.0, 0.40, 0.20) * a.w * smoothstep(0.75, 1.0, rho) * k.y, clamp(s * 1.3, 0.0, 1.0));
        }
    }
    c = max(c - 0.0012, 0.0);
    if (c.r <= 0.0) discard;
    fragColor = ecLight(c, vPx);
}

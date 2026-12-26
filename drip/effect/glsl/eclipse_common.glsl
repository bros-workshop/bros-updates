// eclipse_common.glsl - the moon crossing one window (Eclipse.hpp plans it). Include after fx_common.
uniform vec4 uMoon;    // center, radius (fb px), softness
uniform vec4 uWay;     // where the moon is going, one unit in fb px, how dark it is
uniform vec4 uLast;    // the last bead (fb px), how far the crown reaches along the edge, how bright it stands
uniform vec4 uTwin;    // the second bead (fb px), its light, the first one's light
uniform vec4 uTell;    // moon progress (1: the last bead goes out), quiet sun, guest, 1 = opening
uniform vec4 uEdge;    // light fades out before this rect (fb px: left, top, right, bottom)

uniform vec4 uFrame;   // border and shadow around the window inside uBox (left, top, right, bottom)

// Signed distance to the window itself, without the border and shadow a closing one carries in its picture.
float ecWindow(vec2 px) {
    vec4 b = vec4(uBox.xy + uFrame.xy, uBox.zw - uFrame.xy - uFrame.zw);
    return rrSDFp(px - b.xy - 0.5 * b.zw, 0.5 * b.zw, uRadius, max(uRoundPower, 1.0));
}

float ecHash(float x) { return hash11(x + uSeed * 61.7); }
float ecNoise(float x) { float i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f); return mix(ecHash(i), ecHash(i + 1.0), f); }

// Along the moon's edge, 0 where it leads, in fb px. The seam is behind the moon, where nobody looks.
float ecArc(vec2 d) { return atan(uWay.x * d.y - uWay.y * d.x, dot(uWay.xy, d)) * uMoon.z; }

// The moon's profile: hills up to nine pixels high. The beads are the light in the valleys between them.
float ecHills(float arc) {
    arc = arc / uWay.z + 4000.0;
    return (ecNoise(arc / 39.0) * 0.6 + ecNoise(arc / 14.6 + 300.0) * 0.3 + ecNoise(arc / 6.4 + 700.0) * 0.15) * 9.0 * uWay.z;
}

// Linear light to the screen, with a shoulder that keeps gold gold instead of washing it out.
vec3 ecFilm(vec3 x) {
    x *= 1.12;
    float m = max(x.r, max(x.g, x.b)) + 1e-5;
    float n = clamp(m * (2.51 * m + 0.03) / (m * (2.43 * m + 0.59) + 0.14), 0.0, 1.0);
    return pow(mix(x * (n / m), vec3(1.0), smoothstep(1.6, 9.0, m) * 0.85), vec3(1.0 / 2.2));
}

float ecFade(vec2 px) {
    vec4 d = vec4(px - uEdge.xy, uEdge.zw - px) / (64.0 * uWay.z);
    vec4 f = smoothstep(0.0, 1.0, d);
    return f.x * f.y * f.z * f.w;
}

// Light over whatever is there: gold stays gold on a white page too.
vec4 ecLight(vec3 c, vec2 px) {
    c = ecFilm(c) * ecFade(px);
    float a = max(c.r, max(c.g, c.b));
    return vec4(c, a);
}

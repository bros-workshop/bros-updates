// eclipse_guest.frag - who turns up when it gets dark: birds going home, a shooting star, somebody on the moon's edge
#include "fx_common.glsl"
#include "eclipse_common.glsl"
uniform vec4 uGuest;  // where (fb px), how big one length is, how much of it shows
uniform vec4 uPose;   // which way is ahead, how far through it is, mirrored
in vec2 vPx;
out vec4 fragColor;

float line(vec2 p, vec2 a, vec2 b, float ra, float rb) {
    vec2 k = p - a, d = b - a;
    float t = clamp(dot(k, d) / dot(d, d), 0.0, 1.0);
    return length(k - d * t) - mix(ra, rb, t);
}
float blend(float a, float b, float k) { float h = max(k - abs(a - b), 0.0) / k; return min(a, b) - h * h * k * 0.25; }
float egg(vec2 p, vec2 c, vec2 r, float turn) {
    p -= c;
    float s = sin(turn), n = cos(turn);
    p = vec2(n * p.x + s * p.y, n * p.y - s * p.x);
    float k = length(p / r);
    return k * (k - 1.0) / max(length(p / (r * r)), 1e-4);
}
vec2 knee(vec2 a, vec2 b, float bend) { vec2 d = b - a; return (a + b) * 0.5 + vec2(-d.y, d.x) * bend; }

// One long hare at full stretch and gathered under itself, x ahead, y up, about one length long.
float hare(vec2 p, float beat) {
    float g = 0.5 + 0.5 * sin(beat), lean = 0.16 * cos(beat);
    float s = sin(lean), n = cos(lean);
    p.y -= 0.24;
    p = vec2(n * p.x + s * p.y, n * p.y - s * p.x);
    p.y += 0.24;
    float long_ = mix(1.10, 0.90, g);
    p.x /= long_;
    float d = egg(p, vec2(-0.02, 0.31 + 0.03 * g), vec2(0.30, 0.125), 0.10);
    d = blend(d, egg(p, vec2(-0.22, 0.30), vec2(0.17, 0.145), 0.5), 0.08);
    d = blend(d, length(p - vec2(0.21, 0.33)) - 0.095, 0.08);
    d = blend(d, line(p, vec2(0.21, 0.37), vec2(0.31, 0.44), 0.095, 0.075), 0.07);
    d = blend(d, egg(p, vec2(0.375, 0.470), vec2(0.115, 0.075), -0.30), 0.04);
    d = min(d, min(line(p, vec2(0.33, 0.52), vec2(0.20, 0.64 + 0.03 * g), 0.026, 0.040), line(p, vec2(0.20, 0.64 + 0.03 * g), vec2(0.07, 0.72 + 0.06 * g), 0.040, 0.012)));
    d = min(d, min(line(p, vec2(0.31, 0.50), vec2(0.15, 0.56 + 0.03 * g), 0.024, 0.034), line(p, vec2(0.15, 0.56 + 0.03 * g), vec2(0.00, 0.59 + 0.06 * g), 0.034, 0.010)));
    d = min(d, length(p - vec2(-0.40, 0.39)) - 0.058);
    for (int i = 0; i < 2; i++) {
        float h = clamp(g + (float(i) - 0.5) * 0.22, 0.0, 1.0);
        vec2 hip = vec2(-0.25, 0.25), foot = mix(vec2(-0.66, 0.07), vec2(0.13, 0.00), h), k = knee(hip, foot, mix(-0.10, 0.42, h));
        d = min(d, blend(line(p, hip, k, 0.095, 0.048), line(p, k, foot, 0.040, 0.026), 0.05));
        vec2 arm = vec2(0.22, 0.27), paw = mix(vec2(0.62, 0.10), vec2(0.00, 0.02), h), e = knee(arm, paw, mix(-0.12, -0.22, h));
        d = min(d, blend(line(p, arm, e, 0.055, 0.034), line(p, e, paw, 0.032, 0.022), 0.03));
    }
    return d * 0.85;
}

void main() {
    vec2 ahead = vec2(cos(uPose.x), sin(uPose.x)), up = vec2(ahead.y, -ahead.x) * uPose.z;
    vec2 k = (vPx - uGuest.xy) / uGuest.z, p = vec2(dot(k, ahead), dot(k, up));
    float px = 1.0 / uGuest.z, show = uGuest.w, now = uPose.y;
    int who = int(uTell.z + 0.5);
    vec4 o = vec4(0.0);
    if (who == 5) {
        float d = hare(p, uPose.w);
        float a = smoothstep(0.7 * px, -0.7 * px, d);
                // lit along the back, where the crown is; the belly and the legs stay ink
        float wide = 1.7 * uWay.z * px, back = smoothstep(0.10, 0.42, p.y);
        float rim = smoothstep(-wide, -0.3 * wide, d) * a * mix(0.35, 1.0, back);
        o = vec4(vec3(1.0, 0.80, 0.44) * rim, a);
        o.rgb += vec3(1.0, 0.6, 0.2) * 0.16 * exp(-max(d, 0.0) * uGuest.z / (7.0 * uWay.z)) * (1.0 - a);
    } else if (who == 2) {
        for (int i = 0; i < 11; i++) {
            vec3 q = hash31(float(i) * 3.1 + uSeed * 77.0);
            float side = (i & 1) == 0 ? 1.0 : -1.0, rank = float((i + 1) / 2);
            vec2 at = vec2(-rank * 0.115, side * rank * 0.072) + (q.xy - 0.5) * vec2(0.09, 0.06) + 0.012 * sin(uTime * 3.0 + q.z * 9.0);
            vec2 b = p - at;
            float size = 0.034 + 0.012 * q.z;
            if (abs(b.x) > size * 1.4 || abs(b.y) > size * 1.4) continue;
            float flap = sin(uTime * 15.0 + q.y * 6.3);
            // two bent wings and a short body, the way a far bird is drawn with a pen
            float d = 1.0;
            for (int j = 0; j < 2; j++) {
                float s = j == 0 ? 1.0 : -1.0;
                vec2 root = vec2(0.0), mid = vec2(0.10 + 0.34 * s, 0.24 + 0.20 * flap) * size, tip = vec2(-0.06 + 0.95 * s, 0.10 + 0.55 * flap) * size;
                d = min(d, min(line(b, root, mid, 0.10 * size, 0.085 * size), line(b, mid, tip, 0.085 * size, 0.012 * size)));
            }
            d = min(d, line(b, vec2(0.20, -0.02) * size, vec2(-0.26, -0.05) * size, 0.10 * size, 0.03 * size));
            float a = smoothstep(0.8 * px, -0.6 * px, d);
            float lit = smoothstep(-2.4 * px, 0.2 * px, d) * a;
            o = vec4(mix(o.rgb, vec3(1.0, 0.76, 0.38) * lit * 0.75, a), max(o.a, a));
        }
    } else {
        // a stroke that thins and breaks into dashes behind the head
        float head = now * 1.15, tail = max(head - 0.42, 0.0), t = clamp((p.x - tail) / max(head - tail, 1e-3), 0.0, 1.0);
        float d = abs(p.y) * uGuest.z / uWay.z, w = 0.35 + 1.5 * t * t;
        float dash = t > 0.45 ? 1.0 : step(abs(fract(p.x * 34.0) - 0.5) * 2.0, t * 2.2);
        float in_ = step(tail, p.x) * step(p.x, head);
        float l = exp(-d * d / (w * w)) * t * t * dash * in_ + exp(-length(p - vec2(head, 0.0)) * uGuest.z / (3.2 * uWay.z)) * 0.9;
        vec3 c = mix(vec3(0.72, 0.80, 1.0), vec3(1.0, 0.95, 0.82), t) * l * smoothstep(1.0, 0.8, now);
        o = vec4(c, max(c.r, max(c.g, c.b)));
    }
    fragColor = o * show * ecFade(vPx);
}

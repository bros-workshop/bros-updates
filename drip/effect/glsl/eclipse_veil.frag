// eclipse_veil.frag - the window in eclipse light, and the dark where the moon has been
#include "fx_common.glsl"
#include "eclipse_common.glsl"
in vec2 vPx;
out vec4 fragColor;

void main() {
    float p = uTell.x, unit = uWay.z, dark = uWay.w;
    vec2 d = vPx - uMoon.xy;
    float r = length(d), e = r - uMoon.z;
    float lit = 0.0, arc = 0.0;
    bool edge = e < 12.0 * unit;
    if (edge && e > -14.0 * unit) {
        arc = ecArc(d);
        e += 4.0 * unit - ecHills(arc);
        lit = smoothstep(-0.8 * uScale, 0.8 * uScale + uMoon.w, e);
    } else if (!edge) lit = 1.0;
    float gone = smoothstep(1.03, 0.985, p);
    lit *= gone;

    vec4 w = lit > 0.0 ? canvasColorPx(vPx) : vec4(0.0);
    if (uMatte == 1) {
        fragColor = vec4(vec3(w.r * lit), 1.0);
        return;
    }
    float frame = ecWindow(vPx), inside = 1.0 - smoothstep(-0.7 * uScale, 0.7 * uScale, frame);
    vec4 o = vec4(0.0);
    if (lit > 0.0) {
        // Eclipse light: dimmer, silver, every edge a little harder. What shows through the glass dims with it.
        float g = dot(w.rgb, vec3(0.3, 0.55, 0.15));
        vec3 c = mix(w.rgb, vec3(g) * vec3(0.94, 0.97, 1.10), dark * 0.45);
        float keep = 1.0 - 0.62 * dark * inside;
        c *= keep;
        c += (c - 0.5 * g) * 0.22 * dark;
        // Shadow bands: just before the end, thin ripples of dark run over everything.
        float bands = smoothstep(0.60, 0.80, p) * smoothstep(1.02, 0.90, p);
        if (bands > 0.0) {
            vec2 u = uWay.xy, k = vPx / unit;
            float wave = dot(k, u) * 0.20 + vnoise(vec2(dot(k, vec2(-u.y, u.x)) * 0.012 + uTime * 1.5, dot(k, u) * 0.006 + uSeed * 40.0)) * 7.0 - uTime * 34.0;
            c *= 1.0 + 0.075 * bands * sin(wave) * (0.55 + 0.45 * sin(wave * 0.31));
        }
        // Light through small gaps throws the shape of the sun: circles that turn to crescents as the moon goes over.
        float falls = smoothstep(0.10, 0.36, p) * smoothstep(1.0, 0.86, p) * inside;
        if (falls > 0.0) {
            float dap = 0.0, bite = mix(2.15, 0.30, smoothstep(0.0, 0.88, p));
            vec2 v = normalize(boxCenter() - uMoon.xy + 1e-3);
            for (int L = 0; L < 2; L++) {
                float cell = (L == 0 ? 92.0 : 58.0) * unit;
                vec2 sway = vec2(sin(uTime * 1.9 + float(L) * 2.0), cos(uTime * 1.3 + float(L))) * 0.05; // leaves move
                vec2 k = vPx / cell + sway + float(L) * 7.3 + uSeed * 37.0, id = floor(k);
                vec2 a = hash22(id + 3.0);
                if (a.x < 0.70) continue;
                vec2 b = hash22(id + 41.0);
                vec2 f = (fract(k) - 0.5 - (b - 0.5) * 0.35) * cell;
                float R = cell * (0.12 + 0.13 * a.y), soft = 2.2 * unit;
                float s = smoothstep(R, R - soft, length(f)) * smoothstep(R * 0.98 - soft, R * 0.98, length(f - v * R * bite));
                dap += s * (0.35 + 0.65 * hash12(id + 13.0));
            }
            c += vec3(1.0, 0.80, 0.46) * dap * 0.26 * falls;
        }
        o = vec4(c, 1.0 - (1.0 - w.a) * keep) * lit;
    }
    // Under the moon: the desktop again, dark near the edge, and it is dark enough there for stars.
    float under = (1.0 - lit) * inside;
    if (under > 0.0) {
        float umbra = smoothstep(0.0, -240.0 * unit, r - uMoon.z);
        float shade = 0.9 * (1.0 - umbra) * smoothstep(1.33, 1.0, p) * under;
        shade *= mix(1.0, smoothstep(0.0, 120.0 * unit, -frame), smoothstep(0.55, 0.98, p)); // no square of dark left behind
        vec4 back = backColorPx(vPx) * float(uHasBack);
        o += vec4(back.rgb * under * (1.0 - shade), max(shade, float(uHasBack) * under));
        if (shade > 0.05) {
            vec2 k = vPx / (30.0 * unit), id = floor(k), a = hash22(id + uSeed * 91.0);
            if (a.x > 0.86) {
                vec2 f = (fract(k) - 0.5 - (hash22(id + 7.0) - 0.5) * 0.8) * 30.0;
                float s = exp(-dot(f, f) / (0.55 + 1.1 * a.y)) * shade * (0.55 + 0.45 * sin(uTime * 9.0 + a.y * 40.0));
                o.rgb += mix(vec3(1.0, 0.84, 0.58), vec3(0.70, 0.80, 1.0), step(0.7, a.y)) * s * (0.35 + 0.65 * a.y);
            }
        }
    }
    if (o.a <= 0.0 && o.r <= 0.0) discard;
    fragColor = o;
}

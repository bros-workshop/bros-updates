// flames_front.frag - the flames and hot glow, drawn last (mostly additive light).
// The grid vertex shader supplies low-frequency envelopes (fuel below this point, hot core, light
// spill, mean height above the fuel). Here we carve them into tongues with buoyant, accelerating
// noise and shade them as emissive gas: white-yellow at the dense base, orange in the body, deep
// red at the tips, with gaps between tongues so the burning window shows through.
#include "flames_common.glsl"
uniform sampler2D uNoise;
uniform int uDebug;
in vec2 vPx;
in vec4 vFire;
in vec4 vInfo;
out vec4 fragColor;

vec4 nz(vec2 c) { return texture(uNoise, c * 0.125); }

// Turbulent noise for one flame layer, in [0,1]. q: position in flame lengths (x right, y up),
// hg: 0 at the fuel .. 1 up at the tips (more distortion and finer detail higher up).
float flameNoise(vec2 q, float hg, float t, float sc, float spd, vec2 so) {
    q /= sc;
    float y = max(q.y, -0.5);
    float Y = 2.0 * (sqrt(1.0 + y) - 1.0);  // buoyancy: rising gas accelerates and stretches
    vec4 w = nz(vec2(q.x * 0.6, Y * 0.5 - t * 0.9 * spd) + so);
    float x = q.x + (w.x - 0.5) * (0.12 + 0.6 * hg);
    vec4 a = nz(vec2(x * 2.1, Y * 0.95 - t * 2.6 * spd) + so.yx);
    vec4 b = nz(vec2(x * 6.0, Y * 3.4 - t * 7.0 * spd) + so * 1.7);
    float ridge = 1.0 - abs(2.0 * a.w - 1.0);
    return clamp(0.5 * a.z + 0.3 * ridge * ridge + 0.2 * b.y, 0.0, 1.0);
}

void main() {
    float E = vFire.x, Eh = vFire.y, G = vFire.z;
    float m = vInfo.x;
    if (uDebug == 1) { fragColor = vec4(min(E * 2.0, 1.0), min(Eh, 1.0), min(m * 0.5, 1.0) * step(0.001, E), 1.0); return; }
    float fade = endFade();
    if ((E + G + Eh) * fade < 0.002) discard;

    float L = flameLen();
#if DRIP_FIRE == 3
    gFireHue = (vPx.x - uBox.x) / max(uBox.z, 1.0) * 0.55 + (uBox.y - vPx.y) / max(uBox.w, 1.0) * 0.35 + uTime * 0.12 + uSeed;
#endif
    vec2 q = vec2(vPx.x - uBox.x, uBox.y + uBox.w - vPx.y) / L;
    float t = uTime;
    float pulse = firePulse(t);
    float e = 1.0 - exp(-2.6 * E * pulse);   // flame envelope 0..1
    float hg = smoothstep(0.0, 1.4, m);      // height within the flame: 0 base .. 1 tips

    // Two layers: broad billowing tongues + fast, fine licks.
    float n1 = flameNoise(q, hg, t, 1.0, 1.0, seedOffset(5.0));
    float n2 = flameNoise(q, hg, t, 0.42, 1.6, seedOffset(9.0));
    float n = 0.62 * n1 + 0.38 * n2;

    // Tongues: the higher up, the more noise is needed to stay lit -> the blaze breaks into separate
    // tongues and detached wisps towards the tips; the base stays solid.
    float need = mix(0.22, 0.78, hg);
    float body = e * (0.45 + 1.15 * n) - need;
    float D = smoothstep(0.0, 0.42, body);            // soft-edged density
    float edge = smoothstep(0.0, 0.08, body) - D;     // thin bright rim of each tongue (soft)

    // Temperature: hot where dense and low, cooling with height; the fresh front burns white-hot.
    float hot = min(Eh, 1.2);
    float temp = 0.26 + 0.34 * D * (1.0 - 0.6 * hg) + 0.12 * n2 * (1.0 - hg) + 0.24 * hot * (1.0 - hg) * D;
    temp = clamp(temp, 0.0, 1.0);
    float lum = D * (0.55 + 0.6 * n) + 0.25 * edge;
    vec3 hdr = blackbody(temp) * lum * 0.8;
    // Soft orange light spill around the blaze (also lights the surroundings).
    hdr += fireTint(vec3(1.0, 0.32, 0.06)) * G * 0.22 * pulse;
    // Filmic-ish tone map that keeps fire orange instead of clipping to white.
    vec3 col = hdr / (1.0 + hdr * 0.55);
    col = 1.0 - exp(-col * 1.35);
    // Mostly additive light; dense low flame occludes a little so it reads against bright windows.
    float a = D * mix(0.58, 0.08, hg);
    fragColor = vec4(col, a) * fade;
}

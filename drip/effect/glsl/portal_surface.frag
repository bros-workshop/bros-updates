// portal_surface.frag - a spark tears open a ring portal; the window is seen through the hole, swirled and
// lensed near the rim; the ring snaps onto the border and dissolves into it.
#include "fx_common.glsl"
#include "portal_common.glsl"
#include "hb_scanlines.glsl"
in vec2 vPx;
in vec2 vUv;
flat in vec4 vConst;
out vec4 fragColor;

void main() {
    vec2 px = vPx;
    float p = uProgress;
    float t = uTime;
    vec2 C = boxCenter();
    float d = ptHole(px, p);           // < 0 inside the hole
    float sdf = windowSDF(px);
    float W = ptRingWidth(p);
    float E = ptRingEnergy(p);

    // ---- what is seen through the hole: the window, swirled + lensed near the rim, calming down
    float calm = smoothstep(0.55, 0.85, p);
    float inside = 1.0 - smoothstep(-1.2 * uScale, 1.2 * uScale, d);
    vec2 rel = px - C;
    float rimK = exp(-max(-d, 0.0) / (0.10 * min(uBox.z, uBox.w) + 8.0 * uScale));
    float swirl = (1.0 - calm) * ptSpin() * (0.55 * rimK + 0.12) * (1.0 - smoothstep(0.0, 0.7, p) * 0.4);
    float cs = cos(swirl), sn = sin(swirl);
    vec2 sw = vec2(cs * rel.x - sn * rel.y, sn * rel.x + cs * rel.y);
    float lens = (1.0 - calm) * 0.22 * rimK;  // magnify towards the rim (content pulled inwards)
    vec2 spx = C + sw * (1.0 - lens);
    vec4 win = canvasColor(pxToUv(spx));
    // decorations (border / shadow outside the box) only after the snap: they are the ring's destination
    float decoOK = smoothstep(0.70, 0.86, p);
    float boxIn = 1.0 - smoothstep(-0.5 * uScale, 0.5 * uScale, sdf);
    float cover = max(inside * boxIn, decoOK * (1.0 - boxIn));
    if (uMatte == 1) {
        float v = canvasColor(vUv).r * inside;
        fragColor = vec4(v, v, v, 1.0);
        return;
    }

    // ---- the ring: a band of deck-colored energy streaming around the rim
    float ang = atan(rel.y, rel.x);
    float spin = ptSpin();
    float flow = ang * 3.0 - spin * t * 9.0;
    // fiery energy: streaks racing around the ring (anisotropic noise along the angle) + tongues flaring out
    float n1 = vnoise(vec2(flow * 2.0, d / (7.0 * uScale) + t * 3.0));
    float n2 = vnoise(vec2(ang * 31.0 - spin * t * 21.0, d / (3.0 * uScale) - t * 2.0));
    float n3 = vnoise(vec2(ang * 9.0 - spin * t * 6.0, t * 4.0));
    float band = exp(-pow(d / W, 2.0));
    float tongue = (0.6 + 1.8 * n3 * n3) * W;
    float outer = exp(-max(d, 0.0) / tongue) * smoothstep(-0.3 * W, 0.4 * W, d);  // ragged energy flaring outwards
    float inner = exp(-max(-d, 0.0) / (0.7 * W)) * (1.0 - step(0.0, d));           // glow spilling into the hole
    float core = exp(-pow(d / (0.22 * W + 0.7 * uScale), 2.0));                     // white-hot thin core
    float streak = smoothstep(0.35, 0.95, n2);
    float energy = E * (band * (0.5 + 0.9 * n1) + 0.85 * outer * (0.35 + n1 * n1) + 0.25 * inner + 0.8 * band * streak);
    vec3 deck = deckColor(ang / TAU + 0.35 * spin * t + 0.1 * n1);
    vec3 ringL = deck * energy * 1.5 + vec3(1.0, 0.97, 0.9) * core * E * (0.8 + 0.6 * streak);

    // ---- the spark at the very start (lens flare with spikes)
    float sparkE = smoothstep(0.0, 0.03, p) * (1.0 - smoothstep(0.06, 0.16, p));
    vec3 spark = vec3(0.0);
    if (sparkE > 0.001) {
        vec2 dd = rel / uScale;
        float flick = 0.8 + 0.2 * sin(t * 90.0);
        float flare = exp(-abs(dd.y) / 1.6) * exp(-abs(dd.x) / (60.0 + 260.0 * p));  // anamorphic streak
        spark = (vec3(1.0) * starShape(dd, 2.8, 30.0 + 60.0 * p) * 1.6 + vec3(0.85, 0.9, 1.0) * flare * 0.9 +
                 deckColor(t * 2.0) * exp(-length(dd) / 22.0) * 1.1) * sparkE * flick;
    }

    // ---- snap flash: when the ring lands on the border it flares once, then settles into the border glow
    float snapE = bump(p, 0.74, 0.05) * exp(-abs(sdf + 1.0 * uScale) / (2.5 * uScale));
    vec3 snap = mix(deck, vec3(1.0), 0.5) * snapE * 1.3;

    vec3 light = softLight(ringL + spark + snap);
    // house style (HOUSE-STYLE 3): bouncer's CRT scanlines on the ring's light, subtly (60 %, like the lock screen's
    // neon glow: dark rows keep 82 %); the window seen through the hole never gets them
    light *= hb_scan_tint(hb_scanline(px.y, uScale), 0.6 * uScanlines);
    vec4 c = win * cover;
    fragColor = vec4(c.rgb * (1.0 - 0.6 * clamp(energy, 0.0, 1.0)) + light, c.a);
}

// portal_common.glsl - the portal's hole, shared by the surface pass and the sparks. Include after fx_common.
//
// Timeline (progress p):
//   0.00-0.10  a spark flares at the window center
//   0.05-0.62  it tears open: a ring of deck-colored energy, the hole grows as a circle (content inside)
//   0.40-0.72  the circle stretches into the window's rounded rect
//   0.66-0.82  the ring snaps onto the border (flash, thins to the border width)
//   0.78-1.00  it dissolves into the real border glow

const float PT_OPEN0 = 0.05;
const float PT_OPEN1 = 0.60;
const float PT_MORPH0 = 0.40;
const float PT_MORPH1 = 0.72;

float ptRadius(float p) {  // circle radius (fb px) during the tear
    float g = easeOut((p - PT_OPEN0) / (PT_OPEN1 - PT_OPEN0), 2.6);
    return g * 0.5 * min(uBox.z, uBox.w) * 0.98;
}
float ptMorph(float p) { return ease3((p - PT_MORPH0) / (PT_MORPH1 - PT_MORPH0)); }

// Signed distance (fb px) to the hole's rim; < 0 inside the hole.
float ptHole(vec2 px, float p) {
    float dc = length(px - boxCenter()) - ptRadius(p);
    float m = ptMorph(p);
    if (m <= 0.0) return dc;
    return mix(dc, windowSDF(px), m);
}

// Distance from the center to the rim along direction dir (approximation for particles).
float ptRimAlong(vec2 dir, float p) {
    vec2 hs = 0.5 * uBox.zw;
    vec2 a = abs(dir) + 1e-5;
    float rect = min(hs.x / a.x, hs.y / a.y);
    return mix(ptRadius(p), rect, ptMorph(p));
}

// Ring rotation direction (+1/-1 per window) and angular speed.
float ptSpin() { return hash11(uSeed * 5.1 + 0.3) < 0.5 ? -1.0 : 1.0; }

// How strongly the ring burns at progress p (0 before the spark, peaks while tearing, thins at the snap).
float ptRingEnergy(float p) {
    return smoothstep(0.03, 0.12, p) * (1.0 - 0.45 * smoothstep(0.55, 0.75, p)) * (1.0 - smoothstep(0.80, 0.98, p));
}

// Ring half-thickness (fb px): fat while tearing, the border width after the snap.
float ptRingWidth(float p) {
    float big = 5.0 * uScale + 0.012 * min(uBox.z, uBox.w);
    return mix(big, 1.6 * uScale, smoothstep(0.62, 0.8, p));
}

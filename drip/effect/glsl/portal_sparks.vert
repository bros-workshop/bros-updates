// portal_sparks.vert - sparks flung off the portal ring, mostly tangentially (the ring spins), with drag and
// a little gravity; shaded by fx_star.frag.
layout(location = 0) in vec2 aCorner;

#include "particles_common.glsl"
#include "fx_common.glsl"
#include "portal_common.glsl"

out vec2 vLocal;
flat out vec4 vA;
flat out vec4 vB;
flat out vec4 vC;
flat out vec4 vD;

void main() {
    int i = gl_InstanceID;
    vec2 corner = aCorner * 2.0 - 1.0;
    gl_Position = vec4(-4.0, -4.0, 0.0, 1.0);
    vLocal = vec2(0.0);
    vA = vB = vC = vD = vec4(0.0);
    if (i >= uCount) return;

    uint seed = pSeedU() ^ 0x7a2b19c3U;
    uint s = pHash(uint(i) * 0x9e3779b9U ^ seed);
    float born = 0.07 + 0.66 * pow(pRand(s), 1.25);   // most while tearing open
    float life = 0.12 + 0.26 * pRand(s);
    float a = uProgress - born;
    if (a <= 0.0 || a >= life) return;
    float x = a / life;

    float spin = ptSpin();
    float ang0 = pRand(s) * TAU;
    // A spark rides the (still growing) rim, whipped along by the spin, and is flung outwards: polar
    // coordinates around the center relative to the CURRENT rim, plus gravity in screen space.
    float w0 = (4.0 + 7.0 * pRand(s)) * spin * 300.0 * uScale / max(ptRimAlong(vec2(0.7071), 0.3), 60.0 * uScale);  // ~constant tangential speed
    float tau = 0.06 + 0.05 * pRand(s);                      // drag
    float outS = (18.0 + 90.0 * pRand(s) * pRand(s)) * uScale / 0.1;   // outward speed (px / progress)
    float g = (900.0 + 900.0 * pRand(s)) * uScale;            // gravity, px / progress^2
    float p = uProgress;
    float ke = tau * (1.0 - exp(-a / tau));
    float ang = ang0 + w0 * ke;
    vec2 dir = vec2(cos(ang), sin(ang));
    vec2 head = boxCenter() + dir * (ptRimAlong(dir, p) + outS * ke) + vec2(0.0, 0.5 * g * a * a);
    float a2 = max(a - 0.02, 0.0), pp = p - (a - a2);
    float ke2 = tau * (1.0 - exp(-a2 / tau));
    float ang2 = ang0 + w0 * ke2;
    vec2 dir2 = vec2(cos(ang2), sin(ang2));
    vec2 tail = boxCenter() + dir2 * (ptRimAlong(dir2, pp) + outS * ke2) + vec2(0.0, 0.5 * g * a2 * a2);
    float hot = 1.0 - x;
    float I = (1.0 - smoothstep(0.5, 1.0, x)) * smoothstep(0.0, 0.02, a) * (0.8 + 0.6 * pRand(s)) * ptRingEnergy(born) * 2.6;
    I *= 0.75 + 0.25 * uQuality;
    if (I < 0.01) return;
    vec3 deck = deckColor(ang0 / TAU + 0.35 * spin * (born * 0.85) + 0.05);
    float rc = uScale * (0.75 + 0.8 * pRand(s)) * (0.6 + 0.4 * hot);
    float rcEff = max(rc, 0.7);
    float rh = rcEff * 5.0 + 2.0 * uScale;
    vec2 dv = head - tail;
    float L = length(dv);
    vec2 ax = L > 0.01 ? dv / L : vec2(1.0, 0.0);
    vec2 ay = vec2(-ax.y, ax.x);
    float smear = pow((2.0 * rcEff) / (2.0 * rcEff + L), 0.35);
    float hl = 0.5 * L;
    vLocal = corner * vec2(hl + rh, rh);
    vec2 pos = 0.5 * (head + tail) + ax * vLocal.x + ay * vLocal.y;
    vA = vec4(hl, rcEff, rh, 0.0);
    vB = vec4(mix(deck, vec3(1.0), 0.55 * hot + 0.2) * I * smear * 1.4, 0.0);
    vC = vec4(deck * I * 0.4, 0.0);
    vD = vec4(0.0, 0.25, ax);
    gl_Position = vec4(pxToClip(pos), 0.0, 1.0);
}

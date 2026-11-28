// flames_grid.vert.glsl - grid vertex shader for both flames programs. Owner: flames pass author.
// Drawn as one triangle strip per row of cells (gl_VertexID = column/row parity, gl_InstanceID = row).
// Each vertex marches igniteTime() taps down a turbulent streamline to find the burning fuel that
// feeds this point; the fragment shaders interpolate the result and add high-frequency detail.
uniform vec4 uRect;        // area covered by the grid (fb px)
uniform vec2 uGrid;        // number of cells: cols, rows
uniform sampler2D uNoise;  // tileable fbm, 4 channels (base octave: 8 cells per tile)
out vec2 vPx;
out vec4 vFire;  // x: flame density E, y: white-hot core, z: light spill, w: smoke density
out vec4 vInfo;  // x: mean height above the feeding fuel (flame lengths), y: fuel right here, z: lateral drift (px)

#include "flames_common.glsl"

vec4 nzv(vec2 c) { return textureLod(uNoise, c * 0.125, 0.0); }

// Fraction of a tap's footprint (soft px) that lies inside the window. Box-filtering the window
// edge like this keeps the discrete taps from producing stair-step bands.
float insideSoft(vec2 tp, float soft) {
    vec2 d = min(tp - uBox.xy, uBox.xy + uBox.zw - tp);
    return clamp(min(d.x, d.y) / soft + 0.5, 0.0, 1.0);
}

float heatAt(vec2 tp) { return uProgress - igniteTime(clamp(pxToUv(tp), 0.0, 1.0)); }

void main() {
    float col = float(gl_VertexID >> 1);
    float row = float(gl_InstanceID + (gl_VertexID & 1));
    vec2 px = uRect.xy + vec2(col, row) / uGrid * uRect.zw;
    vPx = px;
    gl_Position = vec4(pxToClip(px), 0.0, 1.0);

    float L = flameLen();
    float t = uTime;
    vec2 so = seedOffset(1.0);

    // Streamline: flames lean and snake. U is a displacement potential; the lateral offset between
    // this point and a tap s px below is U(tap) - U(here), so neighboring columns move coherently.
    float lam = 1.25 * L, A = 0.42 * L;
    float lean = 0.34 * (nzv(vec2(t * 0.16, uSeed * 3.7) + so).y - 0.5);
    float U0 = A * nzv(vec2(px.x, px.y + 0.9 * L * t) / lam + so).x;

    const int NT = 26;
    float smax = 3.2 * L;
    float E = 0.0, Eh = 0.0, G = 0.0, S = 0.0, M = 0.0, W = 0.0, local = 0.0;
    float Lh = 0.16 * L, Lg = 1.4 * L;
    for (int k = 0; k < NT; k++) {
        float u = (float(k) + 0.5) / float(NT);
        float s = smax * u * sqrt(u);                     // taps denser near the point (hot base)
        float ds = smax * 1.5 * sqrt(u) / float(NT);
        vec2 tp = px + vec2(0.0, s);
        float U = A * nzv(vec2(tp.x, tp.y + 0.9 * L * t) / lam + so).x;
        tp.x += U - U0 + lean * s;
        float m = insideSoft(tp, max(ds, 6.0 * uScale));
        if (m > 0.0) {
            float h = heatAt(tp);
            float f = m * fireFuel(h);
            float w = f * exp(-s / L) * ds / L;
            E += w * 5.0;
            M += w * s;
            W += w;
            Eh += m * hotFuel(h) * exp(-s / Lh) * ds / Lh;
            G += m * glowFuel(h) * exp(-s / Lg) * ds / Lg;
            float ks = smoothstep(0.2 * L, 1.2 * L, s) * exp(-s / (2.2 * L));
            S += m * smokeFuel(h) * ks * ds / L;
            if (k == 0) local = f;
        }
    }
    // Light also spills sideways and downward: two rings of taps around the point.
    float Gr = 0.0;
    for (int k = 0; k < 8; k++) {
        float a = float(k) * 0.785398 + 0.39;
        vec2 tp = px + vec2(cos(a), sin(a)) * ((k & 1) == 0 ? 0.35 : 0.8) * L;
        float m = insideSoft(tp, 0.4 * L);
        if (m > 0.0) Gr += m * glowFuel(heatAt(tp));
    }
    vFire = vec4(E, Eh, G + Gr * 0.08, S);
    vInfo = vec4(W > 1e-5 ? M / W / L : 2.0, local, U0, 0.0);
}

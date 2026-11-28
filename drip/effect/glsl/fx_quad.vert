// fx_quad.vert - full-rect pass for the drop-ins. Draws uRect (fb px). Effects that need per-draw constants
// computed once (e.g. the stardust front's normalizer) get them here, flat.
layout(location = 0) in vec2 aCorner;  // (0,0) (1,0) (0,1) (1,1)
uniform vec4 uRect;
uniform int uFx;  // which effect's constants: 0 none, 1 stardust
out vec2 vPx;
out vec2 vUv;
flat out vec4 vConst;
flat out vec4 vBeads[7];  // liquid: xy center (fb px), z radius now, w start progress; stardust: sites
flat out vec4 vWaves[4];  // liquid: ring-wave envelope + front radius per bead (2 beads per vec4: env, front, env, front)

#include "fx_common.glsl"
#include "stardust_common.glsl"
#include "liquid_common.glsl"

void main() {
    vec2 px = uRect.xy + aCorner * uRect.zw;
    vPx = px;
    vUv = pxToUv(px);
    vConst = vec4(0.0);
    for (int k = 0; k < 7; k++) vBeads[k] = vec4(0.0);
    for (int k = 0; k < 4; k++) vWaves[k] = vec4(0.0);
    if (uFx == 1) {  // stardust: front normalizer + nucleation sites (unit space) and weights
        vConst.x = sdFrontMax();
        for (int k = 0; k < 4; k++) vBeads[k] = vec4(sdSite(k), sdSiteWeight(k), 0.0);
        // stardust_surface.frag's early-outs, as front distances (the reveal mapping inverted once per frame):
        // z: below it a pixel has settled (open: window as is; scatter: gone), w: above it, not reached yet
        float pr = uProgress, rS, rA;
        if (uReverse == 1) {
            rS = SD_T0 + (pr - 0.37) * (SD_T1 - SD_T0) / 0.55;  // scatter: rt' = 0.03 + (rt - T0) / (T1 - T0) * 0.55
            rA = SD_T0 + (pr + 0.03) * (SD_T1 - SD_T0) / 0.55;
        } else {
            rS = pr - (pr > 0.62 ? 0.12 : 0.08);  // during the border run only the border light remains (see there)
            rA = pr + 0.3;
        }
        vConst.z = sdDistAt(rS, vConst.x);
        vConst.w = sdDistAt(rA, vConst.x);
    }
    if (uFx == 3) {
        float m = min(uBox.z, uBox.w);
        for (int k = 0; k < LQ_BEADS; k++) {
            vec3 b = lqBead(k);
            vBeads[k] = vec4(b.xy, lqBeadRadius(k, uProgress), b.z);
            // the wave train of bead k this frame: the same for every pixel (liquid_surface.frag)
            float age = max(uProgress - b.z, 0.0);
            vec2 w = vec2(exp(-age / 0.18) * smoothstep(0.0, 0.03, age), age * 1.1 * m);
            if ((k & 1) == 0) vWaves[k >> 1].xy = w; else vWaves[k >> 1].zw = w;
        }
    }
    gl_Position = vec4(pxToClip(px), 0.0, 1.0);
}

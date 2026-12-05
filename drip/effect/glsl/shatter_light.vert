// shatter_light.vert - Shatter's Prism light: one rect for the strike (shaft, impact
// star and spectral fan) while it plays, then one small sprite per exit glint.
#include "fx_common.glsl"
layout(location = 0) in vec2 aCorner;
uniform vec4 uRects[9];
uniform int uFirstGlint; // 1 while the strike rect occupies instance 0
out vec2 vPx;
flat out int vKind;      // 0 strike, k > 0 glint k - 1

void main() {
    vec4 r = uRects[gl_InstanceID];
    vec2 px = r.xy + aCorner * r.zw;
    vPx = px;
    vKind = gl_InstanceID - uFirstGlint + 1;
    gl_Position = vec4(pxToClip(px), 0.0, 1.0);
}

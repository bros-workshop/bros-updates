layout(location = 0) in vec2 aCorner;
uniform vec4 uRect;
#include "knit_layout.glsl"
#include "unravel_accent.glsl"
#include "knit_dye.glsl"
out vec2 vPx;
flat out vec3 vAccent;
flat out vec3 vYarn[10];
void main() {
    float lightness;
    vAccent = pageAccent(lightness);
    // What it is wound from: ten colors, from the top of the page to the bottom.
    for (int k = 0; k < 10; ++k) {
        float third = float((k * 7) % 3) / 3.;
        vYarn[k] = bandDye(float(k), 10., vec2(third + .02, third + .31), vAccent);
    }
    vPx = uRect.xy + aCorner * uRect.zw;
    gl_Position = vec4(pxToClip(vPx), 0., 1.);
}

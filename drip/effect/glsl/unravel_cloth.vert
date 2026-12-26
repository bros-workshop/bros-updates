#include "unravel_layout.glsl"
#include "unravel_accent.glsl"
layout(location = 0) in vec2 aCorner;
uniform vec4 uRect;
out vec2 vPx;
flat out vec3 vAccent;
void main() {
    vPx = uRect.xy + aCorner * uRect.zw;
    float lightness;
    vAccent = pageAccent(lightness);
    gl_Position = vec4(pxToClip(vPx), 0., 1.);
}

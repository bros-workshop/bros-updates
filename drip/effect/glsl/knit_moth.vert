// What made the hole: once in a while a small moth comes out of it.
layout(location = 0) in vec2 aCorner;
uniform vec4 uMoth; // center (fb px), size (px), heading (radians)
#include "fx_common.glsl"
out vec2 vAt;
void main() {
    vAt = (aCorner * 2. - 1.) * 1.35;
    float c = cos(uMoth.w), s = sin(uMoth.w);
    vec2 px = uMoth.xy + mat2(c, s, -s, c) * vAt * uMoth.z;
    gl_Position = vec4(pxToClip(px), 0., 1.);
}

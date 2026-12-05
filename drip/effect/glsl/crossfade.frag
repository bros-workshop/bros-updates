#include "fx_common.glsl"
in vec2 vUv;
uniform float uWeight;
uniform int uOutside;
out vec4 fragColor;
void main() {
    if (uOutside == 1 && all(greaterThanEqual(vUv,vec2(0))) && all(lessThanEqual(vUv,vec2(1)))) discard;
    vec4 c = uReverse == 1 ? windowColor(vUv) : canvasColor(vUv);
    fragColor = uMatte == 1 ? vec4(vec3(c.r), 1.) * uWeight : c * uWeight;
}

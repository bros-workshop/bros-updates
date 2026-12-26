#include "knit_layout.glsl"
in vec2 vAt;
flat in vec4 vTint;
flat in vec3 vCurl;
out vec4 fragColor;
void main() {
    // One short curled fiber in a breath of fluff.
    float bend = mix(vCurl.x * (vAt.x * vAt.x - .5) * .55, .42 * sin(3.4 * vAt.x + 6. * vCurl.y), step(.45, vCurl.y));
    float d = abs(vAt.y - bend) + .12 * abs(vAt.x);
    float fiber = (1. - smoothstep(.05, .05 + 1.7 * vCurl.z, d)) * (1. - smoothstep(.75, 1.1, abs(vAt.x)));
    float fluff = mix(.18, .42, vCurl.y) * exp(-3.2 * dot(vAt, vAt)) * (.6 + .4 * sin(9. * vAt.x + 20. * vCurl.y) * sin(8. * vAt.y));
    float a = max(.62 * fiber, fluff) * vTint.a;
    fragColor = vec4(vTint.rgb * a, a);
}

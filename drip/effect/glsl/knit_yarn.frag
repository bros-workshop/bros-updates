#include "knit_layout.glsl"
#include "knit_wool.glsl"
uniform int uShade;
in vec2 vAcross;
in vec4 vDye;
flat in vec3 vAccent;
in float vSoft;
in vec3 vAxis;
in float vFade;
out vec4 fragColor;
void main() {
    if (uShade == 1) { // light from the upper left: a soft shadow on whatever is behind
        float d = abs(vAcross.x);
        float soft = (1. - d * d);
        fragColor = vec4(0., 0., 0., mix(.40, .20, vAcross.y) * soft * soft * vDye.a * vFade * uAlpha);
        return;
    }
    vec4 yarn = wool(vDye.rgb, vAccent, vAcross.x, vAcross.y, normalize(vAxis.xy), vSoft, .10 + .22 * vAxis.z);
    // The thread shades what lies right under it.
    float around = sat((1.75 - abs(vAcross.x)) / .85);
    float shade = .34 * around * around * (1. - yarn.a);
    fragColor = vec4(yarn.rgb, yarn.a + shade) * vDye.a * vFade * uAlpha;
}

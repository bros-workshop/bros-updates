#include "unravel_layout.glsl"
in vec2 vAcross;
in vec4 vDye;
flat in vec3 vAccent;
flat in float vSoft;
in vec3 vAxis;
in float vFade;
out vec4 fragColor;
void main() {
    float d = abs(vAcross.x);
    float core = 1. - smoothstep(1. - .5 * vSoft, 1. + .5 * vSoft, d);
    float around = sat((1.9 - d) / .9);
    float shade = .30 * around * around * (1. - core);
    // Loose fibers stand off the thread, so its outline is wool and not wire.
    float side = vAcross.x > 0. ? 1. : -1.;
    float hairs = .5 + .5 * sin(vAcross.y * 5.1 + side * 1.9 + 3.4 * d) * sin(vAcross.y * 2.3 - side * 2.6 * d + 1.7);
    float down = sat(1. - (d - 1.) / .62) * (1. - core) * hairs * .62;
    float solid = vDye.a * uAlpha * vFade;
    vec3 yarn = fiber(vDye.rgb, vAccent, clamp(vAcross.x, -1., 1.), normalize(vAxis.xy), vAcross.y, 0.);
    // Loose, it stands in open light instead of among its neighbors.
    yarn *= mix(1.22, 1.02, dot(vDye.rgb, vec3(.333))) + .18 * vAxis.z;
    yarn = min(yarn, 1.);
    float cover = core + down * (1. - core);
    fragColor = vec4(yarn * cover, cover + shade * (1. - cover)) * solid;
}

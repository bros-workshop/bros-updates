// Lint: a little fluff comes off each stretch as it is freed, hangs in the light for a moment and is gone.
#include "knit_layout.glsl"
#include "unravel_accent.glsl"
uniform int  uCount;
uniform vec3 uBurst; // where fluff is shaken off at once (fb px) and when; when < 0: nowhere
uniform vec2 uAcross; // from there to the end of that place
out vec2 vAt;
flat out vec4 vTint;
flat out vec3 vCurl;
void main() {
    vec2 corner = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)) * 2. - 1.;
    vec3 r = hash31(float(gl_InstanceID) * 1.37 + uSeed * 61.), g = hash31(float(gl_InstanceID) * 2.91 + 9. + uSeed * 37.);
    float size = sizeOf(), s = uKnit.y * pow(r.x, .8), born = freedAt(s), last = .20 + .13 * g.z;
    vec2 home = flatAt(vec2(r.y, s / uKnit.y));
    bool pop = uBurst.z >= 0. && gl_InstanceID % 2 == 0;
    if (pop) { born = uBurst.z; home = uBurst.xy + (2. * r.x - 1.) * uAcross + (r.y - .5) * .02 * size; last = .16 + .14 * g.z; }
    float t = uProgress - born, a = t / last;
    vec2 px = home;
    vec2 kick = (g.xy - .5) * vec2(1., .7);
    if (pop) kick = normalize(kick) * (.4 + .9 * r.z) + 3.6 * (flatAt(vec2(.5)) - home) / (length(uAlong) + length(uDown)); // into the window's own space
    px += size * .15 * kick * (1. - exp(-9. * t));
    px += size * vec2(.020 * sin(9. * t + 20. * r.z), -.05 * t + .55 * t * t);
    float wide = mix(2.6, 6.5, g.z * g.z) * uScale;
    float spin = TAU * r.z + (g.x - .5) * 14. * t;
    vec2 q = mat2(cos(spin), sin(spin), -sin(spin), cos(spin)) * corner;
    vec2 uv = clamp(pxToUv(home), vec2(.01), vec2(.99));
    vec3 tint = straightPage(uv);
    vTint = vec4(mix(tint, vec3(1.), .25), (t > 0. && a < 1. ? 1. : 0.) * smoothstep(0., .12, a) * (1. - smoothstep(.45, 1., a)) * .62 * uAlpha);
    vAt = corner * 1.25;
    vCurl = vec3(g.y * 2.4 + .6, r.z, 1.25 / wide);
    gl_Position = vTint.a > 0. ? vec4(pxToClip(px + q * wide), 0., 1.) : vec4(2., 2., 0., 1.);
}

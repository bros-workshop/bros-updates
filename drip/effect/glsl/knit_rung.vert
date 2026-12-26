// A run in the knit: the threads that still hold across it, one instance per row, each drawn by both halves up to
// the middle. They stretch, part one after another and curl back.
#include "knit_layout.glsl"
#include "unravel_accent.glsl"
uniform int uSegments;
uniform int uShade;
out vec2 vAcross;
out vec4 vDye;
flat out vec3 vAccent;
out float vSoft;
out vec3 vAxis;
out float vFade;
vec2 rungAt(float u, float q, vec3 r, float snap) {
    vec2 edge = clothAt(vec2(q, .3 / uKnit.y)).xy;
    vec2 middle = flatAt(vec2(q, 0.)) + vec2(0., 1.) * sizeOf() * .012 * (r.x - .5);
    vec2 px = mix(edge, middle, u * (1. - .86 * snap));
    float gap = length(middle - edge);
    px.y += (r.z - .35) * .16 * gap * (1. - u * u) * u * 2.;            // not quite straight
    px += vec2(-.3, 1.) * snap * u * u * gap * .8 * sin(4.4 * u + 9. * r.y); // curls back
    return px;
}
void main() {
    float q = (float(gl_InstanceID) + .5) / uKnit.x;
    float rung = uAlong.y < 0. ? uKnit.x - 1. - float(gl_InstanceID) : float(gl_InstanceID); // the same one from both sides
    vec3 r = hash31(rung * 3.7 + uSeed * 71.);
    float u = float(gl_VertexID / 2) / float(uSegments), side_ = float(gl_VertexID % 2) * 2. - 1.;
    float gap = tearAt(q);
    float limit = sizeOf() * (.020 + .042 * r.x);
    float snap = smoothstep(limit, limit * 1.7, gap);
    vec2 px = rungAt(u, q, r, snap), on = rungAt(u + .05, q, r, snap);
    vec2 axis = normalize(on - px + vec2(.0001, 0.));
    float radius = max(min(length(uDown) / uKnit.y, length(uAlong) / uKnit.x) * mix(.20, .14, sat(gap / limit)), .9 * uScale);
    vec2 side = vec2(-axis.y, axis.x);
    vSoft = 1. / radius;
    vAxis = vec3(axis, 0.);
    vFade = smoothstep(.10, .35, gap / limit) * (1. - smoothstep(.55, 1., snap) * smoothstep(-.02, .05, uProgress - uTempo.x));
    if (uShade == 1) {
        vAcross = vec2(side_, .3);
        vDye = vec4(0., 0., 0., 1.);
        vAccent = vec3(0.);
        gl_Position = vec4(pxToClip(px + vec2(.55, 1.) * sizeOf() * .012 + side * side_ * radius * 2.4), 0., 1.);
        return;
    }
    vec2 uv = clamp(pxToUv(flatAt(vec2(q, .6 / uKnit.y))), vec2(.002), vec2(.998));
    float lightness;
    vAccent = pageAccent(lightness);
    vDye = vec4(straightPage(uv), 1.);
    vAcross = vec2(side_ * 1.75, u * gap / radius * 1.1 + r.y * 6.);
    gl_Position = vec4(pxToClip(px + side * side_ * radius * 1.75), 0., 1.);
}

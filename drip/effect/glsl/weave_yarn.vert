// Two ribbons of wool. The bight rolls toward the live stitch as the loose
// end winds in. Its two crossings draw in thread order, giving real overlap.
#include "weave.glsl"
uniform int uSegments;
out vec2 vAcross;
out vec4 vDye;
flat out vec3 vAccent;
flat out float vSoft;
out vec3 vAxis;
out float vFade;

vec2 curve(vec2 a, vec2 b, vec2 c, vec2 d, float t) {
    float r = 1. - t;
    return r*r*r*a + 3.*r*t*(r*b + t*c) + t*t*t*d;
}

vec2 yarn(float s, float side) {
    float x = shuttle(side);
    vec2 hook = uvToPx(vec2(x, hem(x)));
    float roll = TAU * (uProgress * 1.35 + .29 * side + uSeed);
    float reach = (side > 0. ? x : 1. - x) * uBox.z / span() + .09;
    // Let the tail take up changes in length. Stretching the loop itself
    // across a wide window would pull it through a cusp as the ends cross.
    float scale = min(1., reach * 4.1);
    vec2 top = vec2(.218, .118), cross = vec2(.102, .091);
    vec2 curl;
    if (s < .25)
        curl = curve(vec2(0.), vec2(.044, .041), vec2(.208, .048), top, 4. * s);
    else if (s < .57)
        curl = curve(top, vec2(.232, .222), vec2(.018, .182), cross, (s - .25) / .32);
    else
        curl = curve(cross, vec2(.157, .031), vec2(.64 * reach / scale, .156 + .047 * sin(roll)),
                     vec2(reach / scale, .102 + .043 * cos(roll)), (s - .57) / .43);
    curl.x *= scale;
    curl.y *= 1. + .16 * cos(roll);
    curl.x += .18 * curl.y * sin(roll);
    return hook - vec2(side, 1.) * curl * span();
}

void main() {
    float side = gl_InstanceID == 0 ? 1. : -1.;
    float s = float(gl_VertexID / 2) / float(uSegments);
    float edge = float(gl_VertexID % 2) * 2. - 1.;
    float wind = smoothstep(.62, .90, uProgress);
    s *= 1. - .99 * wind;
    vec2 at = yarn(s, side);
    vec2 axis = normalize(yarn(s + .002, side) - yarn(s - .002, side));
    float radius = max(1., .225 * min(stitchSize().x, 1.22 * stitchSize().y));
    vec2 px = at + vec2(-axis.y, axis.x) * edge * 1.9 * radius;
    gl_Position = vec4(pxToClip(px), 0., 1.);
    vSoft = 1. / radius;
    vAcross = vec2(1.9 * edge, s * (.65 * uBox.z + .46 * span()) / radius + 34. * uProgress);
    vAxis = vec3(axis, sin(s * TAU));
    vAccent = dye(shuttle(side));
    vec3 color = mix(vAccent, dye(.5 - side * .45), smoothstep(0., .45, s));
    vDye = vec4(mix(color, vec3(1.), .6 * exp(-40. * s)), 1.);
    vFade = tension() * smoothstep(0., .10, uProgress) * (1. - smoothstep(.72, 1., s / (1. - .99 * wind)));
}

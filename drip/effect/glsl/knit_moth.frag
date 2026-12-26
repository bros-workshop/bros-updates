#include "fx_common.glsl"
uniform vec4  uMoth;
uniform float uBeat;  // where its wings are, 1 spread flat .. 0 folded up over its back
uniform float uShown;
uniform int   uShade;
in vec2 vAt;
out vec4 fragColor;
// A wing as a bent drop from the shoulder. p: from the shoulder, x outward, y toward the tail. Returns distance from
// its edge (1 in the middle .. 0 outside) and how far out along it (0..1).
vec2 wing(vec2 p, float angle, float len, float wide) {
    float c = cos(angle), s = sin(angle);
    p = mat2(c, -s, s, c) * p;
    float l = p.x / len;
    float w = wide * pow(max(l, 0.), .55) * sqrt(max(1. - l * l * l * l, 0.));
    return vec2(l > 0. && l < 1. ? 1. - abs(p.y + .05 * l * l) / max(w, .001) : -1., l);
}
void main() {
    vec2 p = vAt;
    float px = 1. / uMoth.z, side = abs(p.x);
    vec2 q = vec2(side / mix(.16, 1., uBeat), p.y);
    vec2 fore = wing(q - vec2(.02, -.16), .42, 1.02, .36), hind = wing(q - vec2(.02, .02), -.72, .74, .34);
    float body = 1. - length(vec2(p.x / .085, (p.y - .10) / .42)), head = 1. - length((p - vec2(0., -.36)) / .085);
    float feeler = 1.;
    if (p.y < -.38 && p.y > -.78) feeler = abs(side - (.03 + 1.1 * (p.y + .38) * (p.y + .38) - .22 * (p.y + .38)));
    float soft = 2.6 * px;
    float a = max(max(smoothstep(0., soft * 3., fore.x), smoothstep(0., soft * 3., hind.x)), max(smoothstep(0., soft * 9., body), smoothstep(0., soft * 9., head)));
    a = max(a, (1. - smoothstep(.012, .012 + 1.6 * px, feeler)) * .8);
    if (uShade == 1) { fragColor = vec4(0., 0., 0., .34 * a * uShown * uAlpha); return; }
    if (a <= 0.) discard;
    // Dusty cream and brown, darker toward the root, two pale bands and an eye on each wing.
    bool front = fore.x > 0.;
    vec2 w = front ? fore : hind;
    float dust = vnoise(p * 26. + 3.) * .5 + vnoise(p * 61.) * .5;
    vec3 c = mix(vec3(.50, .40, .31), vec3(.90, .83, .71), smoothstep(.05, .75, w.y + .18 * (dust - .5)));
    c = mix(c, vec3(.42, .32, .25), .75 * (1. - smoothstep(.02, .055, abs(w.y - .62 - .05 * sin(w.x * 9.)))));
    c = mix(c, vec3(.42, .32, .25), .55 * (1. - smoothstep(.02, .05, abs(w.y - .34 - .04 * sin(w.x * 7.)))));
    if (front) c = mix(c, vec3(.25, .18, .15), smoothstep(.10, .05, length(vec2((w.y - .48) * 1.1, (1. - w.x) * .16))));
    c *= .80 + .30 * dust;
    c *= mix(1., .72, smoothstep(.0, .25, .25 - w.x)); // fringe
    c *= mix(1.12, .74, 1. - uBeat) * (p.x < 0. ? 1.06 : .92);
    if (hind.x > 0. && front && fore.x < .12) c *= .86;
    if (body > 0. || head > 0.) c = mix(vec3(.60, .50, .40), vec3(.86, .79, .68), dust) * (.72 + .5 * sat(-.7 * p.x / .085 + .5)) * (.86 + .14 * sin(p.y * 46.));
    fragColor = vec4(min(c, 1.), 1.) * a * uShown * uAlpha;
}

// The yarn wound into a ball: layers of strands around different axes, each strand dyed by a place on the page.
#include "knit_layout.glsl"
#include "knit_wool.glsl"
uniform vec4 uBall;  // center (fb px), radius, how many strands are wound (0..1)
uniform vec4 uRoll;  // turn of the ball (axis angle: angle, tilt), squash, thread width in radii
uniform vec3 uFloor; // y of what it bounces on, how near it is (0..1), shadow strength
in vec2 vPx;
flat in vec3 vAccent;
flat in vec3 vYarn[10];
out vec4 fragColor;
mat3 turn3(float a, float b) {
    float c = cos(a), s = sin(a), d = cos(b), e = sin(b);
    return mat3(c, s, 0., -s, c, 0., 0., 0., 1.) * mat3(1., 0., 0., 0., d, e, 0., -e, d);
}
void main() {
    vec2 d = (vPx - uBall.xy) / uBall.z;
    d.y /= uRoll.z; d.x *= sqrt(uRoll.z);
    float r = length(d), px = 1. / uBall.z;
    // A soft shadow behind it, and one that draws together under it as it lands.
    vec2 thrown = (vPx - uBall.xy - vec2(.30, .46) * uBall.z) / uBall.z;
    float shade = .34 * uFloor.z * (1. - smoothstep(.55, 1.45, length(thrown)));
    vec2 ground = (vPx - vec2(uBall.x, uFloor.x)) / (uBall.z * vec2(mix(1.7, .95, uFloor.y), mix(.30, .13, uFloor.y)));
    shade = max(shade, .55 * uFloor.y * exp(-2.2 * dot(ground, ground)));
    // The outline is wool too.
    float rag = .018 * sin(atan(d.y, d.x) * 41. + uRoll.x * 7.) * sin(atan(d.y, d.x) * 17. - 2.);
    float cover = sat((1. + rag - r) / (1.6 * px) + .5);
    float fuzz = (1. - cover) * sat((1.075 - r) / .075) * .38 * (.5 + .5 * sin(atan(d.y, d.x) * 97. + 40. * r));
    vec4 c = vec4(0., 0., 0., shade);
    if (cover + fuzz > .002) {
        float rr = min(r, .999);
        vec3 n = vec3(d / max(r, .001) * rr, sqrt(1. - rr * rr));
        vec3 m = turn3(uRoll.x, uRoll.y) * n;
        float across = 1., row = 0., lay = 0., dig = 0.;
        vec3 axis = vec3(0., 0., 1.);
        // From the outermost layer in: a layer is a band of strands around its own axis.
        for (int i = 0; i < 6; ++i) {
            vec3 h = hash31(float(i) * 5.3 + uSeed * 17.) * 2. - 1.;
            vec3 pole = normalize(h + vec3(.001, float(i % 3) - 1., .7 * float(i % 2)));
            float lat = dot(m, pole);
            float wide = i == 5 ? 2. : .34 + .12 * h.x;
            if (abs(lat) > wide) { dig = max(dig, 1. - sat((abs(lat) - wide) / .10)); continue; }
            float strands = 1. / uRoll.w;
            float k = asin(clamp(lat, -1., 1.)) * strands * .5;
            row = floor(k) + float(i) * 37.;
            across = fract(k) * 2. - 1.;
            axis = normalize(cross(pole, m));
            vec3 side = normalize(pole - m * dot(pole, m));
            lay = atan(dot(m, normalize(cross(pole, vec3(.3, .9, .2)))), dot(m, normalize(cross(pole, cross(pole, vec3(.3, .9, .2))))));
            break;
        }
        // Back to the screen, to light the strand there.
        mat3 back = transpose(turn3(uRoll.x, uRoll.y));
        vec3 seen = back * axis;
        vec3 pick = hash31(row * 2.17 + uSeed * 23.);
        vec3 page = mix(vYarn[int(pick.x * 9.99)], vYarn[int(pick.y * 9.99)], smoothstep(-.4, .4, sin(lay + TAU * pick.z)));
        vec4 w = wool(page, vAccent, across * .92, lay / uRoll.w * 1.4, normalize(seen.xy + vec2(.0001)), px / uRoll.w, .12);
        vec3 yarn = min(w.rgb, 1.) + (1. - min(w.a, 1.)) * page * (page * .3 + .1);
        yarn *= mix(.50, 1., sat((1. - abs(across)) * 2.6)) * (1. - .45 * dig);
        float ball = dot(n, LAMP);
        yarn *= .34 + .86 * smoothstep(-.45, .85, ball);
        yarn += .05 * vAccent * pow(1. - n.z, 2.);
        float a = cover + fuzz;
        c = vec4(min(yarn, 1.) * a, a + shade * (1. - a));
    }
    fragColor = c * uAlpha;
}

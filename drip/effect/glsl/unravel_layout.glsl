// Unravel: the page is one long thread, knitted back and forth from the pulled corner down.
// A place on it is a single number s: whole part = row from the top, fraction = how far along that row the
// thread has run. Even rows run away from the corner, odd rows run back, so s is continuous over the page.
#include "fx_common.glsl"

uniform vec2  uKnit;   // stitches across, rows down
uniform vec2  uExit;   // where the thread leaves the picture (fb px)
uniform float uSide;   // +1: pulled from the top right corner, -1: from the top left
uniform float uFront;  // s up to which the thread is loose

const float PULL = .115, SLIP = .755;  // progress of the first stitch and of the last
const float PACE = 1.72;               // each row goes faster than the one above it

vec2 stitchSize() { return uBox.zw / uKnit; }
float freedAt(float s) { return PULL + (SLIP - PULL) * pow(max(s, 0.) / uKnit.y, 1. / PACE); }
// Pulled side = 0, far side = 1.
float acrossToX(float a) { return uSide > 0. ? uBox.x + uBox.z * (1. - a) : uBox.x + uBox.z * a; }

// The tug: the corner is drawn toward the thread and settles. What is left of the cloth gets light, and the
// thread begins to lift it.
vec2 tug(vec2 px) {
    vec2 corner = vec2(acrossToX(0.), uBox.y);
    float size = min(uBox.z, uBox.w);
    float reach = length((px - corner) * vec2(.8, 1.)) / size;
    float t = uProgress - .035;
    float pull = smoothstep(0., .085, t) * exp(-max(t - .085, 0.) * 9.) * cos(max(t - .085, 0.) * 21.);
    float light = smoothstep(.42, SLIP, uProgress);
    float across = uSide > 0. ? (uBox.x + uBox.z - px.x) / uBox.z : (px.x - uBox.x) / uBox.z;
    return normalize(uExit - corner) * size * .034 * pull * exp(-reach * reach * 5.)
         + size * light * light * vec2(uSide * .022, -.062 * (1. - .75 * across));
}

const vec3 LAMP = vec3(-.46, -.64, .615);

// One lit strand of wool. v: across the thread (-1..1), axis: its direction on screen, twist: distance along it
// in thread widths, page: straight page color, accent: the page's strongest color, bend: tilt along the thread.
vec3 fiber(vec3 page, vec3 accent, float v, vec2 axis, float twist, float bend) {
    float round_ = sqrt(max(1. - v * v, 0.));
    vec2 side = vec2(-axis.y, axis.x);
    vec3 n = normalize(vec3(side * v + axis * bend, round_ + .25));
    float diffuse = .5 + .5 * dot(n, LAMP);
    // Two plies wound around each other: a soft diagonal groove, and hairs finer than that.
    float wind = twist * .40 + v * .36;
    float ply = .5 + .5 * cos(TAU * wind);
    float hair = .5 + .5 * sin(TAU * (wind * 3.1 + v * 1.7) + 2.3 * sin(twist * 1.3));
    float light = dot(page, vec3(.213, .715, .072));
    float shade = sat(.04 + .74 * diffuse * diffuse + .22 * ply + .08 * hair);
    // Wool scatters light inside: hollows go deeper in color instead of gray.
    vec3 deep = page * page * mix(.62, .60, light) + page * mix(.10, .07, light) + accent * mix(.075, .02, light);
    vec3 body = mix(deep, page * 1.02 + .012, shade);
    // Light runs along a fiber (Kajiya-Kay), so the sheen follows the thread wherever it turns.
    const vec3 HALF = normalize(LAMP + vec3(0., 0., 1.));
    float along = dot(axis, HALF.xy);
    float sheen = pow(max(1. - along * along, 0.), 7.) * round_ * (.45 + .55 * ply);
    float glint = pow(max(dot(n, HALF), 0.), 18.) * (.55 + .45 * hair);
    float fuzz = abs(v) * v * v; // loose fibers catch light at the edge
    vec3 silk = mix(mix(accent, vec3(1.), .35), vec3(1.), light);
    return body + silk * mix(.24 * sheen + .34 * glint + .12 * fuzz, .05 * sheen + .13 * glint + .05 * fuzz, light);
}

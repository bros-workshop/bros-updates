// Unravel, Freestyle: the page is knitted, and every close undoes it another way.
// The cloth is one or two panels. A panel has its own corner where the pull starts, rows that come free one after
// another from there, and one thread. A place on that thread is a single number s: whole part = row, counted
// from the first one freed, fraction = how far along that row. The thread turns around at each end of a row.
#include "fx_common.glsl"

uniform vec2  uOrigin;  // corner of the panel where the thread is pulled (fb px)
uniform vec2  uAlong;   // along the rows, from the pulled side to the far side (px)
uniform vec2  uDown;    // across the rows, from the first one freed to the last (px)
uniform vec2  uKnit;    // stitches along a row, rows
uniform vec2  uExit;    // where the thread is pulled to
uniform vec2  uCatch;   // where the page first caught
uniform vec4  uTempo;   // progress at the first stitch and at the last, how it speeds up, time a stretch is in the air
uniform vec4  uMood;    // this close's own slack, sag, curl and sway, each around 1
uniform float uFront;   // s up to which the thread is loose
uniform vec4  uTear;    // a snag's run: its middle and its reach along the first row (0..1), its half width (px), 1 if there is one
uniform vec4  uHold;    // the last rows end on a line drawn by uPath: how many rows, when it forms, when it runs off, how it hums
uniform vec4  uPath[48];// 96 points of that line, from the last stitch to the way out (fb px)
uniform float uSeam;    // 1: the last row is still knitted to the other panel

const vec3 LAMP = vec3(-.46, -.64, .615);

float sizeOf() { return min(uBox.z, uBox.w); }
float freedAt(float s) { return uTempo.x + (uTempo.y - uTempo.x) * pow(max(s, 0.) / uKnit.y, 1. / uTempo.z); }
vec2 flatAt(vec2 q) { return uOrigin + q.x * uAlong + q.y * uDown; }
// Near a seam both panels move as one, so they stay one cloth: 0 away from it, 1 on it.
float tearAt(float x) { // how far a run has parted the panels at x along its first row (px from the middle)
    float y = (x - uTear.x) / max(uTear.y, .001);
    return sqrt(max(1. - y * y, 0.)) * uTear.z;
}
float seamAt(vec2 q) {
    float held = uTear.z > 0. ? uSeam * (1. - smoothstep(0., .07, tearAt(q.x) / sizeOf())) : uSeam;
    return held * smoothstep(0., 1., 1. - (uTear.w > 0. ? q.y : 1. - q.y) * length(uDown) / (.30 * sizeOf()));
}
float seamFold(vec2 px) {
    vec2 at = px / sizeOf();
    return .016 * smoothstep(.02, .20, uProgress) * sin(TAU * (at.x * 1.7 + at.y * 1.1 + uSeed * 3. + .9 * uProgress));
}

// How high the cloth stands at q (0..1 along, 0..1 across the rows), in px toward the viewer.
float foldAt(vec2 q) {
    float size = sizeOf();
    float deep = max(q.y - uFront / uKnit.y, 0.) * length(uDown) / size;
    float x = q.x * length(uAlong) / size, hand = .12 * length(uAlong) / size;
    float t = max(uProgress - .03, 0.);
    float hold = smoothstep(.02, .14, uProgress), hang = smoothstep(.08, .46, uProgress);
    // The catch: the cloth is pinched up there, and the tug runs out through all of it.
    float r = length(flatAt(q) - uCatch) / size;
    float ring = (r - 5.2 * t) / .17;
    float z = .055 * exp(-r * r * 20.) * smoothstep(0., .045, t) * exp(-7. * t)
            + .024 * exp(-ring * ring) * exp(-4.5 * t) * smoothstep(0., .03, t);
    // Gathers fan out from the hand.
    float fan = (x - hand) / (deep + .17);
    z += .0125 * hold * exp(-deep / .32) * cos(6.4 * fan + 40. * uSeed) * (.65 + .35 * sin(fan * 2.3 + 11. * uSeed));
    // Below that it hangs in soft folds, and each pull is felt a little later further down.
    z += .0130 * hang * smoothstep(.02, .30, deep) * sin(TAU * (x / .31 + .22 * sin(3.1 * deep + 20. * uSeed) + .8 * uProgress * uMood.w));
    z += .0075 * hold * sin(TAU * (deep / .40 - 4.2 * uProgress)) * exp(-deep / .7);
    return mix(z, seamFold(flatAt(q)), seamAt(q)) * size;
}

// Pulled at from both ends, the last of the cloth is drawn together into its middle: by how much.
float gathered() { return uSeam > 0. && uTear.w == 0. ? .78 * smoothstep(.70, 1., uFront / uKnit.y) : 0.; }

// Where the cloth is at q, and its height.
vec3 clothAt(vec2 q) {
    float size = sizeOf();
    vec2 along = normalize(uAlong), down = normalize(uDown), px = flatAt(q);
    float deep = max(q.y - uFront / uKnit.y, 0.) * length(uDown) / size;
    float x = q.x * length(uAlong) / size, hand = .12 * length(uAlong) / size;
    float hold = smoothstep(.02, .14, uProgress);
    float z = foldAt(q);
    // The edge is drawn together toward the hand and reaches for it.
    float edge = hold * exp(-deep / .17);
    float near = (x - hand) / .34;
    px -= along * size * (x - hand) * (.085 * edge + .035 * hold * exp(-deep / .7)) * (1. - .55 * uTear.w);
    px -= down * size * edge * (.016 + .050 * exp(-near * near));
    // The first tug.
    float t = uProgress - .03;
    float tug = smoothstep(0., .07, t) * exp(-9. * max(t - .07, 0.)) * cos(21. * max(t - .07, 0.));
    float r = length(px - uCatch) / size;
    px += (uTear.w > 0. ? down : normalize(uExit - uCatch + vec2(.01))) * size * .036 * tug * exp(-6. * r * r);
    px = mix(px, flatAt(q) + size * .014 * smoothstep(.05, .3, uProgress) * sin(vec2(7., 9.) * uProgress + 30. * uSeed), seamAt(q));
    px += uAlong * (.5 - q.x) * gathered();
    // Seen a little from above.
    px += vec2(-.10, -.26) * z;
    // What is left gets light, swings, and is carried along.
    float gone = uFront / uKnit.y;
    float light = smoothstep(.40, 1., gone);
    light *= light;
    float swing = (1. - uSeam) * .055 * uMood.w * light * sin(9. * uProgress + 30. * uSeed);
    vec2 arm = px - (uOrigin + .15 * uAlong + gone * uDown);
    px += vec2(-arm.y, arm.x) * swing;
    px -= (1. - uSeam) * size * light * (.075 * down + .030 * along) * (1.2 - q.x);
    // A run opens beside the first row and pushes the panel together.
    if (uTear.z > 0.) {
        px += down * tearAt(q.x) * pow(1. - q.y, 1.5);
    }
    return vec3(px, z);
}

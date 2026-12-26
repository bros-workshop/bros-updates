// The loose thread: one instance per freed stitch, each a short ribbon. Neighbors share their end points, so
// together they draw one unbroken thread from the cloth to whatever pulls it.
#include "knit_layout.glsl"
#include "unravel_accent.glsl"
#include "knit_dye.glsl"
uniform int  uFirst;     // first stitch still in the air, counted along the thread
uniform int  uSegments;  // ribbon steps per stitch
uniform int  uShade;     // 1: only the shadow it casts
uniform float uLash;     // which way the loose end cracks, and how hard; 0 when it ends otherwise
uniform int  uWinds;     // 1: the thread ends in a ball at uExit, not out of the picture
out vec2 vAcross;        // -1..1 is about the thread's width; y = turn of its twist
out vec4 vDye;           // the page under this stretch when it was knitted: straight color, opacity
flat out vec3 vAccent;
out float vSoft;
out vec3 vAxis;          // direction on screen, z = how near the viewer
out float vFade;

float flight(float s) {
    float run = max(uProgress - uTempo.y, 0.);
    float a = max(uProgress - freedAt(s), 0.) / uTempo.w;
    // Once the last stitch slips nothing holds the thread, and all that is left of it runs.
    if (uLash != 0.) return a * (1. + .5 * run) + 3. * run * run + 11. * run * run * smoothstep(3.5, 0., uKnit.y - s) * step(.12, run) * (run - .12) / .1;
    return a * (1. + 1.6 * run) + (uWinds == 1 ? 3. : 6.) * run * run;
}
vec2 restAt(float s) {
    float row = floor(s), f = s - row;
    float across = mod(row, 2.) < .5 ? f : 1. - f;
    // The thread turns around at a row's end in a half circle, not a corner, and a wide one once it is in the air.
    float turn = mix(1.6, min(7., .2 * uKnit.x), smoothstep(.02, .30, flight(s))) / uKnit.x, near = min(f, 1. - f), away = sat(near / turn);
    across += (across < .5 ? 1. : -1.) * away * (away * (2. - away) - 1.) * turn;
    float y = row + .5 + (f < .5 ? -.5 : .5) * (1. - sin(.5 * PI * away)) * step(near, turn);
    return vec2(across, y / uKnit.y);
}
vec3 rowLuck(float row) { return hash31(row * 7.31 + uSeed * 53.); }

// The last rows can end on a line of their own: the taut last thread, or something drawn with it.
vec2 pointAt(int i) { return (i & 1) == 0 ? uPath[i >> 1].xy : uPath[i >> 1].zw; }
vec2 pathAt(float w) {
    float at = clamp(w, 0., 1.) * 95.;
    int i = int(clamp(floor(at + .5), 1., 94.));
    float t = at + .5 - float(i);
    vec2 a = pointAt(i - 1), b = pointAt(i), c = pointAt(i + 1);
    return .5 * ((a - 2. * b + c) * t * t + 2. * (b - a) * t + a + b); // round through all of them
}
// The end of the thread is laid down first.
float lined(float s) { return smoothstep(uHold.y - .075, uHold.y, uProgress + (uHold.w > 0. ? .02 : .07) * (s - uKnit.y) / uHold.x); }
vec3 lineAt(float s) {
    float run = max(uProgress - uHold.z, 0.);
    float w = (uKnit.y - s) / uHold.x * (1. - .5 * smoothstep(0., .12, run)) + 6. * run + 45. * run * run;
    return vec3(pathAt(w), w);
}

// How much of its width a row keeps: it is drawn in as the thread is pulled.
float slackOf(float a, float luck) {
    float slack = 1. - .92 * smoothstep(.12, 1.02, a);
    slack *= 1. - uMood.x * (.04 + .34 * luck) * smoothstep(.05, .6, a);
    return slack * (1. - .93 * smoothstep(uTempo.y + .02, uTempo.y + .18, uProgress) * smoothstep(.1, .8, a)); // into one line
}

float thickPx() { return min(length(uAlong) / uKnit.x, 1.15 * length(uDown) / uKnit.y); }

// Middle line of the thread at s.
vec2 threadAt(float s) {
    s = clamp(s, 0., uFront);
    float row = floor(s), f = s - row, across = mod(row, 2.) < .5 ? f : 1. - f;
    float size = sizeOf(), a = flight(s);
    vec2 q = restAt(s), flat_ = flatAt(q), rest = clothAt(q).xy;
    // Rows differ, but the thread must not break where they meet.
    vec3 r = mix(rowLuck(row), rowLuck(row + 1.), smoothstep(.8, 1., f));
    vec2 out_ = -normalize(uDown);

    float w = a * (.08 + a * (.24 + .68 * a)) * (1.18 - .44 * across);
    float together = gathered(), slack = slackOf(a, r.z) * (1. - together);
    vec2 hand = flat_ + (.16 - q.x) * uAlong;
    vec2 from = hand + (rest - flat_) + uAlong * (q.x - .16) * together;
    vec2 way = uExit - from;
    vec2 bow = from + .40 * way + out_ * size * (.05 + .10 * uMood.w * (r.x - .5));
    vec2 line = (1. - w) * (1. - w) * from + 2. * w * (1. - w) * bow + w * w * uExit;
    if (w > 1.) line = uWinds == 1 ? uExit : uExit + (uExit - bow) * 2. * (w - 1.);
    vec2 px = line + (q.x - .16) * uAlong * slack;

    float loose = smoothstep(0., .20, a), free = loose * slack, bulge = sin(PI * across);
    px += normalize(uAlong) * length(uAlong) * .08 * (r.x - .5) * smoothstep(.05, .7, a);
    // Weight: a freed row drops, swings past where it wants to hang, and settles.
    float drop = 1. - exp(-7. * a) * cos(17. * a);
    px.y += size * uMood.y * (.045 + .150 * r.x * r.x) * bulge * drop * slack * (1. - .5 * a);
    // It springs off the cloth first.
    px += out_ * size * (.030 + .075 * r.y) * free * (1. - .5 * a);
    float wave = TAU * (across * (.8 + .9 * r.z) + r.y) - 5.5 * a;
    px += size * vec2(.016, .024) * free * sin(wave + vec2(1.3, 0.));
    // Wool will not fold flat: where a row turns into the next the thread stands open in a round loop.
    float bend = (f < .5 ? f : f - 1.) * uKnit.x / min(5., .2 * uKnit.x), round_ = max(1. - bend * bend, 0.);
    px += -out_ * thickPx() * 2.6 * smoothstep(.06, .35, a) * bend * round_ * round_;
    // Slack curls up on itself, and is pulled out again.
    float curl = uMood.z * size * .030 * r.z * r.z * smoothstep(.06, .32, a) * (1. - smoothstep(.55, 1.05, a));
    float winds = 2. + 3. * r.y, spin = TAU * winds * across + TAU * r.x + 6. * a;
    curl = min(curl, .07 * length(uAlong) * slack / winds); // round, never a kink
    px += curl * vec2(cos(spin), sin(spin)) * smoothstep(0., .12, min(f, 1. - f));
    // The loose end lashes.
    float tail = smoothstep(uKnit.y - 1.8, uKnit.y, s) * smoothstep(uTempo.y, uTempo.y + .06, uProgress);
    px += size * uMood.w * vec2(.036, .064) * tail * sin(vec2(5., 7.) * (uKnit.y - s) + 46. * (uProgress - uTempo.y) + vec2(0., 1.1));
    if (uLash != 0.) { // one bend runs down the last of the thread, growing, and cracks at its end
        float run = uProgress - uTempo.y, back = uKnit.y - s, bendAt = 2.8 * (1. - run / .13);
        float crack = exp(-1.6 * (back - bendAt) * (back - bendAt)) * smoothstep(0., .04, run) * smoothstep(3.4, .1, back);
        vec2 way = normalize(uExit - px);
        px += uLash * size * .24 * crack * vec2(-way.y, way.x);
    }
    if (uHold.x > 0. && s > uKnit.y - uHold.x) {
        vec3 l = lineAt(s);
        vec2 way = normalize(uExit - uPath[0].xy);
        // Plucked by the last stitch: it swings like a string, and its end lashes when that lets go.
        float t = max(uProgress - uHold.y + .02, 0.), run = max(uProgress - uHold.z, 0.), tail_ = (uKnit.y - s) / uHold.x;
        float hum = size * .085 * exp(-8. * t) * cos(76. * t) * (sin(PI * clamp(l.z, 0., 1.)) + .28 * sin(TAU * clamp(l.z, 0., 1.)));
        hum = uHold.w * (hum + size * .10 * smoothstep(0., .04, run) * exp(-3.2 * tail_) * sin(7. * tail_ - 70. * run));
        px = mix(px, l.xy + vec2(-way.y, way.x) * hum, lined(s));
    }
    return px;
}

void main() {
    int stitch = gl_InstanceID + uFirst;
    float u = float(gl_VertexID / 2) / float(uSegments), side_ = float(gl_VertexID % 2) * 2. - 1.;
    float s = min((float(stitch) + u) / uKnit.x, uFront);
    const float ds = .004;
    vec2 at = threadAt(s);
    vec2 before = vec2(0.), after = vec2(0.);
    if (uShade == 1) { // a shadow is softer than what casts it: no small turns
        float wide = 1.4 / uKnit.x;
        before = threadAt(s - wide);
        after = threadAt(s + wide);
    }
    float row = floor(s), f = s - row;
    vec2 run = f > .5 || s + ds > uFront ? (at - threadAt(s - ds)) / ds : (threadAt(s + ds) - at) / ds;
    float speed = max(length(run), .001), reach = length(uAlong), size = sizeOf();
    vec2 along = run / speed;
    // Loops stand up in the cloth whichever way the row was knitted.
    vec2 up = vec2(-along.y, along.x);
    vec2 out_ = -normalize(uDown), first = normalize(uAlong) * (mod(row, 2.) < .5 ? 1. : -1.);
    if (dot(vec2(-first.y, first.x), out_) < 0.) up = -up;

    vec2 stitchPx = vec2(reach, length(uDown)) / uKnit;
    float a = flight(s);
    float ends = smoothstep(0., 1.2 / uKnit.x, f) * (1. - smoothstep(1. - 1.2 / uKnit.x, 1., f));
    float strain = speed / reach; // 1 as knitted, less where it is slack, more where it is pulled
    float room = sat(1.5 * strain), taut = smoothstep(.75, 1.7, strain) * smoothstep(.10, .5, a);
    if (uHold.x > 0. && s > uKnit.y - uHold.x) taut = mix(taut, uHold.w > 0. ? .45 : .80, lined(s));
    // The crimp remembers the stitches: uneven, turning slowly around the thread, pulled out by the strain. As a row
    // is drawn in its waves run into each other, so wool never folds tighter than wool can.
    float n = s * uKnit.x, mid = (row + .5) * uKnit.x;
    float drawn = slackOf(flight(row + .5), rowLuck(row).z);
    float waves = mix(1., clamp(.18 + .74 * drawn, .16, 1.), smoothstep(.02, .22, flight(row + .5)));
    float m = (n - mid) * waves;
    float phase = TAU * (m + smoothstep(.02, .25, a) * .9 * (vnoise(vec2(m * .37, row * 3.1 + uSeed * 40.)) - .5));
    float turning = 2.3 * (s - row) * TAU + 9. * a * (hash11(row + uSeed * 91.) - .5);
    float thick = thickPx();
    float radius = max(thick * mix(.205, .125, taut) * mix(1., .92, smoothstep(0., .2, a)), .95 * uScale);
    float wide = speed / (uKnit.x * waves); // px from one wave to the next
    float uneven = .45 + 1.10 * vnoise(vec2(m * .23, uSeed * 40. + row));
    float tall = stitchPx.y * mix(.50, .34 * uneven, smoothstep(0., .16, a));
    tall = mix(tall, min(tall, wide * wide / (46. * radius)), smoothstep(.02, .14, a)) * (1. - .85 * taut);
    float lean = mix(1., cos(turning), .75 * smoothstep(.06, .5, a)), roll = sin(turning) * smoothstep(.06, .5, a);
    float coil = stitchPx.x * .17 * (1. - smoothstep(0., .13, a));
    vec2 off = -up * tall * lean * cos(phase) + along * coil * sin(2. * phase);
    vec2 px = at + off * ends * room;
    vec2 tangent = run / (uKnit.x * waves) + TAU * (up * tall * lean * sin(phase) + along * coil * 2. * cos(2. * phase)) * ends * room;
    tangent = normalize(tangent + along * .001);
    float depth = roll * cos(phase) * (1. - taut) * ends;
    radius *= 1. + .16 * depth;

    float past = uWinds == 1 ? smoothstep(.985, 1.0, a * (1.18 - .44 * (mod(row, 2.) < .5 ? f : 1. - f))) : 0.;
    vFade = (1. - past) * (uWinds == 1 ? 1. : 1. - smoothstep(1.05, 1.32, a));
    if (uHold.x > 0. && s > uKnit.y - uHold.x) vFade = mix(vFade, 1. - smoothstep(.97, 1., lineAt(s).z), lined(s));
    if (uHold.x > 0.) vFade *= 1. - smoothstep(0., .12, lined(uKnit.y - uHold.x + .02)) * smoothstep(.09, .05, abs(s - uKnit.y + uHold.x)); // the rest of it is gone
    vSoft = 1. / radius;
    vAxis = vec3(tangent, depth);
    vec2 side = vec2(-tangent.y, tangent.x);
    float round_ = 0.;
    if (uShade == 1) {
        px = at + (px - at) * .3 * (1. - smoothstep(0., .25, a));
        px += .5 * (before + after) - at;
        vec2 course = normalize(after - before + along * .001);
        side = vec2(-course.y, course.x);
        round_ = dot(after - before, after - before) / (8. * length(.5 * (before + after) - at) + .01); // how tightly it turns
        float lift = smoothstep(0., .35, a);
        vec2 thrown = vec2(.55, 1.) * size * (.008 + .022 * lift);
        vAcross = vec2(side_, lift);
        vDye = vec4(0., 0., 0., smoothstep(0., .05, a) * mix(1., smoothstep(0., 3.5, min(f, 1. - f) * uKnit.x), smoothstep(.05, .2, a)));
        vAccent = vec3(0.);
        gl_Position = vec4(pxToClip(px + thrown + side * side_ * min(radius * (1.9 + 1.3 * lift), .75 * round_)), 0., 1.);
        return;
    }
    const float HALO = 1.75;
    vec2 q = restAt(s);
    vec2 rest = flatAt(q) + (normalize(uAlong) * stitchPx.x * .2 * sin(2. * phase) - normalize(uDown) * stitchPx.y * .6 * cos(phase)) * ends;
    // Thread takes its color from the liveliest thing in its row: type and pictures dye it, blank page does not.
    vec2 uv = clamp(pxToUv(rest), vec2(.002), vec2(.998));
    vec4 own = textureLod(uWindow, (uTexUV * vec3(uv, 1.)).xy, 0.);
    vec3 plain = own.rgb / max(own.a, .001), dyed = plain * .02;
    float dye = .02, lightness;
    vAccent = pageAccent(lightness);
    vec3 blank = straightPage(vec2(.985, uv.y)) + straightPage(vec2(.015, uv.y));
    // Looked up at fixed places along the row and blended between them, so color runs along the thread and never flickers.
    const float STEP = 1.3;
    float cells = uKnit.x / STEP, here = clamp(f * cells, min(2.5, .5 * cells), max(cells - 2.5, .5 * cells)), first_ = floor(here) - 2.;
    for (int i = 0; i < 6; ++i) {
        float cell = first_ + float(i), away = (cell + .5 - here) / 3.;
        float f_ = clamp((cell + .5) * STEP / uKnit.x, .5 / uKnit.x, 1. - .5 / uKnit.x);
        vec2 at_ = vec2(mod(row, 2.) < .5 ? f_ : 1. - f_, (row + .5 + .55 * (fract(cell * .618) - .5) * 2.) / uKnit.y);
        vec3 c = straightPage(clamp(pxToUv(flatAt(at_)), vec2(.002), vec2(.998)));
        float chroma = max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b));
        float contrast = dot(c, vec3(1.)) - dot(blank, vec3(.5));
        float bell = max(1. - away * away, 0.);
        float w = (5. * chroma * chroma + .22 * contrast * contrast + .01) * bell * bell;
        dyed += c * w;
        dye += w;
    }
    vec3 color = mix(plain, dyed / dye, smoothstep(0., .20, a));
    // Yarn off a dark, empty page would be lost against the night: some of the page's strongest color runs into it.
    float dim = 1. - smoothstep(.16, .55, max(color.r, max(color.g, color.b)));
    color = mix(color, vAccent, dim * smoothstep(.02, .45, a) * (.30 + .40 * smoothstep(.35, .75, vnoise(vec2(n * .045, uSeed * 17. + 3.)))));
    if (uHold.x > 0. && s > uKnit.y - uHold.x) { // drawn with: all of the page's colors, one after another
        float k = (.5 - .5 * cos(TAU * 1.5 * lineAt(s).z + 4. * uSeed)) * 8.;
        vec3 band = mix(bandDye(floor(k), 9., vec2(.03, .97), vAccent), bandDye(floor(k) + 1., 9., vec2(.03, .97), vAccent), smoothstep(.2, .8, fract(k)));
        band *= clamp(.86 / max(max(band.r, max(band.g, band.b)), .05), 1., 2.6); // at their brightest: it is there to be seen
        color = mix(color, band, smoothstep(0., .7, lined(s)));
    }
    vDye = vec4(color, smoothstep(.15, .6, own.a));
    vAcross = vec2(side_ * HALO, m * stitchPx.x / thick * 7.4);
    gl_Position = vec4(pxToClip(px + side * side_ * radius * HALO), 0., 1.);
}

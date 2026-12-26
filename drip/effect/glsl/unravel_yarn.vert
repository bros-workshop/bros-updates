// The loose thread: one instance per freed stitch, each a short ribbon. Neighbors share their end points,
// so together they draw one unbroken thread from the cloth to the hand that pulls it.
#include "unravel_layout.glsl"
#include "unravel_accent.glsl"
uniform int uFirst;     // first stitch still in the air, counted along the thread
uniform int uSegments;  // ribbon steps per stitch
out vec2 vAcross;       // -1..1 is the thread, beyond it its shadow; y = distance along in thread widths
out vec4 vDye;          // the page under this stretch when it was knitted: straight color, opacity
flat out vec3 vAccent;
flat out float vSoft;   // antialias width in vAcross units
out vec3 vAxis;         // direction on screen, z = how near the viewer
out float vFade;

const float LIFE = .285; // progress a stretch spends in the air
const float HALO = 1.9;

// How far along its way out a stretch is: 0 in the cloth, 1 at the edge of the picture. Once the last stitch
// slips nothing holds the thread, and all that is left of it runs.
float flight(float s) {
    float run = max(uProgress - SLIP, 0.);
    return max(uProgress - freedAt(s), 0.) / LIFE * (1. + 1.6 * run) + 5. * run * run;
}

vec2 restAt(float s) {
    float row = floor(s), f = s - row;
    float across = mod(row, 2.) < .5 ? f : 1. - f;
    // The thread turns around at a row's end in a half circle, not a corner.
    float turn = 1.6 / uKnit.x;
    float near = min(f, 1. - f);
    float away = sat(near / turn);
    float bulge = (sin(.5 * PI * away) - away) * turn;
    across += (across < .5 ? 1. : -1.) * bulge;
    float y = row + .5 + (f < .5 ? -.5 : .5) * (1. - sin(.5 * PI * away)) * step(near, turn);
    return vec2(acrossToX(across), uBox.y + y * uBox.w / uKnit.y);
}

vec3 rowLuck(float row) { return hash31(row * 7.31 + uSeed * 53.); }

// Middle line of the thread at s.
vec2 threadAt(float s) {
    s = clamp(s, 0., uFront);
    float row = floor(s), f = s - row;
    float across = mod(row, 2.) < .5 ? f : 1. - f;
    vec2 rest = restAt(s);
    float a = flight(s);
    // Rows differ, but the thread must not break where they meet.
    vec3 r = mix(rowLuck(row), rowLuck(row + 1.), smoothstep(.8, 1., f));

    float pulled = a * (.10 + a * (.28 + .62 * a)) * (1.16 - .42 * across);
    float slack = 1. - .90 * smoothstep(.10, 1.02, a);
    slack *= 1. - (.05 + .27 * r.z) * smoothstep(.05, .6, a);
    slack *= 1. - .93 * smoothstep(SLIP + .02, SLIP + .20, uProgress) * smoothstep(.1, .8, a); // pulled into one line
    float hand = acrossToX(.16);
    vec2 bow = vec2(hand + uSide * .02 * uBox.z, mix(rest.y, uExit.y, .42));
    vec2 from = vec2(hand, rest.y);
    float w = pulled;
    vec2 line = (1. - w) * (1. - w) * from + 2. * w * (1. - w) * bow + w * w * uExit;
    if (w > 1.) line = uExit + (uExit - bow) * 2. * (w - 1.);
    vec2 px = line + vec2((rest.x - hand) * slack, 0.);

    float loose = smoothstep(0., .22, a);
    float size = min(uBox.z, uBox.w);
    px.x += uBox.z * .07 * (r.x - .5) * smoothstep(.05, .7, a);
    px.y += size * (.055 + .10 * r.x) * loose * loose * slack * sin(PI * across) * (1. - .6 * a);   // weight
    px.y -= size * .075 * (r.y - .15) * loose * slack;
    float wave = TAU * (across * (.9 + .8 * r.z) + r.y) - 5.5 * a;
    px += size * vec2(.018, .030) * loose * slack * sin(wave + vec2(1.3, 0.));
    // The loose end lashes.
    float tail = smoothstep(uKnit.y - 1.6, uKnit.y, s) * smoothstep(SLIP, SLIP + .07, uProgress);
    px += size * vec2(.030, .060) * tail * sin(vec2(5., 7.) * (uKnit.y - s) + 46. * (uProgress - SLIP) + vec2(0., 1.1));
    return px + tug(rest) * (1. - loose);
}

void main() {
    int stitch = gl_InstanceID + uFirst;
    float u = float(gl_VertexID / 2) / float(uSegments);
    float edge = float(gl_VertexID % 2) * 2. - 1.;
    float s = (float(stitch) + u) / uKnit.x;
    float cut = max(s - uFront, 0.) * uKnit.x; // the part of a stitch that is still held
    s = min(s, uFront);
    u = max(u - cut, 0.);
    const float ds = .004;
    vec2 at = threadAt(s);
    float row = floor(s), f = s - row;
    bool nearEnd = f > .5;
    vec2 run = nearEnd ? (at - threadAt(s - ds)) / ds : (threadAt(s + ds) - at) / ds;
    if (s + ds > uFront) run = (at - threadAt(s - ds)) / ds;
    float speed = max(length(run), .001);
    vec2 along = run / speed;
    vec2 up = vec2(-along.y, along.x);
    // Loops stand up in the cloth whichever way the row was knitted.
    float knitDir = mod(row, 2.) < .5 ? -uSide : uSide;
    up *= knitDir < 0. ? 1. : -1.;

    vec2 size = stitchSize();
    float a = flight(s);
    float ends = smoothstep(0., 1.2 / uKnit.x, f) * (1. - smoothstep(1. - 1.2 / uKnit.x, 1., f));
    float room = sat(1.5 * speed / uBox.z);
    // The crimp remembers the stitch, turns slowly around the thread, and is pulled out of it.
    float turn_ = 2.1 * s * TAU + 9. * a * (hash11(row + uSeed * 91.) - .5);
    float tall = size.y * mix(.50, .27, smoothstep(0., .13, a)) * (.72 + .56 * vnoise(vec2(s * uKnit.x * .23, uSeed * 40.))) * (1. - .72 * smoothstep(.25, 1., a));
    float lean = mix(1., .35 + .65 * cos(turn_), smoothstep(.05, .5, a));
    float coil = size.x * .17 * (1. - smoothstep(0., .30, a));
    float phase = TAU * u;
    vec2 off = -up * tall * lean * cos(phase) + along * coil * sin(2. * phase);
    vec2 px = at + off * ends * room;
    vec2 tangent = run / uKnit.x + (up * tall * lean * TAU * sin(phase) + along * coil * 2. * TAU * cos(2. * phase)) * ends * room;
    tangent = normalize(tangent + along * .001);

    float depth = sin(turn_) * sin(phase) * smoothstep(.05, .5, a);
    float radius = size.x * mix(.205, .122, smoothstep(0., .14, a)) * (1. + .14 * depth);
    radius = max(radius, 1.05 * uScale);
    vec2 side = vec2(-tangent.y, tangent.x);
    vec2 drawn = px + side * edge * radius * HALO;

    vec2 rest = restAt(s) + vec2(knitDir * size.x * .20 * sin(2. * phase), size.y * .62 * cos(phase)) * ends;
    // Thread takes its color from the liveliest thing in its row: type and pictures dye it, blank page does not.
    vec2 uv = clamp(pxToUv(rest), vec2(.002), vec2(.998));
    vec4 own = textureLod(uWindow, (uTexUV * vec3(uv, 1.)).xy, 0.);
    vec3 plain = own.rgb / max(own.a, .001);
    vec3 dyed = plain * .06;
    float dye = .06;
    float blank = dot(straightPage(vec2(.985, uv.y)) + straightPage(vec2(.015, uv.y)), vec3(.5));
    for (int i = 0; i < 6; ++i) {
        // Six places in a slanted net, a stitch or so either way.
        vec2 net = vec2(fract(float(i) * .4) - .4, (float(i) + .5) / 6.);
        vec2 tap = clamp(vec2(uv.x + 2.2 * net.x / uKnit.x, (row + net.y) / uKnit.y), vec2(.002), vec2(.998));
        vec3 c = straightPage(tap);
        float chroma = max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b));
        float contrast = dot(c, vec3(1.)) - blank;
        float w = 5. * chroma * chroma + .22 * contrast * contrast;
        dyed += c * w;
        dye += w;
    }
    vDye = vec4(mix(plain, dyed / dye, smoothstep(0., .20, a)), smoothstep(.15, .6, own.a));
    float lightness;
    vAccent = pageAccent(lightness);
    vAcross = vec2(edge * HALO, s * uBox.z * 2.2 / (size.x * .225));
    vSoft = 1. / radius;
    vAxis = vec3(tangent, depth);
    // Over a small window the way out ends on the desktop, so the thread is gone before its picture does.
    float roof = uExit.y - .06 * uBox.w - 20. * uScale; // effectMargins' top edge
    vFade = (1. - smoothstep(1.02, 1.30, a)) * smoothstep(0., .06 * uBox.w + 45. * uScale, drawn.y - roof);
    gl_Position = vec4(pxToClip(drawn), 0., 1.);
}

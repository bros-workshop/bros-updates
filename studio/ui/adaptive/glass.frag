#version 440
// What Prism.qml draws. After an edit of this or glass.vert, bake both here:
// for f in glass.frag glass.vert; do /usr/lib/qt6/bin/qsb --glsl "100 es,120,150,300 es" -O -o $f.qsb $f; done
// The same glass with a neon shield is its own program, so panes without one don't carry it:
// /usr/lib/qt6/bin/qsb --glsl "100 es,120,150,300 es" -O -DNEON -o neon.frag.qsb glass.frag
// And the other pages' own signs, in one program (sign.frag.qsb): the same line with -DNEON -DSIGN.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 result;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float bevel, lit, bleed;
    float rays;  // how much of the light that comes out at the lower right crosses the face
    float run;   // 0 to 1 while light runs through the glass; both ends are the still picture
    vec2 size, cut;
    vec4 edge, side, body, fan0, fan1, fan2, fan3;
#ifdef NEON
    vec3 neon;   // center and radius of the shield
#endif
#ifdef SIGN
    float mark;  // which sign, counted from 1 in the order of Prism.qml's list
    vec4 lamps;  // how brightly each of its tubes burns. A dark tube is still there, as clear glass.
#endif
};
const float R = .70710678;
float dpr;   // screen pixels in one of the page's
float sat(float x) { return clamp(x, 0., 1.); }
float sq(float x) { return x * x; }
float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
// A line of `w` px centered on zero, one pixel of softening.
float line(float d, float w) { return sat((w * .5 - abs(d)) * dpr + .5); }
float box(float x, float a, float b) { return sat((x - a) * dpr + .5) * sat((b - x) * dpr + .5); }
vec3 spread(float t) {
    t = sat(t) * 3.;
    vec3 c = mix(fan0.rgb, fan1.rgb, sat(t));
    c = mix(c, fan2.rgb, sat(t - 1.));
    return mix(c, fan3.rgb, sat(t - 2.));
}
// A cut gem from above: four faces, each catching a different share of the light.
vec4 gem(vec2 q, float r) {
    float d = abs(q.x) * 1.35 + abs(q.y) - r;
    float face = q.y < 0. ? (q.x < 0. ? 1. : .52) : (q.x < 0. ? .36 : .14);
    return vec4(vec3(face + line(d + .6, 1.) * .5), sat(.5 - d * dpr * .8));
}
float segment(vec2 p, vec2 a, vec2 b) { vec2 v = b - a, w = p - a; return length(w - v * sat(dot(w, v) / dot(v, v))); }

#ifdef SIGN
// Every sign is drawn in tubes on a field from -1 to 1. A tube is one of these three, measured from its middle.
const float PI = 3.14159265;
float arc(vec2 p, vec2 c, float r, float mid, float reach) {
    p -= c;
    float a = abs(mod(atan(p.y, p.x) - mid + PI, 2. * PI) - PI);
    if (a < reach) return abs(length(p) - r);
    vec2 one = r * vec2(cos(mid - reach), sin(mid - reach)), two = r * vec2(cos(mid + reach), sin(mid + reach));
    return min(length(p - one), length(p - two));
}
float loop(vec2 p, vec2 c, vec2 h, float r) {
    vec2 q = abs(p - c) - h + r;
    return abs(length(max(q, 0.)) + min(max(q.x, q.y), 0.) - r);
}
// A right angle at `b`, bent and not folded.
float bend(vec2 p, vec2 a, vec2 b, vec2 c, float r) {
    vec2 u = a - b, v = c - b; float lu = length(u), lv = length(v);
    vec2 q = vec2(dot(p - b, u / lu), dot(p - b, v / lv));
    if (q.x < r && q.y < r) return abs(length(q - r) - r);
    return min(segment(q, vec2(r, 0.), vec2(lu, 0.)), segment(q, vec2(0., r), vec2(0., lv)));
}
// How far a point is from each of the sign's four tubes.
vec4 tubes(vec2 p) {
    const float none = 1e3;
    vec4 d = vec4(none);
    if (mark < 1.5) {          // a backpack: the bag and its handle, then the pocket
        d.x = min(loop(p, vec2(0., .16), vec2(.66, .74), p.y < .16 ? .50 : .20), arc(p, vec2(0., -.58), .23, -PI * .5, PI * .5));
        d.x = min(d.x, segment(p, vec2(-.27, -.16), vec2(.27, -.16)));
        d.y = min(loop(p, vec2(0., .46), vec2(.42, .25), .10), min(segment(p, vec2(-.42, .40), vec2(.42, .40)), segment(p, vec2(0., .40), vec2(0., .53))));
    } else if (mark < 2.5) {   // apps: four tiles
        d = vec4(loop(p, vec2(-.47, -.47), vec2(.36), .11), loop(p, vec2(.47, -.47), vec2(.36), .11),
                 loop(p, vec2(-.47, .47), vec2(.36), .11), loop(p, vec2(.47, .47), vec2(.36), .11));
    } else if (mark < 3.5) {   // a signal: the mast, then the waves it sends
        vec2 q = vec2(abs(p.x), p.y + .28);
        d.x = min(abs(length(q) - .12), segment(q, vec2(0., .12), vec2(0., 1.10)));
        d.x = min(d.x, segment(q, vec2(0., 1.10), vec2(.30, 1.10)));
        d.y = arc(q, vec2(0.), .46, 0., .82);
        d.z = arc(q, vec2(0.), .80, 0., .82);
    } else if (mark < 4.5) {   // steps, and the flag at the top
        const float r = .09;
        d.x = min(bend(p, vec2(-.98, .80), vec2(-.52, .80), vec2(-.52, .57), r), bend(p, vec2(-.52, .57), vec2(-.52, .34), vec2(-.29, .34), r));
        d.x = min(d.x, min(bend(p, vec2(-.29, .34), vec2(-.06, .34), vec2(-.06, .11), r), bend(p, vec2(-.06, .11), vec2(-.06, -.12), vec2(.17, -.12), r)));
        d.x = min(d.x, segment(p, vec2(.17, -.12), vec2(.92, -.12)));
        d.y = min(segment(p, vec2(.50, -.12), vec2(.50, -.92)), min(segment(p, vec2(.50, -.92), vec2(.92, -.72)), segment(p, vec2(.92, -.72), vec2(.50, -.52))));
    } else if (mark < 5.5) {   // a gauge: the dial, then the needle
        d.x = arc(p, vec2(0., .16), .90, -PI * .5, 2.05);
        for (int i = 0; i < 5; i++) {
            float a = -PI * .5 + (float(i) - 2.) * .82;
            vec2 v = vec2(cos(a), sin(a));
            d.x = min(d.x, segment(p, vec2(0., .16) + v * .66, vec2(0., .16) + v * .72));
        }
        d.y = min(abs(length(p - vec2(0., .16)) - .11), segment(p, vec2(.078, .082), vec2(.40, -.24)));
    } else if (mark < 6.5) {   // a bell, then the stroke through it
        vec2 q = vec2(abs(p.x), p.y);
        d.x = min(arc(p, vec2(0., -.26), .46, -PI * .5, PI * .5), segment(q, vec2(.46, -.26), vec2(.46, .14)));
        d.x = min(d.x, min(arc(q, vec2(.78, .14), .32, PI * .75, PI * .25), segment(q, vec2(0., .46), vec2(.78, .46))));
        d.x = min(d.x, min(segment(p, vec2(0., -.72), vec2(0., -.88)), arc(p, vec2(0., .50), .22, PI * .5, 1.15)));
        d.y = segment(p, vec2(-.82, -.84), vec2(.82, .80));
    } else if (mark < 7.5) {   // a plug and its cord
        d.x = min(loop(p, vec2(0., -.10), vec2(.46, .34), .20), min(segment(vec2(abs(p.x), p.y), vec2(.22, -.44), vec2(.22, -.86)),
                  segment(p, vec2(0., .24), vec2(0., .46))));
        d.x = min(d.x, min(arc(p, vec2(.20, .46), .20, PI * .75, PI * .25), segment(p, vec2(.20, .66), vec2(.72, .66))));
    } else if (mark < 8.5) {   // a battery and what is left in it
        d.x = min(loop(p, vec2(-.07, 0.), vec2(.85, .46), .16), segment(p, vec2(.94, -.16), vec2(.94, .16)));
        d.y = segment(p, vec2(-.63, -.20), vec2(-.63, .20));
        d.z = min(segment(p, vec2(-.35, -.20), vec2(-.35, .20)), segment(p, vec2(-.07, -.20), vec2(-.07, .20)));
        d.w = min(segment(p, vec2(.21, -.20), vec2(.21, .20)), segment(p, vec2(.49, -.20), vec2(.49, .20)));
    } else {                   // Wi-Fi: the point, then three waves
        vec2 c = vec2(0., .62);
        d.x = abs(length(p - c) - .07);
        d.y = arc(p, c, .46, -PI * .5, .78);
        d.z = arc(p, c, .86, -PI * .5, .78);
        d.w = arc(p, c, 1.26, -PI * .5, .78);
    }
    return d;
}
// Sixteen points along the lit length, and the tube each is on. They stand in for the whole of it when its light spreads.
vec3 bead(int i) {
    const vec3 pack[16] = vec3[16](vec3(-.66, -.1, 0), vec3(-.66, .3, 0), vec3(-.62, .8, 0), vec3(-.2, .9, 0), vec3(.2, .9, 0), vec3(.62, .8, 0), vec3(.66, .3, 0), vec3(.66, -.1, 0),
        vec3(-.45, -.46, 0), vec3(.45, -.46, 0), vec3(0, -.8, 0), vec3(0, -.16, 0), vec3(-.42, .5, 1), vec3(.42, .5, 1), vec3(0, .4, 1), vec3(0, .71, 1));
    const vec3 tiles[16] = vec3[16](vec3(-.83, -.47, 0), vec3(-.47, -.83, 0), vec3(-.11, -.47, 0), vec3(-.47, -.11, 0), vec3(.83, -.47, 1), vec3(.47, -.83, 1), vec3(.11, -.47, 1), vec3(.47, -.11, 1),
        vec3(-.83, .47, 2), vec3(-.47, .83, 2), vec3(-.11, .47, 2), vec3(-.47, .11, 2), vec3(.83, .47, 3), vec3(.47, .83, 3), vec3(.11, .47, 3), vec3(.47, .11, 3));
    const vec3 signal[16] = vec3[16](vec3(0, -.4, 0), vec3(0, -.1, 0), vec3(0, .2, 0), vec3(0, .5, 0), vec3(-.18, .82, 0), vec3(.18, .82, 0), vec3(-.46, -.28, 1), vec3(.46, -.28, 1),
        vec3(-.36, 0, 1), vec3(.36, 0, 1), vec3(-.8, -.28, 2), vec3(.8, -.28, 2), vec3(-.68, -.7, 2), vec3(.68, -.7, 2), vec3(-.68, .14, 2), vec3(.68, .14, 2));
    const vec3 steps[16] = vec3[16](vec3(-.9, .8, 0), vec3(-.66, .8, 0), vec3(-.52, .56, 0), vec3(-.4, .34, 0), vec3(-.16, .34, 0), vec3(-.06, .1, 0), vec3(.06, -.12, 0), vec3(.3, -.12, 0),
        vec3(.55, -.12, 0), vec3(.8, -.12, 0), vec3(.5, -.3, 1), vec3(.5, -.5, 1), vec3(.5, -.72, 1), vec3(.5, -.9, 1), vec3(.72, -.82, 1), vec3(.72, -.62, 1));
    const vec3 dial[16] = vec3[16](vec3(-.8, .57, 0), vec3(-.89, .28, 0), vec3(-.87, -.05, 0), vec3(-.72, -.38, 0), vec3(-.47, -.6, 0), vec3(-.16, -.72, 0), vec3(.16, -.72, 0), vec3(.47, -.6, 0),
        vec3(.72, -.38, 0), vec3(.87, -.05, 0), vec3(.89, .28, 0), vec3(.8, .57, 0), vec3(0, .16, 1), vec3(.12, .04, 1), vec3(.25, -.09, 1), vec3(.38, -.22, 1));
    const vec3 bell[16] = vec3[16](vec3(0, -.75, 0), vec3(-.33, -.58, 0), vec3(.33, -.58, 0), vec3(-.46, -.2, 0), vec3(.46, -.2, 0), vec3(-.46, .1, 0), vec3(.46, .1, 0), vec3(-.62, .42, 0),
        vec3(.62, .42, 0), vec3(-.25, .46, 0), vec3(.25, .46, 0), vec3(0, .72, 0), vec3(-.7, -.72, 1), vec3(-.25, -.27, 1), vec3(.25, .23, 1), vec3(.7, .68, 1));
    const vec3 plug[16] = vec3[16](vec3(-.22, -.8, 0), vec3(.22, -.8, 0), vec3(-.22, -.55, 0), vec3(.22, -.55, 0), vec3(-.46, -.25, 0), vec3(.46, -.25, 0), vec3(-.46, .05, 0), vec3(.46, .05, 0),
        vec3(-.2, .24, 0), vec3(.2, .24, 0), vec3(0, -.44, 0), vec3(0, .4, 0), vec3(.08, .6, 0), vec3(.3, .66, 0), vec3(.5, .66, 0), vec3(.7, .66, 0));
    const vec3 cell[16] = vec3[16](vec3(-.92, 0, 0), vec3(-.7, -.46, 0), vec3(-.3, -.46, 0), vec3(.15, -.46, 0), vec3(.55, -.46, 0), vec3(.78, 0, 0), vec3(-.7, .46, 0), vec3(-.3, .46, 0),
        vec3(.15, .46, 0), vec3(.55, .46, 0), vec3(.94, 0, 0), vec3(-.63, 0, 1), vec3(-.35, 0, 2), vec3(-.07, 0, 2), vec3(.21, 0, 3), vec3(.49, 0, 3));
    const vec3 waves[16] = vec3[16](vec3(0, .55, 0), vec3(0, .69, 0), vec3(-.25, .23, 1), vec3(0, .16, 1), vec3(.25, .23, 1), vec3(-.55, -.04, 2), vec3(-.29, -.19, 2), vec3(0, -.24, 2),
        vec3(.29, -.19, 2), vec3(.55, -.04, 2), vec3(-.85, -.3, 3), vec3(-.54, -.52, 3), vec3(-.18, -.63, 3), vec3(.18, -.63, 3), vec3(.54, -.52, 3), vec3(.85, -.3, 3));
    return mark < 1.5 ? pack[i] : mark < 2.5 ? tiles[i] : mark < 3.5 ? signal[i] : mark < 4.5 ? steps[i] : mark < 5.5 ? dial[i]
        : mark < 6.5 ? bell[i] : mark < 7.5 ? plug[i] : mark < 8.5 ? cell[i] : waves[i];
}
float lamp(float tube) { return tube < .5 ? lamps.x : tube < 1.5 ? lamps.y : tube < 2.5 ? lamps.z : lamps.w; }
vec4 hung(vec2 p) { return tubes((p - neon.xy) / neon.z) * neon.z; }
#endif

#ifdef NEON
// Glass tube bends, it doesn't fold: a smaller shield, grown by the bend's radius.
float shield(vec2 p) {
    float r = neon.z;
    p = (p - neon.xy) / r; p.x = abs(p.x);
    const float bend = .11, wide = .979; const vec2 crest = vec2(0., -.885), corner = vec2(.69, -.605), side_ = vec2(.69, 0.);
    vec2 q = p - vec2(-.289, 0.);
    float a = clamp(atan(q.y, q.x), 0., 1.271);
    float d = min(min(segment(p, crest, corner), segment(p, corner, side_)), length(q - wide * vec2(cos(a), sin(a))));
    vec2 roof = corner - crest;
    bool within = p.x < .69 && (p.x * roof.y - (p.y - crest.y) * roof.x) < 0. && (p.y < 0. || length(q) < wide);
    return abs((within ? -d : d) - bend) * r;
}
vec3 gas(vec2 p) { return spread(.5 + .42 * dot((p - neon.xy) / neon.z, vec2(.5, .85))); }
// Light close to the tube, from the nearest glass.
vec3 halo(float d, vec3 hue, float w) { return hue * (.60 * exp(-d / (w * 1.5)) + .16 * exp(-d / (w * 4.))); }
// Light further out comes from the whole lit length, so it has no seams.
vec3 glow(vec2 p, float w) {
    vec3 sum = vec3(0.);
#ifdef SIGN
    for (int i = 0; i < 16; i++) {
        vec3 one = bead(i);
        vec2 at = neon.xy + neon.z * one.xy;
        sum += gas(at) * lamp(one.z) / (1. + dot(p - at, p - at) / sq(w * 7.));
    }
    return sum / 16.;
#endif
    for (int i = 0; i < 16; i++) {
        float u = (float(i) + .5) / 8. - 1., s = abs(u);   // from the point, up the sides, to the crest
        vec2 at = s < .5 ? 1.089 * vec2(sin(2.604 * s + .269), cos(2.604 * s + .269)) - vec2(.289, 0.)
            : s < .76 ? vec2(.8, -.68 * (s - .5) / .26) : mix(vec2(.8, -.68), vec2(0., -1.), (s - .76) / .24);
        at = neon.xy + neon.z * vec2(at.x * sign(u), at.y);
        sum += gas(at) / (1. + dot(p - at, p - at) / sq(w * 7.));
    }
    return sum / 16.;
}
#endif

void main() {
    vec2 p = qt_TexCoord0 * (size + 2. * bleed) - bleed, b = size * .5, q = p - b;
    dpr = 1. / max(abs(dFdx(p.x)), .01);
    float cp = cut.x, cs = cut.y, k = b.x + b.y;
    // The eight planes of the outline, clockwise from the top. The nearest one owns the pixel, so facets meet in a miter.
    float plane[8]; vec2 n[8];
    n[0] = vec2(0, -1);  plane[0] = -q.y - b.y;
    n[1] = vec2(R, -R);  plane[1] = (q.x - q.y - k + cs) * R;
    n[2] = vec2(1, 0);   plane[2] = q.x - b.x;
    n[3] = vec2(R, R);   plane[3] = (q.x + q.y - k + cp) * R;
    n[4] = vec2(0, 1);   plane[4] = q.y - b.y;
    n[5] = vec2(-R, R);  plane[5] = (-q.x + q.y - k + cs) * R;
    n[6] = vec2(-1, 0);  plane[6] = -q.x - b.x;
    n[7] = vec2(-R, -R); plane[7] = (-q.x - q.y - k + cp) * R;
    float d = -1e5, next = -1e5; int f = 0;
    for (int i = 0; i < 8; i++) {
        if (plane[i] > d) { next = d; d = plane[i]; f = i; }
        else next = max(next, plane[i]);
    }
    vec2 N = n[f];
    float cover = sat(.5 - d * dpr), e = -d, B = bevel, t = min(e / B, 1.);
    vec2 source = vec2(cp * .5), leave = size - vec2(cp * .5);
    float from = length(p - source), to = length(p - leave);
    float reach = clamp(k * .30, 60., 330.), away = clamp(k * .24, 50., 260.);
    float near = exp(-from / reach) * lit, far = exp(-to / away) * lit;
    float facing = dot(N, normalize(vec2(-.62, -.78))), shine = max(facing, 0.), turn = sat(-facing);
    vec3 white = mix(vec3(1.), edge.rgb, .14);
    vec3 split = spread(sat(.5 + (dot(p - leave, vec2(R, -R)) / away) * .55 + (t - .5) * .34));
    vec3 rest = mix(edge.rgb, side.rgb, sat(from / (from + to)));
    // Light on its way from one lit corner to the other, along both sides at once.
    float wave = clamp(k * .16, 14., 130.), way = (p.x + p.y) / (2. * k);
    float glint = exp(-sq((p.x + p.y - mix(-3. * wave, 2. * k + 3. * wave, run)) / wave)) * lit;
    vec3 running = mix(white, split, smoothstep(.45, .95, way)) * glint;
    float flare = 1. + .8 * smoothstep(.55, .85, run) * (1. - smoothstep(.85, 1., run));
    far *= flare;

    // Light the rim throws around itself.
    vec3 light = white * near * (.25 + .75 * shine) + split * far * (.4 + 1.1 * turn) + running * .8;
    if (d > .5) {
        float fade = (1. - smoothstep(bleed * .4, bleed, d)) * exp(-d / 3.4) * .5;
        result = vec4(light * fade, 0.) * qt_Opacity;
        return;
    }

    float inside = sat((e - B) * dpr + .5);
    // The face. Calm and dark, a pool of light under the lit corner, a colder floor.
    vec3 c = body.rgb * mix(1.08, .74, sat(dot(p / size, vec2(.42, .58))));
    c += edge.rgb * .075 * exp(-from * from / (reach * reach * 1.6)) * lit;
    c += side.rgb * .045 * exp(-to / (away * 1.1)) * lit * rays;
    float depth = max(e - B, 0.);
    c *= 1. - .40 * exp(-depth / 5.) * (.45 + .55 * sat(facing + .2));
    // What leaves through the far cut comes back off it as a few fine rays, one color each.
    vec2 r = p - (leave - vec2(B * .8));
    float al = -dot(r, vec2(.936, .351));
    float small = sat(min(size.x, size.y) / 260.);
    if (al > 0. && small * rays > 0.) {
        float pe = dot(r, vec2(-.351, .936));
        const vec3 fine[6] = vec3[6](vec3(-.300, 1., .10), vec3(-.212, .62, .30), vec3(-.150, .9, .46), vec3(-.070, .5, .62), vec3(.004, .85, .80), vec3(.062, .55, 1.));
        for (int i = 0; i < 6; i++) {
            float off = pe - fine[i].x * al, w = .55 + al * .0065;
            float ray = sat((w - abs(off)) * dpr * .7 + .5) * .62 + .22 * exp(-abs(off) / (w * 2.6));
            c += mix(spread(fine[i].z), vec3(1.), .75 * exp(-al / 30.)) * ray * exp(-al / (128. * fine[i].y * small)) * smoothstep(0., 8., al) * .62 * rays * lit * flare;
        }
    }

    // The bevel is clear. It holds a little of the face, gathers light beside each line, and stays dark between them.
    vec3 rim = body.rgb * (.55 + .35 * t);
    rim += edge.rgb * .035 * (.5 + .5 * facing);
    float along = f == 0 ? p.x - cp : f == 6 ? p.y - cp : 1e4;
    rim += white * shine * shine * near * (.34 * exp(-e / 3.2) + .07);
    if (f == 7) rim += mix(white, edge.rgb, .3) * lit * (.05 + .22 * box(dot(p - source, vec2(R, -R)) + t * B * .6, -cp * .42, cp * .20) * (.4 + .6 * t));
    if (along < 1e4) {
        // The lamp, reflected. Hard edges, slanted across the facet.
        along += t * B * .8;
        rim += white * (box(along, 30., 96.) + .7 * box(along, 104., 111.) + .5 * box(along, 117., 119.5)) * (.13 + .10 * t) * near * (f == 0 ? 1.25 : .8);
    }
    rim += split * turn * far * (1.05 * exp(-e / 3.2) + .16 + .42 * exp(-max(B - e, 0.) / 2.2));
    rim += running * (.42 * exp(-e / 3.2) + .10 + .34 * exp(-max(B - e, 0.) / 2.2));
    float seam = line(d - next, 1.);
    rim += mix(white, split, turn) * seam * (.10 + .5 * near * shine + .45 * far * turn);
    c = mix(rim, c, inside);

    // Outer line, dark keyline, inner line: the same three as the notification.
    c *= 1. - .55 * line(e - 1.9, 1.5);
    float top = .20 + 1.15 * near * (.25 + .75 * shine);
    c = mix(c, mix(rest * .9, white, sat(near * 1.5)) * top + mix(split, vec3(1.), .42 * far) * min(1.25, far * 1.7) * (.35 + .8 * turn), line(e - .6, 1.2) * sat(.45 + top + far));
    c += running * .5 * line(e - .6, 1.2);
    float gap = .3 + .55 * far;   // Each color sits a hair apart, more so near the way out.
    vec3 inner = vec3(line(e - B - gap, 1.), line(e - B, 1.), line(e - B + gap, 1.));
    c += inner * (rest * .15 + white * near * (.12 + .5 * shine) + mix(split, vec3(1.), .3) * far * (.25 + .95 * turn) + running * .45);

    // Diamonds where the light goes in, set in the rim to leave the corner to a heading, and where it comes out. Behind the bevel they shift and dim.
    if (small > .8) {
        const vec3 gems[11] = vec3[11](vec3(45, 8.5, 5.4), vec3(66, 5, 3.4), vec3(8.5, 51, 4.6), vec3(80, 10, 2.4), vec3(5, 73, 3.2),
            vec3(-47, -27, 6.6), vec3(-80, -52, 4.4), vec3(-117, -36, 3.0), vec3(-21, -66, 4.0), vec3(-156, -66, 2.2), vec3(-66, -7, 3.6));
        vec2 seen = p + (1. - inside) * N * 2.5;
        for (int i = 0; i < 11; i++) {
            vec2 at = seen - (i < 5 ? gems[i].xy : size + gems[i].xy);
            if (max(abs(at.x), abs(at.y)) > 9.) continue;
            vec4 g = gem(at, gems[i].z);
            vec3 tint = i < 5 ? mix(white, edge.rgb, .35) : mix(spread(float(i - 5) / 5.), vec3(1.), .3);
            c = mix(c, tint * g.rgb, g.a * mix(.5, .92, inside) * lit * (i < 5 ? 1. : rays));
        }
    }

#ifdef SIGN
    {
        float w = max(1.7, neon.z * .026);
        if (inside < 1.) c += (1. - inside) * glow(p - N * mix(neon.z * .5, neon.z * 1.3, 1. - t), w) * 1.1;
        vec4 d = hung(p), back = hung(p - vec2(w * 1.6, w * 2.7));
        vec3 hue = gas(p), shade = gas(p - vec2(w * 1.6, w * 2.7));
        for (int i = 0; i < 4; i++) c += inside * shade * .17 * lamp(float(i)) * exp(-sq(back[i] / (w * 1.15)));
        // The light around the tubes is one light, however many of them stand close.
        float close = 0.;
        for (int i = 0; i < 4; i++) close = max(close, lamp(float(i)) * (.60 * exp(-d[i] / (w * 1.5)) + .16 * exp(-d[i] / (w * 4.))));
        c += hue * close + glow(p, w) * 1.5;
        // The tubes from the back one to the front one, so a stroke across a bell lies on top of it.
        for (int i = 0; i < 4; i++) {
            float on = lamp(float(i)), one = d[i], wall = sat((w - one) * dpr + .5);
            if (one > w * 3.) continue;
            if (i > 0) c *= 1. - .62 * exp(-sq(max(one - w, 0.) / (w * .9))) * (1. - wall);
            vec3 clear = mix(c, body.rgb * .55, .8) + rest * .10;
            c = mix(c, clear, wall) + rest * (.30 + .24 * (1. - on)) * line(one - w + .5, 1.) + white * (.05 + .16 * (1. - on)) * wall * exp(-sq(one / (w * .4)));
            c = mix(c, mix(hue * 1.05, vec3(1.), .18), wall * .92 * on);
            c = mix(c, mix(vec3(1.), hue, .06), sat((w * .50 - one) * dpr * .55 + .5) * .96 * on);
        }
    }
#elif defined(NEON)
    {
        float w = max(2.4, neon.z * .024);
        if (inside < 1.) {
            // The bevel leans, so it sees the sign from further in and squeezed flat.
            vec2 at = p - N * mix(neon.z * .5, neon.z * 1.3, 1. - t);
            c += (1. - inside) * (glow(at, w) * 1.1 + halo(shield(at), gas(at), w * 2.) * .5);
        }
        // Its reflection in the glass behind it, then the tube: two thin walls, a glint of the lamp, and the light inside.
        vec2 back = p - vec2(w * 1.6, w * 2.7);
        c += inside * gas(back) * .17 * exp(-sq(shield(back) / (w * 1.15)));
        float d = shield(p), wall = sat((w - d) * dpr + .5);
        vec3 hue = gas(p);
        c = mix(c, body.rgb * .55, wall * .8) + rest * .30 * line(d - w + .5, 1.) + white * .05 * wall;
        c += halo(d, hue, w) + glow(p, w) * 1.5;
        c = mix(c, mix(hue * 1.05, vec3(1.), .18), wall * .92);
        c = mix(c, mix(vec3(1.), hue, .06), sat((w * .50 - d) * dpr * .55 + .5) * .96);
    }
#endif
    c += (hash(floor(gl_FragCoord.xy)) - .5) * (1.6 / 255.);
    result = vec4((max(c, 0.)) * cover, cover) * qt_Opacity;
}

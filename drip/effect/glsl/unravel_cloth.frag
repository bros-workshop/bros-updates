// The part still knitted: the page as stockinette, every V colored by the pixels under it.
#include "unravel_layout.glsl"
in vec2 vPx;
flat in vec3 vAccent;
out vec4 fragColor;

const float OVER = .34; // how far a stitch reaches into the row below it, in rows

float stitchAt(vec2 cell) { // s of a stitch, by column and row
    float across = (cell.x + .5) / uKnit.x;
    if (uSide > 0.) across = 1. - across;
    return cell.y + (mod(cell.y, 2.) < .5 ? across : 1. - across);
}

// One leg of a V. q: x 0 at the V's middle .. 1 at its edge, y 0..1 down the row. Returns across, along (-1..1).
vec2 leg(vec2 q) {
    float l = (q.y - .5) / (.5 + OVER);
    float middle = .50 - .33 * l;
    float width = .485 * sqrt(max(1. - l * l * l * l, 0.));
    return vec2((q.x - middle) / max(width, .001), l);
}

void main() {
    vec2 px = vPx - tug(vPx);
    vec2 uv = pxToUv(px);
    vec2 inside = min(px - uBox.xy, uBox.xy + uBox.zw - px);
    float rim = sat(min(inside.x, inside.y) + .5); // the lifted cloth hangs a little askew
    if (rim <= 0.) discard;
    uv = clamp(uv, vec2(0.), vec2(1.));
    vec4 flatPage = windowColor(uv);
    vec2 corner = vec2(uSide > 0. ? 1. - uv.x : uv.x, uv.y);
    float knit = smoothstep(0., .075, uProgress - .012 - .055 * length(corner * vec2(.85, .5)));
    if (knit <= 0.) { fragColor = flatPage; return; }

    vec2 grid = uv * uKnit;
    vec2 cell = floor(grid);
    vec2 f = grid - cell;
    float x = 2. * f.x - 1.;
    vec2 q = vec2(abs(x), f.y);
    // The row above lies over the top of this one; the row below only shows once this one is gone.
    vec2 hit = vec2(9.);
    float row = cell.y;
    if (cell.y >= 1. && f.y < OVER && stitchAt(cell - vec2(0., 1.)) > uFront) {
        hit = leg(q + vec2(0., 1.));
        row = cell.y - 1.;
    }
    bool here = stitchAt(cell) > uFront;
    if (abs(hit.x) > 1. && here) {
        hit = leg(q);
        row = cell.y;
    }
    if (abs(hit.x) > 1. && !here && f.y > 1. - OVER && stitchAt(cell + vec2(0., 1.)) > uFront) {
        hit = leg(q - vec2(0., 1.));
        row = cell.y + 1.;
    }
    bool thread = abs(hit.x) <= 1.;
    if (!thread && !here) discard;

    vec2 size = stitchSize();
    // A thread has one color across its width: take the page along the middle of the leg.
    vec2 spine = uv;
    if (thread) {
        float middle = (.50 - .33 * hit.y) * sign(x);
        spine.x = mix(uv.x, (cell.x + .5 + .5 * middle) / uKnit.x, .5);
    }
    vec4 page = windowColor(spine);
    vec3 rgb = page.rgb / max(page.a, .001);
    vec3 yarn;
    if (thread) {
        vec2 axis = normalize(vec2(-.33 * sign(x) * size.x * .5, (.5 + OVER) * size.y));
        float l = hit.y;
        yarn = fiber(rgb, vAccent, hit.x * sign(x) * -1., axis, l * (.5 + OVER) * size.y / (.235 * size.x), l * l * l * .7);
        // Where a stitch dives under the next one it falls into shade.
        float under = smoothstep(.50, 1., abs(l));
        yarn = mix(yarn, yarn * (rgb * .40 + .40), under);
        yarn *= 1. - (.30 - .12 * dot(rgb, vec3(.333))) * smoothstep(.55, 1., abs(hit.x));
    } else yarn = rgb * (rgb * .55 + .15);
    float whole = page.a / max(uAlpha, .001);
    float solid = smoothstep(.15, .6, whole) * uAlpha;
    vec3 straight = flatPage.rgb / max(flatPage.a, .001);
    float loop = here ? 1. : sat((1. - abs(hit.x)) * .24 * size.x + .4); // open loops along the top
    float alpha = mix(flatPage.a, solid, knit) * rim * loop;
    fragColor = vec4(mix(straight, yarn, knit) * alpha, alpha);
}

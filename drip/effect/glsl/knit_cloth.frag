// The page as stockinette, every V colored by the pixels under it, bent and lit as one piece of cloth.
#include "knit_layout.glsl"
#include "knit_wool.glsl"
uniform vec2 uFabric; // stitches across the page, rows down it
uniform vec3 uCellAlong, uCellRow; // stitch of the page (column, row, 1) -> place along the panel's row, row
uniform vec4 uEdge;
uniform int  uShade;
in vec2 vPx;
in vec2 vQ;
in vec3 vFold;
in float vOpen;
flat in vec4 vAccent;
out vec4 fragColor;

const float OVER = .34; // how far a stitch reaches into the row below it, in rows

bool heldAt(vec2 cell) {
    vec3 c = vec3(cell, 1.);
    float a = dot(c, uCellAlong), row = dot(c, uCellRow);
    if (row < -.5 || row > uKnit.y - .5) return true; // the other panel's
    float across = (a + .5) / uKnit.x;
    return row + (mod(row, 2.) < .5 ? across : 1. - across) > uFront;
}
// One leg of a V. q: x 0 at the V's middle .. 1 at its edge, y 0..1 down the row. Returns across, along (-1..1).
vec2 leg(vec2 q, float thin) {
    float l = (q.y - .5) / (.5 + OVER);
    float middle = .50 - .33 * l;
    float width = thin * sqrt(max(1. - l * l * l * l, 0.));
    return vec2((q.x - middle) / max(width, .001), l);
}

void main() {
    vec2 inside = min(vPx - uBox.xy, uBox.xy + uBox.zw - vPx);
    float edge = min(inside.x, inside.y);
    float torn = vQ.y * length(uDown);
    if (uTear.z > 0.) edge = min(edge, torn);
    if (uShade == 1) {
        float soft = .022 * sizeOf();
        if (edge > 2.2 * soft && vQ.y * uKnit.y > uFront + 3.) discard;
        float front = (vQ.y - (uFront + .4) / uKnit.y) * length(uDown);
        float d = uFront > 0. ? min(edge, front) : edge;
        fragColor = vec4(0., 0., 0., .34 * uAlpha * smoothstep(-soft, soft, d) * smoothstep(0., .14, uProgress));
        return;
    }
    float rim = sat(edge + .5);
    if (rim <= 0.) discard;
    vec2 uv = clamp(pxToUv(vPx), vec2(0.), vec2(1.));
    vec4 flatPage = windowColor(uv);
    // It turns to wool from the catch outward.
    float knit = smoothstep(0., .07, uProgress - .010 - .045 * length(vPx - uCatch) / sizeOf());
    if (knit <= 0.) { fragColor = flatPage * rim; return; }

    vec2 grid = uv * uFabric;
    vec2 cell = min(floor(grid), uFabric - 1.);
    vec2 f = grid - cell;
    float x = 2. * f.x - 1.;
    vec2 q = vec2(abs(x), f.y);
    float thin = mix(.485, .37, vOpen);
    // The row above lies over the top of this one; the row below only shows once this one is gone.
    vec2 hit = vec2(9.);
    float row = cell.y;
    if (cell.y >= 1. && f.y < OVER && heldAt(cell - vec2(0., 1.))) {
        hit = leg(q + vec2(0., 1.), thin);
        row = cell.y - 1.;
    }
    bool here = heldAt(cell);
    if (abs(hit.x) > 1. && here) {
        hit = leg(q, thin);
        row = cell.y;
    }
    if (abs(hit.x) > 1. && !here && f.y > 1. - OVER && cell.y < uFabric.y - 1. && heldAt(cell + vec2(0., 1.))) {
        hit = leg(q - vec2(0., 1.), thin);
        row = cell.y + 1.;
    }
    bool thread = abs(hit.x) <= 1.;
    if (!thread && !here) discard;

    vec2 size = uBox.zw / uFabric;
    // A thread has one color across its width: take the page along the middle of the leg.
    vec2 spine = uv;
    if (thread) spine.x = mix(uv.x, (cell.x + .5 + .5 * (.50 - .33 * hit.y) * sign(x)) / uFabric.x, .5);
    vec4 page = windowColor(spine);
    vec3 rgb = page.rgb / max(page.a, .001);
    vec3 n = normalize(vec3(-1.5 * vFold.xy, 1.));
    float light = clamp(dot(n, LAMP) / LAMP.z, .35, 1.75);
    light = mix(1., light, .80) * (1. + 2.2 * clamp(vFold.z, -.05, .05));
    vec3 hollow = rgb * (rgb * .52 + .16), yarn;
    float solid = 1.;
    if (thread) {
        vec2 axis = normalize(vec2(-.33 * sign(x) * size.x * .5, (.5 + OVER) * size.y));
        float l = hit.y;
        float turn = sign(x) * (l * (.5 + OVER) * size.y / (.5 * thin * size.x)) * 1.15 + cell.x * 1.7 + row * 2.3;
        vec4 w = wool(rgb, vAccent.rgb, hit.x * -sign(x) * .86, turn, axis, .08, .10);
        yarn = min(w.rgb, 1.) + (1. - min(w.a, 1.)) * hollow;
        // Where a stitch dives under the next one, and where it meets its neighbor, it falls into shade.
        yarn = mix(yarn, yarn * (rgb * .40 + .40), smoothstep(.50, 1., abs(l)));
        yarn *= 1. - (.34 - .14 * dot(rgb, vec3(.333))) * smoothstep(.50, 1., abs(hit.x));
    } else {
        yarn = hollow;
        solid = 1. - .80 * vOpen; // pulled apart, the stitches let the desktop through
    }
    yarn = min(yarn * light, 1.);
    float whole = smoothstep(.15, .6, page.a / max(uAlpha, .001)) * uAlpha;
    vec3 straight = flatPage.rgb / max(flatPage.a, .001);
    float loop = here ? 1. : sat((1. - abs(hit.x)) * .24 * size.x + .4); // open loops along the freed edge
    float alpha = mix(flatPage.a, whole * solid, knit) * rim * loop;
    fragColor = vec4(mix(straight, yarn, knit) * alpha, alpha);
}

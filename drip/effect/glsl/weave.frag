// Knit the window upward. Loops rise loose and open, cinch into stockinette
// and take the colors of the live page before the fibers settle into glass.
#include "weave.glsl"
#include "hb_scanlines.glsl"
in vec2 vPx;
in vec2 vUv;
out vec4 fragColor;

vec4 cloth(vec4 page, float depth, vec3 color) {
    vec2 grid = vUv * uKnit;
    vec2 f = fract(grid);
    float x = 2. * f.x - 1.;
    float newRow = 1. - smoothstep(.0, 3.5, depth);
    // Each leg leans into its partner and tucks under the stitch below.
    // Test the overlap from above first, so the two rows actually interlock.
    vec2 hit = vec2(9.);
    for (int i = -1; i <= 0; ++i) {
        float l = (f.y - float(i) - .5) / .83;
        float width = (.49 - .17 * newRow) * sqrt(max(0., 1. - l*l*l*l));
        float d = (abs(x) - (.50 - .34 * l)) / max(.001, width);
        if (abs(d) < 1. && abs(l) < 1.) { hit = vec2(d, l); break; }
    }
    vec3 ink = page.rgb / max(page.a, .001);
    vec3 yarn = mix(ink, color, .76 * newRow + .12);
    vec3 rgb = yarn * (.16 + .36 * yarn);
    float coverage = 1. - newRow;
    if (abs(hit.x) <= 1.) {
        vec2 axis = normalize(vec2(-.21 * sign(x), .83));
        rgb = fiber(yarn, color, -hit.x * sign(x), axis, hit.y * 3.1, .70 * hit.y);
        rgb *= 1. - .52 * smoothstep(.51, 1., abs(hit.y));
        coverage = 1.;
    }
    float a = smoothstep(.02, .65, page.a) * coverage;
    return vec4(rgb * a, a);
}

void main() {
    vec2 uv = clamp(vUv, 0., 1.);
    float y = hem(uv.x);
    float rows = (uv.y - y) * uKnit.y;
    float settled = max(smoothstep(.82, .975, uProgress), smoothstep(.08, .39, uv.y - y));
    vec4 page = canvasColor(vUv);
    // The compositor hands us a separate red-channel blur mask. No light
    // or thread may leak into the frost, including outside rounded corners.
    if (uMatte == 1) {
        fragColor = vec4(vec3(page.r * settled), 1.);
        return;
    }
    if (settled >= 1.) { fragColor = page; return; }
    if (rows < -3.) { fragColor = vec4(0.); return; }

    float x = vUv.x * uKnit.x;
    float depth = rows - .18 * cos(TAU * x);
    vec3 color = dye(uv.x);
    vec4 fabric = vec4(0.);
    if (depth > -.1 && all(equal(uv, vUv)))
        fabric = cloth(page, depth, color) * smoothstep(-.1, .18, depth) * smoothstep(.035, .09, uProgress);
    fragColor = mix(fabric, page, settled);

    // The live row is a chain of open loops. As the ends pass, each
    // stitch draws up tall, rocks forward, then locks into the fabric.
    vec2 size = stitchSize();
    float pitch = min(size.y, size.x / 1.22);
    float height = (vUv.y - y) * uBox.w / pitch;
    if (abs(height) > 3.) return;
    float edge = min(vUv.x, 1. - vUv.x) * uKnit.x;
    float live = tension() * smoothstep(-.12, .16, edge);
    if (live <= 0.) return;
    float scan = hb_scan_tint(hb_scanline(vPx.y, uScale), .4 * uScanlines);
    vec3 light = vec3(0.);
    float pull = 0.;
    for (int i = 0; i < 2; ++i) {
        float point = shuttle(i == 0 ? 1. : -1.);
        vec2 q = (vPx - uvToPx(vec2(point, hem(point)))) / pitch;
        pull += exp(-.07 * q.x * q.x);
        float hot = exp(-2.2 * dot(q, q));
        light += dye(point) * (hot + .50 * exp(-.42 * dot(q, q))) + vec3(hot);
    }
    float rock = sin(TAU * (uv.x * 3. - uProgress * 2. + uSeed));
    float h = height + .1 + .09 * rock + .31 * pull;
    float column = fract(x + .10 * h * rock) - .5;
    float side = column > 0. ? 1. : -1.;
    // Top and bottom turns are circular in stitch space, joined by two legs.
    bool upper = h < 0.;
    vec2 q = vec2((abs(column) - (upper ? 0. : .5)) * 1.22, h - clamp(h, -.29, .29));
    float d = (length(q) - .305) * (upper ? 1. : -1.);
    vec2 axis = normalize(vec2(-q.y, q.x * side) + vec2(0., .0001)) * (upper ? 1. : -1.);
    float strand = 1. - smoothstep(.165, .165 + 1. / pitch, abs(d));
    vec3 wool = fiber(color, color, -side * clamp(d / .20, -1., 1.), axis,
                      h * 4. + floor(x) * 2., .2 * h);
    wool *= 1. - .5 * smoothstep(.0, .65, h);
    fragColor = mix(fragColor, vec4(wool, 1.), strand * live);
    light += color * .19 * exp(-3. * abs(d) - .75 * abs(height));
    fragColor.rgb += scan * live * light;
}

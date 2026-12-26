// The part still knitted, as a grid that bends. One instance is one strip of it.
#include "knit_layout.glsl"
#include "unravel_accent.glsl"
uniform ivec2 uGrid;   // steps along, strips
uniform vec4  uEdge;   // how far the grid reaches past the panel: pulled side, first row, far side, last row (px)
uniform int   uShade;  // 1: only the shadow it casts
out vec2 vPx;          // where this point of the page was
out vec2 vQ;
out vec3 vFold;        // slope of the cloth on screen, height in sizes
out float vOpen;       // how far the stitches are pulled apart here
flat out vec4 vAccent; // w: how light the page is
void main() {
    vec2 g = vec2(float(gl_VertexID / 2) / float(uGrid.x), float(gl_InstanceID + gl_VertexID % 2) / float(uGrid.y));
    vec2 reach = vec2(length(uAlong), length(uDown));
    vec2 lo = -uEdge.xy / reach, hi = 1. + uEdge.zw / reach;
    lo.y = max(lo.y, (floor(uFront) - .7) / uKnit.y);
    vec2 q = mix(lo, hi, g);
    vec3 at = clothAt(q);
    const float E = .012;
    vec2 e = E * reach;
    float zx = foldAt(q + vec2(E, 0.)) - at.z, zy = foldAt(q + vec2(0., E)) - at.z;
    vFold = vec3(normalize(uAlong) * zx / e.x + normalize(uDown) * zy / e.y, at.z / sizeOf());
    float deep = max(q.y - uFront / uKnit.y, 0.) * reach.y / sizeOf();
    vOpen = smoothstep(.03, .16, uProgress) * exp(-deep / .085);
    vPx = flatAt(q);
    vQ = q;
    float lightness = 0.;
    vAccent = uShade == 1 ? vec4(0.) : vec4(pageAccent(lightness), 0.);
    vAccent.w = lightness;
    if (uShade == 1) at.xy += vec2(.55, 1.) * sizeOf() * .016 * smoothstep(0., .16, uProgress) + vec2(.2, .4) * max(at.z, 0.);
    gl_Position = vec4(pxToClip(at.xy), 0., 1.);
}

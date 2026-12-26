// pour_light.vert - the sheet as a mesh of light. A patch squeezed small is bright, and where the sheet folds over
// itself the patches add up: the bright lines are real folds, like the ones on the floor of a pool.
// Drawn once for the window's picture (uColors = 0) and once per color of light for the folds.
#include "pour_sheet.glsl"
uniform highp sampler2D uSheet, uArrived;
uniform vec4 uTarget;  // what the target covers, fb px: corner, size; or nothing: the screen
uniform int  uColors;
out vec2 vUv;          // window uv
out vec2 vFrom;        // fb px
out float vSqueeze;    // how much smaller this patch became; it passes through 0 at a fold
out float vLit;
flat out float vShade; // -0.5 the red end .. 0.5 the pale end

vec2 land(ivec2 at) {
    vec4 s = texelFetch(uSheet, clamp(at, ivec2(0), ivec2(uGrid)), 0);
    return s.xy + s.zw * vShade;
}

void main() {
    int cells = int(uGrid.x), row = gl_InstanceID % int(uGrid.y);
    ivec2 at = ivec2(min(gl_VertexID >> 1, cells), row + (gl_VertexID & 1));
    vShade = uColors == 0 ? 0.0 : (float(gl_InstanceID / int(uGrid.y)) + 0.5) / float(uColors) - 0.5;
    vec2 cell = uArea.zw * uBox.zw / uGrid;
    ivec2 r = ivec2(at.x < cells ? 1 : 0, at.y < int(uGrid.y) ? 1 : 0), l = ivec2(at.x > 0 ? 1 : 0, at.y > 0 ? 1 : 0);
    vec2 dx = (land(at + ivec2(r.x, 0)) - land(at - ivec2(l.x, 0))) / (float(r.x + l.x) * cell.x);
    vec2 dy = (land(at + ivec2(0, r.y)) - land(at - ivec2(0, l.y))) / (float(r.y + l.y) * cell.y);
    vSqueeze = dx.x * dy.y - dx.y * dy.x;
    vec2 px = pourPlace(vec2(at));
    vUv = pxToUv(px);
    vFrom = px;
    vLit = texelFetch(uArrived, at, 0).r;
    gl_Position = vec4(uTarget.z > 0.0 ? (land(at) - uTarget.xy) / uTarget.zw * 2.0 - 1.0 : pxToClip(land(at)), 0.0, 1.0);
    // What has settled gives off no light, and where none has arrived there is nothing yet: behind the far plane with it.
    if (uColors > 0 ? vLit <= 0.0 || vLit > 0.985 : vLit < 0.20) gl_Position.z = 2.0;
    // Every color lies a fraction of a pixel aside, which rounds off the edges of the folds.
    if (uColors > 0) gl_Position.xy += (fract(vec2(0.7549, 0.5698) * float(gl_InstanceID / int(uGrid.y)) + 0.5) - 0.5) * 4.4 / uTarget.zw;
}

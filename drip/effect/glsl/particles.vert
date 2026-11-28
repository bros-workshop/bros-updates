// particles.vert - stateless instanced particles (owner: particles pass author).
// Every particle's state is a pure function of (gl_InstanceID, uSeed, uProgress, uTime); nothing is
// stored between frames. uKind selects embers/sparks (0) or ash flakes (1).
layout(location = 0) in vec2 aCorner;  // (0,0) (1,0) (0,1) (1,1)

#include "particles_common.glsl"
#include "particles_embers.glsl"
#include "particles_flakes.glsl"

out vec2 vLocal;
flat out vec4 vA;
flat out vec4 vB;
flat out vec4 vC;

void main() {
    vec2 corner = aCorner * 2.0 - 1.0;
    vec2 pos = vec2(0.0), local = vec2(0.0);
    vec4 A = vec4(0.0), B = vec4(0.0), C = vec4(0.0);
    bool ok;
    if (uKind == 0) ok = emberVertex(gl_InstanceID, corner, pos, local, A, B, C);
    else ok = flakeVertex(gl_InstanceID, corner, pos, local, A, B, C);
    vLocal = local;
    vA = A;
    vB = B;
    vC = C;
    // dead / unborn particles collapse to a degenerate quad outside clip space: no fragments
    gl_Position = ok ? vec4(pxToClip(pos), 0.0, 1.0) : vec4(-4.0, -4.0, 0.0, 1.0);
}

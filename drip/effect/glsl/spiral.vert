#include "fx_common.glsl"
// lowbias32 by Chris Wellons (Unlicense), scoped to the Spiral renderer.
uint spiralHash(uint key) {
    key ^= key >> 16u;
    key *= 0x7feb352du;
    key ^= key >> 15u;
    key *= 0x846ca68bu;
    return key ^ (key >> 16u);
}

vec3 spiralNoise(float position) {
    uint word = floatBitsToUint(position);
    uint key = (word << 1u) == 0u ? 0u : word;
    return vec3(spiralHash(key + 0x9e3779b9u) >> 8u,
                spiralHash(key + 0x3c6ef372u) >> 8u,
                spiralHash(key + 0xdaa66d2bu) >> 8u) * (1.0 / 16777216.0);
}

layout(location=0) in vec2 aSeat;
layout(location=1) in vec2 aOffset;
layout(location=2) in vec2 aEdgeRadius;
uniform ivec2 uTiles;
flat out vec2 vSeat;
flat out vec4 vGlass;
out vec2 vSource,vPx,vNormal;
out float vEdge;
void main() {
    vec2 tile=vec2(gl_InstanceID%uTiles.x,gl_InstanceID/uTiles.x);
    vec2 grid=20.*vec2(uTiles);
    vSeat=(tile*20.+aSeat)/grid;
    vec3 h=spiralNoise(dot(tile*20.+aSeat,vec2(.712,.991))+uSeed);
    vSource=vSeat+aOffset/grid;
    vEdge=aEdgeRadius.x;
    vec2 fromCenter=(vSeat-.5)*uBox.zw;
    float distanceToCenter=length(fromCenter);
    float radius=distanceToCenter/length(.5*uBox.zw);
    // The leading arm turns at a constant rate with radius. A continuous
    // angular delay seats the trailing beads without a seam at the angle wrap.
    float angle=TAU*1.22*radius-1.8;
    vec2 direction=vec2(cos(angle),sin(angle));
    float lag=.5-.5*dot(fromCenter/max(distanceToCenter,.001),direction);
    float wave=.012+.365*radius+.276*lag*smoothstep(0.,.16,radius)+.007*h.x;
    float age=sat((uProgress-wave)/.187);
    float loose=1.-smoothstep(0.,.68,age);
    float seated=smoothstep(.50,1.,age);
    float gathering=smoothstep(.04,.68,age);
    vec2 flow=vec2(sin(vSeat.y*5.+uSeed*5.),cos(vSeat.x*5.+uSeed*6.));
    vec2 drift=(vSeat-.5)*(.14+.13*h.x)+(h.xy-.5)*.095+.023*flow;
    vec2 bend=vec2(-drift.y,drift.x)*.27*age;
    vec2 moved=(drift+bend)*loose;
    float depth=.32+.66*h.z;
    float roundness=1.-smoothstep(.36,.83,age);
    vec2 disc=aOffset/max(length(aOffset),.00001)*aEdgeRadius.y*1.36;
    vec2 outline=mix(aOffset,disc,roundness);
    vNormal=outline/aEdgeRadius.y;
    vPx=uvToPx(vSeat+moved+outline/grid*mix(1.,depth,loose));
    float visibility=smoothstep(0.,.15+.065*h.y,uProgress);
    // Polish the wake locally so the moving band remains the focal point.
    float relief=1.-smoothstep(wave+.16,wave+.34,uProgress);
    vGlass=vec4(seated,visibility,relief,gathering);
    gl_Position=vec4(pxToClip(vPx),0.,1.);
}

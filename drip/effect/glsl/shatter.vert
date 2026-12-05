#include "fx_common.glsl"
layout(location=0) in vec4 aCorners01;
layout(location=1) in vec4 aCorners23;
layout(location=2) in vec4 aTranslation;
layout(location=3) in vec4 aRotation;
layout(location=4) in vec4 aFracture;
layout(location=5) in vec4 aSmear;

uniform float uFractureProgress;
uniform vec2 uImpact, uCamera;
out vec2 vUv, vPlate;
out float vThickness;
flat out vec2 vWallInset;
flat out vec4 vEdgeFacing, vEdgeLight;
flat out vec3 vCapNormal;
flat out float vWorldDepth;
out vec3 vEye;
flat out vec3 vNormal;
flat out vec4 vFracture;
flat out float vOpacity, vSide;
flat out vec2 vSmear;

vec3 rotatePlate(vec3 p) {
    vec3 twice = 2. * cross(aRotation.xyz, p);
    return p + aRotation.w * twice + cross(aRotation.xyz, twice);
}

vec3 toCamera(vec3 p) {
    return vec3(uCamera.y*p.x - uCamera.x*p.z, p.y, uCamera.x*p.x + uCamera.y*p.z);
}

void main() {
    vec2 points[4] = vec2[4](aCorners01.xy, aCorners01.zw, aCorners23.xy, aCorners23.zw);
    vec2 center = (points[0] + points[1] + points[2] + points[3]) * .25;
    int id = gl_VertexID, i = id % 6, edge = id / 6;
    bool side = id < 24, back = id >= 30;
    bool rear = back || (side && (i == 2 || i == 4 || i == 5));
    bool next = i == 1 || i == 2 || i == 4;
    int corner = side ? (edge + int(next)) % 4 : (i == 0 || i == 3) ? 0 : i == 1 ? 1 : i == 5 ? 3 : 2;
    float inset = aFracture.x < 2.5 ? .010*aFracture.w*smoothstep(.09,.23,uFractureProgress) : 0.;
    vUv = mix(points[corner],center,inset);
    vThickness = float(rear);
    vWorldDepth = aTranslation.z;
    vPlate = vec2(float(corner == 1 || corner == 2), float(corner >= 2));

    // Shared vertices form a continuous dimple before nearby plates detach.
    vec2 span = (vUv-uImpact)*uBox.zw;
    float radius = max(.25*min(uBox.z,uBox.w),5.*uScale);
    float press = exp(-3.*dot(span,span)/(radius*radius));
    float contact = ease3(uFractureProgress*30.)*(1.-smoothstep(.049,.100,uFractureProgress));
    float indent = min(29.*uScale,.25*radius)*press*contact*(1.-aFracture.w);
    vec3 local = vec3((vUv-center)*uBox.zw,-(rear ? aFracture.y : 0.));
    vec3 pose = vec3((center-.5)*uBox.zw,0.) + aTranslation.xyz + rotatePlate(local);
    pose += vec3(-.045*contact*press*span,-indent);
    vec3 xyz = toCamera(pose);
    float lens = 1.46*max(uBox.z,uBox.w);
    float w = 1.-xyz.z/lens;
    vEye = vec3(-xyz.xy,lens-xyz.z);
    // No depth test: plates are sorted. A zero depth lets a plate that flies toward the
    // viewer clip only where it passes the camera plane.
    // Homogeneous form of pxToClip(boxCenter()+xy/w): no divide as w nears zero.
    gl_Position = vec4((uProjection*vec3(boxCenter()*w+xyz.xy,w)).xy,0.,w);

    vec3 normal = vec3(0.,0.,back ? -1. : 1.);
    vWallInset = vec2(0.);
    vCapNormal = toCamera(rotatePlate(vec3(0.,0.,1.)));
    vEdgeFacing = vec4(0.);
    vEdgeLight = vec4(0.);
    if (!side) {
        vec3 centerCamera = toCamera(vec3((center-.5)*uBox.zw,0.)+aTranslation.xyz);
        vec3 centerEye = vec3(-centerCamera.xy,lens-centerCamera.z);
        for (int e = 0; e < 4; ++e) {
            vec2 line = (points[(e+1)%4]-points[e])*uBox.zw;
            vec3 wall = toCamera(rotatePlate(vec3(line.y,-line.x,0.)));
            vEdgeFacing[e] = dot(wall,centerEye);
            // How squarely each bevel faces Prism's top-left key light.
            vEdgeLight[e] = dot(normalize(wall.xy+vec2(1e-6)),normalize(vec2(-.49,-.61)));
        }
    }
    if (side) {
        vec2 tangent = (points[(edge+1)%4]-points[edge])*uBox.zw;
        float tangentLength = length(tangent);
        normal = tangentLength > .0001 ? vec3(tangent.y,-tangent.x,0.)/tangentLength : vec3(0.);
        vWallInset = -normal.xy/uBox.zw;
    }
    vNormal = toCamera(rotatePlate(normal));
    vFracture = aFracture;
    vSide = side ? 1. : back ? -1. : 0.;
    vOpacity = aTranslation.w;
    vSmear = aSmear.xy;
}

// Read the theme once per vertex to preserve the opening mask on light and dark pages.
#include "fx_common.glsl"
layout(location=0) in vec2 aCorner;
uniform vec4 uRect;
out vec2 vUv;
flat out float vPaper;
void main() {
    vec2 px=uRect.xy+aCorner*uRect.zw;
    vUv=pxToUv(px);
    float luminance=0.;
    for(int y=0;y<4;y++) for(int x=0;x<4;x++) {
        vec4 c=canvasColor((vec2(x,y)+vec2(.41,.53))*.25);
        luminance+=dot(c.rgb,vec3(.2126,.7152,.0722))/max(c.a,.01);
    }
    vPaper=smoothstep(.26,.52,luminance/16.);
    gl_Position=vec4(pxToClip(px),0,1);
}

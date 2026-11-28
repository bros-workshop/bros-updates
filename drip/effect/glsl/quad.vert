// quad.vert - shared vertex shader for full-rect passes. Draws uRect (fb px x,y,w,h).
layout(location = 0) in vec2 aCorner;  // (0,0) (1,0) (0,1) (1,1)
uniform vec4 uRect;
out vec2 vPx;  // framebuffer pixel position (top-left origin)
out vec2 vUv;  // window-local uv: 0..1 inside the window box, outside for expanded rects

void main() {
    vec2 px = uRect.xy + aCorner * uRect.zw;
    vPx = px;
    vUv = pxToUv(px);
    gl_Position = vec4(pxToClip(px), 0.0, 1.0);
}

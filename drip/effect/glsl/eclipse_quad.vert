// eclipse_quad.vert - one rect of the eclipse (fb px)
layout(location = 0) in vec2 aCorner;
uniform vec4 uRect;
out vec2 vPx;
void main() {
    vPx = uRect.xy + aCorner * uRect.zw;
    gl_Position = vec4(pxToClip(vPx), 0.0, 1.0);
}

// pour_quad.vert - a rectangle in fb px (uRect), or the whole target when it is empty.
layout(location = 0) in vec2 aCorner;
uniform vec4 uRect;
out vec2 vPx;
void main() {
    vPx = uRect.xy + aCorner * uRect.zw;
    gl_Position = vec4(uRect.z > 0.0 ? pxToClip(vPx) : aCorner * 2.0 - 1.0, 0.0, 1.0);
}

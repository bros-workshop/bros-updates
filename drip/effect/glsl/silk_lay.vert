// silk_lay.vert - a rectangle on the screen (fb px), or the whole of what is being drawn into.
layout(location = 0) in vec2 aCorner;
uniform vec4 uRect;
uniform int  uJob;
out vec2 vPx;

void main() {
    vPx = uRect.xy + aCorner * uRect.zw;
    gl_Position = vec4(uJob == 1 ? aCorner * 2.0 - 1.0 : pxToClip(vPx), 0.0, 1.0);
}

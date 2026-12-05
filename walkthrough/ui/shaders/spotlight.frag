#version 440
// The spotlight: darken everything outside one rectangle with a feathered edge, plus a cinematic corner vignette.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 focusRect;   // x, y, w, h in item pixels (w = 0: no hole)
    vec2 res;         // item size in pixels
    float feather;    // px
    float strength;   // darkness outside the hole, 0..1
    float corner;     // extra darkness toward the screen corners, 0..1
    float radius;     // corner radius of the hole, px
    vec4 tint;        // the color of the dark (the deck's background)
};
void main() {
    vec2 p = qt_TexCoord0 * res;
    float a = strength;
    if (focusRect.z > 0.0) {
        vec2 c = focusRect.xy + focusRect.zw * 0.5;
        vec2 h = focusRect.zw * 0.5 - vec2(radius);
        vec2 d = abs(p - c) - h;
        float dist = length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - radius;
        a = smoothstep(0.0, feather, dist) * strength;
    }
    vec2 uv = (qt_TexCoord0 - 0.5) * vec2(1.0, res.y / res.x);
    float v = smoothstep(0.30, 0.78, length(uv) * 1.25) * corner;
    float alpha = clamp(max(a, v), 0.0, 1.0);
    fragColor = vec4(tint.rgb * alpha, alpha) * qt_Opacity;
}

#version 440
// A picture taken apart by color (longboard/tools/color-plates.py). Each plate holds three shares, one per channel.
// Each paint is a matrix: the colors of those three shares, and what they take from the picture behind.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(binding = 1) uniform sampler2D plate0;
layout(binding = 2) uniform sampler2D plate1;
layout(binding = 3) uniform sampler2D plate2;
layout(binding = 4) uniform sampler2D plate3;
layout(binding = 5) uniform sampler2D plate4;
layout(binding = 6) uniform sampler2D plate5;
layout(binding = 7) uniform sampler2D plate6;
layout(binding = 8) uniform sampler2D plate7;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 part;
    mat4 paint0;
    mat4 paint1;
    mat4 paint2;
    mat4 paint3;
    mat4 paint4;
    mat4 paint5;
    mat4 paint6;
    mat4 paint7;
};

void main() {
    vec2 at = part.xy + qt_TexCoord0 * part.zw;
    vec4 c = paint0 * vec4(texture(plate0, at).rgb, 1.0) + paint1 * vec4(texture(plate1, at).rgb, 0.0)
        + paint2 * vec4(texture(plate2, at).rgb, 0.0) + paint3 * vec4(texture(plate3, at).rgb, 0.0)
        + paint4 * vec4(texture(plate4, at).rgb, 0.0) + paint5 * vec4(texture(plate5, at).rgb, 0.0)
        + paint6 * vec4(texture(plate6, at).rgb, 0.0) + paint7 * vec4(texture(plate7, at).rgb, 0.0);
    c = clamp(c, 0.0, 1.0);
    fragColor = vec4(min(c.rgb, vec3(c.a)), c.a) * qt_Opacity;
}

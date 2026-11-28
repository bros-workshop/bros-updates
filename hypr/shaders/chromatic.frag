#version 300 es
// Chromatic aberration: red and blue split apart toward the screen edges, center stays sharp.
// Toggle with SUPER + ALT + S. Not color-accurate on purpose.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
out vec4 fragColor;

void main() {
    vec2 uv = v_texcoord;
    vec2 fromCenter = uv - 0.5;
    float strength = 0.006 * dot(fromCenter, fromCenter) * 4.0;
    vec2 offset = fromCenter * strength;
    float r = texture(tex, uv + offset).r;
    float g = texture(tex, uv).g;
    float b = texture(tex, uv - offset).b;
    float a = texture(tex, uv).a;
    fragColor = vec4(r, g, b, a);
}

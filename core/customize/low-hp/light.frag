#version 440
// Made by core/tools/low-hp-shader.py from the desktop shell's own shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 u_size;
    vec2 u_origin;
    vec2 u_screen;
    float u_scale;
    float u_head;
    float u_glow;
    float u_bloom;
    vec3 u_charge;
};
float hash(vec2 p) {
    vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}

void main() {
    vec2 p = (qt_TexCoord0 * u_size) + u_origin;
    float side = min(p.x, u_screen.x - p.x), up = u_screen.y - p.y;
    float d = min(side, min(up, p.y));

    // Along the bottom, up the side and along the top, with no seam in the corners.
    float total = u_screen.x + u_screen.y;
    float way = 0.5 * u_screen.x + up + side * (2.0 * up / u_screen.y - 1.0);
    float rel = way / total - u_head * 1.04;
    float band = rel > 0.0 ? exp(-rel * rel / 0.0060) : mix(exp(-rel * rel / 0.030), exp(rel / 0.42), 0.42);

    // Deeper where the light is, thinner in its wake, and nothing at all where the strip ends.
    float in_ = (exp(-d / mix(15.0, 30.0, band)) * 0.66 + exp(-d / 3.0) * 0.30) * (1.0 - smoothstep(70.0, 120.0, d));
    float g = band * in_ * u_glow;
    vec3 c = mix(u_charge, vec3(0.86, 1.0, 0.90), exp(-d / 3.5) * band * 0.55);

    vec2 q = vec2((p.x - 0.5 * u_screen.x) / (0.21 * u_screen.x), p.y / 56.0);
    float near = exp(-dot(q, q)) * (1.0 - smoothstep(70.0, 120.0, p.y));
    float b = near * u_bloom * 0.72;
    vec3 warm = mix(vec3(1.0, 0.76, 0.38), vec3(1.0, 0.95, 0.82), near * near * near);
    float a = g + b * (1.0 - g);
    vec3 lit = c * g * (1.0 - b) + warm * b;

    // Under one level of noise, so the long soft falloff never shows bands.
    float n = (hash(floor(p * u_scale)) - 0.5) * 1.6 / 255.0 * step(0.004, a);
    a = clamp(a + n, 0.0, 1.0);
    fragColor = vec4(clamp(lit + n, vec3(0.0), vec3(a)), a) * qt_Opacity;
}

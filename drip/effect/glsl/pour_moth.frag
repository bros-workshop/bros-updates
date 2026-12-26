// pour_moth.frag - wings of folded light: bright at the margin, on the pleats and round the eye in each wing.
uniform vec3 uGlow[3];
in vec2 vWing;
flat in vec3 vLife;
out vec4 fragColor;

float near(float x, float w) { x /= w; return exp(-x * x); }

void main() {
    // Half a moth, seen as it is held: the far wing is a little shorter, so it hangs in space and not on the glass.
    float lean = vWing.x < 0.0 ? 1.0 : 0.86;
    vec2 q = vec2(abs(vWing.x) / lean, vWing.y), r = q - vec2(0.03, 0.08);
    float a = atan(r.y, max(r.x, 1e-3)), d = length(r), light = 0.0, haze = 0.0;
    for (int k = 0; k < 2; ++k) {
        float c = k == 0 ? cos((a - 0.40) * 1.95) : cos((a + 0.74) * 1.90), on = smoothstep(0.02, 0.10, c);
        float edge = k == 0 ? 1.04 * pow(max(c, 0.001), 0.62) : 0.62 * pow(max(c, 0.001), 0.60) + 0.36 * near(a + 1.18, 0.12);
        edge *= 1.0 + 0.035 * sin(a * (k == 0 ? 17.0 : 14.0) + 1.3 * vLife.z);
        float u = d / max(edge, 0.05), inside = smoothstep(1.05, 0.93, u) * on, veins = k == 0 ? 25.0 : 22.0;
        float pleat = pow(0.5 + 0.5 * cos(a * veins + 1.5 * u * u), 7.0), scallop = 0.90 + 0.05 * cos(a * veins + 1.5);
        vec2 eye = d * vec2(cos(a), sin(a)) - vec2(0.50, 0.22);
        float ring = k == 0 ? length(eye * vec2(1.0, 1.25)) : 9.0;
        light += inside * (0.07 + 1.15 * near(u - scallop, 0.05) + 0.75 * pleat * u * u + 0.30 * near(u - 0.64, 0.05)) * smoothstep(0.04, 0.07, ring) + inside * 0.8 * near(ring - 0.075, 0.02);
        haze += on * exp(-7.0 * max(u - 0.92, 0.0)) * smoothstep(0.1, 0.8, u);
    }
    float x = q.x * vLife.x; // the body does not fold with the wings
    light += 1.3 * near(x, 0.040 * (1.1 - 0.7 * abs(q.y))) * smoothstep(-0.34, -0.12, q.y) * smoothstep(0.32, 0.20, q.y);
    light += 0.6 * near(x - 0.05 - 0.50 * (q.y - 0.26), 0.014) * smoothstep(0.24, 0.30, q.y) * smoothstep(0.66, 0.50, q.y);
    light = (light + 0.16 * haze) * vLife.y * smoothstep(1.0, 0.86, max(abs(vWing.x) / 1.12, abs(vWing.y) / 1.18));
    vec3 c = mix(uGlow[1], 0.35 * uGlow[1] + 0.65 * uGlow[2], smoothstep(0.7, 1.5, light)) * light;
    fragColor = vec4(pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)), 0.0);
}

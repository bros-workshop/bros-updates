// pour_legs.frag - the bead is a small lens with its light at the bottom; the line thins out upward.
uniform vec3 uGlow[3];
in vec2 vAt;
flat in vec3 vRun;
out vec4 fragColor;

void main() {
    float up = vAt.y / vRun.y, d = length(vec2(vAt.x, up * 0.86));
    float bead = smoothstep(1.35, 0.9, d) * (0.18 + 0.75 * smoothstep(0.2, 1.1, d) * (0.5 - 0.5 * up)) + 0.9 * exp(-9.0 * dot(vec2(vAt.x + 0.35, up - 0.4), vec2(vAt.x + 0.35, up - 0.4)));
    float line = exp(-3.2 * vAt.x * vAt.x * (1.0 + up * 0.03)) * smoothstep(0.0, 1.0, up) * (1.0 - vAt.y / max(vRun.x + 2.0 * vRun.y, 1.0)) * 0.46;
    float light = (bead + line) * vRun.z;
    fragColor = vec4(pow(clamp(mix(uGlow[1], uGlow[2], 0.45 * min(light, 1.0)) * light, 0.0, 1.0), vec3(1.0 / 2.2)), 0.0);
}

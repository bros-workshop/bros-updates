in vec2 vQ;
flat in vec3 vLight;
flat in int  vStar;
out vec4 fragColor;

void main() {
    float d = dot(vQ, vQ);
    if (d > 1.0) discard;
    if (vStar == 0) {
        fragColor = vec4(vLight * exp(-d * 9.0), 0.0);
        return;
    }
    vec2  a = abs(vQ);
    float ray = exp(-a.y * 46.0) * exp(-a.x * 3.4) + exp(-a.x * 46.0) * exp(-a.y * 3.4);
    float light = 1.1 * exp(-d * 60.0) + 0.7 * ray + 0.30 * exp(-d * 6.0);
    fragColor = vec4((1.0 - exp(-vLight * light * 1.6)) * smoothstep(1.0, 0.55, d), 0.0);
}

// silk_dove.frag - the dove is the same silk: cream, turning to one dye where it catches the light and the other in shadow.
const float PI = 3.14159265;
in vec2 vQ;
in vec3 vP;
flat in int vPart;
uniform vec3 uDyeA, uDyeB;
uniform float uSince;
out vec4 fragColor;

void main() {
    vec3  n = normalize(cross(dFdx(vP), dFdy(vP)) + vec3(0.0, 0.0, 1e-4));
    if (n.z < 0.0) n = -n;
    if (vPart == 3) n = normalize(vec3((vQ.y - 0.5) * 1.7, -0.25, 1.0));
    float lit = clamp(dot(n, normalize(vec3(0.55, -0.60, 0.62))), 0.0, 1.0);
    vec3  cream = vec3(1.0, 0.93, 0.80);
    vec3  c = cream * (0.16 + 0.74 * lit * lit);
    c += uDyeB * 0.55 * (1.0 - lit) * (1.0 - lit) + uDyeA * 0.40 * pow(1.0 - n.z, 1.5);
    if (vPart == 1 || vPart == 2) {
        c = mix(c, c * (0.5 * uDyeA + 0.5) + uDyeA * 0.16, smoothstep(0.55, 1.0, vQ.x)); // tips dipped in the warm dye
        c *= 1.0 - 0.28 * smoothstep(0.25, 1.0, vQ.y) * pow(abs(cos(vQ.x * PI * 8.0)), 14.0);
    } else if (vPart == 0) c *= 0.88 - 0.25 * pow(abs(cos(vQ.x * PI * 5.0)), 10.0) * vQ.y;
    else if (vPart == 4) c = uDyeA * 0.8;
    c = pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2));
    vec2  w = max(fwidth(vQ), 1e-4);
    float a = smoothstep(0.0, 1.4 * w.y, vQ.y) * smoothstep(0.0, 1.4 * w.y, 1.0 - vQ.y);
    if (vPart == 0) a = smoothstep(0.0, 1.4 * w.y, 1.0 - vQ.y) * smoothstep(0.0, 1.4 * w.x, vQ.x) * smoothstep(0.0, 1.4 * w.x, 1.0 - vQ.x);
    a *= smoothstep(1.50, 1.25, uSince) * uAlpha;
    fragColor = vec4(c * a, a);
}

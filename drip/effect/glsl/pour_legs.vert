// pour_legs.vert - what runs down the inside of a glass after a pour: a bead of light, and the wet line it leaves.
layout(location = 0) in vec2 aCorner;
uniform float uCount;
out vec2 vAt;              // across the line in its own widths, and px above the bead
flat out vec3 vRun;        // how far the bead has come (px), its radius (px), how bright

void main() {
    vec3 a = hash31(float(gl_InstanceID) * 5.77 + uSeed * 53.0 + 2.3), b = hash31(float(gl_InstanceID) * 9.13 + uSeed * 29.0 + 1.9);
    float start = 0.52 + 0.20 * a.x, t = clamp((uProgress - start) / (0.985 - start), 0.0, 1.0);
    vec2 top = uBox.xy + uBox.zw * vec2((float(gl_InstanceID) + 0.15 + 0.7 * a.y) / uCount, 0.015 + 0.42 * a.z * a.z);
    float ran = uBox.w * (0.10 + 0.24 * b.x) * (1.0 - pow(1.0 - t, 1.6)), r = (3.4 + 2.8 * b.y) * uScale;
    vRun = vec3(ran, r, smoothstep(0.0, 0.12, t) * (1.0 - smoothstep(0.62, 1.0, t)));
    vec2 lo = vec2(-3.0 * r, -3.0 * r), hi = vec2(3.0 * r, ran + 2.0 * r), px = mix(lo, hi, aCorner);
    vAt = vec2(px.x / r, px.y);
    float bent = r * 1.6 * sin(px.y / (17.0 * r) + 6.0 * b.z);
    gl_Position = vec4(pxToClip(top + vec2(px.x + bent, ran - px.y)), 0.0, 1.0);
}

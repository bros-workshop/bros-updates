// fx_star.frag - shading for every instanced star / spark of the drop-ins (additive light, alpha 0):
// a hot gaussian core smeared along the motion (capsule), a soft halo, and screen-aligned diffraction
// spikes (4 + 4 shorter diagonals) for glints.
in vec2 vLocal;
flat in vec4 vA;  // half streak length, core radius, halo radius, spike length
flat in vec4 vB;  // core color * intensity
flat in vec4 vC;  // halo color * intensity
flat in vec4 vD;  // spike intensity, tail brightness, motion axis (x, y)
out vec4 fragColor;

void main() {
    float hl = vA.x, rc = vA.y, rh = vA.z, L = vA.w;
    float t = clamp(vLocal.x, -hl, hl);
    float d = length(vec2(vLocal.x - t, vLocal.y));
    float u = hl > 0.0 ? (t + hl) / (2.0 * hl) : 1.0;  // 0 tail .. 1 head
    float taper = mix(vD.y, 1.0, u * u);
    float rcT = rc * mix(0.6, 1.0, u);
    float core = exp(-(d * d) / (rcT * rcT));
    float h = max(1.0 - d / rh, 0.0);
    float k = d / (0.22 * rh);
    float halo = h * h / (1.0 + k * k);
    vec3 col = (vB.rgb * core + vC.rgb * halo) * taper;
    if (vD.x > 0.001 && L > 0.5) {
        // spikes around the head, in screen axes
        vec2 ax = vD.zw;
        vec2 rel = vec2(vLocal.x - hl, vLocal.y);
        vec2 sp = ax * rel.x + vec2(-ax.y, ax.x) * rel.y;
        vec2 a = abs(sp);
        float w = 0.5 * rc + 0.25;
        float s = exp(-a.y / w) * exp(-a.x / L) + exp(-a.x / w) * exp(-a.y / L);
        vec2 e = abs(vec2(sp.x + sp.y, sp.x - sp.y)) * 0.70710678;
        s += 0.3 * (exp(-e.y / w) * exp(-e.x / (0.4 * L)) + exp(-e.x / w) * exp(-e.y / (0.4 * L)));
        col += mix(vC.rgb * 2.2, vB.rgb, 0.5) * s * vD.x * 0.6;
    }
    fragColor = vec4(col, 0.0);
}

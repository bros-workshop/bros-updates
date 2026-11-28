// particles.frag - shading for embers/sparks (additive light) and ash flakes (premultiplied).
// Owner: particles pass author.
#include "particles_common.glsl"

in vec2 vLocal;
flat in vec4 vA;
flat in vec4 vB;
flat in vec4 vC;
out vec4 fragColor;

// Ember / spark: a hot gaussian core + soft compact halo, smeared along its motion (capsule).
vec4 emberShade() {
    float hl = vA.x, rc = vA.y, rh = vA.z;
    float t = clamp(vLocal.x, -hl, hl);
    float d = length(vec2(vLocal.x - t, vLocal.y));
    float u = hl > 0.0 ? (t + hl) / (2.0 * hl) : 1.0;  // 0 at the tail, 1 at the head
    float taper = mix(vA.w, 1.0, u * u);
    float rcT = rc * mix(0.55, 1.0, u);
    float core = exp(-(d * d) / (rcT * rcT));
    // bloom-like halo: soft inverse-square body, windowed to reach 0 at the quad edge
    float h = max(1.0 - d / rh, 0.0);
    float k = d / (0.22 * rh);
    float halo = h * h / (1.0 + k * k);
    return vec4((vB.rgb * core + vC.rgb * halo) * taper, 0.0);
}

// Ash flake: angular torn shard, window pixels -> scorch -> char -> gray ash, with a thin broken
// burning rim that crawls along the edge, and a little light spilling outside it.
vec4 flakeShade() {
    vec2 q = vLocal;
    float r0 = vA.z;
    vec2 sh = vB.xy;
    // irregular convex shard: intersection of 6 half-planes at jittered angles/distances
    float sd = -1e9;
    for (int k = 0; k < 6; k++) {
        float fk = float(k);
        float ang = (fk + 0.75 * fract(sh.x * (0.37 + 0.11 * fk) + sh.y * 0.23)) * 1.0471976;
        float dist = r0 * (0.5 + 0.45 * fract(sh.y * (0.71 + 0.13 * fk) + sh.x * 0.17));
        sd = max(sd, dot(q, vec2(cos(ang), sin(ang))) - dist);
    }
    // torn, fibrous edge (small next to the straight breaks of the shard)
    float n = gnoise(q / r0 * 3.0 + sh);
    sd += r0 * 0.06 * n + (0.9 * uScale) * gnoise(q / (2.2 * uScale) + sh.yx);
    // burning eats the shard from the rim inward, unevenly (holes open up)
    float e = sd + vA.w * r0 * (0.75 + 0.6 * (0.5 + 0.5 * gnoise(q / r0 * 1.9 + sh.yx * 2.1)));
    float aa = max(fwidth(e), 0.3);
    float mask = 1.0 - smoothstep(-aa, aa, e);
    if (mask < 0.002) discard;

    vec4 wc = windowColor(vA.xy + q / uBox.zw);
    vec3 base = wc.a > 0.004 ? wc.rgb / wc.a : vec3(0.0);
    float inside = smoothstep(0.02, 0.2, wc.a);  // shard parts beyond the window edge don't exist

    float back = step(vB.z, 0.0);  // flipped over: we see the charred back
    float edgeChar = 1.0 - smoothstep(0.0, 0.5 * r0, -e);
    float ch = clamp(max(vB.w, back) + edgeChar, 0.0, 1.0);
    vec3 scorch = base * fireTint(vec3(0.55, 0.36, 0.2));
    vec3 charC = vec3(0.06, 0.045, 0.038) * (0.8 + 0.4 * n);
    vec3 col = mix(base, scorch, smoothstep(0.0, 0.4, ch));
    col = mix(col, charC, smoothstep(0.3, 0.85, ch));
    vec3 ashC = vec3(0.36, 0.345, 0.33) * (0.75 + 0.5 * (0.5 + 0.5 * n));
    col = mix(col, ashC, vC.z * (0.55 + 0.45 * smoothstep(0.0, 0.3 * r0, -e)));
    col *= 0.55 + 0.45 * abs(vB.z);  // edge-on catches less light

    float alpha = mask * inside * vC.w * mix(wc.a, 1.0, ch);
    // the burning rim: thin, broken into glowing stretches that crawl along the edge
    float rimW = 0.04 * r0 + 1.1 * uScale;
    float crawl = gnoise(q / (7.0 * uScale) + sh * 0.7 + vec2(0.0, uTime * 3.0));
    float seg = smoothstep(-0.3, 0.5, crawl);
    float rim = mask * exp(-max(-e, 0.0) / rimW) * (0.12 + 0.88 * seg);
    // smoldering specks in the char that wink out as it cools
    float spk = smoothstep(0.5, 0.85, gnoise(q / (3.0 * uScale) + sh.yx * 3.0 + vec2(uTime * 1.5, 0.0)));
    float smolder = mask * spk * (1.0 - vC.z) * 0.6;
#if DRIP_FIRE == 3
    gFireHue = vA.x * 0.55 + vA.y * 0.25 + uTime * 0.12 + uSeed;
#endif
    vec3 glow = blackbody(vC.y + 0.1 * seg) * vC.x * (rim + smolder) * inside * vC.w;
    return vec4(col * alpha + glow, alpha);
}

void main() {
    fragColor = uKind == 0 ? emberShade() : flakeShade();
}

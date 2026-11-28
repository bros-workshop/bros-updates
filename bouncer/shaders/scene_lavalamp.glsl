// scene: lavalamp
// kind: ambient
// fps: 20
// scale: 0.32 0.4 0.6
// title: dark viscous fluid with glowing blobs that merge and split
// SPDX-License-Identifier: MIT
//
// Seven metaballs rise, sink and drift through dark liquid, merging and splitting. The surface where the
// field crosses 1 is shaded like soft wax: a glow from inside in the blob's deck color, a specular sheen
// from the field's slope, and a dim halo in the liquid around it. Fine grain from the composite.

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 90.0;
    float asp = u_res.x / u_res.y;
    vec2 p = (fc / u_res * 2.0 - 1.0) * vec2(asp, 1.0);
    float f = 0.0;
    vec2 g = vec2(0.0);
    vec3 cw = vec3(0.0);
    float wsum = 0.0;
    for (int i = 0; i < 9; i++) {
        float fi = float(i);
        float sp = 0.05 + 0.025 * hash11(fi + 1.7);
        // rise and sink with slow easing at the ends, sway sideways; neighbors meet and part
        float ph = sin(t * sp + fi * 1.9);
        vec2 c = vec2((fi - 4.0) * 0.27 * asp / 1.8 + 0.3 * sin(t * (0.06 + fi * 0.011) + fi), ph * 0.8);
        float r = 0.24 + 0.09 * sin(t * 0.05 + fi * 2.3);
        vec2 d = p - c;
        float q = r * r / (dot(d, d) + 1e-4);
        f += q;
        g += -2.0 * d * q * q / (r * r);
        vec3 col = rainbow(fi / 9.0 + t * 0.005);
        cw += col * q;
        wsum += q;
    }
    vec3 hue = cw / max(wsum, 1e-4);
    hue = max(mix(vec3(dot(hue, vec3(0.333))), hue, 1.35), 0.0);  // merged blobs stay saturated
    float inside = smoothstep(0.85, 1.15, f);
    vec3 n = normalize(vec3(-g * 0.06, 1.0));
    vec3 L = normalize(vec3(-0.3, 0.6, 0.75));
    float spec = pow(max(dot(reflect(-L, n), vec3(0.0, 0.0, 1.0)), 0.0), 18.0);
    float core = smoothstep(1.0, 6.0, f);
    vec3 col = u_bg * 0.3 + vec3(0.01, 0.008, 0.014);
    col += hue * 0.10 * smoothstep(0.25, 1.0, f) * (1.0 - inside);            // the halo in the liquid
    // wax: brighter towards the middle (lit from inside), darker rim where the surface turns away
    float rimdark = smoothstep(0.0, 0.5, 1.0 - n.z);
    col = mix(col, hue * (0.22 + 0.6 * core) * (1.0 - 0.45 * rimdark), inside);
    col += vec3(1.0, 0.95, 0.9) * spec * inside * 0.18;
    // the viscous liquid itself: slow, faint marbling
    col += hue * 0.015 * fbm(p * 2.0 + vec2(0.0, t * 0.02), 3) * (1.0 - inside);
    col *= (1.0 + 0.4 * u_energy) * mix(vec3(1.0), vec3(1.25, 0.5, 0.5), u_alarm * 0.6);
    return aces(col * 0.85) * smoothstep(0.0, 1.0, u_intro);
}

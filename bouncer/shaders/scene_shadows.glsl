// scene: shadows
// kind: ambient
// fps: 20
// scale: 0.3 0.38 0.55
// title: slow swirling smoke pierced by thin neon god rays
// SPDX-License-Identifier: MIT
//
// Dark smoke turning over itself; a few thin neon beams in the deck's colors cut down through it from
// above. The beams light the smoke they pass through (so its swirls show inside them), break into uneven
// shafts where it is thick, and everything else stays in shadow. Cheap: no march, the occlusion is noise
// along each beam's angle.

float smoke(vec2 p, float t, int oct) {
    vec2 w = vec2(fbm(p * 0.8 + vec2(t * 0.02, 0.0), 2), fbm(p * 0.8 + vec2(5.2, -t * 0.017), 2));
    return fbm(p * 1.4 + w * 1.6 + vec2(0.0, t * 0.015), oct);
}

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 80.0;
    vec2 p = (fc - 0.5 * u_res) / u_res.y;
    float s = smoke(p + u_pointer * 0.03, t, u_quality == 0 ? 3 : 4);
    float dens = smoothstep(0.25, 0.85, s);
    vec3 col = u_bg * 0.28 + vec3(0.016, 0.017, 0.024) * dens;
    for (int k = 0; k < 3; k++) {
        float fk = float(k);
        vec2 src = vec2(-0.75 + 0.75 * fk + 0.22 * sin(t * (0.029 + fk * 0.007) + fk * 2.0), 0.8);
        vec2 d = p - src;
        float ang = atan(d.x, -d.y);
        float dir = 0.2 * sin(t * (0.021 + fk * 0.006) + fk * 4.0);
        float a = ang - dir;
        float beam = exp(-a * a * 260.0) + 0.25 * exp(-a * a * 18.0);
        if (beam < 0.01) continue;
        // shafts: thick smoke upstream breaks the beam into uneven streaks (noise along the angle)
        float streak = 0.35 + 0.65 * smoothstep(0.3, 0.8, fbm(vec2(a * 40.0 + fk * 7.0, length(d) * 1.5 - t * 0.05), 2));
        float light = beam * streak * exp(-length(d) * 0.8);
        // the smoke inside the beam scatters it: the swirls light up
        col += rainbow(fk * 0.29 + t * 0.006) * light * (0.25 + 1.6 * dens * dens);
    }
    col *= (1.0 + 0.5 * u_energy) * mix(vec3(1.0), vec3(1.3, 0.5, 0.45), u_alarm * 0.6);
    col *= 1.0 + 0.06 * (hb_scanline(fc.y, u_res.y / 720.0) - 0.5);
    return aces(col * 1.5) * smoothstep(0.0, 1.0, u_intro);
}

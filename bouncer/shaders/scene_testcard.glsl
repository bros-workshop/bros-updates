// scene: testcard
// kind: test
// fps: 30
// scale: 0.5 0.5 1.0
// title: framework test card (orientation, pointer, trail, energy) - not offered to users
// SPDX-License-Identifier: MIT

vec3 scene_color(vec2 fc) {
    vec2 uv = fc / u_res;                       // 0..1, y up
    vec2 p = (fc - 0.5 * u_res) / u_res.y;      // centered, y up, short side = 1
    vec3 c = mix(u_bg, u_bg * 2.0 + 0.02, uv.y);  // lighter at the TOP if the orientation is right
    // the boot ring keyframe: radius 0.10 of the short side, conic rainbow from 12 o'clock clockwise
    float r = length(p), a = atan(p.x, p.y) / TAU;
    float d = abs(r - 0.10);
    c += rainbow(a + u_time * 0.05) * (smoothstep(0.006, 0.0, d) + 0.35 * exp(-d * d / (2.0 * 0.016 * 0.016))) * u_intro;
    // pointer: a cross; trail: dots fading with age
    vec2 pp = vec2(u_pointer.x * u_res.x / u_res.y, u_pointer.y) * 0.5;
    c += u_accent * smoothstep(0.004, 0.0, min(abs(p.x - pp.x), abs(p.y - pp.y))) * step(length(p - pp), 0.05);
    for (int i = 0; i < 16; i++) {
        vec4 t = u_trail[i];
        if (t.z < 0.0) continue;
        vec2 q = vec2(t.x * u_res.x / u_res.y, t.y) * 0.5;
        c += u_accent2 * smoothstep(0.012, 0.0, length(p - q)) * exp(-t.z);
    }
    // energy flashes the frame edge, alarm tints it red; quality = number of bars bottom-left
    c += vec3(0.3, 0.6, 1.0) * u_energy * smoothstep(0.03, 0.0, min(min(uv.x, 1.0 - uv.x), min(uv.y, 1.0 - uv.y)));
    c += vec3(1.0, 0.1, 0.1) * u_alarm * 0.3;
    if (uv.y < 0.05 && uv.x < 0.15) c += step(fract(uv.x * 20.0), 0.6) * step(uv.x * 20.0, float(u_quality + 1)) * 0.5;
    c *= 0.9 + 0.1 * hb_scanline(fc.y, 1.0);
    return c;
}

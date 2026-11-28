// surface_front.glsl - surface-pass helpers that mirror the burn-front internals (owner: surface author).
// burnSources() MUST match the source placement inside igniteTime() in common.glsl.

// Primary ignition point s0 and the optional secondary spot fire s1, in window space
// (x * aspect, y; height = 1, top-left origin). has1 = 0 when there is no secondary fire.
void burnSources(out vec2 s0, out vec2 s1, out float has1) {
    float aspect = boxAspect();
    vec3 ra = hash31(uSeed * 71.31 + 0.17);
    vec3 rb = hash31(uSeed * 29.17 + 3.71);
    s0 = ra.z < 0.5 ? vec2((0.14 + 0.72 * ra.x) * aspect, 0.97)
       : ra.z < 0.75 ? vec2(ra.x < 0.5 ? 0.04 : aspect - 0.04, 0.68 + 0.26 * ra.y)
       : vec2((0.22 + 0.56 * ra.x) * aspect, 0.64 + 0.22 * ra.y);
    s1 = vec2((s0.x < 0.5 * aspect ? 0.60 + 0.32 * rb.x : 0.08 + 0.32 * rb.x) * aspect, 0.42 + 0.5 * rb.y);
    has1 = rb.z < 0.65 ? 1.0 : 0.0;
}

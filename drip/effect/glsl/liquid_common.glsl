// liquid_common.glsl - the liquid's condensing beads (computed per vertex in fx_quad.vert, flat to fragments).
const int LQ_BEADS = 7;

vec3 lqBead(int k) {  // xy: center (fb px), z: start progress
    vec3 h = hash31(uSeed * 53.7 + float(k) * 11.13);
    vec2 c = boxCenter() + (h.xy - 0.5) * uBox.zw * vec2(0.78, 0.72);
    if (k == 0) c = boxCenter() + (h.xy - 0.5) * uBox.zw * 0.2;
    return vec3(c, 0.24 * h.z * float(k) / float(LQ_BEADS - 1));
}
float lqBeadRadius(int k, float p) {
    float m = min(uBox.z, uBox.w);
    float rmax = (0.20 + 0.14 * hash11(uSeed * 7.9 + float(k) * 3.3)) * m;
    return rmax * easeOut((p - lqBead(k).z) / 0.42, 2.2);
}

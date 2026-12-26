// silk_glint.vert - a glint where the silk comes from or goes to (instance 0), and a handful of dust.
uniform vec2  uAt;    // fb px
uniform float uSince; // seconds since it flashed; before that, negative
uniform float uLeft;  // seconds it has
uniform vec3  uDyeA, uDyeB;
out vec2 vQ;
flat out vec3 vLight;
flat out int  vStar;

void main() {
    vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0;
    vec2 at = uAt;
    float size;
    vStar = gl_InstanceID == 0 ? 1 : 0;
    if (vStar == 1) {
        float on = uSince < 0.0 ? smoothstep(-0.16, 0.0, uSince) * 0.8 : exp(-uSince * 7.0);
        size = (70.0 + 110.0 * on) * uScale;
        vLight = mix(vec3(1.0, 0.97, 0.90), uDyeA, 0.10) * on;
        if (on < 0.01) size = 0.0;
    } else {
        vec3  r = hash31(float(gl_InstanceID) * 7.31 + uSeed * 517.0), r2 = hash31(float(gl_InstanceID) * 3.17 + uSeed * 911.0);
        float life = mix(0.30, 1.0, r.z) * min(uLeft, 0.9), u = uSince - 0.02 * r2.z, left = 1.0 - u / life;
        float speed = 90.0 + 620.0 * r.y * r.y, a = 6.2831853 * r.x;
        vec2  go = vec2(cos(a), sin(a)) * speed - vec2(0.0, 120.0);
        at += (go * (1.0 - exp(-u * 3.2)) / 3.2 + vec2(0.0, 190.0 * u * u)) * uScale;
        size = u <= 0.0 || left <= 0.0 ? 0.0 : mix(1.0, 2.5, r2.x) * (0.6 + 0.6 * left) * 3.0 * uScale;
        vec3 tint = r2.y < 0.34 ? vec3(1.0, 0.95, 0.74) : r2.y < 0.67 ? pow(uDyeA, vec3(0.6)) : pow(uDyeB, vec3(0.6));
        vLight = tint * max(left, 0.0) * (1.0 + 0.7 * sin(r.y * 40.0 + u * 26.0));
    }
    vQ = corner;
    gl_Position = vec4(pxToClip(at + corner * size), 0.0, 1.0);
}

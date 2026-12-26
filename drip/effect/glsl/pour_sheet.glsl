// pour_sheet.glsl - the sheet of moving water a window's light is poured through (Pour and Nightcap).
//
// Every point of the window is bent by the slope of the water above it. Far out of focus the bends cross and the
// light folds over itself; as the focus closes the folds slide together and the picture is simply there.
// Lengths are fb px; the water is measured in uPour.z, about the window's shorter side.
uniform vec2 uGrid;   // cells across and down
uniform vec4 uArea;   // what of the window is drawn, in window uv: corner, size (its decorations are outside 0..1)
uniform vec4 uPour;   // where the light comes from (fb px), the unit of length, how far the water bends light
uniform vec4 uFlow;   // how far along (0..1), how much later the far side is, how hard the source pulls, twist
uniform vec4 uWater;  // two places in the noise, the time, how fine the folds are
uniform vec2 uWay;    // how much it spreads in rings, and how much it runs down like honey

vec3 pourHash(ivec3 p) {
    uvec3 q = uvec3(p) * uvec3(1597334673u, 3812015801u, 2798796415u);
    uint n = (q.x ^ q.y ^ q.z) * 1597334673u;
    n = (n ^ (n >> 15u)) * 2246822519u;
    return vec3(n & 1023u, (n >> 10u) & 1023u, (n >> 20u) & 1023u) / 511.5 - 1.0;
}
float pourNoise(vec3 p) {
    ivec3 i = ivec3(floor(p));
    vec3 f = fract(p), u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    vec4 a, b;
    for (int k = 0; k < 4; ++k) {
        ivec3 c = ivec3(k & 1, k >> 1, 0);
        a[k] = dot(pourHash(i + c), f - vec3(c));
        c.z = 1;
        b[k] = dot(pourHash(i + c), f - vec3(c));
    }
    vec4 z = mix(a, b, u.z);
    vec2 y = mix(z.xy, z.zw, u.y);
    return mix(y.x, y.y, u.x);
}
float pourHeight(vec2 p) {
    p *= mix(vec2(1.0), vec2(1.75, 0.50), uWay.y); // honey hangs in long folds
    float s = uWater.x, t = uWater.z;
    float a = 1.35 * pourNoise(vec3(p * 1.5 + s * 7.31, s + t * 0.55));
    a += 0.46 * pourNoise(vec3(p * 3.7 - s * 3.1, s * 2.0 + t * 0.7) + a * 0.5);
    return a + 0.075 * uWater.w * pourNoise(vec3(p * 8.3 + s, s * 3.0 + t));
}
// How much of a point's light has arrived: the side near the source is first.
float pourArrived(vec2 px) {
    vec2 a = uPour.xy - uBox.xy, b = a - uBox.zw;
    float far = length(max(abs(a), abs(b)));
    float d = length(px - uPour.xy) / far + 0.10 * pourNoise(vec3((px - uBox.xy) / uPour.z * 2.3, uWater.y));
    d = mix(d, 0.80 * (px.y - uBox.y) / uBox.w + 0.35 * d, uWay.y);
    return clamp(uFlow.x * (1.0 + uFlow.y) - uFlow.y * d, 0.0, 1.0);
}
float pourLoose(float arrived) { return pow(1.0 - arrived, 1.7) * (1.0 + 0.35 * arrived); }
vec2 pourPlace(vec2 cell) { return uvToPx(uArea.xy + uArea.zw * cell / uGrid); }

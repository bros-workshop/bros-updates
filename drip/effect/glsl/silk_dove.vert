// silk_dove.vert - once in a while the last of the silk turns out to be a dove. Five strips: the tail, two wings that
// bend as they beat, the body and the beak. It leaves over the top of the screen, a little smaller all the way.
const float PI = 3.14159265, TAU = 6.2831853;
uniform vec2  uAt;    // where it comes out (fb px)
uniform float uSince; // seconds it has been flying
out vec2 vQ;          // along the part, across the part
out vec3 vP;
flat out int vPart;

vec2 path(float t) { // logical px from where it came out
    float side = uAt.x > 0.5 * uFbSize.x ? -1.0 : 1.0, luck = hash11(uSeed * 77.7);
    return vec2(side * mix(60.0, 190.0, luck) * t * (0.35 + t) + 26.0 * sin(t * 4.6 + 6.0 * luck) * t, -(150.0 * t + 330.0 * t * t));
}

void main() {
    float t = max(uSince, 0.0), u = float(gl_VertexID >> 1) / 12.0, v = float(gl_VertexID & 1);
    float beat = t * TAU * mix(4.6, 3.5, smoothstep(0.2, 1.2, t)) + 0.6;
    vPart = gl_InstanceID;
    vQ = vec2(u, v);
    vec3 p; // right, forward, up from its back
    if (vPart == 0) { // tail: a fan
        float a = (u - 0.5) * 1.15;
        p = vec3(sin(a) * v * 34.0, -20.0 - cos(a) * v * (32.0 + 4.0 * abs(sin(u * PI * 5.0))), 1.0 - 5.0 * v * cos(a * 2.0));
    } else if (vPart < 3) { // wings
        float side = vPart == 1 ? -1.0 : 1.0, hold = 0.80 * sin(beat) + 0.22, wrist = hold + 0.70 * sin(beat - 1.15) - 0.12;
        float inner = min(u, 0.42), outer = max(u - 0.42, 0.0);
        vec2  arm = (vec2(cos(hold), sin(hold)) * inner + vec2(cos(wrist), sin(wrist)) * outer) * 88.0;
        float lead = 12.0 + 26.0 * u * (1.0 - 0.55 * u) - 30.0 * outer * outer * 2.2, chord = mix(27.0, 22.0, u) * sqrt(max(0.0, 1.0 - pow(u, 5.0)));
        float feather = 3.6 * abs(sin(u * PI * 8.0)) * v * smoothstep(0.1, 0.5, u);
        p = vec3(side * (4.0 + arm.x), lead - v * (chord + feather) - 7.0 * outer * cos(beat), arm.y + 3.0 * sin(PI * v));
    } else if (vPart == 3) { // body and head
        float w = 8.5 * pow(sin(PI * clamp(u * 0.80 + 0.06, 0.0, 1.0)), 0.75) * (u < 0.7 ? 1.0 : mix(1.0, 0.72, smoothstep(0.70, 0.80, u)));
        if (u > 0.78) w = 6.6 * sqrt(max(0.0, 1.0 - pow((u - 0.86) / 0.14, 2.0)));
        p = vec3((v - 0.5) * 2.0 * w, mix(-24.0, 30.0, u), 2.0);
    } else p = vec3((v - 0.5) * 4.4 * (1.0 - u), 29.0 + 7.0 * u, 2.0);

    // Which way it faces: along its path, away from us, leaning into the turn.
    vec2  go = normalize(path(t + 0.02) - path(max(t - 0.02, 0.0)) + vec2(0.0, -1e-3));
    vec3  f = normalize(vec3(go, -0.75)), r = normalize(cross(f, vec3(0.0, 0.0, 1.0)));
    if (r.x < 0.0) r = -r;
    float lean = 0.45 * sin(t * 4.6 + 1.0);
    vec3  up = normalize(cross(f, r));
    if (up.z < 0.0) up = -up;
    r = normalize(r * cos(lean) + up * sin(lean));
    up = up.z < 0.0 ? -normalize(cross(r, f)) : normalize(cross(f, r));
    if (up.z < 0.0) up = -up;
    float size = smoothstep(0.0, 0.20, t + 0.03) * mix(1.35, 0.74, smoothstep(0.1, 1.5, t));
    vP = (r * p.x + f * p.y + up * p.z) * size;
    vec2 px = uAt + (path(t) + vP.xy) * uScale;
    gl_Position = vec4(pxToClip(px), 0.0, 1.0);
}

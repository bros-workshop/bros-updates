// Rest coordinates are framebuffer pixels relative to the center of the jelly.
uniform int uCombo;
uniform float uSlashAngle;

vec2 knifeAxis() { return vec2(cos(uSlashAngle), sin(uSlashAngle)); }
vec2 crossKnife(vec2 axis) { return vec2(-axis.y, axis.x); }

float sliceOffset(int i, float size) {
    return (float(i) - .5 * float(uCombo - 1)) * (.56 * size / float(uCombo)) + .045 * size;
}

float sliceStart(int i) { return .368 + float(i)*.070; }
const float sliceTime = .066;
float sliceTravel(int i) { return sat((uProgress - sliceStart(i)) / sliceTime); }
float releaseTime() { return sliceStart(uCombo - 1) + sliceTime; }

float seamWave(float along, float size) {
    return .021*size*sin(along*4./size + 2.*uSeed);
}

vec2 sliceSpan(vec2 axis, float offset, vec2 halfBox) {
    vec2 n = crossKnife(axis) * offset;
    vec2 safe = vec2(axis.x < 0. ? -1. : 1., axis.y < 0. ? -1. : 1.) * max(abs(axis), vec2(.0001));
    vec2 l = (-halfBox - n) / safe;
    vec2 r = (halfBox - n) / safe;
    vec2 k = min(l, r), m = max(l, r);
    return vec2(max(k.x, k.y), min(m.x, m.y));
}

// silk_lay.frag - lays the drawn silk over the desktop with a soft shadow under it (0), adds up a few moments for
// motion blur (1), or draws the window as it is, with or without what is inside its frame (2).
#include "fx_common.glsl"
in vec2 vPx;
uniform int   uJob;
uniform sampler2D uSilk, uSoft;
uniform vec4  uRegion;
uniform vec2  uUsed, uUsedSoft; // the used part of those textures
uniform float uShade, uWeight;
uniform bool  uOutside;
out vec4 fragColor;

float soft(vec2 px) {
    vec2 q = (px - uRegion.xy) / uRegion.zw;
    if (any(lessThan(q, vec2(0.0))) || any(greaterThan(q, vec2(1.0)))) return 0.0;
    return texture(uSoft, min(q * uUsedSoft, uUsedSoft - 0.6 / vec2(textureSize(uSoft, 0)))).a;
}

void main() {
    if (uJob == 1) {
        fragColor = texelFetch(uSilk, ivec2(gl_FragCoord.xy), 0) * uWeight;
        return;
    }
    if (uJob == 2) {
        vec2 uv = pxToUv(vPx);
        if (uOutside && all(greaterThanEqual(uv, vec2(0.0))) && all(lessThanEqual(uv, vec2(1.0)))) discard;
        vec4 c = canvasColor(uv);
        fragColor = (uMatte == 1 ? vec4(vec3(c.r), 1.0) : c) * uWeight;
        return;
    }
    vec2 q = (vPx - uRegion.xy) / uRegion.zw, edge = 0.5 / vec2(textureSize(uSilk, 0));
    vec4 c = all(greaterThanEqual(q, vec2(0.0))) && all(lessThanEqual(q, vec2(1.0))) ? texture(uSilk, clamp(q * uUsed, edge, uUsed - edge)) : vec4(0.0);
    if (c.a > 0.996 || uShade <= 0.0) {
        fragColor = c;
        return;
    }
    // The light is up and to the right.
    vec2  at = vPx + vec2(8.0, -16.0) * uScale;
    if (c.a > 0.5) { // under see-through silk one look is enough
        fragColor = c + vec4(0.0, 0.0, 0.0, uShade * soft(at) * (1.0 - c.a));
        return;
    }
    float r = 26.0 * uScale, sum = 0.0;
    for (int i = 0; i < 12; i++) {
        float a = float(i) * 2.39996, d = r * sqrt((float(i) + 0.5) / 12.0);
        sum += soft(at + d * vec2(cos(a), sin(a)));
    }
    fragColor = c + vec4(0.0, 0.0, 0.0, uShade * sum / 12.0 * (1.0 - c.a));
}

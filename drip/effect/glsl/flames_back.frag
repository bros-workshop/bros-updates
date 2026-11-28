// flames_back.frag - smoke, drawn behind particles. Owner: flames pass author.
#include "flames_common.glsl"
uniform sampler2D uNoise;
in vec2 vPx;
in vec4 vFire;
in vec4 vInfo;
out vec4 fragColor;

vec4 nz(vec2 c) { return texture(uNoise, c * 0.125); }

void main() {
    float S = vFire.w * endFade();
    if (S < 0.002) discard;
    float unit = 0.09 * uBox.w + 30.0 * uScale;
    vec2 fp = vec2(vPx.x - uBox.x, uBox.y - vPx.y) / unit;
    float t = uTime;
    vec2 so = seedOffset(3.0);
    vec4 w = nz(fp * 0.3 + vec2(0.0, -t * 0.25) + so);
    vec2 q = fp + (w.xy - 0.5) * 2.0;
    float n = nz(q * 0.5 + vec2(0.0, -t * 0.5)).z * 0.6 + nz(q * 1.2 + vec2(0.0, -t * 0.8) + so.yx).w * 0.4;
    float d = smoothstep(0.35, 0.8, S * (0.4 + 1.2 * n));
    float a = d * 0.45;
    fragColor = vec4(vec3(0.05, 0.045, 0.04) * a, a);
}

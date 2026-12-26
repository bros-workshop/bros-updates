// pour_light.frag - one patch of the sheet: the window's own picture (uColors = 0), or one color of the light in it.
#include "pour_sheet.glsl"
uniform int uColors;
uniform int uMatte;
uniform vec3 uGlow[3];  // deep, main and pale light, linear
uniform float uMixed;   // how much of the Deck's other colors are in it
uniform float uFine;    // target pixels in an fb pixel
in vec2 vUv, vFrom;
in float vSqueeze, vLit;
flat in float vShade;
out vec4 fragColor;

void main() {
    vec2 at = (uTexUV * vec3(vUv, 1.0)).xy;
    // Near a fold only the patch's true size will do; elsewhere the smooth value hides the mesh.
    vec2 x = dFdx(vFrom), y = dFdy(vFrom);
    float size = abs(x.x * y.y - x.y * y.x) * uFine, squeeze = abs(vSqueeze);
    float dense = mix(min(size, 40.0), 1.0 / max(squeeze, 0.03), smoothstep(0.25, 0.60, squeeze));
    vec4 c = texture(uWindow, at) * uAlpha;
    c *= step(abs(at.x - 0.5), 0.5) * step(abs(at.y - 0.5), 0.5);
    if (uColors == 0) {
        // Where the light is dense enough the window is there; thinner, the desktop still shows.
        float there = smoothstep(0.02, 0.38, dense * smoothstep(0.22, 0.80, vLit));
        fragColor = (uMatte == 1 ? vec4(c.rgb, 1.0) : vec4(min(c.rgb * pow(mix(1.0, min(dense, 4.0), 0.35), 0.4545), c.a), c.a)) * there;
        return;
    }
    float shown = smoothstep(0.05, 0.35, c.a) * smoothstep(0.0, 0.10, vLit) * smoothstep(0.0, 0.16, pourLoose(vLit));
    vec3 main_ = uGlow[1];
    if (uMixed > 0.0) {
        vec3 other = paletteAt(0.35 * pourNoise(vec3(vUv * vec2(1.7 * boxAspect(), 1.7), uWater.y + 3.0)) + uWater.y);
        main_ = mix(main_, other * other, uMixed);
    }
    vec3 hue = vShade < 0.0 ? mix(main_, main_ * uGlow[0], -2.0 * vShade) : mix(main_, mix(main_, uGlow[2], 0.16), 2.0 * vShade);
    fragColor = vec4(hue * dense * shown / float(uColors), 1.0);
}

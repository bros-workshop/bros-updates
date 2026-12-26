// pour_soft.frag - the folds as the screen shows them. The colors of the light run into each other instead of lying
// side by side, and where many folds meet the light goes pale before it clips.
uniform sampler2D uFolds;
uniform vec2 uStep;
uniform float uHeat;
out vec4 fragColor;

void main() {
    vec2 at = gl_FragCoord.xy / vec2(textureSize(uFolds, 0));
    vec3 g = 0.20 * texture(uFolds, at).rgb;
    for (int i = 0; i < 6; ++i) { // two rings, turned against each other
        float a = 1.0472 * float(i);
        g += 0.09 * texture(uFolds, at + uStep * vec2(cos(a), sin(a))).rgb + 0.0433 * texture(uFolds, at + 2.0 * uStep * vec2(cos(a + 0.5236), sin(a + 0.5236))).rgb;
    }
    float peak = max(g.r, max(g.g, g.b));
    g *= uHeat * (0.16 + 0.84 * smoothstep(1.0, 3.4, peak)) / (1.0 + 0.42 * peak);
    g = clamp(g, 0.0, 1.0);
    fragColor = vec4(mix(g * 12.92, 1.055 * pow(max(g, 1e-6), vec3(1.0 / 2.4)) - 0.055, step(0.0031308, g)), 0.0);
}

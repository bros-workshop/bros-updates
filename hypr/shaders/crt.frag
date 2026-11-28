#version 300 es
// Retro CRT look: scanlines, aperture-grille RGB mask, soft vignette, tiny color fringe.
// Toggle with SUPER + ALT + S. Not color-accurate on purpose.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
out vec4 fragColor;

void main() {
    vec2 uv = v_texcoord;
    vec2 fromCenter = uv - 0.5;

    // Slight red/blue fringing that grows toward the edges
    vec2 fringe = fromCenter * 0.0025;
    float r = texture(tex, uv + fringe).r;
    float g = texture(tex, uv).g;
    float b = texture(tex, uv - fringe).b;
    vec3 col = vec3(r, g, b);

    // Horizontal scanlines (one dark line every 3 physical pixels)
    float scan = 0.82 + 0.18 * sin(gl_FragCoord.y * 2.0944);
    col *= scan;

    // Aperture grille: alternating R/G/B column tint
    int column = int(mod(gl_FragCoord.x, 3.0));
    vec3 mask = column == 0 ? vec3(1.0, 0.86, 0.86) : column == 1 ? vec3(0.86, 1.0, 0.86) : vec3(0.86, 0.86, 1.0);
    col *= mask;

    // Brightness compensation + vignette
    col *= 1.22;
    float vignette = smoothstep(0.95, 0.35, length(fromCenter * vec2(1.0, 0.85)));
    col *= mix(0.65, 1.0, vignette);

    fragColor = vec4(col, 1.0);
}

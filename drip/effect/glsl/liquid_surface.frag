// liquid_surface.frag - the window condenses into place as liquid glass.
//   0.00-0.30  beads of liquid glass condense at a few spots and swell (bright specular domes)
//   0.15-0.75  they flow together (surface-tension fillets) and fill the window's rounded rect
//   throughout ripples spread from every bead and settle; caustics shimmer; the content is seen through the
//              moving surface, refracted and out of focus, and swims into focus as the surface calms
//   the meniscus: a bright specular rim with a little dispersion; if the compositor gave us what is behind
//   the window (uBack), the rim also lenses the background.
#include "fx_common.glsl"
#include "liquid_common.glsl"
in vec2 vPx;
in vec2 vUv;
flat in vec4 vConst;
flat in vec4 vBeads[7];
flat in vec4 vWaves[4];  // per bead: ring-wave envelope, front radius (fx_quad.vert)
out vec4 fragColor;

float smin(float a, float b, float k) {
    float h = max(k - abs(a - b), 0.0) / k;
    return min(a, b) - h * h * k * 0.25;
}

// Signed distance (fb px) to the liquid's edge at progress p (< 0 inside).
float liquidSDF(vec2 px, float p) {
    float m = min(uBox.z, uBox.w);
    float d = 1e9;
    for (int k = 0; k < LQ_BEADS; k++) {
        vec4 b = vBeads[k];
        if (b.z > 0.5) d = smin(d, length(px - b.xy) - b.z, 0.16 * m);
    }
    float w = windowSDF(px);
    // the window shape rises from behind the beads and takes over; the liquid never leaves the window
    float rise = (1.0 - ease3((p - 0.22) / 0.53)) * 0.62 * m;
    d = smin(d, w + rise, 0.14 * m);
    return max(d, w);
}

// Ring waves from every bead, spreading and fading: a short wave train riding the expanding front (2-3 crests),
// not a field of rings. Envelope and front radius are per-frame constants (vWaves); sin/exp only near a front
// (beyond |x| = 5 a crest weighs < 2e-4: below one 8-bit step in everything it feeds).
float liquidRipple(vec2 px) {
    float m = min(uBox.z, uBox.w);
    float inv = 1.0 / (0.06 * m + 10.0 * uScale);
    float ripple = 0.0;
    for (int k = 0; k < LQ_BEADS; k++) {
        vec4 wv = vWaves[k >> 1];
        vec2 ef = (k & 1) == 0 ? wv.xy : wv.zw;
        if (ef.x <= 0.0) continue;  // not started yet: exactly no wave
        float x = (length(px - vBeads[k].xy) - ef.y) * inv;
        if (x * x > 25.0) continue;
        ripple += ef.x * sin(x * TAU) * exp(-x * x * 0.35);
    }
    return ripple;
}

void main() {
    vec2 px = vPx;
    float p = uProgress;
    float t = uTime;
    float m = min(uBox.z, uBox.w);
    float calm = smoothstep(0.42, 0.97, p);

    float d = liquidSDF(px, p);
    float inside = 1.0 - smoothstep(-1.0 * uScale, 1.0 * uScale, d);
    if (uMatte == 1) {  // frosted glass forms with the liquid (uniform branch: no derivatives needed below)
        float v = canvasColor(vUv).r * inside;
        fragColor = vec4(v, v, v, 1.0);
        return;
    }
    float sdf = windowSDF(px);

    // ---- height field: meniscus dome at the edge + ripples + a slow wobble that settles
    float M = 10.0 * uScale + 0.02 * m;
    float dome = 1.0 - exp(-max(-d, 0.0) / M);
    // outside the liquid (inside == 0, so dome == 0 too) or calm: ripples and wobble are multiplied away exactly
    // (the 1 px rim with inside > 0 but no dome still needs the ripple: the caustic below reads it)
    float ripple = 0.0, h = dome;
    if (inside > 0.0 && calm < 1.0) {
        ripple = liquidRipple(px);
        if (dome > 0.0) {
            float wob = gnoise(px / (0.55 * m) + vec2(t * 0.5, -t * 0.35) + uSeed * 9.0);
            h = dome + (1.0 - calm) * (0.22 * ripple + 0.12 * wob) * dome;
        }
    }
    vec2 grad = vec2(dFdx(h), dFdy(h)) / max(uScale, 0.5);  // per fb px (every pixel computed h above)

    // decorations (border/shadow outside the box) arrive as the glass settles
    float boxIn = 1.0 - smoothstep(-0.5 * uScale, 0.5 * uScale, sdf);
    float deco = smoothstep(0.72, 0.92, p) * (1.0 - boxIn);
    vec4 decoC = deco > 0.0 ? canvasColor(vUv) * deco : vec4(0.0);
    if (inside <= 0.0) {  // not liquid (yet): every term below is multiplied by inside
        fragColor = decoC;
        return;
    }


    // ---- the window seen through the moving surface: refracted, out of focus until it calms
    float refr = (18.0 + 40.0 * (1.0 - calm)) * uScale;
    vec2 off = -grad * refr;
    float blur = (1.0 - calm) * (5.0 * uScale);
    vec2 uv = pxToUv(px + off);
    vec2 bu = vec2(blur) / uBox.zw;
    vec4 win = canvasColor(uv);  // calm: the 5 taps would all be this one
    if (blur > 0.0)
        win = win * 0.4 + (canvasColor(uv + vec2(bu.x, 0.0)) + canvasColor(uv - vec2(bu.x, 0.0)) + canvasColor(uv + vec2(0.0, bu.y)) +
                           canvasColor(uv - vec2(0.0, bu.y))) * 0.15;
    // dispersion at the meniscus: red and blue bend a little differently
    float edge = exp(-max(-d, 0.0) / (5.0 * uScale)) * inside;
    if (edge > 0.02) {
        vec4 r = canvasColor(pxToUv(px + off * 1.35));
        vec4 b = canvasColor(pxToUv(px + off * 0.7));
        win.r = mix(win.r, r.r, edge * 0.8);
        win.b = mix(win.b, b.b, edge * 0.8);
    }

    float body = mix(0.72, 1.0, smoothstep(0.3, 0.9, p));  // watery at first, solid at the end
    vec4 c = win * inside * boxIn * body + decoC;

    // ---- light: specular on the meniscus and the ripples, a bright rim, caustics
    vec3 n = normalize(vec3(-grad * 3.5, 1.0));
    vec3 L = normalize(vec3(-0.45, -0.65, 0.6));
    vec3 H = normalize(L + vec3(0.0, 0.0, 1.0));
    float meniscus = exp(-max(-d, 0.0) / (2.5 * M));                // highlights live near the edge
    float spec = pow(max(dot(n, H), 0.0), 36.0) * (0.25 + 0.75 * meniscus) * (0.5 + 0.5 * (1.0 - calm));
    float rim = exp(-max(-d, 0.0) / (1.3 * uScale)) * inside;
    float darkLine = exp(-pow((-d - 3.5 * uScale) / (1.6 * uScale), 2.0)) * inside;  // the refraction edge
    float caustic = 0.0;
    if (calm < 1.0 && inside > 0.0) {  // otherwise multiplied away exactly
        float cz = 1.0 - abs(gnoise(px / (0.16 * m) + vec2(t * 0.3, t * 0.18) + 1.5 * ripple * (1.0 - calm)));
        caustic = pow(cz, 16.0) * (1.0 - calm) * inside * 0.22;
    }
    vec3 tint = mix(vec3(0.85, 0.95, 1.0), deckColor(atan(px.y - boxCenter().y, px.x - boxCenter().x) / TAU + t * 0.2), 0.35);
    vec3 light = (spec * 1.1 + rim * 0.7 * (1.0 - 0.6 * calm) + caustic) * tint * inside;
    c.rgb *= 1.0 - 0.35 * darkLine * (1.0 - calm);

    // ---- the rim lenses what is behind the window (only when the compositor provided it)
    if (uHasBack == 1) {
        float lensW = exp(-max(-d, 0.0) / (7.0 * uScale)) * inside * (1.0 - 0.7 * calm);
        if (lensW > 0.01) {
            vec4 bk = backColorPx(px + off * 2.2);
            c.rgb += bk.rgb * lensW * 0.85 * (1.0 - c.a);
            c.a += lensW * 0.85 * (1.0 - c.a);
        }
    }

    fragColor = vec4(c.rgb + softLight(light), c.a);
}

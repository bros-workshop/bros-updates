// surface.frag - the window itself being consumed by the burn front.
// heat h = uProgress - igniteTime(uv):  h < 0 not burning yet, h = 0 the front, h > 0 burned.
//   ahead (-0.09 < h < 0): heat shimmer distorts the content, it browns and then chars
//   at the front (0 < h < crumble): the material glows white-hot -> orange -> red, with ember cracks
//   behind (h > crumble): gone, with a soft hot light spilling into the hole from the burning lip
// Light terms are written with alpha 0 (purely additive under premultiplied blending).
#include "surface_front.glsl"
in vec2 vPx;
in vec2 vUv;
out vec4 fragColor;

void main() {
    vec2 uv = vUv;
    bool inside = uv.x >= 0.0 && uv.y >= 0.0 && uv.x <= 1.0 && uv.y <= 1.0;
    float t = uTime;
    vec2 cp = vPx / uScale;  // logical px, so noise feature sizes match on every monitor scale
#if DRIP_FIRE == 3
    gFireHue = uv.x * 0.55 + uv.y * 0.25 + uTime * 0.12 + uSeed;
#endif

    // ---- ignition flare: a bright bloom at the source(s) in the first moments
    vec2 s0, s1;
    float has1;
    burnSources(s0, s1, has1);
    float aspect = boxAspect();
    vec2 wp = vec2(uv.x * aspect, uv.y);
    float flareT = exp(-uProgress / 0.035) * smoothstep(0.0, 0.012, uProgress);
    float rpx = 70.0 * uScale / uBox.w;  // flare radius in window-height units
    float fd = length(wp - s0) / rpx;
    vec3 flare = blackbody(0.95) * flareT * 1.3 * exp(-fd * fd * 1.6);
    flare += blackbody(0.7) * flareT * 0.5 * exp(-fd * 0.9);

    if (!inside) {
        fragColor = vec4(1.0 - exp(-flare), 0.0);
        return;
    }

    float ig = igniteTime(uv);
    float h = uProgress - ig;

    // crawling, flickering front: perturb heat locally with fast animated noise
    float crawl = gnoise(cp / 9.0 + vec2(t * 3.1, -t * 4.3) + uSeed * 40.0);
    float hc = h + 0.0035 * crawl;

    // ---- heat shimmer ahead of the front (distort the texture lookup)
    float ahead = smoothstep(-0.09, -0.004, hc) * (1.0 - smoothstep(-0.004, 0.004, hc));
    vec2 sh = vec2(gnoise(cp / 14.0 + vec2(0.0, t * 5.0)), gnoise(cp / 14.0 + vec2(17.0, t * 5.0 + 3.0)));
    vec2 suv = uv + sh * ahead * (2.6 * uScale) / uBox.zw;
    vec4 wc = windowColor(clamp(suv, 0.0, 1.0));
    float a = wc.a;
    vec3 base = a > 0.003 ? wc.rgb / a : vec3(0.0);

    // ---- ragged crumbling edge: material survives a little behind the front, unevenly
    float rag = 0.5 + 0.5 * gnoise(cp / 6.5 + uSeed * 13.0) * 0.8 + 0.2 * gnoise(cp / 2.2 - uSeed * 7.0);
    float crumble = 0.010 + 0.012 * rag;                 // progress units the burning lip lasts
    float gone = smoothstep(crumble - 0.002, crumble + 0.002, hc);

    // ---- scorch and char ahead of the front
    float brown = smoothstep(-0.075, -0.012, hc);
    float charA = smoothstep(-0.016, -0.001, hc);
    vec3 scorched = base * mix(vec3(1.0), vec3(0.78, 0.52, 0.30), brown);
    scorched *= 1.0 - 0.35 * brown;
    vec3 charC = vec3(0.045, 0.032, 0.026) * (0.8 + 0.4 * (0.5 + 0.5 * crawl));
    vec3 mat = mix(scorched, charC, charA);

    // ---- the burning lip: white-hot right at the front, cooling to orange/red toward the hole
    float lip = smoothstep(-0.004, 0.0015, hc) * (1.0 - gone);
    float k = clamp(hc / max(crumble, 1e-4), 0.0, 1.0);  // 0 at the front .. 1 where it crumbles
    float flick = 0.75 + 0.25 * (0.5 + 0.5 * gnoise(cp / 4.0 + vec2(0.0, t * 9.0)));
    vec3 lipLight = blackbody(mix(1.0, 0.55, k)) * lip * flick * 1.15;

    // ember cracks glowing in the charred band just ahead of / at the front
    float rid = 1.0 - abs(gnoise(cp / 11.0 + uSeed * 23.0));
    float rid2 = 1.0 - abs(gnoise(cp / 4.5 - uSeed * 11.0));
    float cracks = smoothstep(0.88, 0.97, rid) * 0.8 + smoothstep(0.9, 0.98, rid2) * 0.5;
    float crackZone = smoothstep(-0.02, -0.004, hc) * (1.0 - gone);
    float pulse = 0.6 + 0.4 * sin(t * 7.0 + rid * 9.0 + uSeed * 20.0);
    vec3 crackLight = blackbody(0.62 + 0.2 * pulse) * cracks * crackZone * pulse * 0.9;

    // light spilling from the burning lip into the freshly opened hole (no material there)
    float spill = gone * exp(-max(hc - crumble, 0.0) / 0.012) * (1.0 - smoothstep(0.08, 0.16, h));
    vec3 spillLight = fireTint(vec3(1.0, 0.38, 0.08)) * spill * 0.35;

    float alpha = a * (1.0 - gone);
    vec3 col = mat * alpha;
    vec3 light = (lipLight + crackLight) * a + spillLight * a + flare;
    light = 1.0 - exp(-light);  // keep it from clipping flat white
    fragColor = vec4(col + light, alpha);
}

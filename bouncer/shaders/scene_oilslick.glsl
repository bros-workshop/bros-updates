// scene: oilslick
// kind: hero
// fps: 30
// scale: 0.42 0.55 0.8
// pairs: lavalamp
// title: thin-film iridescence drifting on black liquid, a sliding highlight, rings now and then
// SPDX-License-Identifier: MIT
//
// A film of oil on black water. Its thickness is a slow, curling field; the colors are real thin-film
// interference (per wavelength, so the fringes run magenta - gold - green - blue like the real thing),
// leaned a little towards the deck's rainbow. The liquid is black: the film shows where it catches the
// light, a soft highlight that slides across, and in a sheen that follows the slope of its waves. Drips
// send rings through it; the pointer stirs it.

// film thickness (in units that make the interference fringes) and the water's wave slope
float thickness(vec2 p, float t) {
    vec2 w = vec2(fbm(p * 0.7 + vec2(t * 0.013, 0.0), 3), fbm(p * 0.7 + vec2(4.1, -t * 0.011), 3));
    vec2 q = p + (w - 0.5) * 1.8;
    q = rot(t * 0.006) * q;
    return fbm(q * 1.1 + vec2(0.0, t * 0.008), u_quality == 0 ? 3 : 5);
}

// rings from drips: a few at a time, each born somewhere new
float rings(vec2 p, float t, out vec2 grad) {
    float h = 0.0;
    grad = vec2(0.0);
    for (int i = 0; i < 3; i++) {
        float fi = float(i);
        float period = 9.0 + fi * 3.7;
        float cyc = floor((t + fi * 4.3) / period);
        float age = mod(t + fi * 4.3, period);
        vec2 c = (hash22(vec2(cyc, fi * 5.3)) - 0.5) * vec2(3.2, 1.8);
        vec2 d = p - c;
        float r = length(d);
        float front = age * 0.32;
        float env = exp(-age * 0.35) * exp(-abs(r - front) * 5.0) * smoothstep(0.0, 0.2, age) * (1.0 - smoothstep(period - 1.4, period, age));
        float w = sin((r - front) * 24.0) * env;
        h += w;
        grad += d / (r + 1e-3) * cos((r - front) * 24.0) * 24.0 * env;
    }
    return h;
}

// thin-film reflectance for one wavelength (nm) at optical thickness d (nm), with the half-wave shift
float film(float d, float lambda) {
    float ph = 2.0 * PI * 2.0 * d / lambda;
    return 0.5 - 0.5 * cos(ph);
}

vec3 scene_color(vec2 fc) {
    float t = u_time + u_seed * 70.0;
    float asp = u_res.x / u_res.y;
    vec2 p = (fc / u_res * 2.0 - 1.0) * vec2(asp, 1.0);
    float fade = smoothstep(0.0, 1.0, u_intro);

    // the pointer stirs the film: a swirl around its recent path
    vec2 sp = p;
    for (int i = 0; i < 8; i++) {
        vec4 s = u_trail[i];
        if (s.z < 0.0) continue;
        vec2 d = p - s.xy * vec2(asp, 1.0);
        float k = exp(-dot(d, d) / 0.05) * exp(-s.z / 3.0) * clamp(s.w * 0.4, 0.0, 1.0);
        sp += vec2(-d.y, d.x) * k * 0.6;
    }
    vec2 rg;
    float rh = rings(p, t, rg);
    float th = thickness(sp + rg * 0.004, t);
    // optical thickness 150..900 nm: several orders of fringes across the screen
    float dnm = 220.0 + 1500.0 * th + rh * 30.0 + u_energy * 60.0;
    vec3 irid = vec3(film(dnm, 650.0), film(dnm, 532.0), film(dnm, 460.0));
    irid = mix(irid, irid * rainbow(th * 1.3 + t * 0.01) * 1.6, 0.25);

    // the water's slope (film waves + rings) for the sheen
    float e = 0.01;
    float tx = thickness(sp + vec2(e, 0.0), t) - th, ty = thickness(sp + vec2(0.0, e), t) - th;
    vec3 n = normalize(vec3(-(tx / e) * 0.08 - rg.x * 0.003, -(ty / e) * 0.08 - rg.y * 0.003, 1.0));
    // a soft light sliding slowly across, and the view straight down
    vec2 lp = vec2(sin(t * 0.037) * asp * 0.8, 0.35 * cos(t * 0.029));
    vec3 L = normalize(vec3(lp - p, 1.2));
    vec3 V = vec3(0.0, 0.0, 1.0);
    vec3 H = normalize(L + V);
    float spec = pow(max(dot(n, H), 0.0), 60.0);
    float sheen = pow(max(dot(n, H), 0.0), 18.0);
    float pool = exp(-dot(lp - p, lp - p) * 2.4);            // where the light falls

    vec3 col = u_bg * 0.25;
    // the film only shows where it catches light: the pool, the sheen on its waves, a faint ambient
    col += irid * (0.018 + 0.32 * pool + 0.2 * sheen) * (0.55 + 0.45 * smoothstep(0.2, 0.8, th));
    col += vec3(1.0, 0.97, 0.92) * spec * (0.2 + 0.5 * pool);
    col *= mix(vec3(1.0), vec3(1.25, 0.5, 0.5), u_alarm * 0.6);
    col = aces(col * 1.0) * fade;
    vec2 v = fc / u_res - 0.5;
    return col * (1.0 - 0.55 * dot(v, v));
}

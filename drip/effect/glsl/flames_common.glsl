// flames_common.glsl - helpers shared by the flames grid vertex shader and both flames fragment
// shaders. Owner: flames pass author. Included with #include "flames_common.glsl".

// ---- fuel: how strongly a window point feeds the fire, as a function of heat = uProgress - igniteTime(uv).
// The burning zone is a band just behind the front: catches within ~0.015 of the front, roars,
// then burns out over ~0.15 (so the last parts, lit at BURN_END, burn out by ~0.8).
float fireFuel(float h) {
    return smoothstep(0.0, 0.016, h) * exp(-12.0 * max(h - 0.016, 0.0)) * (1.0 - smoothstep(0.13, 0.20, h));
}
// Freshly ignited material burns white-hot: a thin band right at the front.
float hotFuel(float h) { return smoothstep(-0.004, 0.006, h) * exp(-38.0 * max(h - 0.006, 0.0)); }
// Light source: like fireFuel, slightly ahead of the front (pre-heating glow) and a bit longer.
float glowFuel(float h) { return smoothstep(-0.03, 0.01, h) * exp(-8.0 * max(h - 0.01, 0.0)) * (1.0 - smoothstep(0.2, 0.3, h)); }
// Smoke: starts a little behind the front and keeps rising after the flames die (smoldering).
float smokeFuel(float h) { return smoothstep(0.02, 0.09, h) * (1.0 - smoothstep(0.22, 0.45, h)); }

// Characteristic flame length in framebuffer px (scales with the window and the monitor scale).
float flameLen() { return 0.30 * sqrt(uBox.z * uBox.w) + 50.0 * uScale; }

// Everything has collapsed by progress 1 (the flames themselves burn out by ~0.8 on their own).
float endFade() { return 1.0 - smoothstep(0.82, 1.0, uProgress); }

// Per-window offset into the noise texture so every window burns differently.
vec2 seedOffset(float k) { return hash22(vec2(uSeed * 17.31 + k, 3.17 * k + 1.0)) * 8.0; }

// Global "breathing" of the fire: the whole blaze pulses a little (a few Hz) like a real one.
float firePulse(float t) {
    float s = uSeed * 61.0;
    return 1.0 + 0.10 * sin(t * 9.1 + s) * sin(t * 3.3 + 1.7 * s) + 0.06 * sin(t * 16.7 + 2.3 * s);
}

bool insideWindow(vec2 uv) { return all(greaterThanEqual(uv, vec2(0.0))) && all(lessThanEqual(uv, vec2(1.0))); }

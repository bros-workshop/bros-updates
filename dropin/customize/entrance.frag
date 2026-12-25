#version 440
// Made by dropin/tools/entrance-shader.py from the desktop entrance's own shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(binding = 1) uniform sampler2D wm;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 res;
    float u;
    float hold;
    int mode;
    vec3 bg;
    int nstops;
    float dur;
    float u_px;
    vec2 wm_px;
    float wm_ref;
    float wm_on;
    vec3 fg;
    vec3 stop0;
    vec3 stop1;
    vec3 stop2;
    vec3 stop3;
    vec3 stop4;
    vec3 stop5;
    vec3 stop6;
    vec3 stop7;
};
const float ring_r = 0.10;
const float ring_w = 0.0075;
const float glow_sigma = 0.016;
const float bloom_sigma = 0.045;
const float key_bloom = 0.35;
const vec3 u_glow = vec3(56. / 255., 217. / 255., 222. / 255.);
vec4 frag;
vec3 stop(int i) { return i == 0 ? stop0 : i == 1 ? stop1 : i == 2 ? stop2 : i == 3 ? stop3 : i == 4 ? stop4 : i == 5 ? stop5 : i == 6 ? stop6 : stop7; }
float hb_scanline(float y, float scale) {
    return 0.5 + 0.5 * cos(y * 6.28318 / (3.0 * scale));
}

// Switch-off (lock): multiply the picture. `amount` 0..1 ramps the lines in; at 1 the gap rows keep 70 %.
//   picture *= hb_scan_tint(hb_scanline(y, scale), smoothstep(0.05, 0.6, k))   (k = squash progress 0..1)
float hb_scan_tint(float sl, float amount) {
    return mix(1.0, 0.70 + 0.30 * sl, amount);
}

// Warm-up (unlock): how much of the content behind a premultiplied overlay a scan row hides.
// `fx` fades the effect: fx = 1 - smoothstep(0.0, 0.75, t) with t = seconds since the picture began to open.
// At fx = 1 the gap rows lose 50 %; quadratic fade-out (fx*fx): noticed on the second look, then gone.
float hb_scan_dark(float sl, float fx) {
    return (1.0 - sl) * 0.5 * fx * fx;
}

// The bloom wash that goes with it (additive, premultiplied rgb with alpha 0): cool white, 0.34 at fx = 1,
// cubic fade. Multiplied by (1 - hide) so the dark scan rows stay dark while the picture blooms - that keeps
// the lines crisp. `hide` = max(hb_scan_dark(...), vignette); `edge` = how much of the pixel is open picture.
vec3 hb_scan_bloom(float edge, float fx, float hide) {
    return edge * vec3(0.88, 0.94, 1.0) * 0.34 * fx * fx * fx * (1.0 - hide);
}






const float PI = 3.14159265;
vec3 rainbow(float t) {
  t = fract(t) * float(nstops); int i = int(floor(t)); float f = fract(t);
  f = f * f * (3. - 2. * f) * .35 + f * .65;
  return mix(stop(i), stop((i + 1) % nstops), f);
}
float sstep(float a, float b, float x) { float t = clamp((x - a) / (b - a), 0., 1.); return t * t * (3. - 2. * t); }
float io3(float x) { x = clamp(x, 0., 1.); return x < .5 ? 4. * x * x * x : 1. - pow(-2. * x + 2., 3.) / 2.; }
vec4 over(vec4 top, vec4 bot) { return top + bot * (1. - top.a); }
vec4 tube(vec2 p, float R, float w, float sg, float boost) {
  float r = length(p), d = r - R;
  vec3 hue = rainbow(atan(p.x, -p.y) / (2. * PI));
  float half_ = w * .5;
  float core = clamp(half_ + .5 - abs(d), 0., 1.);
  float hot = clamp(1. - pow(abs(d) / max(half_, .5), 2.), 0., 1.);
  vec3 cc = mix(hue, vec3(1.), .55 * hot);
  float gl = clamp(boost * (.5 * exp(-d * d / (2. * sg * sg)) + .38 * exp(-d * d / (2. * pow(sg / 3.5, 2.)))), 0., 1.);
  float a = core + (1. - core) * gl;
  return vec4(core * cc + (1. - core) * gl * hue, a);
}
vec4 bloom(vec2 p, float R, float bs, float k) {
  float r = length(p), d = r - R;
  vec3 hue = rainbow(atan(p.x, -p.y) / (2. * PI));
  float a = .62 * exp(-d * d / (2. * bs * bs)) + .10 * pow(clamp(1. - r / R, 0., 1.), 1.5);
  a = clamp(a, 0., 1.) * k;
  return vec4((hue * .85 + .15) * a, a);
}
vec4 wordmark(vec2 p, float S, float k, float a) {
  if (wm_on < .5 || a <= 0.) return vec4(0.);
  vec2 q = p / (S / wm_ref * k) / wm_px + .5;
  if (q.x <= 0. || q.x >= 1. || q.y <= 0. || q.y >= 1.) return vec4(0.);
  float al = texture(wm, q).r * a;
  return vec4(fg * al, al);
}
void reveal() {
  vec2 px = qt_TexCoord0 * res;
  float S = min(res.x, res.y);
  vec2 p = px - res * .5;
  float R0 = ring_r * S, w = max(2., ring_w * S), sg = glow_sigma * S, bs = bloom_sigma * S;
  float breath = key_bloom + .06 * sin(hold * 2.6);
  vec4 base = vec4(bg, 1.);
  if (mode == 0) {
    float e = io3(u);
    float Rmax = length(res) * .5 + 4. * sg;
    float R = mix(R0, Rmax, e);
    float edge = .035 * S + .06 * S * e;
    float outside = sstep(R - edge, R - w * .5, length(p));
    float inner = 1. - sstep(0., .28, u);
    vec4 col = vec4(bg, 1.) * max(outside, inner);
    float flash = exp(-u * 7.) * .75;
    col = over(bloom(p, R, bs * (1. + 2. * e), breath + flash), col);
    float fade = 1. - sstep(.78, 1., u);
    vec4 t = tube(p, R, w * (1. + 1.8 * e), sg * (1. + 1.2 * e), 1. + flash);
    col = over(t * fade, col);
    frag = col;
  } else if (mode == 1) {
    float tt = u * dur;
    const float PRE = 0.28, T0 = 0.07, DOT = 0.16, LINE = 0.34;
    vec3 add = vec3(0.); float a = 1.;
    if (tt < PRE) {
      float e = io3(tt / PRE);
      float R = mix(R0, 1.5 * u_px, e);
      vec4 col = vec4(bg, 1.);
      col = over(bloom(p, R + .001, bs * (1. - .8 * e), breath * (1. - e)), col);
      col = over(tube(p, R, w * (1. - .5 * e), sg * (1. - .7 * e), 1. + 1.2 * e) * (1. - sstep(.55, 1., e)), col);
      float k0 = T0 / DOT, e0 = 1. - (1. - k0) * (1. - k0), r = length(p);
      float rc = (1.8 + 3.6 * e0) * u_px;
      float dotc = exp(-(r * r) / (rc * rc)) * smoothstep(0., .25, k0) * 1.3 * e;
      float halo = exp(-r / ((6. + 30. * e0) * u_px)) * .85 * e0 * e;
      vec3 d = vec3(1.) * dotc + u_glow * halo;
      frag = over(wordmark(p, S, max(R / R0, .05), 1. - sstep(0., .6, e)), vec4(col.rgb + d, 1.));
      return;
    }
    float t = tt - PRE + T0;
    if (t < DOT) {
      float k = t / DOT; float e = 1. - (1. - k) * (1. - k); float r = length(p);
      float rc = (1.8 + 3.6 * e) * u_px;
      float core = exp(-(r * r) / (rc * rc)) * smoothstep(0., .25, k);
      float halo = exp(-r / ((6. + 30. * e) * u_px)) * .85 * e;
      add = vec3(1.) * core * 1.3 + u_glow * halo;
    } else if (t < LINE) {
      float k = (t - DOT) / (LINE - DOT); float e = 1. - pow(1. - k, 3.);
      float hw = mix(3. * u_px, .5 * res.x * 1.04, e);
      float th = mix(2.6, 1.8, e) * u_px;
      float dx = max(abs(p.x) - hw, 0.), dy = abs(p.y);
      float core = exp(-(dy * dy) / (th * th)) * exp(-(dx * dx) / (th * th * 5.));
      float halo = exp(-length(vec2(dx, dy)) / (14. * u_px)) * .6;
      float wide = exp(-dy / (60. * u_px)) * .12 * e;
      add = vec3(1.) * core * 1.25 + u_glow * (halo + wide);
    } else {
      float k = t - LINE;
      float h = 1. - exp(-4.2 * k / .62) * cos(7.6 * k / .62);
      if (k < .04) h = mix(.0045, h, k / .04);
      float half_h = max(.5 * res.y * h, 1. * u_px);
      float edge = smoothstep(half_h + 1.2 * u_px, half_h - 1.2 * u_px, abs(p.y));
      a = 1. - edge;
      float fx = 1. - smoothstep(0., .75, k);
      float de = abs(abs(p.y) - half_h);
      add += u_glow * exp(-de / (4. * u_px)) * .9 * (1. - smoothstep(0., .45, k));
      float sl = hb_scanline(px.y, u_px);
      float dark = hb_scan_dark(sl, fx);
      vec2 n = p / (.5 * res);
      float vig = smoothstep(.55, 1.45, length(n * vec2(.92, 1.))) * .75 * fx;
      float hide = max(dark, vig);
      a = max(a, edge * hide);
      add += hb_scan_bloom(edge, fx, hide);
    }
    frag = vec4(bg * a + max(add, 0.), a);
  } else {
    frag = base;
  }
  if (u <= 0.) {
    vec4 k = vec4(bg, 1.);
    k = over(bloom(p, R0, bs, breath), k);
    k = over(tube(p, R0, w, sg, 1.), k);
    frag = k;
  }
  float wa = u <= 0. ? 1. : (mode == 0 ? 1. - sstep(0., .16, u) : 0.);
  frag = over(wordmark(p, S, 1., wa), frag);
}
void main() {
    reveal();
    fragColor = frag * qt_Opacity;
}

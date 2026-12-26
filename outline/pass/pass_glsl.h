// outline/pass/pass_glsl.h — the fragment shader of "the pass" (fluid/effects/fx.h, "The pass"): how an effect's
// draw_distort() and draw_glitch() buffers bend, split and recolor the finished frame. ONE source for Outline's
// plugin (which runs it on the real screen) and for fluid/tools/fxbook --pass (which runs it headless for
// previews and tests), so a preview cannot drift from what the screen shows.
//
// OUTLINE_PASS_FS(MAP_SAMPLER) is the shader after its #version (and #extension) lines; MAP_SAMPLER is the
// sampler type of the effect's buffer: sampler2D or samplerExternalOES.
// Define OUTLINE_PASS_GLITCH when the buffer has the fourth strip, so smooth-only maps never run its shader code.
//
// Coordinates: "window px" = gl_FragCoord of the target. uCopy and uPrev are addressed as (window px - uOrigin)
// / uSize. vMap = the pixel's place on the monitor, 0..1 from its top-left. The effect's buffer holds uStrips
// monitor-sized strips from the top: [glitch], distort, front, frame.
#pragma once
#define OUTLINE_PASS_FS(MAP_SAMPLER) \
    "precision highp float;\n" \
    "precision highp int;\n" \
    "uniform sampler2D uCopy;\n"    /* the frame before the pass */ \
    "uniform sampler2D uPrev;\n"    /* the pass's previous output (stale pixels) */ \
    "uniform " MAP_SAMPLER " uMap;\n" \
    "uniform sampler2D uCursor;\n" \
    "uniform vec2 uOrigin, uSize, uAx, uAy, uMon;\n" /* uAx, uAy: window px per monitor px along x and y */ \
    "uniform vec2 uCurOrigin, uCurU, uCurV;\n" \
    "uniform float uTop, uCur, uStrips, uStale, uBlock;\n" \
    "uniform float uFine;\n"       /* 0, or 1 + who: offsets of 12 bits an axis, the low four of each in blue (fx.h, fx_pass.fine) */ \
    "uniform vec4 uRange;\n"        /* monitor px at full value: offset smooth, offset hard, split smooth, split hard */ \
    "uniform vec3 uRamp[5];\n" \
    "uniform vec3 uAdd[3];\n" \
    "in vec2 vMap;\n" \
    "out vec4 o;\n" \
    "float curAlpha(vec2 w){\n" \
    "  vec2 r = w - uCurOrigin;\n" \
    "  vec2 uv = vec2(dot(r, uCurU) / dot(uCurU, uCurU), dot(r, uCurV) / dot(uCurV, uCurV));\n" \
    "  if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) return 0.0;\n" \
    /* One exact texel, never filtered: a filtered lookup at the image's edge wraps to the opposite edge. */ \
    "  ivec2 sz = textureSize(uCursor, 0);\n" \
    "  ivec2 px = clamp(ivec2(uv * vec2(sz)), ivec2(0), sz - ivec2(1));\n" \
    "  return texelFetch(uCursor, px, 0).a;\n" \
    "}\n" \
    /* on the cursor, or so close that a filtered look there would pick up its edge: the four texels it reads, and one around */ \
    "bool nearCursor(vec2 w){\n" \
    "  float a = 0.0;\n" \
    "  for (int i = 0; i < 4; i++) {\n" \
    "    vec2 c = vec2(i < 2 ? -0.5 : 0.5, (i & 1) == 0 ? -0.5 : 0.5);\n" \
    "    a = max(a, max(curAlpha(w + c), curAlpha(w + 3.0 * c)));\n" \
    "  }\n" \
    "  return a >= 0.05;\n" \
    "}\n" \
    /* how far from w along u until the cursor is passed, at most `most` */ \
    "float pastCursor(vec2 w, vec2 u, float most){\n" \
    "  float in_ = 0.0, out_ = 3.0;\n" \
    "  for (int i = 0; i < 32 && out_ < most && nearCursor(w + u * out_); i++) { in_ = out_; out_ += 3.0; }\n" \
    "  for (int i = 0; i < 4; i++) { float half_ = 0.5 * (in_ + out_); if (nearCursor(w + u * half_)) in_ = half_; else out_ = half_; }\n" \
    "  return min(out_, most);\n" \
    "}\n" \
    /* one strip of the effect's buffer: row 0 is the top strip; t = the pixel's texel center on the monitor */ \
    "vec4 strip(float row, vec2 t){\n" \
    "  float v = (t.y + row) / uStrips;\n" \
    "#ifdef OUTLINE_PASS_MAP_FLIP\n"  /* fxbook: its buffer is stored bottom-up */ \
    "  v = 1.0 - v;\n" \
    "#endif\n" \
    "  return texture(uMap, vec2(t.x, v));\n" \
    "}\n" \
    "vec4 src(vec2 w, bool stale){\n" \
    "  vec2 uv = (w - uOrigin) / uSize;\n" \
    "  return stale ? texture(uPrev, uv) : texture(uCopy, uv);\n" \
    "}\n" \
    "void main(){\n" \
    /* the exact texel of this pixel in each strip (a filtered lookup would blend packed bytes) */ \
    "  vec2 t = (floor(vMap * uMon) + 0.5) / uMon;\n" \
    "  vec4 D = strip(uStrips - 3.0, t);\n" \
    "#ifdef OUTLINE_PASS_GLITCH\n" \
    "  vec3 X = strip(0.0, t).rgb;\n" \
    "#else\n" \
    "  const vec3 X = vec3(128.0 / 255.0, 128.0 / 255.0, 0.0);\n" \
    "#endif\n" \
    "  int b = int(X.b * 255.0 + 0.5);\n" \
    "  int mode = b & 3, op = (b >> 2) & 7, arg = b >> 6;\n" \
    "  bool rgbPlanes = (b & 32) != 0;\n" \
    "  vec2 off = (D.rg * 255.0 - 128.0) / 127.0;\n" \
    "  if (uFine > 0.5) {\n" \
    "    vec3 q = floor(D.rgb * 255.0 + 0.5);\n" \
    "    float hi = floor(q.b / 16.0);\n" \
    "    off = (q.rg * 16.0 + vec2(hi, q.b - 16.0 * hi) - 2048.0) / 2047.0;\n" \
    "    D.b = uFine - 1.0;\n" \
    "  }\n" \
    "  vec2 spl = (X.rg * 255.0 - 128.0) / 127.0;\n" \
    "  if (b == 0 && off == vec2(0.0) && spl == vec2(0.0)) { o = src(gl_FragCoord.xy, false); return; }\n" \
    /* who bends: blue 0..0.5 = the share that bends everything (the rest only what is under the windows); */ \
    /* 0.5..1 = and the cursor. Splits, ops and whole-pixel offsets belong to one stage: the one with the larger share. */ \
    "  float all = min(1.0, D.b * 2.0);\n" \
    "  float wgt = uTop > 0.5 ? all : 1.0 - all;\n" \
    "  bool mine = (uTop > 0.5) == (all >= 0.5);\n" \
    "  if (mode == 0) { off *= uRange.x * wgt; spl *= mine ? uRange.z : 0.0; }\n" \
    "  else { off = mine ? floor(off * uRange.y + 0.5) : vec2(0.0); spl = mine ? floor(spl * uRange.w + 0.5) : vec2(0.0); }\n" \
    "  if (!mine) { op = 0; mode = 0; }\n" \
    "  vec2 d = off.x * uAx + off.y * uAy;\n" \
    "  vec2 s = spl.x * uAx + spl.y * uAy, beyond = vec2(0.0);\n" \
    "  float share = 0.0, plain = 0.0;\n" \
    /* The cursor is in the frame: where the effect spares it (blue <= 0.5), neither bend it nor drag it into its */ \
    /* surroundings, and show it live. Only its solid part counts (alpha around 0.5 and up): cursor images carry */ \
    /* glow or shadow out to the edge of their square, and sparing that leaves a visible box. */ \
    "  if (uCur > 0.5) {\n" \
    "    float spare = 1.0 - clamp(D.b * 2.0 - 1.0, 0.0, 1.0);\n" \
    "    if (spare > 0.0) {\n" \
    "      vec2 p = gl_FragCoord.xy;\n" \
    "      float own = curAlpha(p), a = max(own, curAlpha(p + d));\n" \
    /* A wide, exact bend spares the cursor's soft edge too. Where it looks behind the cursor nobody knows what is there: */ \
    /* at the outline it takes what shows on either side along the way, the nearer the more, and a few pixels in the */ \
    /* picture as it stands here, unbent. So nothing jumps, and lines and letters stay whole. */ \
    "      if (uFine > 0.5) {\n" \
    "        a = own >= 0.12 ? 1.0 : own;\n" \
    "        float len = length(d);\n" \
    "        if (own < 0.12 && len > 0.5 && nearCursor(p + d)) {\n" \
    "          vec2 u = d / len, at = p + d;\n" \
    "          float back = pastCursor(at, -u, len), on = pastCursor(at, u, 96.0);\n" \
    "          d -= u * back; beyond = u * (back + on); share = back / max(back + on, 0.01);\n" \
    "          plain = smoothstep(0.0, 7.0, min(back, on));\n" \
    "        }\n" \
    "      }\n" \
    "      if (s != vec2(0.0)) a = max(a, max(curAlpha(p + d + s), curAlpha(p + d - s)));\n" \
    "      float keep = 1.0 - spare * smoothstep(0.45, 0.6, a);\n" \
    "      d *= keep; s *= keep;\n" \
    "      if (keep < 0.5) { op = 0; mode = 0; }\n" \
    "      else if (mode != 0) { d = floor(d + 0.5); s = floor(s + 0.5); }\n" \
    "    }\n" \
    "  }\n" \
    "  bool stale = mode == 2 && uStale > 0.5;\n" \
    "  vec2 w = gl_FragCoord.xy + d;\n" \
    "  vec4 base = src(w, stale);\n" \
    "  vec3 c = share > 0.0 ? mix(base.rgb, src(w + beyond, stale).rgb, share) : base.rgb;\n" \
    "  if (plain > 0.0) c = mix(c, src(gl_FragCoord.xy, stale).rgb, plain);\n" \
    "  if (s != vec2(0.0)) {\n" \
    "    vec3 hi = src(w + s, stale).rgb, lo = src(w - s, stale).rgb;\n" \
    "    c = rgbPlanes ? vec3(hi.r, base.g, lo.b) : vec3(hi.r, lo.g, max(hi.b, lo.b));\n" \
    "  }\n" \
    "  if (op == 1) c = arg == 0 ? c.gbr : arg == 1 ? c.brg : c.bgr;\n" \
    "  else if (op == 2) { float n = 2.0 + 2.0 * float(arg); c = min(floor(c * n), n - 1.0) / (n - 1.0); }\n" \
    "  else if (op == 3) { float l = dot(c, vec3(0.299, 0.587, 0.114)); c = uRamp[int(clamp(floor(l * 6.0 + 0.5), 0.0, 4.0))]; }\n" \
    "  else if (op == 4) {\n" \
    /* the average of the aligned block: 16 filtered taps, one per quarter of a quarter */ \
    "    vec2 q = w - uOrigin, g = floor(q / uBlock) * uBlock;\n" \
    "    vec3 sum = vec3(0.0);\n" \
    "    for (int j = 0; j < 4; j++) for (int i = 0; i < 4; i++)\n" \
    "      sum += src(uOrigin + g + (vec2(float(i), float(j)) + 0.5) * uBlock * 0.25, stale).rgb;\n" \
    "    c = sum / 16.0;\n" \
    "  }\n" \
    "  else if (op == 5) c = min(c + 0.8 * uAdd[min(arg, 2)], vec3(1.0));\n" \
    "  o = vec4(c, base.a);\n" \
    "}\n"

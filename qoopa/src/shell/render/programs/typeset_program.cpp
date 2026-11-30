#include "shell/render/programs/typeset_program.h"

#include "shell/render/typeset_text_node.h"

#include <algorithm>
#include <array>
#include <stdexcept>

namespace {

  // GlyphProgram's vertex shader plus one varying (node-local logical px). gl_Position is the same expression.
  constexpr char kVertexShaderSource[] = R"(
precision highp float;

attribute vec2 a_position;
attribute vec2 a_texcoord;
uniform vec2 u_surface_size;
uniform vec2 u_size;
uniform mat3 u_transform;
uniform vec2 u_local_offset;
varying vec2 v_texcoord;
varying vec2 v_node;

vec2 to_ndc(vec2 pixel_pos) {
    vec2 normalized = pixel_pos / u_surface_size;
    return vec2(normalized.x * 2.0 - 1.0, 1.0 - normalized.y * 2.0);
}

void main() {
    vec2 local = a_position * u_size;
    vec3 pixel = u_transform * vec3(local, 1.0);
    v_texcoord = a_texcoord;
    v_node = local + u_local_offset;
    gl_Position = vec4(to_ndc(pixel.xy), 0.0, 1.0);
}
)";

  // All lengths are node-local logical px, all times ms on the card's formation clock.
  constexpr char kFragmentShaderSource[] = R"(
precision highp float;

uniform sampler2D u_texture;
uniform float u_opacity;
uniform vec4 u_tint;        // straight rgba (GlyphProgram contract)
uniform float u_tint_mode;  // 0 = premultiplied RGBA tile, 1 = A8 coverage x u_tint
varying vec2 v_texcoord;
varying vec2 v_node;

uniform vec2 u_texel;       // uv per raster texel
uniform float u_rs;         // raster texels per logical px
uniform float u_t;
uniform float u_tech;       // 1 fade, 2 loom, 3 focus, 4 dust, 5 filament, 6 weave
uniform float u_lines;
uniform vec4 u_line[4];     // ink x0, ink x1, baseline y, direction (+1 LTR, -1 RTL)
uniform vec4 u_lineT[4];    // start, duration, 0, 0
uniform vec2 u_metrics;     // x-height, line pitch
uniform float u_energy;
uniform float u_latent;
uniform vec3 u_light;
uniform vec3 u_spec[8];
uniform float u_spec_n;     // 0 = angelic
uniform vec2 u_span;        // block ink x0, x1 (spectrum mapping)
uniform vec4 u_gate;        // card-local node origin x, y, cardW + cardH, glass front q
uniform vec2 u_out;         // dissolve front q (< 0: none), global text release 0..1

const float SETTLE_W = 46.0;
const float LEAD_L = 120.0;

// The stock GlyphProgram output for a texel (same expressions).
vec4 glyph(vec2 uv) {
    vec4 c = texture2D(u_texture, uv);
    if (u_tint_mode > 0.5) {
        float coverage = c.a * u_tint.a * u_opacity;
        return vec4(u_tint.rgb * coverage, coverage);
    }
    return vec4(c.rgb * u_opacity, c.a * u_opacity);
}

vec3 specAt(float f) {
    float n = max(u_spec_n, 1.0);
    float x = clamp(f, 0.0, 1.0) * (n - 1.0);
    float i0 = floor(x);
    vec3 a = u_spec[0];
    vec3 b = u_spec[0];
    for (int i = 0; i < 8; i++) {
        float fi = float(i);
        if (fi == i0) a = u_spec[i];
        if (fi == min(i0 + 1.0, n - 1.0)) b = u_spec[i];
    }
    return mix(a, b, smoothstep(0.0, 1.0, x - i0));
}

// Light color: angelic = white-hot core in the light's halo; deck = the spectrum along the block.
vec3 lightColor(float core) {
    if (u_spec_n < 0.5) {
        return mix(u_light, vec3(1.0), core);
    }
    float f = (v_node.x - u_span.x) / max(u_span.y - u_span.x, 1.0);
    return mix(specAt(f), vec3(1.0), core * 0.85);
}

// Nine-tap disc blur of the stock output (center + 8 on a ring), radius in texels.
vec4 blur9(vec2 uv, float r) {
    vec2 o = u_texel * r;
    vec2 h = o * 0.7071;
    vec4 acc = glyph(uv) * 0.2;
    acc += (glyph(uv + vec2(o.x, 0.0)) + glyph(uv - vec2(o.x, 0.0))
          + glyph(uv + vec2(0.0, o.y)) + glyph(uv - vec2(0.0, o.y))) * 0.1;
    acc += (glyph(uv + h) + glyph(uv - h) + glyph(uv + vec2(h.x, -h.y)) + glyph(uv + vec2(-h.x, h.y))) * 0.1;
    return acc;
}

float grainAt(vec2 position) {
    vec3 p = fract(vec3(position.xyx) * 0.1031);
    p += dot(p, p.yzx + 33.33);
    return fract((p.x + p.y) * p.z);
}

// Derive a swelling hairline from the settled glyph, keeping its layout and color.
vec4 filament(vec4 source, float d, float p, float started, float alive) {
    vec4 nearGlyph = blur9(v_texcoord, max(0.5, 1.5 * u_rs));
    float hot = exp(-max(-d, 0.0) / (0.33 * SETTLE_W))
              * (1.0 - smoothstep(0.0, 0.35 * LEAD_L, d)) * alive;
    float threshold = mix(0.24, 0.80, smoothstep(-0.05 * SETTLE_W, 0.30 * LEAD_L, d));
    float coverage = smoothstep(threshold - 0.07, threshold + 0.07, nearGlyph.a);
    float ahead = u_latent * 1.6 * (1.0 - smoothstep(0.0, 0.20 * SETTLE_W, -d));
    float alpha = coverage * mix(1.0, ahead, smoothstep(0.0, 0.25 * LEAD_L, d)) * u_opacity;
    vec3 ink = nearGlyph.a > 0.0 ? nearGlyph.rgb / nearGlyph.a : vec3(1.0);
    vec3 heat = lightColor(0.85) * hot * (0.30 + 0.30 * u_energy) * coverage * started * u_opacity;
    return mix(vec4(ink * alpha + heat, alpha), source, smoothstep(0.45, 1.0, p));
}

void main() {
    vec4 S = glyph(v_texcoord);

    // Glass gate: text exists only where the Prism front has already passed.
    float span = max(u_gate.z, 1.0);
    float q = (u_gate.x + v_node.x + u_gate.y + v_node.y) / span;
    float soft = 1.5 / span;
    float gate = 1.0 - smoothstep(u_gate.w - 0.02 - soft, u_gate.w - 0.02, q);

    // Dissolution: text releases just ahead of the glass dissolve front, plus a global release.
    float o = 0.0;
    if (u_out.x >= 0.0) {
        o = clamp((u_out.x + 0.07 - q) / 0.07, 0.0, 1.0);
    }
    o = max(o, u_out.y);

    // Which line owns this row: nearest x-height band (ink overflow stays with its line).
    vec4 ln = u_line[0];
    vec4 lt = u_lineT[0];
    float best = 1e9;
    for (int i = 0; i < 4; i++) {
        if (float(i) >= u_lines) break;
        float dy = abs(v_node.y - (u_line[i].z - 0.5 * u_metrics.x));
        if (dy < best) { best = dy; ln = u_line[i]; lt = u_lineT[i]; }
    }
    float landT = lt.x + lt.y;
    float land = smoothstep(landT, landT + 120.0, u_t);

    if (land >= 1.0 && gate >= 1.0 && o <= 0.0) {
        gl_FragColor = S;   // settled: exactly the stock glyph output
        return;
    }

    // The front: reading-speed travel with a soft landing, mirrored for RTL lines.
    float W = SETTLE_W;
    float L = LEAD_L;
    float x0 = ln.x;
    float x1 = ln.y;
    float xx = ln.w > 0.0 ? v_node.x : (x0 + x1 - v_node.x);
    float k = clamp((u_t - lt.x) / max(lt.y, 1.0), 0.0, 1.0);
    float e = mix(k, 1.0 - (1.0 - k) * (1.0 - k), 0.45);
    float front = (x0 - 0.25 * W) + (x1 - x0 + 1.75 * W) * e;
    float started = step(lt.x, u_t);
    if (started < 0.5) front = x0 - 2.0 * L;
    float d = xx - front;                       // > 0 ahead (unformed), < 0 behind
    float p = clamp(-d / W, 0.0, 1.0);          // settledness
    float near = clamp(1.0 - d / L, 0.0, 1.0) * step(0.0, d);
    float alive = started * (1.0 - smoothstep(0.0, 100.0, u_t - landT));
    float inside = (1.0 - smoothstep(x1, x1 + 0.22 * L, xx)) * smoothstep(x0 - 0.3 * L, x0, xx);

    vec4 col = S;
    vec3 light = vec3(0.0);

    if (u_tech < 1.5) {
        // FADE: a soft opacity front over a faint ghost. No light.
        col = S * mix(u_latent, 1.0, smoothstep(0.0, 1.0, p));
    } else if (u_tech < 2.5 || u_tech > 5.5) {
        // LOOM: braided threads on the line's baseline and x-height ahead of the front; the glyph rims light
        // as filaments where the front arrives; the fill floods in behind it.
        float yB = ln.z;
        float yX = ln.z - u_metrics.x;
        float threads = 0.0;
        float glowT = 0.0;
        float rails = 0.0;
        if (d > -0.6 * W && d < L) {
            float open = smoothstep(0.0, L, max(d, 0.0));
            float amp = (0.5 + 3.6 * open) * (0.35 + 0.65 * u_energy);
            float sig = 0.34 + 0.18 * open;
            for (int j = 0; j < 4; j++) {
                float fj = float(j);
                float ym = j < 2 ? yB : yX;
                float ph = fj * 1.5708 + (j < 2 ? 0.0 : 0.8);
                float yo = amp * sin(6.2832 * xx / 54.0 - 0.007 * u_t + ph);
                float dy = v_node.y - (ym + yo);
                threads += exp(-dy * dy / (2.0 * sig * sig)) * (0.55 + 0.15 * mod(fj, 2.0));
                glowT += exp(-dy * dy / (2.0 * 1.6 * 1.6));
            }
            float env = d > 0.0 ? exp(-d / (0.42 * L)) * (1.0 - smoothstep(0.75 * L, L, d))
                                : exp(d / (0.18 * W));
            threads *= env * alive * inside;
            glowT *= env * alive * inside;
            float db = v_node.y - yB;
            float dx = v_node.y - yX;
            rails = exp(-db * db / 1.28) + exp(-dx * dx / 1.28);
        }
        // The shuttle: a white-hot spark riding the front on the metric lines.
        float shuttle = exp(-d * d / (2.0 * 2.5 * 2.5)) * rails * alive * inside;
        // Rim filaments: coverage gradient (4 taps, one texel).
        float rimWin = (1.0 - smoothstep(0.0, 0.22 * W, d)) * (1.0 - smoothstep(0.05 * W, 1.1 * W, -d)) * started;
        float rim = 0.0;
        if (rimWin > 0.002) {
            vec2 tx = vec2(u_texel.x, 0.0);
            vec2 ty = vec2(0.0, u_texel.y);
            float gx = glyph(v_texcoord + tx).a - glyph(v_texcoord - tx).a;
            float gy = glyph(v_texcoord + ty).a - glyph(v_texcoord - ty).a;
            rim = clamp(length(vec2(gx, gy)) * 1.15, 0.0, 1.0) * rimWin;
        }
        float flood = smoothstep(0.30, 1.0, p);
        float ghost = u_latent * (1.0 - 0.55 * near * started);
        col = u_tech > 5.5 ? filament(S, d, p, started, alive) : S * max(ghost, flood);
        vec3 tl = lightColor(u_spec_n > 0.5 ? 0.12 : 0.35);
        light += tl * threads * 0.62 * u_energy;
        light += tl * glowT * 0.025 * u_energy;
        light += lightColor(1.0) * shuttle * 1.1 * u_energy;
        light += lightColor(0.75) * rim * (0.45 + 0.40 * u_energy) * u_opacity;
    } else if (u_tech < 3.5) {
        // FOCUS: a blurred field with a +-0.9 px R/B split racks sharp left to right.
        float blurAmt = smoothstep(-W, 0.3 * W, d);
        if (blurAmt > 0.001) {
            float r = max(3.0 * u_rs * blurAmt, 0.5);
            float split = 0.9 * u_rs * blurAmt;
            // Nine-tap disc blur; its horizontal taps also give d(coverage)/dx, so the +-0.9 px R/B split is a
            // first-order shift of the same blurred field (no extra taps, no sharper color copies).
            vec2 ox = vec2(r * u_texel.x, 0.0);
            vec2 oy = vec2(0.0, r * u_texel.y);
            vec2 h = vec2(r * u_texel.x, r * u_texel.y) * 0.7071;
            vec4 gR = glyph(v_texcoord + ox);
            vec4 gL = glyph(v_texcoord - ox);
            vec4 g = S * 0.2 + (gR + gL + glyph(v_texcoord + oy) + glyph(v_texcoord - oy)) * 0.1
                   + (glyph(v_texcoord + h) + glyph(v_texcoord - h) + glyph(v_texcoord + vec2(h.x, -h.y))
                      + glyph(v_texcoord + vec2(-h.x, h.y))) * 0.1;
            float dGdx = (gR.a - gL.a) / (2.0 * r);
            float cR = clamp(g.a + dGdx * split, 0.0, 1.0);
            float cB = clamp(g.a - dGdx * split, 0.0, 1.0);
            vec4 haze = g;
            if (u_tint_mode > 0.5) {
                vec3 tint = u_tint.rgb;
                if (u_spec_n > 0.5) {
                    float f = (v_node.x - u_span.x) / max(u_span.y - u_span.x, 1.0);
                    tint = mix(tint, specAt(f), 0.30);
                }
                haze = vec4(tint * vec3(cR, g.a, cB), g.a);
            }
            float vis = mix(1.0, u_latent, smoothstep(0.0, 0.5 * L, d));
            col = mix(S, haze * vis, blurAmt);
            // The focus plane catches the light where sharpness arrives.
            float plane = exp(-d * d / (2.0 * (0.16 * W) * (0.16 * W))) * alive;
            light += lightColor(0.8) * abs(S.a - g.a) * plane * 1.1 * u_energy;
        }
    } else if (u_tech < 4.5) {
        // DUST: the shaped image emerges from a field of fine, dim grains.
        float haze = smoothstep(0.0, L, d);
        float phase = floor(u_t * 0.03);
        vec2 cell = floor(v_node);
        vec2 shift = vec2(grainAt(cell + phase * 1.7), grainAt(cell.yx + phase * 2.3)) - 0.5;
        vec2 uv = v_texcoord + u_texel * shift * (6.0 * u_rs * haze);
        vec4 blurred = blur9(uv, (1.5 + 3.0 * haze) * u_rs);
        float grain = step(grainAt(cell * 1.3 + phase), blurred.a * 1.6);
        float dust = grain * (1.0 - p) * alive * inside * (1.0 - smoothstep(0.4 * L, L, d));
        col = mix(blurred * u_latent * 0.6, S, smoothstep(0.25, 1.0, p));
        light = lightColor(0.6) * dust * (0.12 + 0.22 * u_energy) * mix(0.55, 1.0, near) * u_opacity;
    } else {
        col = filament(S, d, p, started, alive);
    }

    col.rgb += light;
    col = mix(col, S, land);

    if (o > 0.0) {
        vec4 hz = blur9(v_texcoord, 3.0 * u_rs * o) * 0.85;
        col = mix(col, hz, smoothstep(0.0, 0.5, o)) * (1.0 - smoothstep(0.35, 1.0, o));
    }

    gl_FragColor = col * gate;
}
)";

} // namespace

void TypesetProgram::ensureInitialized() {
  if (m_program.isValid()) {
    return;
  }
  m_program.create(kVertexShaderSource, kFragmentShaderSource);
  const GLuint id = m_program.id();
  m_position = glGetAttribLocation(id, "a_position");
  m_texCoord = glGetAttribLocation(id, "a_texcoord");
  m_surfaceSize = glGetUniformLocation(id, "u_surface_size");
  m_size = glGetUniformLocation(id, "u_size");
  m_transform = glGetUniformLocation(id, "u_transform");
  m_localOffset = glGetUniformLocation(id, "u_local_offset");
  m_sampler = glGetUniformLocation(id, "u_texture");
  m_opacity = glGetUniformLocation(id, "u_opacity");
  m_tint = glGetUniformLocation(id, "u_tint");
  m_tintMode = glGetUniformLocation(id, "u_tint_mode");
  m_texel = glGetUniformLocation(id, "u_texel");
  m_rasterScale = glGetUniformLocation(id, "u_rs");
  m_time = glGetUniformLocation(id, "u_t");
  m_tech = glGetUniformLocation(id, "u_tech");
  m_lines = glGetUniformLocation(id, "u_lines");
  m_line = glGetUniformLocation(id, "u_line");
  m_lineT = glGetUniformLocation(id, "u_lineT");
  m_metrics = glGetUniformLocation(id, "u_metrics");
  m_energy = glGetUniformLocation(id, "u_energy");
  m_latent = glGetUniformLocation(id, "u_latent");
  m_light = glGetUniformLocation(id, "u_light");
  m_spectrum = glGetUniformLocation(id, "u_spec");
  m_spectrumCount = glGetUniformLocation(id, "u_spec_n");
  m_span = glGetUniformLocation(id, "u_span");
  m_gate = glGetUniformLocation(id, "u_gate");
  m_out = glGetUniformLocation(id, "u_out");
  if (m_position < 0 || m_texCoord < 0 || m_surfaceSize < 0 || m_size < 0 || m_transform < 0 || m_sampler < 0
      || m_tintMode < 0 || m_time < 0 || m_line < 0 || m_gate < 0) {
    throw std::runtime_error("failed to query typeset shader locations");
  }
}

void TypesetProgram::destroy() {
  m_program.destroy();
  m_position = -1;
}

void TypesetProgram::abandon() noexcept { m_program.abandon(); }

void TypesetProgram::draw(
    float surfaceWidth, float surfaceHeight, const CairoTextRenderer::TileDraw& tile, const TypesetStyle& style,
    Vec2 nodeOffset, unsigned lineRtlMask, float opacity
) const {
  if (!m_program.isValid() || tile.texture == 0 || tile.width <= 0.0F || tile.height <= 0.0F) {
    return;
  }

  // Identical to GlyphProgram::bindCommon's quad (u0 = v0 = 0, u1 = v1 = 1).
  const std::array<GLfloat, 12> positions = {
      0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 1.0F, 1.0F, 0.0F, 1.0F, 1.0F,
  };
  const std::array<GLfloat, 12> texcoords = {
      0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 1.0F, 1.0F, 0.0F, 1.0F, 1.0F,
  };

  const int lines = std::clamp(style.lines, 1, 4);
  std::array<GLfloat, 16> line{};
  std::array<GLfloat, 16> lineT{};
  float spanL = 1e9F;
  float spanR = -1e9F;
  for (int i = 0; i < lines; ++i) {
    const auto u = static_cast<std::size_t>(i);
    const bool rtl = style.rtl || ((lineRtlMask >> i) & 1U) != 0U;
    line[u * 4 + 0] = style.lineInkL[u];
    line[u * 4 + 1] = std::max(style.lineInkR[u], style.lineInkL[u] + 1.0F);
    line[u * 4 + 2] = style.firstBaseline + style.linePitch * static_cast<float>(i);
    line[u * 4 + 3] = rtl ? -1.0F : 1.0F;
    lineT[u * 4 + 0] = style.lineStart[u];
    lineT[u * 4 + 1] = style.lineDur[u];
    spanL = std::min(spanL, style.lineInkL[u]);
    spanR = std::max(spanR, style.lineInkR[u]);
  }

  std::array<GLfloat, 24> spectrum{};
  const int specN = std::clamp(style.spectrumCount, 0, 8);
  for (int i = 0; i < specN; ++i) {
    const auto u = static_cast<std::size_t>(i);
    spectrum[u * 3 + 0] = style.spectrum[u].r;
    spectrum[u * 3 + 1] = style.spectrum[u].g;
    spectrum[u * 3 + 2] = style.spectrum[u].b;
  }

  const float rasterScale = static_cast<float>(tile.pixelWidth) / tile.width;
  const Vec2 localOffset{tile.textOffset.x + nodeOffset.x, tile.textOffset.y + nodeOffset.y};

  glUseProgram(m_program.id());
  glUniform2f(m_surfaceSize, surfaceWidth, surfaceHeight);
  glUniform2f(m_size, tile.width, tile.height);
  glUniformMatrix3fv(m_transform, 1, GL_FALSE, tile.transform.m.data());
  glUniform2f(m_localOffset, localOffset.x, localOffset.y);
  if (tile.tinted) {
    glUniform1f(m_tintMode, 1.0F);
    glUniform4f(m_tint, tile.color.r, tile.color.g, tile.color.b, tile.color.a * opacity);
    glUniform1f(m_opacity, 1.0F);
  } else {
    glUniform1f(m_tintMode, 0.0F);
    glUniform4f(m_tint, 1.0F, 1.0F, 1.0F, 1.0F);
    glUniform1f(m_opacity, tile.color.a * opacity);
  }
  glUniform2f(m_texel, 1.0F / static_cast<float>(std::max(1, tile.pixelWidth)),
              1.0F / static_cast<float>(std::max(1, tile.pixelHeight)));
  glUniform1f(m_rasterScale, rasterScale);
  glUniform1f(m_time, style.t);
  glUniform1f(m_tech, static_cast<float>(style.technique));
  glUniform1f(m_lines, static_cast<float>(lines));
  glUniform4fv(m_line, 4, line.data());
  glUniform4fv(m_lineT, 4, lineT.data());
  glUniform2f(m_metrics, style.xHeight, style.linePitch);
  glUniform1f(m_energy, style.energy);
  glUniform1f(m_latent, style.latent);
  glUniform3f(m_light, style.light.r, style.light.g, style.light.b);
  glUniform3fv(m_spectrum, 8, spectrum.data());
  glUniform1f(m_spectrumCount, static_cast<float>(specN));
  glUniform2f(m_span, spanL, spanR);
  glUniform4f(m_gate, style.originX, style.originY, style.cardW + style.cardH, style.glassFront);
  glUniform2f(m_out, style.dissolve, style.textOut);

  glActiveTexture(GL_TEXTURE0);
  glBindTexture(GL_TEXTURE_2D, static_cast<GLuint>(tile.texture.value()));
  glUniform1i(m_sampler, 0);
  const auto posAttr = static_cast<GLuint>(m_position);
  const auto texAttr = static_cast<GLuint>(m_texCoord);
  glVertexAttribPointer(posAttr, 2, GL_FLOAT, GL_FALSE, 0, positions.data());
  glVertexAttribPointer(texAttr, 2, GL_FLOAT, GL_FALSE, 0, texcoords.data());
  glEnableVertexAttribArray(posAttr);
  glEnableVertexAttribArray(texAttr);
  glDrawArrays(GL_TRIANGLES, 0, 6);
  glDisableVertexAttribArray(posAttr);
  glDisableVertexAttribArray(texAttr);
}

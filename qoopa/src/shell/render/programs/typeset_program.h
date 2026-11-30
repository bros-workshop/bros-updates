#pragma once

// BrOS Typeset (bros-prism-toast.patch): the formation program for one text tile.
//
// Draws one CairoTextRenderer tile (the exact quad the stock GlyphProgram would draw, same texture, same
// transform) in a single pass with no auxiliary textures. Techniques: Fade, Loom, Focus (TypesetTechnique).
// When every line has landed, the glass gate is open and nothing dissolves, a fragment's output is computed
// with GlyphProgram's own expression, so the settled frame is bit-identical to the stock text path.

#include "render/backend/render_extension.h"
#include "render/core/mat3.h"
#include "render/core/shader_program.h"
#include "render/text/cairo_text_renderer.h"

#include <GLES2/gl2.h>

struct TypesetStyle;

class TypesetProgram final : public RenderExtension {
public:
  void ensureInitialized();
  void destroy() override;
  void abandon() noexcept override;

  // `style` must have its geometry filled (lines, firstBaseline, linePitch, xHeight, lineInk*) in node-local
  // logical px. `nodeOffset` maps text-local to node-local px (node-local = text-local + nodeOffset).
  // `opacity` is the TextNode's effective opacity, applied exactly as the stock path applies it.
  void draw(
      float surfaceWidth, float surfaceHeight, const CairoTextRenderer::TileDraw& tile, const TypesetStyle& style,
      Vec2 nodeOffset, unsigned lineRtlMask, float opacity
  ) const;

private:
  ShaderProgram m_program;
  GLint m_position = -1;
  GLint m_texCoord = -1;
  GLint m_surfaceSize = -1;
  GLint m_size = -1;
  GLint m_transform = -1;
  GLint m_localOffset = -1;
  GLint m_sampler = -1;
  GLint m_opacity = -1;
  GLint m_tint = -1;
  GLint m_tintMode = -1;
  GLint m_texel = -1;
  GLint m_rasterScale = -1;
  GLint m_time = -1;
  GLint m_tech = -1;
  GLint m_lines = -1;
  GLint m_line = -1;
  GLint m_lineT = -1;
  GLint m_metrics = -1;
  GLint m_energy = -1;
  GLint m_latent = -1;
  GLint m_light = -1;
  GLint m_spectrum = -1;
  GLint m_spectrumCount = -1;
  GLint m_span = -1;
  GLint m_gate = -1;
  GLint m_out = -1;
};

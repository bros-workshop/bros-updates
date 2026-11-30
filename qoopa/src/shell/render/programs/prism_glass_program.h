#pragma once

// BrOS Prism toast glass program (bros-prism-toast.patch). Paints one PrismGlassStyle into the node
// quad (card + bleed). Tier A: no backdrop reads; the compositor blurs wherever alpha >= 0.5.
// GLSL ES 1.00, premultiplied output, bounded loops (8 segments, 7 spectral taps, 3 heads, 3x3 shards).

#include "render/backend/render_extension.h"
#include "render/core/mat3.h"
#include "render/core/shader_program.h"

#include <GLES2/gl2.h>

struct PrismGlassStyle;

class PrismGlassProgram final : public RenderExtension {
public:
  void ensureInitialized();
  void destroy() override;
  void abandon() noexcept override;

  // surfaceWidth/Height: logical surface size. width/height: node size (card + 2 * bleed).
  // pixelScale: buffer pixels per logical pixel (antialiasing width). opacity: node opacity.
  void draw(
      float surfaceWidth, float surfaceHeight, float width, float height, float pixelScale, float opacity,
      const PrismGlassStyle& style, const Mat3& transform = Mat3::identity()
  ) const;

private:
  void resetLocations() noexcept;

  ShaderProgram m_program;
  GLint m_position = -1;
  GLint m_surfaceSize = -1;
  GLint m_quadSize = -1;
  GLint m_transform = -1;
  GLint m_bleed = -1;
  GLint m_card = -1;
  GLint m_cuts = -1;
  GLint m_well = -1;
  GLint m_beds = -1;
  GLint m_smoke = -1;
  GLint m_alpha = -1;
  GLint m_edge = -1;
  GLint m_accent = -1;
  GLint m_spec = -1;
  GLint m_specN = -1;
  GLint m_f0 = -1;
  GLint m_f1 = -1;
  GLint m_f2 = -1;
  GLint m_f3 = -1;
};

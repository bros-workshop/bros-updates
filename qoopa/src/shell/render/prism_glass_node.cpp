#include "shell/render/prism_glass_node.h"

#include "render/backend/render_backend.h"
#include "shell/render/programs/prism_glass_program.h"

void PrismGlassNode::draw(RenderBackend& backend, const CustomDrawContext& context) const {
  if (m_style.cardW <= 0.0F || m_style.cardH <= 0.0F || context.opacity <= 0.0F) {
    return;
  }
  auto& program = backend.extension<PrismGlassProgram>();
  program.ensureInitialized();
  // Output is premultiplied (emissive light is additive: rgb may exceed alpha).
  backend.setBlendMode(RenderBlendMode::PremultipliedAlpha);
  const float pixelScale = 0.5F * (context.pixelScaleX + context.pixelScaleY);
  program.draw(
      context.surfaceWidth, context.surfaceHeight, context.width, context.height, pixelScale, context.opacity, m_style,
      context.transform
  );
}

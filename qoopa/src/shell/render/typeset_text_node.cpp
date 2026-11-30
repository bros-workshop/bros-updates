#include "shell/render/typeset_text_node.h"

#include "render/backend/render_backend.h"
#include "render/render_context.h"
#include "render/scene/text_node.h"
#include "shell/render/programs/typeset_program.h"

#include <algorithm>

namespace {

  struct VisitState {
    const TypesetProgram* program = nullptr;
    const TypesetStyle* style = nullptr;
    float surfaceWidth = 0.0F;
    float surfaceHeight = 0.0F;
    Vec2 nodeOffset;
  };

  void visitTile(void* user, const CairoTextRenderer::TileDraw& tile) {
    const auto* state = static_cast<const VisitState*>(user);
    // The tile color already carries the node opacity exactly as the stock path computes it.
    state->program->draw(
        state->surfaceWidth, state->surfaceHeight, tile, *state->style, state->nodeOffset, state->style->lineRtlMask,
        1.0F
    );
  }

} // namespace

TypesetTextNode::TypesetTextNode(RenderContext* context, TextNode* source) : m_context(context), m_source(source) {}

void TypesetTextNode::setStyle(const TypesetStyle& style) {
  if (m_style == style) {
    return;
  }
  m_style = style;
  if (m_active) {
    markPaintDirty();
  }
}

void TypesetTextNode::begin() {
  if (m_active || m_source == nullptr) {
    return;
  }
  m_active = true;
  m_source->setVisible(false);
  markPaintDirty();
}

void TypesetTextNode::finish() {
  if (!m_active) {
    return;
  }
  m_active = false;
  if (m_source != nullptr) {
    m_source->setVisible(true);
  }
  markPaintDirty();
}

Vec2 TypesetTextNode::nodeOffset() const noexcept {
  if (m_source == nullptr) {
    return {};
  }
  if (m_source->parent() == parent()) {
    return Vec2{m_source->x() - x(), m_source->y() - y()};
  }
  float sx = 0.0F;
  float sy = 0.0F;
  float nx = 0.0F;
  float ny = 0.0F;
  Node::absolutePosition(m_source, sx, sy);
  Node::absolutePosition(this, nx, ny);
  return Vec2{sx - nx, sy - ny};
}

CairoTextRenderer::LinesMetrics TypesetTextNode::measureLines(float contentScale) const {
  if (m_context == nullptr || m_source == nullptr) {
    return {};
  }
  const TextNode& s = *m_source;
  return m_context->textRenderer().measureLines(
      contentScale, s.text(), s.fontSize() * m_context->textScale(), s.font(), s.maxWidth(), s.maxLines(),
      s.textAlign(), s.ellipsize(), s.useMarkup()
  );
}

void TypesetTextNode::applyGeometry(
    TypesetStyle& style, const CairoTextRenderer::LinesMetrics& metrics, Vec2 nodeOffset
) {
  const int n = std::clamp(static_cast<int>(metrics.lines.size()), 1, 4);
  style.lines = metrics.lines.empty() ? 1 : n;
  style.linePitch = metrics.linePitch > 0.0F ? metrics.linePitch : 1.0F;
  style.xHeight = metrics.xHeight;
  style.firstBaseline = nodeOffset.y;
  style.rtl = false;
  style.lineRtlMask = 0;
  for (int i = 0; i < 4; ++i) {
    const auto u = static_cast<std::size_t>(i);
    if (u < metrics.lines.size() && i < n) {
      const auto& line = metrics.lines[u];
      style.lineInkL[u] = line.inkLeft + nodeOffset.x;
      style.lineInkR[u] = line.inkRight + nodeOffset.x;
      if (line.rtl) {
        style.lineRtlMask |= 1U << i;
      }
    } else if (i > 0) {
      style.lineInkL[u] = style.lineInkL[u - 1];
      style.lineInkR[u] = style.lineInkR[u - 1];
    }
  }
  // More than four lines (never in the toast) share line 3's box.
}

void TypesetTextNode::drawFormation(
    RenderBackend& backend, CairoTextRenderer& text, float contentScale, float textScale, const TextNode& source,
    Vec2 nodeOffset, const TypesetStyle& style, const CustomDrawContext& context, float sourceOpacity,
    GeometryCache& cache
) {
  if (source.text().empty()) {
    return;
  }
  const float fontSize = source.fontSize() * textScale;

  const TypesetStyle* use = &style;
  TypesetStyle filled;
  if (style.linePitch <= 0.0F) {
    if (!cache.valid
        || cache.text != source.text()
        || cache.fontSize != fontSize
        || cache.contentScale != contentScale
        || cache.maxWidth != source.maxWidth()
        || cache.maxLines != source.maxLines()
        || !(cache.font == source.font())) {
      cache.text = source.text();
      cache.fontSize = fontSize;
      cache.contentScale = contentScale;
      cache.maxWidth = source.maxWidth();
      cache.maxLines = source.maxLines();
      cache.font = source.font();
      cache.metrics = text.measureLines(
          contentScale, source.text(), fontSize, source.font(), source.maxWidth(), source.maxLines(),
          source.textAlign(), source.ellipsize(), source.useMarkup()
      );
      cache.valid = true;
    }
    filled = style;
    applyGeometry(filled, cache.metrics, nodeOffset);
    use = &filled;
  }

  auto& program = backend.extension<TypesetProgram>();
  program.ensureInitialized();

  // Same color and opacity math as RenderContext's TextNode case.
  Color color = source.color();
  color.a *= context.opacity * sourceOpacity;

  VisitState state{
      .program = &program,
      .style = use,
      .surfaceWidth = context.surfaceWidth,
      .surfaceHeight = context.surfaceHeight,
      .nodeOffset = nodeOffset,
  };
  const Mat3 textWorld = context.transform * Mat3::translation(nodeOffset.x, nodeOffset.y);
  text.visitTiles(
      contentScale, context.surfaceWidth, context.surfaceHeight, 0.0F, 0.0F, source.text(), fontSize, color, textWorld,
      source.font(), source.maxWidth(), source.maxLines(), source.textAlign(), source.ellipsize(), source.useMarkup(),
      Vec2{context.pixelScaleX, context.pixelScaleY}, &visitTile, &state
  );
}

void TypesetTextNode::draw(RenderBackend& backend, const CustomDrawContext& context) const {
  if (!m_active || m_context == nullptr || m_source == nullptr) {
    return;
  }
  drawFormation(
      backend, m_context->textRenderer(), m_context->frameContentScale(), m_context->frameTextScale(), *m_source,
      nodeOffset(), m_style, context, m_source->opacity(), m_geometry
  );
}

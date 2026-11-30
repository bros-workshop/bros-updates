#pragma once

// BrOS Typeset (bros-prism-toast.patch): optical formation of one text block over its settled raster.
//
// The node is added as a child of a ui Label at the label's text origin. While formation runs it hides the
// label's TextNode and draws the SAME cached Pango raster (same cache entry: same text, font, size, color,
// width, lines, align, ellipsize) through TypesetProgram. When every line has landed, the toast calls
// finish(): the TextNode becomes visible again and this node stops drawing. Layout never changes.
//
// All times are ms on the card's formation clock (shell/notification/prism_timeline.h). The node never
// reads a clock itself.

#include "render/core/color.h"
#include "render/scene/custom_draw_node.h"
#include "render/text/cairo_text_renderer.h"

#include <array>
#include <string>

class RenderContext;
class TextNode;

enum class TypesetTechnique : std::uint8_t {
  Fade = 1,  // soft opacity front over a faint ghost, no light
  Loom = 2,  // threads on metric lines → glyph-rim filaments → fill floods (title)
  Focus = 3,     // spectral rack focus (body)
  Dust = 4,      // luminous grain resolves into text
  Filament = 5,  // hairlines swell, then cool into the glyph
  Weave = 6,     // Loom threads with the Filament glyph core
};

struct TypesetStyle {
  TypesetTechnique technique = TypesetTechnique::Fade;
  float t = 0.0F;                    // formation clock, ms
  int lines = 1;                     // laid-out line count (1..4 used; more lines reuse the last timing)
  float linePitch = 0.0F;            // logical px between baselines
  float firstBaseline = 0.0F;        // logical px from node top to line 0 baseline
  float xHeight = 0.0F;              // logical px (Loom thread line above the baseline)
  std::array<float, 4> lineStart{};  // ms
  std::array<float, 4> lineDur{};    // ms
  std::array<float, 4> lineInkL{};   // ink extents per line, node-local logical px
  std::array<float, 4> lineInkR{};
  bool rtl = false;                  // fronts run right → left (every line)
  unsigned lineRtlMask = 0;          // bit i: line i runs right → left (mixed-direction blocks)
  float energy = 1.0F;               // light strength (title 1.0, body 0.45, quick 0.6)
  float latent = 0.16F;              // ghost alpha ahead of the front
  Color light{0.95F, 0.975F, 1.0F, 1.0F}; // thread/rim halo color
  std::array<Color, 8> spectrum{};   // rainbow mode stops (x-mapped); count 0 = angelic
  int spectrumCount = 0;

  // Glass gate: text is visible only where the Prism front has passed. Card-local geometry.
  float originX = 0.0F;              // node origin in card-local logical px
  float originY = 0.0F;
  float cardW = 0.0F;
  float cardH = 0.0F;
  float glassFront = 1.06F;          // the glass front q ((x+y)/(W+H)); >= 1.06 = everywhere

  // Dissolution: text releases just ahead of the glass dissolve front.
  float dissolve = -1.0F;            // dissolve front q, < 0 = not dissolving
  float textOut = 0.0F;              // global release 0..1 (defocus + fade)

  bool operator==(const TypesetStyle&) const = default;
};

class TypesetTextNode : public CustomDrawNode {
public:
  TypesetTextNode(RenderContext* context, TextNode* source);

  void setStyle(const TypesetStyle& style);
  const TypesetStyle& style() const noexcept { return m_style; }

  // Hide the source TextNode and start drawing through the formation program.
  void begin();
  // Hand back to the stock glyph path: show the TextNode, stop drawing. Idempotent.
  void finish();
  bool active() const noexcept { return m_active; }

  void draw(RenderBackend& backend, const CustomDrawContext& context) const override;

  // Per-line geometry of the source label's settled layout (logical px, TEXT-local: origin = the TextNode's
  // origin, i.e. the logical text start on line 0's baseline). Use it for timing (ink widths). Needs no
  // current GL context. contentScale = the output scale the label renders at (1 is fine for timing).
  CairoTextRenderer::LinesMetrics measureLines(float contentScale = 1.0F) const;

  // Fills style.lines, firstBaseline, linePitch, xHeight, lineInkL/R, rtl, lineRtlMask from `metrics`,
  // converted to node-local px with `nodeOffset` (node-local = text-local + nodeOffset).
  static void applyGeometry(TypesetStyle& style, const CairoTextRenderer::LinesMetrics& metrics, Vec2 nodeOffset);

  // Text-local → node-local offset: the source TextNode's position relative to this node (siblings, or this
  // node anywhere under the same parent without scale/rotation).
  Vec2 nodeOffset() const noexcept;

  // The draw core, usable without a RenderContext (fixture harness). Geometry fields the style leaves unset
  // (linePitch <= 0) are measured at `contentScale` and cached in `cache`.
  struct GeometryCache {
    std::string text;
    float fontSize = 0.0F;
    float contentScale = 0.0F;
    float maxWidth = 0.0F;
    int maxLines = 0;
    TextFont font;
    CairoTextRenderer::LinesMetrics metrics;
    bool valid = false;
  };
  static void drawFormation(
      RenderBackend& backend, CairoTextRenderer& text, float contentScale, float textScale, const TextNode& source,
      Vec2 nodeOffset, const TypesetStyle& style, const CustomDrawContext& context, float sourceOpacity,
      GeometryCache& cache
  );

private:
  RenderContext* m_context = nullptr;
  TextNode* m_source = nullptr;
  TypesetStyle m_style;
  bool m_active = false;
  mutable GeometryCache m_geometry;
};

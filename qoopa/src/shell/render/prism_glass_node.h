#pragma once

// BrOS Prism toast glass (bros-prism-toast.patch). One node per toast card, drawn under the card's
// content. The node's frame is the card rect grown by `bleed` on every side; all geometry in the style
// is in card-local logical pixels (origin = card top-left, NOT the node origin).
//
// The timeline (shell/notification/prism_timeline.h) owns time. This node only paints the values it is
// given: it never reads a clock, so a frozen style renders a frozen frame and costs nothing to keep.

#include "render/core/color.h"
#include "render/scene/custom_draw_node.h"

#include <array>
#include <cstdint>

struct PrismRect {
  float x = 0.0F;
  float y = 0.0F;
  float w = 0.0F;
  float h = 0.0F;
  bool operator==(const PrismRect&) const = default;
};

struct PrismGlassStyle {
  // --- geometry (card-local logical px) ---
  float cardW = 0.0F;
  float cardH = 0.0F;
  float bleed = 24.0F;         // node frame = card grown by this on all sides
  float cutPrimary = 16.0F;    // TL and BR chamfers
  float cutSecondary = 6.0F;   // TR and BL chamfers
  PrismRect well;              // icon well (chamfer 10/3/10/3 scaled to its size); w = 0 → none
  std::array<PrismRect, 4> beds{}; // text-bed rects (feathered); w = 0 → unused
  float logicalScale = 1.0F;   // notification ui scale (scanline pitch is 3 logical px × this)

  // --- material ---
  Color smoke{0.06F, 0.07F, 0.09F, 1.0F}; // deck Surface (rgb), alpha ignored
  float bodyAlpha = 0.66F;                // behind the front; must stay >= 0.55 (compositor blur threshold)
  float bedAlpha = 0.25F;                 // added under text beds
  float keylineAlpha = 0.42F;             // dark outline 1.1..2.6 px outside the silhouette
  Color edge{0.95F, 0.975F, 1.0F, 1.0F};  // rest edge color (angelic white / critical Error)
  Color accent{0.95F, 0.975F, 1.0F, 1.0F};// icon/fuse accent (rainbow mode: deck accent lifted to luma >= 0.5)
  std::array<Color, 8> spectrum{};        // deck rainbow stops (rainbow mode)
  int spectrumCount = 0;                  // 0 = angelic (physical spectrum for optical events)
  bool rainbow = false;                   // edge/trail take the deck spectrum seed→exit
  bool critical = false;                  // Error edge, white core, +0.24 inner glow, no rays/fan

  // --- formation state (all 0..1 unless noted) ---
  float seed = 0.0F;        // seed bloom envelope at the TL facet (0 = off)
  float seedRays = 1.0F;    // 0 disables rays (critical, snap)
  float trace = 1.0F;       // head progress along each half-perimeter (TL facet mid → BR facet mid); 1 = closed
  float heat = 1.0F;        // edge heat multiplier (2.3 while tracing → 1.0 at rest)
  float front = 1.06F;      // crystallization front q in (x+y)/(W+H) units, −0.04..1.06; >= 1.06 = fully formed
  float ripple = 0.0F;      // wake ripple amplitude (0 at rest)
  float fan = 0.0F;         // exit fan envelope at the BR facet
  float wellFlash = 0.0F;   // icon well facet flash
  float rainbowFill = 1.0F; // rainbow mode: 0 = white trail, 1 = settled deck colors
  float scan = 0.0F;        // scanline strength on emissive light (fades to 0 at rest)
  float restrike = 0.0F;    // replacement restrike: light position along the top edge (0..1), 0 = off
  float restrikeE = 0.0F;   // its envelope
  float fuse = -1.0F;       // countdown fuse along the top edge (0..1), < 0 hidden

  // --- dissolution ---
  float dissolve = -1.0F;   // dissolve front q (−0.04..1.06), < 0 = not dissolving; glass ahead remains
  float dissolveGlint = 0.0F; // last glint leaving the BR facet

  bool operator==(const PrismGlassStyle&) const = default;
};

class PrismGlassNode : public CustomDrawNode {
public:
  void setStyle(const PrismGlassStyle& style) {
    if (m_style == style) {
      return;
    }
    m_style = style;
    markPaintDirty();
  }
  const PrismGlassStyle& style() const noexcept { return m_style; }

  void draw(RenderBackend& backend, const CustomDrawContext& context) const override;

private:
  PrismGlassStyle m_style;
};

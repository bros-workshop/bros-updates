#pragma once

// BrOS Prism toast timeline (bros-prism-toast.patch). Pure functions of time: no GL, no Wayland, no clock.
// Every number here is the authoritative spec's (prism-typeset lead SPEC.md §3). Times are milliseconds on the
// card's formation clock unless noted.

#include <cstdint>
#include <vector>

namespace prism {

  enum class Tier : std::uint8_t { Full, Calm, Still };
  enum class Profile : std::uint8_t { Cruise, Snap, Calm, Still };
  enum class DissolveKind : std::uint8_t { Dismiss, Expire, Closed, Interrupt };

  struct Plan {
    Profile profile = Profile::Cruise;
    bool fan = true;      // exit fan allowed (rate limit and urgency decided by the caller)
    bool critical = false;
  };

  // Time scale of a profile relative to Cruise (Snap 0.6, Calm 0.8, Still 0).
  float profileScale(Profile profile);
  Plan makePlan(Tier tier, bool critical, bool rapid, bool overBudget, bool fanAllowed);

  struct GlassSample {
    float seed = 0.0F;
    float seedRays = 1.0F;
    float trace = 1.0F;
    float heat = 1.0F;
    float front = 1.06F;
    float ripple = 0.0F;
    float fan = 0.0F;
    float rainbowFill = 1.0F;
    float scan = 0.0F;
    bool done = true; // every value is at rest
  };

  // Formation length (ms) after which the sample is the rest state.
  float formationEndMs(const Plan& plan);
  GlassSample sampleFormation(const Plan& plan, float tMs);
  // Glass front position q at time t, and its inverse (earliest time the front reaches q).
  float frontAt(const Plan& plan, float tMs);
  float frontTimeFor(const Plan& plan, float q);
  // Icon well flash for a well whose center sits at diagonal coordinate q.
  float wellFlash(const Plan& plan, float tMs, float wellQ);

  // Diagonal coordinate of a card-local point.
  inline float diagonalQ(float x, float y, float cardW, float cardH) {
    const float s = cardW + cardH;
    return s > 0.0F ? (x + y) / s : 0.0F;
  }

  struct LineTiming {
    float start = 0.0F;
    float dur = 0.0F;
  };
  // Typeset line timings (SPEC §3.1): title lines start when the glass reaches their start, +35 lag, +70 per line;
  // body lines start at title0 start + 0.55·dur0 (never before their own glass), +55 per line.
  LineTiming titleLine(const Plan& plan, int index, float glassStartMs, float inkWidthPx);
  LineTiming bodyLine(const Plan& plan, int index, float glassStartMs, LineTiming title0, float inkWidthPx);
  LineTiming metaLine(const Plan& plan, float glassStartMs, float bodyEndMs);
  // Typeset block end (last line end + 120 landing).
  inline float blockEnd(LineTiming last) { return last.start + last.dur + 120.0F; }

  float dissolveDurationMs(DissolveKind kind, float formationAgeMs, bool reducedMotion);
  struct DissolveSample {
    float front = -0.04F; // glass behind this q is gone
    float textOut = 0.0F;
    float glint = 0.0F;
    float lightFade = 1.0F; // multiplies in-flight light (interrupt: exp(−age/90))
  };
  DissolveSample sampleDissolve(DissolveKind kind, float durationMs, float tMs);

  // One strip of the blur/input region (card-local logical px, integers).
  struct Strip {
    int x = 0;
    int y = 0;
    int w = 0;
    int h = 0;
  };
  // The chamfered silhouette clipped to the part the glass occupies: x ≤ front·(W+H) − y (formed) and
  // x ≥ dissolve·(W+H) − y (not yet dissolved; dissolve < 0 = none). Consecutive identical rows merge.
  std::vector<Strip> silhouetteStrips(
      float cardW, float cardH, float cutPrimary, float cutSecondary, float front, float dissolve
  );

  // Countdown fuse quantized to 1/12 steps (SPEC §4.6); < 0 when hidden.
  float quantizedFuse(float remaining);

  // Spectacle budget and burst rules (SPEC §3.5).
  constexpr float kStaggerMs = 90.0F;
  constexpr float kMaxStaggerMs = 180.0F;
  constexpr float kRapidMs = 400.0F;
  constexpr int kMaxCruiseForming = 2;
  constexpr float kFanRateLimitMs = 600.0F;
  constexpr float kUpdateBurstMs = 1000.0F;
  constexpr float kPointerSpeedup = 3.0F;
  constexpr float kRestrikeMs = 240.0F;
  constexpr float kQuickResolveMs = 200.0F;

} // namespace prism

#include "shell/notification/prism_timeline.h"

#include <algorithm>
#include <cmath>

namespace prism {

  namespace {

    float clamp01(float v) { return std::clamp(v, 0.0F, 1.0F); }
    float smoothstep(float a, float b, float x) {
      const float t = clamp01((x - a) / (b - a));
      return t * t * (3.0F - 2.0F * t);
    }
    float outCubic(float k) {
      const float u = 1.0F - clamp01(k);
      return 1.0F - u * u * u;
    }
    float inOutSine(float k) { return 0.5F - 0.5F * std::cos(3.14159265F * clamp01(k)); }
    float inOutCubic(float k) {
      const float x = clamp01(k);
      return x < 0.5F ? 4.0F * x * x * x : 1.0F - std::pow(-2.0F * x + 2.0F, 3.0F) * 0.5F;
    }

    // Cruise constants (SPEC §3.1).
    constexpr float kSeedEnd = 120.0F;
    constexpr float kSeedTau = 45.0F;
    constexpr float kTraceStart = 40.0F;
    constexpr float kTraceDur = 380.0F;
    constexpr float kFrontStart = 60.0F;
    constexpr float kFrontDur = 500.0F;
    constexpr float kFanStart = 420.0F;
    constexpr float kFanPeak = 470.0F;
    constexpr float kFanTau = 120.0F;
    constexpr float kFanEnd = 780.0F;
    constexpr float kHeatTau = 110.0F;
    constexpr float kCruiseEnd = 960.0F;
    constexpr float kFrontMin = -0.04F;
    constexpr float kFrontSpan = 1.10F;

  } // namespace

  float profileScale(Profile profile) {
    switch (profile) {
    case Profile::Cruise:
      return 1.0F;
    case Profile::Snap:
      return 0.6F;
    case Profile::Calm:
      return 0.8F;
    case Profile::Still:
      return 0.0F;
    }
    return 1.0F;
  }

  Plan makePlan(Tier tier, bool critical, bool rapid, bool overBudget, bool fanAllowed) {
    Plan plan;
    plan.critical = critical;
    if (tier == Tier::Still) {
      plan.profile = Profile::Still;
    } else if (critical || rapid || overBudget) {
      plan.profile = Profile::Snap;
    } else if (tier == Tier::Calm) {
      plan.profile = Profile::Calm;
    } else {
      plan.profile = Profile::Cruise;
    }
    plan.fan = fanAllowed && !critical && plan.profile == Profile::Cruise;
    return plan;
  }

  float formationEndMs(const Plan& plan) { return kCruiseEnd * profileScale(plan.profile); }

  float frontAt(const Plan& plan, float tMs) {
    const float s = profileScale(plan.profile);
    if (s <= 0.0F) {
      return 1.06F;
    }
    const float c = tMs / s;
    return kFrontMin + kFrontSpan * outCubic((c - kFrontStart) / kFrontDur);
  }

  float frontTimeFor(const Plan& plan, float q) {
    const float s = profileScale(plan.profile);
    if (s <= 0.0F) {
      return 0.0F;
    }
    const float y = clamp01((q - kFrontMin) / kFrontSpan);
    // outCubic inverse: k = 1 − cbrt(1 − y)
    const float k = 1.0F - std::cbrt(1.0F - y);
    return (kFrontStart + k * kFrontDur) * s;
  }

  GlassSample sampleFormation(const Plan& plan, float tMs) {
    GlassSample out;
    const float s = profileScale(plan.profile);
    if (s <= 0.0F || tMs >= formationEndMs(plan)) {
      return out; // rest
    }
    const float c = std::max(0.0F, tMs / s); // Cruise-equivalent clock
    out.done = false;

    // Seed bloom on the TL facet.
    if (c < kSeedEnd) {
      const float k = c / kSeedEnd;
      out.seed = 1.0F - (1.0F - k) * (1.0F - k);
    } else {
      out.seed = std::exp(-(c - kSeedEnd) / kSeedTau);
    }
    out.seedRays = (plan.critical || plan.profile == Profile::Snap) ? 0.0F : 1.0F;

    out.trace = inOutSine((c - kTraceStart) / kTraceDur);
    const float traceEnd = kTraceStart + kTraceDur;
    out.heat = c < traceEnd ? 2.3F : 1.0F + 1.3F * std::exp(-(c - traceEnd) / kHeatTau);
    out.front = kFrontMin + kFrontSpan * outCubic((c - kFrontStart) / kFrontDur);

    float rippleAmp = 3.0F;
    if (plan.profile == Profile::Snap) {
      rippleAmp = 2.0F;
    } else if (plan.profile == Profile::Calm) {
      rippleAmp = 0.0F;
    }
    out.ripple = rippleAmp * (1.0F - smoothstep(300.0F, 900.0F, c)) * smoothstep(kFrontStart, kFrontStart + 40.0F, c);

    if (plan.fan && c >= kFanStart && c < kFanEnd) {
      out.fan = c < kFanPeak ? smoothstep(kFanStart, kFanPeak, c) : std::exp(-(c - kFanPeak) / kFanTau);
    }
    out.rainbowFill = smoothstep(kFanStart, 720.0F, c);
    out.scan = plan.profile == Profile::Calm ? 0.0F : 1.0F - smoothstep(0.0F, 750.0F, c);
    return out;
  }

  float wellFlash(const Plan& plan, float tMs, float wellQ) {
    const float s = profileScale(plan.profile);
    if (s <= 0.0F) {
      return 0.0F;
    }
    const float tw = frontTimeFor(plan, wellQ);
    if (tMs < tw) {
      return 0.0F;
    }
    return std::exp(-(tMs - tw) / (90.0F * s));
  }

  LineTiming titleLine(const Plan& plan, int index, float glassStartMs, float inkWidthPx) {
    const float s = std::max(profileScale(plan.profile), 0.0F);
    LineTiming t;
    t.start = glassStartMs + (35.0F + 70.0F * static_cast<float>(index)) * s;
    t.dur = std::clamp(inkWidthPx / 1.1F, 160.0F, 340.0F) * s;
    return t;
  }

  LineTiming bodyLine(const Plan& plan, int index, float glassStartMs, LineTiming title0, float inkWidthPx) {
    const float s = std::max(profileScale(plan.profile), 0.0F);
    LineTiming t;
    const float afterTitle = title0.start + 0.55F * title0.dur;
    t.start = std::max(afterTitle, glassStartMs + 35.0F * s) + 55.0F * static_cast<float>(index) * s;
    t.dur = std::clamp(inkWidthPx / 1.35F, 140.0F, 300.0F) * s;
    return t;
  }

  LineTiming metaLine(const Plan& plan, float glassStartMs, float bodyEndMs) {
    const float s = std::max(profileScale(plan.profile), 0.0F);
    LineTiming t;
    t.start = std::max(glassStartMs, bodyEndMs - 60.0F * s);
    t.dur = 160.0F * s;
    return t;
  }

  float dissolveDurationMs(DissolveKind kind, float formationAgeMs, bool reducedMotion) {
    if (reducedMotion) {
      return 0.0F;
    }
    switch (kind) {
    case DissolveKind::Dismiss:
      return 220.0F;
    case DissolveKind::Expire:
      return 420.0F;
    case DissolveKind::Closed:
      return 300.0F;
    case DissolveKind::Interrupt:
      return std::clamp(420.0F * formationAgeMs / 600.0F, 180.0F, 420.0F);
    }
    return 220.0F;
  }

  DissolveSample sampleDissolve(DissolveKind kind, float durationMs, float tMs) {
    DissolveSample out;
    if (durationMs <= 0.0F) {
      out.front = 1.06F;
      out.textOut = 1.0F;
      out.lightFade = 0.0F;
      return out;
    }
    const float k = clamp01(tMs / durationMs);
    // Expiry drains light toward the exit facet before the glass leaves (first 160 of 420 ms).
    const float lead = kind == DissolveKind::Expire ? 0.25F : 0.08F;
    const float g = clamp01((k - lead) / (1.0F - lead));
    out.front = kFrontMin + kFrontSpan * inOutCubic(g);
    out.textOut = smoothstep(0.0F, 0.45F, k);
    out.glint = k > 0.75F ? std::sin(3.14159265F * (k - 0.75F) / 0.25F) : 0.0F;
    out.lightFade = kind == DissolveKind::Interrupt ? std::exp(-tMs / 90.0F) : 1.0F - smoothstep(0.0F, 0.5F, k);
    return out;
  }

  std::vector<Strip> silhouetteStrips(
      float cardW, float cardH, float cutPrimary, float cutSecondary, float front, float dissolve
  ) {
    std::vector<Strip> strips;
    const int W = static_cast<int>(std::ceil(cardW));
    const int H = static_cast<int>(std::ceil(cardH));
    if (W <= 0 || H <= 0 || front <= -0.04F) {
      return strips;
    }
    const float sum = cardW + cardH;
    const bool formed = front >= 1.06F;
    const bool dissolving = dissolve > -0.04F;
    strips.reserve(static_cast<std::size_t>(H));
    int prevL = -1;
    int prevR = -1;
    for (int y = 0; y < H; ++y) {
      const float yc = static_cast<float>(y) + 0.5F;
      float l = 0.0F;
      float r = cardW;
      if (yc < cutPrimary) {
        l = cutPrimary - yc;
      }
      if (yc > cardH - cutSecondary) {
        l = std::max(l, cutSecondary - (cardH - yc));
      }
      if (yc < cutSecondary) {
        r = cardW - (cutSecondary - yc);
      }
      if (yc > cardH - cutPrimary) {
        r = std::min(r, cardW - (cutPrimary - (cardH - yc)));
      }
      if (!formed) {
        r = std::min(r, front * sum - yc);
      }
      if (dissolving) {
        l = std::max(l, dissolve * sum - yc);
      }
      int li = static_cast<int>(std::ceil(l - 0.25F));
      int ri = static_cast<int>(std::floor(r + 0.25F));
      li = std::clamp(li, 0, W);
      ri = std::clamp(ri, 0, W);
      if (ri <= li) {
        prevL = prevR = -1;
        continue;
      }
      if (li == prevL && ri == prevR && !strips.empty() && strips.back().y + strips.back().h == y) {
        strips.back().h += 1;
      } else {
        strips.push_back({li, y, ri - li, 1});
      }
      prevL = li;
      prevR = ri;
    }
    return strips;
  }

  float quantizedFuse(float remaining) {
    if (remaining < 0.0F) {
      return -1.0F;
    }
    return std::ceil(clamp01(remaining) * 12.0F) / 12.0F;
  }

} // namespace prism

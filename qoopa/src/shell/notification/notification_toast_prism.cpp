// BrOS Prism toast presentation (bros-prism-toast.patch). Paint, timeline and regions only: admission, DND,
// actions, expiry, replacement IDs, close reasons, history and sound stay with the stock code paths.

#include "config/config_service.h"
#include "core/deferred_call.h"
#include "core/log.h"
#include "render/animation/motion_service.h"
#include "render/render_context.h"
#include "render/scene/input_area.h"
#include "render/scene/text_node.h"
#include "shell/notification/notification_toast.h"
#include "shell/render/prism_glass_node.h"
#include "shell/render/typeset_text_node.h"
#include "shell/wayland/layer_surface.h"
#include "ui/controls/label.h"
#include "ui/palette.h"
#include "wayland/surface.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <format>
#include <linux/input-event-codes.h>
#include <sstream>

namespace {

  constexpr Logger kPrismLog("notification-prism");

  constexpr float kBleed = 24.0F;
  constexpr float kTopPad = 12.0F;

  float uiScaleOf(const ConfigService* config) {
    if (config == nullptr) {
      return 1.0F;
    }
    return std::max(0.1F, config->config().accessibility.uiScale * config->config().notification.scale);
  }

  float msSince(std::chrono::steady_clock::time_point epoch) {
    return std::chrono::duration<float, std::milli>(std::chrono::steady_clock::now() - epoch).count();
  }

  float smooth(float a, float b, float x) {
    const float t = std::clamp((x - a) / (b - a), 0.0F, 1.0F);
    return t * t * (3.0F - 2.0F * t);
  }

  Color mixColor(const Color& a, const Color& b, float t) {
    return Color{a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a + (b.a - a.a) * t};
  }

  float luma(const Color& c) { return 0.2126F * c.r + 0.7152F * c.g + 0.0722F * c.b; }

  // Lift a color toward white until its luminance reaches `floor` (accent readability on smoked glass).
  Color liftTo(const Color& c, float floor) {
    Color out = c;
    for (int i = 0; i < 12 && luma(out) < floor; ++i) {
      out = mixColor(out, Color{1.0F, 1.0F, 1.0F, c.a}, 0.12F);
    }
    return out;
  }

  // Position of `node` relative to `root` (sums local offsets up the parent chain).
  bool positionIn(const Node* node, const Node* root, float& outX, float& outY) {
    float x = 0.0F;
    float y = 0.0F;
    for (const Node* n = node; n != nullptr; n = n->parent()) {
      if (n == root) {
        outX = x;
        outY = y;
        return true;
      }
      x += n->x();
      y += n->y();
    }
    return false;
  }

} // namespace

// --- configuration ---

bool NotificationToast::prismActive() const {
  return m_config != nullptr && m_config->config().notification.brosStyle == "prism";
}

prism::Tier NotificationToast::prismTier() const {
  if (!MotionService::instance().enabled()) {
    return prism::Tier::Still;
  }
  const std::string motion = m_config != nullptr ? m_config->config().notification.brosMotion : std::string("full");
  if (motion == "still" || m_prismTierOverride == prism::Tier::Still) {
    return prism::Tier::Still;
  }
  if (motion == "calm" || m_prismTierOverride == prism::Tier::Calm) {
    return prism::Tier::Calm;
  }
  return prism::Tier::Full;
}

void NotificationToast::setPrismTierOverride(std::optional<std::string> tier) {
  if (!tier.has_value() || *tier == "config") {
    m_prismTierOverride.reset();
  } else if (*tier == "still") {
    m_prismTierOverride = prism::Tier::Still;
  } else if (*tier == "calm") {
    m_prismTierOverride = prism::Tier::Calm;
  } else {
    m_prismTierOverride = prism::Tier::Full;
  }
  kPrismLog.debug("prism tier override {}", tier.value_or("config"));
}

float NotificationToast::prismBleed(float scale) const { return prismActive() ? kBleed * scale : 0.0F; }

float NotificationToast::prismTopPad(float scale) const { return prismActive() ? kTopPad * scale : 0.0F; }

// --- admission ---

void NotificationToast::prismOnAdmit(PopupEntry& entry) {
  entry.prism = prismActive();
  if (!entry.prism) {
    return;
  }
  if (!m_prismTestClock && std::getenv("NOCTALIA_PRISM_TESTCLOCK") != nullptr) {
    m_prismTestClock = std::string_view(std::getenv("NOCTALIA_PRISM_TESTCLOCK")) == "1";
  }
  const auto& cfg = m_config->config().notification;
  entry.prismClockRate = std::clamp(cfg.brosPrismSpeed, 5, 200) / 100.0F;
  if (const char* speed = std::getenv("NOCTALIA_PRISM_SPEED"); speed != nullptr) {
    const float previewRate = static_cast<float>(std::atof(speed));
    if (std::isfinite(previewRate) && previewRate > 0.0F) {
      entry.prismClockRate = std::clamp(previewRate, 0.05F, 4.0F);
    }
  }

  const float now = msSince(m_prismEpoch);
  const bool critical = entry.urgency == Urgency::Critical;
  const auto lastAdmit = m_prismLastAdmit;
  m_prismLastAdmit = std::chrono::steady_clock::now();
  const bool rapid = lastAdmit.time_since_epoch().count() != 0
      && std::chrono::duration<float, std::milli>(m_prismLastAdmit - lastAdmit).count() < prism::kRapidMs;
  int cruiseForming = 0;
  for (const auto& other : m_entries) {
    if (other.prism && !other.prismFormed && !other.exiting && other.prismPlan.profile == prism::Profile::Cruise) {
      ++cruiseForming;
    }
  }
  const bool overBudget = cruiseForming >= prism::kMaxCruiseForming;
  const bool fanAllowed = cfg.brosPrismFan > 0 && now - m_prismLastFanMs >= prism::kFanRateLimitMs;
  entry.prismPlan = prism::makePlan(prismTier(), critical, rapid, overBudget, fanAllowed);
  if (critical) {
    entry.prismClockRate = std::max(1.0F, entry.prismClockRate);
  }
  if (entry.displayDurationMs > 0) {
    // Keep short-lived notifications readable before their native expiry.
    const float formationBudget = std::max(1.0F, static_cast<float>(entry.displayDurationMs) * 0.55F - prism::kMaxStaggerMs);
    entry.prismClockRate = std::max(entry.prismClockRate, prism::formationEndMs(entry.prismPlan) / formationBudget);
  }
  if (entry.prismPlan.fan) {
    m_prismLastFanMs = now;
  }

  float start = now;
  if (!critical && entry.prismPlan.profile != prism::Profile::Still) {
    start = std::min(std::max(now, m_prismLastStartMs + prism::kStaggerMs), now + prism::kMaxStaggerMs);
  }
  m_prismLastStartMs = start;
  entry.prismDelayMs = m_prismTestClock ? 0.0F : (start - now) * entry.prismClockRate;
  entry.prismT = 0.0F;
  entry.prismFormed = entry.prismPlan.profile == prism::Profile::Still;
  // Formation end; Typeset tracks extend it once the card is laid out (prismFinishCard).
  entry.prismEndMs = entry.prismDelayMs + prism::formationEndMs(entry.prismPlan);
  kPrismLog.debug(
      "prism admit #{} profile={} delay={:.0f} fan={}", entry.notificationId, static_cast<int>(entry.prismPlan.profile),
      entry.prismDelayMs, entry.prismPlan.fan
  );
}

// --- card construction ---

void NotificationToast::prismFinishCard(
    Instance& /*inst*/, Instance::CardState& cs, const PopupEntry& entry, Node* cardRoot, Node* /*foreground*/,
    Node* iconSlot, float cardW, float cardH
) {
  if (cs.glass == nullptr) {
    return;
  }
  const float scale = uiScaleOf(m_config);
  const float bleed = kBleed * scale;
  cs.glass->setPosition(-bleed, -bleed);
  cs.glass->setSize(cardW + bleed * 2.0F, cardH + bleed * 2.0F);

  PrismGlassStyle style;
  style.cardW = cardW;
  style.cardH = cardH;
  style.bleed = bleed;
  const auto& cfg = m_config->config().notification;
  style.cutPrimary = std::min(cfg.brosPrismPrimaryCut * scale, cardH * 0.30F);
  style.cutSecondary = std::min(cfg.brosPrismSecondaryCut * scale, cardH * 0.22F);
  style.bodyAlpha = cfg.brosPrismGlass / 100.0F;
  style.bedAlpha = cfg.brosPrismTextBed / 100.0F;
  style.keylineAlpha = cfg.brosPrismKeyline / 100.0F;
  style.logicalScale = scale;

  const Color surface = resolveColorSpec(colorSpecFromRole(ColorRole::Surface));
  style.smoke = surface;
  const bool deckTint = cfg.brosTint == "deck";
  int stops = 0;
  for (const auto& hexValue : cfg.brosSpectrum) {
    if (stops >= 8) {
      break;
    }
    if (hexValue.size() >= 7 && hexValue[0] == '#') {
      style.spectrum[static_cast<std::size_t>(stops++)] = hex(hexValue);
    }
  }
  style.spectrumCount = stops;
  style.rainbow = deckTint && stops > 0;
  style.critical = entry.urgency == Urgency::Critical;
  if (style.critical) {
    style.edge = resolveColorSpec(colorSpecFromRole(ColorRole::Error));
    style.accent = style.edge;
  } else {
    style.edge = Color{0.95F, 0.975F, 1.0F, 1.0F};
    const Color primary = resolveColorSpec(colorSpecFromRole(ColorRole::Primary));
    style.accent = deckTint ? liftTo(primary, 0.50F) : style.edge;
  }

  const float sum = cardW + cardH;
  cs.icon = iconSlot;
  if (iconSlot != nullptr) {
    float ix = 0.0F;
    float iy = 0.0F;
    if (positionIn(iconSlot, cardRoot, ix, iy)) {
      style.well = PrismRect{ix, iy, iconSlot->width(), iconSlot->height()};
      cs.wellQ = (ix + iconSlot->width() * 0.5F + iy + iconSlot->height() * 0.5F) / sum;
    }
  }
  std::size_t bed = 0;
  for (std::size_t i = 0; i < cs.labels.size(); ++i) {
    Label* label = cs.labels[i];
    if (label == nullptr || !label->visible()) {
      cs.labelQ[i] = 0.0F;
      continue;
    }
    float lx = 0.0F;
    float ly = 0.0F;
    if (!positionIn(label, cardRoot, lx, ly)) {
      continue;
    }
    const float fontPx = label->fontSize();
    const int lines = std::max(1, static_cast<int>(std::lround(label->height() / std::max(1.0F, fontPx * 1.3F))));
    cs.labelLines[i] = lines;
    cs.labelInk[i] = label->width();
    cs.labelQ[i] = (lx + ly + std::min(label->height(), fontPx)) / sum;
    if (bed < style.beds.size() && m_renderContext != nullptr) {
      // Beds hug the ink (labels stretch to the column width; a full-width bed reads as a slab on white pages).
      const TextNode* tn = label->textNode();
      const auto lm = m_renderContext->textRenderer().measureLines(
          1.0F, tn->text(), tn->fontSize(), tn->font(), tn->maxWidth(), tn->maxLines(), tn->textAlign(), tn->ellipsize(),
          tn->useMarkup()
      );
      float inkL = 1e9F;
      float inkR = -1e9F;
      for (const auto& line : lm.lines) {
        inkL = std::min(inkL, line.inkLeft);
        inkR = std::max(inkR, line.inkRight);
      }
      if (inkR > inkL) {
        const float pad = 4.0F * scale;
        const float ox = lx + label->textOriginX();
        style.beds[bed++] = PrismRect{ox + inkL - pad, ly - pad * 0.5F, inkR - inkL + pad * 2.0F, label->height() + pad};
      }
    }
  }
  if (cs.actionsRowNode != nullptr) {
    float ax = 0.0F;
    float ay = 0.0F;
    if (positionIn(cs.actionsRowNode, cardRoot, ax, ay)) {
      cs.actionsQ = (ax + ay) / sum;
    }
  }
  if (cs.closeButton != nullptr) {
    cs.closeQ = (cs.closeButton->x() + cs.closeButton->y()) / sum;
  }
  cs.glass->setStyle(style);

  // Typeset: title (Loom), body (Focus), meta (Fade) form over their own settled rasters while the card forms.
  // Replacement re-resolves only the changed blocks with the quick variant. Still/reduced motion: none.
  auto& mutableEntry = const_cast<PopupEntry&>(entry);
  const prism::Plan& plan = entry.prismPlan;
  if (plan.profile == prism::Profile::Still || m_renderContext == nullptr) {
    return;
  }
  const float delay = entry.prismDelayMs;
  const float tfNow = entry.prismT - delay;
  float typesetEnd = 0.0F;
  prism::LineTiming title0{};
  for (std::size_t i = 0; i < cs.labels.size(); ++i) {
    Label* label = cs.labels[i];
    if (label == nullptr || !label->visible() || label->textNode() == nullptr) {
      continue;
    }
    const bool resolving = entry.prismResolveT[i] >= 0.0F && tfNow - entry.prismResolveT[i] < 400.0F;
    // Unchanged blocks never re-form: once formation has passed (or after a replacement), they stay settled.
    if (!resolving && (entry.prismFormed || tfNow >= prism::formationEndMs(plan))) {
      continue;
    }
    const std::string& technique = resolving ? cfg.brosPrismReplacement
        : i == 0 ? cfg.brosPrismTitle : i == 1 ? cfg.brosPrismBody : cfg.brosPrismMeta;
    if (technique == "off") {
      continue;
    }
    float lx = 0.0F;
    float ly = 0.0F;
    if (!positionIn(label, cardRoot, lx, ly)) {
      continue;
    }
    auto* ts = static_cast<TypesetTextNode*>(
        label->addChild(std::make_unique<TypesetTextNode>(m_renderContext, label->textNode()))
    );
    ts->setPosition(0.0F, 0.0F);
    ts->setSize(label->width(), label->height());
    TypesetStyle tstyle;
    const auto metrics = ts->measureLines(1.0F);
    TypesetTextNode::applyGeometry(tstyle, metrics, ts->nodeOffset());
    tstyle.originX = lx;
    tstyle.originY = ly;
    tstyle.cardW = cardW;
    tstyle.cardH = cardH;
    tstyle.light = style.critical ? style.edge : Color{0.95F, 0.975F, 1.0F, 1.0F};
    if (style.rainbow) {
      tstyle.spectrum = style.spectrum;
      tstyle.spectrumCount = style.spectrumCount;
    }
    const bool snap = plan.profile == prism::Profile::Snap;
    if (resolving) {
      tstyle.technique = TypesetTechnique::Focus;
      tstyle.energy = 0.6F;
      tstyle.latent = 0.0F;
    } else if (i == 0) {
      tstyle.technique = plan.profile == prism::Profile::Calm ? TypesetTechnique::Fade : TypesetTechnique::Loom;
      tstyle.energy = snap ? 0.6F : 1.0F;
      tstyle.latent = snap ? 0.45F : (plan.profile == prism::Profile::Calm ? 0.30F : 0.16F);
    } else if (i == 1) {
      tstyle.technique = TypesetTechnique::Focus;
      tstyle.energy = 0.45F;
      tstyle.latent = 0.30F;
    } else {
      tstyle.technique = TypesetTechnique::Fade;
      tstyle.energy = 0.0F;
      tstyle.latent = 0.20F;
    }
    if (technique == "loom") {
      tstyle.technique = TypesetTechnique::Loom;
    } else if (technique == "focus") {
      tstyle.technique = TypesetTechnique::Focus;
    } else if (technique == "fade") {
      tstyle.technique = TypesetTechnique::Fade;
    } else if (technique == "dust") {
      tstyle.technique = TypesetTechnique::Dust;
    } else if (technique == "filament") {
      tstyle.technique = TypesetTechnique::Filament;
    } else if (technique == "weave") {
      tstyle.technique = TypesetTechnique::Weave;
    }
    if (i >= 2 && technique != "auto" && technique != "fade") {
      tstyle.energy = 0.45F;
    }
    tstyle.energy *= cfg.brosPrismTextEnergy / 100.0F;
    tstyle.latent = std::clamp(tstyle.latent * cfg.brosPrismTextGhost / 100.0F, 0.0F, 1.0F);
    const int lines = std::clamp(tstyle.lines, 1, 4);
    prism::LineTiming last{};
    for (int li = 0; li < lines; ++li) {
      const auto k = static_cast<std::size_t>(li);
      const float ink = std::max(1.0F, tstyle.lineInkR[k] - tstyle.lineInkL[k]);
      const float qx = lx + (tstyle.rtl ? tstyle.lineInkR[k] : tstyle.lineInkL[k]);
      const float qy = ly + tstyle.firstBaseline + tstyle.linePitch * static_cast<float>(li);
      const float glassT = prism::frontTimeFor(plan, (qx + qy) / sum);
      prism::LineTiming lt{};
      if (resolving) {
        lt.start = entry.prismResolveT[i] + 40.0F * static_cast<float>(li);
        lt.dur = prism::kQuickResolveMs;
      } else if (i == 0) {
        lt = prism::titleLine(plan, li, glassT - 35.0F * prism::profileScale(plan.profile) * static_cast<float>(li > 0), ink);
        if (li == 0) {
          title0 = lt;
        }
      } else if (i == 1) {
        lt = prism::bodyLine(plan, li, glassT, title0, ink);
      } else {
        lt = prism::metaLine(plan, glassT, typesetEnd - 120.0F);
      }
      tstyle.lineStart[k] = lt.start;
      tstyle.lineDur[k] = lt.dur;
      last = lt;
    }
    typesetEnd = std::max(typesetEnd, prism::blockEnd(last));
    tstyle.t = tfNow;
    tstyle.glassFront = entry.prismFormed ? 1.06F : prism::frontAt(plan, tfNow);
    ts->setStyle(tstyle);
    ts->begin();
    cs.typeset[i] = ts;
  }
  if (typesetEnd > 0.0F) {
    mutableEntry.prismEndMs = std::max(mutableEntry.prismEndMs, delay + typesetEnd);
  }
}

// --- per-frame state ---

void NotificationToast::prismApply(Instance& inst, Instance::CardState& cs, PopupEntry& entry) {
  if (cs.glass == nullptr) {
    return;
  }
  const prism::Plan& plan = entry.prismPlan;
  float clock = entry.prismT;
  if (m_prismTestClock && m_prismTestFormT >= 0.0F) {
    clock = entry.prismDelayMs + m_prismTestFormT;
  }
  const float tf = entry.prismFormed && !(m_prismTestClock && m_prismTestFormT >= 0.0F) ? 1e6F : clock - entry.prismDelayMs;
  const prism::GlassSample g = prism::sampleFormation(plan, std::max(-1.0F, tf));
  const bool notStarted = tf < 0.0F && plan.profile != prism::Profile::Still;

  const auto& cfg = m_config->config().notification;
  PrismGlassStyle style = cs.glass->style();
  style.seed = notStarted ? 0.0F : g.seed * cfg.brosPrismSeed / 100.0F;
  style.seedRays = g.seedRays;
  style.trace = notStarted ? 0.0F : g.trace;
  style.heat = g.heat;
  style.front = notStarted ? -0.04F : g.front;
  style.ripple = g.ripple * cfg.brosPrismRipple / 100.0F;
  style.fan = g.fan * cfg.brosPrismFan / 100.0F;
  style.rainbowFill = g.rainbowFill;
  style.scan = g.scan * cfg.brosPrismScan / 100.0F;
  style.wellFlash = notStarted ? 0.0F : prism::wellFlash(plan, tf, cs.wellQ) * cfg.brosPrismIconFlash / 100.0F;
  style.fuse = cfg.brosPrismFuse ? entry.prismFuse : -1.0F;

  // Replacement restrike (light only).
  style.restrike = 0.0F;
  style.restrikeE = 0.0F;
  if (entry.prismRestrikeT >= 0.0F) {
    const float k = (clock - entry.prismRestrikeT) / prism::kRestrikeMs;
    if (k >= 0.0F && k <= 1.0F) {
      style.restrike = k;
      style.restrikeE = std::sin(3.14159265F * k) * cfg.brosPrismRestrike / 100.0F;
    }
  }

  // Dissolution (real, or the test clock's cosmetic seek).
  float textOut = 0.0F;
  style.dissolve = -1.0F;
  style.dissolveGlint = 0.0F;
  const bool testDissolve = m_prismTestClock && m_prismTestDissolveT >= 0.0F && !entry.prismDissolving;
  if (entry.prismDissolving || testDissolve) {
    const auto kind = testDissolve ? prism::DissolveKind::Expire : entry.prismDissolveKind;
    const float dur = testDissolve ? prism::dissolveDurationMs(kind, 1e6F, false) : entry.prismDissolveDur;
    const float dt = testDissolve ? m_prismTestDissolveT : entry.prismDissolveT;
    const prism::DissolveSample d = prism::sampleDissolve(kind, dur, dt);
    style.dissolve = d.front;
    style.dissolveGlint = d.glint * cfg.brosPrismExitGlint / 100.0F;
    style.seed *= d.lightFade;
    style.fan *= d.lightFade;
    style.heat = 1.0F + (style.heat - 1.0F) * d.lightFade;
    style.ripple *= d.lightFade;
    textOut = d.textOut;
  }
  cs.glass->setStyle(style);

  // Text: Typeset nodes when present, otherwise a glass-gated reveal of the stock labels.
  const float dissolveFront = style.dissolve;
  for (std::size_t i = 0; i < cs.labels.size(); ++i) {
    Label* label = cs.labels[i];
    if (label == nullptr) {
      continue;
    }
    float leave = 1.0F - textOut;
    if (dissolveFront > -0.04F) {
      leave *= 1.0F - smooth(cs.labelQ[i] - 0.10F, cs.labelQ[i] - 0.02F, dissolveFront);
    }
    TypesetTextNode* ts = cs.typeset[i];
    if (ts != nullptr && ts->active()) {
      TypesetStyle tstyle = ts->style();
      tstyle.t = tf;
      tstyle.glassFront = style.front;
      tstyle.dissolve = style.dissolve;
      tstyle.textOut = textOut;
      ts->setStyle(tstyle);
      const float end = tstyle.lineStart[static_cast<std::size_t>(std::clamp(tstyle.lines - 1, 0, 3))]
          + tstyle.lineDur[static_cast<std::size_t>(std::clamp(tstyle.lines - 1, 0, 3))] + 120.0F;
      if (tf >= end && style.dissolve < -0.039F) {
        ts->finish();
      }
      label->setOpacity(1.0F);
      continue;
    }
    const float appear = plan.profile == prism::Profile::Still ? 1.0F : smooth(cs.labelQ[i] + 0.01F, cs.labelQ[i] + 0.10F, style.front);
    label->setOpacity(appear * std::clamp(leave, 0.0F, 1.0F));
  }

  // Controls step in with the glass (never formed) and leave with it.
  const auto stepFor = [&](float q) {
    float v = style.front >= q + 0.02F ? 1.0F : 0.0F;
    if (dissolveFront > -0.04F && dissolveFront >= q - 0.02F) {
      v = 0.0F;
    }
    return v;
  };
  if (cs.actionsRowNode != nullptr) {
    cs.actionsRowNode->setOpacity(stepFor(cs.actionsQ));
  }
  if (cs.closeButton != nullptr) {
    cs.closeButton->setOpacity(stepFor(cs.closeQ));
  }
  if (cs.icon != nullptr) {
    // The icon is lit by the front crossing its well, and leaves with the glass.
    float v = plan.profile == prism::Profile::Still ? 1.0F : smooth(cs.wellQ - 0.03F, cs.wellQ + 0.03F, style.front);
    if (dissolveFront > -0.04F) {
      v *= 1.0F - smooth(cs.wellQ - 0.06F, cs.wellQ, dissolveFront);
    }
    cs.icon->setOpacity(v);
  }
  if (inst.surface != nullptr) {
    inst.surface->requestRedraw();
  }
}

void NotificationToast::prismApplyAll(uint32_t notificationId) {
  auto* entry = findEntry(notificationId);
  if (entry == nullptr || !entry->prism) {
    return;
  }
  for (auto& inst : m_instances) {
    if (auto* cs = findCardState(*inst, notificationId); cs != nullptr && cs->cardNode != nullptr) {
      prismApply(*inst, *cs, *entry);
      updateInputRegion(*inst);
    }
  }
}

void NotificationToast::prismAttach(Instance& inst, std::size_t entryIndex) {
  auto& entry = m_entries[entryIndex];
  auto& cs = inst.cards[entryIndex];
  if (!entry.prism || cs.glass == nullptr) {
    return;
  }
  // Typeset blocks: title (Loom), body (Focus), meta (Fade) — only while the entry is still forming.
  // (Filled by the Typeset integration; absent nodes fall back to the glass-gated reveal.)
  prismApply(inst, cs, entry);
  if (entry.prismDissolving) {
    return;
  }
  prismStartDriver(inst, entryIndex);
}

void NotificationToast::prismStartDriver(Instance& inst, std::size_t entryIndex) {
  auto& entry = m_entries[entryIndex];
  auto& cs = inst.cards[entryIndex];
  if (cs.prismAnimId != 0) {
    inst.animations.cancel(cs.prismAnimId);
    cs.prismAnimId = 0;
  }
  if (m_prismTestClock && m_prismTestFormT >= 0.0F) {
    return; // frozen by the test clock
  }
  // Formation, a replacement's quick re-resolve and its restrike all run on the same clock up to prismEndMs.
  float target = std::max(entry.prismT, entry.prismEndMs);
  if (entry.prismRestrikeT >= 0.0F) {
    target = std::max(target, entry.prismRestrikeT + prism::kRestrikeMs);
  }
  if (target <= entry.prismT + 0.5F) {
    entry.prismFormed = true;
    prismApply(inst, cs, entry);
    return;
  }
  const float speed = entry.prismSpeed * entry.prismClockRate;
  const uint32_t id = entry.notificationId;
  Instance* instPtr = &inst;
  cs.prismAnimId = inst.animations.animateTimer(
      entry.prismT, target, (target - entry.prismT) / speed, Easing::Linear,
      [this, instPtr, id](float v) {
        auto* e = findEntry(id);
        auto* state = findCardState(*instPtr, id);
        if (e == nullptr || state == nullptr || state->cardNode == nullptr) {
          return;
        }
        e->prismT = std::max(e->prismT, v);
        prismApply(*instPtr, *state, *e);
        updateInputRegion(*instPtr);
      },
      [this, instPtr, id] {
        auto* e = findEntry(id);
        auto* state = findCardState(*instPtr, id);
        if (state != nullptr) {
          state->prismAnimId = 0;
        }
        if (e == nullptr || state == nullptr || state->cardNode == nullptr) {
          return;
        }
        if (e->prismT >= e->prismEndMs - 0.5F) {
          e->prismFormed = true;
        }
        if (e->prismRestrikeT >= 0.0F && e->prismT >= e->prismRestrikeT + prism::kRestrikeMs) {
          e->prismRestrikeT = -1.0F;
        }
        prismApply(*instPtr, *state, *e);
        updateInputRegion(*instPtr);
        kPrismLog.debug("prism #{} at rest t={:.0f}", id, e->prismT);
      },
      cs.cardNode
  );
}

// --- dissolution ---

float NotificationToast::prismExitDurationMs(const PopupEntry& entry) const { return entry.prismDissolveDur; }

void NotificationToast::prismBeginDissolve(Instance& inst, std::size_t entryIndex) {
  auto& entry = m_entries[entryIndex];
  auto& cs = inst.cards[entryIndex];
  if (cs.prismAnimId != 0) {
    inst.animations.cancel(cs.prismAnimId);
    cs.prismAnimId = 0;
  }
  const uint32_t id = entry.notificationId;
  if (entry.prismDissolveDur <= 0.0F) {
    DeferredCall::callLater([this, id] { finishRemoval(id); });
    return;
  }
  Instance* instPtr = &inst;
  prismApply(inst, cs, entry);
  updateInputRegion(inst);
  cs.exitAnimId = inst.animations.animateTimer(
      0.0F, entry.prismDissolveDur, entry.prismDissolveDur / entry.prismClockRate, Easing::Linear,
      [this, instPtr, id](float v) {
        auto* e = findEntry(id);
        auto* state = findCardState(*instPtr, id);
        if (e == nullptr || state == nullptr || state->cardNode == nullptr) {
          return;
        }
        e->prismDissolveT = v;
        prismApply(*instPtr, *state, *e);
        updateInputRegion(*instPtr);
      },
      [this, instPtr, id] {
        if (auto* state = findCardState(*instPtr, id); state != nullptr) {
          state->exitAnimId = 0;
        }
        DeferredCall::callLater([this, id] { finishRemoval(id); });
      },
      cs.cardNode
  );
  inst.surface->requestRedraw();
}

// --- replacement, pointer, countdown ---

void NotificationToast::prismOnUpdated(PopupEntry& entry, bool titleChanged, bool bodyChanged, bool metaChanged) {
  if (!entry.prism) {
    return;
  }
  const auto now = std::chrono::steady_clock::now();
  std::erase_if(entry.prismUpdates, [now](const auto& t) {
    return std::chrono::duration<float, std::milli>(now - t).count() > prism::kUpdateBurstMs;
  });
  entry.prismUpdates.push_back(now);
  const bool burst = entry.prismUpdates.size() >= 2;
  const bool textChanged = titleChanged || bodyChanged || metaChanged;
  if (!textChanged || burst || prismTier() == prism::Tier::Still) {
    return; // in place, instant swap
  }
  entry.prismRestrikeT = entry.prismT;
  const float tf = entry.prismT - entry.prismDelayMs;
  entry.prismResolveT = {titleChanged ? tf : -1.0F, bodyChanged ? tf : -1.0F, metaChanged ? tf : -1.0F};
  entry.prismEndMs = std::max(entry.prismEndMs, entry.prismT + prism::kQuickResolveMs + 240.0F);
  entry.prismFormed = false; // the clock runs on through the re-resolve; the glass is past formation, so it stays at rest
  if (entry.prismFormed) {
    entry.prismEndMs = std::max(entry.prismEndMs, entry.prismT + prism::kRestrikeMs);
  }
}

void NotificationToast::prismPointerEnter(uint32_t notificationId) {
  auto* entry = findEntry(notificationId);
  if (entry == nullptr || !entry->prism || entry->prismFormed || entry->prismDissolving || entry->exiting) {
    return;
  }
  if (entry->prismSpeed >= prism::kPointerSpeedup) {
    return;
  }
  entry->prismSpeed = prism::kPointerSpeedup;
  for (auto& inst : m_instances) {
    for (std::size_t i = 0; i < inst->cards.size() && i < m_entries.size(); ++i) {
      if (m_entries[i].notificationId == notificationId && inst->cards[i].cardNode != nullptr) {
        prismStartDriver(*inst, i);
      }
    }
  }
}

void NotificationToast::prismSetFuse(uint32_t notificationId, float remaining) {
  auto* entry = findEntry(notificationId);
  if (entry == nullptr || !entry->prism) {
    return;
  }
  const float q = prism::quantizedFuse(remaining);
  if (q == entry->prismFuse) {
    return;
  }
  entry->prismFuse = q;
  for (auto& inst : m_instances) {
    if (auto* cs = findCardState(*inst, notificationId); cs != nullptr && cs->glass != nullptr) {
      PrismGlassStyle style = cs->glass->style();
      style.fuse = q;
      cs->glass->setStyle(style);
      if (inst->surface != nullptr) {
        inst->surface->requestRedraw();
      }
    }
  }
}

bool NotificationToast::prismActionLive(uint32_t notificationId) const {
  const PopupEntry* entry = nullptr;
  std::size_t index = 0;
  for (std::size_t i = 0; i < m_entries.size(); ++i) {
    if (m_entries[i].notificationId == notificationId) {
      entry = &m_entries[i];
      index = i;
      break;
    }
  }
  if (entry == nullptr || !entry->prism) {
    return true;
  }
  if (entry->prismDissolving) {
    return false;
  }
  for (const auto& inst : m_instances) {
    if (index < inst->cards.size() && inst->cards[index].actionsRowNode != nullptr) {
      if (inst->cards[index].actionsRowNode->opacity() > 0.5F) {
        return true;
      }
    }
  }
  return false;
}

// --- regions ---

bool NotificationToast::prismAppendRegions(
    Instance& inst, std::vector<InputRect>& input, std::vector<InputRect>& blur
) const {
  std::vector<int> key;
  for (std::size_t i = 0; i < inst.cards.size(); ++i) {
    const auto& card = inst.cards[i];
    if (card.cardNode == nullptr || card.cardNode->width() <= 0.5F || card.cardNode->height() <= 0.5F) {
      continue;
    }
    const bool isPrism = i < m_entries.size() && m_entries[i].prism && card.glass != nullptr;
    const int rx = static_cast<int>(std::floor(card.cardNode->x()));
    const int ry = static_cast<int>(std::floor(card.cardNode->y()));
    const int rw = std::max(1, static_cast<int>(std::ceil(card.cardNode->width())));
    const int rh = std::max(1, static_cast<int>(std::ceil(card.cardNode->height())));
    if (!isPrism) {
      input.push_back({rx, ry, rw, rh});
      auto strips = Surface::tessellateRoundedRect(rx, ry, rw, rh, Style::scaledRadiusXl(uiScaleOf(m_config)));
      blur.insert(blur.end(), strips.begin(), strips.end());
      continue;
    }
    if (!m_entries[i].prismDissolving) {
      input.push_back({rx, ry, rw, rh});
    }
    const PrismGlassStyle& s = card.glass->style();
    for (const auto& strip : prism::silhouetteStrips(s.cardW, s.cardH, s.cutPrimary, s.cutSecondary, s.front, s.dissolve)) {
      blur.push_back({rx + strip.x, ry + strip.y, strip.w, strip.h});
    }
  }
  key.reserve((input.size() + blur.size()) * 4 + 1);
  for (const auto& r : input) {
    key.insert(key.end(), {r.x, r.y, r.width, r.height});
  }
  key.push_back(-1);
  for (const auto& r : blur) {
    key.insert(key.end(), {r.x, r.y, r.width, r.height});
  }
  if (key == inst.lastPrismRegionKey) {
    return false;
  }
  inst.lastPrismRegionKey = std::move(key);
  return true;
}

// --- test clock ---

std::string NotificationToast::prismTestCommand(const std::string& args) {
  if (!m_prismTestClock) {
    const char* env = std::getenv("NOCTALIA_PRISM_TESTCLOCK");
    m_prismTestClock = env != nullptr && std::string_view(env) == "1";
  }
  if (!m_prismTestClock) {
    return "error: test clock disabled (start with NOCTALIA_PRISM_TESTCLOCK=1)\n";
  }
  std::istringstream in(args);
  std::string cmd;
  in >> cmd;
  const auto applyAll = [this] {
    for (auto& inst : m_instances) {
      for (std::size_t i = 0; i < inst->cards.size() && i < m_entries.size(); ++i) {
        if (inst->cards[i].cardNode != nullptr && m_entries[i].prism) {
          if (inst->cards[i].prismAnimId != 0) {
            inst->animations.cancel(inst->cards[i].prismAnimId);
            inst->cards[i].prismAnimId = 0;
          }
          prismApply(*inst, inst->cards[i], m_entries[i]);
        }
      }
      updateInputRegion(*inst);
    }
  };
  if (cmd == "form") {
    float ms = 0.0F;
    in >> ms;
    m_prismTestFormT = std::max(0.0F, ms);
    m_prismTestDissolveT = -1.0F;
    applyAll();
    return "ok\n";
  }
  if (cmd == "dissolve") {
    float ms = 0.0F;
    in >> ms;
    m_prismTestFormT = 1e5F;
    m_prismTestDissolveT = std::max(0.0F, ms);
    applyAll();
    return "ok\n";
  }
  if (cmd == "live") {
    m_prismTestFormT = -1.0F;
    m_prismTestDissolveT = -1.0F;
    for (auto& inst : m_instances) {
      for (std::size_t i = 0; i < inst->cards.size() && i < m_entries.size(); ++i) {
        if (inst->cards[i].cardNode != nullptr && m_entries[i].prism) {
          prismApply(*inst, inst->cards[i], m_entries[i]);
          prismStartDriver(*inst, i);
        }
      }
      updateInputRegion(*inst);
    }
    return "ok\n";
  }
  if (cmd == "tap") {
    float x = 0.0F;
    float y = 0.0F;
    std::string button = "left";
    in >> x >> y >> button;
    if (m_instances.empty()) {
      return "error: no surface\n";
    }
    auto& inst = *m_instances.front();
    const std::uint32_t code = button == "right" ? BTN_RIGHT : BTN_LEFT;
    inst.pointerInside = true;
    inst.lastPointerX = x;
    inst.lastPointerY = y;
    inst.inputDispatcher.pointerEnter(x, y, 0);
    inst.inputDispatcher.pointerMotion(x, y, 0);
    const bool down = inst.inputDispatcher.pointerButton(x, y, code, true, 0, 0, false);
    const bool up = inst.inputDispatcher.pointerButton(x, y, code, false, 0, 0, false);
    return std::format("ok consumed={} {}\n", down, up);
  }
  if (cmd == "leave") {
    for (auto& inst : m_instances) {
      inst->inputDispatcher.pointerLeave();
      inst->pointerInside = false;
    }
    return "ok\n";
  }
  if (cmd == "state") {
    std::string json = "{\"testClock\":true,\"form\":" + std::format("{:.1f}", m_prismTestFormT) + ",\"entries\":[";
    for (std::size_t i = 0; i < m_entries.size(); ++i) {
      const auto& e = m_entries[i];
      json += std::format(
          "{}{{\"id\":{},\"prism\":{},\"profile\":{},\"fan\":{},\"delay\":{:.1f},\"t\":{:.1f},\"end\":{:.1f},"
          "\"formed\":{},\"dissolving\":{},\"actionsLive\":{},\"y\":{:.1f},\"h\":{:.1f}",
          i == 0 ? "" : ",", e.notificationId, e.prism, static_cast<int>(e.prismPlan.profile), e.prismPlan.fan,
          e.prismDelayMs, e.prismT, e.prismEndMs, e.prismFormed, e.prismDissolving, prismActionLive(e.notificationId),
          e.y, e.height
      );
      if (!m_instances.empty() && i < m_instances.front()->cards.size()) {
        const auto& cs = m_instances.front()->cards[i];
        if (cs.cardNode != nullptr) {
          json += std::format(
              ",\"card\":[{:.1f},{:.1f},{:.1f},{:.1f}]", cs.cardNode->x(), cs.cardNode->y(), cs.cardNode->width(),
              cs.cardNode->height()
          );
        }
        if (cs.actionsRowNode != nullptr) {
          float ax = 0.0F;
          float ay = 0.0F;
          positionIn(cs.actionsRowNode, cs.cardNode, ax, ay);
          json += std::format(
              ",\"actions\":[{:.1f},{:.1f},{:.1f},{:.1f}]", ax, ay, cs.actionsRowNode->width(), cs.actionsRowNode->height()
          );
        }
        if (cs.glass != nullptr) {
          json += std::format(",\"front\":{:.3f},\"dissolve\":{:.3f}", cs.glass->style().front, cs.glass->style().dissolve);
        }
      }
      json += "}";
    }
    json += "]}\n";
    return json;
  }
  return "error: usage: form <ms> | dissolve <ms> | live | tap <x> <y> [left|right] | leave | state\n";
}

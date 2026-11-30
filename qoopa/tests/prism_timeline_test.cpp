#include "shell/notification/prism_timeline.h"
#include "tests/test_check.h"

#include <cmath>

using namespace prism;

namespace {

  bool near(float a, float b, float eps = 1e-3F) { return std::fabs(a - b) <= eps; }

  void checkMonotonicFront(const Plan& plan) {
    float prev = -1.0F;
    for (float t = 0.0F; t <= formationEndMs(plan) + 50.0F; t += 1.0F) {
      const float f = frontAt(plan, t);
      TEST_CHECK(f >= prev - 1e-5F);
      prev = f;
    }
    TEST_CHECK(near(frontAt(plan, formationEndMs(plan)), 1.06F, 1e-2F));
  }

  void checkContinuity(const Plan& plan) {
    // No value jumps by more than a small step per millisecond (no pops) inside formation.
    GlassSample prev = sampleFormation(plan, 0.0F);
    for (float t = 1.0F; t < formationEndMs(plan); t += 1.0F) {
      const GlassSample s = sampleFormation(plan, t);
      TEST_CHECK(std::fabs(s.front - prev.front) < 0.02F);
      TEST_CHECK(std::fabs(s.trace - prev.trace) < 0.02F);
      TEST_CHECK(std::fabs(s.fan - prev.fan) < 0.1F);
      prev = s;
    }
  }

} // namespace

int main() {
  const Plan cruise = makePlan(Tier::Full, false, false, false, true);
  const Plan snap = makePlan(Tier::Full, false, true, false, true);
  const Plan critical = makePlan(Tier::Full, true, false, false, true);
  const Plan calm = makePlan(Tier::Calm, false, false, false, true);
  const Plan still = makePlan(Tier::Still, false, false, false, true);
  const Plan stillCritical = makePlan(Tier::Still, true, false, false, true);

  // Profiles.
  TEST_CHECK(cruise.profile == Profile::Cruise && cruise.fan);
  TEST_CHECK(snap.profile == Profile::Snap && !snap.fan);
  TEST_CHECK(critical.profile == Profile::Snap && !critical.fan && critical.critical);
  TEST_CHECK(calm.profile == Profile::Calm && !calm.fan);
  TEST_CHECK(still.profile == Profile::Still && stillCritical.profile == Profile::Still);
  TEST_CHECK(makePlan(Tier::Full, false, false, true, true).profile == Profile::Snap);
  TEST_CHECK(!makePlan(Tier::Full, false, false, false, false).fan);

  // Still = one frame: rest from t = 0.
  TEST_CHECK(formationEndMs(still) == 0.0F);
  const GlassSample s0 = sampleFormation(still, 0.0F);
  TEST_CHECK(s0.done && s0.front >= 1.06F && s0.fan == 0.0F && s0.seed == 0.0F && s0.heat == 1.0F);

  // Cruise checkpoints (SPEC §3.1).
  TEST_CHECK(near(formationEndMs(cruise), 960.0F));
  TEST_CHECK(sampleFormation(cruise, 60.0F).seed > 0.5F);
  TEST_CHECK(sampleFormation(cruise, 30.0F).trace == 0.0F);
  TEST_CHECK(near(sampleFormation(cruise, 420.0F).trace, 1.0F));
  TEST_CHECK(sampleFormation(cruise, 60.0F).front <= -0.039F);
  TEST_CHECK(sampleFormation(cruise, 470.0F).fan > 0.99F);
  TEST_CHECK(sampleFormation(cruise, 800.0F).fan == 0.0F);
  TEST_CHECK(sampleFormation(cruise, 300.0F).heat > 2.2F);
  TEST_CHECK(sampleFormation(cruise, 959.0F).heat < 1.02F);
  TEST_CHECK(sampleFormation(cruise, 960.0F).done);
  TEST_CHECK(sampleFormation(snap, 470.0F * 0.6F).fan == 0.0F);
  TEST_CHECK(sampleFormation(critical, 30.0F).seedRays == 0.0F);
  TEST_CHECK(sampleFormation(calm, 200.0F).ripple == 0.0F && sampleFormation(calm, 200.0F).scan == 0.0F);
  TEST_CHECK(near(formationEndMs(snap), 576.0F));

  checkMonotonicFront(cruise);
  checkMonotonicFront(snap);
  checkMonotonicFront(calm);
  checkContinuity(cruise);
  checkContinuity(snap);

  // frontTimeFor inverts frontAt.
  for (float q = 0.0F; q <= 1.0F; q += 0.05F) {
    TEST_CHECK(near(frontAt(cruise, frontTimeFor(cruise, q)), q, 2e-3F));
    TEST_CHECK(near(frontAt(snap, frontTimeFor(snap, q)), q, 2e-3F));
  }

  // Typeset line timing: title legible budget (start + 0.6 dur) ≤ 400 ms for a 1-line title at the well side.
  const float glassTitle = frontTimeFor(cruise, diagonalQ(65.0F, 14.0F, 360.0F, 90.0F));
  const LineTiming t0 = titleLine(cruise, 0, glassTitle, 220.0F);
  TEST_CHECK(t0.start + 0.6F * t0.dur <= 400.0F);
  const LineTiming b0 = bodyLine(cruise, 0, frontTimeFor(cruise, diagonalQ(65.0F, 36.0F, 360.0F, 90.0F)), t0, 260.0F);
  TEST_CHECK(b0.start >= t0.start);
  TEST_CHECK(b0.start + 0.6F * b0.dur <= 750.0F);
  const LineTiming t1 = titleLine(cruise, 1, glassTitle, 220.0F);
  TEST_CHECK(near(t1.start - t0.start, 70.0F));
  // Snap: title legible ≤ 250.
  const LineTiming ts = titleLine(snap, 0, frontTimeFor(snap, diagonalQ(65.0F, 14.0F, 360.0F, 90.0F)), 220.0F);
  TEST_CHECK(ts.start + 0.6F * ts.dur <= 250.0F);

  // Dissolution.
  TEST_CHECK(dissolveDurationMs(DissolveKind::Dismiss, 0.0F, false) == 220.0F);
  TEST_CHECK(dissolveDurationMs(DissolveKind::Expire, 0.0F, false) == 420.0F);
  TEST_CHECK(dissolveDurationMs(DissolveKind::Interrupt, 100.0F, false) == 180.0F);
  TEST_CHECK(dissolveDurationMs(DissolveKind::Interrupt, 5000.0F, false) == 420.0F);
  TEST_CHECK(dissolveDurationMs(DissolveKind::Expire, 0.0F, true) == 0.0F);
  TEST_CHECK(sampleDissolve(DissolveKind::Dismiss, 220.0F, 0.0F).front <= -0.039F);
  TEST_CHECK(sampleDissolve(DissolveKind::Dismiss, 220.0F, 220.0F).front >= 1.05F);
  TEST_CHECK(sampleDissolve(DissolveKind::Dismiss, 0.0F, 0.0F).textOut == 1.0F);
  TEST_CHECK(sampleDissolve(DissolveKind::Interrupt, 200.0F, 90.0F).lightFade < 0.4F);
  {
    float prev = -1.0F;
    for (float t = 0.0F; t <= 420.0F; t += 1.0F) {
      const float f = sampleDissolve(DissolveKind::Expire, 420.0F, t).front;
      TEST_CHECK(f >= prev - 1e-5F);
      prev = f;
    }
  }

  // Strips: rest silhouette is chamfered, symmetric in area, and merges straight rows.
  {
    const auto rest = silhouetteStrips(360.0F, 90.0F, 16.0F, 6.0F, 1.06F, -1.0F);
    TEST_CHECK(!rest.empty());
    TEST_CHECK(rest.front().y == 0 && rest.front().x >= 15 && rest.front().x + rest.front().w <= 355);
    TEST_CHECK(rest.size() < 40); // straight middle rows merge
    long area = 0;
    for (const auto& s : rest) {
      area += static_cast<long>(s.w) * s.h;
    }
    const long expected = 360L * 90L - (16L * 16L) - (6L * 6L); // two triangles of each cut
    TEST_CHECK(std::labs(area - expected) < 200);
    // Nothing before the front starts; everything after.
    TEST_CHECK(silhouetteStrips(360.0F, 90.0F, 16.0F, 6.0F, -0.04F, -1.0F).empty());
    // Mid formation: every strip ends at or before the front line.
    const float q = 0.4F;
    for (const auto& s : silhouetteStrips(360.0F, 90.0F, 16.0F, 6.0F, q, -1.0F)) {
      TEST_CHECK(static_cast<float>(s.x + s.w) <= q * 450.0F - static_cast<float>(s.y) + 1.5F);
    }
    // Dissolve: strips start after the dissolve front; fully dissolved = empty.
    for (const auto& s : silhouetteStrips(360.0F, 90.0F, 16.0F, 6.0F, 1.06F, 0.5F)) {
      TEST_CHECK(static_cast<float>(s.x) >= 0.5F * 450.0F - static_cast<float>(s.y + s.h) - 1.5F);
    }
    TEST_CHECK(silhouetteStrips(360.0F, 90.0F, 16.0F, 6.0F, 1.06F, 1.06F).empty());
  }

  // Fuse quantization.
  TEST_CHECK(quantizedFuse(-1.0F) < 0.0F);
  TEST_CHECK(near(quantizedFuse(1.0F), 1.0F));
  TEST_CHECK(near(quantizedFuse(0.5F), 0.5F));
  TEST_CHECK(near(quantizedFuse(0.51F), 7.0F / 12.0F));
  TEST_CHECK(quantizedFuse(0.0F) == 0.0F);

  return 0;
}

"""lift unit tests: probes on fixture rigs, statistics on synthetic series (incl. noisy/negative cases),
the runner on fake targets, the hooks/lift contract with fake hooks, gains/report/budget/recommend.
Run through test/run.sh (sandboxed HOME, env -i)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
sys.path.insert(0, str(HERE / "fixtures"))

import rigs  # noqa: E402
from lift import cli  # noqa: E402
from lift import gains as G  # noqa: E402
from lift import probes as P  # noqa: E402
from lift import presentation as UI  # noqa: E402
from lift import recommend as R  # noqa: E402
from lift import report as RP  # noqa: E402
from lift import runner as RU  # noqa: E402
from lift import scenarios as SC  # noqa: E402
from lift import stats as S  # noqa: E402
from lift.meter import Abort, Reading  # noqa: E402


class ConsoleResultTests(unittest.TestCase):
    def test_resume_ignores_transient_probe_status(self):
        before = {"nvidia": {"available": True, "gpus": ["GPU (suspended)"]}}
        after = {"nvidia": {"available": True, "gpus": ["GPU (active)"]}}
        self.assertEqual(cli.probe_capabilities(before), cli.probe_capabilities(after))
        self.assertNotEqual(cli.probe_capabilities(before), cli.probe_capabilities(
            {"nvidia": {"available": True, "partial": True}}))

    def test_battery_time_uses_whole_system_idle_and_delta(self):
        effect = {"id": "look", "kind": "continuous", "metrics": {
            "watts": {"mean": 1.0, "ci95": .1, "verdict": "measured"},
            "battery_w": {"mean": 2.0, "ci95": .2, "verdict": "measured"},
        }}
        idle = {"watts": {"mean": 4.0}, "battery_w": {"mean": 8.0}}
        self.assertEqual(UI.reading(effect, idle), ("+1.00 ± 0.10 W", "Heavy · About 20% less battery time while active"))
        self.assertEqual(UI.reading(effect, {"watts": idle["watts"]}), ("+1.00 ± 0.10 W", "Heavy"))
        effect["windows"] = [{"flags": ["battery-coarse"]}]
        self.assertEqual(UI.reading(effect, idle), ("+1.00 ± 0.10 W", "Heavy"))

    def test_queued_now_and_result_use_the_same_stage_name(self):
        reg, _ = SC.registry()
        pending = UI.rows_for(["look"], reg, {}, "full-send", "look", None)
        result = {"id": "look", "title": reg["look"]().title, "kind": "continuous",
                  "metrics": {"watts": {"mean": 0.1, "ci95": 0.2, "verdict": "below-noise", "bound": 0.3}}}
        completed = UI.rows_for(["look"], reg, {"look": result}, "full-send", None, None)
        self.assertEqual(pending[0][1], completed[0][1])
        self.assertIn(completed[0][1], UI.desktop_report({"scenarios": {"look": result}}))
        self.assertEqual(completed[0][2], "<0.3 W")


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def rig(name):
    d = tempfile.mkdtemp(prefix=f"lift-{name}-", dir=os.environ.get("TMPDIR"))
    paths = rigs.build(name, d)
    clk = Clock()
    env = dict(os.environ)
    env["LIFT_NVIDIA_SMI"] = str(Path(paths["bin"]) / "nvidia-smi")
    host = P.Host(paths["sys"], paths["proc"], which=lambda c: None, clock=clk, env=env)
    return d, host, clk


# ------------------------------------------------------------------------------------------- probes
class ProbeTests(unittest.TestCase):
    def test_intel_laptop_rapl_domains_and_watts(self):
        d, h, clk = rig("intel-laptop")
        r = P.Rapl(h)
        info = r.detect()
        self.assertTrue(info["available"])
        self.assertEqual(sorted(x["key"] for x in r.domains), ["core", "gpu", "pkg"])  # mmio duplicate not added
        st = r.begin()
        rigs.bump(d, "sys/class/powercap/intel-rapl:0/energy_uj", 1_000_000 + 5_000_000)
        rigs.bump(d, "sys/class/powercap/intel-rapl:0:1/energy_uj", 100_000 + 400_000)
        clk.t += 1.0
        m = r.end(st)
        self.assertAlmostEqual(m["pkg_w"], 5.0)
        self.assertAlmostEqual(m["gpu_w"], 0.4)
        self.assertAlmostEqual(m["core_w"], 0.0)
        b = P.Battery(h).detect()
        self.assertFalse(b["available"])
        self.assertIn("charge rate", b["why"])
        c = P.context(h)
        self.assertTrue(c["ac"])
        self.assertEqual(c["brightness_pct"], 100.0)

    def test_rapl_wraparound(self):
        d, h, clk = rig("intel-laptop")
        r = P.Rapl(h)
        r.detect()
        rigs.bump(d, "sys/class/powercap/intel-rapl:0/energy_uj", 262143328850 - 1_000_000)
        st = r.begin()
        rigs.bump(d, "sys/class/powercap/intel-rapl:0/energy_uj", 2_000_000)
        clk.t += 2.0
        self.assertAlmostEqual(r.end(st)["pkg_w"], (3_000_001) / 1e6 / 2.0, places=5)

    def test_oz_hybrid_dgpu_asleep_battery_headline(self):
        d, h, clk = rig("oz-hybrid")
        ps = P.ProbeSet(h)
        found = ps.detect()
        if os.geteuid() != 0:
            self.assertFalse(found["rapl"]["available"])
            self.assertIn("root-only", found["rapl"]["why"])
        self.assertTrue(found["nvidia"]["available"])
        self.assertTrue(found["battery"]["available"])
        states = [(p, p.begin()) for p in ps.active]
        clk.t += 1.0
        m = {}
        for p, st in states:
            m.update({k: v for k, v in p.end(st).items() if not k.startswith("_")})
        self.assertEqual(m["nvidia_w"], 0.0)          # asleep the whole window: 0 W, and never woken up
        self.assertEqual(m["dgpu_awake"], 0.0)
        self.assertAlmostEqual(m["battery_w"], 18.5)
        w, how = P.headline(m)
        if os.geteuid() != 0:
            self.assertEqual(how, "battery")
            self.assertAlmostEqual(w, 18.5)

    def test_oz_hybrid_dgpu_awake_samples_nvidia_smi(self):
        d, h, clk = rig("oz-hybrid")
        h.clock = time.monotonic
        dev = "sys/devices/pci0000:00/0000:01:00.0/power"
        rigs.bump(d, f"{dev}/runtime_status", "active")
        n = P.Nvidia(h, interval_ms=50)
        self.assertTrue(n.detect()["available"])
        st = n.begin()
        self.assertIsNotNone(st["proc"])
        time.sleep(0.4)
        rigs.bump(d, f"{dev}/runtime_active_time", 1000 + 400)
        m = n.end(st)
        self.assertAlmostEqual(m["nvidia_w"], 11.2, places=1)
        self.assertGreater(m["dgpu_awake"], 0.5)

    def test_nvidia_woke_up_mid_window_is_reported(self):
        d, h, clk = rig("oz-hybrid")
        n = P.Nvidia(h)
        n.detect()
        st = n.begin()  # suspended: no nvidia-smi started
        rigs.bump(d, "sys/devices/pci0000:00/0000:01:00.0/power/runtime_active_time", 1000 + 600)
        clk.t += 1.0
        m = n.end(st)
        self.assertNotIn("nvidia_w", m)
        self.assertAlmostEqual(m["dgpu_awake"], 0.6)
        self.assertTrue(any("awake" in x for x in m["_notes"]))

    def test_amd_desktop_dgpu_added_to_package(self):
        d, h, clk = rig("amd-desktop")
        ps = P.ProbeSet(h, {"cpu": {"vendor": "AuthenticAMD"}})
        ps.detect()
        hw = next(p for p in ps.active if p.name == "hwmon")
        self.assertEqual([s["kind"] for s in hw.sensors], ["discrete"])
        states = [(p, p.begin()) for p in ps.active]
        rigs.bump(d, "sys/class/powercap/intel-rapl:0/energy_uj", 5_000_000 + 30_000_000)
        clk.t += 1.0
        m = {}
        for p, st in states:
            m.update({k: v for k, v in p.end(st).items() if not k.startswith("_")})
        self.assertAlmostEqual(m["pkg_w"], 30.0)
        self.assertAlmostEqual(m["dgpu_w"], 45.0)
        w, how = P.headline(m)
        self.assertAlmostEqual(w, 75.0)
        self.assertEqual(how, "rapl:package+hwmon:dgpu")
        s0 = ps.drm.snapshot()
        rigs.drm_client(Path(d) / "proc", 890, "Hyprland", "amdgpu", pdev="0000:03:00.0",
                        drm__engine__gfx=3_000_000_000 + 50_000_000, drm__engine__compute=0)
        s1 = ps.drm.snapshot()
        dl = ps.drm.delta(s0, s1, 1.0)
        self.assertAlmostEqual(dl[890]["gfx_ms_s"], 50.0)

    def test_amd_apu_igpu_not_double_counted(self):
        d, h, clk = rig("amd-apu")
        ps = P.ProbeSet(h, {"cpu": {"vendor": "AuthenticAMD"}})
        ps.detect()
        states = [(p, p.begin()) for p in ps.active]
        rigs.bump(d, "sys/class/powercap/intel-rapl:0/energy_uj", 2_000_000 + 9_000_000)
        clk.t += 1.0
        m = {}
        for p, st in states:
            m.update({k: v for k, v in p.end(st).items() if not k.startswith("_")})
        self.assertAlmostEqual(m["igpu_w"], 6.0)
        w, how = P.headline(m)
        self.assertAlmostEqual(w, 9.0)               # package only: the iGPU is inside it
        self.assertAlmostEqual(P.gpu_watts(m), 6.0)

    def test_xe_cycles(self):
        d, h, clk = rig("intel-xe")
        drm = P.DrmClients(h)
        s0 = drm.snapshot()
        rigs.drm_client(Path(d) / "proc", 890, "Hyprland", "xe", drm__cycles__rcs=1000 + 2500, drm__total__cycles__rcs=100000 + 10000)
        s1 = drm.snapshot()
        dl = drm.delta(s0, s1, 2.0)
        self.assertAlmostEqual(dl[890]["gfx_ms_s"], 250.0)  # 25% busy

    def test_zen_energy_hwmon_counter(self):
        d, h, clk = rig("zen-energy")
        ps = P.ProbeSet(h)
        found = ps.detect()
        self.assertTrue(found["hwmon"]["available"])
        states = [(p, p.begin()) for p in ps.active]
        rigs.bump(d, "sys/class/hwmon/hwmon0/energy1_input", 10_000_000 + 22_000_000)
        clk.t += 2.0
        m = {}
        for p, st in states:
            m.update({k: v for k, v in p.end(st).items() if not k.startswith("_")})
        w, how = P.headline(m)
        self.assertAlmostEqual(w, 11.0)
        self.assertEqual(how, "hwmon:cpu-energy")

    def test_vm_has_nothing_and_says_why(self):
        d, h, clk = rig("vm")
        found = P.ProbeSet(h).detect()
        for k in ("rapl", "hwmon", "nvidia", "battery", "fdinfo"):
            self.assertFalse(found[k]["available"], k)
            self.assertTrue(found[k]["why"], k)
        self.assertEqual(P.headline({}), (None, "none"))

    def test_fdinfo_dedupes_client_ids(self):
        d, h, clk = rig("intel-laptop")
        procr = Path(d) / "proc"
        rigs.link(procr, "890/fd/4", "/dev/dri/renderD128")
        (procr / "890/fdinfo/4").write_text((procr / "890/fdinfo/3").read_text())  # same client id 7
        drm = P.DrmClients(h)
        s0 = drm.snapshot()
        for fd in (3, 4):
            rigs.drm_client(procr, 890, "Hyprland", "i915", fd=fd, drm__engine__render=1_000_000_000 + 10_000_000)
        dl = drm.delta(s0, drm.snapshot(), 1.0)
        self.assertAlmostEqual(dl[890]["gfx_ms_s"], 10.0)

    def test_cpu_busy_from_proc_stat(self):
        d, h, clk = rig("intel-laptop")
        c = P.Cpu(h)
        st = c.begin()
        rigs.w(Path(d) / "proc", "stat", "cpu  1500 0 100 9500 10 0 5 0 0 0\n")
        clk.t += 1.0
        m = c.end(st)
        self.assertAlmostEqual(m["sys_cpu_pct"], 50.0 * (os.cpu_count() or 1))


# ------------------------------------------------------------------------------------------- stats
class StatsTests(unittest.TestCase):
    def test_t_quantiles(self):
        self.assertAlmostEqual(S.t95(1), 12.706)
        self.assertAlmostEqual(S.t95(30), 2.042)
        self.assertAlmostEqual(S.t95(100), 1.984, places=2)
        self.assertEqual(S.t95(0), float("inf"))

    def test_clear_effect_is_measured(self):
        v = S.verdict([1.0, 1.1, 0.9, 1.05, 0.95], floor=0.1)
        self.assertEqual(v["verdict"], "measured")
        self.assertAlmostEqual(v["mean"], 1.0)
        self.assertLess(v["ci95"], 0.15)
        self.assertTrue(S.fmt_w(v).startswith("+1.00 W ±"))

    def test_zero_effect_in_noise_is_below_noise(self):
        rnd = random.Random(7)
        diffs = [rnd.gauss(0, 0.2) for _ in range(6)]
        v = S.verdict(diffs, floor=0.05)
        self.assertEqual(v["verdict"], "below-noise")
        self.assertGreaterEqual(v["bound"], abs(v["mean"]))
        self.assertTrue(S.fmt_w(v).startswith("< "))

    def test_negative_effect_is_a_saving(self):
        v = S.verdict([-1.0, -1.1, -0.9], floor=0.1)
        self.assertEqual(v["verdict"], "saving")

    def test_tiny_consistent_effect_under_floor_is_below_noise(self):
        v = S.verdict([0.05, 0.06, 0.055, 0.052], floor=0.2)
        self.assertEqual(v["verdict"], "below-noise")
        self.assertAlmostEqual(v["bound"], 0.2)

    def test_disagreeing_rounds_are_unstable(self):
        v = S.verdict([5.0, -4.0, 6.0, -5.5], floor=0.1)
        self.assertEqual(v["verdict"], "unstable")

    def test_one_round_is_unstable(self):
        v = S.verdict([1.0])
        self.assertEqual(v["verdict"], "unstable")
        self.assertIn("1 usable", v["why"])

    def test_noise_floor_from_null_rounds(self):
        self.assertAlmostEqual(S.noise_floor([0.0, 0.0, 0.0]), 0.0)
        fl = S.noise_floor([0.1, -0.1, 0.05, -0.05])
        self.assertGreater(fl, 0.05)
        self.assertIsNone(S.noise_floor([]))

    def test_precise_enough(self):
        self.assertTrue(S.precise_enough([1.0, 1.01, 0.99, 1.0]))
        self.assertFalse(S.precise_enough([1.0, 2.0, 0.0]))
        self.assertFalse(S.precise_enough([1.0]))

    def test_combine(self):
        d, h = S.combine(1.0, 0.3, 1.5, 0.4)
        self.assertAlmostEqual(d, 0.5)
        self.assertAlmostEqual(h, 0.5)


# ------------------------------------------------------------------------------------------- runner
class FakeTarget:
    kind = "nested"
    pid = 4242
    monitor = "LIFT-1"
    wl = "wayland-99"
    sig = "fake"

    def __init__(self):
        self.children = []
        self.options = {}
        self.saved = {}

    def fps(self):
        return None

    def child_pids(self):
        return set()

    def getoption(self, k):
        return (self.options.get(k), k in self.options)

    def has_option(self, k):
        return k in self.options

    def set(self, vals):
        for k in vals:
            self.saved.setdefault(k, self.options.get(k))
        self.options.update(vals)
        return True, "ok"

    def restore(self):
        self.options.update(self.saved)
        self.saved = {}
        return []

    def dispatch(self, lua):
        return "ok"

    def client_env(self, extra=None):
        return {"WAYLAND_DISPLAY": self.wl, "HYPRLAND_INSTANCE_SIGNATURE": self.sig}


class FakeScenario(SC.Scenario):
    id, title, kind = "fake", "fake effect", "continuous"

    def __init__(self, state):
        self.state = state

    def apply(self, ctx, phase):
        self.state["phase"] = phase
        self.state.setdefault("log", []).append(phase)


class FakeMeter:
    """Synthetic series: base + drift*window_index + (effect if B) + noise; busy windows on demand."""

    def __init__(self, state, base=10.0, effect=1.0, drift=0.0, noise=0.0, busy=(), seed=1, events=0, abort_at=None,
                 on_window=None):
        self.s = state
        self.on_window = on_window
        self.base, self.effect, self.drift, self.noise = base, effect, drift, noise
        self.i = 0
        self.busy = set(busy)
        self.rnd = random.Random(seed)
        self.abort_at = abort_at

    def window(self, seconds, groups=None, abort=None, other_gpu_limit=None):
        self.i += 1
        if self.abort_at is not None and self.i >= self.abort_at:
            raise Abort("input")
        ph = self.s.get("phase", "A")
        if self.on_window:
            self.on_window(ph)
        w = self.base + self.drift * self.i + (self.effect if ph == "B" else 0.0) + self.rnd.gauss(0, self.noise)
        m = {"watts": w, "pkg_w": w, "compositor_gpu_ms": 5.0 + (20.0 if ph == "B" else 0.0),
             "other_cpu_pct": 80.0 if self.i in self.busy else 1.0, "other_gpu_ms": 0.0}
        return Reading(t=0, dt=seconds, metrics=m, method="fake", flags=[], notes=[], top_cpu=[], top_gpu=[])


def make_runner(state, meter, profile="dev", **cfg):
    t = FakeTarget()
    over = dict(settle_s=0, warm_s=0)
    over.update(cfg)
    c = RU.Config(profile, **over)
    ctx = SC.Ctx(t, helper=None, log=lambda m: None)
    reg = {"fake": lambda: FakeScenario(state), "null": lambda: SC.Null()}
    r = RU.Runner(t, _NoProbes(), c, reg, ctx, log=lambda m: None, sleep=lambda s: None)
    r.meter = meter
    return r


class _NoProbes:
    h = None


class RunnerTests(unittest.TestCase):
    def test_effect_recovered_under_linear_drift(self):
        st = {}
        # drift of 0.5 W per window is bigger than the effect; ABBA ordering cancels it
        r = make_runner(st, FakeMeter(st, effect=1.0, drift=0.5, noise=0.02), "full", dev=False)
        res = r.run_one("fake")
        v = res["metrics"]["watts"]
        self.assertEqual(v["verdict"], "measured")
        self.assertLess(abs(v["mean"] - 1.0), v["ci95"] + 0.02)
        self.assertEqual(st["log"][:2], ["B", "A"])          # warm-up B, A
        self.assertEqual(st["log"][2:6], ["A", "B", "B", "A"])  # then AB, BA
        self.assertEqual(res["metrics"]["compositor_gpu_ms"]["verdict"], "measured")

    def test_no_effect_reports_below_noise(self):
        st = {}
        r = make_runner(st, FakeMeter(st, effect=0.0, noise=0.3, seed=3), "full", dev=False)
        r.floor = {"watts": 0.2}
        res = r.run_one("fake")
        self.assertIn(res["metrics"]["watts"]["verdict"], ("below-noise",))
        self.assertEqual(res["rounds"], 8)  # never precise enough: ran to max_rounds

    def test_busy_round_is_redone_outside_dev(self):
        st = {}
        r = make_runner(st, FakeMeter(st, effect=1.0, busy={3}), "full", dev=False)
        res = r.run_one("fake")
        self.assertIn("redo-busy-1", res["flags"])
        self.assertEqual(res["redone"], 1)
        self.assertNotIn("noisy", res["metrics"]["watts"])

    def test_busy_round_kept_and_marked_in_dev(self):
        st = {}
        r = make_runner(st, FakeMeter(st, effect=1.0, busy={3}), "dev", dev=True)
        res = r.run_one("fake")
        self.assertTrue(any(f.startswith("busy-round") for f in res["flags"]))
        self.assertTrue(res["metrics"]["watts"].get("noisy"))

    def test_abort_propagates(self):
        st = {}
        r = make_runner(st, FakeMeter(st, abort_at=2), "dev")
        with self.assertRaises(Abort):
            r.run_one("fake")

    def test_null_sets_floor_and_idle_comes_from_it(self):
        st = {}
        r = make_runner(st, FakeMeter(st, effect=0.0, noise=0.05), "dev")
        res = r.run(["fake", "null"])
        self.assertIn("watts", r.floor)
        self.assertEqual(list(res)[:2], ["null", "fake"])  # the floor first
        self.assertEqual(res["idle"]["kind"], "absolute")
        self.assertAlmostEqual(res["idle"]["metrics"]["watts"]["mean"], 10.0, delta=1.0)

    def test_event_scenario_joules(self):
        st = {}

        class Ev(FakeScenario):
            id, kind, period_s = "fake", "event", 2.0

            def events(self):
                return 4

        r = make_runner(st, FakeMeter(st, effect=2.0), "dev")
        r.reg["fake"] = lambda: Ev(st)
        res = r.run_one("fake")
        self.assertEqual(res["events_per_window"], 4)
        # 2 W for an 8 s window (4 x 2 s periods) over 4 events = 4 J each
        self.assertAlmostEqual(res["joules_per_event"]["mean"], 4.0, places=3)

    def test_unavailable_is_skipped_with_reason(self):
        st = {}

        class Nope(FakeScenario):
            def check(self, ctx):
                raise SC.Unavailable("no such plugin")

        r = make_runner(st, FakeMeter(st), "dev")
        r.reg["fake"] = lambda: Nope(st)
        self.assertEqual(r.run_one("fake")["skipped"], "no such plugin")

    def test_chill_results_are_keyed_apart(self):
        st = {}
        r = make_runner(st, FakeMeter(st, effect=0.5), "dev")
        r.ctx.level = "chill"
        res = r.run(["fake"])
        self.assertIn("fake@chill", res)
        self.assertNotIn("fake", res)

    def test_estimate(self):
        reg, _ = SC.registry()
        periods, timings = SC.periods(reg), SC.timings(reg)
        quick = RU.Config("quick")
        self.assertEqual(quick.estimate_s(SC.QUICK, periods, timings), 195.5)
        self.assertEqual(quick.estimate_s(SC.QUICK, periods, timings, retries=True), 247.5)
        live = [sid for sid in SC.groups(reg)["full"] if reg[sid]().live_ok]
        deep = RU.Config("full")
        self.assertEqual(deep.estimate_s(live, periods, timings), 2856)
        self.assertEqual(deep.estimate_s(live, periods, timings, max_rounds=True), 4395)

    def test_resume_does_not_repeat_complete_ab_pairs_or_busy_retries(self):
        state, records = {}, {}
        meter = FakeMeter(state, busy={1}, abort_at=6)
        runner = make_runner(state, meter, "full", min_rounds=3, max_rounds=3)
        runner.recorded, runner.checkpoint = records, lambda _: None
        with self.assertRaises(Abort):
            runner.run_one("fake")
        self.assertEqual([pair["rejected"] for pair in records["fake"]], [True, False])
        self.assertEqual(runner.cfg.estimate_s(["fake"], recorded=records), 33)
        meter = FakeMeter(state)
        resumed = make_runner(state, meter, "full", min_rounds=3, max_rounds=3)
        resumed.recorded, resumed.checkpoint = records, lambda _: None
        result = resumed.run_one("fake")
        self.assertEqual(meter.i, 4)
        self.assertEqual(result["redone"], 1)
        self.assertEqual(result["rounds"], 3)

    def test_chill_level_only_lowers(self):
        vals = {"decoration.blur.passes": 4, "decoration.glow.range": 6, "plugin.pacer.border_fps": 15,
                "decoration.motion_blur.enabled": True}
        ch = SC.at_level(vals, "chill")
        self.assertEqual(ch["decoration.blur.passes"], 2)
        self.assertEqual(ch["decoration.glow.range"], 6)   # already cheap: stays
        self.assertEqual(ch["plugin.pacer.border_fps"], 7)
        self.assertFalse(ch["decoration.motion_blur.enabled"])


class MouseHookTests(unittest.TestCase):
    def test_group_and_parked_estimate(self):
        reg, problems = SC.registry()
        self.assertFalse(problems)
        groups = SC.groups(reg)
        self.assertEqual(len(groups["mouse"]), 13)
        self.assertTrue(set(groups["mouse"]) <= set(groups["full"]))
        self.assertFalse(set(groups["mouse"]) & set(groups["quick"]))
        cfg = RU.Config("full")
        # Five pairs at 3 seconds measured, 7.5 seconds to settle, plus both warm-ups.
        self.assertEqual(cfg.estimate_s(["fluid.hellfire.pilot"], timings=SC.timings(reg)), 121)

    def test_stop_restores_policy_and_defers_service_during_bail(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as root:
            home = Path(root)
            rt, sd, bin_dir = (home / name for name in ("run", "hook", "bin"))
            for path in (rt / "hypr/test", rt / "hyprbro", sd, bin_dir):
                path.mkdir(parents=True)
            systemctl = bin_dir / "systemctl"
            systemctl.write_text('#!/bin/sh\nprintf "%s\\n" "$2" >> "$HOME/service.log"\n')
            systemctl.chmod(0o755)
            hyprctl = bin_dir / "hyprctl"
            hyprctl.write_text("#!/bin/sh\necho '{}'\n")
            hyprctl.chmod(0o755)
            env = {"HOME": root, "PATH": f"{bin_dir}:/usr/bin:/bin", "XDG_RUNTIME_DIR": str(rt),
                   "LIFT_STATE_DIR": str(sd), "LIFT_TARGET": "live", "LIFT_MANAGE_SERVICES": "1",
                   "LIFT_MONITOR": "TEST", "HYPRLAND_INSTANCE_SIGNATURE": "test"}
            hook = HERE.parents[1] / "fluid/hooks/lift"
            stamp = rt / "hyprbro/fx-pass.test"
            for originally_present, bail in ((True, False), (False, True)):
                with self.subTest(present=originally_present, bail=bail):
                    if originally_present:
                        stamp.write_text("blur_hold 1\n")
                    else:
                        stamp.unlink()
                    subprocess.run([hook, "prepare", "fluid.hellfire"], env=env, check=True)
                    stamp.write_text("blur_hold 0\n")
                    marker = home / ".local/state/hyprbro/bailed"
                    if bail:
                        marker.parent.mkdir(parents=True)
                        marker.touch()
                    for verb in ("stop", "restore"):
                        subprocess.run([hook, verb], env=env, check=True)
                    if originally_present:
                        self.assertEqual(stamp.read_text(), "blur_hold 1\n")
                    else:
                        self.assertFalse(stamp.exists())
            self.assertEqual((home / "service.log").read_text().splitlines(),
                             ["is-active", "stop", "start", "is-active", "stop"])
            self.assertEqual(marker.with_name("bail-stopped-units").read_text(), "cursor-fluid.service\n")


# ------------------------------------------------------------------------------------------- hooks/lift
HOOK = r"""#!/usr/bin/env bash
echo "$* phase=${LIFT_PHASE:-} target=${LIFT_TARGET:-} wl=${WAYLAND_DISPLAY:-} level=${LIFT_LEVEL:-}" >>"$FAKE_LOG"
case "$1" in
  list) echo '{"lift": 1, "scenarios": [{"id": "bar-meters", "title": "bar meters", "kind": "continuous"},
              {"id": "zapper", "title": "events", "kind": "event", "period_s": 2},
              {"id": "border", "title": "my own border", "kind": "continuous"},
              {"id": "nope", "title": "not here", "kind": "continuous"},
              {"kind": "continuous"}]}' ;;
  start) [ "$2" = nope ] && { echo "needs a real bar"; exit 3; }; exit 0 ;;
  stop) exit 0 ;;
  restore) exit 0 ;;
esac
"""


class HookTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lift-hooks-", dir=os.environ.get("TMPDIR")))
        comp = self.root / "topshelf"
        (comp / "hooks").mkdir(parents=True)
        (comp / "component.json").write_text('{"name": "topshelf", "order": 60}')
        (comp / "hooks/lift").write_text(HOOK)
        os.chmod(comp / "hooks/lift", 0o755)
        bad = self.root / "broken"
        (bad / "hooks").mkdir(parents=True)
        (bad / "component.json").write_text('{"name": "broken"}')
        (bad / "hooks/lift").write_text("#!/bin/sh\necho not json\n")
        os.chmod(bad / "hooks/lift", 0o755)
        self.log = self.root / "calls.log"
        self.env = {"HYPRBRO_ROOT": os.environ.get("HYPRBRO_ROOT"), "FAKE_LOG": os.environ.get("FAKE_LOG")}
        os.environ["HYPRBRO_ROOT"] = str(self.root)
        os.environ["FAKE_LOG"] = str(self.log)

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_list_contract_and_problems(self):
        hs, problems = SC.hook_scenarios()
        self.assertEqual(sorted(h.id for h in hs), ["bar-meters", "border", "nope", "zapper"])
        self.assertTrue(any("broken" in p for p in problems))
        self.assertTrue(any("bad scenario entry" in p for p in problems))
        reg, _ = SC.registry()
        self.assertEqual(reg["border"]().source, "hook:topshelf")   # replaces the built-in
        self.assertEqual(reg["glow"]().source, "builtin")

    def test_start_stop_order_env_and_events(self):
        st = {}
        hs = {h.id: h for h in SC.hook_scenarios()[0]}
        t = FakeTarget()
        ctx = SC.Ctx(t, helper="/x/lift-helper", log=lambda m: None, state_dir=self.root / "scn", level="chill")
        r = RU.Runner(t, _NoProbes(), RU.Config("dev", settle_s=0, warm_s=0), {"zapper": lambda: hs["zapper"]}, ctx,
                      log=lambda m: None, sleep=lambda s: None)
        evf = self.root / "scn/topshelf/zapper.events"

        def driver(ph):  # what a component's event driver does: one line per event
            evf.parent.mkdir(parents=True, exist_ok=True)
            with open(evf, "a") as f:
                f.write("x\n" * 3)
        r.meter = FakeMeter(st, on_window=driver)
        res = r.run_one("zapper")
        calls = [c for c in self.log.read_text().splitlines() if not c.startswith("list")]
        self.assertTrue(calls[0].startswith("stop zapper"))
        self.assertTrue(calls[1].startswith("start zapper effect phase=effect target=nested wl=wayland-99 level=chill"))
        self.assertTrue(calls[3].startswith("start zapper baseline phase=baseline"))
        self.assertTrue(calls[-1].startswith("stop zapper"))
        self.assertEqual(res["kind"], "event")
        self.assertEqual(res["events_per_window"], 3)
        self.assertNotIn("events-estimated-from-period", res["flags"])

    def test_exit_3_means_skipped_with_reason(self):
        hs = {h.id: h for h in SC.hook_scenarios()[0]}
        t = FakeTarget()
        ctx = SC.Ctx(t, log=lambda m: None, state_dir=self.root / "scn")
        r = RU.Runner(t, _NoProbes(), RU.Config("dev", settle_s=0, warm_s=0), {"nope": lambda: hs["nope"]}, ctx,
                      log=lambda m: None, sleep=lambda s: None)
        r.meter = FakeMeter({})
        res = r.run_one("nope")
        self.assertEqual(res["skipped"], "needs a real bar")


# ------------------------------------------------------------------------------------------- gains
def synth_run(fp_rig, scenarios, target="live", provisional=False, rid="20261125-030000"):
    hw = G.hardware(fp_rig)
    run = G.new_run("full", target, fp_rig, hw, {"ac": True, "brightness_pct": 50.0}, {"headline": "rapl:package"},
                    {}, provisional, ["test"] if provisional else [], [])
    run["run"] = rid
    run["scenarios"] = scenarios
    return run


def res(sid, mean, ci, verdict="measured", kind="continuous", gpu_b=None, **extra):
    m = {"watts": {"mean": mean, "ci95": ci, "verdict": verdict, "bound": abs(mean) + ci, "a": 5.0, "b": 5.0 + mean, "n": 5}}
    if gpu_b is not None:
        m["compositor_gpu_ms"] = {"mean": gpu_b - 2, "ci95": 1.0, "verdict": "measured", "a": 2.0, "b": gpu_b}
    return {"id": sid, "kind": kind, "title": sid, "metrics": m, "method": "ABBA x5", **extra}


RIG = {"tier": "solid", "machine": {"vendor": "LENOVO", "product": "82KA"},
       "cpu": {"model": "11th Gen Intel(R) Core(TM) i7-1165G7", "threads": 8, "vendor": "GenuineIntel"},
       "gpus": [{"vendor_id": "0x8086", "device_id": "0x9a49", "driver": "i915", "kind": "integrated"},
                {"vendor_id": "0x17e9", "device_id": "0x6000", "driver": "evdi", "kind": "displaylink"}]}


class PageTests(unittest.TestCase):
    def said(self, gains=None, stopped=None):
        with unittest.mock.patch.object(cli.E, "read_json", side_effect=[gains, stopped]):
            return cli.page()

    def test_what_its_page_says(self):
        new = self.said()
        self.assertEqual((new["title"], new["lamps"], sorted(new["off"])), ("Not measured yet", [1, 0], ["report", "resume"]))
        gains = {"generated": "2026-12-20T21:04:00-0800", "scenarios": {"border": {}, "glass": {}, "plasma": {"skipped": "x"}}}
        done = self.said(gains)
        self.assertEqual((done["title"], done["detail"], sorted(done["off"])),
                         ("Last Lift Dec 20, 2026", "2 measurements on this computer", ["resume"]))
        paused = self.said(gains, {"run": {"scenarios": {"border": {}}}})
        self.assertEqual((paused["title"], paused["off"]), ("Lift is paused", {}))
        self.assertTrue(paused["detail"].startswith("1 measurement saved."))


class GainsTests(unittest.TestCase):
    def test_fingerprint_stable_and_hardware_only(self):
        hw = G.hardware(RIG)
        fp = G.fingerprint(hw)
        self.assertTrue(fp.startswith("lenovo-82ka-"))
        self.assertEqual(fp, G.fingerprint(G.hardware(json.loads(json.dumps(RIG)))))
        other = json.loads(json.dumps(RIG))
        other["gpus"].append({"vendor_id": "0x10de", "device_id": "0x2860", "driver": "nvidia", "kind": "discrete"})
        self.assertNotEqual(fp, G.fingerprint(G.hardware(other)))
        other2 = json.loads(json.dumps(RIG))
        other2["gpus"] = other2["gpus"][:1]   # unplugging DisplayLink doesn't change the rig
        self.assertEqual(fp, G.fingerprint(G.hardware(other2)))

    def test_merge_keeps_older_when_skipped_and_drops_other_rigs(self):
        r1 = synth_run(RIG, {"border": res("border", 0.3, 0.05), "plasma": res("plasma", 3.0, 0.4)}, rid="r1")
        g = G.merge(None, r1)
        r2 = synth_run(RIG, {"border": res("border", 0.25, 0.04), "plasma": {"id": "plasma", "skipped": "no fluid"}}, rid="r2")
        g = G.merge(g, r2)
        self.assertEqual(g["scenarios"]["border"]["run"], "r2")
        self.assertEqual(g["scenarios"]["plasma"]["run"], "r1")
        self.assertEqual(sorted(g["runs"]), ["r1", "r2"])
        other = json.loads(json.dumps(RIG))
        other["machine"]["product"] = "OZ-1"
        g3 = G.merge(g, synth_run(other, {"border": res("border", 1.0, 0.1)}, rid="r3"))
        self.assertEqual(list(g3["runs"]), ["r3"])

    def test_report_table_texts(self):
        g = G.merge(None, synth_run(RIG, {
            "border": res("border", 0.31, 0.08), "glow": res("glow", 0.02, 0.1, "below-noise"),
            "drip": res("drip", 1.5, 0.2, kind="event", joules_per_event={"mean": 4.5, "ci95": 0.6, "verdict": "measured"}),
            "kickflip": {"id": "kickflip", "skipped": "kickflip plugin not loaded"}}))
        txt = RP.table(g)
        self.assertIn("+0.31 W ± 0.08", txt)
        self.assertIn("< 0.12 W (noise)", txt)
        self.assertIn("4.5 J/event", txt)
        self.assertIn("kickflip plugin not loaded", txt)
        md = RP.markdown(g)
        self.assertIn("| border | +0.31 W ± 0.08 |", md)

    def test_compare(self):
        a = G.merge(None, synth_run(RIG, {"border": res("border", 1.0, 0.1), "look": res("look", 2.0, 0.5)}))
        b = G.merge(None, synth_run(RIG, {"border": res("border", 0.3, 0.1), "look": res("look", 2.2, 0.5)}))
        txt = RP.compare("old", a, "new", b)
        self.assertIn("B costs less", txt)
        self.assertIn("same within noise", txt)

    def test_budget_lower_ci_must_exceed(self):
        g = G.merge(None, synth_run(RIG, {
            "border": res("border", 0.9, 0.1),        # 0.8..1.0 > 0.6 -> over
            "plasma": res("plasma", 4.3, 0.5),        # 3.8..4.8, mean > 4 but lower end isn't -> near
            "glow": res("glow", 3.0, 3.0, "below-noise")}))
        status, rows = RP.budget_check(g, "solid")
        states = {r[0]: r[4] for r in rows}
        self.assertEqual(status, 1)
        self.assertEqual(states, {"border": "over", "plasma": "near", "glow": "ok"})

    def test_budget_chill_is_scaled(self):
        g = G.merge(None, synth_run(RIG, {"border@chill": res("border", 0.45, 0.05)}))  # 0.4..0.5 > 0.6*0.5
        status, rows = RP.budget_check(g, "solid")
        self.assertEqual((status, rows[0][0], rows[0][2], rows[0][4]), (1, "border@chill", 0.3, "over"))

    def test_recommend_strong_machine_suggests_beast(self):
        g = G.merge(None, synth_run(RIG, {"look": res("look", 1.0, 0.2, gpu_b=30.0), "border": res("border", 0.2, 0.05)}))
        rec = R.recommend(g, RIG)
        self.assertEqual(rec["verdict"], "strong")
        kinds = [(s["kind"], s.get("key")) for s in rec["suggestions"]]
        self.assertIn(("rig", "tier"), kinds)
        self.assertIn(("deck", "window.border_fps"), kinds)
        self.assertIn("bro lift recommend --write", R.text(rec))

    def test_recommend_weak_or_over_budget_cuts(self):
        g = G.merge(None, synth_run(RIG, {"look": res("look", 4.0, 0.3, gpu_b=450.0), "border": res("border", 0.9, 0.1)}))
        rec = R.recommend(g, RIG)
        self.assertEqual(rec["verdict"], "weak")
        keys = [s.get("key") for s in rec["suggestions"]]
        self.assertIn("window.border_fps", keys)
        self.assertIn("window.blur_passes", keys)
        self.assertNotIn("tier", keys)

    def test_recommend_write_uses_owner_tools(self):
        tmp = Path(tempfile.mkdtemp(prefix="lift-rec-", dir=os.environ.get("TMPDIR")))
        stub = tmp / "bro"
        stub.write_text(f"#!/bin/sh\necho \"$*\" >>{tmp}/bro.log\n")
        os.chmod(stub, 0o755)
        g = G.merge(None, synth_run(RIG, {"look": res("look", 1.0, 0.2, gpu_b=30.0)}))
        rec = R.recommend(g, RIG)
        fails = R.write(rec, bro=str(stub), log=lambda m: None)
        self.assertEqual(fails, 0)
        calls = (tmp / "bro.log").read_text()
        self.assertIn("deck set --all window.border_fps 30", calls)
        self.assertIn("spot", calls)
        from lift import env as E
        self.assertEqual(E.read_json(E.config_dir() / "rig-overrides.json")["tier"], "beast")

    def test_the_results_offer_what_is_not_set_yet(self):
        g = G.merge(None, synth_run(RIG, {"look": res("look", 1.0, 0.2, gpu_b=30.0)}))
        rec = R.recommend(g, RIG)
        changes = R.waiting(rec, {"window": {"border_fps": 15, "motion_blur_samples": 12}})
        self.assertEqual([s["key"] for s in changes], ["tier", "window.border_fps"])
        self.assertIn("·  The rainbow border at 30 frames a second", UI.suggested(changes))
        self.assertTrue({s["key"] for cuts in R.CUTS.values() for s in cuts if s["kind"] == "deck"} <= set(UI.SUGGESTED))
        self.assertEqual(R.waiting(rec | {"provisional": True}, {}), [])

        shown, written = [], []
        def dialog(screen, title, body, action, cancel="Cancel"):
            shown.append((title, action))
            return True
        with mock.patch.multiple(cli, live_signature=lambda: "sig", instance_info=lambda sig: {"wl_socket": "w"},
                                 Live=mock.Mock(), dialog=dialog, suggestions=lambda: (rec, changes)), \
                mock.patch.object(R, "write", lambda rec, log: written.append([s["key"] for s in rec["suggestions"]]) or 0):
            self.assertEqual(cli.open_desktop_report(), 0)
        self.assertEqual(shown, [("Lift results", "Use Lift’s suggestions"), ("Lift’s suggestions", "Done")])
        self.assertEqual(written, [["tier", "window.border_fps"]])


if __name__ == "__main__":
    unittest.main(verbosity=1)

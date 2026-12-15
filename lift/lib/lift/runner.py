"""Rounds: warm-up, interleaved A/B windows (AB, BA, AB, ...), busy checks, adaptive length, abort.

Per scenario:
  prepare scene -> warm-up (B then A, settle each, discarded) -> rounds until the CI of the headline
  metric is tight enough (or max_rounds) -> cleanup.
A window is "busy" when processes outside the target compositor and lift's own clients used more than
`limit_cpu` % of a core or `limit_gpu` ms/s of GPU, the GPU throttled, or the power source changed.
A round with a busy window is redone (up to max_redo times per scenario); in dev mode it is kept and
flagged instead (the numbers are then provisional anyway).
"""
from copy import deepcopy
import math
import time

from . import stats as S
from .meter import Abort, Meter
from .scenarios import Ctx, Unavailable

HEADLINE = "watts"
REPORTED = ("watts", "pkg_w", "gpu_w", "core_w", "psys_w", "nvidia_w", "dgpu_w", "igpu_w", "battery_w",
            "compositor_gpu_ms", "compositor_cpu_pct", "clients_gpu_ms", "fps", "ms_per_frame", "dgpu_awake", "gpu_mhz")
BUSY_FLAGS = ("busy-cpu", "busy-gpu", "gpu-throttled", "power-source-changed", "cpu-rail-jump")

PROFILES = {
    # window_s, settle_s, warm_s, min_rounds, max_rounds, null_rounds
    "quick": dict(window_s=4.0, settle_s=1.5, warm_s=1.5, min_rounds=3, max_rounds=3, null_rounds=2, idle_windows=2,
                  max_redo=1),
    "full": dict(window_s=8.0, settle_s=2.5, warm_s=2.5, min_rounds=5, max_rounds=8, null_rounds=4, idle_windows=4),
    "dev": dict(window_s=5.0, settle_s=2.0, warm_s=2.0, min_rounds=3, max_rounds=4, null_rounds=2, idle_windows=2),
}


class Config:
    def __init__(self, profile="full", **over):
        p = dict(PROFILES[profile])
        p.update({k: v for k, v in over.items() if v is not None})
        self.profile = profile
        self.window_s = float(p["window_s"])
        self.settle_s = float(p["settle_s"])
        self.warm_s = float(p["warm_s"])
        self.min_rounds = int(p["min_rounds"])
        self.max_rounds = int(p["max_rounds"])
        self.null_rounds = int(p["null_rounds"])
        self.idle_windows = int(p["idle_windows"])
        self.max_redo = int(p.get("max_redo", 3))
        self.limit_cpu = float(p.get("limit_cpu", 25.0))     # % of one core, outside target + lift
        self.limit_gpu = float(p.get("limit_gpu", 3.0))      # ms/s of GPU, outside target + lift
        self.rel_target = float(p.get("rel_target", 0.15))
        self.abs_target = float(p.get("abs_target", 0.05))   # W
        self.dev = bool(p.get("dev", profile == "dev"))
        self.startup_s = float(p.get("startup_s", 0.0))

    def as_dict(self):
        return {k: v for k, v in self.__dict__.items()}

    def estimate_s(self, scenarios, periods=None, timings=None, max_rounds=False, recorded=None, retries=False) -> float:
        """Minimum hands-off time (adaptive rounds can add to it). periods: {id: event period}."""
        periods = periods or {}
        timings = timings or {}
        rounds = self.max_rounds if max_rounds else self.min_rounds
        recorded = recorded or {}
        per_window = self.window_s + self.settle_s
        t = 0.0
        for s in scenarios:
            done = len(recorded.get(s, ()))
            if s == "null":
                t += self.warm_s + max(0, self.null_rounds - done) * 2 * per_window
            elif s == "idle":
                t += self.warm_s + max(0, self.idle_windows - done) * per_window
            else:
                w = max(self.window_s, 4 * periods[s]) if periods.get(s) else self.window_s
                settle, cap = timings.get(s, (0, math.inf))
                rejected = sum(pair["rejected"] for pair in recorded.get(s, ()))
                credited = done - rejected
                window = w if periods.get(s) else min(w, cap)
                pairs = max(0, rounds - credited)
                if retries and not self.dev:
                    pairs += max(0, self.max_redo - rejected)
                t += 2 * max(self.warm_s, settle) + pairs * 2 * (window + max(self.settle_s, settle)) + 1
        return t + self.startup_s


class Runner:
    def __init__(self, target, probeset, cfg: Config, registry: dict, ctx: Ctx, log=print, abort=None,
                 background=None, sleep=time.sleep, progress=None, recorded=None, checkpoint=None, stage=None):
        self.t = target
        self.ps = probeset
        self.cfg = cfg
        self.reg = registry
        self.ctx = ctx
        self.log = log
        self.abort = abort
        self.background = background or set()
        self.sleep = sleep
        self.progress = progress
        self.recorded = recorded if recorded is not None else {}
        self.checkpoint = checkpoint
        self.stage = stage
        self.current = None
        self.meter = Meter(probeset, frames=target.fps if target else None, sleep=sleep,
                           frames_total=getattr(target, "frames_total", None) if target else None)
        self.floor = {}     # metric -> noise floor (from the null scenario)
        self.headline_method = None
        self.null_abs = None
        self.results = {}

    # -------------------------------------------------------------------------------------- windows
    def _groups(self):
        return {"compositor": {self.t.pid} if self.t and self.t.pid else set(),
                "clients": self.t.child_pids() if self.t else set(),
                "background": set(self.background)}

    def _check_abort(self):
        return self.abort() if self.abort else None

    def _settle(self, secs):
        end = time.monotonic() + secs
        while True:
            why = self._check_abort()
            if why:
                raise Abort(why)
            left = end - time.monotonic()
            if left <= 0:
                return
            self.sleep(min(0.25, left))

    def window_len(self, scn):
        """Event loops need several events per window, or the count quantizes the energy."""
        if scn.kind == "event" and scn.period_s:
            return max(self.cfg.window_s, 4 * float(scn.period_s))
        return min(self.cfg.window_s, getattr(scn, "spec", {}).get("max_window_s", math.inf))

    def settle_len(self, scn, base):
        return max(base, getattr(scn, "spec", {}).get("settle_s", 0))

    def window(self, scn):
        r = self.meter.window(self.window_len(scn), groups=self._groups, abort=self._check_abort)
        self.headline_method = self.headline_method or r.get("method")
        m = r["metrics"]
        if m.get("other_cpu_pct", 0.0) > self.cfg.limit_cpu:
            r["flags"].append("busy-cpu")
        if m.get("other_gpu_ms", 0.0) > self.cfg.limit_gpu:
            r["flags"].append("busy-gpu")
        n = scn.events() if scn.kind == "event" else 0
        if n:
            r["events"] = n
        return r

    def _rail_jump(self, a, b):
        """The CPU rail moving by more than 3x its A/A floor (and >= 1 W) while neither the compositor nor
        lift's clients used more CPU: something else woke up (a build, an indexer). Both windows flagged."""
        fl = self.floor.get("core_w")
        ca, cb = a["metrics"].get("core_w"), b["metrics"].get("core_w")
        if fl is None or ca is None or cb is None:
            return
        ours = abs(sum(b["metrics"].get(k, 0.0) for k in ("compositor_cpu_pct", "clients_cpu_pct")) -
                   sum(a["metrics"].get(k, 0.0) for k in ("compositor_cpu_pct", "clients_cpu_pct")))
        if abs(cb - ca) > max(1.0, 3 * fl) and ours < 10.0:
            a["flags"].append("cpu-rail-jump")
            b["flags"].append("cpu-rail-jump")

    @staticmethod
    def _busy(*readings):
        return any(f in BUSY_FLAGS for r in readings for f in r["flags"])

    def _phase(self, scn, phase):
        scn.apply(self.ctx, phase)
        if scn.kind == "event":
            scn.events()  # don't count events from the settle period
        self._settle(self.settle_len(scn, self.cfg.settle_s))
        if scn.kind == "event":
            scn.events()
        applied = scn.readback(self.ctx, phase)
        result = self.window(scn)
        if applied is not None:
            scn.check_driver()
            result["applied"] = applied
        return result

    def _capture(self, scn, index, *phases, redo=0):
        """Persist whole paired samples. An interrupted arm is measured with its partner again."""
        history = self.recorded.setdefault(scn.id, [])
        if index < len(history):
            sample = deepcopy(history[index])
            self.headline_method = self.headline_method or sample["readings"][0].get("method")
            return sample
        readings = [self._phase(scn, phase) for phase in phases]
        if scn.kind in ("continuous", "event"):
            self._rail_jump(*readings)
        sample = {"readings": readings, "rejected": self._busy(*readings) and not self.cfg.dev and redo < self.cfg.max_redo
                  and scn.kind in ("continuous", "event")}
        if self.checkpoint:
            history.append(deepcopy(sample))
            self.checkpoint(self)
        return sample

    # -------------------------------------------------------------------------------------- scenarios
    def run_one(self, sid):
        fac = self.reg.get(sid)
        if fac is None:
            return {"id": sid, "skipped": "unknown scenario"}
        scn = fac()
        base = {"id": scn.id, "title": scn.title, "component": scn.component, "kind": scn.kind,
                "source": scn.source, "level": self.ctx.level}
        reset = getattr(self.t, "reset", None)
        if reset is not None:
            reset()  # every scenario starts from the original look (+ the run's baseline)
        try:
            if self.t.kind == "live" and not scn.live_ok:
                raise Unavailable("nested-only scenario")
            if self.t.kind == "nested" and not scn.nested_ok:
                raise Unavailable("live-only scenario")
            scn.check(self.ctx)
            scn.prepare(self.ctx)
        except Unavailable as e:
            self._cleanup(scn)
            return {**base, "skipped": str(e)}
        try:
            if scn.kind == "null":
                res = self._null(scn)
            elif scn.kind == "absolute":
                res = self._absolute(scn)
            else:
                res = self._ab(scn)
        except Unavailable as e:
            res = {"skipped": str(e)}
        finally:
            self._cleanup(scn)
        try:
            res.update(scn.result_extra())
        except Exception:
            pass
        return {**base, **res}

    def _cleanup(self, scn):
        try:
            scn.cleanup(self.ctx)
        except Exception as e:  # never let a cleanup error hide the result or skip restore
            self.log(f"lift: {scn.id}: cleanup: {e}")

    def _null(self, scn):
        diffs, wins, flags = {}, [], []
        self._settle(self.cfg.warm_s)
        for r in range(self.cfg.null_rounds):
            a1, a2 = self._capture(scn, r, "A", "A")["readings"]
            wins += [self._slim(a1, r, "A"), self._slim(a2, r, "A'")]
            if self._busy(a1, a2):
                flags.append(f"busy-round-{r + 1}")
            for k in REPORTED:
                if k in a1["metrics"] and k in a2["metrics"]:
                    diffs.setdefault(k, []).append(a2["metrics"][k] - a1["metrics"][k])
        absv = {}
        for w in wins:
            for k, v in w["m"].items():
                absv.setdefault(k, []).append(v)
        self.null_abs = {k: {"mean": S.ci95(v)[0], "ci95": (None if math.isinf(S.ci95(v)[1]) else S.ci95(v)[1]), "n": len(v)}
                         for k, v in absv.items() if k in REPORTED + ("other_cpu_pct", "other_gpu_ms")}
        metrics = {}
        for k, ds in diffs.items():
            fl = S.noise_floor(ds)
            self.floor[k] = fl
            m, h = S.ci95(ds)
            metrics[k] = {"floor": fl, "mean": m, "ci95": None if math.isinf(h) else h, "n": len(ds)}
        return {"rounds": self.cfg.null_rounds, "metrics": metrics, "flags": flags, "windows": wins,
                "method": f"A/A x{self.cfg.null_rounds}, {self.cfg.window_s:g} s windows"}

    def _absolute(self, scn):
        vals, wins, flags = {}, [], []
        self._settle(self.cfg.warm_s)
        for i in range(self.cfg.idle_windows):
            r = self._capture(scn, i, "A")["readings"][0]
            wins.append(self._slim(r, i, "A"))
            if self._busy(r):
                flags.append(f"busy-window-{i + 1}")
            for k in REPORTED + ("other_cpu_pct", "other_gpu_ms"):
                if k in r["metrics"]:
                    vals.setdefault(k, []).append(r["metrics"][k])
        metrics = {}
        for k, xs in vals.items():
            m, h = S.ci95(xs)
            metrics[k] = {"mean": m, "ci95": None if math.isinf(h) else h, "n": len(xs)}
        return {"rounds": self.cfg.idle_windows, "metrics": metrics, "flags": flags, "windows": wins,
                "method": f"{self.cfg.idle_windows} windows of {self.cfg.window_s:g} s"}

    def _ab(self, scn):
        cfg = self.cfg
        # warm-up: both states once, discarded (clocks, caches, first-frame costs)
        for phase in ("B", "A"):
            scn.apply(self.ctx, phase)
            self._settle(self.settle_len(scn, cfg.warm_s))
            scn.readback(self.ctx, phase)
        a_vals, b_vals, wins, flags = {}, {}, [], []
        events_b = []
        rounds = redo = 0
        while rounds < cfg.max_rounds:
            order = ("A", "B") if rounds % 2 == 0 else ("B", "A")
            sample = self._capture(scn, rounds + redo, *order, redo=redo)
            got = dict(zip(order, sample["readings"]))
            busy = self._busy(got["A"], got["B"])
            wins += [self._slim(got[ph], rounds, ph, busy) for ph in order]
            if sample["rejected"]:
                redo += 1
                flags.append(f"redo-busy-{redo}")
                continue
            if busy:
                flags.append(f"busy-round-{rounds + 1}")
            for k in REPORTED:
                a, b = got["A"]["metrics"].get(k), got["B"]["metrics"].get(k)
                a_vals.setdefault(k, []).append(a)
                b_vals.setdefault(k, []).append(b)
            if scn.kind == "event":
                events_b.append(got["B"].get("events", 0))
            rounds += 1
            if self.progress:
                self.progress(scn.id, rounds)
            if rounds >= cfg.min_rounds:
                d = S.paired(a_vals.get(HEADLINE, []), b_vals.get(HEADLINE, []))
                if not d or S.precise_enough(d, cfg.rel_target, max(cfg.abs_target, self.floor.get(HEADLINE) or 0)):
                    break
        metrics = {}
        for k in REPORTED:
            d = S.paired(a_vals.get(k, []), b_vals.get(k, []))
            if not d:
                continue
            v = S.verdict(d, self.floor.get(k))
            if any(f.startswith("busy-round") for f in flags):
                v["noisy"] = True   # busy rounds were kept (dev mode): provisional at best
            av = [x for x in a_vals[k] if x is not None]
            bv = [x for x in b_vals[k] if x is not None]
            v["a"], v["b"] = S.mean(av), S.mean(bv)
            v["a_range"], v["b_range"] = [min(av), max(av)], [min(bv), max(bv)]
            metrics[k] = v
        if scn.kind == "event" and not any(events_b) and scn.period_s:
            events_b = [self.window_len(scn) / float(scn.period_s)] * max(1, rounds)
            flags.append("events-estimated-from-period")
        res = {"rounds": rounds, "redone": redo, "metrics": metrics, "flags": flags, "windows": wins,
               "method": f"ABBA x{rounds}, {self.window_len(scn):g} s windows, {self.settle_len(scn, cfg.settle_s):g} s settle, {self.settle_len(scn, cfg.warm_s):g} s warm-up"}
        if scn.kind == "event":
            res["period_s"] = scn.period_s
            ev = S.mean(events_b) if events_b else 0
            res["events_per_window"] = ev
            w = metrics.get(HEADLINE)
            if w and ev:
                scale = self.window_len(scn) / ev
                res["joules_per_event"] = {"mean": w["mean"] * scale,
                                           "ci95": w["ci95"] * scale if w.get("ci95") is not None else None,
                                           "verdict": w["verdict"]}
        return res

    @staticmethod
    def _slim(r, rnd, ph, busy=None):
        m = r["metrics"]
        keep = {k: round(v, 4) for k, v in m.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        out = {"round": rnd + 1, "phase": ph, "dt": round(r["dt"], 3), "m": keep}
        if r["flags"]:
            out["flags"] = sorted(set(r["flags"]))
        if busy and (r["top_cpu"] or r["top_gpu"]):
            out["top"] = {"cpu": r["top_cpu"][:3], "gpu": r["top_gpu"][:3]}
        if r.get("applied") is not None:
            out["applied"] = r["applied"]
        if r.get("events"):
            out["events"] = r["events"]
        return out

    def key(self, sid):
        """Results of a non-default level live next to the full-send ones: "blur@chill"."""
        lvl = getattr(self.ctx, "level", "full-send")
        return sid if lvl == "full-send" or sid == "null" else f"{sid}@{lvl}"

    def run(self, ids):
        from .scenarios import order
        for sid in order(ids):
            self.log(f"lift: {sid} ...")
            t0 = time.monotonic()
            self.current = sid
            if self.stage:
                self.stage(sid)
            res = self.run_one(sid)
            res["seconds"] = round(time.monotonic() - t0, 1)
            self.results[self.key(sid)] = res
            self.recorded.pop(sid, None)
            self.current = None
            if self.checkpoint:
                self.checkpoint(self)
            if "skipped" in res:
                self.log(f"lift: {sid}: skipped — {res['skipped']}")
        if "idle" not in self.results and self.null_abs and getattr(self.ctx, "level", "full-send") == "full-send":
            n = self.results.get("null", {})
            self.results["idle"] = {"id": "idle", "title": "idle desktop, border still (absolute, from the A/A windows)", "component": "hypr",
                                    "kind": "absolute", "source": "builtin", "level": self.ctx.level,
                                    "metrics": self.null_abs, "rounds": n.get("rounds"), "flags": n.get("flags", []),
                                    "method": f"the {2 * (n.get('rounds') or 0)} A/A windows of the noise-floor check"}
        if self.checkpoint:
            self.checkpoint(self)
        return self.results

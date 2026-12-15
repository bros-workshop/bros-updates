"""One measurement window over every available probe.

Order inside a window: fdinfo + CPU snapshots first, then the energy counters start; at the end the
energy counters stop first, then the snapshots. So the (cheap but not free) /proc scans fall outside
the energy window. Power sensors that must be sampled (hwmon power, battery) are read every
`interval` s, frames once per second; all sampling happens in this thread (no extra wakeups beyond
what both A and B windows pay alike).
"""
import os
import time

from . import probes as P


class Reading(dict):
    """metrics: {name: value}; groups: per-group GPU/CPU; flags: [str]; notes: [str]."""


class Meter:
    def __init__(self, probeset: P.ProbeSet, frames=None, interval=0.25, sleep=time.sleep, frames_total=None):
        self.ps = probeset
        self.frames = frames              # callable -> commits/s of the target monitor (~1 s window), or None
        self.frames_total = frames_total  # callable -> monotonic frame counter, or None (preferred)
        self.interval = interval
        self.sleep = sleep
        self.freq_files = []
        if probeset is not None and getattr(probeset, "h", None) is not None:
            h = probeset.h
            self.freq_files = sorted(str(p) for p in h.sys.glob("class/drm/card[0-9]*/gt/gt0/rps_act_freq_mhz")) or \
                sorted(str(p) for p in h.sys.glob("class/drm/card[0-9]*/device/tile0/gt0/freq0/act_freq"))

    def window(self, seconds, groups=None, abort=None, other_gpu_limit=None) -> Reading:
        """groups(): {"compositor": {pid}, "clients": {pid,...}, "background": {pid}} (who is who).
        abort(): returns a reason string to stop now (raises Abort)."""
        h = self.ps.h
        g0 = groups() if groups else {}
        ft0 = self.frames_total() if self.frames_total else None
        tf0 = h.clock()
        td0 = h.clock()
        drm0 = self.ps.drm.snapshot()
        cpu0 = self.ps.cpu.begin()
        states = [(p, p.begin()) for p in self.ps.active]
        t0 = h.clock()
        wall0 = time.time()
        fps_vals, mhz = [], []
        next_frame = t0 + 1.0
        end = t0 + seconds
        try:
            while True:
                now = h.clock()
                if now >= end:
                    break
                self.sleep(min(self.interval, end - now))
                for p, st in states:
                    if hasattr(p, "sample"):
                        p.sample(st)
                for f in self.freq_files[:1]:
                    v = h.read_int(f)
                    if v is not None:
                        mhz.append(v)
                if ft0 is None and self.frames is not None and h.clock() >= next_frame:
                    v = self.frames()
                    if v is not None:
                        fps_vals.append(v)
                    next_frame += 1.0
                if abort is not None:
                    why = abort()
                    if why:
                        raise Abort(why)
        except BaseException:
            for probe, state in states:
                try:
                    probe.end(state)
                except Exception:
                    pass
            raise
        metrics, flags, notes, hw = {}, [], [], {}
        for p, st in states:
            r = p.end(st)
            for k, v in r.items():
                if k == "_flags":
                    flags += v
                elif k == "_notes":
                    notes += v
                elif k == "_hwmon":
                    hw.update(v)
                else:
                    metrics[k] = v
        t1 = h.clock()
        dt = t1 - t0
        cpu = self.ps.cpu.end(cpu0)
        drm1 = self.ps.drm.snapshot()
        td1 = h.clock()
        if ft0 is not None:
            ft1 = self.frames_total()
            tf1 = h.clock()
            if ft1 is not None and ft1 >= ft0 and tf1 > tf0:
                metrics["frames"] = ft1 - ft0
                fps_vals = [(ft1 - ft0) / (tf1 - tf0)]
        if mhz:
            metrics["gpu_mhz"] = sum(mhz) / len(mhz)
        span = td1 - td0  # the snapshots' own interval (a little longer than the energy window)
        per = self.ps.drm.delta(drm0, drm1, span) if span > 0 else {}
        procs = cpu.pop("_procs", {})
        metrics.update(cpu)
        w, how = P.headline(metrics)
        if w is not None:
            metrics["watts"] = w
        gw = P.gpu_watts(metrics)
        if gw is not None and "gpu_w" not in metrics:
            metrics["gpu_w"] = gw
        if fps_vals:
            metrics["fps"] = sum(fps_vals) / len(fps_vals)
        g = groups() if groups else g0
        mine = set()
        for name in ("compositor", "clients", "background"):
            pids = set(g.get(name, ())) | set(g0.get(name, ()))
            if name != "background":  # background (the live session during nested runs) stays noise
                mine |= pids
            gfx = sum(v["gfx_ms_s"] for pid, v in per.items() if pid in pids)
            cpu_pct = sum(c for pid, (_, c) in procs.items() if pid in pids)
            if pids:
                metrics[f"{name}_gpu_ms"] = gfx
                metrics[f"{name}_cpu_pct"] = cpu_pct
        mine.add(os.getpid())
        others = {pid: v for pid, v in per.items() if pid not in mine and v["gfx_ms_s"] > 0.05}
        metrics["other_gpu_ms"] = sum(v["gfx_ms_s"] for v in others.values())
        oc = {pid: c for pid, c in procs.items() if pid not in mine}
        metrics["other_cpu_pct"] = sum(c for _, c in oc.values())
        top_cpu = sorted(((c, comm, pid) for pid, (comm, c) in oc.items()), reverse=True)[:5]
        top_gpu = sorted(((v["gfx_ms_s"], v["comm"], pid) for pid, v in others.items()), reverse=True)[:5]
        if "compositor_gpu_ms" in metrics and metrics.get("fps"):
            metrics["ms_per_frame"] = metrics["compositor_gpu_ms"] / metrics["fps"]
        if P.throttled(h):
            flags.append("gpu-throttled")
        r = Reading(t=wall0, dt=dt, metrics=metrics, method=how, flags=flags, notes=notes,
                    top_cpu=[{"comm": c, "pid": p, "cpu_pct": round(v, 1)} for v, c, p in top_cpu if v >= 1.0],
                    top_gpu=[{"comm": c, "pid": p, "gpu_ms_s": round(v, 2)} for v, c, p in top_gpu])
        if hw:
            r["hwmon"] = hw
        return r


class Abort(Exception):
    pass

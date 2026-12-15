"""What can be measured on this machine, behind one small interface per source.

Every probe reads through a Host, whose sysfs/proc roots and command lookup can be pointed at a
fixture tree (test/fixtures/*), so hardware we don't have (NVIDIA hybrid laptop, AMD desktop) is
tested too. Nothing here writes anywhere or needs root.

Probe protocol:  detect() -> {"available": bool, "why": str, ...}
                 begin() -> state;  sample(state) (optional, called periodically);  end(state) -> metrics
Metric names (W unless noted) are documented in lift/README.md ("Metrics").
"""
import glob
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


class Host:
    """Filesystem roots and command lookup; tests inject fixture paths."""

    def __init__(self, sys_root="/sys", proc_root="/proc", which=None, clock=None, env=None):
        self.sys = Path(sys_root)
        self.proc = Path(proc_root)
        self._which = which or shutil.which
        self.clock = clock or time.monotonic
        self.env = env if env is not None else os.environ

    def which(self, cmd):
        override = self.env.get("LIFT_" + re.sub(r"[^A-Z0-9]", "_", cmd.upper()))
        if override:
            return override if os.access(override, os.X_OK) else None
        return self._which(cmd)

    @staticmethod
    def read(p, default=None):
        try:
            with open(p) as f:
                return f.read().strip()
        except OSError:
            return default

    def read_int(self, p, default=None):
        v = self.read(p)
        try:
            return int(v)
        except (TypeError, ValueError):
            return default


# ------------------------------------------------------------------------------------------- RAPL
RAPL_KEYS = {"core": "core", "uncore": "gpu", "dram": "dram", "psys": "psys"}


def rapl_key(name: str) -> str:
    if name.startswith("package"):
        return "pkg"
    return RAPL_KEYS.get(name, re.sub(r"[^a-z0-9]+", "_", name.lower()))


class Rapl:
    """powercap energy counters: intel-rapl (Intel; AMD Zen through intel_rapl_msr uses the same tree).
    package-N -> pkg (summed over packages), core, uncore -> gpu (Intel iGPU), dram, psys (platform).
    intel-rapl-mmio duplicates the package domain: only used when there is no MSR package."""
    name = "rapl"

    def __init__(self, host: Host):
        self.h = host
        self.domains = []

    def detect(self):
        base = self.h.sys / "class/powercap"
        msr = sorted(p for p in base.glob("intel-rapl:*") if (p / "energy_uj").exists() or (p / "name").exists())
        mmio = sorted(base.glob("intel-rapl-mmio:*"))
        doms, unreadable = [], []
        for d in msr:
            name = self.h.read(d / "name") or d.name
            e = self.h.read_int(d / "energy_uj")
            dom = {"path": str(d), "name": name, "key": rapl_key(name),
                   "max": self.h.read_int(d / "max_energy_range_uj", 2 ** 32), "readable": e is not None}
            (doms if e is not None else unreadable).append(dom)
        if not any(x["key"] == "pkg" for x in doms):
            for d in mmio:
                name = self.h.read(d / "name") or d.name
                if rapl_key(name) == "pkg" and self.h.read_int(d / "energy_uj") is not None:
                    doms.append({"path": str(d), "name": name + " (mmio)", "key": "pkg",
                                 "max": self.h.read_int(d / "max_energy_range_uj", 2 ** 32), "readable": True})
        self.domains = doms
        if doms:
            return {"available": True, "why": "", "domains": [f"{x['name']}->{x['key']}" for x in doms]}
        if unreadable:
            return {"available": False, "why": "RAPL energy counters are root-only (kernel default since 5.10); "
                    "`bro lift setup-rapl` explains the opt-in udev rule", "domains": []}
        return {"available": False, "why": "no RAPL powercap domains (no intel_rapl driver for this CPU)", "domains": []}

    def begin(self):
        return {d["path"]: (self.h.read_int(Path(d["path"]) / "energy_uj"), self.h.clock()) for d in self.domains}

    def end(self, st):
        out = {}
        for d in self.domains:
            e1, t1 = self.h.read_int(Path(d["path"]) / "energy_uj"), self.h.clock()
            e0, t0 = st.get(d["path"], (None, None))
            if e0 is None or e1 is None or t1 <= t0:
                continue
            de = e1 - e0
            if de < 0:  # wrapped
                de += d["max"] + 1
            k = d["key"] + "_w"
            out[k] = out.get(k, 0.0) + de / 1e6 / (t1 - t0)
        return out


# ------------------------------------------------------------------------------------------- hwmon
CPU_ENERGY_CHIPS = ("amd_energy", "zenergy")
POWER_SUPPLY_HINT = "/power_supply/"


class Hwmon:
    """hwmon sensors attached to a GPU (amdgpu power1_average / power1_input, i915/xe dGPU energy1_input,
    nouveau) and CPU energy drivers (amd_energy / zenergy: energy*_input in uJ). Batteries and
    adapters are skipped (see Battery). gpu_kinds: {pci_slot: integrated|discrete} from the rig."""
    name = "hwmon"

    def __init__(self, host: Host, gpu_kinds=None, cpu_vendor=None):
        self.h = host
        self.gpu_kinds = gpu_kinds or {}
        self.cpu_vendor = cpu_vendor
        self.sensors = []

    def _gpu_kind(self, dev: Path) -> str:
        slot = dev.name
        if slot in self.gpu_kinds:
            return self.gpu_kinds[slot]
        if self.h.read(dev / "boot_vga") == "0":
            return "discrete"
        vram = self.h.read_int(dev / "mem_info_vram_total")
        vendor = self.h.read(dev / "vendor")
        if vendor == "0x1002" and vram is not None:
            return "integrated" if vram <= 2 * 1024 ** 3 and self.cpu_vendor != "GenuineIntel" else "discrete"
        if vendor == "0x8086":
            return "integrated" if slot.endswith("00:02.0") else "discrete"
        return "discrete" if vendor in ("0x10de",) else "unknown"

    def detect(self):
        out = []
        for h in sorted(self.h.sys.glob("class/hwmon/hwmon*")):
            chip = self.h.read(h / "name") or h.name
            dev = (h / "device")
            devreal = Path(os.path.realpath(dev)) if dev.exists() else None
            if devreal is not None and POWER_SUPPLY_HINT in str(devreal) + "/":
                continue
            if chip.startswith(("BAT", "ADP", "AC")):
                continue
            is_gpu = devreal is not None and (devreal / "drm").is_dir()
            is_cpu = chip in CPU_ENERGY_CHIPS
            if not (is_gpu or is_cpu):
                continue
            kind = self._gpu_kind(devreal) if is_gpu else "cpu"
            for f in sorted(h.glob("energy*_input")):
                n = f.name.split("_")[0]
                lab = self.h.read(h / f"{n}_label") or n
                if self.h.read_int(f) is None:
                    continue
                out.append({"chip": chip, "label": lab, "file": str(f), "type": "energy", "kind": kind,
                            "slot": devreal.name if is_gpu else None})
            for n in sorted({p.name.split("_")[0] for p in h.glob("power*_input")} |
                            {p.name.split("_")[0] for p in h.glob("power*_average")}):
                f = h / f"{n}_average"
                if self.h.read_int(f) is None:
                    f = h / f"{n}_input"
                if self.h.read_int(f) is None:
                    continue
                if any(s["chip"] == chip and s["type"] == "energy" and s.get("slot") == (devreal.name if is_gpu else None)
                       for s in out):
                    continue  # an energy counter of the same device is better than sampled power
                lab = self.h.read(h / f"{n}_label") or n
                out.append({"chip": chip, "label": lab, "file": str(f), "type": "power", "kind": kind,
                            "slot": devreal.name if is_gpu else None})
        self.sensors = out
        if out:
            return {"available": True, "why": "", "sensors": [f"{s['chip']}:{s['label']} ({s['kind']}, {s['type']})" for s in out]}
        return {"available": False, "why": "no GPU/CPU power sensors in hwmon", "sensors": []}

    def begin(self):
        st = {"t": self.h.clock(), "e": {}, "p": {}}
        for s in self.sensors:
            v = self.h.read_int(s["file"])
            if s["type"] == "energy":
                st["e"][s["file"]] = v
            else:
                st["p"][s["file"]] = [v] if v is not None else []
        return st

    def sample(self, st):
        for s in self.sensors:
            if s["type"] == "power":
                v = self.h.read_int(s["file"])
                if v is not None:
                    st["p"][s["file"]].append(v)

    def end(self, st):
        self.sample(st)
        dt = self.h.clock() - st["t"]
        out, detail = {}, {}
        for s in self.sensors:
            if s["type"] == "energy":
                e0, e1 = st["e"].get(s["file"]), self.h.read_int(s["file"])
                if e0 is None or e1 is None or e1 < e0 or dt <= 0:
                    continue
                w = (e1 - e0) / 1e6 / dt
            else:
                vals = st["p"].get(s["file"]) or []
                if not vals:
                    continue
                w = sum(vals) / len(vals) / 1e6
            detail[f"{s['chip']}:{s['label']}"] = w
            k = {"cpu": "cpu_energy_w", "integrated": "igpu_w", "discrete": "dgpu_w"}.get(s["kind"], "gpu_other_w")
            out[k] = out.get(k, 0.0) + w
        if detail:
            out["_hwmon"] = detail
        return out


# ------------------------------------------------------------------------------------------- NVIDIA
def pci_gpus(host: Host, vendor: str):
    res = []
    for d in sorted(host.sys.glob("bus/pci/devices/*")):
        if host.read(d / "vendor") != vendor:
            continue
        cls = host.read(d / "class") or ""
        if not cls.startswith("0x03"):
            continue
        drv = os.path.basename(os.path.realpath(d / "driver")) if (d / "driver").exists() else None
        res.append({"slot": d.name, "path": str(d), "driver": drv})
    return res


class Nvidia:
    """NVIDIA board power from `nvidia-smi --query-gpu=power.draw` (sampled by one long-lived
    nvidia-smi -lms process), but ONLY while the GPU is awake: on a hybrid laptop the dGPU sits in
    D3cold (power/runtime_status = suspended) and querying it would wake it. A suspended GPU counts as
    0 W, and power/runtime_active_time tells whether an effect woke it up."""
    name = "nvidia"

    def __init__(self, host: Host, interval_ms=250):
        self.h = host
        self.gpus = []
        self.smi = None
        self.interval_ms = interval_ms

    def detect(self):
        self.gpus = pci_gpus(self.h, "0x10de")
        if not self.gpus:
            return {"available": False, "why": "no NVIDIA GPU", "gpus": []}
        self.smi = self.h.which("nvidia-smi")
        drivers = {g["driver"] for g in self.gpus}
        info = [f"{g['slot']} ({g['driver']}, {self._status(g)})" for g in self.gpus]
        if not self.smi:
            why = "nvidia-smi missing (nouveau or no nvidia-utils): only awake/asleep is known"
            return {"available": True, "partial": True, "why": why, "gpus": info, "drivers": sorted(filter(None, drivers))}
        return {"available": True, "why": "", "gpus": info}

    def _status(self, g):
        return self.h.read(Path(g["path"]) / "power/runtime_status") or "unknown"

    def _active_ms(self, g):
        return self.h.read_int(Path(g["path"]) / "power/runtime_active_time")

    def begin(self):
        st = {"t": self.h.clock(), "active": {g["slot"]: self._active_ms(g) for g in self.gpus},
              "status0": {g["slot"]: self._status(g) for g in self.gpus}, "proc": None}
        awake = [g for g in self.gpus if st["status0"][g["slot"]] not in ("suspended", "suspending")]
        if self.smi and awake:
            try:
                st["proc"] = subprocess.Popen(
                    [self.smi, "--query-gpu=pci.bus_id,power.draw", "--format=csv,noheader,nounits",
                     f"-lms={self.interval_ms}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            except OSError:
                st["proc"] = None
        return st

    def end(self, st):
        dt = max(1e-6, self.h.clock() - st["t"])
        samples = {}
        p = st.get("proc")
        if p is not None:
            p.terminate()
            try:
                out, _ = p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                out, _ = p.communicate()
            for line in (out or "").splitlines():
                parts = [x.strip() for x in line.split(",")]
                if len(parts) < 2:
                    continue
                try:
                    w = float(parts[1])
                except ValueError:
                    continue  # [N/A] (many mobile GPUs) or [Not Supported]
                samples.setdefault(parts[0].lower(), []).append(w)
        out = {}
        total, known, notes, awake_frac = 0.0, True, [], {}
        for g in self.gpus:
            a0, a1 = st["active"].get(g["slot"]), self._active_ms(g)
            frac = None
            if a0 is not None and a1 is not None:
                frac = max(0.0, min(1.0, (a1 - a0) / 1000.0 / dt))
            awake_frac[g["slot"]] = frac
            key = next((k for k in samples if k.endswith(g["slot"].lower()[-7:])), None)
            if key:
                total += sum(samples[key]) / len(samples[key])
            elif st["status0"].get(g["slot"]) == "suspended" and (frac is None or frac < 0.01):
                pass  # asleep the whole window: 0 W attributable
            else:
                known = False
                notes.append(f"{g['slot']} was awake but gave no power readings")
        if awake_frac:
            vals = [v for v in awake_frac.values() if v is not None]
            if vals:
                out["dgpu_awake"] = max(vals)
        if known:
            out["nvidia_w"] = total
        if notes:
            out["_notes"] = notes
        return out


# ------------------------------------------------------------------------------------------- battery
class Battery:
    """Whole-system draw from the battery while discharging: power_now (uW), else current_now (uA) x
    voltage_now (uV). The only number that includes the panel, RAM, SSD and Wi-Fi. While charging it
    reports the charge rate, so it is unavailable on AC. Many ECs update it only every few seconds:
    windows with fewer than 3 distinct readings are flagged coarse."""
    name = "battery"

    def __init__(self, host: Host):
        self.h = host
        self.bats = []

    def _batteries(self):
        res = []
        for p in sorted(self.h.sys.glob("class/power_supply/*")):
            if self.h.read(p / "type") != "Battery" or self.h.read(p / "scope") == "Device":
                continue
            res.append(p)
        return res

    def status(self):
        bats = self._batteries()
        if not bats:
            return None
        return {p.name: self.h.read(p / "status") or "Unknown" for p in bats}

    def remaining_wh(self):
        """Energy remaining at the current charge, where every pack reports a usable value."""
        packs = self._batteries()
        if not packs or not any(self.h.read(p / "status") == "Discharging" for p in packs):
            return None
        total = 0.0
        for pack in packs:
            energy = self.h.read_int(pack / "energy_now")
            if energy is not None and energy >= 0:
                total += energy / 1e6
                continue
            charge = self.h.read_int(pack / "charge_now")
            voltage = self.h.read_int(pack / "voltage_now")
            if charge is None or voltage is None or charge < 0 or voltage <= 0:
                return None
            total += charge * voltage / 1e12
        return total or None

    def detect(self):
        bats = self._batteries()
        if not bats:
            return {"available": False, "why": "no battery (desktop)"}
        st = {p.name: self.h.read(p / "status") for p in bats}
        if not any(v == "Discharging" for v in st.values()):
            return {"available": False, "why": f"on AC ({', '.join(f'{k} {v}' for k, v in st.items())}): "
                    "the battery reports the charge rate, not the system draw", "batteries": list(st)}
        self.bats = [p for p in bats if st[p.name] == "Discharging"]
        return {"available": True, "why": "", "batteries": [p.name for p in self.bats]}

    def _watts(self, p):
        pw = self.h.read_int(p / "power_now")
        if pw is not None:
            return pw / 1e6
        i, v = self.h.read_int(p / "current_now"), self.h.read_int(p / "voltage_now")
        if i is not None and v is not None:
            return i * v / 1e12
        return None

    def begin(self):
        return {"vals": [], "status": []}

    def sample(self, st):
        tot = 0.0
        for p in self.bats:
            w = self._watts(p)
            if w is None:
                return
            tot += abs(w)
        st["vals"].append(tot)
        st["status"].append(tuple(self.h.read(p / "status") for p in self.bats))

    def end(self, st):
        self.sample(st)
        vals = st["vals"]
        if not vals:
            return {}
        out = {"battery_w": sum(vals) / len(vals)}
        if len(set(round(v, 3) for v in vals)) < 3:
            out["_flags"] = ["battery-coarse"]
        if any(s != st["status"][0] for s in st["status"]) or any(x != "Discharging" for x in st["status"][0]):
            out.setdefault("_flags", []).append("power-source-changed")
        return out


# ------------------------------------------------------------------------------------------- DRM fdinfo
GFX_ENGINES = {"i915": ("render",), "amdgpu": ("gfx",), "xe": ("rcs", "ccs"), "msm": ("gpu",),
               "panfrost": ("fragment", "vertex-tiler"), "v3d": ("render", "bin"), "nouveau": ("gr",)}


def parse_fdinfo(text: str) -> dict:
    kv = {}
    for line in text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            kv[k.strip()] = v.strip()
    return kv


class DrmClients:
    """Per-process GPU time from DRM fdinfo (i915, xe, amdgpu, msm, panfrost, v3d, nouveau). The NVIDIA
    proprietary driver publishes no engine times. Clients are deduplicated by drm-client-id."""
    name = "fdinfo"

    def __init__(self, host: Host):
        self.h = host

    def snapshot(self, pids=None):
        res = {}
        procs = pids if pids is not None else [p.name for p in self.h.proc.glob("[0-9]*")]
        for pid in procs:
            pdir = self.h.proc / str(pid)
            try:
                fds = os.listdir(pdir / "fd")
            except OSError:
                continue
            seen = set()
            for fd in fds:
                try:
                    tgt = os.readlink(pdir / "fd" / fd)
                except OSError:
                    continue
                if "/dri/" not in tgt:
                    continue
                kv = parse_fdinfo(self.h.read(pdir / "fdinfo" / fd, "") or "")
                drv = kv.get("drm-driver")
                if not drv:
                    continue
                cid = kv.get("drm-client-id", fd)
                device = kv.get("drm-pdev")
                client = (drv, device, cid)
                if client in seen:
                    continue
                seen.add(client)
                ent = res.setdefault(int(pid), {"comm": self.h.read(pdir / "comm", "?"), "clients": {}})
                eng, cyc, tot = {}, {}, {}
                for k, v in kv.items():
                    num = v.split()[0] if v else ""
                    if not num.isdigit():
                        continue
                    if k.startswith("drm-engine-") and not k.startswith("drm-engine-capacity"):
                        eng[k[len("drm-engine-"):]] = int(num)
                    elif k.startswith("drm-cycles-"):
                        cyc[k[len("drm-cycles-"):]] = int(num)
                    elif k.startswith("drm-total-cycles-"):
                        tot[k[len("drm-total-cycles-"):]] = int(num)
                ent["clients"][client] = {"driver": drv, "pdev": device, "eng": eng, "cyc": cyc, "tot": tot}
        return res

    def detect(self):
        snap = self.snapshot([os.getpid()]) if self.h.proc == Path("/proc") else self.snapshot()
        drivers = sorted({c["driver"] for p in snap.values() for c in p["clients"].values()})
        if not drivers:
            # we hold no DRM fd ourselves; look at anything we can see
            snap = self.snapshot()
            drivers = sorted({c["driver"] for p in snap.values() for c in p["clients"].values()})
        timed = [d for d in drivers if d in GFX_ENGINES or d not in ("nvidia", "nvidia-drm", "evdi")]
        if not drivers:
            return {"available": False, "why": "no DRM clients visible", "drivers": []}
        if not timed:
            return {"available": False, "why": f"driver(s) {', '.join(drivers)} publish no per-process GPU time", "drivers": drivers}
        return {"available": True, "why": "", "drivers": drivers}

    @staticmethod
    def busy_ns(c0, c1, dt):
        """(gfx_ns, all_ns) spent between two snapshots of one client."""
        if c1["driver"] in ("nvidia", "nvidia-drm"):
            return 0.0, 0.0
        gfx_names = GFX_ENGINES.get(c1["driver"])
        gfx = alln = 0.0
        for e, v in c1["eng"].items():
            d = v - c0["eng"].get(e, v)
            if d < 0:
                continue
            alln += d
            if gfx_names is None or e in gfx_names:
                gfx += d
        for e, v in c1["cyc"].items():  # xe: busy cycles / total cycles of the engine class
            dc = v - c0["cyc"].get(e, v)
            dtot = c1["tot"].get(e, 0) - c0["tot"].get(e, 0)
            if dc < 0 or dtot <= 0:
                continue
            ns = dc / dtot * dt * 1e9
            alln += ns
            if gfx_names is None or e in gfx_names:
                gfx += ns
        return gfx, alln

    def delta(self, s0, s1, dt):
        """{pid: {"comm", "gfx_ms_s", "all_ms_s", "pdevs"}} for clients present in both snapshots."""
        out = {}
        for pid, p1 in s1.items():
            p0 = s0.get(pid)
            if not p0:
                continue
            gfx = alln = 0.0
            pdevs = set()
            for key, c1 in p1["clients"].items():
                c0 = p0["clients"].get(key)
                if not c0:
                    continue
                g, a = self.busy_ns(c0, c1, dt)
                gfx += g
                alln += a
                if c1.get("pdev"):
                    pdevs.add(c1["pdev"])
            out[pid] = {"comm": p1["comm"], "gfx_ms_s": gfx / 1e6 / dt, "all_ms_s": alln / 1e6 / dt, "pdevs": sorted(pdevs)}
        return out


# ------------------------------------------------------------------------------------------- CPU
class Cpu:
    """System CPU busy (all cores, % of one core) from /proc/stat, plus per-process CPU of the pids
    lift cares about and the top other processes (to say *what* made a machine busy)."""
    name = "cpu"

    def __init__(self, host: Host):
        self.h = host
        self.hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100

    def _stat(self):
        line = (self.h.read(self.h.proc / "stat", "") or "").splitlines()
        f = line[0].split()[1:] if line else []
        vals = [int(x) for x in f]
        if len(vals) < 4:
            return None
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        return sum(vals[:8]), idle

    def _procs(self):
        res = {}
        for p in self.h.proc.glob("[0-9]*"):
            s = self.h.read(p / "stat")
            if not s or ")" not in s:
                continue
            comm = s[s.index("(") + 1:s.rindex(")")]
            f = s.rsplit(")", 1)[1].split()
            try:
                res[int(p.name)] = (comm, int(f[11]) + int(f[12]))
            except (IndexError, ValueError):
                continue
        return res

    def begin(self):
        return {"t": self.h.clock(), "stat": self._stat(), "procs": self._procs()}

    def end(self, st):
        dt = max(1e-6, self.h.clock() - st["t"])
        s1 = self._stat()
        out = {}
        if st["stat"] and s1:
            tot = s1[0] - st["stat"][0]
            idle = s1[1] - st["stat"][1]
            ncpu = os.cpu_count() or 1
            if tot > 0:
                out["sys_cpu_pct"] = 100.0 * (tot - idle) / tot * ncpu  # % of one core
        p1 = self._procs()
        per = {}
        for pid, (comm, t1) in p1.items():
            c0 = st["procs"].get(pid)
            if c0 is None or c0[0] != comm:
                continue
            d = (t1 - c0[1]) / self.hz / dt * 100.0
            if d > 0:
                per[pid] = (comm, d)
        out["_procs"] = per
        return out


# ------------------------------------------------------------------------------------------- context
def context(host: Host) -> dict:
    """Conditions that change the numbers (recorded with every run; nothing is changed)."""
    c = {}
    bl = sorted(host.sys.glob("class/backlight/*"))
    if bl:
        b, m = host.read_int(bl[0] / "brightness"), host.read_int(bl[0] / "max_brightness")
        if b is not None and m:
            c["brightness_pct"] = round(100.0 * b / m, 1)
    ac = None
    for p in sorted(host.sys.glob("class/power_supply/*")):
        t = host.read(p / "type")
        if t in ("Mains", "USB", "Wireless") and host.read(p / "scope") != "Device":
            on = host.read(p / "online")
            if on is not None:
                ac = (ac or False) or on == "1"
        if t == "Battery" and host.read(p / "scope") != "Device":
            c.setdefault("battery", {})[p.name] = {"status": host.read(p / "status"), "capacity": host.read_int(p / "capacity")}
    bats = c.get("battery", {})
    if ac is None:
        ac = not any(v.get("status") == "Discharging" for v in bats.values())
    c["ac"] = ac
    c["platform_profile"] = host.read(host.sys / "firmware/acpi/platform_profile")
    c["governor"] = host.read(host.sys / "devices/system/cpu/cpu0/cpufreq/scaling_governor")
    c["epp"] = host.read(host.sys / "devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
    la = (host.read(host.proc / "loadavg", "") or "").split()
    if la:
        c["loadavg"] = [float(x) for x in la[:3]]
    temps = []
    for z in sorted(host.sys.glob("class/thermal/thermal_zone*")):
        if host.read(z / "type") in ("x86_pkg_temp", "TCPU", "k10temp", "acpitz"):
            t = host.read_int(z / "temp")
            if t is not None:
                temps.append(round(t / 1000.0, 1))
    if temps:
        c["temp_c"] = max(temps)
    thr = []
    for gt in sorted(host.sys.glob("class/drm/card*/gt/gt*")):
        if host.read(gt / "throttle_reason_status") == "1":
            thr.append(gt.parent.parent.name)
    if thr:
        c["gpu_throttled"] = thr
    return c


def throttled(host: Host) -> bool:
    return any(host.read(gt / "throttle_reason_status") == "1" for gt in host.sys.glob("class/drm/card*/gt/gt*"))


# ------------------------------------------------------------------------------------------- the set
def headline(m: dict) -> tuple:
    """The one "watts" number of a window and how it was made: CPU package (includes the iGPU on Intel
    and AMD APUs) + discrete GPU board power when measured; battery (whole system) only when there is
    no package counter. Overlapping sensors (Intel uncore, APU amdgpu) are never added on top."""
    base, how = None, []
    if "pkg_w" in m:
        base, how = m["pkg_w"], ["rapl:package"]
    elif "cpu_energy_w" in m:
        base, how = m["cpu_energy_w"], ["hwmon:cpu-energy"]
    dg = 0.0
    dg_parts = []
    if "nvidia_w" in m:
        dg += m["nvidia_w"]
        dg_parts.append("nvidia-smi")
    if "dgpu_w" in m:
        dg += m["dgpu_w"]
        dg_parts.append("hwmon:dgpu")
    if base is not None:
        return base + dg, "+".join(how + dg_parts)
    if "battery_w" in m:
        return m["battery_w"], "battery"
    if dg_parts:
        return dg, "+".join(dg_parts) + " (GPU board only)"
    if "igpu_w" in m:
        return m["igpu_w"], "hwmon:igpu (GPU only)"
    return None, "none"


def gpu_watts(m: dict):
    """A GPU-side number for the GPU column: Intel uncore (RAPL), else integrated/discrete hwmon/nvidia."""
    for k in ("gpu_w", "igpu_w"):
        if k in m:
            return m[k]
    if "nvidia_w" in m or "dgpu_w" in m:
        return m.get("nvidia_w", 0.0) + m.get("dgpu_w", 0.0)
    return None


class ProbeSet:
    def __init__(self, host: Host = None, rig: dict = None, want_battery=True):
        self.h = host or Host()
        rig = rig or {}
        kinds = {g.get("pci"): g.get("kind") for g in rig.get("gpus", []) if g.get("pci")}
        cpu_vendor = (rig.get("cpu") or {}).get("vendor")
        self.all = [Rapl(self.h), Hwmon(self.h, kinds, cpu_vendor), Nvidia(self.h), Battery(self.h)]
        if not want_battery:
            self.all.pop()
        self.drm = DrmClients(self.h)
        self.cpu = Cpu(self.h)
        self.found = {}
        self.active = []

    def detect(self) -> dict:
        self.found, self.active = {}, []
        for p in self.all:
            try:
                r = p.detect()
            except OSError as e:
                r = {"available": False, "why": f"error: {e}"}
            self.found[p.name] = r
            if r.get("available"):
                self.active.append(p)
        self.found["fdinfo"] = self.drm.detect()
        self.found["cpu"] = {"available": (self.h.proc / "stat").exists(), "why": ""}
        return self.found

    def sampled(self):
        return [p for p in self.active if hasattr(p, "sample")]

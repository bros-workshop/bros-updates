"""Read-only machine reports for the sentences people actually say:
  bro battery   "how much battery is left"      charge, time left, draw, health
  bro heat      "why is my fan loud"            temperatures, fans, who is making the heat, the level
  bro load      "why is it slow"                CPU/memory/IO pressure, top processes, what HyprBro runs
  bro hogs      "who is eating my battery"      top CPU and GPU users over a short sample, package watts
  bro changes   "what changed"                  a timeline: decks, levels, bails, installs, package upgrades
Everything is sysfs/procfs/state files; one short sample (~0.6 s) where rates are needed. Nothing is changed.
"""
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import NamedTuple

from . import env, state, term, ui

HZ = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def _read(p, default=None):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return default


def _int(p, default=None):
    v = _read(p)
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


# ------------------------------------------------------------------------------------------- probes
def _supplies(types):
    root = Path(os.environ.get("LINGO_SYSFS", "/sys")) / "class/power_supply"
    try:
        supplies = sorted(root.iterdir())
    except OSError:
        return
    for d in supplies:
        if _read(d / "type") not in types:
            continue
        ev = {}
        for line in (_read(d / "uevent") or "").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                ev[k.removeprefix("POWER_SUPPLY_").lower()] = v
        if (ev.get("scope") or _read(d / "scope")) == "Device" or (ev.get("present") or _read(d / "present")) == "0":
            continue
        yield d, ev


def batteries() -> list[dict]:
    out = []
    for d, ev in _supplies({"Battery"}):
        def num(k):
            try:
                n = int(ev[k] if k in ev else _read(d / k))
                return n if 0 <= n < 2**63 else None
            except (TypeError, ValueError):
                return None
        e_now, e_full, e_design = num("energy_now"), num("energy_full"), num("energy_full_design")
        p_now, capacity = num("power_now"), num("capacity")
        if e_now is None or p_now is None:
            voltage = num("voltage_now")
            if voltage:
                def convert(k):
                    n = num(k)
                    return n * voltage // 1_000_000 if n is not None else None
                if e_now is None and (remaining := convert("charge_now")) is not None:
                    e_now = remaining
                    e_full = e_full or convert("charge_full")
                    e_design = e_design or convert("charge_full_design")
                if p_now is None:
                    p_now = convert("current_now")
        if capacity is not None and capacity > 100:
            capacity = None
        # A charge-only gauge can still report a percentage and a time. It
        # cannot supply watts without a voltage, or be summed with other packs.
        charge = {}
        if e_now is None or not (e_full and e_design):
            charge = {k: v for k in ("charge_now", "charge_full", "charge_full_design", "current_now")
                      if (v := num(k)) is not None}
        now, full = (e_now, e_full) if e_now is not None else (charge.get("charge_now"), charge.get("charge_full"))
        if capacity is None and full and now is not None and now <= full:
            capacity = round(100 * now / full)
        out.append({"name": d.name, "status": ev.get("status") or _read(d / "status", "?"), "capacity": capacity,
                    "energy_now": e_now, "energy_full": e_full, "energy_design": e_design, "power_now": p_now,
                    "cycles": num("cycle_count"), "model": ev.get("model_name"), **charge})
    return out


def on_ac() -> bool | None:
    states = [ev.get("online") or _read(d / "online") for d, ev in
              _supplies({"Mains", "USB", "USB_C", "USB_PD", "USB_PD_DRP", "Wireless", "BrickID"})]
    if "1" in states:
        return True
    return False if states and all(value == "0" for value in states) else None


class BatteryReading(NamedTuple):
    capacity: int | None
    health: int | None
    status: str
    watts: float | None
    hours: float | None


def battery_reading(packs) -> BatteryReading:
    """Combine only comparable counters. A missing pack rate cannot count as zero watts."""
    def total(key):
        values = [p.get(key) for p in packs]
        if values and all(v is not None and v >= 0 and (v or key == "energy_now") for v in values):
            return sum(values)
        return None

    now, full, design = map(total, ("energy_now", "energy_full", "energy_design"))
    cap = packs[0].get("capacity") if len(packs) == 1 else None
    if cap is None and full and now is not None and now <= full:
        cap = round(100 * now / full)
    health = round(100 * full / design) if full and design else None
    states = {p.get("status") for p in packs}
    active = states - {"Full", "Not charging"}
    status = next(iter(active)) if len(active) == 1 else (
        "Full" if states == {"Full"} else "Not charging" if states and not active else "?")
    rates = [p.get("power_now") for p in packs if p.get("status") == status]
    rate = sum(rates) if rates and all(x and x > 0 for x in rates) else None
    watts = rate / 1e6 if rate and status in {"Charging", "Discharging"} else None
    if len(packs) == 1:
        pack = packs[0]
        if health is None and pack.get("charge_full") and pack.get("charge_full_design"):
            health = round(100 * pack["charge_full"] / pack["charge_full_design"])
        if now is None and pack.get("charge_now") is not None:
            now, full, rate = pack["charge_now"], pack.get("charge_full"), pack.get("current_now")
    hours = None
    if status in {"Charging", "Discharging"} and rate:
        if now is not None and status == "Discharging":
            hours = now / rate
        elif now is not None and full and full > now:
            hours = (full - now) / rate
    return BatteryReading(cap, health, status, watts, hours)


def temps() -> list[tuple[str, float]]:
    """[(label, °C)] from hwmon (CPU package/cores, NVMe, GPU…), hottest first."""
    out = []
    root = Path(os.environ.get("LINGO_SYSFS", "/sys")) / "class/hwmon"
    if root.is_dir():
        for h in sorted(root.iterdir()):
            name = _read(h / "name", h.name)
            for f in sorted(h.glob("temp*_input")):
                v = _int(f)
                if v is None or v <= 0:
                    continue
                lab = _read(f.with_name(f.name.replace("_input", "_label"))) or name
                if name == "coretemp" and lab.startswith("Core "):
                    lab = "cpu " + lab.lower()
                elif name == "coretemp":
                    lab = "cpu"
                elif name in ("k10temp", "zenpower"):
                    lab = "cpu" if lab in ("Tctl", "Tdie", name) else "cpu " + lab
                elif name in ("amdgpu", "nouveau", "i915", "xe"):
                    lab = "gpu" + ("" if lab in (name, "edge") else " " + lab)
                elif name == "nvme":
                    lab = "ssd" + ("" if lab == "Composite" else " " + lab.lower())
                out.append((lab, v / 1000))
    # keep the hottest reading per label family
    best = {}
    for lab, t in out:
        fam = lab.split()[0]
        if fam not in best or t > best[fam][1]:
            best[fam] = (lab, t)
    return sorted(best.values(), key=lambda x: -x[1])


def fans() -> list[tuple[str, int]]:
    out = []
    root = Path(os.environ.get("LINGO_SYSFS", "/sys")) / "class/hwmon"
    if root.is_dir():
        for h in sorted(root.iterdir()):
            for f in sorted(h.glob("fan*_input")):
                v = _int(f)
                if v is not None:
                    out.append((_read(f.with_name(f.name.replace("_input", "_label"))) or _read(h / "name", "fan"), v))
    return out


def _proc_cpu() -> dict[int, tuple[str, int]]:
    out = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat") as f:
                s = f.read()
            name = s[s.index("(") + 1:s.rindex(")")]
            rest = s[s.rindex(")") + 2:].split()
            out[int(d)] = (name, int(rest[11]) + int(rest[12]))
        except (OSError, ValueError, IndexError):
            continue
    return out


def _proc_gpu() -> dict[tuple[str, str], tuple[int, int]]:
    """{(pdev, client-id): (pid, busy ns over every engine)} from DRM fdinfo."""
    out = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        fdd = f"/proc/{d}/fd"
        try:
            fds = os.listdir(fdd)
        except OSError:
            continue
        for fd in fds:
            try:
                if not os.readlink(f"{fdd}/{fd}").startswith("/dev/dri/"):
                    continue
                with open(f"/proc/{d}/fdinfo/{fd}") as f:
                    info = f.read()
            except OSError:
                continue
            cid = re.search(r"^drm-client-id:\s*(\d+)", info, re.M)
            if not cid:
                continue
            pdev = re.search(r"^drm-pdev:\s*(\S+)", info, re.M)
            ns = sum(int(x) for x in re.findall(r"^drm-engine-[\w-]+:\s*(\d+) ns", info, re.M))
            out[(pdev.group(1) if pdev else "", cid.group(1))] = (int(d), ns)
    return out


def _rapl() -> dict[str, int]:
    out = {}
    root = Path("/sys/class/powercap")
    for z in ("intel-rapl:0", "intel-rapl:0:1"):
        v = _int(root / z / "energy_uj")
        if v is not None:
            out[_read(root / z / "name", z)] = v
    return out


def _comm(pid: int) -> str:
    return _read(f"/proc/{pid}/comm", "?")


def sample(seconds: float = 0.6) -> dict:
    """CPU % per process, GPU % per client, package/GPU watts over a short window."""
    c0, g0, r0, t0 = _proc_cpu(), _proc_gpu(), _rapl(), time.monotonic()
    time.sleep(seconds)
    c1, g1, r1, t1 = _proc_cpu(), _proc_gpu(), _rapl(), time.monotonic()
    dt = max(1e-3, t1 - t0)
    cpu = {}
    for pid, (name, ticks) in c1.items():
        if pid in c0:
            d = ticks - c0[pid][1]
            if d > 0:
                cpu.setdefault(name, 0.0)
                cpu[name] += d / HZ / dt * 100
    gpu = {}
    for k, (pid, ns) in g1.items():
        if k in g0:
            d = ns - g0[k][1]
            if d > 0:
                n = _comm(pid)
                gpu[n] = gpu.get(n, 0.0) + d / 1e9 / dt * 100
    watts = {}
    for k, v in r1.items():
        if k in r0 and v >= r0[k]:
            watts[k] = (v - r0[k]) / 1e6 / dt
    return {"cpu": sorted(cpu.items(), key=lambda x: -x[1]), "gpu": sorted(gpu.items(), key=lambda x: -x[1]),
            "watts": watts, "seconds": dt}


def pressure() -> dict:
    out = {}
    for k in ("cpu", "memory", "io"):
        t = _read(f"/proc/pressure/{k}") or ""
        m = re.search(r"some avg10=([\d.]+)", t)
        if m:
            out[k] = float(m.group(1))
    return out


def meminfo() -> dict:
    out = {}
    for line in (_read("/proc/meminfo") or "").splitlines():
        k, _s, v = line.partition(":")
        try:
            out[k] = int(v.split()[0]) * 1024
        except (ValueError, IndexError):
            pass
    return out


def _gib(b):
    return f"{b / 2**30:.1f} GiB"


def _hm(hours: float) -> str:
    h = int(hours)
    m = int(round((hours - h) * 60))
    if m == 60:
        h, m = h + 1, 0
    return f"{h} h {m:02d} min" if h else f"{m} min"


def _bar(p, frac: float, width: int = 24, colors=None) -> str:
    frac = max(0.0, min(1.0, frac))
    n = int(round(frac * width))
    full, empty = ("█", "░") if p.unicode else ("#", ".")
    if not p.color:
        return full * n + empty * (width - n)
    cols = colors or [p.pal["bad"], p.pal["warn"], p.pal["good"]]
    seg = "".join(p._c(term.along(cols, i / max(1, width - 1)), 38) + full for i in range(n))
    return seg + p._c(p.mutedc, 38) + empty * (width - n) + "\x1b[0m"


def _para(p, text: str, W: int, indent: int = 3) -> list[str]:
    return [" " * indent + l for l in p.wrap(text, W - indent - 1)]


def _effects_line(p) -> str:
    s = state.send()
    b = state.bail()
    if b.get("bailed"):
        return "HyprBro is bailed: no effects run."
    lvl = s.get("level") or "full-send"
    d = state.deck()
    return f"HyprBro rides **{d.get('name') or '?'}** at **{lvl}**" + {
        "full-send": " — every effect at full quality.",
        "chill": " — effects already trimmed for power.",
        "locked-in": " — effects off.",
    }.get(lvl, ".")


# ------------------------------------------------------------------------------------------- reports
def battery_report(p) -> tuple[list[str], int]:
    W = min(p.width, 88)
    bats = batteries()
    out = [""]
    if not bats:
        out.append("  " + p.markup("No battery here."))
        return out + [""], 0
    ac = on_ac()
    cap, _, status, watts, hours = battery_reading(bats)
    headline = f"{cap}% left" if cap is not None else "Charge unavailable"
    if status == "Discharging" and hours is not None:
        headline += f" — about **{_hm(hours)}** at the current draw" + (f" ({watts:.1f} W)" if watts else "")
    elif status == "Charging" and hours is not None:
        headline += f", charging — full in about **{_hm(hours)}**" + (f" ({watts:.1f} W in)" if watts else "")
    elif status != "?":
        headline += f", {status.lower()}" + (" (plugged in)" if ac else "")
    out.append("  " + p.markup(headline))
    if cap is not None:
        out.append("  " + _bar(p, cap / 100, min(48, W - 6)))
    out.append("")
    rows = []
    for b in bats:
        pct = battery_reading([b]).health
        health = f"{pct}% of new" if pct is not None else "?"
        charge = f"{b['capacity']}%" if b["capacity"] is not None else "?"
        rows.append((b["name"], f"{charge} · {b['status'].lower()} · health {health}"
                     + (f" · {b['cycles']} cycles" if b.get("cycles") else "")))
    rows.append(("power", "on the charger" if ac else "on battery" if ac is False else "unknown"))
    s = state.send()
    if s.get("level"):
        rows.append(("level", f"**{s['level']}**" + (" — Send switches to chill on battery by itself" if ac else "")))
    out += ui.twocol(p, rows, W, indent=3, maxleft=10, left_style=p.dim)
    out += [""] + _para(p, "_more:_ `bro hogs` _(who's using the power) ·_ `bro send chill` _(save some) ·_ "
                        "`bro lift report` _(what the effects cost)_", W) + [""]
    return out, 0


def heat_report(p, samp=None) -> tuple[list[str], int]:
    W = min(p.width, 88)
    ts = temps()
    fs = fans()
    samp = samp or sample()
    out = [""]
    hot = ts[0] if ts else None
    top = samp["cpu"][:5]
    total_cpu = sum(v for _n, v in samp["cpu"])
    ncpu = os.cpu_count() or 1
    busy = total_cpu / ncpu
    if hot and hot[1] >= 85:
        head = f"It's running **hot**: {hot[0]} at {hot[1]:.0f} °C."
    elif busy > 40:
        head = f"The CPU is **busy** ({busy:.0f}% of {ncpu} threads) — that's what spins the fan up."
    elif hot:
        head = f"Nothing alarming: hottest is {hot[0]} at {hot[1]:.0f} °C, CPU {busy:.0f}% busy."
    else:
        head = f"CPU {busy:.0f}% busy; this machine doesn't report temperatures to the user."
    if top and top[0][1] >= 30:
        head += f" Biggest load: **{top[0][0]}** ({top[0][1]:.0f}% of one thread)."
    out += ["  " + l for l in p.wrap(head, W - 4)]
    out.append("")
    if ts:
        out.append(ui.header(p, "temperatures", "warn", W))
        for lab, t in ts[:6]:
            col = [p.pal["good"], p.pal["warn"], p.pal["bad"]]
            out.append("   " + p.pad(lab, 12) + f"{t:5.0f} °C  " + _bar(p, (t - 30) / 70, 28, col))
        out.append("")
    if fs:
        out.append("   " + p.dim("fans: ") + ", ".join(f"{n} {v} rpm" for n, v in fs))
    else:
        out.append("   " + p.dim("fans: this machine doesn't report fan speed (the embedded controller runs them)"))
    out.append("")
    out.append(ui.header(p, "who's making heat", "rig", W))
    rows = [(n, f"{v:5.0f}% cpu") for n, v in top] or [("nothing", "idle")]
    for n, v in samp["gpu"][:3]:
        rows.append((n, f"{v:5.0f}% gpu"))
    if samp["watts"]:
        rows.append(("package", " · ".join(f"{k} {v:.1f} W" for k, v in samp["watts"].items())))
    out += ui.twocol(p, rows, W, indent=3, maxleft=22, left_style=lambda s: p.bold(s))
    out += [""] + _para(p, _effects_line(p) + " Quieter: `bro send chill` (or `bro send locked-in`); "
                                   "the effects only cost while something moves.", W) + [""]
    return out, 0


def load_report(p, samp=None) -> tuple[list[str], int]:
    W = min(p.width, 88)
    samp = samp or sample()
    pr = pressure()
    mem = meminfo()
    ncpu = os.cpu_count() or 1
    la = (_read("/proc/loadavg") or "0 0 0").split()[:3]
    avail, total = mem.get("MemAvailable", 0), mem.get("MemTotal", 1)
    swap_used = mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)
    reasons = []
    if pr.get("memory", 0) > 5 or avail / total < 0.1:
        reasons.append(f"memory is tight ({_gib(avail)} free of {_gib(total)}; tasks wait on memory {pr.get('memory', 0):.0f}% of the time)")
    if pr.get("io", 0) > 10:
        reasons.append(f"the disk is busy (tasks waiting on IO {pr['io']:.0f}% of the time)")
    if pr.get("cpu", 0) > 20 or float(la[0]) > ncpu:
        reasons.append(f"the CPU is saturated (load {la[0]} on {ncpu} threads; waiting for CPU {pr.get('cpu', 0):.0f}% of the time)")
    top = samp["cpu"][:6]
    if not reasons and top and top[0][1] > 80:
        reasons.append(f"**{top[0][0]}** is using {top[0][1]:.0f}% of a CPU thread")
    head = ("Slow because " + "; ".join(reasons) + ".") if reasons else \
        "The machine itself isn't under pressure right now (CPU, memory and disk are fine)."
    out = [""] + ["  " + l for l in p.wrap(head, W - 4)] + [""]
    out.append(ui.header(p, "pressure", "power", W))
    rows = [("cpu", f"load {' '.join(la)} on {ncpu} threads · waiting {pr.get('cpu', 0):.0f}%"),
            ("memory", f"{_gib(total - avail)} used of {_gib(total)}" + (f" · swap {_gib(swap_used)}" if swap_used > 0 else "")
             + f" · waiting {pr.get('memory', 0):.0f}%"),
            ("disk", f"waiting {pr.get('io', 0):.0f}%")]
    out += ui.twocol(p, rows, W, indent=3, maxleft=8, left_style=p.dim)
    out.append("")
    out.append(ui.header(p, "busiest right now", "rig", W))
    rows = [(n, f"{v:.0f}% cpu") for n, v in top] or [("nothing", "idle")]
    for n, v in samp["gpu"][:3]:
        rows.append((n, f"{v:.0f}% gpu"))
    out += ui.twocol(p, rows, W, indent=3, maxleft=22, left_style=lambda s: p.bold(s))
    hy = next((v for n, v in samp["cpu"] if n == "Hyprland"), 0)
    out += [""] + _para(p, _effects_line(p) + f" The compositor itself uses {hy:.0f}% of a thread. If the desktop "
                        "stutters: `bro send chill` trims the effects, `SUPER + CTRL + ALT + B` turns them all off.", W) + [""]
    return out, 0


def hogs_report(p, samp=None) -> tuple[list[str], int]:
    W = min(p.width, 88)
    samp = samp or sample(1.0)
    bats = batteries()
    draw = sum(b["power_now"] or 0 for b in bats if b["status"] == "Discharging")
    out = [""]
    head = []
    if draw:
        head.append(f"The whole laptop draws **{draw / 1e6:.1f} W** right now")
    if samp["watts"]:
        pk = samp["watts"].get("package-0")
        if pk is not None:
            head.append(f"the CPU package {pk:.1f} W" + (f" (graphics {samp['watts']['uncore']:.1f} W)" if "uncore" in samp["watts"] else ""))
    top = samp["cpu"][:6]
    if top:
        head.append(f"the hungriest program is **{top[0][0]}** ({top[0][1]:.0f}% of a CPU thread)")
    out += ["  " + l for l in p.wrap((", ".join(head) or "Nothing measurable") + ".", W - 4)] + [""]
    out.append(ui.header(p, "cpu", "rig", W))
    rows = [(n, _bar(p, v / 100, 20, [p.pal["good"], p.pal["warn"], p.pal["bad"]]) + f" {v:.0f}%") for n, v in top] or [("nothing", "idle")]
    out += ui.twocol(p, rows, W, indent=3, maxleft=22, left_style=lambda s: p.bold(s))
    if samp["gpu"]:
        out.append("")
        out.append(ui.header(p, "gpu", "rig", W))
        rows = [(n, _bar(p, v / 100, 20, [p.pal["good"], p.pal["warn"], p.pal["bad"]]) + f" {v:.0f}%") for n, v in samp["gpu"][:4]]
        out += ui.twocol(p, rows, W, indent=3, maxleft=22, left_style=lambda s: p.bold(s))
    g = state.gains()
    sc = (g.get("scenarios") or {}) if isinstance(g, dict) else {}
    if sc:
        out.append("")
        out.append(ui.header(p, "what the effects cost here (lift)", "power", W))
        rows = []
        for k, v in list(sc.items())[:6]:
            w = v.get("watts") if isinstance(v, dict) else None
            if isinstance(w, (int, float)):
                rows.append((k, f"{w:+.2f} W"))
        out += ui.twocol(p, rows, W, indent=3, maxleft=22)
    out += [""] + _para(p, _effects_line(p) + " Save: `bro send chill` · measure the effects: `bro lift quick`.", W) + [""]
    return out, 0


# ------------------------------------------------------------------------------------------- changes
class Event(NamedTuple):
    at: float
    kind: str
    name: str
    version: str = ""


def change_records(limit_hours: float = 72, *, read=None, setup=True) -> list[Event]:
    """Local history in time order. Presenters choose their wording and any allowed actions."""
    from datetime import datetime
    read = read or _read
    ev = []

    def ts(s):
        s = s.strip()
        try:
            if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
                s = s[:-2] + ":" + s[-2:]
            return datetime.fromisoformat(s).timestamp()
        except (ValueError, OSError, OverflowError):
            return None

    for key in ("deck", "send"):
        for line in (read(env.lingo_state() / f"{key}-history") or "").splitlines():
            date, _, name = line.partition("\t")
            if name and (at := ts(date)):
                ev.append(Event(at, key, name))
    for line in (read(env.state_dir() / "bail.log") or "").splitlines()[-40:]:
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (.*)", line)
        if m and re.search(r"\b(bail|unbail)", m.group(2)):
            t = ts(m.group(1).replace(" ", "T"))
            if t:
                ev.append(Event(t, "recovery", m.group(2)[:90]))
    inst = env.state_dir() / "install"
    if setup and inst.is_dir():
        for f in sorted(inst.glob("*.log"))[-12:]:
            m = re.match(r"(\d{8})-(\d{6})-(\w+)", f.name)
            if m:
                try:
                    t = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").timestamp()
                    ev.append(Event(t, "setup", m.group(3)))
                except (ValueError, OSError, OverflowError):
                    pass
    reg = env.state_dir() / "installed"
    if setup and reg.is_dir():
        for f in reg.iterdir():
            kv = dict(l.split("=", 1) for l in (read(f) or "").splitlines() if "=" in l)
            if kv.get("time") and (at := ts(kv["time"])):
                ev.append(Event(at, "component", f.name))
    pl = read(os.environ.get("LINGO_PACMAN_LOG", "/var/log/pacman.log")) or ""
    for line in pl.splitlines()[-4000:]:
        m = re.match(r"\[(\S+)\] \[ALPM\] (upgraded|installed|removed) (\S+) \((.*)\)", line)
        if m:
            t = ts(m.group(1))
            if t:
                ev.append(Event(t, m.group(2), m.group(3), m.group(4)))
    cutoff = time.time() - limit_hours * 3600
    return sorted([e for e in ev if e[0] >= cutoff], key=lambda e: e[0])


def _events(limit_hours: float = 72) -> list[tuple[float, str, str]]:
    """[(epoch, what, how-to-undo)] newest last. Preserve the CLI and JSON contract."""
    def describe(row):
        at, kind, name, version = row
        if kind == "deck":
            return at, f"rode the **{name}** deck", "bro undo"
        if kind == "send":
            return at, f"power level → **{name}**", ""
        if kind == "recovery":
            return at, "you bailed" if name.startswith("bail start") else "you unbailed", ""
        if kind == "setup":
            return at, f"bro {name} ran", ""
        if kind == "component":
            return at, f"**{name}** installed", f"bro uninstall --only {name}"
        return at, f"package {kind}: {name} {version}", "pkg"

    return [describe(row) for row in change_records(limit_hours)
            if row.kind != "recovery" or row.name.startswith(("bail start", "unbail done"))]


def _fit(p, text: str, w: int) -> str:
    """Markup text cut to w visible cells, keeping its styling (the ellipsis stays inside the span it cuts)."""
    out, n = [], 0
    for k, s in p.spans(text):
        sw = term.swidth(s)
        if n + sw <= w:
            out.append(p.style(k, s))
            n += sw
            continue
        if w - n >= 1:
            out.append(p.style(k, term.truncate(s, w - n)))
        break
    return "".join(out)


SHOWN = 14   # rows `bro what changed` shows before it says how many more there are


def desktop_package(name: str) -> bool:
    """Packages to show before the rest when an update is too big to list."""
    return bool(re.fullmatch(r"hyprland|aquamarine|hyprutils|noctalia-shell|noctalia|linux(?:-(?:lts|zen|hardened|rt|rt-lts))?|"
                             r"(?:lib32-)?(?:mesa|vulkan-\S+|nvidia(?:-\S+)?)", name))


def changes_report(p, hours: float = 72, everything: bool = False) -> tuple[list[str], int]:
    from datetime import datetime
    W = min(p.width, 100)
    ev = _events(hours)
    pk = [e for e in ev if e[2] == "pkg"]
    other = [e for e in ev if e[2] != "pkg"]
    out = [""]
    if not ev:
        return out + ["  " + p.markup(f"Nothing changed in the last {int(hours)} hours that HyprBro knows about."), ""], 0
    out.append("  " + p.markup(f"**What changed** in the last {int(hours)} h, newest last:"))
    out.append("")
    # packages: one row per pacman run (same minute); what moves the desktop (Hyprland, kernel, mesa…) first, bold
    runs = {}
    for t, what, _u in pk:
        key = datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
        runs.setdefault(key, []).append(what)
    rows = []
    for key, items in runs.items():
        parsed = [re.match(r"package (\w+): (\S+) (.*)", x) for x in items]
        parsed = [m for m in parsed if m]
        verbs = {m.group(1) for m in parsed}
        verb = verbs.pop() if len(verbs) == 1 else "updated"
        key_pkgs = [m for m in parsed if desktop_package(m.group(2))]
        names = [f"**{m.group(2)} {m.group(3)}**" for m in key_pkgs[:2]]
        names += [m.group(2) for m in parsed if m not in key_pkgs[:2]]
        n = len(parsed)
        txt = f"{verb} {n} package{'s' if n != 1 else ''}: " + ", ".join(names[:7]) + (" …" if len(names) > 7 else "")
        t = datetime.strptime(key, "%Y-%m-%d %H:%M").timestamp()
        rows.append((t, txt, "pkg"))
    for t, what, undo in other:
        rows.append((t, what, undo))
    rows.sort(key=lambda r: r[0])
    hidden = 0 if everything else max(0, len(rows) - SHOWN)
    if hidden:
        out.append("   " + p.dim(f"… {hidden} earlier — ") + p.accent("bro changes --all") + p.dim(" lists them too"))
    for t, what, undo in rows[hidden:]:
        when = datetime.fromtimestamp(t).strftime("%a %H:%M")
        out.append("   " + p.dim(p.pad(when, 10)) + _fit(p, what, W - 13))
    out += ["", "   " + p.dim("take something back: ") + p.accent("bro undo") + p.dim(" (the last change) · ") +
            p.accent("bro oops") + p.dim(" (every way back)"), ""]
    return out, 0


# ------------------------------------------------------------------------------------------- actions
def ask(p, question: str, default_no: bool = True) -> bool:
    """y/N on the terminal. No terminal -> no (unless BRO_YES=1)."""
    if os.environ.get("BRO_YES") == "1":
        return True
    try:
        with open("/dev/tty", "w") as out, open("/dev/tty") as answer:   # one "r+" file cannot be a terminal
            out.write(question + (" [y/N] " if default_no else " [Y/n] "))
            out.flush()
            a = answer.readline().strip().lower()
    except OSError:
        return False
    return a in ("y", "yes", "yeah", "yep", "sure", "do it") or (a == "" and not default_no)


def launcher_ids(name: str) -> set[str]:
    """What an app's windows and processes go by, from the name its launcher shows ("Visual Studio Code" is code)."""
    sys.path.insert(0, str(env.ROOT / "fit/lib"))
    import launchers
    ids = set()
    for desktop, paths in launchers.scan().items():
        try:
            keys = launchers.parse(Path(paths[0]).read_bytes())
        except OSError:
            continue
        if " ".join(keys.get("Name", "").lower().split()) != name:
            continue
        binary = os.path.basename((keys.get("Exec", "").split() or [""])[0].strip('"')).lower()
        # A program that starts other programs doesn't say which one this is.
        if re.fullmatch(r"bro|env|flatpak|gtk-launch|electron\d*|python[\d.]*|node|perl", binary):
            binary = ""
        ids |= {desktop.removesuffix(".desktop").lower(), keys.get("StartupWMClass", "").lower(), binary}
    return ids - PROTECTED - {""}


def find_app(name: str) -> list[tuple[int, str]]:
    """Processes matching an app name: Hyprland window class (read-only query) or the process name."""
    found = _running(name.lower())
    if not found and " " in name:
        for ident in sorted(launcher_ids(" ".join(name.lower().split()))):
            found += [row for row in _running(ident) if row not in found]
    return found


def _running(n: str) -> list[tuple[int, str]]:
    pids = {}
    sig = state.hypr_sig()
    if sig:
        import subprocess
        try:
            r = subprocess.run(["hyprctl", "--instance", sig, "clients", "-j"], capture_output=True, text=True, timeout=2)
            for c in json.loads(r.stdout or "[]"):
                if n in (c.get("class") or "").lower() or n in (c.get("initialClass") or "").lower():
                    if c.get("pid", 0) > 0:
                        pids[c["pid"]] = c.get("class") or "?"
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    me = os.getpid()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == me:
            continue
        comm = (_read(f"/proc/{d}/comm") or "").lower()
        if comm == n[:15] or (len(n) >= 4 and comm.startswith(n)):
            try:
                if os.stat(f"/proc/{d}").st_uid != os.getuid():
                    continue
            except OSError:
                continue
            pids.setdefault(int(d), comm)
    # only top-level matches: drop children of matched pids
    out = []
    for pid, label in sorted(pids.items()):
        st = _read(f"/proc/{pid}/stat") or ""
        try:
            ppid = int(st[st.rindex(")") + 2:].split()[1])
        except (ValueError, IndexError):
            ppid = 0
        if ppid not in pids:
            out.append((pid, label))
    return out


PROTECTED = {"hyprland", "systemd", "init", "sddm", "noctalia", "pipewire", "wireplumber", "dbus-daemon",
             "dbus-broker", "xdg-desktop-portal", "bash", "fish", "zsh", "sshd", "login"}


def cli_kill(argv) -> int:
    p = term.Paint()
    if not argv or argv[0] in ("-h", "--help"):
        from .what import _help
        from . import catalog
        return _help(catalog.load(), "kill", p)
    force = "--force" in argv
    yes = "--yes" in argv
    words = " ".join(a for a in argv if not a.startswith("-")).split()
    name = " ".join(words[1:] if len(words) > 1 and words[0].lower() in ("the", "my") else words)
    if name.lower() in PROTECTED:
        print(p.markup(f"  Not killing **{name}**: the desktop needs it. (If it's frozen: `SUPER + CTRL + ALT + B`, then `bro doctor`.)"))
        return 1
    found = find_app(name)
    if not found:
        print(p.markup(f"  No running app called **{name}** (checked window classes and process names)."))
        return 1
    desc = ", ".join(f"{label} (pid {pid})" for pid, label in found[:6])
    if not yes and not ask(p, p.markup(f"  Close **{name}**: {desc}? Unsaved work in it is lost.")):
        print("  left it running")
        return 1
    import signal
    for pid, _l in found:
        try:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        except OSError as e:
            print(f"  {pid}: {e}")
    time.sleep(0.6)
    alive = [pid for pid, _l in found if Path(f"/proc/{pid}").exists()]
    if alive and not force:
        print(p.markup(f"  Still running after a polite ask: {', '.join(map(str, alive))} — `bro kill {name} --force` ends it hard."))
        return 1
    print(p.good("  " + p.i("ok") + f" {name} closed"))
    return 0


def last_change() -> tuple[str, list[str], str] | None:
    """(what happened, canonical undo argv, explanation) for the newest undoable change, or None. A setting has
    no undo of its own yet: its argv is empty."""
    cands = []
    b = state.bail()
    from datetime import datetime

    def ts(s):
        try:
            s = s.strip()
            if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
                s = s[:-2] + ":" + s[-2:]
            return datetime.fromisoformat(s).timestamp()
        except (ValueError, AttributeError):
            return 0
    if b.get("bailed"):
        cands.append((ts(b.get("time") or "") or time.time(), "you bailed", ["unbail"], "every effect back"))
    dh = state.deck_history()
    cur = state.deck().get("name")
    if len(dh) >= 2 and dh[-1]["deck"] == cur:
        from . import values
        here = {name for name, _about in values.decks()} | set(values.deck_aliases())     # not one since deleted or renamed
        prev = next((h["deck"] for h in reversed(dh[:-1]) if h["deck"] != cur and h["deck"] in here), None)
        if prev:
            cands.append((ts(dh[-1]["time"]), f"you rode {cur}", ["deck", "ride", prev], f"back to {prev}"))
    s = state.send()
    if s.get("pin") or s.get("mode") == "pinned":
        cands.append((ts(s.get("since") or s.get("at") or ""), f"you pinned {s.get('level') or s.get('pin')}", ["send", "auto"],
                      "power level back to automatic"))
    if state.lift_restore_pending():
        cands.append((time.time(), "a benchmark was interrupted", ["lift", "restore"], "put back the settings it changed"))

    def written(f):
        return f.stat().st_mtime if f.is_file() else 0
    wall = env.state_dir() / "longboard" / "wallpaper-undo.json"
    if (state._json(wall, {}) or {}).get("last"):
        cands.append((written(wall), "you changed the wallpaper", ["wallpaper", "undo"], "back to what you had"))
    for gone in (env.state_dir() / "longboard" / "deleted").glob("*/about.json"):
        title = (state._json(gone, {}) or {}).get("title") or gone.parent.name
        cands.append((written(gone), f"you deleted {title}", ["deck", "restore", gone.parent.name], "it comes back as it was"))
    keys = env.state_dir() / "keyboard.json"
    if (state._json(keys, {}) or {}).get("before"):
        cands.append((written(keys), "you changed the keyboard layout", ["keyboard", "back"], "the one before"))
    if bar := state._json(env.state_dir() / "topshelf/bar-undo.json", []):
        cands.append((bar[-1]["at"], "you changed the bar", ["bar", "undo"], "the bar as it was before that"))
    # A setting rides the same Deck again, so no ride is recorded. A wallpaper writes both files.
    if written(env.config_dir() / "deck-overrides.json") > max([written(wall)] + [c[0] for c in cands]) + 2:
        return "you changed a setting", [], ""
    if not cands:
        return None
    cands.sort(key=lambda c: -c[0])
    _t, what, argv, why = cands[0]
    return what, argv, why


def cli_undo(argv) -> int:
    p = term.Paint()
    if argv and argv[0] in ("-h", "--help"):
        from .what import _help
        from . import catalog
        return _help(catalog.load(), "undo", p)
    # A named change has its own undo operation. Only bare undo (with
    # optional confirmation) may inspect the latest, unrelated change.
    if argv and argv != ["--yes"]:
        from .say import try_sentence
        result = try_sentence("undo", argv)
        if result is not None:
            return result
        print(p.markup("I don't recognize that change. Say `bro oops` to see what you can undo."))
        return 64
    lc = last_change()
    if not lc:
        print(p.markup("  Nothing I can safely undo right now. Every way back: `bro oops`."))
        return 1
    what, cmd, why = lc
    if not cmd:
        print(p.markup("  Your last change was a setting. `bro undo` takes back Deck rides and wallpapers; `bro oops` lists each setting you changed and how to drop it."))
        return 1
    canon = "bro " + " ".join(cmd)
    if "--yes" not in argv and not ask(p, p.markup(f"  Last change: {what}. Undo it with `{canon}` ({why})?")):
        print("  left it as it is")
        return 1
    import subprocess
    rc = subprocess.call([str(env.ROOT / "bin" / "bro")] + cmd)
    print(p.dim(f"  = {canon}"))
    return rc


def cli_report(name: str, argv) -> int:
    p = term.Paint()
    if argv and argv[0] in ("-h", "--help"):
        from .what import _help
        from . import catalog
        return _help(catalog.load(), name, p)
    if "--json" in argv:
        if name == "battery":
            print(json.dumps({"batteries": batteries(), "on_ac": on_ac()}, indent=1))
        elif name == "heat":
            print(json.dumps({"temps": temps(), "fans": fans(), "sample": sample()}, indent=1))
        elif name in ("load", "hogs"):
            print(json.dumps({"sample": sample(), "pressure": pressure(), "loadavg": _read("/proc/loadavg")}, indent=1))
        elif name == "changes":
            print(json.dumps([{"time": t, "what": w} for t, w, _u in _events()], indent=1))
        return 0
    fn = {"battery": battery_report, "heat": heat_report, "load": load_report, "hogs": hogs_report,
          "changes": changes_report}[name]
    if name == "changes":
        hours = 72
        args = list(argv)
        for i, a in enumerate(args):
            v = a.split("=", 1)[1] if a.startswith("--hours=") else (args[i + 1] if a == "--hours" and i + 1 < len(args) else None)
            if v is not None:
                try:
                    hours = float(v)
                except ValueError:
                    print(p.markup("  `--hours` wants a number, like `bro changes --hours 24`."), file=sys.stderr)
                    return 2
        lines, rc = fn(p, hours, "--all" in args)
    else:
        lines, rc = fn(p)
    term.out(lines)
    return rc

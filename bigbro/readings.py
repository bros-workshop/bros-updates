"""One bounded window of readings. No command lines or activity log in the history."""
from collections import deque
import os
from pathlib import Path
import time

from lingo import stats
from app_names import component, describe
import words as w

PAGE = os.sysconf("SC_PAGE_SIZE")


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def number(path):
    try:
        return int(read(path))
    except ValueError:
        return None


def label(text):
    # Process names come from the process itself. Never interpret them as markup.
    return " ".join("".join(c if c.isprintable() else " " for c in text).split()) or "?"


def processes(proc):
    result = {}
    for pid in os.listdir(proc):
        if not pid.isdecimal():
            continue
        try:
            # Read name, start time, CPU ticks, RSS together. A recycled PID is a new process.
            with open(f"{proc}/{pid}/stat", errors="replace") as f:
                raw = f.read()
            name, fields = raw[raw.index("(") + 1:].rsplit(")", 1)
            fields = fields.split()
            result[int(pid), int(fields[19])] = (label(name), int(fields[11]) + int(fields[12]),
                                                max(0, int(fields[21])) * PAGE)
        except (OSError, ValueError, IndexError):
            continue
    return result


def cpu_ticks(proc):
    try:
        with (proc / "stat").open() as f:
            ticks = [int(v) for v in f.readline().split()[1:9]]
        return sum(ticks), ticks[3] + ticks[4]
    except (OSError, IndexError, ValueError):
        return None


def interfaces(proc):
    totals = {}
    for line in read(proc / "net/dev").splitlines()[2:]:
        name, _, data = line.partition(":")
        if name.strip() == "lo":
            continue
        try:
            fields = data.split()
            totals[name.strip()] = (int(fields[0]), int(fields[8]))
        except (ValueError, IndexError):
            continue
    return totals


def graphics(sys):
    # Prefer a measured utilization counter. A clock rate is never a utilization sample.
    fallback = {}
    for card in sorted((sys / "class/drm").glob("card[0-9]*")):
        if not card.name[4:].isdigit():
            continue
        device = card / "device"
        vendor = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA"}.get(read(device / "vendor"), "")
        name = (vendor + " " + card.name).strip()
        status = read(device / "power/runtime_status")
        if status != "active":
            if not fallback:
                fallback = dict(name=name, asleep=status == "suspended")
            continue
        busy = number(device / "gpu_busy_percent")
        if busy is not None and 0 <= busy <= 100:
            return dict(name=name, busy=busy)
        mhz = number(card / "gt_cur_freq_mhz") if vendor == "Intel" else None
        if not fallback.get("mhz"):
            fallback = dict(name=name, mhz=mhz)
    return fallback


def cpu_temperature(sys):
    # Probe only CPU sensors. In particular, leave sleeping discrete GPUs asleep.
    readings = []
    for chip in (sys / "class/hwmon").glob("hwmon*"):
        if read(chip / "name") in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
            readings.extend(number(f) for f in chip.glob("temp*_input"))
    if not readings:
        for zone in (sys / "class/thermal").glob("thermal_zone*"):
            if read(zone / "type") in ("x86_pkg_temp", "cpu-thermal", "cpu_thermal"):
                readings.append(number(zone / "temp"))
    return max((v / 1000 for v in readings if v and 0 < v < 200000), default=None)


def storage():
    try:
        fs = os.statvfs(Path.home())
        if not fs.f_blocks or not fs.f_frsize:
            return {}
        return dict(total=fs.f_blocks * fs.f_frsize, free=max(fs.f_bavail, 0) * fs.f_frsize,
                    used=(fs.f_blocks - fs.f_bfree) * fs.f_frsize)
    except OSError:
        return {}


class Readings:
    def __init__(self, proc=Path("/proc"), sys=Path("/sys")):
        self.proc, self.sys = proc, sys
        self.frames = deque(maxlen=62)
        self.previous = None
        self.names = {}
        self.sequence = 0

    def clear(self):
        self.frames.clear()
        self.previous = None
        self.names.clear()

    def sample(self):
        at = clock()
        ticks, net, procs = cpu_ticks(self.proc), interfaces(self.proc), processes(self.proc)
        memory = stats.meminfo()
        gpu = graphics(self.sys)
        frame = dict(id=self.sequence, stamp=time.strftime("%H:%M:%S"), at=round(at, 3), cpu=None,
                     gpu=gpu, ram=None, disk=storage(), temp=cpu_temperature(self.sys), traffic=None,
                     connected=bool(net), tasks=[])
        if memory.get("MemTotal") and "MemAvailable" in memory:
            frame["ram"] = dict(total=memory["MemTotal"], used=memory["MemTotal"] - memory["MemAvailable"])
        prev = self.previous
        self.previous = at, ticks, net, procs
        self.sequence += 1
        elapsed = at - prev[0] if prev else 0
        measured = 0.05 <= elapsed <= 2.5
        if measured and ticks and prev[1]:
            total, idle = (a - b for a, b in zip(ticks, prev[1]))
            if 0 <= idle <= total and total > 0:
                frame["cpu"] = round(100 * (total - idle) / total, 1)
        if measured and net and net.keys() == prev[2].keys():
            diff = [[a - b for a, b in zip(now, prev[2][name])] for name, now in net.items()]
            if all(v >= 0 for pair in diff for v in pair):
                frame["traffic"] = [round(sum(values) / elapsed) for values in zip(*diff)]
        names, groups = {}, {}
        for key, (raw, ticks, rss) in procs.items():
            identity = (*key, raw)
            program = self.names.get(identity) or describe(self.proc / str(key[0]), raw)
            names[identity] = program
            if program.group not in groups:
                groups[program.group] = dict(pid=key[0], birth=key[1], name=program.name, what=program.what,
                                             group=program.group, plural=program.plural, cpu=None, rss=0, members=[])
            app = groups[program.group]
            app["members"].append((raw, key[0]))
            if program.helper:
                app.setdefault("helpers", {})[key[0]] = program.helper
            app["rss"] += rss
            before = prev[3].get(key) if measured else None
            if before and before[0] == raw and ticks >= before[1]:
                app["cpu"] = (app["cpu"] or 0) + ticks - before[1]
        self.names = names
        for app in groups.values():
            if app["cpu"] is not None:
                app["cpu"] = round(100 * app["cpu"] / stats.HZ / elapsed, 1)
            frame["tasks"].append(app)
        frame["tasks"].sort(key=lambda p: (p["cpu"] or 0, p["rss"]), reverse=True)
        frame["resident"] = max(frame["tasks"], key=lambda p: p["rss"], default=None)
        frame["instrument"] = groups.get(component("bigbro").group)
        self.frames.append(frame)
        while self.frames and self.frames[0]["at"] < at - 60:
            self.frames.popleft()
        return frame

    def find(self, seq):
        return next((f for f in self.frames if f["id"] == seq), None)

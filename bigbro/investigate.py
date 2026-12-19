"""Interpret a bounded sample alongside the same local counters as bro load and bro heat."""
from lingo import stats
import words as w


def mean(frames, value):
    values = [v for f in frames if (v := value(f)) is not None]
    return round(sum(values) / len(values), 1) if values else None


def recent(frames):
    last = frames[-1]
    window = [last]
    for frame in reversed(list(frames)[:-1]):
        if last["at"] - frame["at"] >= 10 or window[-1]["at"] - frame["at"] > 2.5:
            break
        window.append(frame)
    return window


def busy(window):
    """Most processor time attributed over this window, still busy in the latest sample."""
    rows = []
    for app in window[0]["tasks"]:
        if (app["cpu"] or 0) < 20 or app["name"] in (w.HELPERS, w.SYSTEM_TASKS, w.PYTHON_TASKS, w.UI["name"]):
            continue
        samples = []
        for frame in window:
            match = next((p for p in frame["tasks"] if p["name"] == app["name"] and p["pid"] == app["pid"] and
                          p.get("birth") == app.get("birth")), None)
            if not match or (match["cpu"] or 0) < 20:
                break
            samples.append(match["cpu"])
        if len(samples) >= 2:
            rows.append((sum(samples), len(samples), app))
    if not rows:
        return None, ""
    total, count, app = max(rows, key=lambda row: row[0])
    load = total / count
    unit = w.CPU_SHARE.format(load=load) if load <= 100 else w.CPU_CORES.format(count=load / 100)
    line = w.ACTIVE_GROUP if app.get("plural") or app["name"] in w.PLURAL_TASKS else w.ACTIVE_APP
    return app, line.format(name=app["name"], unit=unit, stamp=window[count-1]["stamp"])


def result(frames, key, size, previous=None):
    window = recent(frames)
    frame = window[0]
    ram = frame["ram"]
    pressure = stats.pressure() if key == "slow" else {}
    fans = [v for _, v in stats.fans() if 0 <= v < 100000] if key == "loud" else []
    fastest = max(fans, default=None)
    cpu = mean(window, lambda f: f["cpu"])
    gpu = mean(window, lambda f: f["gpu"].get("busy") if f["gpu"].get("name") == frame["gpu"].get("name") else None)
    # Different apps can share a display name. Attribute CPU to the same
    # group the person will see when they select the row.
    totals = {}
    for f in window:
        for app in f["tasks"]:
            if app["cpu"] and app["name"] != w.UI["name"]:
                key_id = app.get("group", app["name"])
                totals[key_id] = totals.get(key_id, 0) + app["cpu"]
    busiest = max(totals, key=totals.get, default=None)
    apps = [(f, p) for f in window for p in f["tasks"] if p.get("group", p["name"]) == busiest and p["cpu"]]
    selected = max(apps, key=lambda pair: pair[1]["cpu"], default=None)
    if selected and selected[1]["cpu"] < 20:
        selected = None
    lines = []
    action = w.REPEAT_LOAD
    if key == "loud":
        title = w.FAN.format(value=fastest) if fastest is not None else w.NO_FAN
        if frame["temp"] is not None:
            lines.append(w.TEMPERATURE.format(value=round(frame["temp"])))
        sustained, line = busy(window)
        if sustained:
            selected = frame, sustained
            action = w.PAUSE_APP.format(**sustained)
        else:
            action = w.PAUSE_HEAT
    elif pressure.get("memory", 0) > 5 or ram and ram["used"] > .9 * ram["total"]:
        title = w.MEMORY_TIGHT
        if ram:
            lines.append(w.MEM_AVAILABLE.format(value=size(ram["total"] - ram["used"])))
        selected = (frame, frame["resident"]) if frame.get("resident") else None
        action = w.PAUSE_MEMORY
    elif pressure.get("io", 0) > 10:
        title = w.WAIT_IO
        lines.append(w.STALL.format(value=pressure["io"]))
        selected = None
        action = w.PAUSE_IO
    elif pressure.get("cpu", 0) > 20 or cpu is not None and cpu >= 85:
        title = w.WAIT_CPU if pressure.get("cpu", 0) > 20 else w.CPU_HIGH
        if pressure.get("cpu", 0) > 20:
            lines.append(w.STALL.format(value=pressure["cpu"]))
        action = w.PAUSE_LOAD
    elif gpu is not None and gpu >= 90:
        title = w.GPU_HIGH.format(value=gpu)
        selected = None
        action = w.PAUSE_GPU
    else:
        title = w.NO_STALL if len(pressure) == 3 else w.CHECK_CPU
    if cpu is not None:
        count = sum(f["cpu"] is not None for f in window)
        lines.append((w.CPU_WINDOW if count > 1 else w.CPU_ONCE).format(value=cpu, count=count))
    else:
        lines.append(w.WAIT)
    if selected:
        _, app = selected
        if key == "loud" and sustained:
            lines.append(line)
        elif title == w.MEMORY_TIGHT:
            lines.append(w.MOST_MEMORY.format(app=app["name"], size=size(app["rss"])))
        else:
            lines.append(w.PEAK.format(**app))
    if previous:
        if fastest is not None and previous["fan"] is not None:
            lines.append(w.LAST_FAN.format(value=previous["fan"]))
        elif cpu is not None and previous["cpu"] is not None:
            lines.append(w.LAST_CPU.format(value=previous["cpu"]))
    lines.append(action)
    return dict(title=title, body=" ".join(lines), eyebrow=w.SNAPSHOT.format(**frame)), selected, dict(cpu=cpu, fan=fastest)

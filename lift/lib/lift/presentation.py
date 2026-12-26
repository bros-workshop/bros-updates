"""Lift's console protocol and plain-language measurements."""
from datetime import datetime
import math
import queue
import subprocess
import threading

from .meter import Abort
from .target import stop_proc

SCENARIO_NAMES = {
    "null": "Noise floor", "idle": "Idle desktop", "border": "Rotating border",
    "look": "Frosted glass and window styling", "plasma": "Mouse effects",
    "window-fx": "Window animations", "fluid.hellfire.pilot": "Fire mouse effect at low flame",
    "border-30fps": "Rotating border at 30 frames per second",
    "glow": "Window glow", "shadow": "Window shadow", "blur": "Frosted glass blur",
    "drip": "Drip window transitions", "workspace-fx": "Workspace animations",
    "kickflip": "Kickflip workspace cube", "cursor": "Animated cursor", "idle-candy": "Desktop effects at rest",
}
SUGGESTED = {
    "tier": "The full effects, for a strong graphics card", "window.border_fps": "The rainbow border at {} frames a second",
    "window.motion_blur_samples": "Smoother motion blur", "window.glow_range": "A smaller glow around windows",
    "window.shadow_range": "A smaller shadow under windows", "window.blur_passes": "A lighter blur in the glass",
    "window.blur_size": "A lighter blur in the glass", "cursor.animation": "A calmer mouse animation",
    "drip.open": "Windows open without an effect", "kickflip.backdrop": "A plain background behind the cube",
}
GPU_NOTE = "On your fancy NVIDIA GPU, Lift can’t tell which apps are using graphics."


class Console:
    """A retained surface. The caller publishes only when no sample is open."""

    def __init__(self, target, helper):
        self.proc = target.spawn([helper, "overlay", "--idle-ms", "0", "--monitor", target.monitor],
                                 stdout=subprocess.PIPE, text=True)
        self.messages = queue.Queue()
        self.keys = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        if self._message(5) != "ready":
            raise Abort("Lift could not open the measurement screen")
        target.children.remove(self.proc)

    def _read(self):
        for line in self.proc.stdout:
            message = line.strip()
            channel = self.keys if message in ("enter", "escape") else self.messages
            channel.put(message)
        self.messages.put("closed")
        self.keys.put("closed")

    def _message(self, timeout):
        try:
            return self.messages.get(timeout=timeout)
        except queue.Empty:
            return "timeout"

    def show(self, mode, suite, progress, eta, title, detail, sensors, power, idle, hours, rows):
        fields = [mode, suite, progress, eta, title, detail, sensors, power, idle, hours]
        fields.extend(value for row in rows for value in row)
        frame = "\t".join(" ".join(str(value).split()).encode()[:220].decode(errors="ignore") for value in fields)
        try:
            print(frame, file=self.proc.stdin, flush=True)
        except BrokenPipeError as exc:
            raise Abort("The measurement screen closed") from exc
        if self._message(3) != "painted":
            raise Abort("The measurement screen stopped responding")

    def choose(self):
        return self.keys.get() == "enter"

    def close(self):
        stop_proc(self.proc)


def graphics_visibility(found):
    drm = found.get("fdinfo", {})
    intel = bool({"i915", "xe"} & set(drm.get("drivers", ())))
    nvidia = bool(found.get("nvidia", {}).get("gpus"))
    if intel:
        summary = "Intel reports per-app graphics activity."
    elif drm.get("available"):
        summary = "Per-app activity is visible on supported graphics drivers."
    else:
        summary = "No readable per-app graphics counters."
    return summary, nvidia


def scenario_name(sid, title):
    plain = title.split(" (", 1)[0]
    return SCENARIO_NAMES.get(sid, plain[:1].upper() + plain[1:])


def scenario_display(scenario):
    work = {"null": "Checking how much the quiet baseline varies.",
            "absolute": "Measuring the desktop at rest.",
            "event": "Comparing timed events with and without the effect.",
            "continuous": "Comparing samples with and without the effect."}
    return scenario_name(scenario.id, scenario.title), work[scenario.kind]


def current_board_power(readings):
    for reading in reversed(readings):
        metrics = reading.get("metrics", reading.get("m", {}))
        if metrics.get("dgpu_awake", 0) > 0 and metrics.get("nvidia_w") is not None:
            return f"{metrics['nvidia_w']:.1f} W"
    return ""


def ordinary_number(metrics, key):
    source = metrics.get(key) or {}
    number = source.get("mean")
    return number if isinstance(number, (int, float)) and math.isfinite(number) else None


def battery_cost(item, idle, energy_wh=None):
    # Headline package power excludes the panel and other system loads. Only the battery probe can
    # support an estimate of total runtime, and the baseline and delta must come from that same probe.
    m = item["metrics"]
    baseline = ordinary_number(idle, "battery_w")
    delta = ordinary_number(m, "battery_w")
    if baseline is None or delta is None or baseline <= 0 or baseline + delta <= 0:
        return ""
    power = m["battery_w"]
    if power.get("verdict") not in ("measured", "saving") or power.get("noisy"):
        return ""
    if any("battery-coarse" in window.get("flags", ()) for window in item.get("windows", ())):
        return ""
    percent = round(100 * abs(delta) / (baseline + delta))
    if percent == 0:
        return "Under 1% change in battery time"
    direction = "less" if delta > 0 else "more"
    when = (f" at one cycle every {item['period_s']:g} s"
            if item["kind"] == "event" and item.get("period_s") else " while active")
    hours = f" · about {energy_wh / (baseline + delta):.1f} h" if energy_wh else ""
    return f"About {percent}% {direction} battery time{when}{hours}"


def idle_for_display(metrics, results):
    metrics = metrics or {}
    null = results.get("null", {})
    if (not null.get("windows") or null.get("flags")
            or any("battery-coarse" in window.get("flags", ()) for window in null["windows"])):
        return {name: value for name, value in metrics.items() if name != "battery_w"}
    return metrics


def reading(item, idle=None, energy_wh=None):
    """Return a number and a short interpretation using the matching idle power source."""
    idle = idle or {}
    if reason := item.get("skipped"):
        if reason.startswith("pacer has idle-paused"):
            reason = "The border was already paused. Move the mouse before starting Lift."
        return "Unavailable", reason
    metrics = item["metrics"]
    power = metrics.get("watts")
    if item["kind"] == "null":
        if power:
            return f"±{power['floor']:.2g} W", "Normal variation at rest"
        return "Calibrated", "Graphics baseline at rest"
    measure, unit = (power, "W") if power else (metrics.get("compositor_gpu_ms"), "ms/s")
    if not measure:
        return "No reading", "No readable power or graphics counter"
    verdict = measure.get("verdict")
    if verdict == "below-noise":
        limit = measure.get("bound")
        return (f"<{limit:.2g} {unit}" if limit is not None else "Below noise"), "Effect cost is too small to separate from noise"
    if verdict == "unstable":
        return "Varied", "Readings varied too much to grade"
    delta = measure["mean"]
    places = 3 if 0 < abs(delta) < .01 else 2
    fmt = f"+.{places}f" if item["kind"] != "absolute" else f".{places}f"
    number = f"{delta:{fmt}} {unit}"
    spread = measure.get("ci95")
    if spread is not None:
        number = f"{delta:{fmt}} ± {spread:.{places}f} {unit}"
    if item["kind"] == "absolute":
        return number, "Quiet baseline"
    quiet_watts = ordinary_number(idle, "watts")
    if not power:
        grade = "Extra graphics time"
    elif delta < 0:
        grade = "Saves power"
    elif quiet_watts and quiet_watts > 0:
        ratio = delta / quiet_watts
        grade = "Light" if ratio < .05 else "Moderate" if ratio < .15 else "Heavy"
    else:
        grade = "Extra power while active"
    cost = battery_cost(item, idle, energy_wh)
    return number, f"{grade} · {cost}" if cost else grade


def rows_for(ids, registry, results, level, current, idle, energy_wh=None):
    idle = idle_for_display(idle, results)
    rows = []
    for sid in ids:
        key = sid if sid == "null" or level == "full-send" else f"{sid}@{level}"
        if (item := results.get(key)) is not None:
            tag = "SKIP" if item.get("skipped") else "WARN" if item.get("flags") else "OK"
            name = scenario_name(sid, item["title"])
            rows.append((tag, name, *reading(item, idle, energy_wh)))
        else:
            name = scenario_name(sid, registry[sid]().title)
            rows.append(("NOW" if sid == current else "NEXT", name, "", ""))
    return rows


def approximate_reason(run):
    reasons = run.get("provisional_why") or []
    if any("busy" in reason.casefold() for reason in reasons):
        return "Approximate results. Other apps were busy during the run."
    if run.get("provisional"):
        return "Approximate results. This run is incomplete or used limited measurements."
    return "Measurements saved. Read them again in Toggles under Lift."


def suggested(changes):
    """What "Use Lift's suggestions" changes, a line each."""
    lines = dict.fromkeys(SUGGESTED.get(row["key"], row["key"]).format(row["value"]) for row in changes)
    return "\n".join(["Lift suggests for this PC:", *("·  " + line for line in lines)]) + "\n\n" if lines else ""


def desktop_report(run):
    lines = []
    if run.get("generated"):
        label = {"quick": "Standard Lift", "full": "Deep Lift"}.get(run.get("mode"), "Lift measurements")
        stamp = datetime.fromisoformat(run["generated"]).strftime("%b %d, %H:%M")
        lines.extend((f"{label} · {stamp}", approximate_reason(run), ""))
    scenarios = run.get("scenarios", {})
    idle = idle_for_display(scenarios.get("idle", {}).get("metrics", {}), scenarios)
    for item in scenarios.values():
        value, note = reading(item, idle, run.get("battery_remaining_wh"))
        lines.append(f"{scenario_name(item['id'], item['title'])} · {value}\n{note}")
    return "\n".join(lines) or "No measurements yet."

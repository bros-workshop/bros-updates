"""Human output: the gains table (terminal, Markdown), compare, and the budget check."""
import json
import math

from . import env as E
from . import stats as S

ORDER = ["idle", "idle-candy", "border", "border-30fps", "glow", "shadow", "blur", "look", "plasma", "cursor",
         "window-fx", "drip", "workspace-fx", "kickflip"]


def _ordered(scns: dict):
    return sorted(scns.items(), key=lambda kv: (ORDER.index(kv[0]) if kv[0] in ORDER else 99, kv[0]))


def _num(v, d=2):
    return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{d}f}"


def cost_text(res: dict, metric="watts", unit="W") -> str:
    if "skipped" in res:
        return "skipped"
    if res.get("kind") == "null":
        f = (res.get("metrics") or {}).get(metric, {}).get("floor")
        return f"floor ±{_num(f)} {unit}" if f is not None else "—"
    m = (res.get("metrics") or {}).get(metric)
    if not m:
        return "—"
    if res.get("kind") == "absolute":
        ci = f" ± {_num(m.get('ci95'))}" if m.get("ci95") is not None else ""
        return f"{_num(m.get('mean'))} {unit}{ci} total"
    t = S.fmt_w(m, unit)
    return ("≈ " + t + " ⚠") if m.get("noisy") and m.get("verdict") in ("measured", "saving") else t


def event_text(res: dict) -> str:
    j = res.get("joules_per_event")
    if not j or j.get("mean") is None:
        return ""
    if j.get("verdict") == "measured":
        return f"{j['mean']:.1f} J/event ± {_num(j.get('ci95'), 1)}"
    if j.get("verdict") == "below-noise":
        return "J/event below noise"
    return f"≈ {j['mean']:.1f} J/event ({j.get('verdict')})"


def gpu_text(res: dict) -> str:
    m = (res.get("metrics") or {}).get("compositor_gpu_ms")
    if not m or m.get("mean") is None:
        return "—"
    if res.get("kind") in ("absolute", "null"):
        return f"{_num(m.get('mean'), 1)} ms/s"
    if m.get("verdict") == "below-noise":
        return f"< {_num(m.get('bound'), 1)} ms/s"
    return f"{m['mean']:+.1f} ms/s"


def fps_text(res: dict) -> str:
    m = (res.get("metrics") or {}).get("fps")
    if not m:
        return "—"
    if res.get("kind") in ("absolute", "null"):
        return _num(m.get("mean"), 0)
    return f"{_num(m.get('a'), 0)}→{_num(m.get('b'), 0)}"


def frame_text(res: dict) -> str:
    m = (res.get("metrics") or {}).get("ms_per_frame")
    if not m:
        return ""
    v = m.get("b") if res.get("kind") not in ("absolute", "null") else m.get("mean")
    return f"{_num(v, 2)} ms/frame" if v is not None else ""


def header(g: dict) -> list[str]:
    rig = g.get("rig") or {}
    runs = g.get("runs") or {}
    kinds = sorted({r.get("target") for r in runs.values()})
    modes = sorted({r.get("mode") for r in runs.values()})
    lines = [f"bro lift — gains for {rig.get('fingerprint', '?')} (tier {rig.get('tier') or '?'})",
             f"  {rig.get('cpu') or '?'} · GPUs {', '.join(rig.get('gpus') or []) or '?'}",
             f"  runs: {', '.join(sorted(runs)) or '—'} · target {', '.join(filter(None, kinds)) or '?'} · {', '.join(filter(None, modes))}"]
    srcs = sorted({(r.get("sources") or {}).get("headline", "?") for r in runs.values()})
    lines.append(f"  watts from: {', '.join(srcs)}")
    for rid, r in sorted(runs.items()):
        c = r.get("conditions") or {}
        bits = [f"AC {'yes' if c.get('ac') else 'no'}"]
        if c.get("brightness_pct") is not None:
            bits.append(f"brightness {c['brightness_pct']:.0f}%")
        if c.get("loadavg"):
            bits.append(f"load {c['loadavg'][0]:.2f}")
        if c.get("send_level"):
            bits.append(f"send {c['send_level']}")
        fl = (r.get("noise_floor") or {}).get("watts")
        if fl is not None:
            bits.append(f"noise floor ±{fl:.2f} W")
        lines.append(f"  {rid}: {' · '.join(bits)}")
    if g.get("provisional"):
        whys = sorted({w for r in runs.values() for w in (r.get("provisional_why") or [])})
        lines.append(f"  PROVISIONAL — {'; '.join(whys) or 'not a clean reference run'}")
    return lines


def table(g: dict) -> str:
    if not g or not g.get("scenarios"):
        return "bro lift: no gains yet — run `bro lift quick` (2-3 min, hands off) or `bro lift` (the full set)."
    rows = [("effect", "cost", "GPU (compositor)", "fps A→B", "per frame / event")]
    skipped = []
    for sid, r in _ordered(g["scenarios"]):
        if r.get("kind") == "null":
            continue
        extra = event_text(r) if r.get("kind") == "event" else frame_text(r)
        if "skipped" in r:
            skipped.append(f"{sid} ({r['skipped']})")
            continue
        rows.append((sid, cost_text(r), gpu_text(r), fps_text(r), extra))
    w = [max(len(row[i]) for row in rows) for i in range(5)]
    out = header(g) + [""]
    for i, row in enumerate(rows):
        out.append("  ".join(c.ljust(w[j]) for j, c in enumerate(row)).rstrip())
        if i == 0:
            out.append("  ".join("-" * w[j] for j in range(5)))
    out.append("")
    if skipped:
        out.append("skipped: " + "; ".join(skipped))
    out.append("cost = extra watts (CPU package + discrete GPU) while the effect runs, 95% interval; "
               "'< X W (noise)' = not measurable here, at most X; ⚠ = machine was busy.")
    return "\n".join(out)


def markdown(g: dict) -> str:
    if not g or not g.get("scenarios"):
        return "_No gains yet._\n"
    out = ["## " + header(g)[0], ""] + [f"- {ln.strip()}" for ln in header(g)[1:]] + [""]
    out.append("| effect | cost | GPU (compositor) | fps A→B | per frame / event | method |")
    out.append("|---|---|---|---|---|---|")
    for sid, r in _ordered(g["scenarios"]):
        if r.get("kind") == "null":
            continue
        if "skipped" in r:
            out.append(f"| {sid} | skipped | {r['skipped']} | | | |")
            continue
        extra = event_text(r) if r.get("kind") == "event" else frame_text(r)
        out.append(f"| {sid} | {cost_text(r)} | {gpu_text(r)} | {fps_text(r)} | {extra} | {r.get('method', '')} |")
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------------------- compare
def compare(la: str, a: dict, lb: str, b: dict) -> str:
    if not a or not b:
        return f"bro lift compare: missing gains ({la if not a else lb})"
    ids = [sid for sid, _ in _ordered({**a.get("scenarios", {}), **b.get("scenarios", {})})]
    rows = [("effect", la[:28], lb[:28], "B − A", "verdict")]
    for sid in ids:
        ra, rb = a["scenarios"].get(sid, {}), b["scenarios"].get(sid, {})
        if ra.get("kind") == "null" or rb.get("kind") == "null":
            continue
        ma, mb = (ra.get("metrics") or {}).get("watts") or {}, (rb.get("metrics") or {}).get("watts") or {}
        d, h = S.combine(ma.get("mean"), ma.get("ci95"), mb.get("mean"), mb.get("ci95"))
        if d is None:
            v = "—"
            dt = "—"
        else:
            dt = f"{d:+.2f}" + (f" ± {h:.2f}" if h is not None else "")
            if h is None:
                v = "no interval"
            elif d - h > 0:
                v = "B costs more"
            elif d + h < 0:
                v = "B costs less"
            else:
                v = "same within noise"
        rows.append((sid, cost_text(ra) if ra else "—", cost_text(rb) if rb else "—", dt, v))
    w = [max(len(row[i]) for row in rows) for i in range(5)]
    out = [f"bro lift compare: A = {la}, B = {lb}", ""]
    for i, row in enumerate(rows):
        out.append("  ".join(c.ljust(w[j]) for j, c in enumerate(row)).rstrip())
        if i == 0:
            out.append("  ".join("-" * w[j] for j in range(5)))
    ra, rb = (a.get("rig") or {}).get("fingerprint"), (b.get("rig") or {}).get("fingerprint")
    if ra != rb:
        out += ["", f"note: different rigs ({ra} vs {rb}): the difference includes the hardware."]
    return "\n".join(out)


# ------------------------------------------------------------------------------------------- budget
def load_budget():
    return E.read_json(E.lift_dir() / "budget.json", {}) or {}


def budget_check(g: dict, tier: str, budget: dict = None) -> tuple[int, list]:
    """(status 0/1, [(sid, cost, limit, unit, state)]). Over budget = the lower end of the 95% interval
    is above the limit, so noise alone never fails it."""
    budget = budget or load_budget()
    base_lim = (budget.get("tiers") or {}).get(tier or "solid") or {}
    lim = dict(base_lim)
    for k, v in base_lim.items():  # chill results: the tier's limit scaled down
        lim[f"{k}@chill"] = round(v * float(budget.get("chill_factor", 0.5)), 3)
    rows, status = [], 0
    for sid, r in _ordered((g or {}).get("scenarios") or {}):
        if sid not in lim or "skipped" in r:
            continue
        if r.get("kind") == "event":
            j = r.get("joules_per_event") or {}
            mean, ci, verdict, unit = j.get("mean"), j.get("ci95"), j.get("verdict"), "J"
        else:
            m = (r.get("metrics") or {}).get("watts") or {}
            mean, ci, verdict, unit = m.get("mean"), m.get("ci95"), m.get("verdict"), "W"
        if mean is None:
            continue
        lo = mean - (ci or 0.0)
        if verdict == "measured" and lo > lim[sid]:
            state = "over"
            status = 1
        elif verdict == "measured" and mean > lim[sid]:
            state = "near"
        else:
            state = "ok"
        rows.append((sid, mean, lim[sid], unit, state, verdict))
    return status, rows


def as_json(g) -> str:
    return json.dumps(g, indent=1)

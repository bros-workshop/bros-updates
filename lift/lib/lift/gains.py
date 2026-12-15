"""gains.json: the results file (schema in lift/README.md), rig fingerprints, shipped references.

$HYPRBRO_STATE/gains.json      the merged latest view: each scenario's newest result + the run it came from
$HYPRBRO_STATE/lift/runs/*.json  every run in full (raw windows included)
lift/gains/<fingerprint>.json  reference numbers shipped in the repo (`bro lift ship`), one file per rig
"""
import hashlib
import json
import re
import time
from pathlib import Path

from . import SCHEMA, VERSION
from . import env as E


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def read_rig() -> dict:
    return E.read_json(E.rig_file(), {}) or {}


def hardware(rig: dict = None, sys_root="/sys", proc_root="/proc") -> dict:
    """The identity a cost belongs to: machine, CPU, GPUs (not monitors: those go in `display`)."""
    rig = rig if rig is not None else read_rig()
    sysp, procp = Path(sys_root), Path(proc_root)
    if rig.get("cpu") and rig.get("gpus") is not None:
        mach = rig.get("machine") or {}
        hw = {"vendor": mach.get("vendor"), "product": mach.get("product"), "cpu": (rig.get("cpu") or {}).get("model"),
              "threads": (rig.get("cpu") or {}).get("threads"),
              "gpus": sorted(f"{g.get('vendor_id')}:{g.get('device_id')}:{g.get('driver')}" for g in rig.get("gpus", [])
                             if g.get("kind") not in ("displaylink", "virtual"))}
    else:
        def rd(p):
            try:
                return Path(p).read_text().strip()
            except OSError:
                return None
        cpu = None
        for line in (rd(procp / "cpuinfo") or "").splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
        gpus = []
        for c in sorted(sysp.glob("class/drm/card[0-9]*")):
            if "-" in c.name:
                continue
            v, d = rd(c / "device/vendor"), rd(c / "device/device")
            drv = (c / "device/driver").resolve().name if (c / "device/driver").exists() else None
            if v and d and drv != "evdi":
                gpus.append(f"{v}:{d}:{drv}")
        import os
        hw = {"vendor": rd(sysp / "class/dmi/id/sys_vendor"), "product": rd(sysp / "class/dmi/id/product_name"),
              "cpu": cpu, "threads": os.cpu_count(), "gpus": sorted(gpus)}
    return hw


def fingerprint(hw: dict) -> str:
    canon = json.dumps({k: hw.get(k) for k in ("vendor", "product", "cpu", "gpus")}, sort_keys=True)
    h = hashlib.sha256(canon.encode()).hexdigest()[:8]
    name = "-".join(x for x in (_slug(hw.get("vendor") or ""), _slug(hw.get("product") or "")) if x) or "rig"
    return f"{name[:40]}-{h}"


def display(rig: dict = None, target=None) -> list:
    out = []
    mons = target.monitors() if target is not None else []
    if mons:
        for m in mons:
            out.append({"name": m.get("name"), "mode": f"{m.get('width')}x{m.get('height')}",
                        "refresh": round(float(m.get("refreshRate") or 0), 2), "scale": m.get("scale")})
    else:
        for m in (rig or {}).get("monitors", []):
            out.append({"name": m.get("connector"), "mode": m.get("preferred_mode"), "refresh": m.get("refresh_hz"),
                        "scale": m.get("scale"), "displaylink": m.get("displaylink")})
    return out


def new_run(mode, target_kind, rig, hw, conditions, sources, cfg, provisional, why, display_info) -> dict:
    rid = time.strftime("%Y%m%d-%H%M%S")
    return {"schema": SCHEMA, "lift": VERSION, "run": rid, "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "mode": mode, "target": target_kind, "provisional": bool(provisional), "provisional_why": why,
            "rig": {"fingerprint": fingerprint(hw), "tier": rig.get("tier"), "tier_why": rig.get("tier_why"), **hw},
            "display": display_info, "conditions": conditions, "sources": sources, "config": cfg,
            "noise_floor": {}, "scenarios": {}}


def floors_of(run: dict) -> dict:
    n = (run.get("scenarios") or {}).get("null") or {}
    return {k: v.get("floor") for k, v in (n.get("metrics") or {}).items() if v.get("floor") is not None}


def save_run(run: dict) -> Path:
    E.require_sane_env()
    run["noise_floor"] = floors_of(run)
    p = E.runs_dir() / "runs" / f"{run['run']}.json"
    E.write_json(p, run, durable=True)
    merged = merge(E.read_json(E.gains_file(), None), run)
    E.write_json(E.gains_file(), merged, durable=True)
    return p


def strip_windows(res: dict) -> dict:
    return {k: v for k, v in res.items() if k != "windows"}


def merge(old: dict | None, run: dict) -> dict:
    """Newest result per scenario; a scenario that was skipped this time keeps its older result.
    Results from a different rig are dropped (a new machine starts clean)."""
    fp = run["rig"]["fingerprint"]
    if not old or old.get("schema") != SCHEMA or (old.get("rig") or {}).get("fingerprint") != fp:
        old = {"scenarios": {}, "runs": {}}
    out = {"schema": SCHEMA, "lift": VERSION, "generated": run["generated"], "rig": run["rig"],
           "display": run["display"], "runs": dict(old.get("runs") or {}), "scenarios": dict(old.get("scenarios") or {})}
    out["runs"][run["run"]] = {k: run[k] for k in ("mode", "target", "provisional", "provisional_why", "generated",
                                                   "conditions", "sources", "noise_floor", "display")}
    for sid, res in run["scenarios"].items():
        if "skipped" in res and sid in out["scenarios"] and "skipped" not in out["scenarios"][sid]:
            continue
        out["scenarios"][sid] = {**strip_windows(res), "run": run["run"]}
    # forget runs nothing refers to any more
    used = {r.get("run") for r in out["scenarios"].values()}
    out["runs"] = {k: v for k, v in out["runs"].items() if k in used}
    out["provisional"] = any(v.get("provisional") for v in out["runs"].values())
    return out


def reference_dir() -> Path:
    return E.lift_dir() / "gains"


def reference_for(fp: str) -> Path:
    return reference_dir() / f"{fp}.json"


def load(spec: str, fp: str = None):
    """'last' | 'ref' | 'ref:<fingerprint>' | <run id> | <path> -> (label, gains dict)."""
    if spec in (None, "", "last", "current"):
        return "last", E.read_json(E.gains_file())
    if spec == "ref" or spec.startswith("ref:"):
        f = spec.split(":", 1)[1] if ":" in spec else fp
        if not f:
            return spec, None
        return f"ref {f}", E.read_json(reference_for(f))
    p = E.runs_dir() / "runs" / f"{spec}.json"
    if p.is_file():
        run = E.read_json(p)
        return f"run {spec}", merge(None, run) if run else None
    pp = Path(spec)
    js = E.read_json(pp)
    if js and "runs" not in js and "run" in js:
        js = merge(None, js)
    return str(pp), js


def best_reference(hw: dict, tier: str = None):
    """The shipped reference for this exact rig, else one of the same tier (labeled as such)."""
    exact = reference_for(fingerprint(hw))
    if exact.is_file():
        return "this rig", E.read_json(exact)
    for p in sorted(reference_dir().glob("*.json")):
        js = E.read_json(p) or {}
        if tier and (js.get("rig") or {}).get("tier") == tier:
            return f"same tier ({p.stem})", js
    return None, None

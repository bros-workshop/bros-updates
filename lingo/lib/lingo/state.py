"""Read-only view of HyprBro's state for why/sup/oops/rig/prompt. Never writes, never asks Hyprland to change.

Only plain files are read (deck.json, send.json, the bail marker, loader.json, the registry, holds, rig.json,
gains.json). Live binds and registry slots are read-only, skipped when
HYPRBRO_NO_LIVE=1 or no Hyprland runs.
"""
import json
import os
import subprocess
import time
from pathlib import Path

from . import env


def _json(p: Path, default=None):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _text(p: Path) -> str | None:
    try:
        return p.read_text().strip()
    except OSError:
        return None


def _kv(p: Path) -> dict:
    out = {}
    t = _text(p)
    for line in (t or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


# ------------------------------------------------------------------------------------------- pieces
def deck() -> dict:
    d = _json(env.deck_file(), {}) or {}
    name = _text(env.state_dir() / "longboard" / "current") or d.get("name")
    r = d.get("_resolved") or {}
    return {"name": name, "title": d.get("title"), "blurb": d.get("blurb"), "tags": d.get("tags") or [],
            "chain": r.get("chain") or [], "overrides": r.get("overrides") or [], "at": r.get("at"),
            "window": d.get("window") or {}, "drip": d.get("drip") or {}, "plasma": d.get("plasma") or {},
            "kickflip": d.get("kickflip") or {}, "cursor": d.get("cursor") or {}, "exists": bool(d)}


def overrides() -> dict:
    o = _json(env.config_dir() / "deck-overrides.json", {}) or {}
    return {"all": o.get("all") or {}, "decks": o.get("decks") or {}}


def _flat(d: dict, pre: str = "") -> list[tuple[str, object]]:
    out = []
    for k, v in d.items():
        if isinstance(v, dict) and v:
            out += _flat(v, f"{pre}{k}.")
        else:
            out.append((f"{pre}{k}", v))
    return out


def override_list(deck_name: str | None) -> list[tuple[str, str, object]]:
    """[(scope, key, value)] that apply to deck_name."""
    o = overrides()
    out = [("all", k, v) for k, v in _flat(o["all"])]
    if deck_name:
        out += [(deck_name, k, v) for k, v in _flat(o["decks"].get(deck_name) or {})]
    return out


def send() -> dict:
    s = _json(env.state_dir() / "send.json", {}) or {}
    lvl = s.get("level") or _text(env.state_dir() / "send") or os.environ.get("HYPRBRO_SEND") or None
    pin = _text(env.state_dir() / "send.pin")
    return {"level": lvl, "mode": s.get("mode"), "reasons": s.get("reasons") or [], "since": s.get("since"),
            "by": s.get("by"), "at": s.get("at"), "components": s.get("components") or {},
            "inputs": s.get("inputs") or {}, "hook_failures": s.get("hook_failures") or [],
            "daemon": sendd_pid(), "known": bool(s) or bool(lvl), "pin": pin}


def runtime_dir() -> Path:
    v = os.environ.get("XDG_RUNTIME_DIR")
    return Path(v) if v else Path(f"/run/user/{os.getuid()}")


def sendd_pid() -> int | None:
    try:
        pid = int((runtime_dir() / "hyprbro" / "sendd.pid").read_text().strip())
        os.kill(pid, 0)
        if b"sendd" in Path(f"/proc/{pid}/cmdline").read_bytes():
            return pid
    except (OSError, ValueError):
        pass
    return None


def bail() -> dict:
    m = env.state_dir() / "bailed"
    if not m.exists():
        return {"bailed": False}
    kv = _kv(m)
    return {"bailed": True, "reason": kv.get("reason"), "by": kv.get("by"), "time": kv.get("time")}


def loader() -> dict:
    d = _json(env.state_dir() / "loader.json", None)
    if not d:
        return {"known": False}
    frags = d.get("fragments") or []
    return {"known": True, "time": d.get("time"), "hyprland": d.get("hyprland"),
            "bailed": d.get("bailed"), "benched": d.get("benched"),
            "guard": d.get("guard") or {}, "fragments": frags,
            "broken": [f for f in frags + (d.get("local") or []) if f.get("ok") is False],
            "plugins": d.get("plugins") or [],
            "skipped": [p for p in (d.get("plugins") or []) if p.get("loaded") is False]}


def installed() -> list[str]:
    reg = env.state_dir() / "installed"
    if reg.is_dir():
        return sorted(p.name for p in reg.iterdir() if not p.name.endswith(".new"))
    j = _json(env.state_dir() / "installed.json", {}) or {}
    comps = j.get("components")
    if isinstance(comps, str):
        return sorted(comps.split())
    if isinstance(comps, list):
        return sorted(comps)
    return []


def install_info() -> dict:
    j = _json(env.state_dir() / "installed.json", {}) or {}
    prog = env.state_dir() / "install" / "progress"
    return {"time": j.get("time"), "commit": j.get("commit"), "adopt": j.get("adopt"), "root": j.get("root"),
            "halfway": prog.exists() and not j}


def holds() -> dict:
    h = env.state_dir() / "hold"
    out = {}
    if h.is_dir():
        for p in sorted(h.iterdir()):
            kv = _kv(p) if p.is_file() else {}
            out[p.name] = kv.get("reason") or ""
    return out


def rig() -> dict:
    return _json(env.rig_file(), {}) or {}


def gains() -> dict:
    return _json(env.state_dir() / "gains.json", {}) or {}


def lift_restore_pending() -> bool:
    return (env.state_dir() / "lift" / "restore.json").exists()


def deck_history() -> list[dict]:
    """Decks ridden, newest last (lingo's deck hook appends; see hooks/deck)."""
    out = []
    t = _text(env.lingo_state() / "deck-history") or ""
    for line in t.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out.append({"time": parts[0], "deck": parts[1]})
    return out


def send_history() -> list[dict]:
    out = []
    t = _text(env.lingo_state() / "send-history") or ""
    for line in t.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out.append({"time": parts[0], "level": parts[1]})
    return out


def hypr_sig() -> str | None:
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return None
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if sig and (runtime_dir() / "hypr" / sig).is_dir():
        return sig
    best, bt = None, 0
    for d in (runtime_dir() / "hypr").glob("*/hyprland.lock") if (runtime_dir() / "hypr").is_dir() else []:
        try:
            pid = int(d.read_text().split()[0])
            if Path(f"/proc/{pid}/comm").read_text().strip() != "Hyprland":
                continue
            t = d.stat().st_mtime
            if t >= bt:
                best, bt = d.parent.name, t
        except (OSError, ValueError, IndexError):
            continue
    return best


def live_shortcuts() -> list[dict] | None:
    """Read stable slots. Don't put commands, file names or arguments from the registry in help."""
    sig = hypr_sig()
    if not sig:
        return None
    try:
        result = subprocess.run(
            ["hyprctl", "--instance", sig, "repl", "return HyprShortcuts and HyprShortcuts.dump() or ''"],
            capture_output=True, text=True, timeout=2)
        doc = json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("binds"), list):
        return None
    rows = []
    for b in doc["binds"]:
        if not isinstance(b, dict) or b.get("submap") or bool(b.get("slot")) != bool(b.get("action_id")):
            continue
        row = {k: b.get(k, "") for k in ("slot", "action_id", "original", "effective")}
        if not all(isinstance(v, str) and len(v) <= 160 and v.isprintable() for v in row.values()):
            continue
        if not isinstance(b.get("live"), bool):
            continue
        row["live"] = bool(b["live"] and not b.get("disabled") and row["effective"].strip())
        if row["slot"] or row["live"]:
            rows.append(row)
    return rows if any(r["slot"] for r in rows) else None


def live_binds() -> list[dict] | None:
    """`hyprctl binds -j` of the running session (read-only), or None."""
    sig = hypr_sig()
    if not sig:
        return None
    try:
        r = subprocess.run(["hyprctl", "--instance", sig, "binds", "-j"], capture_output=True, text=True, timeout=2)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def ago(iso: str | None) -> str:
    """'3 min ago' for an ISO time (or '')."""
    if not iso:
        return ""
    from datetime import datetime, timezone
    s = iso.strip()
    try:
        if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
            s = s[:-2] + ":" + s[-2:]
        dt = datetime.fromisoformat(s)
        now = datetime.now(dt.tzinfo or None) if dt.tzinfo else datetime.now()
        sec = (now - dt).total_seconds()
    except ValueError:
        return ""
    if sec < 0:
        return ""
    for unit, n in (("day", 86400), ("h", 3600), ("min", 60)):
        if sec >= n:
            v = int(sec // n)
            return f"{v} {unit}{'s' if unit == 'day' and v != 1 else ''} ago"
    return "just now"


def when(iso: str | None) -> str:
    """'02:26 (52 min ago)' today, 'Nov 24 23:10 (1 day ago)' otherwise."""
    if not iso:
        return ""
    from datetime import datetime
    s = iso.strip()
    try:
        if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":
            s = s[:-2] + ":" + s[-2:]
        dt = datetime.fromisoformat(s)
    except ValueError:
        return iso
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    hm = dt.strftime("%H:%M") if dt.date() == now.date() else dt.strftime("%b %d %H:%M")
    a = ago(iso)
    return f"{hm} ({a})" if a else hm


def snapshot() -> dict:
    """Everything at once (bro why --json, bro sup --json)."""
    return {"deck": deck(), "send": send(), "bail": bail(), "loader": loader(), "installed": installed(),
            "install": install_info(), "holds": holds(), "rig_tier": rig().get("tier"),
            "time": time.strftime("%Y-%m-%dT%H:%M:%S")}

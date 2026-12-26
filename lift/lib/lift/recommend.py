"""Turn gains into suggested settings. Prints by default; `--write` applies only the suggestions that
go through an owner's own tool: deck keys via `bro deck set --all` (LongBoard lints and rolls back) and
the tier via Spotter's documented override file (rig-overrides.json) + `bro spot`. Anything else
(cursor-fluid's own config, plugin-only knobs) is printed as a line to add yourself, or listed as
"needs component support" when no owner exposes the knob yet.

Headroom = the compositor's GPU busy share in the `look` scenario (effect side: blur+glow+shadow over a
30 fps animation). Strong GPUs sit far under `budget.headroom.beast`, weak ones above `.potato`.
"""
import json
import subprocess

from . import env as E
from .report import budget_check, load_budget


def headroom(g: dict):
    """(share, source) of the compositor's GPU time under the glass look, None if unknown."""
    for sid in ("look", "blur", "plasma", "window-fx"):
        r = (g.get("scenarios") or {}).get(sid) or {}
        m = (r.get("metrics") or {}).get("compositor_gpu_ms") or {}
        if m.get("b") is not None:
            return m["b"] / 1000.0, sid
    return None, None


def _deck(key, value, why, cost=None):
    return {"kind": "deck", "key": key, "value": value, "why": why, "cost": cost,
            "command": f"bro deck set --all {key} {json.dumps(value)}"}


def _note(kind, text, line=None):
    return {"kind": kind, "why": text, "line": line}


CUTS = {
    "border": [_deck("window.border_fps", 10, "the rotating border is over budget: 10 fps instead of 15")],
    "border-30fps": [],
    "glow": [_deck("window.glow_range", 8, "glow over budget: the chill range everywhere")],
    "shadow": [_deck("window.shadow_range", 2, "shadow over budget: a tighter shadow")],
    "blur": [_deck("window.blur_passes", 2, "blur over budget: 2 passes (Send's chill value) at full power too"),
             _deck("window.blur_size", 4, "blur over budget: radius 4")],
    "look": [_deck("window.blur_passes", 2, "the glass look is over budget: blur passes 2"),
             _deck("window.glow_range", 8, "the glass look is over budget: glow range 8")],
    "plasma": [_note("fluid", "plasma over budget: render it at dye resolution everywhere and present 20 fps behind windows",
                     "render_scale = auto\ncovered_fps = 20   # ~/.config/cursor-fluid/config")],
    "cursor": [_deck("cursor.animation", "chill", "animated cursor over budget: the chill animation (6 frames at 300 ms)")],
    "window-fx": [_deck("drip.open", "none", "window open/close over budget: no open effect (close still burns)")],
    "drip": [_deck("drip.open", "none", "Drip over budget: no open effect (close still burns)")],
    "kickflip": [_deck("kickflip.backdrop", "solid", "cube over budget: a solid backdrop instead of the starfield")],
    "workspace-fx": [],
}

UPGRADES = [
    _deck("window.border_fps", 30, "strong GPU: smoother rainbow rotation (30 fps)"),
    _deck("window.motion_blur_samples", 12, "strong GPU: smoother motion blur (12 samples)"),
    _note("fluid", "strong GPU: the plasma at full resolution and 60 fps behind windows too",
          "render_scale = 1.0\ncovered_fps = 60   # ~/.config/cursor-fluid/config"),
    _note("needs", "Drip: more particles / longer effects on beast rigs (no deck key for quality or durations yet; lift/REQUESTS.md)"),
    _note("needs", "Kickflip: a beast default (live faces, reflections 2) needs Kickflip's deck/tier wiring (lift/REQUESTS.md)"),
    _note("needs", "Top Shelf: the 15 fps spectrum (`viz`) could default on for beast rigs (lift/REQUESTS.md)"),
]


def recommend(g: dict, rig: dict) -> dict:
    budget = load_budget()
    tier = (rig or {}).get("tier") or (g.get("rig") or {}).get("tier") or "solid"
    share, src = headroom(g)
    hb = (budget.get("headroom") or {})
    status, rows = budget_check(g, tier, budget)
    sugg, notes = [], []
    verdict = "unknown"
    if share is not None:
        if share <= hb.get("beast", 0.06):
            verdict = "strong"
        elif share >= hb.get("potato", 0.35):
            verdict = "weak"
        else:
            verdict = "fine"
    over = [r for r in rows if r[4] == "over"]
    for sid, mean, lim, unit, state, _v in over:
        for s in CUTS.get(sid, []):
            sugg.append({**s, "cost": f"{sid} {mean:.2f} {unit} > {lim} {unit}"})
    if verdict == "strong" and not over:
        if tier != "beast":
            sugg.append({"kind": "rig", "key": "tier", "value": "beast",
                         "why": f"measured headroom: the glass look kept the compositor's GPU {share * 100:.1f}% busy "
                                f"({src}); Spotter said {tier}", "command": "echo '{\"tier\": \"beast\"}' > ~/.config/hyprbro/rig-overrides.json && bro spot"})
        b30 = (g.get("scenarios") or {}).get("border-30fps") or {}
        w30 = ((b30.get("metrics") or {}).get("watts") or {})
        lim30 = ((budget.get("tiers") or {}).get("beast") or {}).get("border-30fps", 3.0)
        for u in UPGRADES:
            if u.get("key") == "window.border_fps" and w30.get("verdict") == "measured" and w30["mean"] - (w30.get("ci95") or 0) > lim30:
                continue
            sugg.append(dict(u))
    if verdict == "weak":
        notes.append(f"the compositor needed {share * 100:.0f}% of the GPU for the glass look ({src}): consider the cuts below even on AC")
        for sid in ("look", "blur"):
            for s in CUTS[sid]:
                if not any(x.get("key") == s.get("key") for x in sugg):
                    sugg.append(dict(s))
    if share is None:
        notes.append("no compositor GPU numbers (no fdinfo for this driver, or `look` not measured): only budget checks apply")
    prov = bool(g.get("provisional"))
    if prov:
        notes.append("these gains are provisional (busy machine / nested run): re-run `bro lift` on a quiet machine before writing")
    return {"tier": tier, "headroom": share, "headroom_from": src, "verdict": verdict, "budget_status": status,
            "budget": [{"effect": r[0], "cost": r[1], "limit": r[2], "unit": r[3], "state": r[4], "verdict": r[5]} for r in rows],
            "suggestions": sugg, "notes": notes, "provisional": prov}


def text(rec: dict) -> str:
    out = []
    hr = rec.get("headroom")
    hdr = f"{hr * 100:.1f}% of the GPU under the glass look ({rec['headroom_from']})" if hr is not None else "unknown"
    out.append(f"bro lift recommend — tier {rec['tier']} · headroom: {hdr} → {rec['verdict']}")
    for b in rec["budget"]:
        mark = {"over": "OVER", "near": "near", "ok": "ok"}[b["state"]]
        out.append(f"  {mark:<5} {b['effect']:<13} {b['cost']:+.2f} {b['unit']} (budget {b['limit']} {b['unit']}, {b['verdict']})")
    for n in rec["notes"]:
        out.append(f"  note: {n}")
    if not rec["suggestions"]:
        out.append("  no changes suggested: the defaults fit this rig.")
    else:
        out.append("suggestions:")
        for s in rec["suggestions"]:
            if s["kind"] in ("deck", "rig"):
                out.append(f"  • {s['why']}\n      {s['command']}")
            elif s["kind"] == "fluid":
                out.append(f"  • {s['why']}\n      " + s["line"].replace("\n", "\n      "))
            else:
                out.append(f"  • (needs component support) {s['why']}")
        out.append("apply the deck/tier ones with: bro lift recommend --write")
    return "\n".join(out)


def waiting(rec: dict, deck: dict) -> list:
    """The suggestions `write` can apply that this desktop doesn't have yet. None from a provisional measurement."""
    def now(key):
        value = deck
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return value
    return [] if rec["provisional"] else [s for s in rec["suggestions"] if s["kind"] == "rig"
                                          or s["kind"] == "deck" and now(s["key"]) != s["value"]]


def write(rec: dict, bro=None, run=subprocess.run, log=print) -> int:
    """Apply deck + tier suggestions through their owners' tools. Returns the number of failures."""
    import os
    E.require_sane_env()
    bro = bro or os.environ.get("LIFT_BRO") or str(E.repo_root() / "bin/bro")
    fails = 0
    for s in rec["suggestions"]:
        if s["kind"] == "deck":
            r = run([bro, "deck", "set", "--all", s["key"], json.dumps(s["value"])], capture_output=True, text=True)
            ok = r.returncode == 0
            log(f"{'✓' if ok else '✗'} {s['command']}" + ("" if ok else f": {(r.stderr or r.stdout).strip()[:200]}"))
            fails += not ok
        elif s["kind"] == "rig":
            p = E.config_dir() / "rig-overrides.json"
            cur = E.read_json(p, {}) or {}
            cur[s["key"]] = s["value"]
            E.write_json(p, cur)
            r = run([bro, "spot"], capture_output=True, text=True)
            ok = r.returncode == 0
            log(f"{'✓' if ok else '✗'} {p}: {s['key']} = {s['value']} (bro spot {'ok' if ok else 'failed'})")
            fails += not ok
    E.write_json(E.runs_dir() / "recommend.json", rec)
    return fails

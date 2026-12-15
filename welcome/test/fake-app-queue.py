#!/usr/bin/env python3
"""Stand-in for Welcome's Craft jobs and signed-profile Steam handoff."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import sys
from pathlib import Path

d = Path(os.environ.get("FAKE_AQ_DIR") or Path(os.environ["HOME"]) / ".local/state/fake-aq")
d.mkdir(parents=True, exist_ok=True)
action, *apps = sys.argv[1:] or ["status"]
with open(d / "calls.log", "a") as fh:
    fh.write(" ".join([action, *apps]) + "\n")
if os.environ.get("FAKE_AQ_FAIL") == action:
    sys.exit("Steam is not installed for this user.")
craft = {"wordcraft", "deckcraft", "gridcraft"}
if not set(apps) <= craft:
    sys.exit("Only Craft can be queued.")
phase = (d / "phase").read_text().strip() if (d / "phase").exists() else os.environ.get("FAKE_AQ_STEAM", "ready")
installed = phase != "unavailable"
st = json.loads((d / "items.json").read_text()) if (d / "items.json").exists() else {}
if action == "catalog":
    print(json.dumps({"steam": {"installed": installed}, **{app: {"where": "stick"} for app in craft}}))
elif action in ("queue", "cancel", "status"):
    for app in apps:
        st[app] = {"state": "done" if action == "queue" else "canceled",
                   "progress": 1 if action == "queue" else 0, "why": ""}
    (d / "items.json").write_text(json.dumps(st))
    extra = {"client_phase": phase} if phase in ("ready", "downloading") else {}
    if phase == "downloading":
        extra["percent"] = 62
    active = [row for row in st.values() if row["state"] != "canceled"]
    print(json.dumps({"backend": "real", "demo": False, "items": st, "total": len(active),
                      "progress": sum(row["progress"] for row in active) / len(active) if active else 0,
                      "done": sum(row["state"] == "done" for row in active),
                      "steam": {"sign_in": "steam-client", "installed": installed,
                                "prewarm": "started" if extra else phase, **extra}}))
elif action == "sign-in" and installed:
    (d / "signed-in-window").write_text("Steam's window brought forward\n")
else:
    sys.exit("Steam is unavailable on this BrOS installation.")

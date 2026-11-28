#!/usr/bin/env python3
"""Stand-in for the BrOS installer's /usr/lib/bros-install/app-queue (installer/apps/app-queue), same CLI and JSON
shapes: catalog | queue ID… | cancel ID… | status | sign-in. Records every call in $FAKE_AQ_DIR/calls.log.
FAKE_AQ_STEAM sets Steam's phase in status: needs-network | downloading | ready (default ready). FAKE_AQ_FAIL=sign-in
makes that action fail like the real one would (exit 1, a message on stderr)."""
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
    print("Steam is not installed for this user.", file=sys.stderr)
    sys.exit(1)
st = json.loads((d / "items.json").read_text()) if (d / "items.json").exists() else {}
if action == "catalog":
    print(json.dumps({"steam": {"where": "stick", "size_mb": 251.3}, "firefox": {"where": "network", "size_mb": 111.0},
                      "thunderbird": {"where": "stick"}}))
elif action in ("queue", "cancel", "status"):
    for a in apps:
        st[a] = {"state": "done" if action == "queue" else "canceled", "progress": 1 if action == "queue" else 0, "why": ""}
    if "steam" in st and action == "queue":
        st["steam"]["prewarm"] = "needs-network" if os.environ.get("FAKE_AQ_STEAM") == "needs-network" else "started"
    (d / "items.json").write_text(json.dumps(st))
    steam = st.get("steam", {})
    phase = (d / "phase").read_text().strip() if (d / "phase").exists() else os.environ.get("FAKE_AQ_STEAM", "ready")
    extra = {"client_phase": "downloading", "percent": 62} if phase == "downloading" else ({"client_phase": "ready"} if phase == "ready" and steam else {})
    active = [r for r in st.values() if r["state"] != "canceled"]
    print(json.dumps({"backend": "real", "demo": False, "items": st, "total": len(active),
                      "progress": sum(r["progress"] for r in active) / len(active) if active else 0,
                      "done": sum(r["state"] == "done" for r in st.values()),
                      "steam": {"sign_in": "steam-client", "package": steam.get("state"), "prewarm": steam.get("prewarm", "waiting"), **extra}}))
elif action == "sign-in":
    (d / "signed-in-window").write_text("Steam's window brought forward\n")
else:
    sys.exit("Expected queue, status or cancel")

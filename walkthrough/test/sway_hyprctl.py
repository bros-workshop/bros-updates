#!/usr/bin/python3 -I
# testguard: not-an-entry-point (house.sh names it as HYPRBRO_HYPRCTL inside topshelf/test/sway-bed.sh)
"""The handful of hyprctl answers the tutorial reads, given from a private Sway: real workspaces, real windows and the
shipped shortcut map. A stand-in for the question, not for Hyprland: what Hyprland itself does is not tested here."""
import json
import os
import re
import socket
import struct
import subprocess
import sys


def ipc(kind: int, body: str = ""):
    s = socket.socket(socket.AF_UNIX)
    s.connect(os.environ["SWAYSOCK"])
    s.sendall(b"i3-ipc" + struct.pack("=II", len(body.encode()), kind) + body.encode())

    def take(n):
        b = b""
        while len(b) < n:
            b += s.recv(n - len(b)) or sys.exit("sway went away")
        return b
    return json.loads(take(struct.unpack("=II", take(14)[6:])[0]))


def windows(node, out):
    if node.get("pid") and not node.get("nodes") and node.get("type") in ("con", "floating_con"):
        r = node["rect"]
        out.append({"address": f"{node['id']:x}", "class": node.get("app_id") or "", "initialClass": node.get("app_id") or "",
                    "title": node.get("name") or "", "pid": node["pid"], "at": [r["x"], r["y"]], "size": [r["width"], r["height"]],
                    "mapped": True, "hidden": False, "floating": True})
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        windows(child, out)
    return out


args = [a for a in sys.argv[1:]]
if args[:1] == ["-i"]:
    args = args[2:]
if args[:1] == ["-j"]:
    what = args[1]
    spaces = ipc(1)
    if what == "monitors":
        out = [{"name": o["name"], "focused": o["focused"], "x": o["rect"]["x"], "y": o["rect"]["y"], "scale": o["scale"],
                "width": o["current_mode"]["width"], "height": o["current_mode"]["height"],
                "activeWorkspace": {"id": next((w["num"] for w in spaces if w["visible"] and w["output"] == o["name"]), 0)}}
               for o in ipc(3)]
    elif what == "workspaces":
        out = [{"id": w["num"], "monitor": w["output"]} for w in spaces]
    elif what == "clients":
        out = windows(ipc(4), [])
    else:
        out = {"keyboards": [{"main": True, "layout": "us", "variant": ""}]}
    print(json.dumps(out))
elif args[0] == "repl":
    sys.path.insert(0, os.environ["HYPRBRO_ROOT"] + "/walkthrough/lib")
    from walkthrough import house
    print(json.dumps({"binds": [{"slot": s, "effective": c, "live": bool(c)} for s, c in house.shipped_keys().items()]}))
elif args[0] == "dispatch":
    go = re.search(r'workspace = "?([\dm+]+)"?', args[1])
    win = re.search(r'window = "address:([0-9a-f]+)"', args[1])
    con = f"[con_id={int(win[1], 16)}] " if win else ""
    if go:
        ipc(0, "workspace next_on_output" if go[1] == "m+1" else f"workspace number {go[1]}")
    elif "window.close" in args[1]:
        ipc(0, con + "kill")
    elif "hl.dsp.focus" in args[1]:
        ipc(0, con + "focus")
    print("ok")
elif args[0] == "eval":
    run = re.search(r"hl\.exec_cmd\(\[(=*)\[(.*?)\]\1\], \{(.*)\}\)", args[1], re.S)
    if run:
        w, h = re.search(r"size = \{ (\d+), (\d+) \}", run[3]).groups()
        x, y = re.search(r"move = \{ (\d+), (\d+) \}", run[3]).groups()
        ipc(0, f'for_window [app_id="bro-tutorial-term"] floating enable, border none, resize set {w} {h}, move absolute position {x} {y}')
        subprocess.Popen(["sh", "-c", run[2]], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("ok")

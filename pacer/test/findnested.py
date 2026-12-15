#!/usr/bin/env python3
"""print '<pid> <signature> <wl_socket>' of the newest Hyprland instance started with the given config (never the live one)"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json, subprocess, sys
cfg, live = sys.argv[1], sys.argv[2]
for inst in json.loads(subprocess.run(["hyprctl", "-j", "instances"], capture_output=True, text=True).stdout):
    if inst["instance"] == live:
        continue
    try:
        cmd = open(f"/proc/{inst['pid']}/cmdline").read().replace("\0", " ")
    except OSError:
        continue
    if cfg in cmd:
        print(inst["pid"], inst["instance"], inst["wl_socket"])

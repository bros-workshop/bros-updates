#!/usr/bin/env python3
"""print '<pid> <signature> <wl_socket>' of the newest Hyprland instance started with the given config (never the live one)"""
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

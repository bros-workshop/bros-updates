"""Read cached NM properties only. Print anonymous aggregates once per minute."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import time
import gi
gi.require_version("NM", "1.0")
from gi.repository import NM

for minute in range(4):
    client = NM.Client.new(None)
    for device in client.get_devices():
        if not isinstance(device, NM.DeviceWifi):
            continue
        current = device.get_active_access_point()
        active = device.get_active_connection()
        if current and active and active.get_connection():
            others = [ap.get_strength() for ap in device.get_access_points()
                      if ap != current and ap.connection_valid(active.get_connection())
                      and ap.get_ssid() and ap.get_ssid().equal(current.get_ssid())
                      and (ap.get_flags(), ap.get_wpa_flags(), ap.get_rsn_flags()) ==
                      (current.get_flags(), current.get_wpa_flags(), current.get_rsn_flags())]
            print(minute, device.get_last_scan(), current.get_strength(), max(others, default=None), flush=True)
    if minute < 3:
        time.sleep(60)

"""Read cached NM properties only. Print anonymous aggregates once per minute."""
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

"""Read NetworkManager scan progress without requesting a second scan."""
import json
import sys


def snapshot(devices, since):
    # LastScan is in boot milliseconds, LastSeen in whole boot seconds.
    devices = list(devices)
    addresses = {ap.get_bssid().lower(): True for device in devices
                 for ap in device.get_access_points()
                 if ap.get_bssid() and ap.get_last_seen() >= int(since)}
    return {"done": any(d.get_last_scan() >= since * 1000 for d in devices),
            "addresses": addresses}


if __name__ == "__main__":
    import gi
    gi.require_version("NM", "1.0")
    from gi.repository import NM

    client = NM.Client.new(None)
    print(json.dumps(snapshot((d for d in client.get_devices() if isinstance(d, NM.DeviceWifi)),
                              float(sys.argv[1]))))

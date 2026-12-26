"""What Roam's page in Toggles says about your Wi-Fi, one JSON line at a time while the page is open.

It reads what NetworkManager already knows. It never scans, moves or saves. A line on its input asks it to look again, and it
ends when that input does."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preferences import config  # noqa: E402
from radio import NM, eligible, uptime  # noqa: E402
from record import STATE, band, decide, gaming, paused, state  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

SERVICE = "org.freedesktop.NetworkManager"
SETTLE = 300    # milliseconds. One scan changes several things.
STAYS = {       # radio.py's own refusals, for the person reading the page
    "Metering is enabled or unknown.": "This network is metered, so your PC stays on this access point.",
    "The profile is pinned or unavailable.": "This network is tied to one access point, so your PC stays on it.",
    "This connection shares internet access.": "Your PC is sharing its internet, so it stays on this access point.",
    "Automatic handoffs require a WPA personal or enterprise profile.": "Roam only moves on networks with a WPA password.",
}


def name(point, connection):
    """The network's own name, or the saved one when it hides itself."""
    raw = point.get_ssid()
    return (NM.utils_ssid_to_utf8(raw.get_data()) if raw and raw.get_size() else "") or connection.get_id()


def look(client):
    if not client.get_nm_running():
        return dict(title="Your Wi-Fi can’t be read", detail="The network service isn’t running.")
    radios = [d for d in client.get_devices() if isinstance(d, NM.DeviceWifi)]
    if not radios:
        return dict(title="No Wi-Fi here", detail="This computer has no Wi-Fi of its own.")
    if not client.wireless_get_enabled():
        return dict(title="Wi-Fi is off", detail="Turn it on and your signal shows here.")
    links = [d for d in radios if d.get_state() == NM.DeviceState.ACTIVATED and d.get_active_access_point()]
    if not links:
        return dict(title="Not on Wi-Fi", detail="Join a network and your signal shows here.")
    point = links[0].get_active_access_point()
    signal = point.get_strength()
    said = dict(title=name(point, links[0].get_active_connection()), band=f"{band(point.get_frequency()):g} GHz", signal=signal)
    try:
        others = eligible(client)[3]
    except ValueError as why:
        return dict(said, stays=STAYS.get(str(why), "Roam can’t move on this kind of connection."))
    said["others"] = sorted((o.get_strength() for o in others), reverse=True)
    if paused():
        return dict(said, off=(STATE / "roam.off").exists(), stays="Roam is off, so your PC stays on this access point.")
    if not others:
        return dict(said, moves=True, stays="Your PC stays on this one.")
    if gaming() and signal >= 30:
        return dict(said, stays="In Locked In your PC stays put until its signal falls under 30%.")
    said["moves"] = True
    rows = [dict(id=o.get_path(), strength=o.get_strength(), band=band(o.get_frequency())) for o in others]
    cfg = config()
    if decide(signal, rows, cfg, False, False)[0]:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        last = state()
        waits = last.get("boot") == boot and uptime() - last.get("attempt", -10000) < cfg["cooldown"]
        return dict(said, next="Your PC tried to move and waits before the next try." if waits else
                    "One is strong enough. Your PC moves when the next look around agrees.")
    return said


def follow():
    client = NM.Client.new(None)
    loop, said, due = GLib.MainLoop(), None, False

    def tell():
        nonlocal said, due
        due = False
        try:
            line = json.dumps(look(client))
        except (GLib.Error, AttributeError):
            return False    # It went away between the signal and the read, and that sends another.
        if line != said:
            said = line
            print(line, flush=True)
        return False

    def changed(*_):
        nonlocal due
        if not due:
            due = True
            GLib.timeout_add(SETTLE, tell)

    def asked(*_):
        if not os.read(0, 4096):
            loop.quit()
            return False
        changed()
        return True

    # Every change NetworkManager tells about. Only a new answer is written.
    client.get_dbus_connection().signal_subscribe(SERVICE, None, None, None, None, Gio.DBusSignalFlags.NONE, changed)
    client.connect("notify::nm-running", changed)
    GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, asked)
    tell()
    loop.run()


if __name__ == "__main__" and os.environ.get("HYPRBRO_NO_LIVE") != "1":
    try:
        follow()
    except (OSError, GLib.Error, ValueError):
        sys.exit("Roam could not read the network.")

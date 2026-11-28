"""Shared NM eligibility checks. Installed verbatim inside the isolated root helper."""
import re
import time
import gi
gi.require_version("NM", "1.0")
from gi.repository import NM


def uptime():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def signature(ap):
    return ap.get_flags(), ap.get_wpa_flags(), ap.get_rsn_flags()


def eligible(client):
    active = [d for d in client.get_devices() if isinstance(d, NM.DeviceWifi)
              and d.get_state() == NM.DeviceState.ACTIVATED]
    if len(active) != 1:
        raise ValueError("Waiting for one connected Wi-Fi interface.")
    device, = active
    current = device.get_active_access_point()
    session = device.get_active_connection()
    if current is None or session is None or session.get_connection() is None:
        raise ValueError("Waiting for the active Wi-Fi profile.")
    profile = session.get_connection()
    applied, _ = device.get_applied_connection(0, None)
    if device.get_mode() != getattr(NM, "80211Mode").INFRA or applied.get_uuid() != profile.get_uuid():
        raise ValueError("The current link is outside the saved infrastructure profile.")
    if device.get_metered() not in (NM.Metered.NO, NM.Metered.GUESS_NO):
        raise ValueError("Metering is enabled or unknown.")
    for connection in (applied, profile):
        wifi = connection.get_setting_wireless()
        if wifi is None or wifi.get_bssid():
            raise ValueError("The profile is pinned or unavailable.")
        if any(ip and ip.get_method() == "shared" for ip in
               (connection.get_setting_ip4_config(), connection.get_setting_ip6_config())):
            raise ValueError("This connection shares internet access.")
        if not current.connection_valid(connection):
            raise ValueError("The current radio no longer matches the profile.")
    security = applied.get_setting_wireless_security()
    if security is None or security.get_key_mgmt() not in (
            "sae", "wpa-psk", "wpa-eap", "wpa-eap-suite-b-192"):
        raise ValueError("Automatic handoffs require a WPA personal or enterprise profile.")
    ssid = current.get_ssid()
    scan = device.get_last_scan()
    aps = [a for a in device.get_access_points() if ssid and ssid.get_size()
           and a.get_ssid() and ssid.equal(a.get_ssid()) and a != current
           and a.get_mode() == getattr(NM, "80211Mode").INFRA and signature(a) == signature(current)
           and a.connection_valid(profile) and a.connection_valid(applied)
           and scan > 0 and scan / 1000 - 12 <= a.get_last_seen() <= uptime() + 1]
    return device, current, profile, aps


def valid_address(value):
    return bool(re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value))

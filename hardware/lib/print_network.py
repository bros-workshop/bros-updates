"""Local NetworkManager observations and per-user printer discovery consent."""
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
from dataclasses import dataclass, replace
from hashlib import sha256
import os
from pathlib import Path
import re


# This desktop update supports one search per explicit request. Keep previous
# choices untouched and dormant, including home/trusted NetworkManager zones.
AUTOMATIC_DISCOVERY = False


@dataclass(frozen=True)
class Link:
    profile: str
    activation: str
    trusted: bool
    ask: bool
    manual: bool = False

    def matches(self):
        return self == current(manual=self.manual)


def digest(value):
    return sha256(value.encode()).hexdigest()


def folder():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "bros-print/networks"


def eligible(ssid, bssid, gateway, security, metered, portal):
    # Phone tethering is frequently flagged by DHCP, metering,
    # the gateway or a factory network name. Never actively test a network.
    return (security in ("wpa-psk", "sae") and not metered and not portal and bool(ssid)
            and bool(re.fullmatch(r"(?:[a-fA-F0-9]{2}:){5}[a-fA-F0-9]{2}", bssid))
            and not int(bssid[:2], 16) & 1
            and gateway not in ("172.20.10.1", "192.168.43.1", "192.168.44.1", "192.168.137.1")
            and not re.search(r"\b(?:iphone|ipad|android(?:ap[0-9a-f]*)?|hot[ _-]?spot|tether|mi[ -]?fi)\b|"
                              r"\b(?:pixel|galaxy|oneplus|redmi|xiaomi|motorola|moto|oppo|huawei)"
                              r"[ _-]+(?:[a-z]{0,4}\d{1,3}(?:a|e|s|t)?\b|z[ -]?(?:fold|flip)|note[ -]?\d)", ssid, re.I))


def observe(client, nm, *, manual=False):
    links = [a for a in client.get_active_connections() if a.get_connection_type() != "loopback"]
    if not links or client.get_activating_connection():
        return None
    owner = client.get_dbus_name_owner()
    if not owner or any(a.get_state() != nm.ActiveConnectionState.ACTIVATED for a in links):
        return None
    ids = sorted((a.get_uuid(), a.get_path()) for a in links)
    activation = digest(owner + repr(ids))
    if manual:
        # A button press authorizes one search, even with no internet route.
        # Do not read or write this profile’s automatic discovery preference.
        return Link("", activation, False, False, manual=True)
    trusted = True
    ask = False
    if len(links) > 4 or client.get_connectivity() != nm.ConnectivityState.FULL:
        return None
    for link in links:
        kind = link.get_connection_type()
        if kind not in ("802-3-ethernet", "802-11-wireless"):
            return None
        profile = link.get_connection()
        uid = link.get_uuid()
        if not profile or not uid or uid != profile.get_uuid():
            return None
        zone = profile.get_setting_connection().get_zone()
        if zone in ("home", "trusted"):
            continue
        if kind != "802-11-wireless" or zone or len(links) != 1:
            return None
        device, = link.get_devices()
        ap = device.get_active_access_point()
        security = profile.get_setting_wireless_security()
        if not ap or not security or ap.get_mode() != getattr(nm, "80211Mode").INFRA:
            return None
        ssid = ap.get_ssid().get_data().decode("utf-8")
        dhcp = (link.get_dhcp4_config(), link.get_dhcp6_config())
        portal = any("captive" in key.lower() or "ANDROID_METERED" in str(value)
                     for config in dhcp if config for key, value in config.get_options().items())
        meter = (device.get_metered() not in (nm.Metered.NO, nm.Metered.GUESS_NO)
                 or client.get_metered() in (nm.Metered.YES, nm.Metered.GUESS_YES))
        ip = link.get_ip4_config()
        if not eligible(ssid, ap.get_bssid(), ip.get_gateway() if ip else None,
                        security.get_key_mgmt(), meter, portal):
            return None
        path = folder() / digest(uid)
        choice = path.read_text() if path.is_file() else ""
        trusted = choice == "yes"
        ask = not choice
    return Link(digest(ids[0][0]), activation, trusted, ask)


def current(*, manual=False):
    if not manual and not AUTOMATIC_DISCOVERY:
        return None
    try:
        import gi
        gi.require_version("NM", "1.0")
        from gi.repository import NM, GLib
    except (ImportError, ValueError):
        return None
    try:
        return observe(NM.Client.new(None), NM, manual=manual)
    except (GLib.Error, OSError, ValueError, AttributeError, TypeError):
        return None


def offer():
    link = current()
    return link if link and link.ask else None


def answer(link, yes, active):
    """The question refers to one activation, never whichever link comes next."""
    if not AUTOMATIC_DISCOVERY:
        return False
    if not link or not link.ask or type(yes) is not bool or not active() or current() != link:
        return False
    try:
        directory = folder()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not active() or current() != link:
            return False
        with (directory / link.profile).open("x") as stream:
            stream.write("yes" if yes else "no")
        return True
    except OSError:
        return False


def automatic(link, session, active, discover):
    """Coalesce sign-in, unlock and dispatcher wakeups for one activation."""
    if not AUTOMATIC_DISCOVERY:
        return
    import fcntl
    stamp = Path(os.environ["XDG_RUNTIME_DIR"]) / "bros-print-network"
    key = digest(session + link.activation)
    with stamp.open("a+") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        stream.seek(0)
        if stream.read() == key or not active() or current() != link or not link.trusted:
            return
        discover()
        if active() and current() == link:
            stream.seek(0)
            stream.truncate()
            stream.write(key)


def choose(link, yes, active, session):
    if not answer(link, yes, active):
        return "The network changed or the choice couldn’t be saved. Try again."
    if yes:
        from . import printer_ready
        printer_ready.network_pass(active, replace(link, trusted=True, ask=False), session=session)
    return ""


# The dispatcher closes this file on a connection event. Include it in the
# same selector as the print tool so a blocked DNS-SD request can stop early.
PULSE = Path("/run/bros-print/network")
watch = ContextVar("printer_network", default=None)


@contextmanager
def watching(link):
    if not link or not PULSE.exists():
        yield
        return
    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError("Couldn’t watch for a network change.")
    try:
        if libc.inotify_add_watch(fd, os.fsencode(PULSE), 0x8) < 0:  # IN_CLOSE_WRITE
            raise OSError("Couldn’t watch for a network change.")
        token = watch.set((fd, link))
        try:
            yield
        finally:
            watch.reset(token)
    finally:
        os.close(fd)

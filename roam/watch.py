"""Roam's daemon. Sleeps until a Wi-Fi scan, link or metering change and settles the common case itself: no
radio is stronger. Anything else goes to roam.py, which checks the profile with libnm and does every handoff.

libnm mirrors each access point's signal strength, so a daemon built on it wakes for every neighbor all day."""
import os
from pathlib import Path
import select
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "send/lib")]
from preferences import config  # noqa: E402
from record import band, decide, gaming, locked, paused, seamless, state, write_report  # noqa: E402
from send import dbus  # noqa: E402

NAME = "org.freedesktop.NetworkManager"
DEVICE, WIRELESS, RADIO = NAME + ".Device", NAME + ".Device.Wireless", NAME + ".AccessPoint"
WIFI, ACTIVATED, INFRASTRUCTURE = 2, 100, 2  # NMDeviceType, NMDeviceState, NM80211Mode
FREE = (2, 4)                                # NMMetered: no, guessed no
SETTLE = .2                                  # one scan changes several properties
FRESH = 30                                   # seconds a scan can be acted on
RECHECK = 600                                # seconds a refusal holds when nothing visible changes


def uptime():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def look(objects):
    """The connected Wi-Fi link and the other radios of its network, or None without exactly one link."""
    links = [(path, item) for path, item in objects.items() if item.get(DEVICE, {}).get("DeviceType") == WIFI
             and item[DEVICE]["State"] == ACTIVATED and WIRELESS in item]
    if len(links) != 1:
        return None
    (device, item), = links
    wireless, path = item[WIRELESS], item[WIRELESS]["ActiveAccessPoint"]
    current = objects.get(path, {}).get(RADIO)
    if current is None:
        return None
    scan = wireless["LastScan"]
    same = ("Ssid", "Flags", "WpaFlags", "RsnFlags")
    others = []
    for other in wireless["AccessPoints"]:
        radio = objects.get(other, {}).get(RADIO)
        if (radio and other != path and radio["Ssid"] and all(radio[k] == current[k] for k in same)
                and radio["Mode"] == INFRASTRUCTURE and scan > 0
                and scan / 1000 - 12 <= radio["LastSeen"] <= uptime() + 1):
            others.append(dict(id=other.split("/")[-1], strength=radio["Strength"], band=band(radio["Frequency"]),
                               seen=radio["LastSeen"]))
    return dict(device=device, session=item[DEVICE]["ActiveConnection"], radio=path, scan=scan, others=others,
                current=dict(strength=current["Strength"], band=band(current["Frequency"])),
                # What decides whether this link may roam at all, apart from the saved profile.
                rules=(item[DEVICE]["Metered"], wireless["Mode"], *(repr(current[k]) for k in same)))


class Watcher:
    def __init__(self, evaluate):
        self.evaluate = evaluate
        self.boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        self.bus = dbus.Bus(system=True)
        self.approved = self.refused = None  # the link and rules roam.py last accepted or turned down
        self.recheck = 0
        self.strength = None    # the match rule that follows the current radio while a scan is fresh
        self.expires = None
        changed = f"type='signal',sender='{NAME}',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'"
        for rule in (f"{changed},arg0='{DEVICE}'", f"{changed},arg0='{WIRELESS}'",
                     f"type='signal',sender='{NAME}',interface='{NAME}',member='DeviceAdded'",
                     f"type='signal',sender='{NAME}',interface='{NAME}',member='DeviceRemoved'",
                     f"type='signal',sender='{NAME}',interface='{NAME}.Settings.Connection',member='Updated'",
                     f"type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='{NAME}'"):
            self.bus.add_match(rule)

    def follow(self, radio):
        """Follow the current radio's strength only while a stronger one could still win this scan."""
        rule = radio and (f"type='signal',sender='{NAME}',path='{radio}',"
                          "interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'")
        if rule == self.strength:
            return
        if self.strength:
            try:
                self.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "RemoveMatch", "s", (self.strength,))
            except dbus.DBusError:
                pass
        self.strength = rule
        if rule:
            self.bus.add_match(rule)

    def objects(self):
        """NetworkManager's bus name and everything it shows. It is never started from here."""
        bus = "org.freedesktop.DBus"
        try:
            owner = self.bus.call(bus, "/org/freedesktop/DBus", bus, "GetNameOwner", "s", (NAME,))[0]
            return owner, self.bus.call(owner, "/org/freedesktop", bus + ".ObjectManager", "GetManagedObjects")[0]
        except dbus.DBusError:
            return None, {}

    def update(self):
        owner, objects = self.objects()
        try:
            link = look(objects)
        except KeyError:
            link = None     # It went away between the signal and the read.
        age = uptime() - link["scan"] / 1000 if link else None
        fresh = link is not None and 0 <= age <= FRESH
        self.follow(link["radio"] if fresh else None)
        self.expires = time.monotonic() + FRESH - age if fresh else None
        with locked():
            previous = state()
            if link is None:
                report = {key: previous[key] for key in ("boot", "attempt") if key in previous}
                report["reason"] = "Waiting for one connected Wi-Fi interface."
                if previous.get("reason") != report["reason"] or "context" in previous:
                    write_report(report, previous)
                return
            context = [self.boot, link["session"], link["radio"], owner]
            key = context, link["rules"]
            if key == self.refused and time.monotonic() < self.recheck:
                return
            if key == self.approved and link["rules"][0] in FREE:
                best, why = decide(link["current"]["strength"], link["others"], config(), gaming(), False)
                if not best:
                    last = previous.get("attempt", -10000) if previous.get("boot") == self.boot else -10000
                    write_report(dict(context=context, boot=self.boot, scan=link["scan"], attempt=last,
                                      candidates=link["others"], current=link["current"],
                                      reason="Roaming is paused." if paused() else why, count=0,
                                      mode="seamless" if seamless() else "reconnect"), previous)
                    return
        self.evaluate()
        report = state()
        answered = not report.get("reason", "").startswith("Network information")
        self.approved = key if report.get("context") == context else None
        self.refused = key if "context" not in report and answered else None
        self.recheck = time.monotonic() + RECHECK

    def relevant(self, message):
        """Bit rate and neighbors change all the time and decide nothing."""
        if message["type"] != dbus.SIGNAL or message["member"] == "NameAcquired":
            return False
        if message["member"] == "Updated":
            self.approved = self.refused = None
        if message["member"] != "PropertiesChanged" or len(message["body"]) < 2:
            return True
        return bool({"LastScan", "ActiveAccessPoint", "State", "Metered", "Strength"} & message["body"][1].keys())

    def run(self):
        events = select.poll()
        events.register(self.bus.fileno(), select.POLLIN)
        due = time.monotonic()
        while True:
            if due is not None and time.monotonic() >= due:
                due = None
                self.update()
            elif self.expires is not None and time.monotonic() >= self.expires:
                self.expires = None
                self.follow(None)
            waits = [when - time.monotonic() for when in (due, self.expires) if when is not None]
            # Signals that came in during a call are already here and will not wake poll.
            ready = self.bus.pending or events.poll(max(0, min(waits)) * 1000 + 1 if waits else None)
            if ready and any([self.relevant(message) for message in self.bus.feed()]) and due is None:
                due = time.monotonic() + SETTLE


def main():
    if paused() or os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return
    try:
        Watcher(lambda: subprocess.run([sys.executable, "-IB", str(HERE / "roam.py"), "@evaluate"], check=False)).run()
    except (OSError, dbus.DBusError):
        sys.exit("Roam could not reach a required local service.")
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()

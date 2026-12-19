"""A print event wakes this user worker. Only read queues with this user's jobs."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.path.insert(0, str(ROOT))
    from hardware.lib import printing
else:
    from . import printing


def problems(desk):
    result = {}
    for name in desk.names():
        queue = desk.read(name)
        if not queue.jobs:
            continue
        if queue.reason in printing.HELP:
            result[name] = queue.reason
        elif any(j.state == printing.State.HELD for j in queue.jobs):
            result[name] = "Printing paused"
    return result


class Alerts:
    def __init__(self, show, close):
        self.show, self.close = show, close
        self.current = {}

    def update(self, issues):
        for name, (reason, number) in list(self.current.items()):
            if issues.get(name) != reason:
                if number:
                    self.close(number)
                self.current.pop(name)
        for name, reason in issues.items():
            if name not in self.current:
                self.current[name] = reason, self.show(reason, printing.HELP[reason])

    def dismissed(self, number):
        for name, (reason, active) in self.current.items():
            if active == number:
                self.current[name] = reason, None
                return True
        return False


def main():
    if os.environ.get("HYPRBRO_TEST_SANDBOX") or os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    interface = "org.freedesktop.Notifications"
    path = "/org/freedesktop/Notifications"
    loop = GLib.MainLoop()

    def call(method, signature, *args):
        return bus.call_sync(interface, path, interface, method, GLib.Variant(signature, args),
                             None, Gio.DBusCallFlags.NONE, 2000, None).unpack()

    def show(reason, help_text):
        return call("Notify", "(susssasa{sv}i)", "Hardware", 0, "printer", reason, help_text,
                    ["default", "Open printers"], {"transient": GLib.Variant("b", True)}, 10000)[0]

    alerts = Alerts(show, lambda number: call("CloseNotification", "(u)", number))

    def event(bus, sender, path, interface, signal, args):
        number, detail = args.unpack()
        if alerts.dismissed(number) and signal == "ActionInvoked" and detail == "default":
            subprocess.Popen([ROOT / "studio/bin/bro-hardware", "printer"], close_fds=True)

    for signal in ("ActionInvoked", "NotificationClosed"):
        bus.signal_subscribe(interface, interface, signal, path, None, Gio.DBusSignalFlags.NONE, event)

    def check():
        try:
            alerts.update(problems(printing.PrintDesk.local()))
        except (printing.PrintError, GLib.Error, OSError):
            loop.quit()
            return False
        if not alerts.current:
            loop.quit()
        return False

    pulse = Gio.File.new_for_path("/run/bros-print/changed").monitor_file(Gio.FileMonitorFlags.NONE, None)
    pulse.connect("changed", lambda *_: GLib.timeout_add(500, check))
    GLib.timeout_add(500, check)
    def check_canceled():
        check()
        return bool(alerts.current)

    GLib.timeout_add_seconds(30, check_canceled)  # A cancellation can bypass the backend.
    loop.run()


if __name__ == "__main__":
    main()

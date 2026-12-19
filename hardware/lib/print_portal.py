"""One Wayland print conversation, activated by the desktop portal."""
import os
from pathlib import Path
import re
import resource
import secrets
import sys
import threading

from gi.repository import Gio, GLib

# The installed service has its own copy of this small dispatcher so a broken
# release or missing UI dependency can still reach the standard GTK backend.
if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parents[2]))

GTK = "org.freedesktop.impl.portal.desktop.gtk"
NAME = "org.freedesktop.impl.portal.desktop.bros"
FRONT = "org.freedesktop.portal.Desktop"
ROOT = "/org/freedesktop/portal/desktop"
V = GLib.Variant


def interface(name):
    xml = Path("/usr/share/dbus-1/interfaces/org.freedesktop.impl.portal." + name + ".xml")
    return Gio.DBusNodeInfo.new_for_xml(xml.read_text()).interfaces[0]


def respond(call, code, **results):
    call.return_value(V("(ua{sv})", (code, results)))


def window(*args):
    from hardware.lib.print_window import InactiveSeat, Window
    for tool in ("bwrap", "prlimit", "pdfinfo", "pdftoppm"):
        if not os.access("/usr/bin/" + tool, os.X_OK):
            raise FileNotFoundError(tool)
    try:
        return Window(*args)
    except InactiveSeat:
        return None


class Portal:
    fallback = None
    token = request = owner = window = fd = pending = None

    def __init__(self, bus, factory):
        self.bus, self.factory = bus, factory
        self.loop = GLib.MainLoop()
        bus.register_object(ROOT, interface("Print"), self.receive, None, None)
        self.idle = GLib.timeout_add_seconds(3, self.cancel)

    def trusted(self, sender):
        try:
            return self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "GetNameOwner", V("(s)", (FRONT,)), None,
                Gio.DBusCallFlags.NONE, 500, None).unpack() == (sender,)
        except GLib.Error:
            return False

    def app_key(self, app, client):
        # Unsandboxed clients can have a blank app ID. Never key on a document name.
        if app:
            return app
        try:
            pid, = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus", "GetConnectionUnixProcessID", V("(s)", (client,)),
                None, Gio.DBusCallFlags.NONE, 500, None).unpack()
            return os.readlink(f"/proc/{pid}/exe")
        except (GLib.Error, OSError):
            return ""

    def receive(self, bus, sender, path, iface, method, args, call):
        handle, app, parent, _, *rest = args.unpack()
        match = re.fullmatch(ROOT + r"/request/(\d+)_(\d+)/\w+", handle)
        if not self.trusted(sender) or not match:
            return respond(call, 2)
        client = ":" + ".".join(match.groups())
        owner = sender, client, app
        token = rest[-1].get("token")
        if self.owner:
            if (self.pending or self.owner != owner or method != "Print"
                    or self.token is None or token != self.token):
                return respond(call, 2)
            self.token = None
        elif token is not None:
            return respond(call, 2)
        if self.idle:
            GLib.source_remove(self.idle)
            self.idle = None
        self.pending = call
        try:
            self.request = bus.register_object(handle, interface("Request"), self.close, None, None)
            if not self.owner:
                self.owner = owner
                for name in (sender, client):
                    Gio.bus_watch_name_on_connection(bus, name, Gio.BusNameWatcherFlags.NONE,
                                                     None, lambda *_: self.cancel())
                try:
                    self.window = self.factory(self, parent, self.app_key(app, client), method == "PreparePrint")
                except Exception:
                    self.fallback = handle
                else:
                    if self.window is None:  # locked or inactive seat
                        return self.cancel()
            if self.fallback:
                return self.forward(handle, method, args, call)

            if not self.window.check():
                return
            if method == "PreparePrint":
                self.setup = args.get_child_value(5)
                self.window.show_all()
            else:
                self.window.waiting()
                self.window.show_all()
                try:
                    fd = call.get_message().get_unix_fd_list().get(rest[0])
                except (AttributeError, GLib.Error, IndexError):
                    self.window.refused("The app didn’t send a document. Close this window and try again.")
                    return
                threading.Thread(target=self.copy, args=(fd,), daemon=True).start()
        except Exception:
            self.finish(2)

    def forward(self, handle, method, args, call):
        # Only before a BrOS window has opened. Never retry a submission.
        self.fallback = handle
        self.bus.call_with_unix_fd_list(
            GTK, ROOT, "org.freedesktop.impl.portal.Print", method, args,
            GLib.VariantType.new("(ua{sv})"), Gio.DBusCallFlags.NONE, 2147483647,
            call.get_message().get_unix_fd_list(), None, self.forwarded, method)

    def forwarded(self, bus, result, method):
        if not self.pending:
            return
        try:
            reply, _ = bus.call_with_unix_fd_list_finish(result)
            code, values = reply.unpack()
        except GLib.Error:
            self.fallback = None
            return self.finish(2)
        self.bus.unregister_object(self.request)
        self.pending.return_value(reply)
        self.pending = self.request = None
        if method == "PreparePrint" and code == 0 and "token" in values:
            self.token = values["token"]
        else:
            self.fallback = None
            self.finish(code)

    def copy(self, fd):
        from hardware.lib import print_document
        try:
            result = print_document.snapshot(fd)
        except print_document.Refused as error:
            result = str(error)
        except (ValueError, OSError):
            result = "Couldn’t read the document. Try printing fewer pages."
        GLib.idle_add(self.received, result)

    def received(self, result):
        if not self.window:
            if isinstance(result, int):
                os.close(result)
        elif isinstance(result, str):
            self.window.refused(result)
        else:
            self.fd = result
            self.window.preview(result)

    def close(self, bus, sender, path, iface, method, args, call):
        if self.owner and sender == self.owner[0]:
            self.cancel()
        call.return_value(None)

    def prepare(self, settings, setup):
        self.token = secrets.randbelow(2**32 - 1) + 1
        self.bus.unregister_object(self.request)
        self.request = None
        call, self.pending = self.pending, None
        respond(call, 0, token=V("u", self.token), settings=V("a{sv}", {
            key: V("s", value) for key, value in settings.items()}), **{"page-setup": setup})

    def cancel(self, *_):
        if self.fallback and self.pending:
            self.bus.call(GTK, self.fallback, "org.freedesktop.impl.portal.Request", "Close",
                          None, None, Gio.DBusCallFlags.NO_AUTO_START, 1000, None, None)
        self.finish(0 if self.window and self.window.delivered else 1)
        return False

    def finish(self, code):
        if self.pending:
            respond(self.pending, code)
            self.pending = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self.window:
            window, self.window = self.window, None
            window.destroy()
        self.token = self.owner = None
        self.loop.quit()


def main(factory=window):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    GLib.set_prgname("bros-print")
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    portal = Portal(bus, factory)
    Gio.bus_own_name_on_connection(bus, NAME, Gio.BusNameOwnerFlags.NONE, None, portal.cancel)
    portal.loop.run()
    bus.flush_sync(None)


if __name__ == "__main__":
    main()

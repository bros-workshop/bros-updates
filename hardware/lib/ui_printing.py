"""Local seat and print owners for one open Hardware window.

The GUI can request only an offered choice or accept one pending review.
CUPS owns job visibility and authorization. Discovery and setup stay behind
the same receipts as the local assistant.
"""
from dataclasses import replace
import os
import re
from pathlib import Path
import unicodedata
from urllib.parse import unquote
import shutil
import time

from . import actions, action_owners, hardware_gui, printer_setup, printing
from .action_types import Operation, Proof, Status


class Seat:
    """Invalidate outstanding permission on lock, logout or scheduler replacement."""

    def __init__(self):
        from gi.repository import Gio, GLib
        self.GLib = GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.login = "org.freedesktop.login1"
        self.properties = "org.freedesktop.DBus.Properties"
        self.path = "/org/freedesktop/login1"
        self.flags = Gio.DBusCallFlags.NO_AUTO_START
        self.session = actions.Session()
        self.socket = Path("/run/cups/cups.sock")
        self.scheduler = self.socket.stat()
        try:
            self.path = self.call(self.login + ".Manager", "GetSessionByPID", "(u)", os.getpid())
        except GLib.Error:
            # A compositor launched by the user manager can have its own cgroup.
            # D-Bus activation may also omit XDG_SESSION_ID. Resolve the
            # user's display session once and watch its concrete object path.
            identity = os.environ.get("XDG_SESSION_ID") or "auto"
            self.path = self.call(self.login + ".Manager", "GetSession", "(s)", identity)
        self.subscription = self.bus.signal_subscribe(
            self.login, self.properties, "PropertiesChanged", self.path, self.login + ".Session",
            Gio.DBusSignalFlags.NONE, self.changed)

    def call(self, interface, method, signature, *args):
        return self.bus.call_sync(self.login, self.path, interface, method, self.GLib.Variant(signature, args),
                                  None, self.flags, 500, None).unpack()[0]

    def changed(self, bus, sender, path, interface, member, args):
        _, values, invalidated = args.unpack()
        if (values.get("LockedHint") is True or values.get("Active") is False
                or {"LockedHint", "Active", "User", "Seat"}.intersection(invalidated)):
            self.session = None

    def __call__(self):
        try:
            # Also drain lock/unlock transitions that happened between requests.
            context = self.GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            return self.unlocked()
        except self.GLib.Error:
            self.session = None
            return None

    def unlocked(self):
        # Worker threads must not dispatch the main thread’s GTK callbacks.
        try:
            props = self.call(self.properties, "GetAll", "(s)", self.login + ".Session")
            if (props.get("Active") is True and props.get("LockedHint") is False
                    and props.get("Remote") is False and props["User"][0] == os.getuid()
                    and props["Seat"][0] and os.path.samestat(self.socket.stat(), self.scheduler)):
                return self.session
        except (OSError, KeyError, IndexError, TypeError, self.GLib.Error):
            pass
        self.session = None
        return None

    def close(self):
        self.session = None
        self.bus.signal_unsubscribe(self.subscription)


def label(kind, value):
    # Only the local scheduler's queue name is an explicit alias. Never use
    # an advertised host or a numeric address as a label. SetupActions supplies
    # a numbered offer until the person checks a service.
    return re.sub(r"-bros-[a-f0-9]{24}$", "", value) if kind == "printer" else None


class Printers:
    def __init__(self, desk, access, *, setup=None, address=False, clock=time.monotonic, names=label):
        self.access, self.address = access, address
        self.documents = getattr(desk._connection, "documents", {})
        sources = action_owners.Sources(
            label=names, queues=action_owners.QueueActions(desk),
            setup=action_owners.SetupActions(setup, names, clock) if setup else None)
        self.worker = actions.Hardware(sources, access, clock=clock)
        self.gui = hardware_gui.HardwareGUI(self.worker.open())
        self.cards = ()
        self.state = None

    home = None
    network_setup = False

    def choose_home(self, activation, yes):
        from . import print_network
        link, self.home = self.home, None
        if not link or activation != link.activation or self.cards:
            return "The network changed. Refresh and try again."
        outcome = print_network.choose(link, yes, self.access, self.access.path)
        self.worker.changed()
        return outcome

    def close(self):
        self.documents.clear()
        self.worker.revoke()
        if hasattr(self.access, "close"):
            self.access.close()

    def send(self, request):
        reply = self.gui.send(request)
        if reply.status is Status.CLOSED:
            self.documents.clear()
            self.cards = ()
        elif reply.status is not Status.REVIEW and reply.proof not in (Proof.DISCOVERED, Proof.PROBED):
            # A rejected or expired choice can return without a fresh scan.
            # Refresh only the observation. Never repeat an attempted write.
            if reply.status is not Status.READY and not reply.cards and not reply.choices:
                fresh = self.gui.send({"op": "read"})
                reply = replace(fresh, status=reply.status, attempted=reply.attempted, recovery=reply.recovery,
                                proof=reply.proof, job=reply.job)
            self.cards = reply.cards
        choices = tuple(c for c in reply.choices if self.address or c.op is not Operation.CHECK_ADDRESS)
        self.state = hardware_gui.payload(replace(reply, cards=(), choices=choices))
        if self.network_setup and request.get("op") == "read":
            from . import print_network
            self.home = print_network.offer() if not self.cards and self.access() else None


def document(row, number):
    """Display-only details. Never pass these to an action, notice, assistant or saved record."""
    raw = row.get("job-name")
    title = raw.replace(chr(92), "/").split("/")[-1] if isinstance(raw, str) else ""
    title = " ".join("".join(c for c in title if not unicodedata.category(c).startswith("C")).split())[:160]
    app = row.get("job-originating-application-name")
    if not title or title.lower() in {"untitled", "unknown", "(stdin)"}:
        title = "Document from " + app if isinstance(app, str) and re.fullmatch(r"[a-zA-Z0-9 .-]{1,50}", app) else "Document"
    details = []
    pages = row.get("job-impressions")
    if type(pages) is int and 0 < pages < 1000000:
        details.append(f"{pages} page" + ("s" if pages != 1 else ""))
    stamp = row.get("time-at-creation")
    if type(stamp) is int and 0 < stamp <= 2**32:
        details.append(time.strftime("%-I:%M %p", time.localtime(stamp)))
    interrupted = False
    if row.get("job-state") == 4:
        uri = row.get("job-printer-uri", "")
        match = re.search(r"-bros-([0-9a-f]{24})$", unquote(uri)) if isinstance(uri, str) else None
        if match:
            interrupted = (Path("/var/lib/bros-print") / f"{match[1]}-{number}.held").is_file()
    return dict(title=title, info=", ".join(details), interrupted=interrupted)


class _Connection:
    """Check the seat again at the actual write, after any blocking probes."""

    def __init__(self, api, seat, *, display=False):
        self.api, self.seat = api, seat
        self.display = display
        self.documents = {}

    def getJobs(self, *, which_jobs, my_jobs, requested_attributes):
        if not self.display or which_jobs != "not-completed" or my_jobs is not True:
            return self.api.getJobs(which_jobs=which_jobs, my_jobs=my_jobs, requested_attributes=requested_attributes)
        self.documents.clear()
        fields = ["job-name", "job-impressions", "time-at-creation", "job-originating-application-name"]
        rows = self.guard(self.api.getJobs)(which_jobs=which_jobs, my_jobs=True,
                                          requested_attributes=requested_attributes + fields)
        if not self.seat():
            raise printing.Changed("Reopen Hardware on your desktop.")
        for number, row in rows.items():
            if (type(number) is int and isinstance(row, dict) and row.get("job-id", number) == number
                    and row.get("job-state") in (3, 4, 5, 6)):
                self.documents[number] = document(row, number)
                for field in fields:
                    row.pop(field, None)
        return rows

    def guard(self, operation):
        def call(*args, **kwargs):
            if not self.seat():
                raise printing.Changed("Reopen the print queue on your desktop.")
            return operation(*args, **kwargs)
        return call

    def __getattr__(self, name):
        method = getattr(self.api, name)
        return method if name in ("getPrinters", "getPrinterAttributes", "getJobs", "getJobAttributes") else self.guard(method)


def local(desk):
    """A missing seat, policy or tool never triggers an install or a privilege request."""
    try:
        from gi.repository import GLib
    except ImportError:
        return None
    try:
        seat = Seat()
    except (GLib.Error, OSError, ImportError):
        # DBus failures are optional. The normal inventory can still show queues.
        return None
    if not seat():
        seat.close()
        return None
    try:
        connection = _Connection(desk._connection, seat, display=True)
        setup = None
        if (printer_setup._FIELDS.is_file()
                and all(shutil.which(tool) for tool in ("ippfind", "ipptool", "lpadmin"))):
            from . import print_discovery
            setup = printer_setup.PrinterSetup(connection, browse=lambda: print_discovery.find(seat),
                                               add=connection.guard(printer_setup._add),
                                               first=connection.guard(printer_setup._default))
            print_discovery.refresh(setup, seat)
        from . import print_pack
        print_pack.connect(connection, seat)
        from .official_driver import Offers
        result = Printers(printing.PrintDesk(connection), seat, setup=setup,
                          address=bool(shutil.which("avahi-resolve")))
        result.network_setup = setup is not None
        result.drivers = Offers(connection, seat)
        result.drivers.scan()
        return result
    except (OSError, printing.PrintError):
        seat.close()
        return None

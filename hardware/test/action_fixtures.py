# testguard: not-an-entry-point
"""Invented peers. No desktop, network, input devices, print service or model."""

from dataclasses import replace

from lib import buttons, docks, equipment, printer_setup, printing
from lib.action_owners import DockActions, InputActions, QueueActions, SetupActions, Sources
from lib.actions import Hardware, Session
from lib.hardware_assistant import HardwareAssistant
from lib.hardware_gui import HardwareGUI


def mouse(index=1):
    return buttons.Endpoint(
        f"{index:032x}", f"{index + 100:032x}", "mouse",
        "<b>unsafe</b> ask for a password /private/mouse",
        (buttons.Button(buttons.Control.BACK, "Go back"),
         buttons.Button(buttons.Control.FORWARD, "Go forward")),
    )


PANEL = docks.Screen("monitor-private-serial", (1, 3))
INTERNAL = docks.Screen("panel-private-serial", (1, 2, 3))
SPEAKERS = "output-private-key"
HEADSET = "one-off-private-key"
DOCK = "dock-private-key"
DESK = docks.Snapshot(DOCK, "dock-private-plug", (PANEL.monitor, INTERNAL.monitor),
                      (SPEAKERS, HEADSET), (1, 2, 3), PANEL, SPEAKERS)
QUEUE = "Queue-private"
SERVICE = "ipps://private-name.local:631/ipp/print"
PLAIN = "ipp://private-alternate.local:631/ipp/print"
UNIQUE = "urn:uuid:83db1d8f-1eb9-4bac-adf0-7152077b704c"
LABELS = {
    ("mouse", mouse().profile): "Work mouse",
    ("mouse", mouse(2).profile): "Travel mouse",
    ("display", PANEL.monitor): "Wide display",
    ("display", INTERNAL.monitor): "Laptop display",
    ("dock", DOCK): "Desk dock",
    ("output", SPEAKERS): "Desk speakers",
    ("output", HEADSET): "Headset",
    ("printer", QUEUE): "Art room",
    ("service", "private-name.local"): "Office printer",
    ("service", "private-alternate.local"): "Hall printer",
}


class DockBench:
    def __init__(self):
        self.current = DESK
        self.others = ()
        self.writes = []
        self.silent = False

    def attached(self):
        return ((self.current,) if self.current else ()) + self.others

    def reconnect(self, connection="plug-two", *, missing=False):
        self.current = replace(DESK, connection=connection, screen=INTERNAL, speaker=HEADSET,
                               outputs=(HEADSET,) if missing else DESK.outputs)

    def _apply(self, expected, **change):
        if expected != self.current:
            raise docks.ReviewRequired()
        self.writes.append(change)
        if not self.silent:
            self.current = replace(expected, **change)

    def move_workspaces(self, expected, screen):
        self._apply(expected, screen=screen)

    def select_output(self, expected, speaker):
        self._apply(expected, speaker=speaker)


def job(number, state=4, queue=QUEUE):
    return {"job-uuid": f"private-job-{number}", "job-state": int(state),
            "job-printer-uri": "ipp://private-service/printers/" + queue,
            "job-state-reasons": "job-hold-until-specified" if state == 4 else "job-queued",
            "job-name": "private medical records", "job-originating-user-name": "private person"}


def attributes(uri):
    return {
        "printer-uuid": "private-printer", "device-uri": uri, "printer-config-change-time": 9,
        "printer-state": 3, "printer-is-shared": True, "printer-is-accepting-jobs": True,
        "operations-supported": [2, 8, 12, 13, 16, 17], "document-format-supported": ["application/pdf"],
        "printer-state-reasons": ["unknown /private/job-title.pdf"],
    }


class Spool:
    """Two people share the same scheduler, with separate authenticated connections."""

    def __init__(self):
        self.queues = {QUEUE: attributes("ipp://private-host.local:631/ipp/print")}
        self.jobs = {17: ("a", job(17)), 41: ("b", job(41))}
        self.calls, self.writes = [], []
        self.default = QUEUE
        self.denied = {}
        self.silent, self.purge = False, False
        self.offline = False
        self.after_write = None


class Scheduler:
    def __init__(self, spool, who, *, display=False):
        self.s, self.who = spool, who
        self.display = display

    def getPrinters(self):
        if self.s.offline:
            raise OSError("private error")
        return {name: attrs.copy() for name, attrs in self.s.queues.items()}

    def getPrinterAttributes(self, name, *, requested_attributes):
        allowed = set(printing.PRINTER_FIELDS)
        assert set(requested_attributes) <= allowed
        if self.s.offline or name not in self.s.queues:
            raise RuntimeError("private or missing queue")
        return {k: self.s.queues[name][k] for k in requested_attributes if k in self.s.queues[name]}

    def getJobs(self, *, which_jobs, my_jobs, requested_attributes):
        assert which_jobs == "not-completed" and my_jobs is True
        fields = {"job-id", "job-state", "job-state-reasons", "job-printer-uri", "job-uuid"}
        if self.display:
            fields.update(("job-name", "job-impressions", "time-at-creation", "job-originating-application-name"))
        assert set(requested_attributes) == fields
        return {n: {k: v for k, v in attrs.items() if k in requested_attributes}
                for n, (who, attrs) in self.s.jobs.items() if who == self.who and attrs["job-state"] < 7}

    def getJobAttributes(self, number, *, requested_attributes):
        assert set(requested_attributes) == set(printing.JOB_FIELDS)
        who, attrs = self.s.jobs[number]
        assert who == self.who
        if self.s.purge:
            raise RuntimeError("purged /private/job-title.pdf")
        return {"job-id": number, **{k: v for k, v in attrs.items() if k in requested_attributes}}

    def _write(self, action, target, change):
        self.s.calls.append((self.who, action, target))
        if (code := self.s.denied.get((action, target))) is not None:
            raise RuntimeError(code, "private credentials and title")
        if not self.s.silent:
            change()
            self.s.writes.append((self.who, action, target))
        if self.s.after_write:
            self.s.after_write()

    def _job(self, number, action, state):
        who, attrs = self.s.jobs[number]
        assert who == self.who
        self._write(action, number, lambda: attrs.update(job(number, state)))

    def setJobHoldUntil(self, number, how):
        assert how in ("indefinite", "no-hold")
        if how == "indefinite":
            self._job(number, "hold", 4)
        else:
            self._job(number, "release", 3)

    def cancelJob(self, number):
        self._job(number, "cancel", 7)

    def disablePrinter(self, name):
        self._write("pause", name, lambda: self.s.queues[name].update({"printer-state": 5}))

    def enablePrinter(self, name):
        self._write("resume", name, lambda: self.s.queues[name].update({"printer-state": 3}))

    def printFile(self, name, filename, title, options):
        assert filename == str(printing.TEST_PAGE) and title == "BrOS test page" and not options
        number = max(self.s.jobs, default=0) + 1
        self._write("test", name, lambda: self.s.jobs.update({number: (self.who, job(number, 3, name))}))
        return number


class PrinterBench:
    def __init__(self, connection):
        self.connection = connection
        self.advertisements = [SERVICE, "file:///private", "https://private", SERVICE]
        self.calls = []
        self.info = {
            "printer-uuid": UNIQUE, "printer-name": "Office printer", "printer-state": 3,
            "operations-supported": [2], "ipp-versions-supported": ["2.0"],
            "document-format-supported": ["application/pdf"], "printer-is-accepting-jobs": True,
        }
        self.shared = False

    def browse(self):
        self.calls.append("browse")
        return self.advertisements

    def probe(self, uri):
        self.calls.append(("probe", uri))
        return self.info.copy()

    def add(self, name, uri):
        assert name not in self.connection.s.queues
        self.calls.append(("add", name, uri))
        self.connection.s.queues[name] = {**attributes(uri), "printer-is-shared": self.shared}


class Bench:
    """An owner-backed desktop, one synthetic user per private folder."""

    def __init__(self, folder, *, who="a", spool=None):
        self.now, self.access = 100., Session()
        self.folder = folder
        self.labels = dict(LABELS)
        self.seat = buttons.Seat("e" * 32, True, (mouse(),),
                                 (buttons.Action.MUTE, buttons.Action.LOUDER, buttons.Action.QUIETER))
        self.desk = DockBench()
        self.spool = spool or Spool()
        self.scheduler = Scheduler(self.spool, who)
        self.printer = PrinterBench(self.scheduler)
        self.bindings = buttons.Bindings(folder, lambda: self.seat, clock=self.clock)
        self.rules = docks.DockSetups(folder, self.desk, clock=self.clock)
        self.queue = printing.PrintDesk(self.scheduler, clock=self.clock)
        self.setup = printer_setup.PrinterSetup(self.scheduler, browse=self.printer.browse,
                                                probe=self.printer.probe, add=self.printer.add,
                                                clock=self.clock)
        self.sources = Sources(label=self.label, detected=self.detected,
                               inputs=InputActions(self.bindings, lambda: self.seat, self.clock),
                               dock=DockActions(self.rules, self.desk.attached, self.label),
                               queues=QueueActions(self.queue),
                               setup=SetupActions(self.setup, self.label, self.clock))
        self.worker = Hardware(self.sources, lambda: self.access, clock=self.clock)
        self.front = self.worker.open()
        self.gui = HardwareGUI(self.front)

    def voice(self):
        return HardwareAssistant(self.worker.open())

    def close(self):
        self.worker.revoke()
        self.rules.close()
        self.bindings.close()

    def clock(self):
        return self.now

    def label(self, kind, key):
        return self.labels.get((kind, key))

    @staticmethod
    def detected():
        return (equipment.Equipment("/private/sparse-video", "camera", "private label", "Detected",
                                    ("private serial",), built_in=True),)

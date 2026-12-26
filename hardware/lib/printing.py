"""Local print queues for Hardware. Importing this module never starts discovery.

The chosen CUPS connection owns permissions. A queue summary can be passed to
the interface. Printer addresses, document names and job contents stay out of
the summary. Each change goes through a short-lived, single-use confirmation.
"""
from dataclasses import dataclass
from enum import IntEnum
from hashlib import blake2s
from pathlib import Path
import re
import secrets
import time
from urllib.parse import unquote, urlsplit

try:
    import cups
except ImportError:
    cups = None

# pycups defines its own exceptions directly under Exception.
_ERRORS = (RuntimeError, OSError) + ((cups.IPPError, cups.HTTPError) if cups else ())
TEST_PAGE = Path("/usr/share/cups/data/default-testpage.pdf")
PRINTER_FIELDS = (
    "printer-uuid", "printer-state", "printer-state-reasons", "printer-is-shared",
    "printer-is-accepting-jobs", "operations-supported", "document-format-supported",
    "printer-config-change-time", "device-uri",
)
JOB_FIELDS = ("job-id", "job-state", "job-printer-uri", "job-state-reasons", "job-uuid")
# See cups/ipp.h. CUPS advertises protocol support independently of authorization.
OPERATIONS = {"test": 0x02, "cancel": 0x08, "hold": 0x0C, "release": 0x0D,
              "pause": 0x10, "resume": 0x11}
REASONS = {
    "cover-open": "Lid open", "marker-supply-low": "Low ink", "toner-low": "Low toner",
    "marker-supply-empty": "Out of ink", "output-area-full": "Output tray full",
    "media-empty": "Out of paper", "media-jam": "Paper jam", "door-open": "Door open",
    "media-needed": "Needs paper", "paused": "Queue paused", "offline": "Printer offline",
    "toner-empty": "Out of toner", "connecting-to-device": "Connecting to the printer",
    "job-hold-until-specified": "On hold", "job-queued": "Waiting to print",
    "cups-remote-pending": "Waiting at the printer", "resources-are-not-ready": "Waiting for supplies",
    "interlock-open": "Door open", "input-tray-missing": "Paper tray out", "output-tray-missing": "Output tray missing",
    "marker-waste-full": "Waste container full", "fuser-over-temp": "Cooling down",
    "account-info-needed": "Needs a sign-in", "document-unreadable": "Can’t read these pages",
}


HELP = {
    "Out of paper": "Add paper and it’ll carry on by itself.",
    "Needs paper": "Load the paper size shown on the printer.",
    "Paper jam": "Follow the printer’s instructions to remove the jammed paper.",
    "Lid open": "Close the printer lid to continue.",
    "Door open": "Close the open printer door to continue.",
    "Low ink": "You can keep printing. Have a new ink cartridge ready.",
    "Low toner": "You can keep printing. Have a new toner cartridge ready.",
    "Out of ink": "Replace the empty ink cartridge.",
    "Out of toner": "Replace the empty toner cartridge.",
    "Printer offline": "Wake the printer and check its USB cable or Wi-Fi connection.",
    "Output tray full": "Remove the printed pages from the output tray.",
    "Paper tray out": "Push the paper tray all the way in.",
    "Output tray missing": "Put the output tray back to continue.",
    "Waste container full": "Replace the printer’s waste ink or toner container.",
    "Cooling down": "The printer is too hot. It’ll carry on by itself in a few minutes.",
    "Needs a sign-in": "This printer wants a name, code or PIN that BrOS can’t send yet. Ask whoever looks after it.",
    "Can’t read these pages": "The printer refused what it was sent. Turn it off and on, then print again.",
    "Printing paused": "Check the tray, then open Hardware to decide whether to print again.",
}


class State(IntEnum):
    WAITING = 3
    HELD = 4
    PRINTING = 5
    STOPPED = 6
    CANCELED = 7
    ABORTED = 8
    COMPLETED = 9


class PrintError(Exception):
    """A local, safe error message for the view."""


class Changed(PrintError):
    """The earlier receipt is no longer valid. Never replay automatically."""


class Denied(PrintError):
    """The scheduler refused this operation. Do not infer permission for another one."""


class AuthenticationCanceled(Denied):
    """The person dismissed the scheduler's sign-in prompt."""


class Unverified(PrintError):
    """A write returned successfully, but its result could not be checked."""


def _readback(read, *args, **kwargs):
    # The account can lose permission between the write and the next read.
    # Reporting a refusal here could cause someone to submit a second job.
    try:
        return read(*args, **kwargs)
    except (Denied, Changed):
        raise Unverified("Check the print queue before trying again. The change may have taken effect.") from None


def _many(value):
    if value is None:
        return ()
    return value if isinstance(value, (list, tuple, set)) else (value,)


def _reason(values):
    # Server free text can include file paths, names and device addresses.
    for item in _many(values):
        if isinstance(item, str):
            reason = REASONS.get(re.sub(r"-(report|warning|error)$", "", item))
            if reason:
                return reason
    return ""


def _call(method, *args, **kwargs):
    try:
        return method(*args, **kwargs)
    except _ERRORS as exc:
        code = exc.args[0] if exc.args else None
        if code == 0x1000:  # IPP_STATUS_ERROR_CUPS_AUTHENTICATION_CANCELED
            raise AuthenticationCanceled("This print action needs permission. Sign-in was canceled.") from None
        if code in (401, 403, 0x0401, 0x0402, 0x0403):
            raise Denied("You don’t have permission for that print action.") from None
        raise PrintError("Couldn’t verify the printer. Check the queue before trying again.") from None


@dataclass(frozen=True)
class Job:
    number: int
    state: State
    reason: str
    actions: tuple[str, ...]


@dataclass(frozen=True)
class Queue:
    name: str
    state: str
    shared: bool | None
    reason: str
    accepting: bool | None
    jobs: tuple[Job, ...]
    actions: tuple[str, ...]

    def job(self, number):
        return next((job for job in self.jobs if job.number == number), None)


@dataclass(frozen=True)
class Request:
    queue: str
    action: str
    job: int | None = None


@dataclass(frozen=True)
class Receipt:
    token: str
    request: Request
    shared: bool | None
    all_jobs: bool


@dataclass(frozen=True)
class Result:
    queue: Queue
    job: int | None
    verified: bool


@dataclass(frozen=True)
class _Reading:
    view: Queue
    identity: tuple
    changed: int | None
    jobs: dict


@dataclass(frozen=True, repr=False)
class Observation:
    """Keep in the local worker. Pass only view to a client, never the identities."""

    _owner: object
    _reading: _Reading

    @property
    def view(self) -> Queue:
        return self._reading.view


def _destination(uri, key):
    # A CUPS queue can change endpoints while its UUID and second-resolution
    # timestamp stay identical. Keep a local comparison value, never its URI.
    if not isinstance(uri, str) or not uri.strip():
        return None
    try:
        parsed = urlsplit(uri)
        if not parsed.scheme or not (parsed.netloc or parsed.path):
            return None
        return blake2s(uri.encode(), key=key).digest()
    except ValueError:
        return None


def _job_actions(state, ops, can_send):
    if state == State.HELD:
        choices = ("release", "cancel") if can_send else ("cancel",)
    elif state == State.WAITING:
        # Never offer an indefinite hold without a supported way to release it.
        choices = ("hold", "cancel") if can_send and OPERATIONS["release"] in ops else ("cancel",)
    elif state in (State.PRINTING, State.STOPPED):
        choices = ("cancel",)
    else:
        choices = ()
    return tuple(action for action in choices if OPERATIONS[action] in ops)


def _optional_bool(value):
    return value if isinstance(value, bool) else None


class PrintDesk:
    """One selected local scheduler, accessed by one worker. No retry loops."""

    def __init__(self, connection, *, clock=time.monotonic):
        self._connection = connection
        self._owner = object()
        self._key = secrets.token_bytes(32)
        self._now = clock
        self._pending = None

    @classmethod
    def local(cls):
        # Never fall back to a network server or the user's default printer.
        socket = Path("/run/cups/cups.sock")
        if not socket.is_socket():
            raise PrintError("The local print service is unavailable.")
        if cups is None:
            raise PrintError("Print controls are unavailable on this installation.")
        return cls(_call(cups.Connection, host=str(socket)))

    def setup(self):
        """Create a setup session on this scheduler without starting discovery."""
        from .printer_setup import PrinterSetup
        return PrinterSetup(self._connection, clock=self._now)

    def names(self):
        return tuple(sorted(name for name in _call(self._connection.getPrinters)
                            if _safe_queue(name)))

    def default(self):
        """The scheduler's default. An application can select a different queue."""
        name = _call(self._connection.getDefault)
        if name is not None and not _safe_queue(name):
            raise PrintError("Couldn’t verify the default printer.")
        return name

    def _read(self, name):
        if not _safe_queue(name):
            raise PrintError("Choose a local print queue.")
        api = self._connection
        attrs = _call(api.getPrinterAttributes, name, requested_attributes=list(PRINTER_FIELDS))
        if not isinstance(attrs, dict):
            raise PrintError("Couldn’t read the local print queue.")
        code = attrs.get("printer-state")
        state = {3: "Ready", 4: "Printing", 5: "Stopped"}.get(code, "Unknown") if type(code) is int else "Unknown"
        shared = _optional_bool(attrs.get("printer-is-shared"))
        accepting = _optional_bool(attrs.get("printer-is-accepting-jobs"))
        ops = {op for op in _many(attrs.get("operations-supported")) if type(op) is int}
        destination = _destination(attrs.get("device-uri"), self._key)
        allowed = []
        if state in ("Ready", "Printing") and OPERATIONS["pause"] in ops:
            allowed.append("pause")
        if destination and state == "Stopped" and OPERATIONS["resume"] in ops:
            allowed.append("resume")
        if (destination and state in ("Ready", "Printing") and accepting and TEST_PAGE.is_file()
                and OPERATIONS["test"] in ops and
                "application/pdf" in _many(attrs.get("document-format-supported"))):
            allowed.append("test")
        jobs = []
        job_keys = {}
        # Use server-side ownership filtering, then accept only this queue's jobs.
        active = _call(api.getJobs, which_jobs="not-completed", my_jobs=True,
                       requested_attributes=list(JOB_FIELDS))
        if not isinstance(active, dict):
            raise PrintError("Couldn’t read your print jobs.")
        for number, fields in active.items():
            if not isinstance(fields, dict) or type(number) is not int or number <= 0:
                continue
            # pycups getJobs uses the id as its mapping key and omits it from
            # the row. A redundant field, if supplied, must still agree.
            if "job-id" in fields and (type(fields["job-id"]) is not int or fields["job-id"] != number):
                continue
            if not _same_queue(fields, name):
                continue
            if type(fields.get("job-state")) is not int:
                continue
            try:
                status = State(fields["job-state"])
            except (ValueError, KeyError):
                continue
            if status >= State.CANCELED:
                continue
            # Job numbers can be reused. Without a stable identifier this
            # entry is useful for status only, never for a delayed confirmation.
            uid = fields.get("job-uuid")
            job_keys[number] = (uid, status)
            actions = _job_actions(status, ops, bool(destination)) if isinstance(uid, str) and uid else ()
            jobs.append(Job(number, status, _reason(fields.get("job-state-reasons")), actions))
        identity = (attrs.get("printer-uuid"), destination)
        if not isinstance(identity[0], str) or not identity[0] or state == "Unknown":
            allowed.clear()
            jobs = [Job(j.number, j.state, j.reason, ()) for j in jobs]
        view = Queue(name, state, shared, _reason(attrs.get("printer-state-reasons")),
                     accepting, tuple(sorted(jobs, key=lambda j: j.number)), tuple(allowed))
        return _Reading(view, identity, attrs.get("printer-config-change-time"), job_keys)

    def read(self, name):
        return self._read(name).view

    def observe(self, name) -> Observation:
        """Pin a selectable queue and its job identities before showing any choices."""
        return Observation(self._owner, self._read(name))

    @staticmethod
    def _target(reading, request):
        queue = reading.view
        if request.job is None:
            if request.action in queue.actions:
                return reading.identity, reading.changed, queue.shared, queue.state, queue.accepting
        elif type(request.job) is int:
            job = queue.job(request.job)
            if job and request.action in job.actions:
                # Releasing a held job can start printing as soon as a stopped queue resumes.
                paused = request.action == "release" and queue.state == "Stopped"
                return reading.identity, reading.changed, queue.shared, reading.jobs[request.job], paused
        raise Changed("This action is unavailable. Check the current queue.")

    def preview(self, request, *, observed: Observation | None = None):
        self.discard()
        if observed is not None and (type(observed) is not Observation or
                                     observed._owner is not self._owner or observed.view.name != request.queue):
            raise Changed("Check this queue before continuing.")
        reading = self._read(request.queue)
        target = self._target(reading, request)
        if observed is not None and self._target(observed._reading, request) != target:
            raise Changed("The selected queue or job changed. Review it again.")
        receipt = Receipt(secrets.token_urlsafe(20), request, reading.view.shared,
                          request.action in ("pause", "resume"))
        self._pending = (receipt, self._now() + 30, target)
        return receipt

    def discard(self):
        self._pending = None

    def confirm(self, token):
        pending, self._pending = self._pending, None
        if not pending or pending[0].token != token or self._now() >= pending[1]:
            raise Changed("Review the print action again.")
        receipt, expires, target = pending
        request = receipt.request
        name, action, number = request.queue, request.action, request.job
        now = self._read(name)
        if self._target(now, request) != target or self._now() >= expires:
            raise Changed("The queue changed. Check it before continuing.")
        api = self._connection
        if action == "pause":
            _call(api.disablePrinter, name)
        elif action == "resume":
            _call(api.enablePrinter, name)
        elif action == "test":
            number = _call(api.printFile, name, str(TEST_PAGE), "BrOS test page", {})
        elif action in ("hold", "release"):
            _call(api.setJobHoldUntil, number, "indefinite" if action == "hold" else "no-hold")
        elif action == "cancel":
            _call(api.cancelJob, number)
        else:
            raise Changed("Choose a supported print action.")
        current = _readback(self._read, name)
        queue = current.view
        if current.identity != now.identity:
            return Result(queue, number, False)
        if action in ("resume", "pause"):
            ok = queue.state == "Stopped" if action == "pause" else queue.state in ("Ready", "Printing")
            return Result(queue, None, ok)
        job = queue.job(number)
        if job is None:
            # Only recheck the exact job we owned or just submitted. Never read
            # another person's document name, even for a canceled or purged job.
            try:
                attrs = _call(api.getJobAttributes, number, requested_attributes=list(JOB_FIELDS))
            except PrintError:
                return Result(queue, number, False)
            if (not isinstance(attrs, dict) or not _same_queue(attrs, name)
                    or type(attrs.get("job-id")) is not int or attrs["job-id"] != number):
                return Result(queue, number, False)
            status = attrs.get("job-state")
            identity = attrs.get("job-uuid")
        else:
            status = job.state
            identity = current.jobs[number][0]
        if request.job is not None and identity != now.jobs[number][0]:
            return Result(queue, number, False)
        states = {"hold": (State.HELD,), "release": (State.WAITING, State.PRINTING, State.COMPLETED),
                  "cancel": (State.CANCELED,), "test": (State.WAITING, State.PRINTING, State.COMPLETED)}
        return Result(queue, number, type(status) in (State, int) and status in states[action])


def _same_queue(attrs, name):
    uri = attrs.get("job-printer-uri", "")
    if not isinstance(uri, str):
        return False
    try:
        parsed = urlsplit(uri)
    except ValueError:
        return False
    return (parsed.scheme in ("ipp", "ipps") and bool(parsed.netloc)
            and not parsed.query and not parsed.fragment
            and unquote(parsed.path) == "/printers/" + name)


def _safe_queue(name):
    return isinstance(name, str) and bool(re.fullmatch(r"[a-zA-Z0-9._-]{1,127}", name)) and name not in (".", "..")

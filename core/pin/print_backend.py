#!/usr/bin/python3 -I
"""One print job for a BrOS queue. BrOS's engine prints it, with CUPS's own tools as the fallback.

CUPS starts this once per job as the cups account and it leaves when the paper is out.
"""
from hashlib import sha256
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from uuid import UUID

OK, HOLD, CANCEL, RETRY = 0, 3, 5, 6
STATE = Path("/var/lib/bros-print")
IPP = "/usr/local/lib/hyprbro/print/ipp"
FIELDS = "/usr/local/lib/hyprbro/print/printer-info.test"
ENGINE = "/usr/local/lib/hyprbro/print"
DRAW = "/usr/lib/cups/filter/pdftoraster"
FORMATS = "application/pdf", "image/urf", "image/pwg-raster"
SUPPLIES = {"media-empty", "media-jam", "media-needed", "cover-open", "door-open",
            "toner-empty", "marker-supply-empty", "output-area-full"}


def probe(uri):
    result = subprocess.run(["/usr/bin/ipptool", "-T", "4", "-X", uri, FIELDS], timeout=6,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode or len(result.stdout) > 262144:
        return None
    reply, = plistlib.loads(result.stdout, fmt=plistlib.FMT_XML)["Tests"]
    if reply["Successful"] is not True or reply["Operation"] != "Get-Printer-Attributes":
        return None
    return reply["ResponseAttributes"][1]


class NeedsPerson(Exception):
    """The printer wants a sign-in before it says anything."""


def tell(text):
    print(text, file=sys.stderr, flush=True)


def parts():
    """Undo takes the engine's folder back to an older release but leaves this file and the queues."""
    try:
        from engine import ipp, job
        return ipp, job
    except ImportError:
        return None


def look(uri):
    """Ask the printer about itself. CUPS's client gets a turn when ours can't follow the answer."""
    if not (engine := parts()):
        return probe(uri)
    ipp, job = engine
    printer = ipp.Printer(uri, 6)
    try:
        return printer.ask(job.FACTS)
    except ipp.Refused:
        return probe(uri)
    except ipp.Unreachable as no:
        return probe(uri) if no.heard else None
    except ipp.SignIn:
        raise NeedsPerson from None
    finally:
        printer.close()


def by_cups(uri, args, source=None, kinds=()):
    """CUPS's own renderer and IPP backend, exactly as before the engine."""
    env = os.environ | {"DEVICE_URI": uri}
    if source is None:
        # Preserve the scheduler's side channel and back channel. Never log argv.
        return subprocess.call([uri, *args[:2], "Document", *args[3:]], executable=IPP, close_fds=False, env=env)
    kind = kinds[0]
    with tempfile.NamedTemporaryFile() as ready:
        source.seek(0)
        if kind == "application/pdf":
            shutil.copyfileobj(source, ready)
        else:
            drawn = subprocess.run([DRAW, *args[:2], "Document", *args[3:5]], stdin=source, stdout=ready,
                                   stderr=subprocess.DEVNULL, env=env | {
                                       "CONTENT_TYPE": "application/vnd.cups-pdf", "FINAL_CONTENT_TYPE": kind})
            if drawn.returncode:
                tell("STATE: +document-unreadable-error")
                return HOLD
        ready.flush()
        return subprocess.call([uri, *args[:2], "Document", *args[3:5], ready.name], executable=IPP,
                               env=env | {"FINAL_CONTENT_TYPE": kind})


def by_engine(uri, args, facts, simple):
    """Print a laid-out PDF. simple marks a printer that once failed to read one."""
    kinds = [kind for kind in FORMATS if kind in (facts.get("document-format-supported") or ())]
    if simple.exists():
        kinds = [kind for kind in kinds if kind != FORMATS[0]] or kinds
    try:
        description = Path(os.environ.get("PPD", "")).read_text("utf-8", "replace")
    except OSError:
        description = ""

    with tempfile.TemporaryFile() as source:
        if len(args) == 6:
            with open(args[5], "rb") as given:
                shutil.copyfileobj(given, source)
        else:
            shutil.copyfileobj(sys.stdin.buffer, source)
        if not (engine := parts()):
            return OK if kinds and by_cups(uri, args, source, kinds) == OK else HOLD
        ipp, job = engine

        def canceled(*_):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            raise job.Canceled

        work = job.Job(ipp.Printer(uri), facts, source, job.Choices(args[4], description), int(args[3]), args[1],
                       tell, os.environ.get("PRINTER_STATE_REASONS", "").split(","))
        signal.signal(signal.SIGTERM, canceled)
        try:
            try:
                return work.run(kinds, simple.touch)
            except Exception:
                work.stop()
                if work.sent or not kinds:
                    return HOLD
                return OK if by_cups(uri, args, source, kinds) == OK else HOLD
        except job.Canceled:
            return CANCEL
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)


def waiting(attrs, identity):
    if not attrs:
        return "offline"
    uid = UUID(attrs["printer-uuid"].lower().removeprefix("urn:uuid:"))
    if sha256(uid.bytes).hexdigest()[:24] != identity:
        return "offline"
    reasons = attrs.get("printer-state-reasons", [])
    for reason in ([reasons] if isinstance(reasons, str) else reasons):
        value = re.sub("-(error|warning|report)$", "", reason)
        if value in SUPPLIES:
            return value
    if attrs.get("printer-is-accepting-jobs") is not True or attrs.get("printer-state") == 5:
        return "offline"
    return ""


def change(marker, pending):
    if pending:
        with marker.open("xb") as stream:
            os.fsync(stream.fileno())
    else:
        marker.unlink()
    fd = os.open(marker.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def deliver(marker, identity, check, send):
    # A crash between handoff and a scheduler receipt can leave the job pending
    # at boot. A second backend invocation must hold it for an explicit release.
    if marker.exists():
        change(marker, False)
        return HOLD
    try:
        reason = waiting(check(), identity)
    except NeedsPerson:
        tell("STATE: +account-info-needed-error")
        return HOLD
    except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, subprocess.SubprocessError):
        reason = "offline"
    if reason:
        tell("STATE: +" + reason + "-error")
        return RETRY
    tell("STATE: -" + ",".join(sorted(SUPPLIES | {"offline", "account-info-needed", "document-unreadable"})))
    change(marker, True)
    status = send()
    if status != OK:
        change(marker, False)
        # Canceled at the printer, or nothing was taken yet. Anything else needs a person to look.
        return status if status in (CANCEL, RETRY) else HOLD
    # Leave the empty receipt in place until the scheduler has committed the
    # completion. Old completed jobs can be pruned by the next root upgrade.
    return OK


def main():
    if len(sys.argv) == 1:
        return OK  # CUPS backend enumeration must never start a scan.
    uri = os.environ.get("DEVICE_URI", "")
    match = re.search(r"-bros-([a-f0-9]{24})$", os.environ.get("PRINTER", ""))
    if (not match or len(sys.argv) not in (6, 7) or not re.fullmatch("[0-9]{1,10}", sys.argv[1])
            or not uri.startswith(("brosipp://", "brosipps://"))):
        return HOLD
    uri = uri[4:]
    marker = STATE / (match[1] + "-" + sys.argv[1])
    # A shared printer shows and keeps this name, so it's never the person's own.
    args, facts = [sys.argv[1], "BrOS", *sys.argv[3:]], {}
    sys.path.insert(0, ENGINE)

    def check():
        facts.update(look(uri) or {})
        return facts

    def send():
        # Queues from before the engine arrive already drawn, and go out as they always did.
        if os.environ.get("FINAL_CONTENT_TYPE") == "application/pdf":
            return by_engine(uri, args, facts, STATE / (match[1] + ".drawn"))
        return OK if by_cups(uri, args) == OK else HOLD

    held = marker.with_suffix(".held")
    try:
        held.unlink(missing_ok=True)
        result = deliver(marker, match[1], check, send)
        if result == HOLD:
            change(held, True)
        return result
    finally:
        # A content-free wakeup for the per-login path unit. No job metadata.
        try:
            with open("/run/bros-print/changed", "wb"):
                pass
        except OSError:
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(HOLD)

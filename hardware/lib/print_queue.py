"""Create a queue that prints through BrOS's engine. CUPS lists the printer's options and lays out pages."""
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from core.pin.engine import mdns

ENGINE = Path("/usr/local/lib/hyprbro/print/engine/pages.py")  # The last file the installer writes.
LAID_OUT = '*cupsFilter2: "application/vnd.cups-pdf application/pdf 0 -"'


def describe(text):
    """Keep the printer's own choices. Every document then reaches the engine as a laid-out PDF."""
    text = re.sub(r"(?m)^\*cups(?:Filter2?|ManualCopies|MaxCopies):[^\n]*\n", "", text)
    text, count = re.subn(r"(?m)^(\*PPD-Adobe:[^\n]*\n)", lambda m: m[1] + LAID_OUT + "\n", text, count=1)
    if not count:
        raise ValueError("Unexpected printer description")
    return text


def direct(uri):
    """CUPS's setup tool looks names up through the system, which may have no local name service."""
    host = urlsplit(uri).hostname
    places = mdns.resolve(host) if host.endswith(".local") else []
    return uri.replace(host, places[0], 1) if places else uri


def options(api, name):
    path = Path(api.getPPD(name))
    try:
        return path.read_text("utf-8", "replace")
    finally:
        path.unlink(missing_ok=True)


def current(api, name):
    if not ENGINE.is_file():
        return True  # An update's system half isn't in yet. The queue works as it is.
    try:
        return LAID_OUT in options(api, name)
    except (OSError, RuntimeError):
        return True  # Unreadable. Leave it alone.


def configure(api, run, name, uri, label, moving=False):
    """run is the bounded CUPS tool runner. Return False when CUPS refuses a step."""
    command = ["lpadmin", "-h", "/run/cups/cups.sock", "-p", name]
    if not moving:
        # Generate the option list without enabling the queue. Accept jobs only after
        # the identity check is attached. Never resume a queue someone paused.
        status, _ = run([*command, "-v", direct(uri), "-m", "everywhere", "-o", "printer-is-shared=false",
                         "-D", label], 15)
        if status:
            return False
    if not ENGINE.is_file():
        return not run([*command, "-v", "bros" + uri, *([] if moving else ["-E"])], 8)[0]
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".ppd", encoding="utf-8") as ready:
            ready.write(describe(options(api, name)))
            ready.flush()
            status, _ = run([*command, "-v", "bros" + uri, "-P", ready.name, *([] if moving else ["-E"])], 8)
    except (OSError, ValueError, RuntimeError):
        status = 1
    if status and not moving:
        run([*command[:3], "-x", name], 5)  # Never leave half a printer behind.
    return not status

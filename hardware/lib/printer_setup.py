"""Explicit driverless printer setup. Never discover, install or print on import.

One worker owns a short-lived set of offers. Only the selected service receives
an attribute request. Opening Hardware and reading existing queues stay local.
"""
from dataclasses import dataclass
from functools import partial
from ipaddress import ip_address, ip_network
import os
from pathlib import Path
import plistlib
import re
import secrets
import select
import selectors
import subprocess
import time
from urllib.parse import urlsplit, parse_qs
from uuid import UUID
from xml.parsers.expat import ExpatError

from . import print_network, print_search
from .inventory import _display
from .printing import Changed, PrintError, _call, _many, _readback, _reason, _safe_queue


@dataclass(frozen=True)
class Offer:
    token: str
    label: str
    encrypted: bool


@dataclass(frozen=True)
class Check:
    token: str
    model: str
    state: str
    queues: tuple[str, ...]
    can_add: bool
    fixed_address: bool


@dataclass(frozen=True)
class Add:
    token: str
    model: str
    name: str
    encrypted: bool
    fixed_address: bool
    shared: bool = False
    changes_default: bool = False


@dataclass(frozen=True)
class _Printer:
    uuid: str
    name: str
    state: str
    driverless: bool


# DNS-SD links and direct local-network addresses only. IPP over USB services
# use a loopback address. An advertised service must never redirect a request
# to an arbitrary web URL, file path, credential or external search domain.
_NETWORKS = tuple(ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10"))
_DNS = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+local")
_FIELDS = Path(__file__).with_name("printer-info.test")


def _endpoint(text, *, loopback=False):
    """Normalize equivalent service addresses without following URLs or resolving hosts."""
    if not isinstance(text, str) or not text.isascii() or len(text) > 512 or not re.fullmatch(
            r"ipps?://(?:\[[0-9a-fA-F:.]+\]|[a-zA-Z0-9.-]+)(?::[0-9]{1,5})?(?:/[a-zA-Z0-9._~/-]*)?", text):
        return None
    try:
        u = urlsplit(text)
        port = u.port if u.port is not None else 631
        if not u.hostname or port == 0 or u.netloc.endswith(":"):
            return None
        host = u.hostname.lower().removesuffix(".")
        if len(host) > 253 or (u.hostname.endswith(".") and not _DNS.fullmatch(host)):
            return None
        if not _DNS.fullmatch(host):
            ip = ip_address(host)
            if not ((loopback and ip.is_loopback) or any(ip in n for n in _NETWORKS)):
                return None
            host = f"[{ip}]" if ip.version == 6 else str(ip)
        resource = u.path or "/"
        if any(x in (".", "..") for x in resource.split("/")) or "//" in resource:
            return None
        return f"{u.scheme}://{host}:{port}{resource}"
    except ValueError:
        return None


def _uuid(value):
    if not isinstance(value, str) or len(value) > 64:
        return ""
    try:
        uid = UUID(value.lower().removeprefix("urn:uuid:"))
    except ValueError:
        return ""
    return uid.hex if uid.int else ""


def _run(argv, seconds):
    """Bound both the lifetime and output of CUPS tools, including broken replies."""
    signal = print_network.watch.get()
    if signal and not signal[1].matches():
        raise Changed("The network changed. Try again.")
    stop = time.monotonic() + seconds
    try:
        with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc, selectors.DefaultSelector() as readable:
            data = bytearray()
            try:
                readable.register(proc.stdout, selectors.EVENT_READ)
                if signal:
                    readable.register(signal[0], selectors.EVENT_READ)
                while True:
                    left = stop - time.monotonic()
                    events = readable.select(left) if left > 0 else []
                    if not events:
                        raise PrintError("The printer check timed out.")
                    if signal and any(key.fd == signal[0] for key, _ in events):
                        os.read(signal[0], 65536)
                        if not signal[1].matches():
                            raise Changed("The network changed. Try again.")
                        continue
                    block = proc.stdout.read1(8192)
                    if not block:
                        break
                    data.extend(block)
                    if len(data) > 256 * 1024:
                        raise PrintError("The printer returned too much information.")
                status = proc.wait(timeout=max(0, stop - time.monotonic()))
                return status, bytes(data)
            finally:
                if proc.poll() is None:
                    proc.kill()
    except FileNotFoundError as exc:
        raise PrintError("The local printing tools aren’t installed.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise PrintError("Couldn’t complete the printer request.") from exc


def _same_network():
    signal = print_network.watch.get()
    if signal and select.select([signal[0]], [], [], 0)[0]:
        os.read(signal[0], 65536)
        if not signal[1].matches():
            raise Changed("The network changed. Try again.")
    return True


def _browse():
    """Ask the network ourselves. Avahi gets a turn only when nobody answers."""
    from core.pin.engine import mdns
    try:
        if rows := mdns.find(3, _same_network):
            return rows
    except OSError:
        pass
    with print_search.session():
        status, body = _run(["ippfind", "-T", "3", "_ipps._tcp.local.", "_ipp._tcp.local.", "--print"], 6)
    if status not in (0, 1):
        raise PrintError("Local printer discovery isn’t available.")
    return body.decode("utf-8", "replace").splitlines()


def _probe(uri):
    from core.pin.engine import ipp, job
    printer = ipp.Printer(uri, 6)
    try:
        _same_network()
        attrs = printer.ask(job.CHECK)
        _same_network()
        return attrs
    except ipp.SignIn:
        raise PrintError("That printer wants a sign-in before it answers. Ask whoever looks after it.") from None
    except ipp.Unreachable as no:
        if not no.heard:
            raise PrintError("Couldn’t reach that printer or read its settings.") from None
    except ipp.Refused:
        pass
    finally:
        printer.close()
    return _probe_with_cups(uri)


def _probe_with_cups(uri):
    status, data = _run(["ipptool", "-T", "4", "-X", uri, str(_FIELDS)], 6)
    if status:
        raise PrintError("Couldn’t reach that printer or read its settings.")
    try:
        reply = plistlib.loads(data, fmt=plistlib.FMT_XML)
        if not isinstance(reply, dict) or not isinstance(reply.get("Tests"), list):
            raise ValueError
        test, = reply["Tests"]
        if not isinstance(test, dict) or test["Successful"] is not True or test["Operation"] != "Get-Printer-Attributes":
            raise ValueError
        if not isinstance(test.get("ResponseAttributes"), list):
            raise ValueError
        header, attrs = test["ResponseAttributes"]
        if not isinstance(header, dict) or not isinstance(attrs, dict):
            raise ValueError
        return attrs
    except (TypeError, KeyError, ValueError, OverflowError, ExpatError, plistlib.InvalidFileException) as exc:
        raise PrintError("The printer returned an unreadable reply.") from exc


def _address(uri):
    """An explicit alternative when the scheduler cannot resolve a local name.

    Never change name-service settings, downgrade TLS, or persist an address
    without a separate review. The permanent queue will use this address.
    """
    u = urlsplit(uri)
    if u.scheme != "ipp" or not _DNS.fullmatch(u.hostname):
        raise PrintError("Keep the selected printer address.")
    with print_search.session():
        status, data = _run(["avahi-resolve", "-4", "-n", u.hostname], 6)
    parts = data.decode("ascii", "replace").split()
    if not status and len(parts) == 2 and parts[0].lower().removesuffix(".") == u.hostname:
        if re.fullmatch(r"[0-9.]+", parts[1]):
            direct = _endpoint(f"ipp://{parts[1]}:{u.port}{u.path}")
            if direct:
                return direct
    raise PrintError("Couldn’t confirm a local address for this printer.")


def _default(name):
    status, _ = _run(["lpoptions", "-h", "/run/cups/cups.sock", "-d", name], 5)
    if status:
        raise PrintError("The printer is set up. Choose it in Print to use it.")


def _add(api, name, uri):
    # A private queue on BrOS's engine. Never make it the system default.
    from . import print_queue
    if not print_queue.configure(api, _run, name, uri, name.rpartition("-bros-")[0].replace("-", " ")):
        raise PrintError("Couldn’t add this printer. Check your print permissions and driverless support.")


def _describe(attrs):
    label = _display(attrs.get("printer-make-and-model"), "") or _display(attrs.get("printer-name"), "Printer")
    uid = _uuid(attrs.get("printer-uuid"))
    usable = (bool(uid) and any(type(op) is int and op == 2 for op in _many(attrs.get("operations-supported")))
              and any(version in ("2.0", "2.1", "2.2") for version in _many(attrs.get("ipp-versions-supported")))
              and any(fmt in ("image/pwg-raster", "application/pdf", "image/urf")
                      for fmt in _many(attrs.get("document-format-supported"))))
    state = _reason(attrs.get("printer-state-reasons"))
    if not usable:
        state = "Can’t set up automatically"
    elif not state and attrs.get("printer-is-accepting-jobs") is not True:
        state = "Not accepting jobs"
    elif not state:
        status = attrs.get("printer-state")
        state = {3: "Ready", 4: "Printing", 5: "Stopped"}.get(status, "State unknown") if type(status) is int else "State unknown"
    return _Printer(uid, label, state, usable)


@dataclass(frozen=True)
class _Checked:
    source: str
    uri: str
    printer: _Printer
    deadline: float

    @property
    def fixed_address(self):
        return not _DNS.fullmatch(urlsplit(self.uri).hostname)


class PrinterSetup:
    """Attach to the same local scheduler as PrintDesk. UI tokens never contain addresses."""

    def __init__(self, connection, *, browse=_browse, probe=_probe, add=None, clock=time.monotonic, first=None):
        self._connection = connection
        self._first = first
        self._browse, self._probe = browse, probe
        self._add = add or partial(_add, connection)
        self._now = clock
        self.discard()

    def discard(self):
        self._offers = {}
        self._checked = {}
        self._pending = None

    def _offer(self, uri):
        label = urlsplit(uri).hostname
        token = secrets.token_hex(16)
        self._offers[token] = (uri, self._now() + 120)
        return Offer(token, label, uri.startswith("ipps:"))

    def find(self):
        self.discard()
        rows = {}
        for line in self._browse():
            uri = _endpoint(line)
            if uri and uri not in rows:
                rows[uri] = self._offer(uri)
                if len(rows) == 64:
                    break
        return tuple(rows.values())

    def by_address(self, text):
        self._pending = None
        uri = _endpoint(text, loopback=True)
        if not uri:
            raise PrintError("Choose a local IPP or IPPS printer address.")
        return self._offer(uri)

    def _matching(self, choice):
        queues = _call(self._connection.getPrinters)
        printer = choice.printer
        addresses = {choice.source, choice.uri}
        if printer.uuid:
            for other in self._checked.values():
                if other.printer.uuid == printer.uuid and self._now() < other.deadline:
                    addresses.update((other.source, other.uri))
        # A server can publish both IPP and IPPS for the same queue. Refuse a
        # second local queue even if this is the first protocol checked today.
        # Never send a request using the other protocol.
        resources = {link.split("://", 1)[1] for link in addresses}
        matches = []
        for name, data in queues.items():
            raw = data.get("device-uri")
            if not isinstance(raw, str):
                raise PrintError("Couldn’t verify your existing printers.")
            normalized = _endpoint(raw, loopback=True)
            same = normalized and normalized.split("://", 1)[1] in resources
            if not same and printer.uuid:
                from .print_discovery import key
                same = name.endswith("-bros-" + key(printer.uuid))
            if not same and raw.startswith("dnssd:") and printer.uuid:
                try:
                    fields = parse_qs(raw.partition("?")[2], max_num_fields=16)
                except ValueError as exc:
                    raise PrintError("Couldn’t verify your existing printers.") from exc
                same = any(_uuid(i) == printer.uuid for k, ids in fields.items() if k.lower() == "uuid" for i in ids)
            if same:
                if not _safe_queue(name):
                    raise PrintError("This printer is already configured.")
                matches.append(name)
        return tuple(sorted(matches)), queues

    def check(self, token, *, use_address=False):
        self._pending = None
        self._checked = {k: v for k, v in self._checked.items() if self._now() < v.deadline}
        offer = self._offers.get(token)
        if not offer or self._now() >= offer[1]:
            raise Changed("Find the printer again.")
        if type(use_address) is not bool:
            raise PrintError("Choose a printer address first.")
        source = offer[0]
        uri = _address(source) if use_address else source
        printer = _describe(self._probe(uri))
        item = _Checked(source, uri, printer, self._now() + 60)
        matches, _ = self._matching(item)
        checked = secrets.token_hex(16)
        self._checked[checked] = item
        return Check(checked, printer.name, printer.state, matches,
                     printer.driverless and not matches, item.fixed_address)

    def first(self, queues):
        return bool(self._first and not queues and not _call(self._connection.getDefault))

    def preview(self, token):
        self._pending = None
        checked = self._checked.get(token)
        if not checked or self._now() >= checked.deadline:
            raise Changed("Check this printer again.")
        printer = checked.printer
        matches, queues = self._matching(checked)
        if not printer.driverless or matches:
            raise Changed("Choose an existing queue or check driverless support.")
        # lpadmin can change an existing queue. Mint a fresh name and check
        # again immediately before creation, including case-only collisions.
        from .print_discovery import key
        base = re.sub("[^a-zA-Z0-9]+", "-", printer.name).strip("-")[:40] or "Printer"
        name = base + "-bros-" + key(printer.uuid)
        if any(n.casefold() == name.casefold() for n in queues):
            raise Changed("That queue name is already in use.")
        view = Add(secrets.token_hex(16), printer.name, name, checked.uri.startswith("ipps:"),
                   checked.fixed_address, changes_default=self.first(queues))
        self._pending = (view, checked)
        return view

    def confirm(self, token):
        pending, self._pending = self._pending, None
        if not pending or pending[0].token != token or self._now() >= pending[1].deadline:
            raise Changed("Review the printer before adding it.")
        view, item = pending
        uri, printer = item.uri, item.printer
        if item.source != uri and _address(item.source) != uri:
            raise Changed("The printer’s address changed. Check it again.")
        current = _describe(self._probe(uri))
        matches, queues = self._matching(item)
        if (not current.driverless or current.uuid != printer.uuid or current.name != printer.name
                or matches or any(n.casefold() == view.name.casefold() for n in queues)
                or self._now() >= item.deadline):
            raise Changed("The printer or queue changed. Check it again.")
        if self.first(queues) != view.changes_default:
            raise Changed("Your default printer changed. Check it again.")
        self._add(view.name, uri)
        return _readback(self._verify_added, view, uri)

    def _verify_added(self, view, uri):
        queues = _call(self._connection.getPrinters)
        info = queues.get(view.name) if isinstance(queues, dict) else None
        if not isinstance(info, dict):
            raise PrintError("Check for the new queue before trying again. It may already exist.")
        address = info.get("device-uri")
        if (not isinstance(address, str) or _endpoint(address.removeprefix("bros"), loopback=True) != uri
                or info.get("printer-is-shared") is not False or info.get("printer-state") not in (3, 4)):
            raise PrintError("Check the new queue before trying again. It may already exist.")
        flags = _call(self._connection.getPrinterAttributes, view.name,
                      requested_attributes=["printer-is-accepting-jobs", "printer-uuid"])
        if (not isinstance(flags, dict) or not flags.get("printer-uuid")
                or flags.get("printer-is-accepting-jobs") is not True):
            raise PrintError("Check the new queue. It isn’t accepting jobs yet.")
        if view.changes_default and len(queues) == 1 and not _call(self._connection.getDefault):
            self._first(view.name)
        return view.name


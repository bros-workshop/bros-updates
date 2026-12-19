"""One bounded discovery pass. Automatic USB setup never browses the network."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlsplit

from . import print_network, printer_setup as setup
from .printing import PrintError, _call


def find(active):
    """Hardware’s Find printer returns offers for the current connection only."""
    link = print_network.current(manual=True)
    if not link or not active():
        return []
    with print_network.watching(link):
        rows = setup._browse()
    return rows if active() and link.matches() else []


def _usb(directory=Path("/var/ipp-usb/dev"), table=Path("/proc/net/tcp")):
    """Only probe the bridge's assigned ports with a live root-owned loopback listener."""
    try:
        ports = {int(row[1][9:], 16) for line in table.read_text().splitlines()[1:]
                 if len(row := line.split()) >= 8 and row[1].startswith("0100007F:")
                 and row[3] == "0A" and row[7] == "0"}
        for state in directory.glob("*.state"):
            if state.is_symlink() or state.stat().st_uid or state.stat().st_size > 16384:
                continue
            match = re.search(rb"(?m)^\s*http-port\s*=\s*(\d{5})\s*$", state.read_bytes())
            if match and 60000 <= (port := int(match[1])) <= 65535 and port in ports:
                yield f"ipp://127.0.0.1:{port}/ipp/print"
    except (OSError, ValueError):
        return


def key(uid):
    return sha256(bytes.fromhex(uid)).hexdigest()[:24]


def sights(usb, network, probe, deadline, active=lambda: True):
    """Group by IPP identity, never a model, label, port or changing IP address."""
    groups = defaultdict(list)
    for local, entries in ((True, usb), (False, network)):
        for raw in dict.fromkeys(entries):
            if monotonic() >= deadline or not active():
                break
            uri = setup._endpoint(raw, loopback=local)
            if not uri or local and urlsplit(uri).hostname != "127.0.0.1":
                continue
            try:
                attrs = probe(uri)
                printer = setup._describe(attrs)
            except PrintError:
                continue
            if printer.driverless:
                groups[printer.uuid].append((0 if local else 1 if uri.startswith("ipps:") else 2,
                                             uri, printer, attrs))
    return groups


def reconcile(wizard, groups, apply, active):
    """Only move a BrOS queue with the same identity. Never touch a manual destination."""
    for uid, choices in groups.items():
        if not active():
            return
        rank, uri, printer, attrs = min(choices, key=lambda row: row[:2])
        if len({row[2].name for row in choices}) != 1:
            continue
        try:
            checked = setup._Checked(uri, uri, printer, monotonic() + 60)
            matches, queues = wizard._matching(checked)
            suffix = "-bros-" + key(uid)
            owned = [name for name in queues if name.endswith(suffix)]
            if len(owned) > 1 or set(matches) - set(owned):
                continue
            if owned:
                name, = owned
                old = queues[name]
                previous = old.get("device-uri", "")
                if not previous.startswith(("brosipp:", "brosipps:")):
                    continue
                previous = previous[4:]
                if (previous == uri or old.get("printer-is-shared") is not False
                        or not setup._endpoint(previous, loopback=True)
                        or previous.startswith("ipps:") and rank == 2):
                    continue
            else:
                base = re.sub("[^a-zA-Z0-9]+", "-", printer.name).strip("-")[:40] or "Printer"
                name = base + suffix
                if any(n.casefold() == name.casefold() for n in queues):
                    continue
            if not active():
                return
            latest = setup._describe(wizard._probe(uri))
            if (latest.driverless and latest.uuid == uid and latest.name == printer.name
                    and _call(wizard._connection.getPrinters) == queues and active()):
                first = wizard.first(queues)
                if not active():
                    return
                apply(name, uri, bool(owned), attrs)
                if first and active():
                    current = _call(wizard._connection.getPrinters)
                    if (set(current) == {name} and current[name].get("device-uri") == "bros" + uri
                            and not _call(wizard._connection.getDefault)):
                        wizard._first(name)
        except PrintError:
            continue


def _configure(name, uri, moving, attrs):
    # Generate the Everywhere PPD without enabling the new queue. Only accept
    # jobs after the identity-checking transport is attached. Never resume an
    # existing queue that the user may have paused.
    command = ["lpadmin", "-h", "/run/cups/cups.sock", "-p", name]
    if not moving:
        status, _ = setup._run(command + ["-v", uri, "-m", "everywhere", "-o",
                                          "printer-is-shared=false", "-D", setup._describe(attrs).name], 10)
        if status:
            raise PrintError("Couldn’t set up the printer.")
    status, _ = setup._run(command + ["-v", "bros" + uri] + ([] if moving else ["-E"]), 5)
    if status:
        raise PrintError("Couldn’t reconnect this printer.")


def refresh(wizard, active, *, network=None):
    """Always check USB. A network search needs consent or an explicit press."""
    if not active():
        return
    deadline = monotonic() + 10

    def valid():
        return (monotonic() < deadline and active()
                and (network is None or (network.manual or network.trusted) and network.matches()))

    with print_network.watching(network):
        entries = []
        if network and valid():
            try:
                entries = setup._browse()
            except PrintError:
                pass
        groups = sights(_usb(), entries, wizard._probe, deadline, valid)
        reconcile(wizard, groups, _configure, valid)
        return groups if valid() else {}

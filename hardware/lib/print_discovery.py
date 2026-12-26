"""One bounded discovery pass. Automatic USB setup never browses the network."""
from collections import defaultdict
from functools import partial
from hashlib import sha256
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlsplit

from . import print_network, print_queue, printer_setup as setup
from .printing import PrintError, _call


def find(active):
    """Hardware’s Find printer returns offers for the current connection only."""
    link = print_network.current(manual=True)
    if not link or not active():
        return []
    with print_network.watching(link):
        rows = setup._browse()
    return rows if active() and link.matches() else []


# The bridge listens on every address and drops callers from elsewhere. Its unit lets nobody else in either.
LISTENS = {"0100007F", "0" * 8, "0" * 32}


def _usb(directory=Path("/var/ipp-usb/dev"), tables=(Path("/proc/net/tcp"), Path("/proc/net/tcp6"))):
    """Only probe the bridge's assigned ports with a live root-owned listener that loopback reaches."""
    try:
        ports = set()
        for table in tables:
            for line in table.read_text().splitlines()[1:] if table.is_file() else ():
                row = line.split()
                address, _, port = row[1].partition(":") if len(row) >= 8 else ("", "", "")
                if address in LISTENS and row[3] == "0A" and row[7] == "0":
                    ports.add(int(port, 16))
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
    """Only move a BrOS queue with the same identity. Never touch a manual destination.

    A printer that stops answering leaves groups, so it counts as not found yet.
    """
    for uid, choices in list(groups.items()):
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
                # CUPS starts a job over when its queue changes, so a busy queue moves to the engine another time.
                stay = previous == uri and (old.get("printer-state") == 4 or print_queue.current(wizard._connection, name))
                if (stay or old.get("printer-is-shared") is not False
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
            del groups[uid]


def _configure(api, name, uri, moving, attrs):
    if not print_queue.configure(api, setup._run, name, uri, setup._describe(attrs).name, moving):
        raise PrintError("Couldn’t reconnect this printer." if moving else "Couldn’t set up the printer.")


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
        reconcile(wizard, groups, partial(_configure, wizard._connection), valid)
        return groups if valid() else {}

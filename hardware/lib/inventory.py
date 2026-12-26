"""Read-only equipment shared by Hardware and local answers.

Only reread on request or after a change signal. This is not a discovery loop.
The small handles below are for browsing during this session. Mutating operations
use a fresh receipt from the owning service and never take these handles as proof.
"""

from dataclasses import dataclass, replace
from hashlib import blake2s
import re
import secrets
import unicodedata


@dataclass(frozen=True)
class Device:
    handle: str
    kind: str
    name: str
    state: str
    facts: tuple[str, ...] = ()
    destination: str | None = None
    built_in: bool = False
    active: bool = False
    attention: bool = False
    recent: bool = False
    attached: bool | None = True


def _object(value):
    return value if isinstance(value, dict) else {}


def _objects(value):
    return (v for v in value if isinstance(v, dict)) if isinstance(value, list) else ()


def _number(value, minimum, maximum):
    return type(value) in (float, int) and minimum <= value <= maximum


def _percent(value):
    return f"{value:.0f}%" if _number(value, 0, 100) else ""


_ADDRESS = re.compile(r"(?i)(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}")


def _display(value, default):
    """External device labels are plain text. Never turn a Bluetooth address into a name."""
    if not isinstance(value, str) or _ADDRESS.search(value):
        return default
    cleaned = "".join(c for c in value if unicodedata.category(c)[0] != "C")
    return " ".join(cleaned.split())[:96] or default


class Inventory:
    """One open inventory. Refresh replaces even an empty list, so unplugged equipment goes away."""

    def __init__(self):
        self._key = secrets.token_bytes(32)
        self._present = None
        self.drives = {}  # handle: kernel name

    def _item(self, kind, token, name, state, *facts, **flags):
        handle = blake2s(f"{kind}/{token}".encode(), key=self._key, digest_size=12).hexdigest()
        return Device(handle, kind, name, state, tuple(x for x in facts if x), **flags)

    def refresh(self, *, system=None, equipment=(), bluetooth=None, audio=None, queues=(), docks=(), dock_names=None):
        """Use only fresh owner snapshots. No IPC, settings writes, scans or background work."""
        # A wireless controller or keyboard is one thing: its input row, with what Bluetooth knows about it.
        inputs, linked = {d.address for d in equipment if d.address}, {}
        rows = [*self._system(_object(system)), *self._bluetooth(_object(bluetooth), inputs, linked),
                *self._audio(_object(audio))]
        self.drives = {}
        for d in equipment:
            wireless = d.address in linked
            rows.append(self._item(d.kind, d.path, d.name, "Connected" if wireless else d.state,
                                   *d.facts, linked.get(d.address, ""), built_in=d.built_in,
                                   attention=d.attention, active=d.active or wireless,
                                   destination=d.destination or ("bluetooth" if wireless else None)))
            if d.block:
                self.drives[rows[-1].handle] = d.block
        for q in queues:
            # An installed queue is not proof that a physical printer is online.
            jobs = len(q.jobs)
            label = re.sub(r"-bros-[a-f0-9]{24}$", "", q.name)
            rows.append(self._item("printer", q.name, _display(label, "Printer"), q.state,
                                   q.reason, "1 job" if jobs == 1 else f"{jobs} jobs" if jobs else "",
                                   destination="printing", active=bool(jobs), attached=None,
                                   attention=bool(q.reason) or q.accepting is False or q.state == "Stopped"))
        for dock in docks:
            rows.append(self._item("dock", dock.dock, _display(_object(dock_names).get(dock.dock), "Dock"),
                                   "Connected", destination="dock", active=True))
        # Do not merge devices with the same display name or guess which is meant.
        present, seen = set(), {}
        for row in rows:
            seen[row.handle] = seen.get(row.handle, 0) + 1
        result = []
        for index, row in enumerate(rows):
            if seen[row.handle] > 1:
                row = replace(row, handle=f"{row.handle}-{index}", destination=None, attention=True,
                              facts=(*row.facts, "More than one device matches"))
            if row.attached is True:
                present.add(row.handle)
            if self._present is not None and row.handle in present and row.handle not in self._present:
                row = replace(row, recent=True)
            result.append(row)
        self._present = present
        return tuple(sorted(result, key=lambda d: (not d.attention, not d.recent, not d.active, d.built_in,
                                                   d.kind, d.name.casefold())))

    def _system(self, report):
        for m in _objects(report.get("monitors")):
            conn = _display(m.get("connector"), "")
            active = m.get("active")
            mode = _display(m.get("preferred_mode"), "")
            hz = m.get("refresh_hz")
            state = "Active" if active is True else "Inactive" if active is False else "Connected"
            yield self._item("display", (m.get("card"), conn), _display(m.get("name"), conn or "Display"),
                             state, f"Preferred {mode}" if mode else "",
                             f"{hz:g} Hz" if active is True and _number(hz, 1, 2000) else "",
                             "DisplayLink" if m.get("displaylink") is True else "",
                             destination="displays" if conn else None, built_in=m.get("internal") is True,
                             active=active is True)
        for gpu in _objects(report.get("gpus")):
            driver = _display(gpu.get("driver"), "")
            vendor = _display(gpu.get("vendor"), "")
            label = vendor.upper() + " graphics" if vendor not in ("", "unknown") else "Graphics adapter"
            yield self._item("graphics", gpu.get("card"), label, "Detected", driver, built_in=True)
        cpu = _object(report.get("cpu"))
        if cpu:
            threads = cpu.get("threads")
            yield self._item("processor", "cpu", _display(cpu.get("model"), "Processor"), "Detected",
                             f"{threads} threads" if type(threads) is int and threads > 0 else "", built_in=True)
        memory = _object(report.get("memory")).get("total_mib")
        if _number(memory, 1, 2 ** 40):
            yield self._item("memory", "ram", "Memory", f"{memory / 1024:.1f} GiB usable", built_in=True)

    def _audio(self, state):
        defaults = _object(state.get("default"))
        for d in _objects(state.get("devices")):
            kind, identity = d.get("kind"), d.get("name")
            if kind not in ("output", "input") or not isinstance(identity, str) or not identity:
                continue
            label = "Audio output" if kind == "output" else "Audio input"
            # The configured route can differ from the one the mixer reports as effective.
            route = _object(defaults.get(kind))
            active = identity == route.get("effective")
            mute = d.get("mute")
            yield self._item(kind, identity, _display(d.get("label"), label),
                             "Default output" if active and kind == "output" else "Default input" if active else "Available",
                             "Muted" if mute is True else "Unmuted" if mute is False else "",
                             _percent(d.get("volume")), destination="mixer", active=active,
                             built_in=d.get("bus") in ("pci", "platform"))

    def _bluetooth(self, state, inputs, linked):
        adapter = _object(state.get("adapter"))
        if not adapter and state.get("service") != "unavailable":
            return
        powered = adapter.get("powered")
        if state.get("service") == "unavailable":
            status, powered = "Service unavailable", None
        elif adapter.get("blocked") == "hard":
            status, powered = "Off at the hardware switch", False
        else:
            status = "Radio on" if powered is True else "Radio off" if powered is False else "Radio state unknown"
        yield self._item("bluetooth", "radio", "Bluetooth", status, destination="bluetooth", attached=True if adapter else None,
                         attention=powered is None or adapter.get("blocked") == "hard", built_in=True)
        for d in _objects(state.get("devices")):
            # A nearby scan result is neither paired nor attached. Never show it in this list.
            connected = powered is True and d.get("connected") is True
            paired = d.get("paired") is True or d.get("group") == "remembered"
            if not connected and not paired:
                continue
            label = _display(d.get("name"), "Bluetooth device") if d.get("name_known") is not False else "Bluetooth device"
            battery = _percent(d.get("battery")) if connected else ""
            status = "Connected" if connected else "Paired, disconnected" if (
                powered is False or d.get("connected") is False) else "Paired, status unknown"
            identity = d.get("address")
            battery = f"Battery {battery}" if battery else ""
            if connected and isinstance(identity, str) and identity.lower() in inputs:
                linked[identity.lower()] = battery
                continue
            yield self._item("accessory", identity, label, status, battery, destination="bluetooth" if identity else None,
                             active=connected, attached=True if connected else (
                                 False if powered is False or d.get("connected") is False else None))

"""A place is one numbered workspace on a recognized display. Pure data, no desktop access."""
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import re


_DISPLAY = re.compile(r"v1:(?:unit|port):[0-9a-f]{32}")
_PORT = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,47}")
_BUILT_IN = re.compile(r"^(eDP|LVDS|DSI)-")
_EMPTY = {"", "unknown", "none", "null", "n/a", "default", "unspecified"}


@dataclass(frozen=True, order=True)
class Placement:
    workspace: int
    display: str

    def __post_init__(self):
        if (type(self.workspace) is not int or not 0 < self.workspace < 2**31
                or type(self.display) is not str or not _DISPLAY.fullmatch(self.display)):
            raise ValueError("Invalid workspace or display")

    def record(self):
        return {"workspace": self.workspace, "display": self.display}

    @classmethod
    def parse(cls, row):
        if type(row) is not dict or row.keys() != {"workspace", "display"}:
            raise ValueError("Invalid place")
        return cls(**row)


@dataclass(frozen=True)
class Display:
    """Live labels and ports stay out of saved placements."""
    key: str
    port: str
    label: str

    @property
    def internal(self):
        return bool(_BUILT_IN.match(self.port))

    @property
    def by_port(self):
        return self.key.startswith("v1:port:")


def _text(s):
    if type(s) is not str or len(s) > 160 or not s.isprintable():
        return ""
    clean = " ".join(s.split())
    return "" if clean.casefold() in _EMPTY else clean


def displays(monitors):
    """Identify enabled, independent outputs from Hyprland's monitors reply.

    A unique serial follows the panel between ports. A missing, generic or
    repeated serial binds this model to this port. Never use monitor order,
    compositor IDs, a description (may contain a serial) or screen geometry.
    """
    found = {}
    for row in monitors:
        if type(row) is not dict:
            raise ValueError("Invalid display")
        if row.get("disabled") or row.get("mirrorOf") not in (None, "", "none"):
            continue
        port = _text(row.get("name"))
        if not _PORT.fullmatch(port) or port in found:
            raise ValueError("Ambiguous display port")
        make, model, serial = (_text(row.get(k)) for k in ("make", "model", "serial"))
        if re.fullmatch(r"(?i)(?:0x)?(?:0+|f+)|12345678(?:9(?:0)?)?", serial):
            serial = ""
        if not model and not serial and not _BUILT_IN.match(port):
            continue
        label = model or make or port
        if make and not label.casefold().startswith(make.casefold()):
            label = make + " " + label
        found[port] = (label, (make.casefold(), model.casefold(), serial.casefold()))

    counts = Counter(identity for _, identity in found.values())
    result = []
    for port, (label, identity) in found.items():
        portable = bool(identity[-1]) and counts[identity] == 1
        parts = identity if portable else (*identity[:2], port)
        digest = hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()[:32]
        key = ("v1:unit:" if portable else "v1:port:") + digest
        result.append(Display(key, port, label))
    return tuple(result)


def placements(screens, workspaces):
    """Join only by a live connector. Ignore special workspaces and detached screens."""
    ports = {screen.port: screen.key for screen in screens}
    seen = set()
    result = []
    for row in workspaces:
        if type(row) is not dict or type(row.get("id")) is not int:
            raise ValueError("Invalid workspace")
        number = row["id"]
        if number <= 0:
            continue
        if number in seen:
            raise ValueError("Ambiguous workspace")
        seen.add(number)
        if row.get("monitor") in ports:
            result.append(Placement(number, ports[row["monitor"]]))
    return tuple(sorted(result))

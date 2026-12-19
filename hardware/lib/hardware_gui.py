"""Small local GUI adapter. No authority comes from a device or job label."""

from dataclasses import fields

from .actions import Port
from .action_types import (
    Approve, BindingChange, ButtonState, Cancel, Capture, Card, CheckedPrinter, Choice,
    Close, DockChange, DockState, Operation, Pick, PrintChange, PrinterChange, Proof,
    Read, Recovery, Reject, Reply, Review, Setup, Status,
)
from .buttons import Action, Control
from .inventory import Device
from .printing import Job, Queue, State


_RECORDS = (Reply, Review, Choice, Card, Device, ButtonState, DockState, Setup, Job, Queue,
            BindingChange, Capture, DockChange, PrintChange, PrinterChange, CheckedPrinter)


def _wire(value):
    if type(value) in (Control, State):
        return value.name.lower()
    if type(value) in (Operation, Proof, Status, Recovery, Action):
        return value.value
    if type(value) in _RECORDS:
        return {field.name: _wire(getattr(value, field.name)) for field in fields(value)}
    if type(value) is tuple:
        return [_wire(item) for item in value]
    if value is None or type(value) in (str, int, bool, float):
        return value
    raise TypeError("Unsupported local reply field.")


def payload(answer: Reply) -> dict:
    """For the authenticated local GUI only. Never serialize a private owner object."""
    if type(answer) is not Reply:
        raise TypeError("Expected a Hardware reply.")
    return _wire(answer)


class HardwareGUI:
    def __init__(self, port: Port):
        self._port = port
        self._last: Reply | None = None

    def send(self, message: dict) -> Reply:
        request = Reject()
        if (type(message) is dict and len(message) <= 4
                and all(type(k) is str for k in message) and type(message.get("op")) is str):
            op = message["op"]
            if len(message) == 1 and op in ("read", "discard", "leave"):
                request = {"read": Read, "discard": Cancel, "leave": Close}[op]()
            elif op == "select" and set(message) == {"op", "choice"}:
                request = Pick(message["choice"])
            elif op == "accept" and set(message) == {"op", "review"}:
                request = Approve(message["review"])
            elif op == "dock" and set(message) == {"op", "card", "screen", "speakers"}:
                request = self._dock(message)
        self._last = self._port.send(request)
        return self._last

    def _dock(self, message: dict):
        card, screen, speakers = message["card"], message["screen"], message["speakers"]
        if (not self._last or type(card) is not str or type(screen) is not bool
                or type(speakers) is not bool):
            return Reject()
        if not screen and not speakers:
            # Withdraw the prior review while keeping the two choices editable.
            return Read()
        choices = [item for item in self._last.choices
                   if item.op is Operation.REMEMBER and item.device == card
                   and (item.screen, item.speakers) == (screen, speakers)]
        return Pick(choices[0].key) if len(choices) == 1 else Reject()

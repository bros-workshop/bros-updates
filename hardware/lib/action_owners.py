"""Server-side projections for Hardware actions. No dispatch by command text.

This module retains private observations and revocable owner receipts behind
a single worker. Only values from action_types are exposed to a front end.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
import re
import sqlite3

from . import buttons, docks, equipment, inventory, printer_setup, printing
from .action_types import (
    BindingChange, ButtonState, Capture, Card, CheckedPrinter, Choice, DockChange,
    DockState, Effect, Operation as Op, PrintChange, PrinterChange, Proof, Setup, Status,
    nonce,
)


@dataclass(frozen=True, repr=False)
class Ticket:
    choice: Choice
    prepare: Callable[[], "Proposal | None"]


@dataclass(frozen=True, repr=False)
class Outcome:
    """For a follow-up, supply choices instead of refreshing other owners."""

    status: Status = Status.VERIFIED
    job: int | None = None
    checked: CheckedPrinter | None = None
    follow_up: tuple[Ticket, ...] | None = None
    expires: float | None = None


@dataclass(frozen=True, repr=False)
class Proposal:
    effect: Effect
    check: Proof | None
    finish: Callable[[], Outcome]
    expires: float | None = None


@dataclass(frozen=True, repr=False)
class Scan:
    cards: tuple[Card, ...]
    tickets: tuple[Ticket, ...]
    incomplete: tuple[str, ...]


# Only explicit local aliases go to both consumers. Do not substitute a path,
# a device key, a queue's URI or a discovery record for a missing display name.
Label = Callable[[str, str], str | None]


def _label(value: str | None, fallback: str) -> str:
    if (type(value) is str and 0 < len(value) <= 64 and value.isprintable()
            and value == value.strip() and re.fullmatch(r"[\w ()'’+\-]+", value)
            and not re.search(r"[\da-fA-F]{12,}", value)):
        return inventory._display(value, fallback)
    return fallback


def _handle(book: inventory.Inventory, kind: str, token: str) -> str:
    # Use the inventory's own keyed handle. Duplicate rows get suffixed and
    # lose their destinations in refresh(), so neither is joined by mistake.
    return book._item(kind, token, "", "").handle


_MOUSE_ACTIONS = (buttons.Action.MUTE, buttons.Action.QUIETER, buttons.Action.LOUDER,
                  buttons.Action.DEFAULT)


@dataclass(frozen=True, repr=False)
class _Connected:
    generation: str
    endpoint: buttons.Endpoint
    handle: str
    name: str


@dataclass(frozen=True, repr=False)
class _Undo:
    target: _Connected
    change: BindingChange
    token: str
    expires: float


class InputActions:
    """The trusted seat supplies the same snapshot it gives Bindings."""

    def __init__(self, owner: buttons.Bindings, seat: Callable[[], buttons.Seat],
                 clock: Callable[[], float]):
        self.owner, self.seat, self.clock = owner, seat, clock
        self.undo: _Undo | None = None
        self.listening: tuple[_Connected, buttons.Listening] | None = None

    def discard(self):
        self.listening = None
        self.owner.cancel()

    def invalidate(self):
        self.undo = self.listening = None
        self.owner.changed()

    def _check(self, target: _Connected):
        seat = self.seat()
        if (seat.active is not True or target.generation != seat.generation
                or target.endpoint not in seat.devices):
            raise buttons.Unavailable()

    @staticmethod
    def _state(control: buttons.Control, selected: buttons.Selection) -> ButtonState:
        if selected.control != control.value:
            raise buttons.Unavailable()
        return ButtonState(control, _label(selected.original, "Device default"),
                           _label(selected.current, "Device action"))

    def _select(self, target: _Connected, control: buttons.Control) -> buttons.Selection:
        self._check(target)
        selection = self.owner.select(target.endpoint.connection, control)
        self._check(target)
        return selection

    def _assignments(self, target: _Connected, state: ButtonState,
                     selected: buttons.Selection) -> tuple[Ticket, ...]:
        return tuple(
            Ticket(Choice(Op.ASSIGN, target.handle, target.name, state.control, action),
                   partial(self._prepare, target, state, action))
            for action in _MOUSE_ACTIONS if action in selected.actions
        )

    def options(self, target: _Connected) -> tuple[tuple[ButtonState, ...], tuple[Ticket, ...]]:
        states, tickets = [], []
        if self.undo and self.clock() >= self.undo.expires:
            self.undo = None
        for control in buttons.MOUSE:
            try:
                selected = self._select(target, control)
            except buttons.Unavailable:
                continue
            state = self._state(control, selected)
            states.append(state)
            tickets.extend(self._assignments(target, state, selected))
            if (self.undo and self.undo.target == target
                    and self.undo.change.before.control is control
                    and state.current == self.undo.change.after):
                tickets.append(Ticket(Choice(Op.UNDO, target.handle, target.name, control),
                                      partial(self._undo_review, self.undo)))
        self.owner.cancel()
        if states:
            controls = tuple(state.control for state in states)
            tickets.append(Ticket(Choice(Op.LISTEN, target.handle, target.name),
                                  partial(self._listen_review, target, controls)))
        return tuple(states), tuple(tickets)

    def _prepare(self, target: _Connected, expected: ButtonState, action: buttons.Action):
        selected = self._select(target, expected.control)
        if self._state(expected.control, selected) != expected:
            raise buttons.Unavailable()
        draft = self.owner.preview(selected.token, action)
        if not draft.changed:
            return None
        change = BindingChange(expected, _label(draft.proposed, "Device default"), draft.location)

        def apply():
            self._check(target)
            before = self.clock()
            token = self.owner.apply(draft.token)
            self.undo = _Undo(target, change, token, before + 60)
            return Outcome()

        return Proposal(change, Proof.STORED, apply)

    def _undo_review(self, undo: _Undo) -> Proposal:
        if self.undo is not undo or self.clock() >= undo.expires:
            raise buttons.Unavailable()
        old = undo.change.before
        state = self._state(old.control, self._select(undo.target, old.control))
        if state.current != undo.change.after:
            raise buttons.Unavailable()
        change = BindingChange(state, old.current, undo.change.location)

        def restore():
            self._check(undo.target)
            self.undo = None
            self.owner.undo(undo.token)
            return Outcome()

        return Proposal(change, Proof.STORED, restore, undo.expires)

    def _listen_review(self, target: _Connected, controls: tuple[buttons.Control, ...]) -> Proposal:
        self._check(target)

        def listen():
            self._check(target)
            request = self.owner.listen(target.endpoint.connection)
            if set(request.controls) != set(controls):
                self.discard()
                raise buttons.Unavailable()
            self.listening = (target, request)
            return Outcome(Status.LISTENING, follow_up=(), expires=request.deadline)

        return Proposal(Capture(controls, 8), None, listen)

    def captured(self, selection: buttons.Selection) -> tuple[Ticket, ...]:
        """Called only by the trusted Bindings.trigger consumer, never a client."""
        waiting, self.listening = self.listening, None
        if not waiting:
            raise buttons.Unavailable()
        target, request = waiting
        self._check(target)
        if type(selection) is not buttons.Selection or selection.device != request.name:
            raise buttons.Unavailable()
        control = next((c for c in request.controls if c.value == selection.control), None)
        if control is None or self.clock() >= request.deadline:
            raise buttons.Unavailable()
        # Verify that this is the owner's live selection. No write is possible.
        self.owner.preview(selection.token, buttons.Action.DEFAULT)
        state = self._state(control, selection)
        self.owner.cancel()
        return self._assignments(target, state, selection)


class DockActions:
    def __init__(self, owner: docks.DockSetups, attached: Callable[[], tuple[docks.Snapshot, ...]],
                 label: Label):
        self.owner, self.attached, self.label = owner, attached, label

    def _view(self, rule: docks.Rule | None) -> Setup | None:
        if not rule:
            return None
        panel = rule.screen
        return Setup(_label(self.label("display", panel.monitor), "Display") if panel else None,
                     panel.workspaces if panel else (),
                     _label(self.label("output", rule.speaker), "Speakers") if rule.speaker else None,
                     rule.enabled)

    def _review(self, choice: Choice, seen: docks.Snapshot, saved: docks.Rule | None) -> Proposal | None:
        if tuple(d for d in self.attached() if d.dock == seen.dock) != (seen,):
            raise docks.ReviewRequired()
        draft = self.owner.preview(seen.dock, screen=choice.screen, speakers=choice.speakers,
                                   change=choice.op.value.rsplit(".", 1)[-1])
        if (draft.previous != saved
                or tuple(d for d in self.attached() if d.dock == seen.dock) != (seen,)):
            raise docks.ReviewRequired()
        if draft.previous == draft.proposed:
            return None
        effect = DockChange(self._view(draft.previous), self._view(draft.proposed))

        def save():
            # Enable, disable and delete are saved-rule changes. The in-person
            # receipt here is also scoped to the attachment it was opened on.
            if tuple(d for d in self.attached() if d.dock == seen.dock) != (seen,):
                raise docks.ReviewRequired()
            stored = self.owner.confirm(draft.token)
            if stored != draft.proposed or self.owner.saved(seen.dock) != stored:
                return Outcome(Status.UNVERIFIED)
            return Outcome()

        return Proposal(effect, Proof.RULE, save)

    def options(self, device: inventory.Device, seen: docks.Snapshot) -> tuple[DockState, tuple[Ticket, ...]]:
        saved = self.owner.saved(seen.dock)
        current = self._view(docks.Rule(seen.dock, seen.screen, seen.speaker))
        tickets = []
        # Never show two different destinations as the same choice. Include
        # an unavailable saved target when reviewing what will be replaced.
        panels, outputs = set(seen.monitors), set(seen.outputs)
        if saved and saved.screen:
            panels.add(saved.screen.monitor)
        if saved and saved.speaker:
            outputs.add(saved.speaker)
        panel_names = Counter(_label(self.label("display", key), "Display").casefold() for key in panels)
        output_names = Counter(_label(self.label("output", key), "Speakers").casefold() for key in outputs)
        for screen, speakers in ((True, False), (False, True), (True, True)):
            if screen and current.display and panel_names[current.display.casefold()] > 1:
                continue
            if speakers and current.speakers and output_names[current.speakers.casefold()] > 1:
                continue
            # Ask the owning code which combinations can actually be saved.
            # Preview never grants authority and is discarded before returning.
            try:
                self.owner.preview(seen.dock, screen=screen, speakers=speakers)
            except docks.ReviewRequired:
                continue
            finally:
                self.owner.discard()
            choice = Choice(Op.REMEMBER, device.handle, device.name, screen=screen, speakers=speakers)
            tickets.append(Ticket(choice, partial(self._review, choice, seen, saved)))
        if saved:
            for operation in (Op.DISABLE if saved.enabled else Op.ENABLE, Op.DELETE):
                choice = Choice(operation, device.handle, device.name)
                tickets.append(Ticket(choice, partial(self._review, choice, seen, saved)))
        return DockState(current, self._view(saved)), tuple(tickets)


_JOB_OPS = {"hold": Op.HOLD, "release": Op.RELEASE, "cancel": Op.CANCEL_JOB}
_QUEUE_OPS = {"pause": Op.PAUSE, "resume": Op.RESUME, "test": Op.TEST}


class QueueActions:
    def __init__(self, owner: printing.PrintDesk):
        self.owner = owner

    def options(self, device: inventory.Device, observed: printing.Observation) -> tuple[Ticket, ...]:
        queue = observed.view
        tickets = []
        for action in queue.actions:
            if action in _QUEUE_OPS:
                choice = Choice(_QUEUE_OPS[action], device.handle, device.name)
                request = printing.Request(queue.name, action)
                tickets.append(Ticket(choice, partial(self._review, request, observed)))
        for job in queue.jobs:
            for action in job.actions:
                if action in _JOB_OPS:
                    choice = Choice(_JOB_OPS[action], device.handle, device.name, job=job.number)
                    request = printing.Request(queue.name, action, job.number)
                    tickets.append(Ticket(choice, partial(self._review, request, observed)))
        return tuple(tickets)

    def _review(self, request: printing.Request, observed: printing.Observation) -> Proposal:
        receipt = self.owner.preview(request, observed=observed)
        queue = observed.view
        job = queue.job(request.job)
        action = receipt.request.action
        starts = action in ("resume", "test") or (action == "release" and queue.state != "Stopped")
        effect = PrintChange(job.state if job else None, queue.state, receipt.shared,
                             receipt.all_jobs, starts, action in ("cancel", "test", "release", "resume"))

        def confirm():
            result = self.owner.confirm(receipt.token)
            return Outcome(Status.VERIFIED if result.verified else Status.UNVERIFIED, result.job)

        return Proposal(effect, Proof.SCHEDULER, confirm)


class SetupActions:
    """No automatic browse or fallback. Only a selected offer can be probed."""

    def __init__(self, owner: printer_setup.PrinterSetup, label: Label, clock: Callable[[], float]):
        self.owner, self.label, self.clock = owner, label, clock

    def find(self) -> Ticket:
        return Ticket(Choice(Op.FIND, "", "Local printers"),
                      lambda: Proposal(PrinterChange(), Proof.DISCOVERED, self._browse))

    def _browse(self) -> Outcome:
        until = self.clock() + 120
        tickets = []
        for index, offer in enumerate(self.owner.find(), 1):
            label = _label(self.label("service", offer.label), f"Printer {index}")
            handle = nonce()
            operations = [Op.CHECK]
            if not offer.encrypted and offer.label.endswith(".local"):
                operations.append(Op.CHECK_ADDRESS)
            for op in operations:
                choice = Choice(op, handle, label, encrypted=offer.encrypted)
                tickets.append(Ticket(choice, partial(self._review_check, choice, offer, until)))
        return Outcome(follow_up=tuple(tickets), expires=until)

    def _review_check(self, choice: Choice, offer: printer_setup.Offer, until: float) -> Proposal:
        resolve = choice.op is Op.CHECK_ADDRESS
        # A numeric address advertised directly is already fixed. The
        # explicit fallback is only for a plain IPP service advertised by name.
        effect = PrinterChange(offer.encrypted, resolve or not offer.label.endswith(".local"))

        def probe():
            deadline = self.clock() + 60
            checked = self.owner.check(offer.token, use_address=resolve)
            names = tuple(_label(self.label("printer", q), "Existing queue") for q in checked.queues)
            # The owner derives a queue name from this label. Suppress setup
            # when the label contains a path or other non-display data.
            model = _label(checked.model, "")
            can_add = checked.can_add and bool(model)
            state = CheckedPrinter(model or choice.subject, checked.state, offer.encrypted,
                                   checked.fixed_address, names, can_add)
            follow_up = ()
            if can_add:
                add = Choice(Op.ADD, choice.device, model, encrypted=offer.encrypted)
                follow_up = (Ticket(add, partial(self._review_add, checked, deadline)),)
            return Outcome(checked=state, follow_up=follow_up, expires=deadline)

        return Proposal(effect, Proof.PROBED, probe, until)

    def _review_add(self, checked: printer_setup.Check, deadline: float) -> Proposal:
        draft = self.owner.preview(checked.token)
        effect = PrinterChange(draft.encrypted, draft.fixed_address, draft.name, draft.shared, draft.changes_default)

        def add():
            name = self.owner.confirm(draft.token)
            return Outcome(Status.VERIFIED if name == draft.name else Status.UNVERIFIED)

        return Proposal(effect, Proof.ADDED, add, deadline)


class Sources:
    """One principal's injected owners. No defaults reach live services."""

    def __init__(self, *, label: Label, inputs: InputActions | None = None,
                 dock: DockActions | None = None, queues: QueueActions | None = None,
                 setup: SetupActions | None = None,
                 detected: Callable[[], tuple[equipment.Equipment, ...]] = tuple):
        if setup and not queues:
            raise ValueError("Setup needs the local queue owner.")
        self.label, self.detected = label, detected
        self.inputs, self.dock, self.queues, self.setup = inputs, dock, queues, setup
        self.book = inventory.Inventory()

    def discard(self):
        if self.inputs:
            self.inputs.discard()
        for group in (self.dock, self.queues, self.setup):
            if group:
                group.owner.discard()

    def invalidate(self):
        self.discard()
        if self.inputs:
            self.inputs.invalidate()

    def scan(self) -> Scan:
        """Read each underlying snapshot once. Never browse or restore on refresh."""
        missing, tickets, cards = [], [], []
        rows, inputs, docks_by_handle, queues = [], {}, {}, {}
        for row in self.detected():
            # Read-only metadata. No raw device names, paths or facts cross this interface.
            name = _label(self.label(row.kind, row.path), row.kind.capitalize())
            rows.append(replace(row, name=name, facts=(), destination=None))
        if self.inputs:
            seat = self.inputs.seat()
            for endpoint in seat.devices:
                if endpoint.kind != "mouse":
                    continue
                name = _label(self.label("mouse", endpoint.profile), "Mouse")
                handle = _handle(self.book, "mouse", endpoint.connection)
                rows.append(equipment.Equipment(endpoint.connection, "mouse", name, "Detected"))
                inputs[handle] = _Connected(seat.generation, endpoint, handle, name)
        attached = ()
        names = {}
        if self.dock:
            attached = self.dock.attached()
            for dock in attached:
                handle = _handle(self.book, "dock", dock.dock)
                docks_by_handle[handle] = dock
                names[dock.dock] = _label(self.label("dock", dock.dock), "Dock")
        if self.queues:
            try:
                for name in self.queues.owner.names():
                    try:
                        obs = self.queues.owner.observe(name)
                    except printing.PrintError:
                        missing.append("printer")
                        continue
                    queues[_handle(self.book, "printer", name)] = obs
            except printing.PrintError:
                missing.append("printer")
        devices = self.book.refresh(equipment=rows, docks=attached, dock_names=names,
                                    queues=tuple(item.view for item in queues.values()))
        for device in devices:
            h = device.handle
            detail = None
            try:
                if h in inputs:
                    detail, offered = self.inputs.options(inputs[h])
                    tickets.extend(offered)
                elif h in docks_by_handle:
                    detail, offered = self.dock.options(device, docks_by_handle[h])
                    tickets.extend(offered)
                elif device.kind == "printer":
                    name = queues[h].view.name if h in queues else device.name
                    label = _label(self.label("printer", name), "Printer")
                    device = replace(device, name=label)
                    if h in queues:
                        detail = replace(queues[h].view, name=label)
                        tickets.extend(self.queues.options(device, queues[h]))
            except (buttons.Unavailable, docks.ReviewRequired, OSError, sqlite3.Error):
                device = replace(device, attention=True, destination=None)
                missing.append(device.kind)
            cards.append(Card(device, detail))
        labels = Counter((c.device.kind, c.device.name.casefold()) for c in cards)
        ambiguous = {c.device.handle for c in cards
                     if labels[c.device.kind, c.device.name.casefold()] > 1}
        if ambiguous:
            # A trusted capture can disambiguate a mouse. A prior receipt
            # already binds Undo to the exact assignment. Never guess a
            # printer or dock merely by an ordinal of indistinguishable cards.
            cards = [replace(c, needs_identification=True)
                     if c.device.handle in ambiguous else c for c in cards]
            tickets = [t for t in tickets if t.choice.device not in ambiguous
                       or t.choice.op in (Op.LISTEN, Op.UNDO)]
        if self.setup and "printer" not in missing:
            tickets.append(self.setup.find())
        return Scan(tuple(cards), tuple(tickets), tuple(dict.fromkeys(missing)))

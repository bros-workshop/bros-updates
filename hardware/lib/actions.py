"""One serial Hardware worker for a trusted, active local session.

Call on a worker thread. The supervisor binds an opaque access object to the
account and seat generation, and replaces it on lock, logout or lost access.
A front end can never name a principal or construct an owner request.
"""

from collections.abc import Callable
from dataclasses import dataclass
import sqlite3
import time

from . import buttons, docks, printing
from .action_owners import Outcome, Proposal, Sources, Ticket
from .action_types import (
    Approve, Cancel, Choice, Close, Operation as Op, Pick, Read, Recovery, Reject,
    Reply, Request, Review, Status,
)


@dataclass(frozen=True, repr=False)
class _Pending:
    review: Review
    owner: Proposal


class Session:
    """Opaque identity minted by the trusted supervisor for one active login."""

    __slots__ = ()


class Port:
    """One open editor or conversation. Closing it leaves saved behavior alone."""

    def __init__(self, worker: "Hardware"):
        self._worker = worker
        self._closed = False

    def send(self, request: Request) -> Reply:
        if self._closed:
            return Reply(Status.CLOSED, self._worker.clock(), recovery=Recovery.REOPEN)
        if type(request) is Close:
            self._closed = True
        return self._worker._receive(self, request)

    def check(self, choice: Choice) -> Reply | None:
        """Check before presenting another branch of an earlier menu."""
        if self._closed:
            return Reply(Status.CLOSED, self._worker.clock(), recovery=Recovery.REOPEN)
        return self._worker._check(self, choice.key)


class Hardware:
    def __init__(self, sources: Sources, access: Callable[[], Session | None],
                 *, clock: Callable[[], float] = time.monotonic):
        self._sources, self._access, self.clock = sources, access, clock
        self._session = access()
        if type(self._session) is not Session:
            raise PermissionError("An active local session is required.")
        self._client: Port | None = None
        self._pending: _Pending | None = None
        self._tickets: dict[str, Ticket] = {}
        self._listening: Choice | None = None
        self._until = 0.0

    def open(self) -> Port:
        return Port(self)

    def _clear(self, *, changed=False):
        self._pending = self._listening = None
        self._tickets.clear()
        self._until = 0.0
        if changed:
            self._sources.invalidate()
        else:
            self._sources.discard()

    def changed(self):
        """Owner signal, including a producer disconnect. Never a client verb."""
        self._clear(changed=True)
        self._client = None

    def revoke(self):
        """Permanently close this worker's access even after the next login."""
        self._session = None
        self.changed()

    def _active(self) -> bool:
        if self._session is None:
            return False
        try:
            current = self._access()
        except Exception:
            # Loss of the supervisor must fail closed, including during readback.
            current = None
        if current is not self._session:
            self.revoke()
            return False
        return True

    def _reply(self, status: Status, **fields) -> Reply:
        if not self._active():
            return Reply(Status.CLOSED, self.clock(), recovery=Recovery.REOPEN)
        return Reply(status, self.clock(), **fields)

    def _offer(self, tickets: tuple[Ticket, ...], until: float | None = None) -> dict:
        self._tickets = {item.choice.key: item for item in tickets}
        self._until = self.clock() + 45 if until is None else until
        return dict(choices=tuple(item.choice for item in tickets), expires=self._until)

    def _refresh(self, status: Status, **fields) -> Reply:
        self._clear()
        if not self._active():
            return self._reply(Status.CLOSED)
        try:
            result = self._sources.scan()
        except Exception:
            # Transport exceptions can contain document names and addresses.
            # Return only missing-source information across this boundary.
            self._clear()
            if status is Status.READY:
                status = Status.UNAVAILABLE
            fields.setdefault("recovery", Recovery.REFRESH)
            return self._reply(status, incomplete=("inventory",), **fields)
        return self._reply(status, cards=result.cards, incomplete=result.incomplete,
                           **self._offer(result.tickets), **fields)

    def _reject(self, status: Status, recovery: Recovery = Recovery.REFRESH) -> Reply:
        self._clear()
        return self._reply(status, recovery=recovery)

    def _check(self, client: Port, key: str) -> Reply | None:
        if not self._active():
            return self._reply(Status.CLOSED)
        if client is not self._client:
            return self._reply(Status.STALE, recovery=Recovery.REFRESH)
        if type(key) is not str or key not in self._tickets:
            return self._reject(Status.STALE)
        if self.clock() >= self._until:
            return self._reject(Status.EXPIRED)
        return None

    def _receive(self, client: Port, request: Request) -> Reply:
        if not self._active():
            return self._reply(Status.CLOSED)
        if type(request) is Read:
            # One visible review across both surfaces. A superseded client
            # cannot approve, cancel or close the replacement's review.
            self._client = client
            return self._refresh(Status.READY)
        if client is not self._client:
            if type(request) in (Cancel, Close, Reject):
                return self._reply({Cancel: Status.CANCELED, Close: Status.CLOSED,
                                    Reject: Status.UNSUPPORTED}[type(request)])
            return self._reply(Status.STALE, recovery=Recovery.REFRESH)
        if type(request) in (Cancel, Close):
            self._clear()
            self._client = None
            return self._reply(Status.CLOSED if type(request) is Close else Status.CANCELED)
        if type(request) not in (Pick, Approve):
            return self._reject(Status.UNSUPPORTED, Recovery.CHOOSE)
        if type(request.key) is not str or len(request.key) != 32:
            return self._reject(Status.STALE)
        choice = None
        submitted = False
        try:
            if type(request) is Pick:
                rejection = self._check(client, request.key)
                if rejection:
                    return rejection
                ticket = self._tickets[request.key]
                choice = ticket.choice
                self._pending = None
                return self._prepare(ticket)
            pending, self._pending = self._pending, None
            if pending is None or request.key != pending.review.key:
                return self._reject(Status.STALE)
            choice = pending.review.choice
            self._tickets.clear()
            if self.clock() >= pending.review.expires:
                return self._reject(Status.EXPIRED)
            if not self._active():
                return self._reply(Status.CLOSED)
            # Consume the review before entering any owner, including failures.
            submitted = choice.op not in (Op.FIND, Op.CHECK, Op.CHECK_ADDRESS, Op.LISTEN)
            outcome = pending.owner.finish()
            return self._result(pending.review, outcome)
        except printing.AuthenticationCanceled:
            return self._refresh(Status.SIGN_IN_CANCELED, attempted=choice, recovery=Recovery.ACCESS)
        except printing.Denied:
            return self._refresh(Status.DENIED, attempted=choice, recovery=Recovery.ACCESS)
        except (buttons.Unavailable, docks.ReviewRequired, printing.Changed):
            return self._refresh(Status.STALE, attempted=choice, recovery=Recovery.REFRESH)
        except (OSError, sqlite3.Error, printing.PrintError):
            status = Status.UNVERIFIED if submitted else Status.UNAVAILABLE
            return self._refresh(status, attempted=choice, recovery=_recovery(choice))
        except Exception:
            # A transport failure must not leave a reusable receipt or expose
            # provider text. Do not automatically repeat an unknown request.
            self._clear()
            status = Status.UNVERIFIED if submitted else Status.UNAVAILABLE
            return self._reply(status, attempted=choice, incomplete=("worker",),
                               recovery=_recovery(choice))

    def _prepare(self, ticket: Ticket) -> Reply:
        deadline = self.clock() + 30
        proposal = ticket.prepare()
        if proposal is None:
            return self._refresh(Status.UNCHANGED, attempted=ticket.choice)
        if proposal.expires is not None:
            deadline = min(deadline, proposal.expires)
        if self.clock() >= deadline:
            return self._reject(Status.EXPIRED)
        review = Review(ticket.choice, proposal.effect, proposal.check, deadline)
        self._pending = _Pending(review, proposal)
        # Changing a checkbox creates a new receipt for this same dock.
        self._tickets = {key: t for key, t in self._tickets.items()
                         if ticket.choice.op is Op.REMEMBER and t.choice.op is Op.REMEMBER
                         and t.choice.device == ticket.choice.device}
        return self._reply(Status.REVIEW, review=review, expires=deadline,
                           choices=tuple(t.choice for t in self._tickets.values()))

    def _result(self, review: Review, outcome: Outcome) -> Reply:
        if not self._active():
            return self._reply(Status.CLOSED)
        if outcome.status is Status.UNVERIFIED:
            return self._refresh(Status.UNVERIFIED, attempted=review.choice,
                                 recovery=_recovery(review.choice), job=outcome.job)
        if outcome.status is Status.LISTENING:
            self._listening = review.choice
        if outcome.follow_up is not None:
            return self._reply(outcome.status, attempted=review.choice, proof=review.check,
                               checked=outcome.checked, **self._offer(outcome.follow_up, outcome.expires))
        return self._refresh(outcome.status, attempted=review.choice, proof=review.check, job=outcome.job)

    def captured(self, client: Port, selection: buttons.Selection) -> Reply:
        """Worker callback after a real Bindings.trigger returned a selection."""
        if not self._active():
            return self._reply(Status.CLOSED)
        if client is not self._client or self._listening is None:
            return self._reply(Status.STALE, recovery=Recovery.REFRESH)
        if self.clock() >= self._until:
            return self._reject(Status.EXPIRED)
        self._listening = None
        try:
            tickets = self._sources.inputs.captured(selection)
        except (buttons.Unavailable, OSError, sqlite3.Error):
            return self._reject(Status.STALE)
        return self._reply(Status.SELECTED, **self._offer(tickets))

    def deadline(self) -> Reply | None:
        """One-shot expiry callback. Old timers cannot cancel a later review."""
        if not self._active():
            return self._reply(Status.CLOSED)
        when = self._pending.review.expires if self._pending else self._until
        if when and self.clock() >= when:
            return self._reject(Status.EXPIRED)
        return None


def _recovery(choice: Choice | None) -> Recovery:
    if choice is None:
        return Recovery.REFRESH
    if choice.op in (Op.LISTEN, Op.ASSIGN, Op.UNDO):
        return Recovery.SHORTCUT
    if choice.op in (Op.REMEMBER, Op.DISABLE, Op.ENABLE, Op.DELETE):
        return Recovery.DOCK
    if choice.op in (Op.FIND, Op.CHECK, Op.CHECK_ADDRESS):
        return Recovery.CHECK
    return Recovery.QUEUE

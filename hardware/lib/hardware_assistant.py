"""Bounded, model-free Hardware intents from a trusted local user turn only.

These are private routing examples. No text is passed to an operation, used
as an identifier or interpreted as a script. A follow-up names the exact
previous reply object supplied by the local presenter.
"""

from dataclasses import dataclass, replace

from .actions import Port
from .action_types import (
    Approve, Cancel, Choice, Close, Operation as Op, Pick, Read, Recovery, Reject,
    Reply, Status,
)
from .buttons import Action, Control


@dataclass(frozen=True)
class Intent:
    op: Op
    control: Control | None = None
    assignment: Action | None = None
    parts: tuple[bool, bool] | None = None

    def matches(self, choice: Choice) -> bool:
        return (choice.op is self.op and (self.control is None or choice.control is self.control)
                and (self.assignment is None or choice.assignment is self.assignment)
                and (self.parts is None or self.parts == (choice.screen, choice.speakers)))


_DIRECT = {
    "identify a mouse button": Intent(Op.LISTEN),
    "let me press the button": Intent(Op.LISTEN),
    "make the back button lower the volume": Intent(Op.ASSIGN, Control.BACK, Action.QUIETER),
    "use the back button for volume down": Intent(Op.ASSIGN, Control.BACK, Action.QUIETER),
    "make the forward button raise the volume": Intent(Op.ASSIGN, Control.FORWARD, Action.LOUDER),
    "make the forward button mute sound": Intent(Op.ASSIGN, Control.FORWARD, Action.MUTE),
    "make the top button mute or unmute sound": Intent(Op.ASSIGN, Control.TOP, Action.MUTE),
    "restore the back button": Intent(Op.ASSIGN, Control.BACK, Action.DEFAULT),
    "undo that button assignment": Intent(Op.UNDO),
    "remember this setup": Intent(Op.REMEMBER),
    "remember just my workspaces": Intent(Op.REMEMBER, parts=(True, False)),
    "remember just my speakers": Intent(Op.REMEMBER, parts=(False, True)),
    "turn off this dock setup": Intent(Op.DISABLE),
    "turn on this dock setup": Intent(Op.ENABLE),
    "delete this dock setup": Intent(Op.DELETE),
    "pause printing": Intent(Op.PAUSE),
    "resume printing": Intent(Op.RESUME),
    "print it": Intent(Op.RELEASE),
    "print it again": Intent(Op.RELEASE),
    "don't print it": Intent(Op.CANCEL_JOB),
    "do not print it": Intent(Op.CANCEL_JOB),
    "hold my print job": Intent(Op.HOLD),
    "release my held print job": Intent(Op.RELEASE),
    "cancel my print job": Intent(Op.CANCEL_JOB),
    "pause the print queue": Intent(Op.PAUSE),
    "resume the print queue": Intent(Op.RESUME),
    "print a test page": Intent(Op.TEST),
    "find printers": Intent(Op.FIND),
}
_FOLLOW_UP = {
    "just the speakers": Intent(Op.REMEMBER, parts=(False, True)),
    "just the workspaces": Intent(Op.REMEMBER, parts=(True, False)),
    "both": Intent(Op.REMEMBER, parts=(True, True)),
    "lower the volume": Intent(Op.ASSIGN, assignment=Action.QUIETER),
    "raise the volume": Intent(Op.ASSIGN, assignment=Action.LOUDER),
    "mute or unmute sound": Intent(Op.ASSIGN, assignment=Action.MUTE),
    "check this printer": Intent(Op.CHECK),
    "check using its local address": Intent(Op.CHECK_ADDRESS),
    "set up this printer": Intent(Op.ADD),
    "add this printer": Intent(Op.ADD),
}
_ORDINAL = {"do the first one": 0, "do the second one": 1, "do the third one": 2}
_PITCH = ("remember this setup", "identify a mouse button", "find printers")
_APPROVALS = ("yes", "approve", "go ahead")


def _words(text: str) -> str:
    if type(text) is not str or len(text) > 144 or not text.isascii() or not text.isprintable():
        return ""
    raw = " ".join(text.lower().split())
    words = raw.rstrip(".?!").rstrip()
    # A question can ask for information. It cannot confirm a change.
    if words in _APPROVALS and raw not in (words, words + ".", words + "!"):
        return ""
    return words


class HardwareAssistant:
    """Interruption always ends an approval opportunity. No automatic retry."""

    def __init__(self, port: Port):
        self._port = port
        self._shown: Reply | None = None
        self._groups: tuple[tuple[Choice, ...], ...] = ()

    def present(self, reply: Reply) -> Reply:
        """The presenter also uses this for a trusted press or deadline callback."""
        self._shown = reply
        return reply

    def ask(self, words: str, *, after: Reply | None = None) -> Reply:
        current, self._shown = self._shown, None
        previous = current if current is after else None
        return self.present(self._turn(_words(words), previous))

    def _turn(self, words: str, previous: Reply | None) -> Reply:
        groups, self._groups = self._groups, ()
        if words in ("escape", "end session", "lock", "suspend"):
            return self._port.send(Close())
        if words in ("cancel", "no", "never mind", "hang on", "leave it alone", "stop"):
            return self._port.send(Cancel())
        if words in _APPROVALS:
            if previous and previous.status is Status.REVIEW and previous.review:
                return self._port.send(Approve(previous.review.key))
            if previous and previous.status in (Status.OPTIONS, Status.DEVICES) and groups:
                stale = self._port.check(groups[0][0])
                if stale:
                    return stale
                self._groups = groups
                return previous
            return self._port.send(Reject())
        if words in _ORDINAL:
            index = _ORDINAL[words]
            if previous and previous.status in (Status.DEVICES, Status.OPTIONS) and index < len(groups):
                # Pick a dock first, then its settings. A menu selection
                # starts the same review path as the direct request.
                offered = groups[index]
                selection = replace(previous, suggestions=(), choices=offered)
                return self._choose(selection, Intent(offered[0].op))
            if previous and previous.status is Status.CHOOSE and index < len(previous.choices):
                return self._port.send(Pick(previous.choices[index].key))
            return self._port.send(Reject())
        if words in _FOLLOW_UP:
            if not previous:
                return self._port.send(Reject())
            intent = _FOLLOW_UP[words]
            if previous.status is Status.DEVICES and intent.op is Op.REMEMBER:
                previous = replace(previous, status=Status.CHOOSE, suggestions=(),
                                   choices=tuple(c for group in groups for c in group))
            if intent.op is Op.ASSIGN and previous.status is not Status.SELECTED:
                return self._port.send(Reject())
            if intent.op is Op.REMEMBER and previous.status not in (Status.CHOOSE, Status.REVIEW):
                return self._port.send(Reject())
            return self._choose(previous, intent)
        if words in ("what can you do", "what can you do here"):
            return self._options()
        if words in ("show my hardware", "show my print queue"):
            return self._port.send(Read())
        intent = _DIRECT.get(words)
        if not intent:
            return self._port.send(Reject())
        reply = self._port.send(Read())
        if reply.status is not Status.READY:
            return reply
        return self._choose(reply, intent)

    def _options(self) -> Reply:
        reply = self._port.send(Read())
        if reply.status is not Status.READY:
            return reply
        groups = {phrase: tuple(c for c in reply.choices if _DIRECT[phrase].matches(c)) for phrase in _PITCH}
        available = tuple(phrase for phrase in groups if groups[phrase])
        if not available:
            return replace(reply, status=Status.UNAVAILABLE, choices=(), recovery=Recovery.CHOOSE)
        self._groups = tuple(groups[phrase] for phrase in available)
        return replace(reply, status=Status.OPTIONS, choices=(), suggestions=available)

    def _choose(self, reply: Reply, intent: Intent) -> Reply:
        if reply.choices:
            invalid = self._port.check(reply.choices[0])
            if invalid:
                return invalid
        matches = tuple(item for item in reply.choices if intent.matches(item))
        if not matches:
            return replace(self._port.send(Reject()), status=Status.UNAVAILABLE,
                           recovery=Recovery.CHOOSE)
        if intent.op is Op.REMEMBER and intent.parts is None:
            devices = tuple(dict.fromkeys(c.device for c in matches))
            if len(devices) > 1:
                self._groups = tuple(tuple(c for c in matches if c.device == handle) for handle in devices)
                return replace(reply, status=Status.DEVICES, review=None, choices=(),
                               suggestions=tuple(group[0].subject for group in self._groups))
        if len(matches) == 1 and not (intent.op is Op.REMEMBER and intent.parts is None):
            return self._port.send(Pick(matches[0].key))
        # The ordinal refers to this offered tuple, never a refreshed list.
        return replace(reply, status=Status.CHOOSE, review=None, choices=matches)

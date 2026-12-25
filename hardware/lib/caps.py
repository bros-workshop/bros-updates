"""One local Toggles editor (--json) or one saved-choice refresh (--sync).

Only the all-keyboard preference goes to Bindings. Device addresses, the
compositor ticket and the observed map never cross the editor's JSON boundary.
"""
from dataclasses import dataclass, replace
from hashlib import blake2s
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import stat
import struct
import sys
import time

if __package__:
    from .buttons import Action, Bindings, Button, CapsPolicy, Control, Endpoint, Seat, Unavailable
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from lib.buttons import Action, Bindings, Button, CapsPolicy, Control, Endpoint, Seat, Unavailable


CHOICES = {"default": Action.DEFAULT, "off": Action.OFF, "escape": Action.ESCAPE}
NAMES = {action: name for name, action in CHOICES.items()}
FIELDS = {"read": {"op"}, "discard": {"op"}, "preview": {"op", "choice"},
          "confirm": {"op", "token"}, "undo": {"op", "token"}}
NOTES = {
    "unavailable": "I couldn’t check the keyboards on this desktop. Reopen Toggles here to try again.",
    "conflict": "A shortcut or custom keyboard setting takes priority. Check your Caps Lock settings first.",
    "locked": "Turn Caps Lock off on your keyboard, then try again.",
    "mixed": "Choose the same layout on all keyboards, then try again.",
    "stale": "The keyboard setup or review changed. Review your choice again.",
    "unverified": "Your saved choice and keyboard may differ. Reopen Toggles to check before trying again.",
    "invalid": "Choose a Caps Lock option in Toggles first.",
}
ERRORS = (Unavailable, OSError, ValueError, sqlite3.Error, RecursionError)


def request(command):
    """Address only the inherited Wayland session, even with two sessions open."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    display = os.environ.get("WAYLAND_DISPLAY", "")
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    uid = os.getuid()
    if (os.environ.get("HYPRBRO_NO_LIVE") == "1" or not uid or uid != os.geteuid()
            or not runtime.is_absolute() or not re.fullmatch(r"[a-zA-Z0-9_-]+", sig)
            or not display or Path(display).name != display):
        raise Unavailable()
    info = runtime.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise Unavailable()
    folder = runtime / "hypr" / sig
    lock = folder / "hyprland.lock"
    info = lock.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_size > 4096:
        raise Unavailable()
    lines = lock.read_text().splitlines()
    if len(lines) < 2 or lines[1] != display:
        raise Unavailable()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(1)
        peer.connect(str(folder / ".socket.sock"))
        pid, owner, _ = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if owner != uid or lines[0] != str(pid):
            raise Unavailable()
        peer.sendall(command.encode("ascii"))
        with peer.makefile("rb") as stream:
            answer = stream.read(65537)
        if len(answer) > 65536:
            raise Unavailable()
        return answer.decode().strip()


def group(state):
    layouts = {d["group"] for d in state["devices"].values()}
    if len(layouts) != 1:
        raise Unavailable("mixed")
    if any(d["locked"] for d in state["devices"].values()):
        raise Unavailable("locked")
    return layouts.pop()


def identity(state):
    return {address: {k: v for k, v in d.items() if k != "group"}
            for address, d in state["devices"].items()}


@dataclass(frozen=True)
class Review:
    token: str
    before: dict
    policy: CapsPolicy
    choice: str
    deadline: float


class Editor:
    def __init__(self, folder, transport=request, clock=time.monotonic):
        self.folder, self.send, self.clock = folder, transport, clock
        self.owner = self.expected = self.review = self.undo = None

    def close(self):
        if self.owner:
            self.owner.close()

    def has_store(self):
        try:
            (self.folder / "buttons.sqlite").lstat()
        except FileNotFoundError:
            return False
        return True

    def _map(self, args='"status"'):
        raw = self.send(f'/repl return HyprBroCaps({args})')
        data = json.loads(raw) if raw.startswith("{") else {"error": raw}
        error = data.get("error")
        if error in ("device", "personal", "external", "shortcut"):
            raise Unavailable("conflict")
        if error is not None:
            raise Unavailable(error if error in ("empty", "busy", "locked", "mixed", "stale") else "")
        records = data.get("devices")
        if (not isinstance(records, dict) or not records or data.get("mode") not in tuple(CHOICES)
                or not isinstance(data.get("options"), str) or not isinstance(data.get("generation"), str)
                or not data["generation"]):
            raise Unavailable()
        for d in records.values():
            if (not isinstance(d, dict) or type(d.get("locked")) is not bool
                    or type(d.get("group")) is not int or not 0 <= d["group"] < 4):
                raise Unavailable()
        return data

    def _ready(self, *, startup=False):
        # The first keyboard can arrive just after config load. An XKB
        # rebuild can finish just after apply. Retry only the observation.
        end = time.monotonic() + 1
        while True:
            try:
                return self._map()
            except (Unavailable, FileNotFoundError, ConnectionRefusedError) as exc:
                starting = startup and (isinstance(exc, OSError) or str(exc) == "empty")
                if time.monotonic() >= end or not (starting or str(exc) == "busy"):
                    raise
                time.sleep(.025)

    def _seat(self):
        # Bindings rechecks this inside its transaction, including after
        # waiting for a writer. A layout switch also invalidates the review.
        state = self._map()
        if state != self.expected:
            raise Unavailable("stale")

        def key(value):
            return blake2s(value.encode(), digest_size=16).hexdigest()

        devices = tuple(Endpoint(key("keyboard/" + addr), key(addr), "keyboard", "Keyboard",
                                 (Button(Control.CAPS, "Caps Lock"),)) for addr in state["devices"])
        return Seat(key(state["generation"]), True, devices, (Action.ESCAPE,), True)

    def _observe(self, *, startup=False):
        self.expected = self._ready(startup=True) if startup else self._map()
        if not self.owner:
            self.owner = Bindings(self.folder, self._seat, clock=self.clock)
        return self.expected, self.owner.caps_policy()

    def _project(self, ticket, before, policy):
        if not self.owner.caps_current(policy):
            raise Unavailable("stale")
        if self.send(f'/repl return HyprBroCaps("apply","{ticket}")') != "selected":
            raise Unavailable("stale")
        now = self._ready()
        choice = NAMES[policy.action]
        previous = group(before)
        if (now["mode"] != choice or now["generation"] != before["generation"]
                or identity(now) != identity(before)):
            raise Unavailable()
        # A rebuild can reset the active group. Refresh the base and the
        # selected group together so the very first key uses the right map.
        if previous and group(now) == 0 and before["options"] != now["options"]:
            self.expected = now
            if not self.owner.caps_current(policy):
                raise Unavailable()
            self.send(f"[[BATCH]]switchxkblayout all 0;switchxkblayout all {previous}")
        final = self.expected = self._map()
        if (final["mode"] != choice or final["options"] != now["options"]
                or identity(final) != identity(before) or group(final) != previous
                or not self.owner.caps_current(policy) or self._broken()):
            raise Unavailable()
        return final

    def _answer(self, status, state=None, policy=None):
        if self.undo and (self.clock() >= self.undo.deadline or self.undo.policy != policy
                          or self.undo.before != state):
            self.undo = None
        note = NOTES.get(status, "")
        if status == "ready" and policy and NAMES[policy.action] != state["mode"]:
            note = "Your saved choice isn’t active. Choose it again to apply it here."
        return dict(ok=status not in NOTES, status=status, note=note,
                    saved=NAMES[policy.action] if policy else None,
                    active=state["mode"] if state else None, count=len(state["devices"]) if state else None,
                    choice=self.review.choice if self.review else None,
                    token=self.review.token if self.review else None,
                    undo=self.undo.token if self.undo else None)

    def _broken(self):
        # Without a mistake in the settings the answer is a list with one empty line.
        return any(json.loads(self.send("j/configerrors")))

    def _commit(self, op, state, policy, review=None):
        previous = NAMES[policy.action]
        choice = review.choice if review else previous
        ticket = secrets.token_hex(16)
        if (self._broken()
                or self._map(f'"prepare","{ticket}","{choice}"') != state
                or (review and self.clock() >= review.deadline)):
            raise Unavailable("stale")
        undo = None
        deadline = self.clock() + 60
        if op == "undo":
            self.owner.undo(review.token)
        elif previous != choice:
            undo = self.owner.apply(review.token)
        if previous != choice:
            policy = replace(policy, action=CHOICES[choice], revision=policy.revision + 1)
        try:
            final = self._project(ticket, state, policy)
        except ERRORS:
            # A lost reply can follow a successful write. Never replay it
            # or claim the preference and live mapping agree without proof.
            try:
                return self._answer("unverified", *self._observe())
            except ERRORS:
                return self._answer("unverified")
        if undo:
            self.undo = Review(undo, final, policy, previous, deadline)
        return self._answer("undone" if op == "undo" else "applied", final, policy)

    def handle(self, message, *, startup=False):
        pending, self.review = self.review, None
        op = message.get("op") if type(message) is dict else None
        if self.owner and op != "confirm":
            self.owner.cancel()
        if (type(op) is not str or set(message) != FIELDS.get(op)
                or (op == "preview" and message["choice"] not in tuple(CHOICES))):
            return self._answer("invalid")
        if op in ("confirm", "undo"):
            if op == "undo":
                pending, self.undo = self.undo, None
            if not pending or message["token"] != pending.token or self.clock() >= pending.deadline:
                return self._answer("stale")

        state = policy = None
        try:
            # Browsing alone must not create a database or start a worker
            # at every later config reload. Bindings defaults to the native key.
            if not self.owner and op in ("read", "discard") and not self.has_store():
                if startup:
                    return self._answer("unchanged")
                state = self._map()
                if op == "read":
                    group(state)
                status = "ready" if op == "read" else "discarded"
                return self._answer(status, state) | {"saved": NAMES[Action.DEFAULT]}
            state, policy = self._observe(startup=startup)
            saved = NAMES[policy.action]
            if op == "discard":
                return self._answer("discarded", state, policy)
            if startup and (not policy.revision or saved == state["mode"]):
                return self._answer("unchanged", state, policy)
            group(state)
            if startup:
                return self._commit("sync", state, policy)
            if op == "read":
                return self._answer("ready", state, policy)
            if op == "preview":
                choice = message["choice"]
                if choice == saved == state["mode"]:
                    return self._answer("unchanged", state, policy)
                deadline = self.clock() + 60
                selection = self.owner.select(self._seat().devices[0].connection, Control.CAPS)
                review = self.owner.preview(selection.token, CHOICES[choice])
                if not self.owner.caps_current(policy):
                    raise Unavailable("stale")
                self.review = Review(review.token, state, policy, choice, deadline)
                return self._answer("preview", state, policy)
            if state != pending.before or policy != pending.policy:
                raise Unavailable("stale")
            return self._commit(op, state, policy, pending)
        except ERRORS as exc:
            status = str(exc) if str(exc) in NOTES else "unavailable"
            if status in ("locked", "mixed"):
                return self._answer(status, state, policy)
            return self._answer(status)


def main(argv):
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    folder = Path(os.environ.get("HYPRBRO_STATE") or state / "hyprbro") / "controls"
    editor = Editor(folder)
    try:
        if argv == ["--sync"]:
            return 0 if editor.handle({"op": "read"}, startup=True)["ok"] else 1
        if argv != ["--json"]:
            return 2
        for line in sys.stdin.buffer:
            try:
                message = json.loads(line) if len(line) <= 1024 else None
            except (ValueError, RecursionError):
                message = None
            print(json.dumps(editor.handle(message)), flush=True)
        return 0
    finally:
        editor.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

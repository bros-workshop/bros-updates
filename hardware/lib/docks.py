"""One explicit, editable dock receipt for Hardware, Toggles and Big Bro.

Dock and endpoint keys must be unambiguous local identities verified by their
owners. A connection token identifies a single physical attachment, independent
of how many clients observe it. No screen, microphone or window content is read.
"""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
import json
import secrets
import time
from typing import Protocol

from core.lib.places import Placement
from .preference_db import open_settings


class ReviewRequired(Exception):
    """No changes made. The choices or the connected devices changed."""


@dataclass(frozen=True)
class Screen:
    monitor: str
    workspaces: tuple[int, ...]


@dataclass(frozen=True)
class Snapshot:
    dock: str
    connection: str
    monitors: tuple[str, ...]
    outputs: tuple[str, ...]
    workspaces: tuple[int, ...]
    screen: Screen | None
    speaker: str | None
    places: tuple[Placement, ...] = ()


class Owners(Protocol):
    # No method to change a microphone or write a display mode. Each owner
    # must recheck the expected connection before acting on its own target.
    def attached(self) -> tuple[Snapshot, ...]: ...
    def move_workspaces(self, expected: Snapshot, screen: Screen) -> None: ...
    def select_output(self, expected: Snapshot, speaker: str) -> None: ...


@dataclass(frozen=True)
class Rule:
    dock: str
    screen: Screen | None
    speaker: str | None
    enabled: bool = True
    places: tuple[Placement, ...] = ()


@dataclass(frozen=True)
class Receipt:
    token: str
    change: str
    previous: Rule | None
    proposed: Rule | None


@dataclass(frozen=True)
class Outcome:
    target: str
    status: str
    workspace: int | None = None


def _key(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable() and value.strip() == value


def _verified(screen):
    return (isinstance(screen, Screen) and _key(screen.monitor) and
            isinstance(screen.workspaces, tuple) and 0 < len(screen.workspaces) <= 64 and
            all(type(w) is int and 0 < w < 2**31 for w in screen.workspaces)
            and len(set(screen.workspaces)) == len(screen.workspaces))


def _available(current, screen):
    return (_verified(screen) and current.monitors.count(screen.monitor) == 1
            and all(type(w) is int for w in current.workspaces)
            and all(current.workspaces.count(w) == 1 for w in screen.workspaces))


def _valid(rule):
    return (_key(rule.dock) and type(rule.enabled) is bool
            and (rule.screen is not None or rule.speaker is not None or bool(rule.places))
            and (rule.screen is None or _verified(rule.screen))
            and _valid_places(rule.places) and not (rule.screen and rule.places)
            and (rule.speaker is None or _key(rule.speaker)))


def _valid_places(places):
    return (type(places) is tuple and len(places) <= 64
            and all(isinstance(p, Placement) for p in places)
            and len({p.workspace for p in places}) == len(places))


def _decode(dock, data):
    if data is None:
        return None
    try:
        fields = json.loads(data)
        if not isinstance(fields, list) or len(fields) not in (4, 5):
            raise ValueError
        enabled, monitor, spaces, output = fields[:4]
        saved = fields[4] if len(fields) == 5 else []
        if not isinstance(saved, list) or len(saved) > 64:
            raise ValueError
        if (monitor is None and spaces is not None) or (monitor is not None and not isinstance(spaces, list)):
            raise ValueError
        screen = Screen(monitor, tuple(spaces)) if monitor is not None else None
        rule = Rule(dock, screen, output, enabled, tuple(map(Placement.parse, saved)))
        if not _valid(rule):
            raise ValueError
        return rule
    except (TypeError, ValueError, RecursionError) as exc:
        raise ReviewRequired("The saved dock setup needs review.") from exc


def _encode(rule):
    if rule is None:
        return None
    if not _valid(rule):
        raise ReviewRequired("Choose at least one available setting.")
    return json.dumps([rule.enabled, rule.screen.monitor if rule.screen else None,
                       rule.screen.workspaces if rule.screen else None, rule.speaker,
                       [p.record() for p in rule.places]])


class DockSetups:
    """An event-driven service. Nothing runs on an idle desktop."""

    def __init__(self, folder: Path, owners: Owners, *, clock=time.monotonic):
        self._owners = owners
        self._clock = clock
        self._draft = self._return = None
        self._db = open_settings(folder, "docks.sqlite")
        self._db.execute("""CREATE TABLE IF NOT EXISTS setups(
            dock TEXT PRIMARY KEY, rule TEXT, revision INTEGER NOT NULL DEFAULT 0, seen TEXT)""")

    def close(self):
        self.discard()
        self._db.close()

    @contextmanager
    def _write(self):
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise

    def _current(self, key, connection=None):
        matches = [d for d in self._owners.attached() if d.dock == key]
        if len(matches) != 1 or not _key(key) or not _key(matches[0].connection):
            raise ReviewRequired("Choose one connected dock.")
        if connection is not None and connection != matches[0].connection:
            raise ReviewRequired("This dock reconnected. Review its setup again.")
        return matches[0]

    def _stored(self, key):
        row = self._db.execute("SELECT rule, revision, seen FROM setups WHERE dock=?", (key,)).fetchone()
        return (_decode(key, row[0]), row[1], row[2]) if row else (None, 0, None)

    def saved(self, key):
        return self._stored(key)[0]

    def version(self, key):
        """Keep the revision even if an edit and its undo left identical values."""
        return self._stored(key)[:2]

    def offer(self, key, connection, *, workspace_changed, output_changed):
        """Called only on the visible dock card after explicit edits in this connection.

        The presence of a row also records that the invitation has been seen.
        No dates, window lists or activity history are stored.
        """
        if not _key(connection) or workspace_changed is not True or output_changed is not True:
            return False
        try:
            current = self._current(key, connection)
            if current.places:
                self._proposal(current, False, True, current.places[:1])
            else:
                self._proposal(current, True, True)
        except ReviewRequired:
            return False
        with self._write():
            return self._db.execute("INSERT OR IGNORE INTO setups(dock) VALUES(?)", (key,)).rowcount == 1

    @staticmethod
    def _proposal(current, screen, speakers, places=()):
        if (type(screen) is not bool or type(speakers) is not bool or not (screen or speakers or places)
                or not _valid_places(places) or (places and screen)):
            raise ReviewRequired("Choose a display setup, speakers or both.")
        if screen and not _available(current, current.screen):
            raise ReviewRequired("Choose a connected display with workspaces.")
        if speakers and (not _key(current.speaker) or current.outputs.count(current.speaker) != 1):
            raise ReviewRequired("Choose a connected speaker output.")
        for p in places:
            if current.places.count(p) != 1 or not _available(current, Screen(p.display, (p.workspace,))):
                raise ReviewRequired("Check the selected workspaces again.")
        return Rule(current.dock, current.screen if screen else None, current.speaker if speakers else None,
                    places=places)

    def preview(self, key, *, screen=False, speakers=False, places=(), change="remember", expected=None):
        self.discard()
        if not _key(key):
            raise ReviewRequired("Choose a dock.")
        old, revision, _ = self._stored(key)
        connection = None
        if expected is not None:
            connection, expected_revision = expected
            if revision != expected_revision or not _key(connection):
                raise ReviewRequired()
            if change != "remember":
                self._current(key, connection)
        if change == "remember":
            current = self._current(key, connection)
            rule = self._proposal(current, screen, speakers, places)
            connection = current.connection
        elif old is not None and change in ("enable", "disable", "delete"):
            if screen or speakers or places:
                raise ReviewRequired("Review edits separately.")
            rule = None if change == "delete" else replace(old, enabled=change == "enable")
        else:
            raise ReviewRequired("Check the selected setup.")
        receipt = Receipt(secrets.token_urlsafe(20), change, old, rule)
        self._draft = (key, receipt, revision, connection, self._clock()+60)
        return receipt

    def discard(self):
        self._draft = None

    def confirm(self, token):
        draft, self._draft = self._draft, None
        if not draft or draft[1].token != token:
            raise ReviewRequired("Review this setup first.")
        key, receipt, revision, connection, expires = draft
        rule = receipt.proposed
        with self._write():
            if revision != self._stored(key)[1]:
                raise ReviewRequired("This setup changed in another window.")
            if connection is not None and receipt.change != "remember":
                self._current(key, connection)
            if receipt.change == "remember":
                current = self._current(key, connection)
                if rule != self._proposal(current, rule.screen is not None, rule.speaker is not None, rule.places):
                    raise ReviewRequired("The display or speakers changed. Review the new setup.")
            elif rule is not None and rule.enabled:
                # Enabling does not disturb the current session.
                matches = [d for d in self._owners.attached() if d.dock == key]
                if len(matches) > 1:
                    raise ReviewRequired("The dock identity is ambiguous.")
                connection = self._current(key).connection if matches else None
            if self._clock() >= expires:
                raise ReviewRequired("Review this setup again.")
            self._db.execute("""INSERT INTO setups(dock,rule,revision,seen) VALUES(?,?,?,?)
                ON CONFLICT(dock) DO UPDATE SET rule=excluded.rule, revision=excluded.revision, seen=excluded.seen""",
                             (key, _encode(rule), revision+1, connection))
            if self.saved(key) != rule:
                raise ReviewRequired("Couldn’t verify the saved setup.")
        self._return = (key, receipt, revision + 1)
        return rule

    def put_back(self, token):
        """Only the editor that saved this exact revision can return to the previous rule."""
        if not self._return or self._return[1].token != token:
            raise ReviewRequired("Check the saved setup.")
        key, receipt, revision = self._return
        with self._write():
            if self.version(key) != (receipt.proposed, revision):
                raise ReviewRequired("This setup changed in another window.")
            self._db.execute("UPDATE setups SET rule=?,revision=revision+1 WHERE dock=?",
                             (_encode(receipt.previous), key))
            if self.saved(key) != receipt.previous:
                raise ReviewRequired("Couldn’t verify the earlier setup.")
        self._return = None
        self.discard()
        return receipt.previous

    def connected(self, key, connection):
        """Handle one verified arrival. Never replay a saved setup on a view refresh."""
        if not _key(connection) or not _key(key):
            raise ReviewRequired("The current connection could not be verified.")
        with self._write():
            rule, revision, seen = self._stored(key)
            if not rule or not rule.enabled or seen == connection:
                return ()
            self._current(key, connection)
            # Claim before acting. Failure must not steal focus on a later refresh.
            self._db.execute("UPDATE setups SET seen=? WHERE dock=?", (connection,key))
        results = []
        targets = [("workspaces", rule.screen, None)]
        targets.extend(("workspace", Screen(p.display, (p.workspace,)), p) for p in rule.places)
        targets.append(("speakers", rule.speaker, None))
        for kind, target, place in targets:
            if target is None:
                continue
            try:
                current = self._current(key, connection)
                if self._stored(key)[1:] != (revision, connection):
                    raise ReviewRequired()
                display = kind != "speakers"
                if display:
                    present = _available(current, target)
                    selected = place in current.places if place else current.screen == target
                else:
                    present = current.outputs.count(target) == 1
                    selected = current.speaker == target
                if not present:
                    result = "unavailable"
                elif selected:
                    result = "unchanged"
                else:
                    if display:
                        self._owners.move_workspaces(current, target)
                    else:
                        self._owners.select_output(current, target)
                    after = self._current(key, connection)
                    selected = place in after.places if place else (after.screen if display else after.speaker) == target
                    present = _available(after, target) if display else after.outputs.count(target) == 1
                    result = "restored" if present and selected else "unverified"
            except (ReviewRequired, OSError):
                result = "skipped"
            results.append(Outcome(kind, result, place.workspace if place else None))
        return tuple(results)

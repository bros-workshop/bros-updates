"""Remember selected workspace destinations and the playback output for a particular desk."""
from collections import Counter
from dataclasses import dataclass, replace
import re
import sqlite3

from hardware.lib.desk import Desk, local
from hardware.lib.docks import DockSetups, ReviewRequired, Rule
from send import env
from actions import Cards
import mixer
import words as w


ERRORS = (OSError, ReviewRequired, sqlite3.Error)
OFF = {"stop using this desk setup", "turn off my desk setup", "turn off this desk setup"}
FORGET = {f"{verb} {which} {what}" for verb in ("forget", "delete", "remove") for which in ("this", "my", "the", "this saved", "my saved")
          for what in ("desk setup", "dock setup", "desk")} | {"forget this setup", "forget what you saved for this desk"}


def intent(text):
    if text in {"remember this setup", "keep this setup for next time", "remember this setup for next time"}:
        return "desk.choices", {}
    if text in OFF:
        return "desk.enabled", dict(enabled=False)
    if text in FORGET:
        return "desk.forget", {}
    if text in {"turn on my desk setup", "use this desk setup again", "turn my desk setup back on"}:
        return "desk.enabled", dict(enabled=True)
    if re.fullmatch(r"(?:remember|save|keep|edit|change) (?:this|my|the) "
                    r"(?:desk|dock|docking|monitor|workspace|screen)(?: setup| layout| arrangement)?"
                    r"(?: (?:for )?(?:the )?next time(?: i dock| i plug in)?| when i (?:dock|plug in))?", text):
        return "desk.choices", {}
    if text in {"my desk", "desk setup", "my desk setup", "show me my desk setup", "check my desk setup",
                "what do you remember about this desk", "what happens when i dock",
                "what will you remember when i dock", "what did you save for this desk"}:
        return "desk.status", {}


def live():
    return local(mixer)


def available():
    try:
        view = live().read()
        return bool(view.key and (view.places or view.speaker))
    except ERRORS:
        return False


def names(view):
    counts = Counter(s.label for s in view.screens)
    return {s.key: w.DESK_BUILTIN if s.internal and sum(x.internal for x in view.screens) == 1 else
            w.DESK_PORT.format(label=s.label, port=s.port) if s.by_port or counts[s.label] > 1 else s.label
            for s in view.screens}


def rows(view, rule):
    labels = names(view)
    opened = {p.workspace for p in view.places}
    for p in rule.places:
        value = labels.get(p.display, w.DESK_MISSING)
        if p.workspace not in opened:
            value = w.DESK_CLOSED.format(screen=value)
        yield dict(title=w.DESK_SPACE.format(number=p.workspace), value=value,
                   state="done" if p.workspace in opened and p.display in labels else "deferred")
    if rule.speaker:
        label = next((o.label for o in view.available if o.key == rule.speaker), None)
        yield dict(title=w.DESK_SOUND, value=label or w.DESK_MISSING, state="done" if label else "deferred")


@dataclass(frozen=True)
class Draft:
    view: Desk
    previous: Rule | None
    revision: int
    places: tuple = ()
    sound: bool = False
    operation: str = "remember"

    @property
    def ability(self):
        return {"remember": "desk.remember", "delete": "desk.forget"}.get(self.operation, "desk.enabled")


@dataclass(frozen=True)
class Return:
    ability = "desk.restore"
    token: str
    draft: Draft


class Desks(Cards):
    label = w.DESK_TITLE
    intent = staticmethod(intent)
    shortcuts = {"desk": ("desk.status", {}), "desk-edit": ("desk.choices", {})}

    def __init__(self, command, devices):
        super().__init__(command)
        self.devices = devices
        self.store = None

    def clear(self):
        super().clear()
        if self.store:
            self.store.close()
            self.store = None

    def active(self):
        return self.undo

    def _owner(self, *, create=False):
        directory = env.state_dir() / "controls"
        if not self.store and (create or (directory / "docks.sqlite").exists()):
            self.store = DockSetups(directory, live())
        return self.store

    def retry(self, title, body):
        return dict(title=title, body=body, command=w.DESK_COMMAND, choices=[
            dict(id="desk", text=w.RETRY, icon="restore"), self.devices.page("display")])

    def plan(self, name, *, workspaces=(), speaker=False, enabled=False):
        if name == "desk.restore":
            return self.preview(self.undo) if self.undo else self.plan("desk.status")
        try:
            view = live().read()
            if not view.key:
                return self.retry(w.DESK_CONNECT, w.DESK_WHERE)
            owner = self._owner()
            previous, revision = owner.version(view.key) if owner else (None, 0)
        except ERRORS:
            return self.retry(w.DESK_OFFLINE, w.DESK_REOPEN)
        draft = Draft(view, previous, revision)
        if name == "desk.status" and previous:
            switch = replace(draft, operation="disable" if previous.enabled else "enable")
            return dict(title=w.DESK_SAVED if previous.enabled else w.DESK_PAUSED, command=w.DESK_COMMAND,
                        body=w.DESK_RETURN if previous.enabled else w.DESK_OFF,
                        checklist=list(rows(view, previous)), choices=[
                            dict(id="desk-edit", text=w.DESK_EDIT, icon="monitor", footer=True),
                            dict(self.button(w.DESK_DISABLE if previous.enabled else w.DESK_ENABLE, switch, "power"),
                                 footer=True),
                            dict(self.button(w.DESK_FORGET, replace(draft, operation="delete"), "close"), footer=True)])
        if name in ("desk.enabled", "desk.forget") and not previous:
            return dict(title=w.DESK_NONE, command=w.DESK_COMMAND,
                        choices=[dict(id="desk-edit", text=w.DESK_TITLE, icon="monitor")])
        if name == "desk.forget":
            return self.preview(replace(draft, operation="delete"))
        if name == "desk.enabled":
            if enabled == previous.enabled:
                return self.plan("desk.status")
            return self.preview(replace(draft, operation="enable" if enabled else "disable"))
        if name == "desk.remember":
            selected = tuple(p for p in view.places if p.workspace in workspaces)
            if (not all(type(n) is int for n in workspaces) or len(selected) != len(workspaces)
                    or speaker and not view.speaker):
                return self.retry(w.DESK_CHANGED, w.DESK_REFRESH)
            draft = replace(draft, places=selected, sound=speaker)
        return self.picker(draft)

    def picker(self, draft, *, typing=False):
        view = draft.view
        labels = names(view)
        choices = []

        def check(label, value, on, following):
            choices.append(dict(self.button(label, following), title=label, value=value, selectable=True,
                                written=w.ROUTE.format(source=label, target=value), state="done" if on else "waiting"))

        for p in view.places:
            on = p in draft.places
            selected = tuple(q for q in draft.places if q != p) if on else tuple(sorted((*draft.places, p)))
            check(w.DESK_SPACE.format(number=p.workspace), labels[p.display], on, replace(draft, places=selected))
        if view.speaker:
            check(w.DESK_SOUND, view.speaker.label, draft.sound, replace(draft, sound=not draft.sound))
        if not choices:
            return self.retry(w.DESK_EMPTY, w.DESK_WHERE)
        extra = [s for s in view.screens if not s.internal]
        when = w.DESK_SINGLE.format(screen=labels[extra[0].key]) if len(extra) == 1 else w.DESK_SEVERAL
        if any(s.by_port for s in extra):
            when += " " + (w.DESK_PORTS if len(extra) > 1 else w.DESK_SAME_PORT)
        when += " " + w.DESK_RETURN
        if draft.previous:
            when += " " + w.DESK_REPLACE
        card = dict(title=w.DESK_PICK, body=when, choices=choices, command=w.DESK_COMMAND, picking=True)
        if typing:
            choices.append(dict(self.button(w.DESK_REVIEW, draft, "check"), footer=True))
        elif draft.places or draft.sound:
            return self.offer(draft, **card, confirm=w.DESK_SAVE)
        return dict(card, eyebrow=w.DESK_TITLE)

    def sample(self, item):
        draft = item.draft if isinstance(item, Return) else item
        if isinstance(item, Return):
            title, body = w.PUT_BACK, w.DESK_UNDO
        elif draft.operation == "remember":
            return self.picker(replace(draft, places=(), sound=False))
        elif draft.operation == "enable":
            title, body = w.DESK_ENABLE, w.DESK_RETURN
        elif draft.operation == "delete":
            title, body = w.DESK_FORGET, w.DESK_OFF
        else:
            title, body = w.DESK_DISABLE, w.DESK_OFF
        return dict(title=title, body=body, command=w.DESK_COMMAND,
                    checklist=list(rows(draft.view, draft.previous)) if draft.previous else [])

    def preview(self, item):
        if isinstance(item, Draft) and item.operation == "remember":
            return self.picker(item)
        label = w.PUT_BACK if isinstance(item, Return) else {
            "enable": w.DESK_ENABLE, "disable": w.DESK_DISABLE, "delete": w.DESK_FORGET}[item.operation]
        return self.offer(item, **self.sample(item), confirm=label)

    def commit(self, item):
        try:
            if isinstance(item, Return):
                if not self.store or self.undo != item:
                    raise ReviewRequired()
                rule = self.store.put_back(item.token)
                self.undo = None
                draft = item.draft
                title = w.DESK_RESTORED if rule else w.DESK_REMOVED
            else:
                draft = item
                owner = self._owner(create=True)
                view = draft.view
                receipt = owner.preview(view.key, change=draft.operation, places=draft.places, speakers=draft.sound,
                                        expected=(view.connection, draft.revision))
                if (receipt.previous != draft.previous
                        or draft.sound and receipt.proposed.speaker != view.speaker.key):
                    owner.discard()
                    raise ReviewRequired()
                rule = owner.confirm(receipt.token)
                self.undo = Return(receipt.token, draft)
                title = w.DESK_REMOVED if not rule else w.DESK_SAVED if rule.enabled else w.DESK_PAUSED
        except ERRORS:
            return self.retry(w.DESK_CHANGED, w.DESK_REFRESH)
        return dict(kind="result", title=title, eyebrow=w.VERIFIED, command=w.DESK_COMMAND,
                    body=w.DESK_RETURN if rule and rule.enabled else w.DESK_OFF,
                    checklist=list(rows(draft.view, rule)) if rule else [],
                    choices=([dict(self.button(w.PUT_BACK, self.undo, "undo"), footer=True)] if self.undo else []) +
                            [dict(id="desk", text=w.DESK_TITLE, icon="monitor", footer=True)])

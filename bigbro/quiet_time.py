"""Top Shelf owns timed notice holds. Mixer owns the default output mute switch."""
from dataclasses import dataclass
import re
import time

from notices import quiet
from actions import Cards
from playback import Output, duration, ends, mixer, output, require
import words as w


def older_shell(error, *, status=False):
    title = (w.DND_MANUAL if error.on else w.DND_OFF) if status else w.DND_OLDER
    return dict(eyebrow=w.DND, title=title, choices=[dict(id="quiet-panel", text=w.DND_PANEL, icon="bell")])


def open_switch():
    try:
        if quiet.open_switch():
            return dict(title=w.DND_OPENED, handoff=True)
    except quiet.Error:
        pass
    return dict(title=w.DND_SWITCH)


def intent(text):
    if text in {"notices status", "bro notices status", "are notifications quiet", "when will my notifications come back",
                "when do my notifications come back", "is do not disturb on", "is dnd on", "are my notices muted",
                "are my notifications muted", "why am i not getting notifications", "i am not getting notifications",
                "why are my notifications silent", "i am missing notifications", "notifications are not showing up"}:
        return "notices.status", {}
    if re.fullmatch(r"(?:bro )?(?:notices resume|(?:resume|unmute) (?:my |the )?(?:notifications|notices)|"
                    r"bring (?:my |the )?(?:notifications|notices) back|end the quiet timer|"
                    r"(?:turn off|disable|end|stop) (?:do not disturb|dnd)(?: mode)?|turn (?:do not disturb|dnd) off)", text):
        return "notices.resume", {}
    match = re.fullmatch(r"(?:bro )?(?:(?:quiet|silence|pause|mute) (?:my |the )?(?:notifications|notices|pop ups|pop-ups)|"
                         r"(?:turn on|enable|start) (?:do not disturb|dnd)(?: mode)?|notices quiet)"
                         r"(?: (?:for (?:the next )?)?(.+))?", text)
    if not match:
        return None
    length = match[1]
    if length in (None, "a while", "a bit", "a little while"):
        return "notices.choices", {}
    return "notices.quiet", {"minutes": quiet.minutes(length.split())}


@dataclass(frozen=True)
class Change:
    before: quiet.Status
    minutes: int  # Zero ends the specific timer shown.

    @property
    def ability(self):
        return "notices.quiet" if self.minutes else "notices.resume"


class Quiet(Cards):
    intent = staticmethod(intent)
    label = w.DND
    shortcuts = {"quiet-status": ("notices.status", {})}

    def active(self):
        if self.undo and self.undo.before.until <= time.time():
            self.undo = None
        return self.undo

    def retry(self, title, body=w.DND_CHECK):
        return dict(title=title, body=body, eyebrow=w.DND, phase="failed",
                    choices=[self.button(w.RETRY, None, "restore")])

    def describe(self, state):
        view = dict(eyebrow=w.DND, command=self.command("notices status"))
        if state.until:
            return dict(view, title=w.DND_UNTIL.format(end=ends(state.until)), body=w.DND_SCOPE, deadline=state.until,
                        deadlineAction="quiet-status",
                        choices=[self.button(w.DND_END, Change(state, 0), "undo")])
        if state.on:
            return dict(view, title=w.DND_MANUAL, body=w.DND_SWITCH)
        return dict(view, title=w.DND_OFF, body=w.DND_ASK, choices=self.lengths(state))

    def lengths(self, state):
        return [self.button(duration(n * 60), Change(state, n)) for n in (25, 60, 120)]

    def plan(self, name, minutes=0):
        try:
            state = quiet.read()
        except quiet.OlderShell as error:
            return older_shell(error, status=name == "notices.status")
        except quiet.Error:
            return self.retry(w.DND_UNAVAILABLE)
        if name == "notices.status" or name == "notices.resume" and not state.until:
            return self.describe(state)
        if name == "notices.resume":
            return self.preview(Change(state, 0))
        if state.on:
            return self.describe(state)
        if name == "notices.choices" or not 1 <= minutes <= quiet.MAX_MINUTES:
            return dict(eyebrow=w.DND, title=w.DND_ASK, choices=self.lengths(state),
                        body=w.DND_SCOPE if name == "notices.choices" else w.DND_LENGTH)
        return self.preview(Change(state, minutes))

    def code(self, change):
        if not change.minutes:
            return self.command("notices resume")
        return self.command("notices quiet", str(change.minutes))

    def sample(self, change):
        title = w.DND_FOR.format(length=duration(change.minutes * 60)) if change.minutes else w.DND_END
        return dict(title=title, body=w.DND_SCOPE, eyebrow=w.PREVIEW, command=self.code(change))

    def preview(self, change):
        if change is None:
            return self.plan("notices.status")
        try:
            if change.before != quiet.read():
                return self.retry(w.DND_STALE)
        except quiet.Error:
            return self.retry(w.DND_UNAVAILABLE)
        view = self.sample(change)
        end = int(time.time()) + 60 * change.minutes if change.minutes else change.before.until
        target = w.DND_TARGET.format(end=ends(end).replace(" AM", "\u00a0AM").replace(" PM", "\u00a0PM"))
        return self.offer(change, title=view["title"], command=view["command"],
                          source=w.DND_NOW if change.minutes else target,
                          target=target if change.minutes else w.DND_NORMAL,
                          body=w.DND_REVIEW if change.minutes else w.DND_RESUME,
                          confirm=w.DND_START if change.minutes else w.DND_END)

    def commit(self, change):
        result = dict(kind="result", eyebrow=w.VERIFIED, command=self.code(change))
        try:
            if not change.minutes:
                state = quiet.resume(change.before)
                self.undo = None
                return dict(result, title=w.DND_HELD if state.on else w.DND_BACK)
            until = int(time.time()) + change.minutes * 60
            state = quiet.hold(change.before, until)
        except quiet.Changed:
            return self.retry(w.DND_STALE)
        except quiet.Unconfirmed as err:
            return self.retry(w.SETTING_FAILED, w.DND_BACK if err.restored else w.DND_CHECK)
        except quiet.Error:
            return self.retry(w.DND_UNAVAILABLE)
        self.undo = Change(state, 0)
        return dict(result, title=w.DND_UNTIL.format(end=ends(state.until)), body=w.DND_SCOPE, deadline=state.until,
                    deadlineAction="quiet-status",
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")])


@dataclass(frozen=True)
class Hush:
    ability = "hush.start"
    notices: quiet.Status
    device: Output
    muted: bool


@dataclass(frozen=True)
class Restore:
    ability = "hush.restore"
    timer: quiet.Status | None
    device: Output | None


def speaker():
    st = mixer.read_state()
    dev = mixer.resolve_device_any(st, "default")
    require(dev["kind"] == "output" and type(dev["mute"]) is bool)
    return output(st, dev["name"]), dev["mute"]


def set_muted(device, muted):
    def check(st, dev):
        require(dev["kind"] == "output" and dev["mute"] is not muted and output(st, dev["name"]) == device)

    mixer.op_mute("default", "on" if muted else "off", review=check)
    require(speaker() == (device, muted))


class QuietPlace(Cards):
    label = w.HUSH
    shortcuts = {}

    @staticmethod
    def intent(text):
        if re.fullmatch(r"(?:(?:i am|we are|we're) )?(?:in|at) (?:a |the )?(?:funeral|wake|church|library|meeting)"
                        r"(?: right now)?|(?:(?:the|my|our) )?baby(?:(?:'s| is)? (?:asleep|sleeping)| (?:just )?fell asleep)", text):
            return "hush.start", {}

    def active(self):
        if self.undo and not self.undo.device and self.undo.timer.until <= time.time():
            self.undo = None
        return self.undo

    def plan(self, name):
        if name == "hush.restore":
            return self.preview(self.undo) if self.active() else dict(title=w.EXPIRED)
        try:
            state = quiet.read()
            device, muted = speaker()
        except quiet.OlderShell as error:
            return older_shell(error)
        except quiet.Error:
            return dict(title=w.DND_UNAVAILABLE, body=w.DND_CHECK)
        except (mixer.MixerError, OSError):
            return dict(title=w.NO_AUDIO, body=w.AUDIO_SERVICE)
        if state.on and muted:
            return self.result(state)
        return self.preview(Hush(state, device, muted))

    def sample(self, change):
        if isinstance(change, Restore):
            return dict(title=w.HUSH_RESTORE, source=w.HUSH, target=w.PUT_BACK)
        title = w.HUSH_ASK
        if change.muted:
            return dict(title=w.HUSH_NOTICES, source=w.DND_NOW, target=duration(3600), body=w.DND_REVIEW)
        if change.notices.on:
            title = w.HUSH_MUTE
        return dict(title=title, source=change.device.label, target=w.HUSH_MUTED,
                    body=w.HUSH_HELD if change.notices.on else w.HUSH_SCOPE)

    def preview(self, change):
        return self.offer(change, **self.sample(change),
                          confirm=w.PUT_BACK if isinstance(change, Restore) else w.HUSH_START)

    def result(self, state):
        title = w.HUSH_UNTIL.format(end=ends(state.until)) if state.until else w.HUSH_ALREADY
        return dict(kind="result", eyebrow=w.VERIFIED, title=title,
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")] if self.active() else [])

    def commit(self, change):
        if isinstance(change, Restore):
            return self.restore(change)
        timer = None
        try:
            require(speaker() == (change.device, change.muted))
            if change.notices != quiet.read():
                return dict(title=w.DND_STALE)
            if not change.notices.on:
                timer = quiet.hold(change.notices, int(time.time()) + 3600)
            if not change.muted:
                set_muted(change.device, True)
            else:
                require(speaker() == (change.device, True))
        except quiet.Changed:
            return dict(title=w.DND_STALE)
        except quiet.Error:
            return dict(title=w.DND_UNAVAILABLE, body=w.DND_CHECK)
        except (mixer.MixerError, OSError):
            if timer:
                try:
                    quiet.resume(timer)
                except quiet.Error:
                    return dict(title=w.HUSH_FAILED, body=w.DND_CHECK)
            return dict(title=w.HUSH_FAILED, body=w.AUDIO_SERVICE)
        self.undo = Restore(timer, None if change.muted else change.device)
        try:
            state = quiet.read()
            if state.on:
                return self.result(state)
        except quiet.Error:
            pass
        return dict(title=w.HUSH_NOT_CONFIRMED, body=w.DND_CHECK,
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")])

    def restore(self, receipt):
        if receipt != self.undo:
            return dict(title=w.EXPIRED)
        if receipt.timer and receipt.timer.until > time.time():
            try:
                quiet.resume(receipt.timer)
            except quiet.Changed:
                if not receipt.device:
                    self.undo = None
                    return dict(title=w.DND_STALE)
            except quiet.Error:
                return dict(title=w.DND_UNAVAILABLE, body=w.DND_CHECK)
        self.undo = None
        if receipt.device:
            try:
                set_muted(receipt.device, False)
            except (mixer.MixerError, OSError):
                return dict(title=w.HUSH_CHECK, body=w.AUDIO_SERVICE)
        return dict(kind="result", eyebrow=w.VERIFIED, title=w.HUSH_BACK)

"""Read and time the desktop's own Afterglow. No location change, gamma client or private timer."""
from dataclasses import dataclass
import os
import re
import secrets
import time

from afterglow.lib import afterglow
from hardware.lib import equipment
from notices import quiet
from playback import duration, ends
from readings import clock
import words as w


def intent(text):
    if (re.search(r"\b(backlight|screen brightness|display brightness|monitor brightness)\b", text)
            or re.fullmatch(r"(?:what is (?:my |the )?|check (?:my |the )?)?brightness(?: level)?", text)):
        return "screen.brightness", {}
    if re.search(r"\b(screen|display|monitor)\b", text):
        if re.search(r"\b(dim|dark|bright|brightness|dimmer|dimming|brighter|washed out|hard to see)\b", text):
            return "screen.brightness", {}
        if re.search(r"\b(orange|amber|yellow|too warm|too blue|too cold|wrong colors|strange colors)\b", text):
            return "screen.status", {}
    if re.fullmatch(r"(?:bro )?(?:afterglow(?: status| why)?|why (?:is (?:my |the )?(?:screen|display) (?:so )?|"
                    r"does (?:my |the )?(?:screen|display) look (?:so )?)(?:warm|yellow|orange|red|amber)|"
                    r"why is afterglow on|is (?:the )?(?:night light|afterglow) on|what is afterglow doing)", text):
        return "screen.status", {}
    if text in {"resume afterglow", "afterglow resume", "put the screen back", "bro afterglow resume"}:
        return "screen.restore", {}
    goal, _, length = text.removeprefix("bro ").partition(" for ")
    canonical = re.fullmatch(r"(afterglow (?:on|pause)) (\d+)", goal)
    if canonical and not length:
        goal, length = canonical.groups()
    if re.fullmatch(r"(?:turn|make) (?:my |the )?(?:display|screen) (?:a little )?warm(?:er)?|"
                    r"warm (?:up )?(?:my |the )?(?:screen|display)(?: up)?|"
                    r"(?:turn on )?(?:afterglow|night light)(?: on)?", goal):
        mode = "on"
    elif re.fullmatch(r"(?:pause|turn off) (?:the )?(?:afterglow|night light)|afterglow (?:pause|off)|"
                      r"(?:(?:can i see|show me|give me|use|let me see) (?:the )?)?(?:true|real|normal) colors", goal):
        mode = "off"
    else:
        return None
    if not length:
        return "screen.durations", {"mode": mode}
    length = length.removeprefix("the next ").removeprefix("next ")
    minutes = quiet.minutes(["one", length] if length in {"hour", "minute"} else length.split())
    return "screen.time", {"mode": mode, "minutes": minutes}


@dataclass(frozen=True)
class Reading:
    state: str
    warmth: int
    shown: float
    mode: str
    until: int
    next_change: int
    ready: bool
    settings: tuple
    light: float | None = None
    revision: int = 0

    @property
    def warm(self):
        return self.state == "warming" and self.shown > 0 and self.ready

    @property
    def can_time(self):
        # A preexisting timer or an old always-on choice cannot be recreated
        # by "resume". Leave both alone, even when they appear equivalent.
        return (self.mode == "none" and self.until == 0 and self.warmth > 0 and self.ready and
                (self.state in {"off", "waiting"} or self.warm and self.next_change > 0))


def read(settle=False):
    st = afterglow.request("afterglow-status")
    if settle:
        for delay in (0.08, 0.2, 0.45, 0.85, 0.4, 0.4):
            if not st.get("pending") and not st.get("fading"):
                break
            time.sleep(delay)
            st = afterglow.request("afterglow-status")
    try:
        status, override = st["state"], st["override"]
        warmth, shown = st["warmth"], st["shown"]["warmth"]
        mode, until = override["mode"], override["until"]
        revision = override.get("revision", 0)
        next_change = st["next_change"]
        if (type(warmth) is not int or not 0 <= warmth <= 100 or type(shown) not in (int, float)
                or not 0 <= shown <= 1 or type(until) is not int or type(next_change) is not int
                or type(revision) is not int or not 0 <= revision < 2**64
                or mode not in ("none", "on", "off") or status not in
                ("off", "waiting", "warming", "paused", "held", "no_place", "refused", "unsupported")
                or type(st["fading"]) is not bool or type(st["every_evening"]) is not bool):
            raise ValueError
        ready = not st.get("pending") and not st["fading"] and not st["held_by"]
        if status == "warming":
            ready = ready and shown > 0 and bool(st["outputs"]) and all(d["ok"] is True for d in st["outputs"])
        elif status in ("off", "waiting", "paused"):
            ready = ready and shown == 0
        settings = tuple(st[k] for k in ("warmth", "every_evening", "schedule", "evening", "morning",
                                         "softness", "softness_matched", "warm_end", "place", "held_by"))
        light = st["shown"].get("light")
        if type(light) not in (int, float) or not 0 <= light <= 1:
            light = None
        return Reading(status, warmth, shown, mode, until, next_change, ready, settings, light, revision)
    except (TypeError, KeyError, ValueError):
        raise afterglow.Stop("") from None


def backlight(sys_root=None):
    if sys_root is None:
        if os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_TEST_SANDBOX"):
            return []
        sys_root = "/sys"
    return equipment.backlights(sys_root)


def brightness():
    rows = backlight()
    internal = [row for row in rows if row.internal]
    if len(internal) == 1:
        rows = internal
    if len(rows) > 1:
        return w.BRIGHT_MULTIPLE, w.BRIGHT_CONTROLS
    if not rows or rows[0].actual is None and rows[0].requested is None:
        return w.BRIGHT_UNKNOWN, w.BRIGHT_CONTROLS
    row, = rows
    label = w.BRIGHT_PANEL if row.internal else w.BRIGHT_DRIVER
    if row.actual is None:
        return w.BRIGHT_SET.format(label=label, value=row.requested), w.BRIGHT_KEYS
    title = w.BRIGHT_READ.format(label=label, value=row.actual)
    if row.requested is not None and row.requested != row.actual:
        return title, w.BRIGHT_GAP.format(value=row.requested)
    return title, w.BRIGHT_KEYS


@dataclass(frozen=True)
class Timed:
    before: Reading
    mode: str
    minutes: int = 0

    @property
    def ability(self):
        return "screen.time" if self.minutes else "screen.restore"


def same_timer(st, mode, until, settings):
    return (st.mode, st.until, st.settings) == (mode, until, settings)


def timer(mode, until, revision, ticket):
    return afterglow.request("afterglow-timer", mode, str(until), str(revision), str(ticket))


def verified(st, mode, until, settings):
    if not st.ready or not same_timer(st, mode, until, settings):
        return False
    if mode == "none":
        return (st.warm and st.next_change > 0) or st.state in {"off", "waiting"} and not st.shown
    if st.next_change != until or until <= time.time():
        return False
    if mode == "on":
        return st.warm and abs(st.shown * 100 - st.warmth) < 0.1
    return st.state == "paused" and not st.shown


class Screen:
    def __init__(self, command):
        self.command = command
        self.options = {}
        self.review = self.undo = None

    def clear(self):
        self.review = self.undo = None
        self.options.clear()

    def active(self):
        if self.undo and self.undo.before.until <= time.time():
            self.undo = None
        return self.undo

    def button(self, item, text, icon="clock"):
        key = secrets.token_hex(8)
        self.options[key] = item
        return dict(id=key, text=text, icon=icon)

    def retry(self, title, body=""):
        return dict(title=title, body=body, eyebrow=w.GLOW,
                    choices=[dict(id="screen", text=w.RETRY, icon="restore")])

    @staticmethod
    def color(st):
        if st.warm:
            return w.GLOW_WARM.format(value=round(st.shown * 100))
        return w.GLOW_PAUSED if st.mode == "off" else w.GLOW_COOL

    def describe(self, st):
        if st.state == "held":
            return self.retry(w.GLOW_HELD, w.GLOW_HELD_NEXT)
        if st.state in {"refused", "unsupported"}:
            return self.retry(w.GLOW_REFUSED, w.GLOW_RETRY)
        if st.state == "no_place":
            return self.retry(w.GLOW_NEEDS_PLACE, w.GLOW_RETRY)
        if not st.ready:
            return self.retry(w.GLOW_WAIT)
        title = self.color(st)
        if st.mode != "none" and st.until > time.time():
            body = w.GLOW_TIMER.format(end=ends(st.until))
        elif st.next_change > time.time():
            body = w.GLOW_NEXT.format(end=ends(st.next_change))
        else:
            body = w.GLOW_NO_TIMER if st.warm else w.GLOW_OFF
        choices = []
        if self.active() and self.undo.before == st:
            choices.append(self.button(self.undo, w.PUT_BACK, "undo"))
        elif st.can_time:
            choices.append(self.button("off" if st.warm else "on", w.GLOW_PAUSE if st.warm else w.GLOW_START))
        return dict(eyebrow=w.GLOW, title=title, body=body, choices=choices, command=self.command("afterglow status"))

    def brightness(self):
        title, body = brightness()
        choices = []
        try:
            st = read()
        except afterglow.Stop:
            st = None
        if st and st.warm and st.light is not None and st.light < 1:
            if st.can_time:
                body = w.GLOW_BRIGHTNESS + " " + body
                choices.append(self.button("off", w.GLOW_PAUSE))
            else:
                body = w.GLOW_DIM + " " + body
        return dict(eyebrow=w.BRIGHTNESS, title=title, body=body, choices=choices)

    def plan(self, name, mode="", minutes=0):
        if name == "screen.restore":
            return self.preview(self.undo) if self.active() else self.retry(w.GLOW_EXPIRED)
        try:
            st = read()
        except afterglow.Stop:
            return self.retry(w.SETTING_UNAVAILABLE, w.GLOW_RETRY)
        if name == "screen.status" or not st.can_time or (name == "screen.durations" and (mode == "on") == st.warm):
            return self.describe(st)
        if mode not in ("on", "off"):
            raise ValueError(mode)
        if name == "screen.durations":
            choices = [self.button(Timed(st, mode, n), duration(n * 60)) for n in (30, 60, 120)]
            title = w.GLOW_PICK.format(value=st.warmth) if mode == "on" else w.GLOW_PICK_PAUSE
            return dict(eyebrow=w.GLOW, title=title, body=w.GLOW_EARLY, choices=choices)
        if not 1 <= minutes <= 7 * 24 * 60:
            return self.retry(w.GLOW_LENGTH)
        return self.preview(Timed(st, mode, minutes))

    def code(self, change):
        if change.mode == "none":
            return self.command("afterglow resume")
        action = "on" if change.mode == "on" else "pause"
        return self.command("afterglow " + action, str(change.minutes))

    def sample(self, change):
        return dict(eyebrow=w.PREVIEW, title=self.heading(change), command=self.code(change))

    @staticmethod
    def heading(change):
        if change.mode == "none":
            return w.GLOW_END
        title = w.GLOW_TURN if change.mode == "on" else w.GLOW_TURN_OFF
        return title.format(value=change.before.warmth, length=duration(change.minutes * 60))

    def preview(self, change):
        try:
            if change.before != read():
                return self.retry(w.SETTING_STALE, w.SETTING_LEFT)
        except afterglow.Stop:
            return self.retry(w.SETTING_UNAVAILABLE, w.GLOW_RETRY)
        token = secrets.token_hex(16)
        self.review = token, change, clock() + 45
        old = change.before
        source = w.GLOW_LABEL.format(value=round(old.shown * 100)) if old.warm else w.GLOW_ORIGINAL
        target = {"on": w.GLOW_LABEL.format(value=old.warmth), "off": w.GLOW_ORIGINAL, "none": w.GLOW_USUAL}
        return dict(review=token, eyebrow=w.REVIEW, title=self.heading(change),
                    source=source, target=target[change.mode],
                    body=w.GLOW_UNDO if change.mode == "none" else w.GLOW_EARLY,
                    confirm=w.PUT_BACK if change.mode == "none" else w.SETTING_APPLY, command=self.code(change))

    def approve(self, token):
        review, self.review = self.review, None
        if not review or token != review[0] or clock() >= review[2]:
            return dict(title=w.EXPIRED, body=w.SETTING_EXPIRED)
        return self.commit(review[1])

    def commit(self, change, *, until=None):
        old, mode = change.before, change.mode
        try:
            if read() != old:
                return self.retry(w.SETTING_STALE, w.SETTING_LEFT)
        except afterglow.Stop:
            return self.retry(w.SETTING_UNAVAILABLE, w.GLOW_RETRY)
        deadline, ticket = None, 0
        try:
            if old.revision:
                # Current shells compare the receipt at the actual write. The
                # ordinary color command remains available with an older shell.
                if mode == "none":
                    deadline = 0
                else:
                    deadline = int(time.time()) + 60 * change.minutes
                    if until is not None:
                        deadline = min(until, deadline)
                        if deadline <= time.time():
                            return self.retry(w.GLOW_EXPIRED)
                    ticket = secrets.randbelow(2**63 - 1) + 1
                try:
                    timer("resume" if mode == "none" else mode, deadline, old.revision, ticket)
                except afterglow.Stop:
                    pass  # Read independently, including after a lost reply.
            elif mode == "none":
                afterglow.request("afterglow-resume")
                deadline = 0
            else:
                start = int(time.time())
                action = "afterglow-on" if mode == "on" else "afterglow-pause"
                reply = afterglow.request(action, str(change.minutes))
                receipt = reply["override"]
                until = receipt["until"]
                if (receipt["mode"] != mode or type(until) is not int
                        or not start <= until - 60 * change.minutes <= int(time.time())):
                    raise afterglow.Stop("")
                deadline = until
            st = read(settle=True)
            if (ticket and st.revision != ticket) or not verified(st, mode, deadline, old.settings):
                raise afterglow.Stop("")
        except (afterglow.Stop, KeyError, TypeError):
            return self.recover(mode, deadline, old, ticket)
        self.undo = None if mode == "none" else Timed(st, "none")
        result = dict(kind="result", eyebrow=w.VERIFIED, command=self.code(change))
        title = self.color(st)
        if mode == "none":
            return dict(result, title=w.GLOW_BACK, body=title)
        return dict(result, title=title, body=w.GLOW_ENDS.format(end=ends(deadline)),
                    choices=[self.button(self.undo, w.PUT_BACK, "undo")], deadline=deadline, deadlineAction="screen")

    def recover(self, mode, deadline, old, ticket):
        failed = self.retry(w.SETTING_FAILED, w.GLOW_RETRY)
        if mode != "none" and deadline:
            try:
                if ticket:
                    timer("resume", 0, ticket, 0)
                elif not same_timer(read(), mode, deadline, old.settings):
                    return dict(failed, body=w.SETTING_LEFT)
                else:
                    afterglow.request("afterglow-resume")
                if verified(read(settle=True), "none", 0, old.settings):
                    return dict(failed, body=w.GLOW_BACK)
            except afterglow.Stop:
                pass
        return failed

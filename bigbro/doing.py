"""What a person would otherwise press a key for: pause, open an app, another desktop, lock, sleep, a picture of the
screen. Each one either comes back or costs nothing. Shutting down and the like always wait for a hand."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from actions import Cards
import app_names
import awake
import controls
import diagnose
import players
import window_map as wm
import words as w

BOX = r"(?:(?:the|my|this) )?(?:computer|laptop|pc)"
PC = rf"(?:it|{BOX})"
TUNE = r"(?: (?:it|this|that|(?:(?:the|my) )?(?:music|song|video|movie|film|show|episode|podcast|playback|player)))?"
DESK = r"(?:desktop|workspace|desk)"
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
SAY = [(kind, re.compile(pattern)) for kind, pattern in (
    ("pause", rf"pause{TUNE}|stop (?:(?:the|my) )?(?:music|song|video|movie|film|show|podcast|playback)|stop playing"),
    ("play", rf"(?:play|resume|unpause|keep playing){TUNE}"),
    ("lock", rf"lock (?:{PC}|(?:(?:the|my|this) )?screen)|lock up"),
    ("sleep", rf"(?:go to |go back to )?sleep(?: now)?|put {PC} to sleep|suspend(?: {PC})?|sleep {PC}"),
    ("shutdown", rf"(?:power off|shut ?down|(?:power|shut) {PC} (?:off|down)|turn {BOX} off|(?:power off|shut ?down) {PC}|turn off {BOX})(?: now)?(?: i am done)?"),
    ("reboot", rf"(?:restart|reboot)(?: {PC})?(?: now)?"),
    ("logout", r"(?:sign|log) (?:me )?out(?: of bros)?|logout"),
    ("shot", r"(?:take|grab|get) (?:a |me a )?(?:screenshot|picture of (?:the|my|this) screen)|screenshot(?: this)?"),
    ("phone-off", r"(?:turn|switch) (?:off (?:the )?phone|(?:the )?phone off)"),
    ("next", rf"(?:(?:go to )?(?:the )?next {DESK}|(?:turn|spin|flip) the cube(?: right| once)?|go (?:one )?{DESK} right)"),
    ("previous", rf"(?:(?:go to )?(?:the )?(?:previous|last) {DESK}|(?:turn|spin|flip) the cube (?:left|back)|go (?:one )?{DESK} left)"),
)]
GO = re.compile(rf"(?:go to|switch to|show(?: me)?|open|take me to) (?:my |the )?{DESK} (?:number )?(\w+)")
# Turning Phone on waits for a hand, and Phone's own window has the button. So he opens it.
PHONE = re.compile(r"(?:turn|switch) (?:on (?:the )?phone|(?:the )?phone on)")
OPEN = re.compile(r"(?:open|launch|start|run)(?: up)? (?:(?:my|the|a|an) )?(.+?)(?: app| for me)?")


def intent(text):
    text = text.removeprefix("bro ")
    if PHONE.fullmatch(text) and entry("phone"):
        return "do.open", {"app": "phone"}
    for kind, pattern in SAY:
        if pattern.fullmatch(text) and (kind != "phone-off" or entry("phone")):
            return "do." + kind, {}
    if match := GO.fullmatch(text):
        number = NUMBERS.get(match[1]) or (int(match[1]) if match[1].isdecimal() else 0)
        return ("do.desk", {"number": number}) if 1 <= number <= 10 else None
    if (match := OPEN.fullmatch(text)) and entry(match[1]):
        return "do.open", {"app": match[1]}
    return None


def entry(name):
    """One installed app by that exact name, or the browser somebody uses. A near name opens nothing."""
    if name in {"browser", "web browser", "internet"}:
        try:
            name = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=1,
                                  stdin=subprocess.DEVNULL).stdout.strip().removesuffix(".desktop")
        except (OSError, subprocess.SubprocessError):
            name = ""
    found = app_names.launchers_by_name()
    app = found.get(name.casefold())
    if not app:
        named = {a for a in found.values() if a and a.name.casefold() == name.casefold()}
        app = named.pop() if len(named) == 1 else None
    return app if app and re.fullmatch(r"desktop:[\w.+-]+", app.group) else None


def dispatch(line, sig):
    reply = diagnose.compositor("dispatch", line, instance=sig)
    return bool(reply and reply.strip() == "ok")


def outside(command, sig):
    """Start it as the desktop's own child, so it outlives this window."""
    prefix = "uwsm app -- " if shutil.which("uwsm") and os.environ.get("UWSM_WAIT_VARNAMES") else ""
    return dispatch(f"hl.dsp.exec_cmd({json.dumps(prefix + command)})", sig)


def holding():
    """Programs that asked the computer to stay up. Logind names them."""
    try:
        reply = subprocess.run(["/usr/bin/busctl", "--system", "--no-pager", "--timeout=1", "--json=short", "call",
                                "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                                "ListInhibitors"], capture_output=True, text=True, timeout=2, stdin=subprocess.DEVNULL)
        rows = json.loads(reply.stdout)["data"][0] if reply.returncode == 0 else []
        # Our own idle switch (Caffeine) keeps the screen on. Saying “sleep” out loud outranks it.
        return tuple(sorted({app_names.clean(who, 48) or w.DO_SOMETHING for what, who, _, mode, *_ in rows
                             if mode.startswith("block") and "sleep" in what.split(":")}))
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError):
        return ()


@dataclass(frozen=True)
class Do:
    kind: str
    app: object = None       # the program to open, or the player
    desk: str = ""
    back: str = ""           # the desktop to return to
    apps: tuple = ()         # who holds sleep back
    undo: bool = False

    @property
    def ability(self):
        return "do." + self.kind

    @property
    def guard(self):
        return "held" if self.apps else ""


class Doing(Cards):
    label = w.DO_LABEL
    intent = staticmethod(intent)
    shortcuts = {}

    def active(self):
        return self.undo

    def fail(self, title, body=""):
        return dict(title=title, body=body, phase="failed")

    def plan(self, name, *, app="", number=0):
        kind = name.removeprefix("do.")
        if kind in ("pause", "play"):
            found = players.playing() if kind == "pause" else players.paused()
            if not found:
                return dict(title=w.DO_NOT_PLAYING if kind == "pause" else w.DO_NOTHING_PAUSED)
            if len(found) > 1:
                return dict(title=w.DO_WHICH_PLAYER, choices=[self.button(p.app, Do(kind, p), "wave-sine") for p in found[:3]])
            return self.preview(Do(kind, found[0]))
        if kind == "open":
            return self.preview(Do(kind, entry(app)))
        if kind in ("next", "previous", "desk"):
            layout = wm.snapshot()
            if not layout:
                return self.fail(w.WINDOW_MISSING)
            here = layout.here.desk
            if kind == "desk" and here == str(number):
                return dict(title=w.DO_DESK_HERE.format(number=number))
            return self.preview(Do(kind, desk={"next": "m+1", "previous": "m-1"}.get(kind, str(number)), back=here))
        return self.preview(Do(kind, apps=holding() if kind == "sleep" else ()))

    def sample(self, do):
        facts = dict(app=getattr(do.app, "name", "") or getattr(do.app, "app", ""), number=do.desk.removeprefix("name:"),
                     apps=w.join_names(list(do.apps)) if do.apps else "")
        title = w.DO_BACK if do.undo and do.desk else w.DO_ASK["held" if do.apps else do.kind]
        return dict(title=title.format(**facts), body=w.DO_BODY.get(do.kind, ""), spoken=title.format(**facts))

    def preview(self, do):
        return self.offer(do, **self.sample(do), confirm=w.DO_CONFIRM["back" if do.undo and do.desk else do.kind])

    def commit(self, do):
        self.undo = None
        try:
            return getattr(self, {"next": "go", "previous": "go", "desk": "go", "pause": "player", "play": "player",
                                  "shutdown": "leave", "reboot": "leave", "logout": "leave", "phone-off": "phone"}.get(do.kind, do.kind))(do)
        except (OSError, subprocess.SubprocessError, players.Unavailable):
            return self.fail(w.SETTING_FAILED)

    def result(self, do, **more):
        title = w.DO_DONE[do.kind].format(app=getattr(do.app, "name", "") or getattr(do.app, "app", ""),
                                          number=do.desk.removeprefix("name:"))
        choices = [self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else []
        return dict(dict(kind="result", eyebrow=w.VERIFIED, title=title, choices=choices), **more)

    def player(self, do):
        after = players.apply(do.app)
        if not after:
            return self.fail(w.DO_PLAYER_CHANGED)
        self.undo = Do("play" if do.kind == "pause" else "pause", after, undo=True)
        return self.result(do)

    def go(self, do):
        sig = wm.state.hypr_sig()
        target = json.dumps(do.desk)
        if not sig or not dispatch("hl.dsp.focus({ workspace = " + target + " })", sig):
            return self.fail(w.SETTING_FAILED)
        time.sleep(.05)
        now = wm.snapshot()
        if not now or now.here.desk == do.back:
            return self.fail(w.DO_DESK_EDGE)
        self.undo = Do("desk", desk=do.back, back=now.here.desk, undo=True)
        return dict(self.result(do), title=w.DO_DONE["desk"].format(number=now.here.desk.removeprefix("name:")))

    def open(self, do):
        sig = wm.state.hypr_sig()
        ident = do.app.group.removeprefix("desktop:")
        if not sig or not outside("gtk-launch " + ident, sig):
            return self.fail(w.SETTING_FAILED)
        return self.result(do, handoff=True)  # its window needs the keyboard

    def phone(self, do):
        """Phone shuts at once, and then asks for the password that takes its firewall helper out."""
        on = Path(os.environ.get("HYPRBRO_STATE") or Path.home() / ".local/state/hyprbro") / "phone" / "on"
        if not outside(f"{controls.ROOT / 'bin/bro'} phone off", wm.state.hypr_sig()):
            return self.fail(w.SETTING_FAILED)
        until = time.monotonic() + 4
        while on.exists() and time.monotonic() < until:
            time.sleep(.05)
        return self.fail(w.SETTING_FAILED) if on.exists() else self.result(do, handoff=True)  # the card needs the keyboard

    def lock(self, do):
        binary = awake.bouncer()
        if binary:
            awake.call(binary, "lock", "-d", lock=True)
            if awake.call(binary, "lock", "--status") == "locked":
                return self.result(do, handoff=True)
        return self.fail(w.DO_NO_LOCK, w.AWAKE_LOCK_CHECK)

    def power(self, action):
        return outside(f"{controls.ROOT / 'bin/bro'} peace {action}", wm.state.hypr_sig())

    def sleep(self, do):
        if holding() != do.apps:
            return self.fail(w.CHANGED)
        # The card named who holds it back and somebody said yes, so the power menu doesn't ask that again.
        return self.result(do, handoff=True) if self.power("sleep" + " --force" * bool(do.apps)) else self.fail(w.SETTING_FAILED)

    def leave(self, do):
        return self.result(do, handoff=True) if self.power(do.kind) else self.fail(w.SETTING_FAILED)

    def shot(self, do):
        # He is on the screen himself, so the picture waits until he has gone.
        if not outside("sh -c 'sleep 0.6; exec noctalia msg screenshot-fullscreen'", wm.state.hypr_sig()):
            return self.fail(w.SETTING_FAILED)
        return self.result(do, handoff=True)

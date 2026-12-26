"""Do Not Disturb belongs to the running shell, including the expiry and the manual switch."""
from dataclasses import dataclass
import json
import os
import re
import secrets
import subprocess
import time

MAX_MINUTES = 7 * 24 * 60


class Error(ValueError):
    pass


class Changed(Error):
    pass


class OlderShell(Error):
    def __init__(self, on):
        self.on = on
        super().__init__("The timer isn’t available in this session. Press Super+X to switch Do Not Disturb on or off.")


class Unconfirmed(Error):
    def __init__(self, restored=False):
        self.restored = restored
        super().__init__("I couldn’t confirm that.")


@dataclass(frozen=True)
class Status:
    on: bool
    until: int
    revision: int


def _message(*args):
    shell = os.environ.get("HYPRBRO_NOCTALIA")
    if not shell and (os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_TEST_SANDBOX")):
        raise Error("Open Top Shelf to check Do Not Disturb.")
    try:
        return subprocess.run([shell or "noctalia", "msg", *map(str, args)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=2, check=False)
    except (OSError, subprocess.SubprocessError):
        raise Error("Open Top Shelf to check Do Not Disturb.") from None


def open_switch():
    reply = _message("panel-open", "hyprbro/topshelf:shelf")
    return not reply.returncode and reply.stdout.strip() == b"ok"


def _call(*args):
    reply = _message("notification-quiet", *args)
    if not args and (reply.returncode or reply.stdout.lstrip().startswith(b"error:")):
        # A working ordinary switch with no timer is different from an unavailable shell.
        switch = _message("notification-dnd-status")
        if not switch.returncode and switch.stdout.strip() in (b"on", b"off"):
            raise OlderShell(switch.stdout.strip() == b"on")
    try:
        if reply.returncode:
            raise ValueError
        info = json.loads(reply.stdout)
        on, until, rev = (info[k] for k in ("on", "until", "revision"))
        if (type(on) is not bool or type(until) is not int or type(rev) is not int or not 0 < rev < 2**64
                or not 0 <= until <= 2**34 or until and not on):
            raise ValueError
        return Status(on, until, rev)
    except (ValueError, TypeError, KeyError):
        raise Error("Open Top Shelf to check Do Not Disturb.") from None


def read():
    return _call()


def resume(previous):
    """The shell checks the ticket atomically. A later manual choice has no matching ticket."""
    if not previous.until or previous != read():
        raise Changed("Check the current Do Not Disturb timer.")
    try:
        _call(0, previous.revision, 0)
    except Error:
        pass  # A missing reply alone does not say what happened.
    try:
        result = read()
    except Error:
        raise Unconfirmed() from None
    if result.until or result.revision == previous.revision:
        raise Unconfirmed()
    return result


def hold(previous, until):
    if type(until) is not int or not 0 < until - int(time.time()) <= MAX_MINUTES * 60:
        raise Error("Choose up to seven days.")
    if previous.on or previous != read():
        raise Changed("Check Do Not Disturb before starting a timer.")
    ticket = secrets.randbelow(2**63 - 1) + 1
    expected = Status(True, until, ticket)
    try:
        _call(until, previous.revision, ticket)
    except Error:
        pass
    try:
        actual = read()
        if actual == expected:
            return actual
        if actual.revision != ticket:
            if actual != previous:
                raise Changed("Check the current Do Not Disturb timer.")
            raise Unconfirmed()
    except (Changed, Unconfirmed):
        raise
    except Error:
        pass
    # Roll back only this hold, even if the readback timed out. The shell
    # refuses the request if the person replaced it from Top Shelf.
    try:
        _call(0, ticket, 0)
    except Error:
        pass
    try:
        restored = not read().on
    except Error:
        restored = False
    raise Unconfirmed(restored)


def minutes(words):
    from lingo import grammar
    # Keep this a whole, affirmative duration. The general Lingo parser
    # accepts hyphenated numbers and rounds fractions of seconds down.
    value = " ".join(words)
    if not re.fullmatch(r"[a-z]{1,12} [a-z]{1,9}|half an hour|[0-9]{1,6} *[a-z]{0,9}|"
                        r"[0-9]{1,3}\.(?:[05]|[27]5) *(?:h|hours?)", value):
        return 0
    try:
        seconds = grammar.duration_seconds(words)
    except (ValueError, OverflowError):
        return 0
    if not seconds or seconds % 60 or not 60 <= seconds <= MAX_MINUTES * 60:
        return 0
    return seconds // 60


def start(minutes):
    if type(minutes) is not int or not 1 <= minutes <= MAX_MINUTES:
        raise Error("Choose between 1 and 10080 minutes.")
    return hold(read(), int(time.time()) + minutes * 60)


def page(state):
    """What the Quiet time page says at the top. Only the button that can do something now is on it."""
    if state.until:
        soon = state.until - time.time() < 20 * 3600
        return {"title": time.strftime("Quiet until " + ("%-I:%M %p" if soon else "%a, %-I:%M %p"), time.localtime(state.until)),
                "detail": "Pop-ups and their sounds wait. Priority alerts still come through.",
                "lamps": [1, 1], "hide": ["quiet"], "until": state.until}
    if state.on:
        return {"title": "Do Not Disturb is on", "detail": "Press Super+X to switch it off.",
                "lamps": [1, 1], "hide": ["quiet", "resume"]}
    return {"title": "Quiet time is off", "detail": "Notifications pop up as they arrive.", "lamps": [1, 0], "hide": ["resume"]}


def describe(state):
    if state.until:
        return time.strftime("Do Not Disturb is on until %a, %b %-d at %-I:%M %p.", time.localtime(state.until))
    return "Do Not Disturb is on." if state.on else "Do Not Disturb is off."

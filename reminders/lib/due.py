"""When a reminder comes due, and what a person can do with one."""
from dataclasses import replace
from datetime import datetime, timedelta
import fcntl
import json
import sys
import time

import book
import clockwork
import when

LATE = 60               # seconds: later than this and the card says when it was due
LOOK = 300              # quiet time can be ended by hand, so something held looks again this often
ALARM = 300             # an alarm gives up its sound after five minutes; its card stays
ALWAYS = ("alarm", "timer")     # asking for one of these is asking for it, also in quiet time
MOST = 100


def ring(now=None):
    """Mark what is due, set the clock for the rest, and show it. Safe to run at any time."""
    now = now or datetime.now()
    quiet = None
    fresh = []
    with book.change() as items:
        for item in items:
            at = item.next()
            if at and book.epoch(at) <= book.epoch(now) + .5:
                last = at
                while item.every and book.epoch(at) <= book.epoch(now) + .5:
                    last, at = at, when.following(item.every, at)
                item.at, item.due = book.stamp(at), book.stamp(last)
                item.late = book.epoch(now) - book.epoch(last) > LATE
            elif not item.held or item.held > time.time() + 1:
                continue
            if not item.loud and item.kind not in ALWAYS:
                quiet = quiet or clockwork.quiet()
                if quiet[0]:
                    item.held = round(min(quiet[1] + 1 if quiet[1] else 2**40, time.time() + LOOK))
                    continue
            item.held = 0
            fresh.append(item.id)
    announce(fresh)
    return fresh


def announce(fresh):
    """The bar has the card for these. Without a bar each gets an ordinary notice."""
    if not fresh:
        return
    if not clockwork.tell("reminder-due"):
        for item in book.read():
            if item.id in fresh:
                clockwork.notice(title(item), when_due(item, datetime.now()))
    if clockwork.locked():
        kinds = {item.kind for item in book.read() if item.id in fresh}
        clockwork.signal(next(kind for kind in ("alarm", "timer", "reminder") if kind in kinds or kind == "reminder"))
    clockwork.sound(fresh)


def title(item):
    return item.what[:1].upper() + item.what[1:] or {"timer": "Time's up", "alarm": "Alarm"}.get(item.kind, "Reminder")


def when_due(item, now):
    if item.late:
        return f"It was due {when.exact(item.rang(), now)}."
    return f"That was {when.span(item.length)}." if item.kind == "timer" and item.length else f"{when.exact(item.rang(), now)[:1].upper()}{when.exact(item.rang(), now)[1:]}."


def start(on):
    """The screen was unlocked, or the charger went in. The first look only notes that the person left."""
    here = not clockwork.locked() if on == "back" else clockwork.charging() is not False
    now, fresh = datetime.now(), []
    waiting = [item for item in book.read() if item.on == on and not item.due]
    if not any(item.away == here for item in waiting):
        return []
    with book.change() as items:
        for item in items:
            if item.on != on or item.due:
                continue
            if here and item.away:
                item.due = book.stamp(now.replace(microsecond=0))
                fresh.append(item.id)
            item.away = not here
    announce(fresh)
    return fresh


def catch_up():
    """Sign-in: set the clock, and show what was due while the PC was off. Signing in is coming back."""
    with book.change(rearm=True) as items:
        for item in items:
            if item.on == "back":
                item.away = True
            elif item.on == "power":
                item.away = item.away or clockwork.charging() is False
    ring()
    start("back")
    start("power")


# ------------------------------------------------------------------------------------------- answers

def add(asks, now):
    made = [book.new(ask, now) for ask in asks]
    with book.change() as items:
        if len(items) + len(made) > MOST:
            raise book.Full(f"There are {MOST} already. Remove one first.")
        items.extend(made)
    for item in made:
        if item.kind == "timer":    # the bar says that one started
            clockwork.tell("timer", json.dumps({"title": title(item) if item.what else "Timer", "value": item.length}, ensure_ascii=False))
    return made


def put(kept):
    """Back as they were. One that came due meanwhile rings now."""
    with book.change() as items:
        there = {item.id for item in kept}
        items[:] = [item for item in items if item.id not in there] + [replace(item) for item in kept]


def forget(ids):
    with book.change() as items:
        gone = [replace(item) for item in items if item.id in ids]
        items[:] = [item for item in items if item.id not in ids]
    return gone


def change(ids, make):
    out = []
    with book.change() as items:
        for n, item in enumerate(items):
            if item.id in ids:
                items[n] = make(item)
                out.append(items[n])
    return out


def done(ids):
    """Answered. One that repeats stays for its next time."""
    with book.change() as items:
        before = [replace(item) for item in items if item.id in ids and item.due]
        for item in list(items):
            if item.id in ids and item.due:
                if item.every:
                    item.due, item.late, item.held = "", False, 0
                else:
                    items.remove(item)
    return before


def again(ids, at):
    """The same thing at another time. One that repeats keeps its own times, and this is one more."""
    out = []
    with book.change() as items:
        for item in list(items):
            if item.id not in ids:
                continue
            later = replace(item, at=book.stamp(at), every="", on="", due="", late=False, held=0, away=False, length=0)
            if item.kind == "timer":
                later.length = round(book.epoch(at) - time.time())
            if item.every:
                item.due, item.late, item.held = "", False, 0
                later.id = book.Item().id
            else:
                items.remove(item)
            items.append(later)
            out.append(later)
    return out


def tomorrow(item, now):
    """Tomorrow at the time it was for."""
    due = when.local(item.rang() or now)
    return when.real((now + timedelta(days=1)).replace(hour=due.hour, minute=due.minute, second=0, microsecond=0, tzinfo=None))


# --------------------------------------------------------------------------------------------- sound

def sounds():
    """(the riding pack's sound for ordinary reminders or None, the sound an alarm always has, volume)"""
    sys.path.insert(0, str(clockwork.ROOT / "boombox"))
    import settings
    try:
        data = settings.load()
        plain = settings.selected(data, "notification")
        always = plain or settings.selected(data, "notification", preview=True) or settings.cue("glass", "notification")
        return plain, always, data["volume"] or 0, settings
    except (OSError, ValueError):
        clip = settings.cue("glass", "notification")
        return clip, clip, settings.VOLUME, settings


def sound(ids):
    """Once for a reminder, three times for a timer, and an alarm until somebody answers or unlocks."""
    with open(book.runtime() / "reminders.sound", "w") as turn:
        fcntl.flock(turn, fcntl.LOCK_EX)
        plain, always, volume, settings = sounds()
        was_locked, began, count = clockwork.locked(), time.monotonic(), 0
        while mine := [i for i in book.read() if i.id in ids and i.due]:
            kinds = {item.kind for item in mine}
            alarm = "alarm" in kinds and time.monotonic() - began < ALARM and not (was_locked and not clockwork.locked())
            if not alarm and count >= (3 if "timer" in kinds else 1):
                return
            # An alarm sounds with the notification sound switched off, too. Turned right down it is still heard.
            clip = always if "alarm" in kinds else plain
            if not clip or not clockwork.program("pw-play"):
                return
            clockwork.run("pw-play", *settings.play_args(clip, max(volume, 40) if "alarm" in kinds else volume)[1:],
                          wait=settings.playback_timeout(clip) + 2)
            count += 1
            time.sleep(1.2 if alarm else .5)

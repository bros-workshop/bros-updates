"""Reminders, timers and alarms by asking. reminders/lib reads the sentence, keeps them and has systemd ring them, so
closing Big Bro, or the whole desktop, takes nothing away."""
from dataclasses import dataclass, replace
from datetime import datetime
import re
import shlex
import time

from actions import Cards
import book
import clockwork
import say
import when
import words as w

KINDS = {"timer": w.TIMER, "alarm": w.ALARM}
ADDS = {"timer": w.TIMER_START, "alarm": w.ALARM_SET}
FAILED = {"timer": w.TIMER_FAILED, "alarm": w.ALARM_FAILED}
PARTS = ((r"morning|a\.?m", range(0, 12)), (r"noon|afternoon", range(12, 17)), (r"evening|night|tonight", range(17, 24)), (r"p\.?m", range(12, 24)))
UNNAMED = 60    # seconds the next words can still say what a reminder is about


@dataclass(frozen=True)
class Change:
    plan: say.Plan | None = None
    said: str = ""         # the sentence, for a terminal
    back: str = ""         # Put back: the change it undoes

    @property
    def ability(self):
        return "timer.restore" if self.back else "timer.cancel" if self.plan.verb in ("forget", "done") else "timer.ask"

    @property
    def guard(self):
        """Clearing several reminders waits for a hand. Timers are over soon anyway, so “cancel all timers” is one thing."""
        ids = self.plan.ids if self.plan and self.plan.verb == "forget" else ()
        return "several" if len(ids) > 1 and any(i.kind != "timer" for i in book.read() if i.id in ids) else ""

    def command(self):
        return shlex.join(["bro", "remind", "undo"] if self.back else ["bro", *say.clean(self.said).split()] if self.said else ["bro", "remind"])


def sayable(said):
    """The terminal takes the sentence as it is; anything that isn't one of ours starts with remind."""
    return said if re.match(r"(?:remind|set|start|wake|cancel|show|move|forget)\b", say.clean(said), re.I) else f"remind {said}"


def shown(text):
    """A line of his as a title: no full stop."""
    return text.removesuffix(".")


def typeset(view):
    """The list's own words use a typewriter apostrophe, for the terminal."""
    return {k: v.replace("'", "’") if k in ("title", "body", "spoken") and v else v for k, v in view.items()}


def called(item):
    """“tea timer”, “10-minute timer”, “alarm”: how to point at one."""
    length = re.sub(r"(\d+) (\w+?)s?\b", r"\1-\2", when.span(item.length)) if item.kind == "timer" else ""
    return f"{item.what or length} {'reminder' if item.kind == 'reminder' else item.kind}".strip()


def titled(item):
    return say.big(item.what) or KINDS.get(item.kind, w.REMINDER)


class Timers(Cards):
    label = w.TIMER
    shortcuts = {"timer-list": ("timer.list", {})}

    def __init__(self, command):
        super().__init__(command)
        self.asked = None       # the question on the card
        self.unnamed = None     # a reminder just set without a word about what, and until when that can be said
        self.turn = 0

    def clear(self):
        super().clear()
        self.asked = None

    def intent(self, text):
        return ("timer.ask", {"text": text}) if say.hear(text) else None

    # ------------------------------------------------------------------------------------------- answers

    def reply(self, raw):
        """The answer to our own question, or None. “Tea” and “the twenty minute one” only count beside “Which one?”."""
        plan = self.asked
        if len(raw) > 240 or "\n" in raw:
            return None
        said = say.clean(raw).strip(" .?!,")
        if plan and plan.choices and (found := self.chosen(re.sub(r"^(?:the|my|that|it's) | ones?$", "", said, flags=re.I), plan.choices)):
            return self.preview(Change(found, raw))
        if plan and plan.ask and (sentence := self.answer(plan.ask, said)):
            return self.preview(Change(say.hear(sentence), sentence))
        return self.name(said) if re.match(r"(?:to|about|that|of)\b", said, re.I) else None

    def answer(self, ask, said):
        """Our question again as a whole sentence, with the time these words give."""
        said = re.sub(r"^(?:for|at|make it|how about|let's say)\s+", "", said, flags=re.I)
        if ask.kind == "timer":
            return f"set a timer for {said}" + (f" for {ask.what}" if ask.what else "") if say.length_of(said) else None
        if not say.timed(said, datetime.now().replace(microsecond=0)):
            return None
        lead = "at " if re.match(when.HOUR, said, re.I) else ""
        return f"wake me {lead}{said}" if ask.kind == "alarm" else f"remind me {lead}{said}" + (f" to {ask.what}" if ask.what else "")

    @staticmethod
    def chosen(said, choices):
        """The one of these a person means, by its name, its length or its hour."""
        said = said.lower()
        items = {item.id: item for item in book.read()}
        if re.fullmatch(r"(?:all|both|every|all of them|both of them|everything)", said):
            several = [c for _, c in choices if c.verb == "forget"]
            return say.forgetful([items[i] for c in several for i in c.ids if i in items], datetime.now(), all_of=True) if several else None
        tokens = set(re.findall(r"[\w:']+", said.replace("o'clock", "")))
        hours = next((hours for words, hours in PARTS if re.fullmatch(rf"(?:in the |at |this )?(?:{words})", said)), ())
        secs, found = say.length_of(said), []
        for label, choice in choices:
            its = [items[i] for i in choice.ids if i in items]
            at = choice.ask and choice.ask.at
            if (tokens and tokens <= set(re.findall(r"[\w:']+", label.lower())) or at and when.local(at).hour in hours
                    or secs and (secs == choice.seconds or any(secs == i.length for i in its))
                    or its and tokens and say.which(said, its, "", datetime.now())):
                found.append(choice)
        return found[0] if len(found) == 1 else None

    def name(self, said):
        """What the reminder that was just set is about."""
        ident, until = self.unnamed or ("", 0)
        item = next((i for i in book.read() if i.id == ident and not i.what), None)
        what = re.sub(r"^(?:to|about|that|of|it's|it is)\s+", "", say.clean(said).strip(" .?!,"), flags=re.I)
        if not item or time.monotonic() > until or not what or len(what) > 120:
            return None
        ask = when.Ask(kind=item.kind, what=what, at=item.next(), every=item.every, on=item.on, loud=item.loud)
        return self.preview(Change(say.Plan("move", ask=ask, ids=[ident], kind="named")))

    def active(self):
        if self.undo and self.undo.back != book.mark():
            self.undo = None
        return self.undo

    def plan(self, name, text="", seconds=0, label="", which=""):
        if name == "timer.restore" and self.active():
            return self.preview(self.undo)
        said = {"timer.set": f"set a timer for {seconds} seconds" + (f" for {label}" if label else ""),
                "timer.choices": "set a timer", "timer.cancel": f"cancel the {which} timer" if which else "cancel the timer",
                }.get(name, "show my reminders") if name != "timer.ask" else text
        return self.preview(Change(say.hear(said) or say.hear("show my reminders"), sayable(said)))

    # ------------------------------------------------------------------------------------------- cards

    def coming(self, ask, done, seconds=0):
        """What is set, or is about to be: its real day and time."""
        now = datetime.now()
        at = when.span(seconds) if seconds else say.coming(ask, now)
        facts = dict(when=at, When=say.big(at), what=ask.what, title=say.big(ask.what) or w.TIMER, length=at)
        if ask.kind == "timer":
            if done:    # the line heard most takes turns
                self.turn += 1
            lines = ((w.TIMER_SAY_SET_NAMED if ask.what else w.TIMER_SAY_SET)[self.turn % 3] if done
                     else w.TIMER_SAY_START_NAMED if ask.what else w.TIMER_SAY_START)
            return dict(title=w.SETTING_DONE.format(title=facts["title"], value=at), spoken=lines.format(**facts),
                        body=w.TIMER_ENDS.format(end=when.clock(ask.at)) if done else w.TIMER_RINGS)
        if ask.kind == "alarm":
            return dict(title=w.SETTING_DONE.format(title=say.big(ask.what) or w.ALARM, value=at), body=w.ALARM_SET_BODY,
                        spoken=w.ALARM_SAY_SET.format(**facts))
        body = w.REMINDER_NEXT.format(when=when.exact(ask.at, now)) if ask.every else w.REMINDER_SET_BODY
        if ask.loud:
            body = w.REMINDER_LOUD
        elif ask.at and (quiet := clockwork.quiet())[0] and (not quiet[1] or book.epoch(ask.at) < quiet[1]):
            body = w.REMINDER_QUIET
        if not ask.what:
            return dict(title=facts["When"], body=body, spoken=facts["When"] + ".")
        return dict(title=w.REMINDER_SET.format(**facts), body=body, spoken=w.REMINDER_SAY_SET.format(**facts))

    @staticmethod
    def lines(items):
        now = datetime.now()
        return "\n".join(f"{titled(i)}: {say.about(i, now)}" for i in sorted(items, key=book.order))

    def going(self, items, done):
        """What is taken off the list, before and after."""
        now, first = datetime.now(), items[0]
        if all(i.kind == "timer" for i in items):
            one = len(items) == 1
            facts = dict(name=called(first), count=len(items), end=when.clock(first.next() or now))
            spoken = ((w.TIMER_SAY_CANCELED if one else w.TIMER_SAY_CANCELED_ALL) if done else
                      (w.TIMER_SAY_CANCEL if one else w.TIMER_SAY_CANCEL_ALL))
            return dict(title=w.SETTING_DONE.format(title=", ".join(map(titled, items)), value=w.OFF), spoken=spoken.format(**facts),
                        body=(w.TIMER_CANCELED if one else w.TIMER_CANCELED_ALL).format(**facts) if done else "")
        if len(items) > 1:
            spoken = w.REMINDER_SAY_CLEARED.format(count=len(items))
            title = shown(spoken) if done else w.SETTING_DONE.format(title=w.REMINDERS, value=len(items))
            return dict(title=title, body=self.lines(items), **({"spoken": spoken} if done else {}))
        at = say.about(first, now)
        line = w.REMINDER_SET.format(When=say.big(at), what=first.what or KINDS.get(first.kind, w.REMINDER).lower())
        return dict(title=shown(w.REMINDER_SAY_REMOVED), body=line, spoken=w.REMINDER_SAY_REMOVED) if done else dict(title=line, body="")

    def face(self, plan, items=(), done=False):
        """One view for before and after, so what a person agreed to is what they are told."""
        ask, now = plan.ask, datetime.now()
        if plan.verb == "add":
            return self.coming(ask, done, plan.seconds)
        if plan.verb == "forget":
            return self.going(items, done)
        if plan.verb == "done":
            again = [i for i in items if i.every]
            line = w.REMINDER_SAY_DONE_REPEATS.format(when=when.exact(again[0].next(), now)) if again else w.REMINDER_SAY_DONE
            return dict(title=shown(line.partition(". ")[0]), spoken=line,
                        body=w.REMINDER_NEXT.format(when=when.exact(again[0].next(), now)) if again else say.big(items[0].what))
        if plan.verb == "again":
            at = say.coming(ask, now)
            return dict(title=w.REMINDER_SNOOZED.format(when=at), body=say.big(ask.what), spoken=w.REMINDER_SAY_SNOOZED.format(when=at))
        if plan.verb == "move" and ask.kind != "timer" and plan.kind != "named":
            line = w.REMINDER_SAY_MOVED.format(when=say.coming(ask, now))
            return dict(title=shown(line), body=say.big(ask.what), spoken=line)
        if plan.verb == "move" and plan.kind == "named":
            return self.coming(ask, done)
        length = say.coming(ask, now) if ask else when.span(book.epoch(items[0].next()) + (0 if done else plan.seconds) - book.epoch(now))
        name = items[0].what if items else ""
        return dict(title=w.SETTING_DONE.format(title=say.big(name) or w.TIMER, value=w.TIMER_LEFT.format(length=length)), body="",
                    spoken=(w.TIMER_SAY_LEFT_NAMED if name else w.TIMER_SAY_LEFT).format(title=say.big(name), length=length))

    def question(self, plan):
        """What he has to know first."""
        ask, now = plan.ask, datetime.now()
        kind = ask.kind if ask else plan.kind
        choices = [self.button(label, Change(choice, label)) for label, choice in plan.choices[:4]]
        view = dict(eyebrow=KINDS.get(kind, w.REMINDER), title=plan.text, body=say.big(ask.what) if ask else "", command="bro remind", choices=choices)
        if plan.which:
            items = [i for i in book.read() if any(i.id in c.ids for _, c in plan.choices)]
            names = [i.what or (f"the {called(i).removesuffix(' timer')} one" if i.kind == "timer" else f"the {when.clock(i.next())} one" if i.next()
                                else "the one " + say.about(i, now)) for i in items]
            spoken = (w.TIMER_SAY_WHICH.format(names=say.big(", ".join(names[:-1]) + " or " + names[-1])) if 1 < len(names) < 4
                      else w.TIMER_SAY_WHICH_MANY.format(count=len(names)))
            kinds = {i.kind for i in items}
            return dict(view, eyebrow=KINDS.get(kinds.pop(), w.REMINDER) if len(kinds) == 1 else w.REMINDERS,
                        title=w.TIMER_WHICH, prompt=w.TIMER_WHICH, spoken=spoken, body="" if len(items) <= 4 else self.lines(items))
        if ask and ask.kind == "timer" and ask.why == "length":
            return dict(view, title=w.TIMER_ASK, body=w.TIMER_ASK_BODY, spoken=w.TIMER_ASK)
        if len(plan.choices) == 2:
            first, second = (label for label, _ in plan.choices)
            return dict(view, title=w.REMINDER_EITHER, spoken=w.REMINDER_SAY_EITHER.format(first=first, second=say.lower(second)))
        if ask and ask.why == "when":
            return dict(view, title=w.REMINDER_WHEN if ask.kind == "reminder" else w.REMINDER_SAY_WHEN, spoken=w.REMINDER_SAY_WHEN)
        return view

    def listed(self, plan):
        items = say.chosen(book.read(), plan.kind, plan.day) if not plan.ids else [i for i in book.read() if i.id in plan.ids]
        now, timers = datetime.now(), plan.kind == "timer"
        if not items:
            none = w.TIMER_SAY_NONE if timers else w.ALARM_NONE if plan.kind == "alarm" else w.REMINDER_SAY_NONE
            return dict(eyebrow=KINDS.get(plan.kind, w.REMINDER), title=shown(none), spoken=none, command="bro remind",
                        choices=[self.button(w.TIMER_NEW, "ask")] if timers else [])
        items.sort(key=book.order)
        first, timers, at = items[0], all(i.kind == "timer" for i in items), say.about(items[0], now)
        facts = dict(title=titled(first), count=len(items), when=at, When=say.big(at), what=first.what or titled(first).lower())
        if timers:
            facts.update(length=say.left(first, now), what=say.big(first.what) or "The " + called(first))
            spoken = w.TIMER_SAY_SEVERAL if len(items) > 1 else w.TIMER_SAY_LEFT_NAMED if first.what else w.TIMER_SAY_LEFT
            title = w.SETTING_DONE.format(title=titled(first), value=w.TIMER_LEFT.format(length=facts["length"]))
            body = w.TIMER_ENDS.format(end=when.clock(first.next() or first.rang()))
        else:
            spoken = w.REMINDER_SAY_LIST if len(items) > 1 else w.REMINDER_SAY_SET
            title, body = w.REMINDER_SET.format(**facts), ""
        if len(items) > 1:
            title, body = w.SETTING_DONE.format(title=w.TIMERS if timers else w.REMINDERS, value=len(items)), self.lines(items)
        remove = lambda i: w.TIMER_CANCEL.format(name=called(i)) if timers else w.REMINDER_REMOVE if len(items) == 1 else f"Remove “{titled(i)}”"  # noqa: E731
        view = dict(eyebrow=KINDS.get(first.kind if timers or len(items) == 1 else plan.kind, w.REMINDER), title=title, body=body, spoken=spoken.format(**facts),
                    command="bro remind", choices=[self.button(remove(i), Change(say.forgetful([i], now)), "undo") for i in items[:3]])
        if first.kind == "timer" and first.next():
            view.update(deadline=int(book.epoch(first.next())), deadlineAction="timer-list")
        return view

    def items(self, plan):
        return [i for i in book.read() if i.id in plan.ids]

    def sample(self, change):
        return typeset(dict(self.returning() if change.back else self.face(change.plan, self.items(change.plan)), eyebrow=w.PREVIEW, command=change.command()))

    def returning(self):
        """What Put back would do."""
        kept, made = book.recall()
        if not kept:
            return dict(self.going(gone, False)) if (gone := [i for i in book.read() if i.id in made]) else dict(title=w.PUT_BACK)
        timers = all(i.kind == "timer" for i in kept)
        spoken = {} if not timers else dict(spoken=(w.TIMER_SAY_RETURN if len(kept) == 1 else w.TIMER_SAY_RETURN_ALL).format(name=called(kept[0]), count=len(kept)))
        return dict(title=w.PUT_BACK, body=self.lines(kept), **spoken)

    def preview(self, item):
        if item == "ask":
            item = Change(say.hear("set a timer"), "set a timer")
        if item is None:
            return typeset(self.listed(say.Plan("list")))
        plan = item.plan
        if not item.back and plan.verb == "undo" and book.mark():
            item = Change(back=book.mark())
        if item.back:
            return self.offer(item, **typeset(self.returning()), confirm=w.PUT_BACK, command=item.command())
        if plan.verb in ("list", "left") or plan.miss and not book.read():
            return typeset(self.listed(plan))
        if plan.choices or plan.miss or plan.verb == "say" or plan.ask and plan.ask.why:
            view = self.question(plan)
            self.asked = plan
            return typeset(view)
        count = len(plan.ids)
        confirm = (ADDS.get(plan.ask.kind, w.REMINDER_ADD) if plan.verb == "add" else w.REMINDER_CHANGE if plan.verb != "forget"
                   else w.TIMER_STOP if all(i.kind == "timer" for i in self.items(plan)) else w.REMINDER_REMOVE if count == 1
                   else w.REMINDER_REMOVE_ALL.format(count=count))
        return self.offer(item, **typeset(self.face(plan, self.items(plan))), command=item.command(), confirm=confirm)

    def commit(self, change):
        plan = change.plan
        before = [] if change.back else self.items(plan)
        kept, made = book.recall() if change.back else ([], [])
        gone = [i for i in book.read() if i.id in made]
        try:
            answer = say.do(say.Plan("undo") if change.back else plan)
        except (OSError, book.NotSet) as error:
            kind = plan.ask.kind if plan and plan.ask else (kept or before or [book.Item()])[0].kind
            title = shown(FAILED.get(kind, w.REMINDER_FAILED))
            body = str(error) if isinstance(error, book.Full) else w.TIMER_AGAIN
            return dict(title=title, body=body, spoken=f"{title}. {body}", phase="failed", eyebrow=KINDS.get(kind, w.REMINDER),
                        choices=[self.button(w.RETRY, None, "restore")])
        if not answer.ok:       # it rang, or somebody took it off first
            self.undo = None
            return dict(typeset(self.listed(say.Plan("list"))), kind="result")
        self.undo = Change(back=book.mark())
        if change.back:
            view = self.returned(kept) if kept else self.going(gone, True) if gone else dict(title=answer.text)
        else:
            view = self.face(replace(plan, ask=answer.ask or plan.ask), answer.items if plan.verb == "longer" else before, done=True)
        choices = [self.button(w.PUT_BACK, self.undo, "undo")]
        if answer.also:     # the other half of the day, one click away
            choices.append(self.button(w.REMINDER_OTHER.format(time=answer.also[0].split(" at ")[-1]), Change(answer.also[1])))
        first = answer.items[0] if answer.items else None
        if first and first.kind == "timer" and first.next() and (change.back and kept or not change.back and plan.verb in ("add", "move", "longer")):
            view.update(deadline=int(book.epoch(first.next())), deadlineAction="timer-list")
        if first and first.kind == "reminder" and not first.what and not change.back and plan.verb == "add":
            # It is set either way. The next words can still say what for.
            self.unnamed = first.id, time.monotonic() + UNNAMED
            view.update(body=w.REMINDER_SAY_WHAT, spoken=f"{view['spoken']} {w.REMINDER_SAY_WHAT}", prompt=w.REMINDER_SAY_WHAT)
        return dict(typeset(view), kind="result", eyebrow=w.VERIFIED, command=change.command(), choices=choices)

    def returned(self, kept):
        now, first = datetime.now(), kept[0]
        if all(i.kind == "timer" for i in kept):
            one = len(kept) == 1
            return dict(self.listed(say.Plan("list", kind="timer")),
                        spoken=(w.TIMER_SAY_BACK if one else w.TIMER_SAY_BACK_ALL).format(name=called(first), count=len(kept), length=say.left(first, now) if first.next() else ""))
        if len(kept) > 1:
            line = w.TIMER_SAY_BACK_ALL.format(count=len(kept))
            return dict(title=shown(line), body=self.lines(kept), spoken=line)
        facts = dict(When=say.big(say.about(first, now)), what=first.what or titled(first).lower())
        return dict(title=w.REMINDER_SET.format(**facts), body=w.REMINDER_SET_BODY if first.kind == "reminder" else w.ALARM_SET_BODY,
                    spoken=w.REMINDER_SAY_SET.format(**facts))

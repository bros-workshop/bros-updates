"""bro remind: reminders, timers and alarms from a terminal, the desktop and systemd."""
from datetime import datetime
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import book  # noqa: E402
import due  # noqa: E402
import say  # noqa: E402

HELP = """bro remind me at 6 to call Oz
bro remind me every Tuesday at 9 to put the bins out
bro remind me when I get back to water the plants
bro set a timer for ten minutes
bro wake me at 7

bro remind                       every reminder, the next one first
bro remind move Oz to 7
bro remind forget Oz
bro remind undo"""
ACTIONS = ("me", "move", "forget", "done", "again", "undo")
FAILED = "I couldn't set that. The part of the PC that keeps time didn't answer, so nothing is set."


def sentence(words):
    """The short forms after "bro remind", as the sentence they stand for."""
    text = " ".join(words)
    first, rest = words[0].lower(), " ".join(words[1:])
    named = re.search(rf"\b{say.NOUN}\b", text, re.I)
    if first in ("list", "show") and not rest:
        return "show my reminders"
    if first in ("forget", "remove", "delete", "cancel") and rest and not named:
        return f"forget {'all my reminders' if re.fullmatch('all|everything', rest, re.I) else f'the {rest} reminder'}"
    if first in ("move", "change") and rest and not named and not re.match(r"(?:it|that)\b", rest, re.I):
        if m := re.fullmatch(r"(.+) (to|by|back|until) (.+)", rest, re.I):
            return f"move the {m[1]} reminder {m[2]} {m[3]}"
    if first == "again":
        return f"remind me again {rest}"
    if first == "undo":
        return "undo the reminder"
    if first == "me":
        return f"remind {text}"
    return text


def hear(words):
    text = sentence(words)
    return say.hear(text) or say.hear(f"remind me {text}")


def choose(answer):
    """The person at the terminal picks one; nothing is kept until then."""
    for n, (label, _) in enumerate(answer.choices, 1):
        print(f"  {n}  {label}")
    try:
        picked = input("Which number? ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return answer.choices[int(picked) - 1][1] if picked.isdigit() and 0 < int(picked) <= len(answer.choices) else None


def spoken(words):
    words = " ".join(words).split()     # the sentence may come in quotes
    plan = hear(words)
    if not plan:
        print(f"I didn't catch a time in “{' '.join(words)}”.\n\n{HELP}", file=sys.stderr)
        return 64
    while True:
        answer = say.do(plan)
        print(answer.text)
        if not answer.choices:
            if answer.also:
                clock = answer.also[0].split(" at ")[-1]
                print(f"For {clock} instead: bro remind move it to {clock}")
            return 0 if answer.ok else 1
        if not sys.stdin.isatty():
            print("\n".join(f"  {label}" for label, _ in answer.choices))
            return 64
        plan = choose(answer)
        if not plan:
            print("Nothing is set.")
            return 0


def timer(words):
    """bro bar timer 25m pizza, bro bar timer, bro bar timer off pizza"""
    if not words:
        return spoken(["show", "my", "timers"])
    if words[0] == "off":
        rest = " ".join(words[1:])
        return spoken(["cancel", "all", "timers"] if rest in ("all", "everything") else ["cancel", "the", *words[1:], "timer"])
    length = f"{words[0]}m" if words[0].isdigit() else words[0]
    now = datetime.now().replace(microsecond=0)
    ask = say.when.read(f"set a timer for {length}", now)
    if ask.why:
        print("Say how long, like bro bar timer 25m pizza. bro bar timer off cancels it.", file=sys.stderr)
        return 1
    answer = say.do(say.adding(say.replace(ask, what=" ".join(words[1:])[:60].strip()), now), now)
    print(answer.text)
    return 0 if answer.ok else 1


def show(answer):
    print(json.dumps(say.note(answer), ensure_ascii=False))
    return 0


def main(argv):
    if not argv:
        print(say.do(say.hear("show my reminders")).text)
        return 0
    if argv[0] in ("--help", "-h", "help"):
        print(HELP)
        return 0
    first, rest = argv[0], argv[1:]
    try:
        if first == "@ring":        # systemd: something may be due
            due.ring()
        elif first in ("@back", "@power"):
            due.start(first[1:])
        elif first == "@start":     # bro-session, at sign-in
            due.catch_up()
        elif first == "@sound":
            due.sound(rest)
        elif first == "@hear":
            plan = hear(rest)
            return show(say.do(plan) if plan else say.Answer("I didn't catch a time in that.", ok=False))
        elif first == "@on":        # a day picked in the calendar, and the words
            return show(on_day(rest[0], " ".join(rest[1:])))
        elif first == "@list":      # the calendar
            print(json.dumps(rows(), ensure_ascii=False))
        elif first == "@move":
            return show(moved(rest[0], " ".join(rest[1:])))
        elif first == "@do":
            return show(say.do(say.from_json(json.loads(rest[0]))))
        elif first == "@timer":
            return timer(rest)
        elif first in ("@done", "@soon", "@tomorrow", "@forget"):
            return show(answer(first[1:], rest))
        elif first.startswith("@"):
            print(HELP, file=sys.stderr)
            return 64
        else:
            return spoken(argv)
    except book.NotSet as error:
        words = str(error) if str(error).startswith("There are") else FAILED
        if first in ("@hear", "@on", "@do", "@move", "@done", "@soon", "@tomorrow", "@forget"):
            return show(say.Answer(words, ok=False)) or 75 * (first not in ("@hear", "@on", "@do", "@move"))
        print(words, file=sys.stderr)
        return 75
    return 0


def on_day(day, words):
    """What was typed after a day was picked. A day in the words themselves counts more."""
    if not say.when.says_day(words):
        words += f" on {datetime.fromisoformat(day):%B %d %Y}"
    plan = hear([words])
    return say.do(plan) if plan else say.Answer("I didn't catch a time in that.", ok=False)


def days(item, at):
    """The days it is on. One that comes every day would mark them all, so it marks the next."""
    out = [at]
    if say.when.named(item.every) or re.search(r"week(?:$|s|end)|month|year", item.every):
        while len(out) < 60 and (out[-1] - at).days < 400:
            out.append(say.when.following(item.every, out[-1]))
    return [when.strftime("%Y-%m-%d") for when in out]


def rows():
    """Every one, with its words and the days it is on."""
    now = datetime.now()
    out = []
    for item in sorted(book.read(), key=book.order):
        at = item.rang() or item.next()
        out.append({"id": item.id, "kind": item.kind, "title": due.title(item) if item.what or not item.due else say.name(item).capitalize(),
                    "when": say.big(say.about(item, now)), "due": bool(item.due), "days": days(item, say.when.local(at)) if at else []})
    return out


def moved(ident, words):
    item = next((i for i in book.read() if i.id == ident), None)
    if not item:
        return say.Answer("That one is already gone.", ok=False)
    return say.do(say.moved(item, words, "to", datetime.now().replace(microsecond=0)))


def answer(what, ids):
    """The buttons on the card and in the calendar."""
    now = datetime.now().replace(microsecond=0)
    items = [item for item in book.read() if item.id in ids]
    if not items:
        return say.Answer("That one is already gone.", ok=False)
    if what == "forget":
        return say.do(say.forgetful(items, now))
    if what == "done":
        return say.do(say.finished(items, now))
    return say.do(say.snooze(items, say.when.moment(now, 600) if what == "soon" else due.tomorrow(items[0], now), now))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

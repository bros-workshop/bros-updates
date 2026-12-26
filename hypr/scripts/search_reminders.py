"""Reminders, timers and alarms typed into the search bar. Nothing here goes to the web.

While you type, the bar already shows the time it understood. Enter sets it, and the card says what is set.
The sentences, the list and the clock are reminders/lib, the same as `bro remind` and Big Bro.
"""
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

# Cheap to rule out: most of what is typed here is a search.
WORTH = re.compile(r"remind|forget|alarm|timer|countdown|wake|snooze|\b(?:undo|put|make|move|change|push|add|done)\b|time left", re.I)
ASKING = re.compile(r"(?:remind me|set|start|make|create|add|new|wake me|don't let me forget)\b", re.I)
CSS = """
.bell { background: alpha(@accent_bg_color, 0.22); color: @accent_color; border-radius: 999px; }
.understood { color: @accent_color; font-weight: 700; opacity: 1; }
.when { font-weight: 750; font-size: 1.32em; }
"""
KEYS = {"list": "↵ Show", "left": "↵ Show", "forget": "↵ Remove", "done": "↵ Done", "undo": "↵ Put back"}
DID = {"add": "✓ Set", "move": "✓ Changed", "again": "✓ Set", "longer": "✓ Changed", "forget": "✓ Removed", "done": "✓ Done", "undo": "✓ Put back"}


def root():
    """This checkout, or the one BrOS runs from when the script is a copy."""
    here = Path(__file__).resolve().parents[2]
    if (here / "reminders/lib/say.py").is_file():
        return here
    named = os.environ.get("HYPRBRO_ROOT")
    if not named:
        try:
            named = subprocess.run([str(Path.home() / ".local/bin/bro"), "--root-path"], capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            named = ""
    return Path(named) if named and (Path(named) / "reminders/lib/say.py").is_file() else None


def engine():
    """The list's own code, loaded the first time a sentence could be for it. None on a PC without it."""
    if "say" not in sys.modules:
        if not (base := root()):
            return None
        sys.path.append(str(base / "reminders/lib"))
    import say
    return say


def hear(text):
    """What this sentence asks for, or None when it is a search."""
    if not WORTH.search(text) or len(text) > 240 or not (say := engine()):
        return None
    plan = say.hear(text)
    if plan and plan.verb == "add" and not ASKING.match(say.clean(text)):
        # "Timer 555 circuit" and "best alarm clock" are searches. "Ten minute timer" and "alarm at 7" are not.
        if plan.ask.why or plan.ask.what and plan.ask.kind != "timer":
            return None
    if plan and plan.ask and plan.ask.why == "event" and re.match(r"wake", say.clean(text), re.I):
        return None     # "Wake me up when September ends"
    return plan


def parts(text):
    """“Today at 6 PM: call Oz.” as the time and the rest."""
    head, _, rest = text.replace("'", "’").partition(": ")
    return head.rstrip("."), (rest[:1].upper() + rest[1:]).rstrip(".")


def label(text, *classes, **more):
    out = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=10, **more)
    for name in classes:
        out.add_css_class(name)
    return out


class Reminders:
    """The part of the search bar that sets and lists them."""

    def __init__(self, bar):
        self.bar = bar
        self.plan = None        # what the words on the bar ask for
        self.rows = []          # (title, plan): what the highlighted row does
        self.undo = False
        self.setting = False    # rows are answers to a question, not the list

    # ---- typing ----------------------------------------------------------------
    def typed(self, text):
        """The bell and the understood time, before Enter."""
        self.plan = None if self.bar.chip_engine else hear(text)
        return self.plan

    def hint(self):
        plan = self.plan
        if plan.verb in ("add", "move", "again", "longer") and not plan.choices and not (plan.ask and plan.ask.why):
            say = engine()
            from datetime import datetime
            return "↵ " + (say.label(plan.ask, datetime.now()) if plan.ask else parts(plan.text)[1] or "Change")
        return KEYS.get(plan.verb, "↵ " + (parts(plan.text)[0] if plan.choices or plan.ask else "Show"))

    # ---- Enter -----------------------------------------------------------------
    def enter(self, q):
        self.show(self.plan, q)

    def show(self, plan, q):
        bar = self.bar
        bar.generation += 1
        gen = bar.generation
        bar.shown_for = (bar.engine.key, q)
        bar.view, bar.back, bar.answer_url = "reminders", [], None
        if plan.choices:
            self.setting = True
            self.picks(gen, plan.text, [(text, "", choice) for text, choice in plan.choices], "↑↓ choose   ·   ↵ set it   ·   Esc close")
        elif plan.verb in ("list", "left"):
            self.listed(gen, plan)
        elif plan.miss or plan.verb == "say" or plan.ask and plan.ask.why:
            self.card(gen, *parts(plan.text), "Keep typing to say it another way   ·   Esc close")
        else:
            threading.Thread(target=self.work, args=(gen, plan, q), daemon=True).start()

    def work(self, gen, plan, q):
        """systemd takes the time first. Only then does the card say it is set."""
        say = engine()
        import book
        try:
            answer = say.do(plan)
        except (OSError, book.NotSet) as error:
            full = str(error) if isinstance(error, book.Full) else "Sign out and back in, then try again."
            GLib.idle_add(self.card, gen, "That isn’t set", full, "Esc close")
            return
        GLib.idle_add(self.told, gen, plan, answer)

    def told(self, gen, plan, answer):
        if not self.bar.alive(gen):
            return False
        title, body = parts(answer.text)
        buttons = [("Put back", self.put_back)] if answer.undo else []
        if answer.also:
            text, other = answer.also
            buttons.append((f"Make it {text.split(' at ')[-1]}", lambda: self.show(other, self.bar.shown_for[1])))
        self.card(gen, title, body, ("Ctrl+Z put back   ·   " if answer.undo else "") + "Esc close", buttons)
        self.undo = answer.undo
        if answer.ok and plan.verb in DID:
            self.bar.go.set_label(DID[plan.verb])
        return False

    def put_back(self):
        say = engine()
        self.undo = False
        self.show(say.Plan("undo", "Put back"), self.bar.shown_for[1])

    # ---- the card --------------------------------------------------------------
    def fresh(self):
        bar = self.bar
        clear = bar.answer.get_first_child
        while child := clear():
            bar.answer.remove(child)
        bar.spinner.set_visible(False)
        bar.skeleton = None
        bar.list_rows, bar.sel, self.rows, self.undo = [], 0, [], False

    def card(self, gen, title, body, footer, buttons=()):
        bar = self.bar
        if not bar.alive(gen):
            return False
        self.fresh()
        bar.answer.append(label(title, "when"))
        if body:
            bar.answer.append(label(body, "paragraph"))
        if buttons:
            row = Gtk.Box(spacing=6, margin_top=2)
            for text, act in buttons:
                button = Gtk.Button(label=text)
                button.add_css_class("flat")
                button.add_css_class("source")
                button.connect("clicked", lambda _b, act=act: act())
                row.append(button)
            bar.answer.append(row)
        self.finish(gen, footer)
        return False

    def finish(self, gen, footer):
        bar = self.bar
        bar.expand(bar.height)
        bar.finish(gen, footer)
        bar.fit()

    def picks(self, gen, head, rows, footer):
        """Rows to go through with the arrow keys: answers to a question, or the list."""
        bar = self.bar
        self.fresh()
        bar.answer.append(label(head.replace("'", "’"), "answer-head"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for i, (title, desc, plan) in enumerate(rows):
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            row.add_css_class("pick")
            row.append(label(title.replace("'", "’"), "pick-title"))
            if desc:
                row.append(label(desc.replace("'", "’"), "pick-desc"))
            click = Gtk.GestureClick()
            click.connect("released", lambda *_a, i=i: (bar.select(i), self.pick()))
            row.add_controller(click)
            box.append(row)
            bar.list_rows.append(row)
            self.rows.append((title, plan))
        bar.answer.append(box)
        self.finish(gen, footer)
        bar.select(0)

    def listed(self, gen, plan):
        say = engine()
        from datetime import datetime
        import book
        items = [i for i in book.read() if i.id in plan.ids] if plan.ids else say.chosen(book.read(), plan.kind, plan.day)
        self.setting = False
        if not items:
            self.card(gen, parts(plan.text)[0].partition(". Try")[0], "Try “remind me at 6 to call Mom”.", "Esc close")
            return
        now = datetime.now()
        rows = [(say.big(say.name(i)), say.big(say.about(i, now)), say.forgetful([i], now)) for i in sorted(items, key=book.order)]
        kinds = {i.kind for i in items}
        head = {"timer": "Timers", "alarm": "Alarms"}.get(kinds.pop() if len(kinds) == 1 else "", "Reminders")
        self.picks(gen, head, rows, "↑↓ choose   ·   Delete removes it   ·   Esc close")

    def pick(self):
        """Enter on a row: the answer to a question. On the list only Delete does something."""
        if self.setting and self.rows:
            self.show(self.rows[self.bar.sel][1], self.bar.shown_for[1])

    def remove(self):
        if self.setting or not self.rows:
            return False
        self.show(self.rows[self.bar.sel][1], self.bar.shown_for[1])
        return True

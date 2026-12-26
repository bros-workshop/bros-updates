"""Turn a selected brief into one review. The reader can never approve it."""
from dataclasses import dataclass
from datetime import datetime
import re
import secrets

from lingo import state
from send import choice
import advice
import controls
import diagnose as d
import preferences
from readings import clock
import screen
import thinking
import words as w

ERRORS = (*preferences.ERRORS, KeyError, TypeError, screen.afterglow.Stop)


@dataclass(frozen=True)
class Power:
    pin: str
    stamp: int
    restore: bool = False

    @property
    def ability(self):
        return "power.restore" if self.restore else "power.set"

    @property
    def guard(self):
        return "lock" if self.restore and self.pin == "locked-in" else ""

    def current(self):
        if state.bail()["bailed"] or choice.current().held or self.stamp != power_stamp():
            return False
        s = state.send()
        if self.restore:
            return not s["pin"] and s["mode"] == "auto"
        return s["level"] == s["pin"] == self.pin and s["mode"] == "pinned" and d.prediction() == "locked-in"

    def apply(self):
        if not self.current():
            return None
        ok = controls.run_owner(["send", self.pin if self.restore else "auto"])
        s = state.send()
        if ok and not s["hook_failures"] and (s["mode"], s["pin"]) == (
                ("pinned", self.pin) if self.restore else ("auto", None)):
            return Power(self.pin, power_stamp(), not self.restore)


def power_stamp():
    path = controls.env.state_dir() / "send.pin"
    return path.stat().st_mtime_ns if path.exists() else 0


@dataclass(frozen=True)
class Step:
    source: str
    target: str
    change: object

    def current(self):
        change = self.change
        if isinstance(change, Power):
            return change.current()
        if isinstance(change, screen.Timed):
            return screen.read() == change.before
        return change.control.read() == change.before

    def run(self):
        change = self.change
        if isinstance(change, preferences.Change):
            owner = preferences.Preferences(None)
            if owner.apply(change).get("kind") != "result":
                raise controls.Unavailable
            inverse = owner.undo
        elif isinstance(change, screen.Timed):
            owner = screen.Screen(lambda *args: "")
            view = owner.preview(change)
            if "review" not in view or owner.approve(view["review"]).get("kind") != "result":
                raise controls.Unavailable
            inverse = owner.undo
        else:
            inverse = change.apply()
            if not inverse:
                raise controls.Unavailable
        return Step(self.target, self.source, inverse)


@dataclass(frozen=True)
class Plan:
    title: str
    body: str
    steps: tuple
    undo: bool = False


def actions(brief, card):
    """Only consult one group of reviewed steps. A sentence is a key, never shell input."""
    return {(step.until if step.use in brief.missing else step.use) for step in brief.do if step.card == card}


def has_time_clue(text):
    return re.search(r"\b(wrong|off|weird|different|change[ds]?|look|undo|put it back|working fine)\b", text)


class Plans:
    def __init__(self, session, size):
        self.session_size = size
        self.session = session
        self.reader = None
        self.clear()

    def clear(self):
        self.options = {}
        self.review = self.undo = None

    def close(self):
        if self.reader:
            self.reader.close()

    def button(self, text, action, *args, icon="right"):
        token = secrets.token_hex(8)
        self.options[token] = action, args
        return dict(id=token, text=text, icon=icon)

    def choose(self, key, click):
        action, args = self.options[key]
        if action == self.focus and not click:
            return self.session.inspect(*args[:2])
        return action(*args)

    def find(self, text):
        push = self.session.push
        if push:
            push(dict(thinking="start"))
        try:
            if not self.reader:
                self.reader = thinking.Reader()
            found = self.reader.find(text)
            if not found:
                return None
            b = found[0]
            if b.id == "easier-at-night":
                view = self.comfort(b, text)
            elif b.id == "movie-night" and "routine.start" in b.abilities:
                if any(word in text.split() for word in ("orange", "yellow", "warm")):
                    view = self.session.plan("screen.status")
                else:
                    view = self.session.plan("routine.start", mode="movie", minutes=0)
                    view["guided"] = True
            elif b.id == "something-off":
                view = self.changes(text)
            elif b.id == "put-it-back":
                view = self.look(text)
            elif b.id in ("power-levels", "slow", "game-choppy"):
                view = self.game(b, text)
            elif b.id == "loud-fan":
                view = self.session.choose("loud")
            elif b.id == "lost-window":
                view = self.session.plan("windows.find", app="")
            elif b.id == "game-wont-start":
                view = self.session.plan("windows.find", app="game")
                if view["title"] in (w.WINDOW_NONE, w.WINDOW_MISSING):
                    view = advice.answer(self, b)
            else:
                view = advice.answer(self, b)
            return dict(view, brief=b.id)
        finally:
            if push:
                push(dict(thinking="end"))

    def card(self, plan):
        token = secrets.token_hex(16)
        self.review = token, plan, clock() + 45
        view = self.sample(plan)
        view.pop("kind")
        return dict(view, review=token, eyebrow=w.REVIEW, confirm=w.PUT_BACK if plan.undo else w.SETTING_APPLY)

    def sample(self, plan):
        change = plan.steps[0].change
        preview = change.control.preview(change.target) if isinstance(change, preferences.Change) else {}
        return dict(title=plan.title, body=plan.body, eyebrow=w.PREVIEW, kind="preview", preview=preview,
                    source="\n".join(s.source for s in plan.steps), target="\n".join(s.target for s in plan.steps))

    def put_back(self):
        return self.card(self.undo) if self.undo else dict(title=w.EXPIRED)

    def approve(self, token):
        review, self.review = self.review, None
        if not review or token != review[0] or clock() >= review[2]:
            return dict(title=w.EXPIRED, body=w.SETTING_EXPIRED)
        plan = review[1]
        done, skipped, failed = [], [], []
        changed = summary = ""
        for step in plan.steps:
            try:
                if not step.current():
                    skipped.append(step.source)
                    continue
                done.append(step.run())
                if isinstance(step.change, preferences.Change):
                    changed = step.change.control.id
                    summary = w.SETTING_DONE.format(title=step.change.control.title, value=step.target)
            except ERRORS:
                failed.append(step)
        if plan.undo:
            self.undo = Plan(plan.title, plan.body, tuple(failed), True) if failed else None
        elif done:
            self.undo = Plan("Put these changes back?", "I’ll skip anything you’ve changed since.",
                             tuple(reversed(done)), True)
        lines = [step.source for step in done]
        if skipped:
            lines.append("Already changed, so I skipped " + ", ".join(skipped) + ".")
        if failed:
            lines.append("I couldn’t verify " + ", ".join(step.target for step in failed) + ". Check the current setting.")
        title = ("I couldn’t finish that." if failed else "Some choices changed." if skipped else
                 "Back to your earlier settings." if plan.undo else "Here’s what changed.")
        choices = [self.button(w.PUT_BACK, self.put_back, icon="undo")] if self.undo and (done or plan.undo) else []
        return dict(title=title, body="\n".join(lines), choices=choices, kind="result", eyebrow=w.VERIFIED if done else "",
                    changed=changed, planChange=summary)

    def game(self, brief, text):
        title, facts, pin = d.power()
        frames = self.session.readings.frames
        card, _, _ = d.investigate.result(frames, "slow", self.session_size)
        if not re.search(r"\b(game|gaming|choppy|stutter\w*|charger|plugged|unplugged)\b", text):
            if brief.id == "slow":
                return self.session.choose("slow")
            return dict(title=title or "BrOS picks the power level.", body=" ".join(facts + [
                "Full Send keeps the effects. Chill trims them. Locked In gives games priority."]))
        if title == d.UNRECOGNIZED:
            facts.append("Check again with the game window open. Locked In normally starts when BrOS spots a game.")
            return dict(title=title, body=" ".join(facts), choices=[self.again(brief, text)])
        if card["title"] not in (w.NO_STALL, w.CHECK_CPU):
            return dict(title=card["title"], body=" ".join(facts + [card["body"]]), choices=[self.again(brief, text)])
        group = "one step" if brief.id == "slow" else "let go"
        if pin and "bro let it decide" in actions(brief, group):
            if re.search("charg|plug", text):
                facts.append("The charger can’t override that pin.")
            if card["title"] == w.NO_STALL:
                facts.append("No CPU, disk or memory waits stood out.")
            if line := d.investigate.busy(d.investigate.recent(frames))[1]:
                facts.append(line)
            facts.append("Automatic would choose Locked In, trim effects and delay the screen lock during play.")
            return self.card(Plan(title, " ".join(facts),
                                  (Step(d.LEVELS[pin], "Automatic", Power(pin, power_stamp())),)))
        if re.search("charg|plug", text):
            facts.append("I don’t have the plug-in time.")
        return dict(title=title or card["title"], body=" ".join(facts + [card["body"]]),
                    choices=[self.again(brief, text)])

    def again(self, brief, text):
        return self.button(w.RETRY, self.game, brief, text, icon="restore")

    def changes(self, text):
        title, facts, route = d.changes(self.session.readings.frames[-1], self.session_size, text)
        buttons = {"space": ("See what’s taking space", self.session.choose, "folders"),
                   "sound": ("Check sound", self.session.choose, "sound"),
                   "look": ("Check the previous Deck", self.look, "previous"),
                   "speed": ("Check performance", self.session.choose, "slow"),
                   "power": ("Check the power level", self.game, self.reader.finder.briefs["power-levels"], ""),
                   "updates": ("Review updates", self.session.preferences.handoff, "updates", "updates")}
        names = [route] if route else ["look", "sound", "speed"]
        return dict(title=title, body=" ".join(facts), command="bro what changed",
                    choices=[self.button(*buttons[name]) for name in names])

    def look(self, text):
        if not re.search(r"\b(look|deck|theme|appearance|previous)\b", text):
            return dict(title="What looks different?", choices=[
                self.button("The Desktop", self.look, "previous"),
                self.button("Sound", self.session.choose, "sound"),
                self.button("A setting", self.session.choose, "settings")])
        rows = d.earlier(text)
        try:
            control = controls.lookup("deck", "name")
            now = control.read()
            choices = [(at, name) for at, name in rows if name != now.value and name in control.choices()]
            if len(choices) > 1:
                return dict(title="Which look do you remember?", choices=[
                    self.button(f"{control.label(name)} at {at:%-I:%M %p}", self.restore_deck, control, now, at, name)
                    for at, name in choices])
            if choices:
                return self.restore_deck(control, now, *choices[0])
        except ERRORS:
            pass
        return dict(title="I can’t verify an earlier Deck.", body="I don’t have a snapshot of every setting.",
                    choices=[self.button("Browse Decks", self.session.preferences.request, "deck", "name")])

    def restore_deck(self, control, now, at, name):
        prior = control.label(name)
        if "settings.change" not in actions(self.reader.finder.briefs["put-it-back"], "the look"):
            return self.session.preferences.request("deck", "name")
        title = f"You had {prior} on {at:%A at %-I:%M %p}."
        if at.time() == datetime.min.time():
            title = f"You started {at:%A} on {prior}."
        return self.card(Plan(title,
                              "I can restore the Deck. Your saved font size and other overrides stay in place.",
                              (Step(control.label(now.value), prior, preferences.Change(control, now, name)),)))

    def comfort(self, brief, text):
        now = datetime.now()
        late = now.hour >= 20 or now.hour < 6 or bool(re.search(r"\b(bed|night|late|evening)\b", text))
        panels = [row for row in screen.backlight() if row.internal]
        facts, steps = [], []
        if len(panels) == 1 and (pct := panels[0].actual) is not None:
            facts.append(f"Brightness is {pct}%.")
            if pct >= (55 if late else 80):
                facts.append("Use Super+X to turn it down in the shelf.")
        try:
            st = screen.read()
            facts.append(f"Afterglow is at {st.shown * 100:.0f}%." if st.ready else "Afterglow is busy.")
        except screen.afterglow.Stop:
            st = None
        try:
            c = controls.lookup("style", "font-ui-size")
            font = c.read()
            facts.append(f"Menus use {font.value:g} pt text.")
        except ERRORS:
            font = None
        letters = bool(re.search(r"\b(tiny|small|squint\w*|letters)\b", text))
        tonight = actions(brief, "tonight")
        small = font and (font.value < 11 or letters and font.value < 13)
        if not letters and late and st and st.can_time and not st.warm and not small and "screen.time" in tonight:
            steps.append(Step("Original colors", f"{st.warmth}% warmth for 2 hours", screen.Timed(st, "on", 120)))
        if not steps and small and "bro make the interface text 13 points" in actions(brief, "bigger words"):
            steps.append(Step(f"Text {font.value:g} pt", "13 pt on all Decks", preferences.Change(c, font, c.coerce("13"))))
            if font.value < 11:
                facts.append("The usual size is 11 pt.")
            title = "Try larger menus and labels."
        elif steps:
            title = "Try warmer colors tonight."
        else:
            return dict(title="Is it the light or the lettering?", body=" ".join(facts), choices=[
                self.button("Check Afterglow", self.session.choose, "screen"),
                self.button("Try larger text", self.session.preferences.request, "style", "font-ui-size", "list")])
        return self.card(Plan(title, " ".join(facts), tuple(steps)))

    def fan(self, frame, app, choices):
        if target := d.window(app):
            choices.insert(0, self.button(f"Show {app['name']}", self.focus, frame, app["pid"], target, icon="apps"))

    def focus(self, frame, pid, target):
        app = next((a for a in frame["tasks"] if a["pid"] == pid), None)
        if app and d.window(app) == target:
            reply = d.compositor("dispatch", f'hl.dsp.focus({{ window = "address:{target[0]}" }})')
            if reply and reply.strip() == "ok":
                return dict(title=app["name"], handoff=True)
        return dict(title="That window changed.", choices=[self.button(w.RETRY, self.session.choose, "loud")])

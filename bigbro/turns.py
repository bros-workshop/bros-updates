"""Resolve follow-ups from one displayed card, its choices and their verified result."""
import re

import decision
import playback
import preferences
import words as w

# Use whole replies. An extra condition or a negation must never disappear
# when a follow-up becomes a proposal.
POLITE = r"(?:(?:no|actually|please|instead|well|so|just) )*"
PICK = re.compile(
    POLITE + r"(?:(undo (?:it|that|the last one)|put (?:that|it) back|go back) (?:and |then |and then )?)?"
    r"(?:(?:i meant|let us|i'll|can you|could you|how about|not that one|i want|give me|show me) )?"
    r"(?:(?:try|pick|choose|take|use|go with|switch to|do|go for) )?(?:the )?(?:option |number )?"
    r"(other|first|second|third|last|middle|top|bottom|one|two|three|[123])"
    r"(?: one| option| choice| of those)?(?: instead| after all)?(?: please)?")
RECALL = re.compile(r"(?:which|what) (?:was|is) (?:the )?(first|second|third|last|middle)"
                    r"(?: one| option| choice)?(?: again)?")
STEP = re.compile(
    r"(?:(?:actually|please|just) )*(?:(?:can|could|would) you )?(?:(?:make|turn|bump|move|go|take|nudge) (?:that |it )?)?"
    r"(?:(?:a (?:bit|little|touch|little bit|notch|step)|slightly|even|some|one (?:notch|step)) )?"
    r"(more|less|bigger|smaller|larger|longer|shorter|higher|lower|up|down|louder|quieter|softer|brighter|dimmer|darker)"
    r"(?: of that| than that| (?:a|one) (?:step|notch|bit|little bit|little))?(?: please)?")
SENSE = {"louder": "sound", "quieter": "sound", "softer": "sound", "brighter": "light", "dimmer": "light", "darker": "light"}
MORE = {"more", "bigger", "larger", "longer", "higher", "up", "louder", "brighter"}
OUTPUT = re.compile(
    POLITE + r"(?:(?:(?:do|try|move|switch|send) (?:that|it|the same|the same thing)|same) "
    r"(?:for|on|to|with)|use|how about|what about|and|try|on|to|for) (?:the |my )?"
    r"(headphones|headset|earbuds|speakers)(?: too| instead| as well)?(?: please)?")
WHY = re.compile(
    r"(?:(?:so|but|then) )?(?:why(?: though| is that| did you do that| that| exactly| would i do that)?|how come|"
    r"(?:can you )?explain(?: that| why| it| that to me)?|what makes you say that|"
    r"what does (?:that|it) (?:mean|do)(?: exactly)?|tell me more|why that one|why did you pick that|"
    r"what is that for|what do you mean|what did you mean|how does that work)")
TERM = re.compile(r"(?:what (?:did|do) you mean by|what (?:is|are)|what counts as|(?:can you )?explain|why (?:open|would i open)|what (?:does|do)) "
                  r"(?:(?:the|that|a) )?(.+?)(?: to me| mean| do)?")
TERMS = {
    "notice duration": "It’s how long a notice stays on screen. At 100%, Info lasts 6 seconds and alerts last 10.",
    "sleep settings": "Sleep settings control how long the computer waits before it sleeps. Downloads pause during sleep.",
    "do not disturb": w.DND_SCOPE,
    "priority alerts": "Problem notices can still appear when Do Not Disturb is on.",
    "battery indicator": "It’s the battery icon on Top Shelf. Hiding it leaves the battery and power mode alone.",
    "alerts": "These are Heads-up and Problem notices. Their display time is longer than an Info notice’s.",
    "afterglow": "Afterglow warms the screen colors. It can follow a schedule or a timer.",
    "deck": w.SETTING_EFFECT["deck.name"],
    "default output": "This is where apps play sound unless you’ve picked another device for them.",
}


def question(title, choices=()):
    return dict(title=title, choices=list(choices), guided=True)


class Turns:
    def __init__(self):
        self.card = {}
        self.evidence = ""
        self.reading_topic = ""
        self.rows = ()
        self.selected = None
        self.receipt = self.setting = self.saved = None
        self.routes = []

    def observe(self, session, view):
        """Link the previous choices only to a change selected from those choices."""
        if view.pop("_explained", False):
            return
        prefs = session.preferences
        change, self.saved = self.saved, None
        self.receipt = prefs.undo if change else None
        owner = session.reviewer()
        proposal = owner.review[1] if owner and view.get("review") else None
        if isinstance(proposal, preferences.Change) and not proposal.undo:
            change = proposal
        self.setting = change
        choices = view.get("choices", [])
        rows = [prefs.options.get(c["id"], ()) for c in choices]
        if change and self.rows and any(row.control == change.control and row.value == change.value
                                        and row.before == (change.baseline or change.before) for row in self.rows):
            self.selected = next(i for i, row in enumerate(self.rows) if row.value == change.value)
        else:
            self.rows = tuple(row[1] for row in rows if row and row[0] == "change")
            self.selected = None
        self.routes = []
        for item in [proposal, *(session.playback.options.get(c["id"]) for c in choices)]:
            if isinstance(item, playback.Route):
                item = playback.Move(item, item.current)
            if isinstance(item, playback.Move) and item not in self.routes:
                self.routes.append(item)
        # Keep the display strings and visible buttons, never an approval token.
        self.evidence = view.pop("_why", "")
        self.reading_topic = view.pop("_topic", "")
        self.card = {k: view[k] for k in ("title", "body", "detail", "eyebrow", "prompt", "source", "target",
                                         "choices", "command", "guided", "ability", "brief") if k in view}

    def explain(self, text):
        compare = text in ("so what changed", "what did that change", "what does that change")
        why, term_match = WHY.fullmatch(text), TERM.fullmatch(text)
        if not why and not compare and not term_match:
            return None
        card = self.card
        lines = [card.get(k, "") for k in ("title", "eyebrow", "body", "detail", "prompt", "source", "target")]
        lines += [item["text"] for item in card.get("choices", [])]
        visible = decision.normalized(" ".join(filter(None, lines)))
        title, detail = card.get("title"), card.get("body") or card.get("detail")
        if compare and not self.setting:
            return question("Which change do you mean?")
        if why or compare:
            if why and self.evidence:
                detail = self.evidence
            elif self.setting or self.rows:
                c = self.setting.control if self.setting else self.rows[0].control
                detail = (TERMS["battery indicator"] if c.id == "bar.show-battery" else
                          w.SETTING_EFFECT.get(c.id) or c.option.get("help"))
                if self.setting:
                    if not self.receipt:
                        title = f"{c.title} at {c.label(self.setting.target)}"
                    if c.id == "notices.duration":
                        detail = preferences.notice_times(self.setting.target)
                    if compare:
                        route = w.ROUTE.format(source=c.label(self.setting.before.value),
                                               target=c.label(self.setting.target))
                        detail = "\n".join(filter(None, (route, detail)))
            elif "sleep settings" in visible:
                title, detail = "Sleep settings", TERMS["sleep settings"]
            elif card.get("ability", "").startswith("notices."):
                detail = "Do Not Disturb pauses ordinary notices and their sounds. Problem notices can still appear."
            elif len({route.source for route in self.routes}) == 1:
                src = self.routes[0].source
                detail = (f"{src.app} uses the default output, {src.default.label}." if src.follows else
                          f"{src.app} has its own output, {src.current.label}.")
            if not title or not detail:
                return question("Which part should I explain?", card.get("choices", ()))
        else:
            term = term_match[1].strip("“”")
            term = {"sleep": "sleep settings", "battery icon": "battery indicator", "duration": "notice duration",
                    "dnd": "do not disturb", "priority": "priority alerts"}.get(term, term)
            term = next((k for k in TERMS if term in (k, k.removesuffix("s"))), None)
            quiet = term == "do not disturb" and card.get("ability", "").startswith("notices.")
            if not term or not (quiet or term in visible):
                if "you mean by" in text:
                    return question("Which part of the card do you mean?", card.get("choices", ()))
                return None
            title, detail = term[0].upper() + term[1:], TERMS[term]
        return dict(title=title, body=detail, spoken=detail, choices=card.get("choices", []),
                    command=card.get("command", ""), guided=card.get("guided", False), _explained=True)

    def propose(self, session, value, *, replace=False):
        prefs = session.preferences
        current = self.setting
        if self.receipt:
            if self.receipt is not prefs.undo:
                return question("Which setting should I change?")
            before = self.receipt.before
        else:
            before = current.before
        baseline = (current.baseline or current.before) if replace else None
        change = preferences.Change(current.control, before, value, baseline=baseline)
        proposal = prefs.preview(change)
        if proposal.get("title") == w.SETTING_STALE:
            return question("That setting changed. Show the current choices?", proposal.get("choices", ()))
        return proposal

    def choose(self, session, undo, word, *, recall=False):
        rows = self.rows
        if undo and not (self.receipt and self.selected is not None):
            return question("Which change do you want to put back?")
        count = len(rows) or len(self.card.get("choices", ()))
        if not count or session.clauses:
            return question("Which choices do you mean?")
        choices = list(range(count))
        if word == "other":
            if self.selected is not None:
                choices.remove(self.selected)
            index = choices[0] if len(choices) == 1 else None
        else:
            index = {"top": 0, "first": 0, "one": 0, "1": 0, "second": 1, "two": 1, "2": 1,
                     "third": 2, "three": 2, "3": 2, "bottom": count - 1, "last": count - 1,
                     "middle": count // 2 if count % 2 else None}[word]
        if recall:
            if index not in choices:
                return question("Which choices do you mean?")
            label = (rows[index].control.label(rows[index].target) if rows else
                     self.card["choices"][index]["text"])
            return dict(title=label, choices=self.card.get("choices", ()), _explained=True,
                        guided=self.card.get("guided", False))
        if not rows:
            if index not in choices or self.setting or word == "other":
                return question("Which one did you mean?", self.card.get("choices", ()))
            return session.choose(session.options[index])
        if index not in choices:
            before = self.receipt.before if self.receipt else rows[0].before
            view = session.preferences.offer(rows[0].control, before, [rows[i].value for i in choices])
            return dict(view, title="Which one did you mean?", guided=True)
        if self.setting:
            return self.propose(session, rows[index].value, replace=True)
        return session.preferences.preview(rows[index])

    def adjust(self, session, direction):
        larger, sense = direction in MORE, SENSE.get(direction)
        if sense or not self.setting or self.setting.control.kind not in ("integer", "number"):
            # “A bit louder” is heard from the couch, right after the sound or the light changed.
            owner = {"sound": session.levels, "light": session.backlight}.get(sense) or session.latest
            if owner in (session.levels, session.backlight):
                return owner.nudge(larger)
            return question("What should I adjust?")
        c = self.setting.control
        value = self.setting.target
        if c.id == "notices.duration":
            low, high = c.bounds()
            target = max(low, min(high, value + (25 if larger else -25)))
        else:
            values = preferences.examples(c, value, "larger" if larger else "smaller")
            target = next((v for v in values if (v > value if larger else v < value)), value)
        if target == value:
            return dict(title=w.SETTING_LIMIT_MET)
        return self.propose(session, target)

    def output(self, session, name):
        sound = session.playback
        sources = {item.source: item.seconds for item in self.routes}
        if not sources:
            if self.card.get("ability", "").startswith("speakers."):
                return session.plan("speakers.use", target=name)
            return question("Which app’s sound do you mean?")
        if len(sources) > 1:
            choices = [sound.option(playback.AppChoice(src, name, seconds, by_type=True), src.app, "wave-sine")
                       for src, seconds in sources.items()]
            return question(w.WHICH_APP_MOVE, choices)
        src, seconds = next(iter(sources.items()))
        if src.override:
            return dict(title="This app can use one output at a time.", body="Put it back before switching outputs.",
                        choices=self.card.get("choices", []))
        result = sound.request(choice=playback.AppChoice(src, name, seconds, by_type=True))
        if result.get("choices"):
            result["guided"] = True
        if result.get("review"):
            target = sound.review[1].to
            if any(move.to.name == target.name and move.to != target for move in self.routes):
                sound.review = None
                return question("That output changed. Which one should I use?")
        return result

    def reply(self, session, request):
        text = request.text
        if request.mode in ("invalid", "leave", "teach") or session.preferences.walk:
            return None
        if request.mode == "preview" and text in ("that do", "it do", "that mean", "it mean", "that change"):
            text = "what does " + text
        if re.fullmatch(r"(?:(?:what|how) about |and )?yesterday(?: at this time| at the same time)?", text):
            owner = self.card.get("ability", "").partition(".")[0]
            if owner == "battery":
                return dict(title=w.BATTERY_YESTERDAY, body=w.BATTERY_WHY_YESTERDAY, ability="battery.read",
                            choices=self.card.get("choices", []), _why=w.BATTERY_WHY_YESTERDAY)
            if owner == "readings":
                topic = "yesterday"
                if self.reading_topic in {"plug", "unplug"}:
                    topic += "-" + self.reading_topic
                return session.plan("readings.inspect", topic=topic, minutes=0)
        if (not session.selected or self.evidence) and (info := self.explain(text)):
            if session.selected and WHY.fullmatch(text):
                info.update(sample=session.selected[0]["id"], detail=self.card.get("detail", ""))
            return info
        if recall := RECALL.fullmatch(text):
            return self.choose(session, False, recall[1], recall=True)
        # “Use my headphones” with no app on the card is about all sound, so the catalog answers it.
        if (target := OUTPUT.fullmatch(text)) and (self.routes or not text.startswith("use ")):
            return self.output(session, "headphones" if target[1] == "earbuds" else target[1])
        if step := STEP.fullmatch(text):
            return self.adjust(session, step[1])
        if pick := PICK.fullmatch(text):
            if re.fullmatch(r"(?:(?:do )?the )?(?:first|second|third)(?: one)?|[123]", text) and not self.setting:
                return None
            return self.choose(session, *pick.groups())
        return None

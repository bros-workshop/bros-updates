"""Describe an installed category, and translate the list player's replies into choices."""
from functools import cache
import re
import secrets

from controls import INHERIT, OWNERS, Unavailable, index, lookup
from listing import Item, ListState, name_key
import words as w


@cache
def categories():
    """Use the same controls as a direct request. Labels and keys are names, not instructions."""
    names = {}
    for area in OWNERS:
        for key in index.load()["areas"][area]["keys"]:
            control = lookup(area, key)
            if not control:
                continue
            for name in (control.title, key, control.id, *control.row.get("aliases", ())):
                term = name_key(name)
                names.setdefault(term, set()).add(control.id)
                names.setdefault(term + "s", set()).add(control.id)
    return {term: next(iter(ids)) for term, ids in names.items() if len(ids) == 1}


def category(text):
    match = re.fullmatch(
        r"(?:(?:(?:bro )?list|read(?: me| out| out the)?|show me|walk me through|what are)"
        r" (?:the |my |all (?:the )?)?(?:choices for |options for )?(.+?)"
        r"|(?:what|which) (.+?) (?:are there|can i (?:use|choose|pick)|do i have)"
        r"|what can (?:my |the )?(.+?) look like)", text)
    if not match:
        return None
    name = name_key(next(s for s in match.groups() if s)).removesuffix(" options").removesuffix(" choices")
    # Only ordinary aliases need spelling out. Options, help and pictures
    # always come from the control and its owner.
    if name in {"deck", "decks", "desktop themes"}:
        return "deck.name"
    if name in {"battery", "battery indicator", "battery styles", "battery skins"}:
        return "bar.battery-skin"
    if name in {"mouse effects", "pointer effects", "cursor effects", "mouse trails"}:
        return "mouse.effect"
    return categories().get(name)


def brief(text):
    """One short thought from the owner. Keep the full text in Studio."""
    clean = " ".join((text or "").split()).split(";")[0].split(" (")[0]
    if not clean:
        return ""
    sentences = re.split(r"(?<=[.!?]) +", clean)
    if len(sentences) > 1 and len(sentences[0].split()) <= 4:
        clean = sentences[1]
    else:
        clean = sentences[0]
    clean = clean.replace(": ", ", ")
    if len(clean) > 108:
        clause = clean.partition(", ")[0]
        clean = clause if 25 <= len(clause) <= 108 else clean[:108].rsplit(" ", 1)[0].rstrip(",. ") + "…"
    return clean[0].upper() + clean[1:] + ("" if clean[-1] in ".!?…" else ".")


def color_range(item):
    """Use the sample's strongest color. Grays naturally come last."""
    colors = (bytes.fromhex(s[1:]) for s in item.picture.get("swatches", ())
              if re.fullmatch(r"#[0-9a-fA-F]{6}", s))
    return max((max(c) - min(c) for c in colors), default=0)


def items_for(control, current, candidates):
    """Start with alternatives. Put three contrasting choices first for long categories."""
    items = []
    for value in dict.fromkeys([*candidates, current.value]):
        # Enum options already came from choices(), which checks the installed
        # owner. Do not rescan the complete Deck library once per item.
        if control.kind in ("number", "integer"):
            try:
                control.validate(value)
            except Unavailable:
                continue
        if control.id == "style.color-scheme" and value == "deck" and current.stored is INHERIT:
            continue
        items.append(Item(value, control.label(value), brief(control.description(value)), control.preview(value)))
    if any(color_range(item) for item in items):
        # Leave the current choice at the end. Every other look competes on
        # the actual palette Studio resolved, without hard-coded Deck names.
        items[:-1] = sorted(items[:-1], key=color_range, reverse=True)
    elif len(items) > 5:
        # Studio groups related choices together. Spread out across those groups.
        first = (0, (len(items) - 2) // 2, len(items) - 2)
        items = [items[i] for i in first] + [item for i, item in enumerate(items) if i not in first]
    return items


class Browse:
    def __init__(self, control, initial, items, clock):
        self.control = control
        self.initial = self.latest = initial
        self.state = ListState(items, clock)
        self.id = secrets.token_hex(8)
        self.selected = None
        self.shortlist = []

    def same(self, event):
        return event.get("list") == self.id and event.get("generation") == self.state.generation

    def upcoming(self):
        index = self.state.index + 1
        return self.state.items[index].picture if index < len(self.state.items) else {}

    def respond(self, text):
        answer = self.state.respond(text)
        if self.shortlist and answer and answer[0] == "pick":
            if re.fullmatch(r"(?:the )?(first|second|third|\d+)(?: one)?", text):
                pos = answer[1]
                if 0 <= pos < len(self.shortlist):
                    return "pick", self.shortlist[pos]
                return "clarify", self.shortlist
            if text in {"last one", "the last one"}:
                return "pick", self.shortlist[-1]
            if any(word in text.split() for word in ("that", "this", "yes", "yeah")) or answer[1] not in self.shortlist:
                return "clarify", self.shortlist
        return answer

    def button(self, register, role, value=None, *, item=None):
        label, icon = w.LIST_BUTTONS[role]
        return register(item.label if item else label, ("walk", role, value), icon, role=role,
                        **(item.picture if item else {}))

    def clarify(self, register, positions):
        self.shortlist = positions[:3]
        return dict(title=w.WHICH_ONE, browsing=True, choices=[
            self.button(register, "pick", i, item=self.state.items[i]) for i in self.shortlist])

    def view(self, register, prompt=""):
        self.shortlist = []
        state = self.state
        it = state.item
        now = self.control.label(self.latest.value)
        label = w.LIST_NAMES.get(self.control.id, self.control.title)
        position = w.LIST_POSITION.format(number=state.index + 1, count=len(state.items))
        current = w.LIST_NOW.format(value=now)
        playing = state.playing
        detail = it.detail
        if state.phase == "more":
            prompt = w.LIST_MORE.format(count=len(state.items) - state.index - 1)
        elif state.finished:
            prompt = w.LIST_DONE
        elif not detail and not prompt and it.value != self.latest.value:
            prompt = w.LIST_TRY
        action = "stop" if playing else "again" if state.finished else "more" if state.phase == "more" else "resume"
        controls = [self.button(register, "pick", state.index), self.button(register, action)]
        if state.index:
            controls.append(self.button(register, "back"))
        if state.index < len(state.items) - 1 and state.phase != "more":
            controls.append(self.button(register, "skip"))
        if state.speed < 3 and playing:
            controls.append(self.button(register, "slower"))
        if self.latest.stored != self.initial.stored:
            controls.append(register(w.PUT_BACK, ("undo",), "undo", role="undo"))
        speech = " ".join(filter(None, (current if state.index == 0 else "", it.label + ".", detail, prompt)))
        return dict(kind="list", browsing=True, title=it.label, body=detail, prompt=prompt,
                    detail=current, spoken=speech, choices=controls,
                    listing=dict(id=self.id, generation=state.generation, category=label, position=position,
                                 now=now, index=state.index, count=len(state.items), active=self.latest.value == it.value,
                                 playing=playing, phase=state.phase, milliseconds=round(it.milliseconds * state.speed),
                                 picture=it.picture))

"""One review and verification path for the scalar choices offered by BrOS owners."""
from dataclasses import dataclass
import itertools
import re
import secrets
import subprocess

from lingo import setting_catalog as index, settings
from controls import ROOT, OWNERS, EXCLUSIONS, INHERIT, Control, Observed, Inactive, Unavailable, lookup, notice_model, notices, places
from readings import clock
import copy_checks
from browse import Browse, category, items_for
import words as w

# A link opens only a built-in settings page identified here, and only after an
# explicit click on its button. No path or command comes from the text field.
PAGES = dict(OWNERS, password="password", boot="boot", updates="updates", privacy="privacy", signal="report",
             deck="longboard", cursor="fit", windows="windows", fx="drip", mouse="mouse", power="saving",
             sound="boombox", wallpaper="wallpapers", style="appearance", terminal="lingo", saver="zone",
             lock="bouncer", workspaces="workspaces", arcade="arcade", cube="kickflip", welcome="welcome",
             plasma="fluid", tutorial="walkthrough", roam="roam", **{"desktop-pet": "bruddy"})
# The setting a handoff is about, when its page has some in Studio and some in Toggles.
SPOTS = {"buttons": ("fit", "buttons"), "session": ("topshelf", "peace"), "warmth": ("longboard", "noctalia.nightlight")}
ERRORS = (OSError, ValueError, subprocess.TimeoutExpired)
DIRECTIONS = ("longer", "shorter", "larger", "smaller")
# These go back to a default of their own. The rest follow the Deck.
OWN_DEFAULTS = {"notices", "copies", "bigbro", "privacy"}
TEXT_STEP = r"make (?:my |the )?(?:interface )?text (?:bigger|larger|smaller)"


def window(page, key=""):
    """What the window a page opens in is called."""
    try:
        return "Toggles" if places().place(page, key)[0] == "toggles" else "Studio"
    except ValueError:
        return "Studio"


@dataclass(frozen=True)
class Change:
    control: Control
    before: Observed
    value: object
    undo: bool = False
    origin: Observed | None = None
    baseline: Observed | None = None  # First value in a reviewed replacement

    @property
    def target(self):
        return self.before.inherited if self.value is INHERIT else self.value

    @property
    def ability(self):
        return "settings.restore" if self.undo else "settings.reset" if self.value is INHERIT else "settings.change"

    @property
    def guard(self):
        return self.control.guard(self.target)


def notice_times(value):
    base = notice_model.BASE_SECONDS
    return w.NOTICE_EXAMPLE.format(info=base["good"] * value / 100, alert=base["warn"] * value / 100)


def match(words):
    """Resolve an existing canonical setting sentence without invoking its CLI."""
    if words[:1] == ["bro"]:
        words = words[1:]
    if len(words) < 3 or words[0] not in {"get", "list", "set", "reset"}:
        return None
    verb = words[0]
    data = index.load()
    area = index.area(data, words[1])
    if not area:
        return None
    group = data["areas"][area]
    rows, used = settings.key_matches(settings.keys(group, verb), words[2:])
    if len(rows) == 1:
        value = " ".join(words[2 + used:]).removeprefix("to ")
        if not value or verb == "set":
            return area, rows[0]["key"], verb, value or None
    if verb == "set" and len(words) == 3 and area in OWNERS:
        short = index.abbreviated(data, area, words[2])
        if short:
            return area, short["key"], verb, words[2]


def setting_request(argv):
    if argv and argv[0] in {*OWNERS, "shelf"} and (canonical := index.shortest(argv)):
        return match(canonical)


def natural(text):
    """Ordinary goals add aliases and relative choices, never executable arguments."""
    if parsed := match(text.split()):
        return parsed
    phrase = text.removeprefix("bro ")
    if phrase in {"check every file", "file checks", "is check every file on", "is check every file off",
                  "do you check every file", "are file checks on"}:
        return "copies", "check-every-file", "get", None
    if phrase == "reset check every file":
        return "copies", "check-every-file", "reset", None
    if phrase in {"turn on check every file", "turn check every file on", "check every file when copying",
                  "turn off check every file", "turn check every file off", "only check file sizes when copying"}:
        return "copies", "check-every-file", "set", "off" not in phrase and not phrase.startswith("only")
    if re.fullmatch(r"(?:change|choose|pick|set) (?:my |your |the )?wake (?:phrase|word)", phrase):
        return "bigbro", "wake-phrase", "set", None
    read = bool(re.match(r"(?:what|which|where|how long|how big|how often|is |are |do i )", text))
    if match_look := appearance(text, read):
        return match_look
    if re.fullmatch(r"(?:turn off|remove|stop) (?:the )?(?:mouse|pointer|cursor) (?:trail|effect)|"
                    r"(?:turn off|remove|stop) (?:the )?trail behind (?:my |the )?(?:pointer|mouse|cursor)", text):
        return "mouse", "effect", "set", "none"
    if re.search(r"\b(notices?|system notifications?|notice cards?)\b", text) or (
            "notification" in text and re.search(r"\b(longer|shorter|stay|duration|last|corner|subtitles)\b", text)):
        if re.search(r"\b(longer|shorter|linger|last|stay|duration|faster|fade|time|slower|percent)\b|%", text):
            value = re.search(r"\b(\d+)\s*(?:%|percent)", text)
            direction = ("longer" if re.search(r"\b(longer|linger|slower)\b", text)
                         else "shorter" if re.search(r"\b(shorter|faster)\b", text) else None)
            return "notices", "duration", "get" if read else "set", value[1] if value else direction
        if re.search(r"\b(top|bottom|corner|position|left|right|subtitles|move|where)\b", text):
            corner = re.search(r"\b(top|bottom)[ -](left|right)\b", text)
            return "notices", "position", "get" if read else "set", "-".join(corner.groups()) if corner else None
        if "original" in text or "style" in text or "cards" in text:
            value = False if "original" in text else True if "cards" in text else None
            return "notices", "enabled", "get" if read else "set", value
    if "battery" in text:
        if re.search(r"\b(hearts?|potion|segments?|skin)\b", text):
            value = next((v for v in ("hearts", "potion", "segments") if v.rstrip("s") in text), None)
            return "bar", "battery-skin", "get" if read else "set", value
        if re.search(r"\b(hide|remove|visible|indicator|show|bring back|put back)\b", text) and not re.search(
                r"\b(charge|time|drain|health|left|capacity|percentage|level|remaining|life)\b", text):
            return "bar", "show-battery", "get" if read else "set", not bool(re.search(r"\b(hide|remove)\b", text))
    if re.search(r"\b(?:claude|codex|ai) usage\b|\busage (?:meter|widget)\b", text) and (
            re.search(r"\b(hide|remove|show|bring back|put back|turn on|turn off|visible)\b", text)):
        return "bar", "show-usage", "get" if read else "set", not bool(re.search(r"\b(hide|remove|off)\b", text))
    if re.search(r"\b(meters?|sparklines?|top shelf|app icons?|power button|island|along the bar)\b", text) or (
            "icon" in text and "app" in text and "color" in text):
        disabled = bool(re.search(r"\b(off|hide|disable|remove|no|without|stop|turn off)\b", text))
        if "fullscreen" in text or "full screen" in text:
            key, value = "pause-fullscreen", not bool(re.search(r"\b(keep|resume|continue|never)\b", text))
        elif "power button" in text or "power menu" in text:
            key, value = "power-button", not disabled
        elif "icon" in text:
            key = "app-icon-style"
            value = "original" if re.search(r"\b(own|original|normal)\b", text) else "deck" if "deck" in text else None
        elif "island" in text:
            key, value = "island", not disabled
        elif re.search(r"\b(values|numbers|percentages)\b", text):
            key, value = "values", not disabled
        elif re.search(r"\b(sparklines?|history|graphs?|lines?|along the bar)\b", text):
            key, value = "sparklines", not disabled
        elif re.search(r"\b(meters?|rings?|bars?|leds?)\b", text):
            key = "meter-style"
            value = next((k for k in ("ring", "led", "bar") if re.search(rf"\b{k}s?\b", text)), None)
        else:
            return None
        return "bar", key, "get" if read else "set", value
    if re.search(r"\b(notifications?|prism)\b", text) and re.search(r"\b(motion|move|flourish|calmer|still)\b", text):
        return "bar", "prism-motion", "set", "still" if "still" in text or "without" in text else "calm"
    return None


def appearance(text, read):
    verb = "get" if read else "set"
    if re.search(r"\b(?:dark|light) mode\b", text):
        dark = "dark mode" in text
        if re.search(r"\b(off|disable)\b", text):
            dark = not dark
        return "style", "color-scheme", verb, "dark" if dark else "light"
    up = re.search(r"\b(bigger|larger|easier|increase|enlarge|thicker|stronger|bolder)\b", text)
    down = re.search(r"\b(smaller|little|shrink|decrease|reduce|thinner)\b", text)
    number = re.search(r"\b([0-9]+)\s*(?:px|pixels?|points?|pt)?$", text)
    size = number[1] if number else "larger" if up else "smaller" if down else None
    if re.search(r"\b(cursor|pointer|mouse cursor)\b", text) and (
            size or re.search(r"\b(size|big|small|resize|hard to see|too tiny)\b", text)):
        return "cursor", "size", verb, size or ("larger" if "too" in text or "hard" in text else None)
    if re.search(r"\b(terminal|monospace|text|font|typeface|lettering)\b", text) and (
            size or re.search(r"\b(size|big|resize|too small|hard to read)\b", text)):
        if not re.search(r"\b(through|transparent|transparency|see through)\b", text):
            key = "font-mono-size" if re.search(r"\b(terminal|monospace)\b", text) else "font-ui-size"
            return "style", key, verb, size or ("larger" if "too" in text or "hard" in text else None)
    if re.search(r"\bapp(s)?\b", text) and re.search(r"\b(appearance|dark|light mode|color scheme)\b", text):
        return "style", "color-scheme", verb, "dark" if "dark" in text else "light" if "light" in text else None
    if re.search(r"\b(window(s)?|corners|borders?)\b", text):
        if "corner" in text and re.search(r"\b(round|rounder|rounded|square|sharp|curved)\b", text):
            return "windows", "rounding", verb, 0 if "square" in text or "sharp" in text else "larger"
        if re.search(r"\b(blur|frost)\b", text) and "motion" not in text:
            return "windows", "blur", verb, not bool(re.search(r"\b(off|stop|disable|no|remove)\b", text))
        if re.search(r"\b(transparent|opacity|see through|read through|solid|opaque)\b", text):
            key = "opacity-inactive" if re.search(r"\b(inactive|background)\b", text) else "opacity-active"
            return "windows", key, verb, (1 if "solid" in text or "opaque" in text else
                                         "smaller" if "more transparent" in text else "larger")
        if re.search(r"\b(borders?|outline|tell the active|stand out|focus indicator)\b", text):
            return "windows", "border", verb, size or "larger"
    if re.fullmatch(r"(?:please )?(?:use|switch to|pick|ride|change|show|try|choose|list) "
                    r"(?:(?:me|my|the|a|a new|a different|another|other|some|available) )?decks?", text):
        return "deck", "name", "list", None
    if re.fullmatch(r"(?:what|which) deck (?:am i (?:using|on|riding)|is (?:active|this)|do i have)", text):
        return "deck", "name", "get", None
    if name := re.fullmatch(r"(?:switch to|switch (?:my )?deck to|use|ride) (?:the )?([\w -]+) deck", text):
        return "deck", "name", "set", name[1]
    if name := re.fullmatch(r"(?:switch (?:my )?deck to|use the deck|ride|(?:bro )?deck ride) (.+)", text):
        return "deck", "name", "set", name[1]


def examples(control, current, request=None):
    if choices := control.choices():
        return [v for v in choices if v != current]
    lo, hi = control.bounds()
    if control.id == "cursor.size":
        values = [item["value"] for item in control.option["choices"]]
        if request == "larger":
            values = [v for v in values + [hi] if current < v <= hi]
        elif request == "smaller":
            values = [v for v in [*reversed(values), lo] if lo <= v < current]
        else:
            values = sorted((v for v in values if lo <= v <= hi), key=lambda v: abs(current - v))
    elif control.id == "notices.duration":
        if request == "longer":
            values = [v for v in (125, 150, 200) if v > current]
        elif request == "shorter":
            values = [v for v in (100, 75, 50, 25) if v < current]
        else:
            values = [75, 100, 150, 200]
    elif request in ("larger", "smaller"):
        step = control.option.get("step") or 1
        if control.id.startswith("windows.opacity-"):
            step = .1
        if control.id == "windows.rounding":
            step = 4
        direction = 1 if request == "larger" else -1
        values = [round(max(lo, min(hi, current + direction * step * n)), 5) for n in (1, 2, 4)]
    else:
        step = control.option.get("step") or 1
        values = [round(max(lo, current - step), 5), round(min(hi, current + step), 5), control.option.get("default")]
    return [v for v in dict.fromkeys(values) if v is not None and current != v]


class Preferences:
    def __init__(self, plan, list_clock=clock):
        self.propose = plan
        self.list_clock = list_clock
        self.walk = None
        self.review = self.undo = None
        self.options = {}
        self.sequence = itertools.count()

    def clear(self):
        self.walk = None
        self.review = self.undo = None
        self.options.clear()

    def item(self, text, action, icon="palette", **extra):
        key = f"pref-{next(self.sequence)}"
        self.options[key] = action
        return dict(id=key, text=text, icon=icon, **extra)

    def menu(self):
        choices = [self.item(w.LOOKS, ("looks",), "palette")]
        choices.append(self.item(w.HARDWARE, ("hardware",), "usb"))
        choices.append(self.item(w.WINDOWS, ("windows",), "apps"))
        choices.append(self.item(w.DND_MENU, ("quiet",), "clock"))
        choices.append(self.item(w.AWAKE_MENU, ("awake",), "clock"))
        choices.append(self.item(w.SET_MENU, ("routines",), "movie"))
        choices.append(self.item(w.SCENE_MENU, ("scene",), "movie"))
        choices.append(self.item(w.RECENT, ("recent",), "clock"))
        choices.append(self.item(w.READINGS, ("readings",), "clock"))
        choices += [self.item(title, ("pick", *ref.split(".", 1)), glyph)
                   for ref, title, glyph in w.SETTINGS_MENU]
        if self.undo:
            choices.insert(0, self.item(w.PUT_BACK, ("undo",), "undo"))
        return dict(title=w.SETTINGS, choices=choices)

    def handoff(self, area, reason="unsupported", failure=None):
        page, key = SPOTS.get(reason) or (PAGES.get("deck" if reason == "ride" else area, ""), "")
        label, explanation = w.SETTING_HANDOFF.get(reason, w.SETTING_HANDOFF["unsupported"])
        label, explanation = (text.format(window=window(page, key)) for text in (label, explanation))
        button = self.item(w.SETTING_OPEN.format(page=label), ("studio", page, key), "apps")
        return dict(title=failure or label, body=explanation, choices=[button])

    def choose(self, key, *, click=False):
        action, *args = self.options[key]
        if action == "walk":
            return self.navigate(*args)
        if action in {"studio", "apps"}:
            if not click:
                return self.menu()
            try:
                argv = [str(ROOT / "bin/bro"), action, *filter(None, args)]
                subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                if action == "apps":
                    return dict(title="I asked Apps to open.", handoff=True)
                return dict(title=w.SETTING_OPENED.format(window=window(*args), page=args[0] or w.PREFERENCES), handoff=True)
            except OSError:
                return dict(title=w.SETTING_FAILED, phase="failed")
        if action == "undo":
            return self.propose("settings.restore")
        if action == "looks":
            return dict(title=w.LOOKS, choices=[self.item(title, ("pick", *ref.split(".", 1)), glyph)
                                               for ref, title, glyph in w.LOOKS_MENU] +
                        [self.item(w.GLOW, ("screen",), "clock")])
        if action == "screen":
            return self.propose("screen.status")
        if action == "hardware":
            return self.propose("hardware.menu")
        if action == "windows":
            return self.propose("windows.find", app="")
        if action == "quiet":
            return self.propose("notices.choices")
        if action == "awake":
            return self.propose("awake.choices")
        if action == "routines":
            return self.propose("routine.menu")
        if action == "scene":
            return self.propose("scene.status")
        if action == "recent":
            return self.propose("changes.recent")
        if action == "readings":
            return self.propose("readings.history")
        if action == "pick":
            return self.request(*args)
        if action == "more":
            return self.offer(*args)
        if action == "change":
            return self.preview(args[0])
        return self.menu()

    def ask(self, text):
        if text in {"settings", "show settings", "personalize", "what can i change", "change a setting"}:
            return self.menu()
        if re.search(r"\b(passwords?|passcodes?|sign in|login|unlock|automatic login)\b", text):
            return self.handoff("password", "password")
        if re.search(r"\b(sudo|administrator|boot loader|bootloader)\b", text):
            return self.handoff("boot", "boot")
        if re.search(r"\b(install|apply|download)\b.*\b(updates?|release)\b", text):
            return self.handoff("updates", "updates")
        if re.search(r"\b(delete|erase|wipe|uninstall)\b", text):
            return dict(title=w.NO_DELETE, choices=[dict(id="folders", text=w.CHOICES["folders"][0], icon="drive")])
        if setting := category(text):
            return self.propose("settings.list", setting=setting)
        partial = natural(text)
        if partial:
            area, key, verb, value = partial
            if re.fullmatch(TEXT_STEP, text):
                return self.propose("settings.change", setting="style.font-ui-size", value=value)
            if verb == "list" and text.removeprefix("bro ").startswith("list "):
                return self.propose("settings.list", setting=f"{area}.{key}")
            if re.search(r"\b(temporar\w*|until|seconds?|minutes?|hours?|tonight|for a while)\b", text):
                return self.handoff(area, "duration")
            return self.request(area, key, verb, value)

    def from_lingo(self, argv):
        if parsed := setting_request(argv):
            return self.request(*parsed)

    def request(self, area, key, verb="list", value=None):
        setting = f"{area}.{key}"
        if verb in ("get", "reset"):
            return self.propose("settings.read" if verb == "get" else "settings.reset", setting=setting)
        if verb == "set" and value is not None and value not in DIRECTIONS:
            return self.propose("settings.change", setting=setting, value=value)
        return self.propose("settings.choices", setting=setting, direction=value or "")

    def plan(self, name, setting="", value=None, direction=""):
        if name == "settings.restore":
            return self.put_back()
        area, _, key = setting.partition(".")
        control = lookup(area, key)
        if not control:
            reason = EXCLUSIONS.get(f"{area}.{key}", PAGES.get(area))
            return self.handoff(area, reason)
        try:
            now = control.read()
        except Inactive as error:
            return self.handoff(area, str(error))
        except ERRORS:
            return self.handoff(area, failure=w.SETTING_UNAVAILABLE)
        if name == "settings.list":
            items = items_for(control, now, examples(control, now.value))
            if not items:
                return self.handoff(area)
            self.walk = Browse(control, now, items, self.list_clock)
            return self.walk.view(self.item)
        if name == "settings.reset":
            if "reset" not in control.row["actions"]:
                return self.handoff(area, PAGES.get(area))
            return self.preview(Change(control, now, INHERIT))
        if name == "settings.change":
            if setting == "style.font-ui-size" and value in ("larger", "smaller"):
                sizes = examples(control, now.value, value)
                if not sizes:
                    return self.offer(control, now, [])
                value = sizes[0]
            try:
                chosen = control.coerce(value)
            except Unavailable as error:
                return self.offer(control, now, examples(control, now.value), invalid=str(error) or True)
            if (control.id, chosen) in (("style.color-scheme", "deck"), ("mouse.effect", "default"),
                                        ("bigbro.wake-phrase", now.inherited)):
                chosen = INHERIT
            return self.preview(Change(control, now, chosen))
        if name == "settings.read":
            return dict(dict(title=w.SETTING_DONE.format(title=control.title, value=control.label(now.value)),
                             body=w.SETTING_PROMPT, command=control.command(),
                             choices=[self.item(w.SETTING_OTHER, ("pick", area, key))]),
                        **control.say("read", now=control.label(now.value)))
        if name != "settings.choices" or direction not in ("", *DIRECTIONS):
            raise ValueError(name)
        return self.offer(control, now, examples(control, now.value, direction))

    def offer(self, control, now, values, invalid=False):
        choices = []
        for value in values[:3]:
            inherit = (control.id, value) in (("style.color-scheme", "deck"), ("bigbro.wake-phrase", now.inherited))
            if inherit and now.stored is INHERIT:
                continue
            change = Change(control, now, INHERIT if inherit else value)
            icon = next((glyph for ref, _, glyph in w.SETTINGS_MENU + w.LOOKS_MENU if ref == control.id), "palette")
            choices.append(self.item(control.label(value), ("change", change), icon, **control.preview(value)))
        if len(values) > 3:
            choices.append(self.item(w.SETTING_MORE, ("more", control, now, values[3:]), "right"))
        prompt = w.SETTING_PROMPT
        if invalid or not choices:
            lo, hi = control.bounds()
            prompt = w.SETTING_GUESS if lo is None else w.SETTING_LIMIT.format(low=lo, high=hi)
            if type(invalid) is str:
                prompt = invalid  # The owner says why it refused these words.
            if not choices and not invalid:
                prompt = w.SETTING_LIMIT_MET
                choices = [self.item(w.SETTING_OTHER, ("pick", control.area, control.key))]
        return dict(dict(eyebrow=w.SETTING_NOW.format(value=control.label(now.value)), title=control.title,
                         body=prompt, choices=choices, command=control.command("list"), category=control.id),
                    **(control.say("refused", reason=invalid) if type(invalid) is str else {}))

    def navigate(self, action, value=None):
        walk = self.walk
        if not walk or walk.state.saving:
            return dict(title=w.EXPIRED)
        state = walk.state
        if action == "clarify":
            return walk.clarify(self.item, value)
        if action != "pick":
            advanced = state.navigate("resume" if action == "more" else action)
            return walk.view(self.item, "" if advanced else w.LIST_FIRST)
        if not 0 <= value < len(state.items):
            return walk.view(self.item, w.LIST_FIRST if value < 0 else w.LIST_MISSING.format(count=len(state.items)))
        walk.selected = value
        candidate = state.items[value].value
        if (walk.control.id == "style.color-scheme" and candidate == "deck"
                or candidate == walk.initial.value and walk.initial.stored is INHERIT):
            candidate = INHERIT
        proposal = Change(walk.control, walk.latest, candidate, origin=walk.initial)
        view = self.preview(proposal)
        if "review" in view:
            view["browsing"] = True
        elif view.get("unchanged"):
            state.stay_on(value)
            view = walk.view(self.item, w.SETTING_SAME)
        return view

    def sample(self, change):
        c = change.control
        return dict(kind="preview", eyebrow=w.PREVIEW, title=w.SETTING_DONE.format(
                        title=c.title, value=c.label(change.target)),
                    preview=c.preview(change.target),
                    command=c.command("reset" if change.value is INHERIT else "set", change.value))

    def put_back(self):
        if not self.undo:
            return dict(title=w.SETTING_UNDO_MISSING)
        return self.preview(self.undo)

    def preview(self, change):
        c, before = change.control, change.before
        try:
            if c.read() != before:
                return self.stale(c)
            if change.value is not INHERIT:
                c.validate(change.value)
        except ERRORS:
            return self.handoff(c.area, failure=w.SETTING_UNAVAILABLE)
        source, target = c.label(before.value), c.label(change.target)
        verb = "reset" if change.value is INHERIT else "set"
        if (change.value is INHERIT and before.stored is INHERIT
                or change.value is not INHERIT and change.value == before.value and not change.undo):
            return dict(dict(title=w.SETTING_DONE.format(title=c.title, value=source), unchanged=True,
                             body=w.SETTING_NOT_SET if change.value is INHERIT else w.SETTING_SAME,
                             preview=c.preview(before.value),
                             choices=[self.item(w.SETTING_OTHER, ("pick", c.area, c.key))],
                             command=c.command(verb, change.value)), **c.say("same", now=source))
        scope = w.SETTING_SCOPE.format(old=source)
        if before.stored is INHERIT:
            scope = w.SETTING_INHERIT if c.area == "bar" else w.SETTING_DEFAULT
        if change.value is INHERIT:
            scope = (w.SETTING_RESET_NOTICE if c.area in OWN_DEFAULTS else w.SETTING_RESET).format(old=source)
        if change.undo:
            scope = w.SETTING_RESTORE
            if change.value is INHERIT:
                scope = w.SETTING_RESTORE_NOTICE if c.area == "notices" else w.SETTING_RESTORE_DEFAULT
                if c.area in OWN_DEFAULTS - {"notices"}:
                    scope = w.SETTING_RESTORE
        effect = w.SETTING_EFFECT.get(c.id, "")
        if c.area in ("windows", "style", "cursor", "mouse"):
            area = w.SETTING_DECK_ONLY.format(deck=before.deck) if c.area == "windows" else w.SETTING_ALL_DECKS
            effect = " ".join(filter(None, (effect, area)))
            if change.undo:
                scope = w.SETTING_FOLLOW if change.value is INHERIT else w.SETTING_RESTORE
            elif change.value is INHERIT:
                scope = w.SETTING_FOLLOW_RESET.format(old=source)
            else:
                scope = w.SETTING_INHERITED if before.stored is INHERIT else w.SETTING_PREVIOUS.format(old=source)
        if c.id == "notices.duration":
            effect = notice_times(change.target)
        if change.baseline and change.baseline != before:
            scope = w.SETTING_REPLACE.format(old=c.label(change.baseline.value))
        token = secrets.token_hex(16)
        self.review = token, change, clock() + 45
        label = c.title if c.title[:2].isupper() or c.id == "deck.name" else c.title[0].lower() + c.title[1:]
        returning = change.undo or change.value is INHERIT
        return dict(dict(eyebrow=w.REVIEW, title=(w.SETTING_BACK if change.undo else w.SETTING_TITLE).format(title=label),
                         spoken=w.SETTING_REVIEW_SPOKEN.format(title=label, source=source, target=target),
                         source=source, target=target, body=" ".join(filter(None, (effect, scope))),
                         preview=c.preview(change.target), confirm=w.PUT_BACK if change.undo else w.SETTING_APPLY,
                         command=c.command(verb, change.value), review=token),
                    **c.say("back" if returning else "review", source=source, target=target))

    def stale(self, control):
        self.undo = None
        return dict(title=w.SETTING_STALE, body=w.SETTING_LEFT,
                    choices=[self.item(w.RETRY, ("pick", control.area, control.key), "restore")])

    def recover(self, change, after):
        """Undo a partial save only while the observed choice is still ours."""
        c, old = change.control, change.before
        self.undo = None
        owner = w.SETTING_OWNERS[c.area]
        failed = dict(title=w.SETTING_FAILED, body=w.ROLLBACK_UNCERTAIN.format(owner=owner), phase="failed",
                      choices=[self.item(w.RETRY, ("pick", c.area, c.key), "restore")])

        def back_at(observed, message):
            # A second try can fail. Reissue the original Put back receipt only
            # if we could verify our last choice, including the new revision.
            if change.origin is not None and observed.stored != change.origin.stored:
                self.walk.latest = observed
                self.undo = Change(c, observed, change.origin.stored, undo=True)
                return dict(failed, body=message, browsing=True, choices=[
                    self.item(w.PUT_BACK, ("undo",), "undo"), self.walk.button(self.item, "resume")])
            return dict(failed, body=message)

        try:
            if after is None:
                after = c.read()
            if after == old:
                return back_at(old, w.CURRENT_VALUE.format(value=c.label(old.value)))
            if (after.stored != change.value or after.deck != old.deck
                    or c.area == "bar" and after.context != old.context or c.read() != after):
                return dict(failed, body=w.SETTING_LEFT)
            c.write(after, old.stored)
            restored = c.read()
            if (restored.stored == old.stored and restored.value == old.value
                    and restored.deck == old.deck and c.confirmed(restored)):
                return back_at(restored, w.PREVIOUS_RESTORED.format(value=c.label(old.value)))
        except ERRORS:
            pass
        return failed

    def approve(self, token):
        live, self.review = self.review, None
        if not live or token != live[0] or clock() >= live[2]:
            return dict(title=w.EXPIRED, body=w.SETTING_EXPIRED)
        change = live[1]
        if change.origin is None:
            return self.apply(change)
        walk = self.walk
        if not walk or change.origin is not walk.initial or not walk.state.begin_save(walk.selected):
            return dict(title=w.EXPIRED)
        try:
            return self.apply(change)
        finally:
            walk.state.end_save()

    def apply(self, change):
        c = change.control
        try:
            if c.read() != change.before:
                return self.stale(c)
        except ERRORS:
            return self.handoff(c.area, failure=w.SETTING_UNAVAILABLE)
        observed = None
        try:
            try:
                saved = c.write(change.before, change.value)
            except (Unavailable, notices.Conflict, copy_checks.Conflict):
                return self.stale(c)
            except ERRORS:
                # A hook can fail after the owner persisted the choice.
                saved = False
            observed = c.read()
            if not (saved and observed.stored == change.value and observed.value == change.target
                    and observed.deck == change.before.deck and c.confirmed(observed)):
                return self.recover(change, observed)
        except ERRORS:
            return self.recover(change, observed)
        original = change.origin or change.baseline or change.before
        self.undo = (None if change.undo or observed.stored == original.stored
                     else Change(c, observed, original.stored, undo=True))
        if change.origin is not None:
            self.walk.latest = observed
            choices = [self.walk.button(self.item, "resume")]
        else:
            choices = [self.item(w.SETTING_OTHER, ("pick", c.area, c.key))]
        if self.undo:
            choices.insert(0, self.item(w.PUT_BACK, ("undo",), "undo"))
        value = c.label(observed.value)
        body = w.SETTING_PUT_BACK if change.undo else w.SETTING_DONE_TEXT
        if c.area == "copies":
            body = w.COPY_EFFECT[observed.value]
        returning = change.undo or change.value is INHERIT
        return dict(dict(kind="result", title=w.SETTING_DONE.format(title=c.title, value=value),
                         browsing=change.origin is not None, changed=c.id, previous=c.label(change.before.value),
                         spoken=w.SETTING_SPOKEN.format(title=c.title, value=value),
                         eyebrow=w.VERIFIED, choices=choices,
                         preview=c.preview(observed.value),
                         body=body,
                         command=c.command("reset" if change.value is INHERIT else "set", change.value)),
                    **c.say("undone" if returning else "done", target=value))

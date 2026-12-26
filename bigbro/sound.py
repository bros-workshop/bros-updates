"""Read levels and propose one checked Mixer change. An input here is metadata only."""
from dataclasses import dataclass, replace
import re

from actions import Cards
import mixer
from microphone import Probe
from playback import Changed, require, readable
import words as w


def target_name(text):
    return re.sub(r"^(?:just |only )?(?:my |the )?", "", text).removesuffix("'s volume").removesuffix(" volume")


def intent(text, *, names=False):
    """Only complete phrases. An app or a device still has to match the live graph."""
    text = text.removeprefix("bro ")
    if re.fullmatch(r"(?:put (?:the |my )?volume back|undo (?:the |my )?volume change)", text):
        return "sound.restore", {}
    if re.fullmatch(r"(?:(?:who|what|which apps?|what apps?) (?:is|are) (?:using|recording (?:with|from))|"
                    r"is (?:an app|anything|anyone|something) using|(?:what|which) (?:apps? )?(?:can )?hear me (?:through|on)) "
                    r"(?:a |the |my )?(?:mic|microphone)(?: (?:right )?now)?|"
                    r"(?:(?:which|what) (?:mic|microphone) (?:would|will|does) (?:my |the |a )?call use|"
                    r"(?:which|what) (?:mic|microphone) am i using|is (?:my |the )?(?:mic|microphone) (?:muted|on|off)|"
                    r"(?:check|show|read) (?:my |the )?(?:mic|microphone)(?: level)?)", text):
        return "sound.levels", {"target": "microphone"}
    if re.fullmatch(r"(?:(?:my |the )?(?:sound|audio|headphones|speakers) (?:is|are) not working|"
                    r"(?:there is |there's )?no sound|(?:why )?is (?:my |the |it )?(?:sound |audio |output )?muted|"
                    r"what is (?:my |the )?volume(?: at)?|(?:check|show) (?:the |my )?(?:volume|sound levels))", text):
        return "sound.levels", {"target": "default"}
    if m := re.fullmatch(r"how loud is (.+)|what volume is (.+) at|is (.+) muted", text):
        name = target_name(next(x for x in m.groups() if x))
        if name not in {"it", "sound", "audio", "volume"}:
            return "sound.levels", {"target": name}
    # Excluding an app is possible only by choosing a different app. A device
    # level affects everything on it, including the app the person protected.
    exclude = ""
    if " without " in text:
        if not (part := re.fullmatch(r"(.+) without (?:touching|changing) (.+)", text)):
            return
        text, exclude = part[1], target_name(part[2])
        if not exclude:
            return

    def propose(target, action, value):
        return "sound.set", dict(target=target, action=action, value=value, exclude=exclude)

    if m := re.fullmatch(r"(mute|unmute)(?: (.+))?", text):
        target = target_name(m[2] or "default")
        if target not in {"notifications", "notices", "phone", "desktop sounds", "everything", "all"}:
            return propose(target, "mute", m[1] == "mute")
    if m := re.fullmatch(r"(?:turn|switch) (?:(off|on) (?:my |the )?(mic|microphone|sound|audio|volume)|"
                         r"(?:my |the )?(mic|microphone|sound|audio|volume) (?:back )?(off|on))", text):
        return propose(m[2] or m[3], "mute", (m[1] or m[4]) == "off")
    if m := re.fullmatch(r"(?:set|turn|put|change) (.+?) (?:to |at )?(half|\d{1,3})(?: ?%| percent)?", text):
        target = target_name(m[1])
        if names or re.search(r"\b(volume|sound|audio|mic|microphone|speakers?|headphones?|headset)\b", m[1]):
            return propose(target, "level", 50 if m[2] == "half" else int(m[2]))
    if m := re.fullmatch(r"(?:turn|bring) (.+?) (up|down)|(?:turn )?(up|down) (?:the |my )?(volume|sound|audio)|"
                         r"(lower|raise) (.+)|make (.+?) (quieter|louder)", text):
        target = target_name(m[1] or m[4] or m[6] or m[7])
        if m[5] and not names and target not in DEVICES:
            return
        step = -mixer.STEP if (m[2] or m[3] or m[5] or m[8]) in {"down", "lower", "quieter"} else mixer.STEP
        return propose(target, "step", step)


DEFAULTS = {"default": "output", "output": "output", "sound": "output", "audio": "output", "volume": "output",
            "microphone": "input", "mic": "input", "input": "input"}
DEVICES = DEFAULTS.keys() | mixer.TYPE_WORDS.keys()
PICK_APP = {"game", "this game", "app", "this app", "browser", "this browser", "music", "video", "this"}


@dataclass(frozen=True)
class Level:
    kind: str
    key: str
    label: str
    level: int
    muted: bool
    nodes: tuple
    main: bool = False
    listeners: tuple = ()


@dataclass(frozen=True)
class Change:
    before: Level
    after: Level
    undo: bool = False

    @property
    def ability(self):
        return "sound.restore" if self.undo else "sound.set"

    @property
    def is_mute(self):
        return self.after.muted != self.before.muted

    @property
    def guard(self):
        """Mike, December 24, 2026: “Turning off the mic or the camera should happen without confirmation. Turning
        on should require confirmation”. Undoing Off is turning it on, so only where it ends up counts."""
        old, new = self.before, self.after
        if new.kind == "input" and not new.muted and (old.muted or old.level == 0 < new.level):
            return "microphone"  # A live call may hear someone the moment this input opens.
        if new.level > 100 and not new.muted and (old.muted or new.level > old.level):
            return "loud"
        return ""


def connected(st, device_id):
    """Only recording streams actually linked to this source."""
    return tuple(sorted((s["app"], s["id"], s["serial"]) for s in st["streams"]
                        if s["kind"] == mixer.RECORDING and s["effective"] == device_id))


def playback_apps(st):
    return [a for a in st["apps"] if a["kind"] == mixer.PLAYBACK and a["streams"] and readable(a["app"])]


def find(st, target):
    if kind := DEFAULTS.get(target):
        return [d for d in st["devices"] if d["kind"] == kind and d["name"] == st["default"][kind]["effective"]]
    apps = playback_apps(st)
    if target in PICK_APP:
        return apps
    return ([a for a in apps if target == a["app_key"] or a["phone"] and target in mixer.PHONE_WORDS]
            + [d for d in st["devices"] if target in (d["label"].casefold(), d["name"].casefold())
               or d["kind"] == "output" and d["type"] in mixer.TYPE_WORDS.get(target, ())])


def snapshot(st, item, *, partial=None):
    """A later approval must refer to these nodes, at these readings, on the same route."""
    if item["kind"] != mixer.PLAYBACK:
        kind, key, label = item["kind"], item["name"], item["label"]
        require(readable(label) and key and type(item["serial"]) is int)
        require(sum(d["name"] == key or d["label"].casefold() == label.casefold() for d in st["devices"]) == 1)
        main = st["default"][kind]["effective"] == key
        audience = connected(st, key) if kind == "input" else ()
        level = Level(kind, key, label, item["volume"], item["mute"], ((item["id"], item["serial"]),), main, audience)
    else:
        app, key = item["app"], item["wp_key"]
        require(readable(app) and mixer.KEY_RE.fullmatch(key or "") and key.startswith("Output/"))
        require(mixer.find_app(st["apps"], app, mixer.PLAYBACK) is item)
        require(sum(a["wp_key"] == key for a in st["apps"]) == 1)
        streams = item["streams"]
        pairs = {(s["level"], s["mute"]) for s in streams}
        if partial and len(pairs) == 2:
            # The owner could have failed between two streams. Only the exact
            # old and requested values on the very same streams can be repaired.
            pairs.discard((partial.level, partial.muted))
        require(len(pairs) == 1)
        value, mute = pairs.pop()
        nodes = []
        for s in streams:
            props = st["_graph"].nodes[s["id"]]["info"]["props"]
            require(type(s["serial"]) is int and mixer.wp_key(props) == key)
            nodes.append((s["id"], s["serial"], key, s["effective"]))
        level = Level("app", app, app, value, mute, tuple(sorted(nodes)))
    require(type(level.level) is int and 0 <= level.level <= mixer.MAX_PCT and type(level.muted) is bool)
    # The owner changes all channels together. Never flatten a custom balance.
    for node, *_ in level.nodes:
        channels = mixer.props_param(st["_graph"].nodes[node]).get("channelVolumes")
        require(channels and len(set(channels)) == 1)
    return level


def reread(st, old, partial=None):
    if old.kind == "app":
        row = mixer.find_app(playback_apps(st), old.key, mixer.PLAYBACK)
    else:
        row = next((d for d in st["devices"] if d["name"] == old.key and d["kind"] == old.kind), None)
    require(row is not None)
    return snapshot(st, row, partial=partial)


def apply(change, started, partial=None):
    """The Mixer owns writes. Check the identity again inside its device operation."""
    before, after = change.before, change.after
    value = ("on" if after.muted else "off") if change.is_mute else after.level
    if before.kind == "app":
        st = mixer.read_state()
        require(reread(st, before, partial) == before)
        started()
        op = mixer.op_app_mute if change.is_mute else mixer.op_app_level
        op(st, before.key, value)
    else:
        def review(st, row):
            require(snapshot(st, row) == before)
            started()
        op = mixer.op_mute if change.is_mute else mixer.op_volume
        op(before.key, value, review=review)
    require(reread(mixer.read_state(), before) == after)


def reading(item):
    return (w.SOUND_MUTED if item.muted else w.SOUND_LEVEL).format(label=item.label, level=item.level)


def value_text(item):
    return (w.LEVEL_MUTED if item.muted else w.LEVEL_VALUE).format(level=item.level)


def requested(old, action, value):
    if action == "mute" and type(value) is bool:
        return replace(old, muted=value)
    if action == "level" and type(value) is int and 0 <= value <= mixer.MAX_PCT:
        return replace(old, level=value)
    if action == "step" and type(value) is int and abs(value) == mixer.STEP:
        return replace(old, level=mixer.next_level(old.level, ("up" if value > 0 else "down", abs(value))))
    raise ValueError(action)


def streams(st, kind):
    """Link names only. Never include stream media names, which can be titles or URLs."""
    side = "output" if kind == mixer.PLAYBACK else "input"
    labels = {d["name"]: d["label"] for d in st["devices"] if d["kind"] == side and readable(d["label"])}
    links = []
    for s in st["streams"]:
        if s["kind"] != kind or not readable(s["app"]):
            continue
        label = labels.get(s["effective"])
        if not label and kind == mixer.RECORDING:
            continue
        line = w.LEVEL_LINK.format(app=s["app"], label=label or w.LEVEL_DETACHED)
        if s["mute"] or s["level"] == 0:
            line += w.LEVEL_SILENT
        if line not in links:
            links.append(line)
    return "\n".join(links)


class Levels(Cards):
    intent = staticmethod(intent)
    shortcuts = {}

    def __init__(self, command, meter):
        super().__init__(command)
        self.meter = meter

    @property
    def label(self):
        return w.LEVEL_RETURN.format(label=self.undo.before.label)

    def active(self):
        return self.undo

    def plan(self, name, *, target="", action="", value=None, exclude=""):
        if name == "sound.restore":
            return self.preview(self.undo) if self.undo else dict(title=w.LEVEL_NONE)
        if name == "sound.levels":
            action = ""
        try:
            st = mixer.read_state()
            if exclude:
                if target in {"sound", "volume", "audio", "default"}:
                    target = "app"
                if target in DEVICES or not any(a["app_key"] == exclude for a in playback_apps(st)):
                    return dict(title=w.LEVEL_EXCLUDE, body=w.START_SOUND)
            rows = [r for r in find(st, target) if not exclude or r["kind"] == mixer.PLAYBACK and r["app_key"] != exclude]
            if not rows:
                if target in DEFAULTS:
                    return dict(title=w.LEVEL_MISSING[DEFAULTS[target]], body=w.LEVEL_CONNECT)
                return dict(title=w.NOT_FOUND, body=w.START_SOUND, command=self.command("mixer state"))
            if len(rows) > 1 or target in PICK_APP:
                choices = []
                for row in rows:
                    try:
                        item = snapshot(st, row)
                    except mixer.MixerError:
                        continue
                    proposal = Change(item, requested(item, action, value)) if action else item
                    choices.append(self.button(item.label, proposal, "wave-sine"))
                if not choices:
                    return dict(title=w.LEVEL_MIXED, body=w.LEVEL_CHECK)
                return dict(title=w.LEVEL_PICK, choices=choices)
            item = snapshot(st, rows[0])
            if action:
                return self.preview(Change(item, requested(item, action, value)))
            return self.describe(st, item)
        except Changed:
            return dict(title=w.LEVEL_MIXED, body=w.LEVEL_CHECK, command=self.command("mixer state"))
        except (OSError, mixer.MixerError):
            return dict(title=w.NO_AUDIO, body=w.AUDIO_SERVICE)
        except ValueError:
            return dict(title=w.LEVEL_RANGE)

    def nudge(self, up):
        """One step for whatever changed last, or for the output."""
        step = mixer.STEP if up else -mixer.STEP
        try:
            if self.undo and self.undo.before.kind != "input":
                item = reread(mixer.read_state(), self.undo.before)
                return dict(self.preview(Change(item, requested(item, "step", step))), ability="sound.set")
        except (Changed, OSError, mixer.MixerError):
            pass  # It has gone, so this is about what plays now.
        return dict(self.plan("sound.set", target="default", action="step", value=step), ability="sound.set")

    def describe(self, st, item):
        if item.kind == "input":
            detail = streams(st, mixer.RECORDING)
            body = w.LEVEL_LISTENERS if detail else w.LEVEL_NO_INPUTS
        elif item.kind == "output":
            detail = streams(st, mixer.PLAYBACK)
            body = w.LEVEL_OUTPUTS if detail else w.START_SOUND
        else:
            detail = ""
            body = w.LEVEL_APP
        choices = [self.button(w.LEVEL_UNMUTE if item.muted else w.LEVEL_MUTE,
                              Change(item, replace(item, muted=not item.muted)), "wave-sine")]
        if item.kind == "input" and item.main and not item.muted:
            choices.insert(0, self.meter.launch_button(Probe(item.key, item.label, *item.nodes[0])))
        if not item.muted:
            for step in (-mixer.STEP, mixer.STEP):
                target = requested(item, "step", step)
                if target != item:
                    choices.append(self.button(w.LEVEL_TO.format(level=target.level), Change(item, target), "wave-sine"))
        return dict(eyebrow=w.LEVEL_KIND[item.kind], title=reading(item), body=body, detail=detail,
                    choices=choices, command=self.command("mixer state"))

    def sentence(self, change):
        item = change.after
        path = "mixer " + ("app-" if item.kind == "app" else "")
        target = "default" if item.kind == "output" and item.main else item.label
        if change.is_mute:
            return self.command(path + "mute", target, "on" if item.muted else "off")
        return self.command(path + "volume", target, str(item.level))

    def sample(self, change):
        item = change.after
        body = w.LEVEL_SCOPE[item.kind]
        if item.kind == "input" and item.listeners and not item.muted:
            apps = ", ".join(sorted({a for a, *_ in item.listeners if readable(a)}))
            body = w.LEVEL_LIVE.format(apps=apps) if apps else w.LEVEL_INPUT_ACTIVE
        if item.level > 100 and not item.muted:
            body += " " + w.LEVEL_BOOST
        return dict(title=w.LEVEL_ASK.format(label=item.label), source=value_text(change.before),
                    target=value_text(item), body=body, command=self.sentence(change))

    def preview(self, change):
        if isinstance(change, Level):
            try:
                st = mixer.read_state()
                require(reread(st, change) == change)
                return self.describe(st, change)
            except (OSError, mixer.MixerError):
                return dict(title=w.CHANGED, body=w.LEVEL_CHECK)
        if change.before == change.after:
            return dict(title=reading(change.after), command=self.sentence(change))
        return self.offer(change, **self.sample(change), confirm=w.PUT_BACK if change.undo else w.LEVEL_CONFIRM)

    def commit(self, change):
        started = False

        def begin():
            nonlocal started
            started = True

        reverse = Change(change.after, change.before, True)
        try:
            apply(change, begin)
        except (mixer.MixerError, OSError):
            if not started:
                if self.undo == change:
                    self.undo = None
                return dict(title=w.CHANGED, body=w.LEVEL_CHECK)
            # Never undo a manual change or write to a replacement device.
            try:
                apply(reverse, begin, partial=change.before)
                body = w.LEVEL_RESTORED.format(label=change.before.label, value=value_text(change.before))
            except (mixer.MixerError, OSError):
                body = w.LEVEL_CHECK
            return dict(title=w.SETTING_FAILED, body=body, phase="failed")
        self.undo = None if change.undo else reverse
        item = change.after
        title = reading(item)
        if item.muted and not change.is_mute:
            title = w.LEVEL_KEPT_MUTE.format(label=item.label, level=item.level)
        # He can't hear the next sentence, so he says how to turn it back on and stops listening.
        deaf = dict(spoken=w.SAID_MIC_OFF, last=True) if item.kind == "input" and item.main and item.muted else {}
        return dict(deaf, kind="result", eyebrow=w.VERIFIED, title=title, command=self.sentence(change),
                    choices=[self.button(w.PUT_BACK, self.undo, "undo")] if self.undo else [])

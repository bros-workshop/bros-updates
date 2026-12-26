"""One reversible playback route. Mixer owns every write and the return timer."""
from dataclasses import dataclass
import os
import re
from pathlib import Path
import secrets
import shutil
import time

from lingo import grammar
import mixer
from readings import clock
import words as w


class Changed(mixer.MixerError):
    def __init__(self):
        super().__init__(w.CHANGED)


def require(condition):
    if not condition:
        raise Changed()


def readable(name):
    return bool(name and name.isprintable() and len(name) <= 90 and name == " ".join(name.split()))


@dataclass(frozen=True)
class Output:
    name: str
    label: str
    serial: int
    form: str = ""


def output(st, name):
    devices = [d for d in st["devices"] if d["kind"] == "output"]
    matches = [d for d in devices if d["name"] == name]
    require(len(matches) == 1)
    d = matches[0]
    require(readable(d["label"]) and isinstance(d["serial"], int))
    require(sum(x["label"].casefold() == d["label"].casefold() for x in devices) == 1)
    return Output(name, d["label"], d["serial"], d.get("type", ""))


@dataclass(frozen=True)
class Route:
    app: str
    key: str
    streams: tuple
    current: Output
    follows: bool
    default: Output
    override: str = ""
    deadline: int = 0
    original: Output | None = None


def route(st, app):
    """Reject an ambiguous identity, split route or shared WirePlumber entry."""
    require(app and app["kind"] == mixer.PLAYBACK and app["streams"] and readable(app["app"]))
    key = app["wp_key"]
    require(mixer.KEY_RE.fullmatch(key or "") and key.startswith("Output/"))
    graph = st["_graph"]
    streams = app["streams"]
    for stream in streams:
        props = graph.nodes[stream["id"]]["info"]["props"]
        require(isinstance(stream["serial"], int) and mixer.wp_key(props) == key)
        require(not stream["chosen_missing"] and stream["effective"] == app["effective"])
    matches = [a for a in st["apps"] if a["wp_key"] == key]
    require(matches == [app] and len(mixer.route_choices(app)) == 1)
    default = output(st, st["default"]["output"]["effective"])
    current = output(st, app["effective"])
    require((app["chosen"] or default.name) == current.name)
    active = [r for r in st["overrides"] if r["kind"] == mixer.PLAYBACK and
              (r.get("wp_key") == key or r["app_key"] == app["app_key"])]
    require(len(active) <= 1)
    serials = tuple(sorted((s["id"], s["serial"]) for s in streams))
    fields = app["app"], key, serials, current, app["chosen"] is None, default
    if not active:
        return Route(*fields)
    r = active[0]
    require(r["status"] == "active" and mixer.still_ours(st, r) and r["deadline"] > mixer.now())
    before = r["before"]
    pinned = before["remembered"] or next((x for x in before["chosen"] if x), None)
    return Route(*fields, r["id"], r["deadline"], output(st, pinned) if pinned else None)


@dataclass(frozen=True)
class Move:
    source: Route
    to: Output
    seconds: int = 1200
    exact: bool = True

    @property
    def ability(self):
        return "playback.restore" if self.source.override else "playback.move"


@dataclass(frozen=True)
class AppChoice:
    source: Route
    destination: str
    seconds: int
    by_type: bool = False


def inspect(st, name):
    return route(st, mixer.find_app(st["apps"], name, mixer.PLAYBACK))


def available():
    runtime = os.environ.get("PIPEWIRE_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    return bool(runtime and (Path(runtime) / "pipewire-0").is_socket() and shutil.which("pw-dump"))


def ends(deadline):
    if time.localtime(deadline)[:3] == time.localtime(mixer.now())[:3]:
        return mixer.clock_text(deadline)
    return time.strftime("%a, %b %-d, ", time.localtime(deadline)) + mixer.clock_text(deadline)


def duration(seconds):
    for unit, count in [(3600, w.HOURS), (60, w.MINUTES), (1, w.SECONDS)]:
        if seconds % unit == 0:
            return count[int(seconds != unit)].format(n=seconds // unit)


def retry(title, body=""):
    return dict(title=title, body=body, choices=[dict(id="sound", text=w.RETRY, icon="restore")])


def complaint(text):
    """Route a report of missing sound to the existing read-only Mixer checks."""
    match = re.fullmatch(r"(?:(?:why )?can not i hear|i (?:can not|cannot) hear)(?: (.+))?|"
                         r"(.+?) (?:is not playing|has no|does not play|is not making) (?:any )?(?:audio|sound)", text)
    if match:
        app = match[1] or match[2]
        if app and app not in {"anything", "any sound", "anything at all", "sound", "the sound", "it", "audio"}:
            return "playback.route", {"app": app}
        return "playback.level", {}


def intent(argv):
    """Translate a Lingo match, without running it or accepting extra arguments."""
    if argv[:2] == ["mixer", "move"] and len(argv) in (4, 6):
        seconds = 1200
        if len(argv) == 6:
            seconds = grammar.duration_seconds([argv[5]]) if argv[4] == "for" else None
        elif "for" in argv[3].split():
            seconds = None
        return "playback.move", dict(app=argv[2], output=argv[3], seconds=seconds or 0)
    if argv[:2] == ["mixer", "route"] and len(argv) == 3:
        return "playback.route", dict(app=argv[2])
    if argv[:2] == ["mixer", "back"]:
        return "playback.restore", {}


class Playback:
    def __init__(self, command):
        self.command = command
        self.receipts = {}
        self.clear()

    def clear(self):
        self.options = {}
        self.review = None

    def option(self, item, text, icon):
        key = secrets.token_hex(8)
        self.options[key] = item
        return dict(id=key, text=text, icon=icon)

    def destination(self, st, src, words, seconds, *, by_type=False):
        devices = [d for d in st["devices"] if d["kind"] == "output"]
        direct = [d for d in devices if words.casefold() in (d["name"].casefold(), d["label"].casefold())]
        if by_type:
            # “The headphones” names a kind, even if one device happens to be named Headphones.
            direct = []
            devices = [d for d in devices if d["type"] in mixer.TYPE_WORDS[words]]
        matches = []
        for device in direct or devices:
            try:
                matches.append(mixer.find_device([device], words, "output"))
            except mixer.MixerError:
                continue
        if len(matches) > 1:
            picks = []
            for d in matches:
                target = output(st, d["name"])
                picks.append(self.option(Move(src, target, seconds), target.label, "wave-sine"))
            return dict(title=w.WHICH_OUTPUT.format(app=src.app), choices=picks)
        if not matches:
            return retry(w.NOT_FOUND, w.START_SOUND)
        target = output(st, matches[0]["name"])
        tokens = [t for t in re.findall(r"[a-z0-9]+", words.casefold()) if t not in mixer.FILLER]
        exact = bool(direct) or (len(tokens) == 1 and matches[0]["type"] in mixer.TYPE_WORDS.get(tokens[0], ()))
        return self.preview(st, Move(src, target, seconds, exact))

    def app_choices(self, st, name, destination, seconds):
        choices = []
        for entry in st["apps"]:
            try:
                src = route(st, mixer.find_app([entry], name, mixer.PLAYBACK))
            except mixer.MixerError:
                continue
            item = AppChoice(src, destination, seconds) if destination else src
            choices.append(self.option(item, src.app, "wave-sine"))
        if len(choices) > 1:
            return dict(title=w.WHICH_APP_MOVE if destination else w.WHICH_APP, choices=choices)
        return retry(w.NOT_FOUND, w.START_SOUND)

    def request(self, *, app=None, destination=None, seconds=1200, back=False, choice=None):
        if not 5 <= seconds <= 604800:
            return retry(w.BAD_DURATION)
        try:
            st = mixer.read_state()
        except (mixer.MixerError, OSError):
            return retry(w.NO_AUDIO, w.AUDIO_SERVICE)
        try:
            if isinstance(choice, AppChoice):
                src = choice.source
                require(inspect(st, src.app) == src)
                if src.override:
                    return self.finding(st, src)
                return self.destination(st, src, choice.destination, choice.seconds, by_type=choice.by_type)
            if isinstance(choice, Move):
                require(inspect(st, choice.source.app) == choice.source)
                return self.preview(st, choice)
            if isinstance(choice, Route):
                require(inspect(st, choice.app) == choice)
                return self.finding(st, choice)
            if app is not None:
                try:
                    src = inspect(st, app)
                except mixer.MixerError as error:
                    if error.code == 2:
                        return self.app_choices(st, app, destination, seconds)
                    raise
                if destination is None:
                    return self.finding(st, src)
                if src.override:
                    return self.finding(st, src)
                return self.destination(st, src, destination, seconds)
            choices = []
            skipped = False
            for app in st["apps"]:
                if app["kind"] != mixer.PLAYBACK or not app["streams"]:
                    continue
                try:
                    src = route(st, app)
                except Changed:
                    skipped = True
                    continue
                if not back or src.override:
                    item = Move(src, src.original or src.default) if back else src
                    choices.append(self.option(item, w.APP_OUTPUT.format(app=src.app, output=src.current.label), "wave-sine"))
            if back:
                if not choices:
                    return retry(w.NO_MOVE, w.UNCLEAR if skipped else "")
                if len(choices) == 1:
                    return self.preview(st, self.options[choices[0]["id"]])
                return dict(title=w.WHICH_BACK, choices=choices)
            if not choices and skipped:
                return retry(w.NO_ROUTE, w.UNCLEAR)
            name = mixer.label_for(st, st["default"]["output"]["effective"])
            body = w.DEFAULT.format(label=name) if readable(name) and st["default"]["output"]["effective"] else ""
            if not choices:
                return retry(w.SILENT, (body + " " + w.START_SOUND).strip())
            return dict(eyebrow=w.PLAYBACK, title=w.WHICH_APP, body=w.UNCLEAR if skipped else body,
                        choices=choices, command=self.command("mixer state"))
        except Changed:
            return retry(w.CHANGED if choice else w.NO_ROUTE, w.UNCLEAR)
        except mixer.MixerError:
            return retry(w.NOT_FOUND, w.START_SOUND)

    def finding(self, st, src):
        info = dict(eyebrow=w.PLAYBACK, title=w.PLAYING.format(app=src.app, label=src.current.label),
                    command=self.command("mixer route", src.app))
        if src.override:
            undo = self.option(Move(src, src.original or src.default), w.PUT_BACK, "undo")
            return dict(info, body=w.UNTIL.format(end=ends(src.deadline)), choices=[undo])
        destinations = []
        for d in st["devices"]:
            if d["kind"] != "output" or d["name"] == src.current.name:
                continue
            try:
                target = output(st, d["name"])
            except Changed:
                continue
            destinations.append(self.option(Move(src, target), target.label, "clock"))
        body = w.FOLLOWS if src.follows else w.PINNED
        if not destinations:
            return dict(info, body=body + " " + w.CONNECT, choices=retry("")["choices"])
        return dict(info, body=body, prompt=w.TRY_OUTPUT, choices=destinations)

    def preview(self, st, move):
        src, to = move.source, move.to
        require(output(st, to.name) == to)
        if src.current == to and not src.override:
            return self.finding(st, src)
        if src.override:
            heading = w.BACK.format(app=src.app)
            body = w.END_MOVE.format(app=src.app) + " " + (w.FOLLOWS_AGAIN if not src.original else w.PIN_AGAIN)
            confirm = w.PUT_BACK
            code = self.command("mixer back", src.override)
        else:
            length = duration(move.seconds)
            heading = w.MOVE.format(app=src.app, length=length)
            finish = w.RETURN_DEFAULT if src.follows else w.RETURN_PIN
            body = w.SCOPE.format(app=src.app) + " " + finish.format(label=src.current.label, length=length)
            confirm = w.MOVE_SOUND
            code = self.command("mixer move", src.app, to.label, "for", *length.split())
        token = secrets.token_hex(12)
        self.review = token, move, clock() + 45
        return dict(eyebrow=w.REVIEW, title=heading, body=body, confirm=confirm, review=token,
                    source=src.current.label, target=to.label, command=code)

    def sample(self, move):
        return dict(kind="preview", eyebrow=w.PREVIEW,
                    title=w.SOUND_PREVIEW.format(app=move.source.app, label=move.to.label))

    def approve(self, token):
        review = self.review
        self.clear()
        if not review or token != review[0] or clock() >= review[2]:
            return retry(w.EXPIRED, w.REVIEW_AGAIN)
        return self.commit(review[1], review[2])

    def commit(self, move, expiry, *, guard=None):
        src, to = move.source, move.to

        def check(st, app, target):
            require(clock() < expiry)
            require(route(st, app) == src and output(st, to.name) == to)
            require(target == (src.current.name if src.override else to.name))
            if guard:
                guard(st, app, target)

        try:
            with mixer.route_lock(wait=False):
                require(not any(r["status"] == "pending" for r in mixer.load_overrides()))
                if src.override:
                    result = mixer.op_expire(src.override, "back", review=check)
                else:
                    result = mixer.op_override_start(src.app, to.name, [f"{move.seconds}s"], review=check)
                return self.verify(move, result)
        except Changed:
            return retry(w.CHANGED, w.REVIEW_AGAIN)
        except (mixer.MixerError, OSError):
            return retry(w.UI["error"], w.CHECK_SOUND)

    def verify(self, move, result):
        src, to = move.source, move.to
        try:
            fresh = inspect(mixer.read_state(), src.app)
            require(result.get("ok") and fresh.current == to and fresh.default == src.default)
            require(fresh.key == src.key and fresh.streams == src.streams and fresh.app == src.app)
            if src.override:
                require(result.get("status") == "ended" and not fresh.override)
                require(fresh.follows == (src.original is None))
            else:
                require(result.get("remembered_saved") and fresh.override and fresh.override == result.get("override"))
                require(fresh.original == (None if src.follows else src.current))
                require(fresh.deadline == result.get("deadline") and not fresh.follows)
        except (mixer.MixerError, OSError):
            return self.recover(move, result)
        if src.override:
            self.receipts.pop(src.override, None)
            return dict(kind="result", eyebrow=w.VERIFIED, title=w.RESTORED.format(app=src.app, label=to.label),
                        body=w.FOLLOWS if fresh.follows else w.PINNED, command=self.command("mixer back", src.override))
        back = Move(fresh, fresh.original or fresh.default)
        self.receipts[fresh.override] = back
        return dict(kind="result", eyebrow=w.VERIFIED, title=w.PLAYING.format(app=src.app, label=to.label),
                    body=w.MOVED.format(end=ends(fresh.deadline)), deadline=fresh.deadline,
                    choices=[self.option(back, w.PUT_BACK, "undo")],
                    command=self.command("mixer move", src.app, to.label, "for", *duration(move.seconds).split()))

    def recover(self, move, result):
        """Still inside Mixer's lock. Only unwind our own live override on the same streams."""
        src = move.source

        def unchanged(st, app, target):
            now = route(st, app)
            require(now.override == result["override"] and now.key == src.key and now.streams == src.streams)
            require(now.current == move.to and target == move.to.name and now.default == src.default)

        try:
            if not src.override and result.get("override"):
                restored = mixer.op_expire(result["override"], "back", review=unchanged)
                require(restored.get("status") == "ended")
                require(inspect(mixer.read_state(), src.app) == src)
                return retry(w.UI["error"], w.SOUND_RESTORED.format(app=src.app, label=src.current.label))
        except (mixer.MixerError, OSError):
            pass
        return retry(w.UI["error"], w.CHECK_SOUND)

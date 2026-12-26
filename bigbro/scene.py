"""One review for two shell timers. The owners hold the receipt even after the window closes."""
from dataclasses import dataclass
import re
import time

from notices import quiet
from actions import Cards
from playback import duration, ends
import quiet_time
import screen
import words as w


def launch(value):
    if value in {"resume", "status"}:
        return "scene." + value, {}
    match = re.fullmatch(r"(movie|current):([0-9]{1,5}m?)", value)
    if match:
        return "scene.hold", {"colors": match[1], "minutes": quiet.minutes([match[2]])}
    return None


def intent(text):
    if text in {"is a scene active", "what scene is on", "when does the scene end", "show my scene",
                "check my scene", "check the scene", "bro bigbro scene status"}:
        return "scene.status", {}
    if text in {"end the scene", "end this scene", "end my scene", "stop the scene", "stop movie night",
                "end movie night", "put the scene back", "bro bigbro scene resume"}:
        return "scene.resume", {}
    match = re.fullmatch(r"(?:(?:hold|keep) (?:the |this |my )?(?:current )?scene|"
                         r"(?:(?:start |set up |get ready for (?:a )?)?(?:movie night|film night|a movie))|"
                         r"(?:bro )?bigbro scene (?:current|movie))"
                         r"(?: (?:for (?:the next )?)?(.+))?", text)
    if not match:
        return None
    colors = "movie" if re.search(r"\b(movie|film)\b", text) else "current"
    if match[1] in (None, "a while", "a bit"):
        return "scene.choices", dict(colors=colors)
    return "scene.hold", dict(colors=colors, minutes=quiet.minutes(match[1].split()))


@dataclass(frozen=True)
class Hold:
    ability = "scene.hold"
    notices: quiet.Status
    screen: screen.Reading
    colors: str
    minutes: int

    @property
    def mode(self):
        return "on" if self.colors == "current" and self.screen.warm else "off"


@dataclass(frozen=True)
class Release:
    ability = "scene.resume"
    notices: quiet.Status
    mode: str

    def matches(self, st):
        return (st.mode, st.until, st.revision) == (self.mode, self.notices.until, self.notices.revision)


def paired(state, st):
    if state.until > time.time() and st.mode in ("on", "off"):
        receipt = Release(state, st.mode)
        if receipt.matches(st):
            return receipt
    return None


def return_colors(receipt):
    """Clear our own override only. Even a replacement with the same end time has a different ticket."""
    try:
        st = screen.read()
        if not receipt.matches(st):
            return "other"
    except screen.afterglow.Stop:
        st = None
    try:
        screen.timer("resume", 0, receipt.notices.revision, 0)
    except screen.afterglow.Stop:
        pass  # The reply may be missing even after the shell did the work.
    try:
        now = screen.read(settle=True)
        if st and screen.verified(now, "none", 0, st.settings):
            return "back"
    except screen.afterglow.Stop:
        pass
    return "unknown"


def return_notices(receipt):
    try:
        return "other" if quiet.resume(receipt.notices).on else "back"
    except quiet.Changed:
        return "other"
    except quiet.Error:
        return "unknown"


class Scene(Cards):
    label = w.SCENE
    intent = staticmethod(intent)
    shortcuts = {"scene-status": ("scene.status", {}),
                 "scene-current": ("scene.choices", {"colors": "current"}),
                 "scene-movie": ("scene.choices", {"colors": "movie"})}

    def retry(self, title, body=w.SCENE_RETRY):
        return dict(title=title, body=body, eyebrow=w.SCENE,
                    choices=[dict(id="scene-status", text=w.RETRY, icon="restore")])

    def active(self):
        if self.undo and self.undo.notices.until <= time.time():
            self.undo = None
        return self.undo

    def recover(self):
        """A folded or reopened window can still find the exact pair. Matching times alone prove nothing."""
        if self.active():
            return self.undo
        try:
            st = quiet.read()
            if st.until:
                self.undo = paired(st, screen.read())
        except (quiet.Error, screen.afterglow.Stop):
            pass
        return self.undo

    def status(self, receipt, *, command="", confirmed=False):
        self.undo = receipt
        return dict(title=w.SCENE_UNTIL.format(end=ends(receipt.notices.until)),
                    body=w.SCENE_ACTIVE_WARM if receipt.mode == "on" else w.SCENE_ACTIVE_TRUE,
                    eyebrow=w.VERIFIED if confirmed else w.SCENE, kind="result",
                    choices=[self.button(w.PUT_BACK, receipt, "undo")], command=command,
                    deadline=receipt.notices.until, deadlineAction="scene-status")

    def plan(self, name, colors="current", minutes=0):
        if colors not in ("movie", "current"):
            raise ValueError(colors)
        if name == "scene.resume" and self.active():
            return self.preview(self.undo)
        try:
            state = quiet.read()
            st = screen.read()
        except quiet.OlderShell as err:
            return quiet_time.older_shell(err)
        except (quiet.Error, screen.afterglow.Stop):
            return self.retry(w.SCENE_UNAVAILABLE)
        if receipt := paired(state, st):
            if name == "scene.resume":
                return self.preview(receipt)
            if not screen.verified(st, st.mode, st.until, st.settings):
                self.undo = receipt
                return dict(title=w.SETTING_FAILED, body=w.SCENE_RETRY,
                            choices=[self.button(w.PUT_BACK, receipt, "undo")])
            return self.status(receipt, command=self.command("bigbro scene", "status"))
        if name in ("scene.status", "scene.resume"):
            if self.active() and (state == self.undo.notices or self.undo.matches(st)):
                return dict(title=w.SCENE_CHANGED, body=w.SCENE_ONE,
                            choices=[self.button(w.PUT_BACK, self.undo, "undo")])
            self.undo = None
            return dict(title=w.SCENE_NONE, eyebrow=w.SCENE, choices=[
                dict(id="scene-current", text=w.SCENE_KEEP, icon="clock"),
                dict(id="scene-movie", text=w.SCENE_MOVIE, icon="movie")])
        if state.on:
            return dict(title=w.SCENE_DND, body=w.SCENE_CHECK_DND,
                        choices=[dict(id="quiet-status", text=w.DND, icon="clock")])
        if not st.revision or not st.can_time:
            return dict(title=w.SCENE_GLOW, body=w.SCENE_CHECK_GLOW,
                        choices=[dict(id="screen", text=w.GLOW, icon="monitor")])
        if colors == "current" and st.warm and abs(st.shown * 100 - st.warmth) >= 0.1:
            return self.retry(w.SCENE_FADING)
        if name == "scene.choices" or not 1 <= minutes <= quiet.MAX_MINUTES:
            times = (90, 120, 180) if colors == "movie" else (25, 60, 120)
            return dict(eyebrow=w.SCENE_MOVIE if colors == "movie" else w.SCENE,
                        title=w.SCENE_LENGTH, body=w.DND_LENGTH if name == "scene.hold" else w.MOVIE_SCOPE if colors == "movie" else w.SCENE_SCOPE,
                        choices=[self.button(duration(n * 60), Hold(state, st, colors, n)) for n in times])
        return self.preview(Hold(state, st, colors, minutes))

    def sample(self, change):
        if isinstance(change, Release):
            return dict(title=w.SCENE_END, body=w.SCENE_RETURN, command=self.command("bigbro scene", "resume"))
        title = w.MOVIE_FOR if change.colors == "movie" else w.SCENE_FOR
        return dict(title=title.format(length=duration(change.minutes * 60)),
                    body=w.SCENE_REVIEW.format(colors=w.GLOW_LABEL.format(value=change.screen.warmth)
                                               if change.mode == "on" else w.GLOW_ORIGINAL),
                    command=self.command("bigbro scene", change.colors, str(change.minutes)))

    def preview(self, change):
        if isinstance(change, Hold):
            try:
                if quiet.read() != change.notices or screen.read() != change.screen:
                    return self.retry(w.SCENE_CHANGED)
            except (quiet.Error, screen.afterglow.Stop):
                return self.retry(w.SCENE_UNAVAILABLE)
        return self.offer(change, **self.sample(change),
                          confirm=w.PUT_BACK if isinstance(change, Release) else w.SCENE_START)

    def commit(self, change):
        if isinstance(change, Release):
            return self.finish(change)
        try:
            if screen.read() != change.screen:
                return self.retry(w.SCENE_CHANGED)
            deadline = int(time.time()) + 60 * change.minutes
            state = quiet.hold(change.notices, deadline)
        except quiet.Changed:
            return self.retry(w.SCENE_CHANGED)
        except quiet.Unconfirmed as error:
            return self.retry(w.SETTING_FAILED, w.DND_BACK if error.restored else w.DND_CHECK)
        except (quiet.Error, screen.afterglow.Stop):
            return self.retry(w.SCENE_UNAVAILABLE)
        receipt = Release(state, change.mode)
        try:
            screen.timer(change.mode, deadline, change.screen.revision, state.revision)
        except screen.afterglow.Stop:
            pass
        try:
            st = screen.read(settle=True)
            if (receipt.matches(st) and screen.verified(st, change.mode, deadline, change.screen.settings)
                    and quiet.read() == state):
                return self.status(receipt, command=self.sample(change)["command"], confirmed=True)
        except (quiet.Error, screen.afterglow.Stop):
            pass
        return self.finish(receipt, rollback=True)

    def finish(self, receipt, rollback=False):
        # Always attempt the second return even if the first owner is offline.
        color, notices = return_colors(receipt), return_notices(receipt)
        if "unknown" in (color, notices):
            self.undo = receipt
            return dict(title=w.SETTING_FAILED, body=w.SCENE_RETRY, phase="failed",
                        choices=[self.button(w.PUT_BACK, receipt, "undo")])
        self.undo = None
        if rollback:
            return self.retry(w.SETTING_FAILED, w.SCENE_UNWOUND if color == notices == "back" else w.SCENE_RETRY)
        if color == notices == "other":
            return self.plan("scene.status")
        title = w.SCENE_BACK if color == notices else w.SCENE_COLORS_BACK if color == "back" else w.DND_BACK
        return dict(kind="result", eyebrow=w.VERIFIED, title=title,
                    body=w.SCENE_NORMAL if color == notices else w.SCENE_MANUAL,
                    command=self.command("bigbro scene", "resume"))

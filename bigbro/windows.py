"""Find a lost window without opening a second copy of the app."""
from dataclasses import dataclass
import re

from actions import Cards
import app_names
import window_map as wm
import words as w


BROWSERS = frozenset({"firefox", "librewolf", "zen browser", "waterfox", "google chrome", "chromium",
                      "brave", "vivaldi", "microsoft edge", "opera", "tor browser", "floorp", "epiphany"})
ROLES = {
    "browser": BROWSERS, "web browser": BROWSERS,
    "file manager": {"dolphin", "files", "nautilus", "thunar"},
    "terminal": {"kitty", "ghostty", "konsole", "alacritty", "gnome-terminal", "terminal", "lingo"},
}
ROLES["files"] = ROLES["file manager"]
ALL = {"bigbro windows", "find a window", "windows", "open windows", "show all windows", "my open windows",
       "what windows are open", "what do i have open", "what apps do i have open", "which windows are open",
       "show me my open windows", "list my windows", "what is open", "where are my windows",
       "i can not find the thing i had open", "everything vanished from my screen", "all my windows are gone",
       "my window disappeared", "my window vanished", "i swiped and my app went away",
       "everything disappeared off my screen", "how do i switch between my open windows",
       "i lost a window when i unplugged my monitor", "my window is on a disconnected screen",
       "my window is off screen", "my window is offscreen", "i unplugged my monitor and lost a window",
       "i had a browser open and now i dont see it", "i had a browser open and now i do not see it",
       "show my open windows", "i unplugged my monitor and lost my window"}
TERMS = {"window", "windows", "app", "apps", "open window", "lost window", "missing window", "open windows"}
GO = r"(?:focus|go to|switch to|take me to|bring back|restore|unminimize)"


def intent(text):
    text = text.removeprefix("bro ")
    if text in ALL:
        return "windows.find", dict(app="browser" if "browser" in text else "")
    match = re.fullmatch(r"(?:where did|where is|find|locate|show me|i lost|i (?:can not|cannot) (?:find|see|switch to)|"
                         r"i (?:accidentally )?minimized|" + GO + r") "
                         r"(?:(?:my|the|a) )?(.+?)(?: go| go when i unplugged (?:the|my) monitor)?", text)
    lost = re.fullmatch(r"(?:(?:my|the) )?(.+?) (?:disappeared|vanished|is missing|is off ?screen|went away)"
                        r"(?: when i (?:clicked away|unplugged (?:the|my) monitor))?", text)
    bring = re.fullmatch(r"bring (?:(?:my|the) )?(.+?) (?:back|here|to me|back here)", text)
    if not (subject := lost or bring or match):
        return None
    raw = subject[1]
    named = re.fullmatch(r"(.+?) (?:window|windows|app)", raw)
    app = "" if raw in TERMS else named[1] if named else raw
    if app and not re.fullmatch(r"[\w.+()-]+(?: [\w.+()-]+){0,4}", app):
        return None
    if (app and not named and app not in {*ROLES, "game", "minimized"}
            and not app_names.launcher(app) and not app_names.lookup(app)):
        return None
    if bring and app:
        return "windows.recover", dict(app=app)
    return ("windows.focus" if app and re.match(GO + r" ", text) else "windows.find"), dict(app=app)


def matches(item, app):
    names = {item.name.casefold(), item.app.casefold(), item.app.casefold().split(".")[-1]}
    if not app or app in names or names & ROLES.get(app, set()):
        return True
    if app == "game":
        return item.desk == "name:gaming" or item.app.startswith("steam_app_")
    if app == "minimized":
        return item.minimized
    owner = app_names.lookup(app) or app_names.launcher(app)
    return bool(owner and owner.name == item.name)


@dataclass(frozen=True)
class Visit:
    layout: wm.Layout
    item: wm.Window
    query: str
    from_list: bool = False

    @property
    def ability(self):
        return "windows.recover" if self.layout.bring(self.item) else "windows.focus"

    @property
    def action(self):
        if self.layout.bring(self.item):
            return w.WINDOW_GET
        if self.item.minimized:
            return w.WINDOW_RESTORE
        if self.here:
            return w.WINDOW_SHOW
        return w.WINDOW_GO

    @property
    def here(self):
        return self.item.monitor == self.layout.here.number and self.item.desk == self.layout.here.desk

    def place(self):
        if self.layout.stranded(self.item):
            return w.WINDOW_OFFSCREEN
        if self.item.parked:
            return w.WINDOW_PARKED
        if self.item.minimized:
            return w.WINDOW_MIN
        if self.here:
            return w.WINDOW_NEAR
        desk = self.item.desk
        location = (w.WINDOW_NAMED.format(name=desk[5:]) if desk.startswith("name:")
                    else w.WINDOW_DESK.format(number=desk))
        if len(self.layout.screens) > 1:
            screen = self.layout.screen(self.item)
            output = w.WINDOW_LAPTOP if screen.built_in else w.WINDOW_DISPLAY.format(number=self.layout.screens.index(screen) + 1)
            return w.WINDOW_LOCATION.format(desk=location, screen=output)
        return location

    def title(self):
        where = self.place()
        text = {w.WINDOW_PARKED: w.WINDOW_HIDDEN, w.WINDOW_OFFSCREEN: w.WINDOW_AWAY,
                w.WINDOW_MIN: w.WINDOW_MINIMIZED, w.WINDOW_NEAR: w.WINDOW_HERE}.get(where, w.WINDOW_ON)
        return text.format(app=self.item.name, where=where)


class Windows(Cards):
    intent = staticmethod(intent)
    shortcuts = {"windows": ("windows.find", dict(app=""))}

    def __init__(self, command, push):
        super().__init__(command)
        self.push = push

    def active(self):
        return None

    def plan(self, name, *, app):
        if len(app) > 80:
            raise ValueError
        layout = wm.snapshot()
        if not layout:
            return self.failure(w.WINDOW_MISSING)
        rows = [item for item in layout.windows if matches(item, app)]
        command = w.WINDOW_BROWSER_COMMAND if app == "browser" else w.WINDOW_COMMAND
        if not rows:
            return dict(eyebrow=w.WINDOWS, title=w.WINDOW_NONE if app else w.WINDOW_EMPTY, command=command,
                        body=w.WINDOW_CHECK, choices=[dict(id="windows", text=w.WINDOW_OTHER, icon="apps")] if app else [])
        if len(rows) == 1:
            visit = Visit(layout, rows[0], app)
            if layout.bring(visit.item) and visit.item.grouped:
                return dict(eyebrow=w.WINDOWS, title=visit.title(), body=w.WINDOW_TABS)
            # A request to come here never silently takes someone elsewhere.
            # A request to focus never silently moves the window.
            if ((name == "windows.recover" and layout.bring(visit.item))
                    or (name == "windows.focus" and not layout.bring(visit.item))):
                return self.preview(visit)
            button = self.button(visit.action.format(app=visit.item.name), visit, "apps")
            return dict(eyebrow=w.WINDOWS, title=visit.title(), choices=[button], command=command,
                        body=w.WINDOW_MOVE if layout.bring(visit.item) else "")
        choices, seen = [], {}
        for row in rows:
            visit = Visit(layout, row, app, from_list=True)
            text = w.WINDOW_ROW.format(name=row.name, where=visit.place())
            seen[text] = seen.get(text, 0) + 1
            if seen[text] > 1:
                text = w.WINDOW_DUPLICATE.format(name=text, number=seen[text])
            choices.append(self.button(text, visit, "apps"))
        return dict(eyebrow=w.WINDOWS, title=w.WINDOW_PICK if app else w.WINDOW_COUNT.format(count=len(rows)),
                    body=w.WINDOW_MATCH, choices=choices, command=command)

    def sample(self, visit):
        return dict(eyebrow=w.WINDOWS, title=visit.title(), body=w.WINDOW_MOVE if visit.layout.bring(visit.item) else "")

    def preview(self, visit):
        if visit.layout.bring(visit.item) and visit.item.grouped:
            return self.failure(w.WINDOW_TABS)
        action = visit.action.format(app=visit.item.name)
        return self.offer(visit, title=w.WINDOW_QUESTION.format(action=action), confirm=action,
                          body=w.WINDOW_MOVE if visit.layout.bring(visit.item) else visit.title())

    def failure(self, title):
        return dict(eyebrow=w.WINDOWS, title=title, body=w.WINDOW_SWITCH, phase="failed",
                    choices=[dict(id="windows", text=w.WINDOW_RETRY, icon="restore")])

    def commit(self, visit):
        release = (lambda: self.push(dict(focusTransfer=True))) if self.push else None
        confirmed = wm.show(visit.layout, visit.item, release=release)
        if confirmed:
            return dict(title=visit.item.name, handoff=True)
        return self.failure(w.WINDOW_CHANGED if confirmed is None else w.SETTING_FAILED)

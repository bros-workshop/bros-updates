"""Find where the capture shortcuts lead. Identify the latest saved capture without reading clipboard history."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import time
import tomllib

from afterglow.lib import afterglow
from lingo import keys
from longboard import library
from actions import Cards
import capture_files as files
import home_sizes
import words as w


def intent(text):
    plain = text.removeprefix("bro ").replace("screen shot", "screenshot").replace("screen capture", "screenshot")
    if m := re.fullmatch(r"(open|copy|show) (?:my |the )?(?:last|latest|most recent) screenshot( in (?:its folder|files))?", plain):
        action = "reveal" if m[2] else m[1] if m[1] != "show" else "folder"
        return "screenshots." + action, {"capture": "all"}
    if plain in {"where screenshots go", "screenshot folder", "where screenshots are saved"}:
        return "screenshots.folders", {"capture": "all"}
    if plain in {"bigbro screenshots", "screenshots", "my screenshots", "i took a screenshot", "i lost my screenshot",
                 "i can not find my screenshot", "i cannot find my screenshot", "i can not find my screenshots",
                 "i took a screenshot and it disappeared", "what happened to my screenshot"}:
        return "screenshots.folder", {"capture": "all"}
    if m := re.fullmatch(r"(?:where (?:can i find|did|does|do|are|is|were|was|can i see)|"
                         r"find|show(?: me)?|open|check|take me to|help me find) "
                         r"(?:bros (?:put|save) |you (?:put|save) |i save )?(?:my |the |that |a |our )?"
                         r"(?:last |latest |saved )?(?:(full[ -]screen|whole screen|region|partial|area) )?"
                         r"screenshots?(?: folder| go| get saved| saved| stored| end up| kept| from today)?", plain):
        capture = "all" if not m[1] else "full" if "screen" in m[1] else "region"
        return ("screenshots.folders" if plain.startswith(("open ", "take me to ")) or "folder" in plain else "screenshots.folder",
                {"capture": capture})
    if m := re.fullmatch(r"(?:i (?:hit|pressed|used)|what (?:does|did)|where did) "
                         r"(?:(shift|super|alt|ctrl)[+ ])?(?:print(?: screen)?|prtsc)"
                         r"(?: do| save it| save my screenshot)?", plain):
        return "screenshots.folder", {"capture": (m[1] + "+" if m[1] else "") + "print"}


def settings():
    if os.getenv("HYPRBRO_TEST_SANDBOX") and not os.getenv("HYPRBRO_NOCTALIA"):
        return None
    try:
        ok, answer, _ = afterglow.msg("config-get", "shell.screenshot", timeout=2)
        if not ok or not answer.strip() or len(answer) > 16384:
            return None
        data = tomllib.loads(answer)
        if any(not isinstance(data.get(key, ""), str) for key in ("directory", "filename_pattern")):
            return None
        if any(type(data.get(key, False)) is not bool for key in ("copy_to_clipboard", "save_to_file", "annotate")):
            return None
        return data
    except (ValueError, OSError):
        return None


def directory(config):
    """A region has an explicit destination in binds.lua. Only full-screen follows the shell."""
    if config is None or not config.get("save_to_file", True) and not config.get("annotate"):
        return None
    folder = config.get("directory") or os.getenv("XDG_PICTURES_DIR")
    if not folder:
        return library.pictures_dir()
    if folder == "~":
        return Path.home()
    if folder.startswith("~/"):
        return Path.home() / folder[2:]
    if not config.get("directory") and folder.startswith("$HOME/"):
        return Path.home() / folder[6:]
    return Path(folder) if Path(folder).is_absolute() else None


def safe(path):
    return (path and path.is_absolute() and path.anchor == "/" and ".." not in path.parts
            and str(path).isprintable() and len(str(path)) <= 1024)


def label(path):
    if path.is_relative_to(Path.home()):
        return str(Path("~") / path.relative_to(Path.home()))
    return str(path)


def shortcuts(catalog):
    current = keys.session_catalog(catalog())
    lookup = {row.get("action"): re.sub(r"\s*\+\s*", "+", row["chord"]).title()
              for row in current.of_kind("key")
              if row.get("action", "").startswith("capture.") and row.get("live", True)}
    return lookup, getattr(current, "showing_defaults", False)


def region_path():
    return Path.home() / "Pictures" / "Screenshots"


@dataclass(frozen=True)
class Pick:
    action: str
    target: files.Picture | files.Folder

    @property
    def ability(self):
        return "screenshots." + self.action


class Screenshots(Cards):
    label = w.SHOTS
    shortcuts = {"screenshots": ("screenshots.folder", {"capture": "all"}),
                 "shot-folders": ("screenshots.folders", {"capture": "all"})}
    intent = staticmethod(intent)

    def __init__(self, command, catalog):
        super().__init__(command)
        self.catalog = catalog

    def active(self):
        return None

    def plan(self, name, *, capture):
        chords, defaults = shortcuts(self.catalog)
        lines, folders = [], []
        copy = chords.get("capture.region_to_clipboard")
        save = chords.get("capture.region_to_file")
        full = chords.get("capture.full_screen")
        if capture in {"print", "shift+print", "super+print", "alt+print", "ctrl+print"}:
            destinations = {key.lower(): mode for key, mode in
                            ((copy, "clipboard"), (save, "region"), (full, "full")) if key}
            capture = destinations.get(capture, "unbound")
        elif capture not in {"region", "full", "all"}:
            raise ValueError(capture)
        if copy and capture in {"all", "clipboard"}:
            lines.append(w.SHOT_COPY.format(key=copy))
        if capture in {"region", "all"}:
            path = region_path()
            if save:
                lines.append(w.SHOT_AREA.format(key=save, path=label(path)))
            if folder := files.folder(path):
                folders.append(folder)
        config = settings() if capture in {"full", "region", "all"} else None
        if capture in {"full", "all"}:
            path = directory(config)
            if safe(path) and (folder := files.folder(path)) and folder not in folders:
                folders.append(folder)
            if full:
                if config is None:
                    lines.append(w.SHOT_UNKNOWN.format(key=full))
                elif safe(path):
                    text = w.SHOT_EDITOR if config.get("annotate") else w.SHOT_FULL
                    lines.append(text.format(key=full, path=label(path)))
                elif config.get("copy_to_clipboard", True) and not config.get("save_to_file", True):
                    lines.append(w.SHOT_CLIP.format(key=full))
                else:
                    lines.append(w.SHOT_CUSTOM.format(key=full))
        if name != "screenshots.folders" and folders:
            try:
                if picture := files.latest(folders, capture, (config or {}).get("filename_pattern", "")):
                    if name != "screenshots.folder":
                        return self.preview(Pick(name.split(".")[1], picture))
                    return self.picture(picture, copy if capture == "all" else "")
            except files.ERRORS:
                lines.insert(0, w.SHOT_UNREADABLE)
        if not lines:
            lines.append(w.SHOT_NO_KEY)
        heading = w.SHOTS_DEFAULT if defaults else w.SHOTS
        options = [self.button(w.SHOT_OPEN.format(name=f.path.name or w.HOME), Pick("folder", f), "folder")
                   for f in folders]
        return dict(eyebrow=heading, title=lines[0], body=" ".join(lines[1:]), command=w.SHOT_COMMAND, choices=options)

    def picture(self, shot, key="", *, copied=False):
        stamp = time.localtime(shot.stamp[2] / 1e9)
        when = time.strftime("%-I:%M %p", stamp).replace(" ", "\u00a0")
        if stamp[:3] != time.localtime()[:3]:
            when = w.SHOT_DATE.format(day=time.strftime("%b %-d", stamp), when=when)
        choices = [dict(self.button(text, Pick(verb, shot), icon), inline=True)
                   for verb, text, icon in (("open", w.SHOT_VIEW, "eye"), ("copy", w.UI["copy"], ""),
                                            ("reveal", w.SHOT_SELECT, "folder"))]
        choices.append(dict(id="shot-folders", text=w.SHOT_WHERE, icon="folder", footer=True))
        body = label(shot.parent.path)
        if copied:
            body = w.SHOT_PASTE
        elif key:
            body += "\n" + w.SHOT_TIP.format(key=key)
        return dict(eyebrow=w.SHOTS, title=w.SHOT_COPIED if copied else w.SHOT_LATEST.format(when=when),
                    kind="result" if copied else "reading", body=body, shotImage=shot.thumbnail(), choices=choices,
                    command=w.SHOT_COMMAND)

    def preview(self, pick):
        view = self.sample(pick)
        if view.get("phase") == "failed":
            return view
        return self.offer(pick, **view, confirm=w.SHOT_VERBS[pick.action])

    def sample(self, pick):
        if pick.action == "folder":
            return dict(title=w.SHOT_ASK, body=label(pick.target.path))
        try:
            return dict(title=w.SHOT_QUESTIONS[pick.action], shotImage=pick.target.thumbnail(),
                        body=label(pick.target.parent.path))
        except subprocess.SubprocessError:
            return self.failure(w.SHOT_UNREADABLE)
        except (ValueError, OSError):
            return self.failure()

    def failure(self, title=w.SHOT_GONE):
        return dict(title=title, phase="failed", choices=[dict(id="screenshots", text=w.RETRY, icon="restore")])

    def commit(self, pick):
        target = pick.target
        parent = target if pick.action == "folder" else target.parent
        if parent.path != region_path() and parent.path != directory(settings()):
            return self.failure()
        try:
            if pick.action == "folder":
                with parent.open():
                    if home_sizes.show_uri(parent.path.as_uri()):
                        return dict(title=w.FOLDER_SENT.format(name=parent.path.name), handoff=True)
            else:
                with target.open() as source:
                    if pick.action == "reveal":
                        if home_sizes.show_uri(target.uri, select=True):
                            return dict(title=w.SHOT_SHOWN, handoff=True)
                    elif pick.action == "open":
                        reply = subprocess.run(["gio", "open", target.uri], stdin=subprocess.DEVNULL,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4)
                        if reply.returncode == 0:
                            return dict(title=w.SHOT_OPENED, handoff=True)
                    elif pick.action == "copy" and files.copy_image(target, source):
                        return self.picture(target, copied=True)
        except files.ERRORS:
            return self.failure()
        return self.failure(w.SETTING_FAILED)

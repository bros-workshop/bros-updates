"""The wire format, diagnostic log, and copy used by the desktop notices."""
from dataclasses import dataclass
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import stat

PACKET_LIMIT = 16 * 1024
LOG_LIMIT = 256 * 1024
BASE_SECONDS = {"good": 6, "warn": 10, "bad": 10}
LEVELS = {"info": "good", "warning": "warn", "error": "bad",
          "good": "good", "warn": "warn", "bad": "bad"}
LOCATION = re.compile(r"((?:[~/]|[.]{0,2}/)?[^\s:'\"()]+\.(?:lua|conf)):(?:\s*line\s*)?(\d+)", re.I)
LOCATION_AT = re.compile(r"in file (.+?\.(?:lua|conf))\s+at line\s+(\d+)", re.I)

MISSING_FILE = re.compile(r"file(?:notfounderror| not found)|no such file|missing file", re.I)
MISSING_PATH = re.compile(
    r"(?:no such file(?: or directory)?|file not found|missing file)\s*:\s*"
    r"""(?:"([^"\r\n]+)"|'([^'\r\n]+)'|([\w./~+-]+)(?=\s*$))""",
    re.I | re.M,
)

PALETTE = {
    "surface": "#151821", "fg": "#f5f8ff", "muted": "#b1bac9",
    "good": "#55ffc2", "warn": "#ffcf63", "bad": "#ff657e",
    "rainbow": ["#66ebff", "#79a9ff", "#cf88ff", "#ff75af", "#ffc176"],
}


def palette(deck):
    result = PALETTE.copy()
    raw = deck.get("palette", {}) if isinstance(deck, dict) else {}
    if not isinstance(raw, dict):
        return result
    for key in PALETTE.keys() - {"rainbow"}:
        color = raw.get(key)
        if isinstance(color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            result[key] = color
    colors = raw.get("rainbow")
    if isinstance(colors, list) and 2 <= len(colors) <= 16 and all(
        isinstance(color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", color) for color in colors
    ):
        result["rainbow"] = colors
    return result


def state_dir():
    return Path(os.environ.get("HYPRBRO_STATE") or
                Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro")


def socket_path():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not runtime or not Path(runtime).is_absolute() or not signature or "/" in signature:
        raise ValueError("no Hyprland session")
    return Path(runtime) / f"bros-notices-{signature}.sock"


@dataclass(frozen=True)
class Event:
    source: str
    severity: str
    raw: str

    @classmethod
    def load(cls, packet):
        if not packet or len(packet) > PACKET_LIMIT:
            raise ValueError("notice packet size")
        data = json.loads(packet.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("notice packet format")
        if not all(isinstance(data.get(key), str) and data[key].strip()
                   for key in ("source", "severity", "raw")):
            raise ValueError("notice packet fields")
        if len(data["source"]) > 80 or data["severity"] not in LEVELS:
            raise ValueError("notice packet source or severity")
        return cls(data["source"], data["severity"], data["raw"])

    def packet(self):
        return json.dumps(vars(self), ensure_ascii=False).encode("utf-8")


class DiagnosticLog:
    def __init__(self, path):
        self.path = path

    def append(self, event):
        line = (json.dumps({"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                            **vars(event)}, ensure_ascii=False) + "\n").encode("utf-8")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
        lock = os.open(self.path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(lock, "rb"):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fd = os.open(self.path, flags, 0o600)
            try:
                attrs = os.fstat(fd)
                if not stat.S_ISREG(attrs.st_mode) or attrs.st_uid != os.getuid() or attrs.st_nlink != 1:
                    raise OSError("unsafe notice log")
                os.fchmod(fd, 0o600)
                if attrs.st_size + len(line) > LOG_LIMIT:
                    os.replace(self.path, self.path.with_suffix(".jsonl.1"))
                    os.close(fd)
                    fd = None
                    fd = os.open(self.path, flags | os.O_EXCL, 0o600)
                with os.fdopen(fd, "ab", closefd=False) as stream:
                    stream.write(line)
            finally:
                if fd is not None:
                    os.close(fd)


@dataclass(frozen=True)
class Card:
    severity: str
    source: str
    title: str
    step: str
    detail: str = ""
    job: str = ""


def source_label(source):
    return {
        "hyprland": "Hyprland", "hyprland-config": "Hyprland", "bro": "BrOS",
        "doctor": "BrOS Doctor", "noctalia": "Noctalia", "kickflip": "Kickflip",
        "preview": "BrOS", "shortcuts": "Shortcuts", "sign-in": "Sign-in",
    }.get(source.casefold(), "BrOS")


def plain_summary(text):
    text = text.strip()
    if not text or len(text) > 160 or any(not character.isprintable() for character in text):
        return None
    if re.search(r"(?i)(?:traceback|stack trace|0x[0-9a-f]{5,}|\.so(?::|\s|$))", text):
        return None
    return text


def display_path(path):
    home = str(Path.home()) + "/"
    path = "".join(character for character in path.strip() if character.isprintable())
    if path.startswith(home):
        path = "~/" + path[len(home):]
    if len(path) > 192:
        path = path[:40] + "…" + path[-140:]
    return path


def missing_detail(raw):
    match = MISSING_PATH.search(raw)
    if not match:
        return ""
    path = next(part for part in match.groups() if part is not None)
    if not all(character.isprintable() for character in path):
        return ""
    return display_path(path)


def friendly(event):
    source, raw = event.source.casefold(), event.raw
    low = raw.casefold()
    severity = LEVELS[event.severity]
    label = source_label(source)
    if match := re.fullmatch(r"bigbro\.([0-9a-f]{24})", source):
        title, _, step = raw.partition("\n")
        if severity in ("good", "warn") and plain_summary(title) and plain_summary(step):
            return Card(severity, "Big Bro", title, step, job=match[1])
    if source == "reopen" and plain_summary(raw):
        return Card(severity, "Reopen my work", raw, "")
    if source.startswith("hyprland"):
        if "invalid monitor / monitor doesn't exist" in low:
            return Card("bad", label, "No screen that way, bro.",
                        "Use Super + Ctrl + Shift + Left or Right to move it one desktop.")
        if any(message in low for message in ("no such monitor", "monitor not found", "invalid monitor",
                                              "monitor doesn't exist", "monitor doesn’t exist")):
            return Card("bad", label, "No screen that way, bro.", "Choose a connected display in Display Settings.")
        if "config piece(s) failed and were skipped" in low:
            return Card("bad", "BrOS Doctor", "Some desktop settings were skipped",
                        "Run bro doctor to find the files that need attention.")
        if "hyprbro plugins are sitting this session out" in low:
            return Card("warn", "BrOS Doctor", "Desktop plugins paused after a crash",
                        "Log out and back in to try them again.")
        if "hyprland got updated to" in low:
            return Card("warn", "BrOS Doctor", "Your desktop plugins need a matching build",
                        "Run bro doctor to check the installed versions.")
        if "start-hyprland" in low:
            return Card(severity, label, "Hyprland started without its watchdog",
                        "Start your next session with start-hyprland.")
        plugin_failed = "plugin" in low and any(
            word in low for word in ("fail", "cannot", "could not", "missing", "error", "not loaded")
        )
        missing_file = MISSING_FILE.search(raw) or "not exist" in low
        location = LOCATION_AT.search(raw) or LOCATION.search(raw)
        if source == "hyprland-config" or location:
            detail = f"{display_path(location[1])}:{location[2]}" if location else missing_detail(raw)
            if plugin_failed:
                title = "A desktop plugin didn’t load"
                step = "Check the plugin entry and reload."
            elif missing_file:
                title = "Hyprland couldn’t find a file"
                step = "Check the file path and reload."
            else:
                title = "Hold up, bro. Hyprland couldn’t read a setting."
                step = "Fix the line and reload."
            return Card("bad", label, title, step + " Stuck? Press Super + Ctrl + Alt + B to bail.", detail)
        if plugin_failed:
            return Card(severity, label, "A desktop plugin didn’t load", "Run bro doctor to see which plugin needs attention.")
        if missing_file:
            return Card(severity, label, "Hyprland couldn’t find a file",
                        "Run bro doctor to check what’s missing.", missing_detail(raw))
        if severity == "good" and (summary := plain_summary(raw)):
            return Card(severity, label, summary, "")
        return Card(severity, label, "Hyprland needs a look" if severity != "good" else "Hyprland update",
                    "Run bro notices log for details.")
    if source == "doctor":
        if "system drive is nearly full" in low or "not enough disk space" in low:
            return Card(severity, label, "Your system drive is nearly full", "Run bro doctor for the details.")
        return Card(severity, label, "A desktop check needs attention", "Run bro doctor for the details.")
    if source == "noctalia":
        if "plugin disabled" in low:
            who = low.split("\n", 1)[0]
            if "hyprbro/topshelf" in who or "top shelf" in who:
                return Card(severity, label, "Noctalia paused Top Shelf",
                            "Run bro doctor to check what happened.")
            return Card(severity, label, "Noctalia paused a desktop component",
                        "Run bro notices log for details.")
        if "graphics" in low:
            return Card(severity, label, "Noctalia couldn’t recover its graphics",
                        "Log out and back in to restart your desktop shell.")
        return Card(severity, label, "Noctalia needs a look", "Run bro notices log for details.")
    if source == "kickflip" and raw == "window-moved":
        return Card(severity, label, "Your window moved one desktop over",
                    "Press Super + Shift + Left to carry it back.")
    if source == "sign-in":
        outcomes = {
            "retried": ("Sign-in worked on the second try", "BrOS restarted the sign-in screen for you."),
            "previous": ("BrOS started a previous system", "Sign-in stalled twice. This recovery is for one boot."),
            "manual": ("Sign-in is working again", "BrOS couldn’t start sign-in on your last try."),
            "interrupted": ("Sign-in is working now", "The last startup ended before BrOS could confirm sign-in."),
        }
        if raw in outcomes:
            return Card(severity, label, *outcomes[raw])
    if source == "bro" and "bouncer" in low and ("lock the screen" in low or "no other locker" in low):
        return Card("bad", label, "The screen couldn’t lock", "Run bro doctor to check Bouncer.")
    if source == "bro" and severity != "good" and MISSING_FILE.search(raw):
        return Card(severity, label, "That move needs a file it couldn’t find",
                    "Check the file path and run the command again.", missing_detail(raw))
    if source == "preview":
        return Card(severity, label, "Your desktop notices are ready",
                    "Dismiss one with the × button, or let it fade out.")
    if severity == "good" and (summary := plain_summary(raw)):
        if source == "shortcuts":
            title, stop, explanation = summary.partition(". ")
            if stop and explanation:
                return Card(severity, label, title, explanation)
        return Card(severity, label, summary, "")
    return Card(severity, label, "That move didn’t finish" if severity != "good" else "BrOS update",
                "Run bro notices log for details.")

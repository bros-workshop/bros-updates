"""The wire format, diagnostic log, and copy used by the desktop notices."""
from dataclasses import dataclass, replace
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
    # The compositor words its own messages and sends the words along (src/notification/Words.cpp in Halfpipe).
    title: str = ""
    step: str = ""
    detail: str = ""
    who: str = ""  # BrOS for a person's settings, Halfpipe for the compositor itself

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
        words = {key: data.get(key) or "" for key in ("title", "step", "detail", "who")}
        if not all(isinstance(text, str) and len(text) <= 400 for text in words.values()):
            raise ValueError("notice packet words")
        # A file's name can hold anything. One odd letter must not cost the message.
        words = {key: "".join(letter if letter.isprintable() else " " for letter in text) for key, text in words.items()}
        return cls(data["source"], data["severity"], data["raw"], **words)

    def fields(self):
        return {key: value for key, value in vars(self).items() if value}

    def packet(self):
        return json.dumps(self.fields(), ensure_ascii=False).encode("utf-8")


class DiagnosticLog:
    def __init__(self, path):
        self.path = path

    def append(self, event):
        line = (json.dumps({"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                            **event.fields()}, ensure_ascii=False) + "\n").encode("utf-8")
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
    opens: str = ""  # "doctor": a click shows the Doctor's answer instead of the log


def clickable(card):
    """The same card where a click works: nobody has to type a command to read more."""
    step, command = card.step, r"^Run bro (doctor|notices log) (?=(?:to|for) )"
    if found := re.match(command, step):
        return replace(card, step=re.sub(command, "Click ", step), opens="doctor" if found[1] == "doctor" else card.opens)
    return card


def source_label(source):
    return {
        # a person's settings are BrOS's, the compositor itself is Halfpipe
        "hyprland": "Halfpipe", "hyprland-config": "BrOS", "bro": "BrOS",
        "doctor": "BrOS Doctor", "noctalia": "Top Shelf", "kickflip": "Kickflip",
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
    if source == "house":
        return Card("good", "BrOS", "You’re using house settings.",
                    "Sign out to go back to yours. Changes last for this sign-in.",
                    "To save a repair, say bro keep these shortcuts.")
    if source == "reopen" and plain_summary(raw):
        return Card(severity, "Your apps", raw, "")
    if source.startswith("hyprland"):
        if event.title:
            return Card(severity, event.who or label, event.title, event.step, event.detail)
        if severity == "good" and (summary := plain_summary(raw)):
            return Card(severity, label, summary, "")
        # logged before the words came along
        return Card(severity, label, "Halfpipe needs a look" if severity != "good" else "Halfpipe update",
                    "Run bro notices log for details.")
    if source == "doctor":
        if "system drive is nearly full" in low or "not enough disk space" in low:
            return Card(severity, label, "Your system drive is nearly full", "Run bro doctor for the details.")
        return Card(severity, label, "A desktop check needs attention", "Run bro doctor for the details.")
    if source == "noctalia":
        if "plugin disabled" in low:
            who = low.split("\n", 1)[0]
            if "hyprbro/topshelf" in who or "top shelf" in who:
                return Card(severity, label, "Top Shelf paused its panels",
                            "Run bro doctor to check what happened.")
            return Card(severity, label, "Top Shelf paused one of its parts",
                        "Run bro notices log for details.")
        if "graphics" in low:
            return Card(severity, label, "Top Shelf couldn’t recover its graphics",
                        "Log out and back in to bring it back.")
        return Card(severity, label, "Top Shelf needs a look", "Run bro notices log for details.")
    if source == "kickflip" and raw == "window-moved":
        return Card(severity, label, "Your window moved one desktop over",
                    "Press Super + Shift + Left to carry it back.")
    if source == "sign-in":
        outcomes = {
            "retried": ("Sign-in worked on the second try", "BrOS restarted the sign-in screen for you."),
            "previous": ("Sign-in stalled. BrOS started an earlier copy.",
                         "For this one boot. Restart to go back to your usual system."),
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

"""The update notes, for reading while BrOS updates.

The signed release brings the notes. They are shown as written: every word, line break and indent. The updater
keeps them in reading.json before the long part starts, so Studio can show them with or without a connection.
In a terminal they come first, one line under them says how far the update is, and everything the installer
prints goes to update.log.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import threading
import time
import unicodedata

LINES, CHARACTERS = 100, 8192  # What every published updater reads. Longer notes would be cut there.
COLUMNS = 79  # Longer lines wrap in an 80-column terminal.
TAB = 4
HEADING = 60
SHORT = 60  # A short line stays on one or two lines in the list beside the notes.
TLDR = re.compile(r"TL;?DR\s*:\s*(\S.*)", re.I)


def state():
    root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return Path(os.environ.get("HYPRBRO_STATE") or root / "hyprbro") / "updates"


def read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def safe_text(value):
    return "\n".join("".join(ch for ch in line.expandtabs(TAB) if not unicodedata.category(ch).startswith("C"))
                     for line in value.splitlines()[:LINES])[:CHARACTERS].strip()


def between(notes, installed, offered, version):
    """The notes of every release this update brings, newest first. `version` orders tags."""
    lower, upper = version(installed or ""), version(offered or "")
    # Without an installed version, only the offered release is relevant.
    return [{"tag": tag, "text": notes[tag]} for tag in sorted(notes, key=version, reverse=True)
            if ((lower and lower < version(tag) <= upper) or (not lower and tag == offered))]


def keep(tag, blocks):
    path = state() / "reading.json"
    if blocks:
        write(path, {"tag": tag, "notes": blocks})
    else:
        path.unlink(missing_ok=True)


def kept():
    """{"tag", "notes"} of the update last offered or installed, or {}."""
    reading = read(state() / "reading.json")
    notes = reading.get("notes")
    if isinstance(reading.get("tag"), str) and isinstance(notes, list) and all(
            isinstance(block, dict) and isinstance(block.get("tag"), str) and isinstance(block.get("text"), str)
            for block in notes):
        return reading
    return {}


def rows(text):
    """[kind, indent, words] for each line. A heading is a short line at the left edge, after a blank
    line, with its text indented under it. "TL;DR: ..." right under a heading is its short line. Everything else is
    text exactly where the author put it."""
    lines = text.split("\n")
    result = []
    for number, line in enumerate(lines):
        words = line.strip()
        indent = len(line) - len(line.lstrip())
        after = lines[number + 1] if number + 1 < len(lines) else ""
        alone = not indent and (not number or not lines[number - 1].strip()) and len(words) <= HEADING
        if not words:
            kind = "gap"
        elif not number and not after.strip():
            kind = "title"
        elif alone and after.startswith(" "):
            kind = "heading"
        elif result and result[-1][0] == "heading" and TLDR.fullmatch(words):
            kind = "short"
        else:
            kind = "text"
        result.append([kind, indent, words])
    return result


def sections(found):
    """The headings among `rows`, each with its row and its short line, for the list beside the notes."""
    result = []
    for number, (kind, _, words) in enumerate(found):
        if kind == "heading":
            result.append({"row": number, "heading": words, "short": ""})
        elif kind == "short":
            result[-1]["short"] = TLDR.fullmatch(words)[1]
    return result


def wrapped(text, width):
    """The notes for a terminal: (line, is a heading). A line too wide for it continues under its own start."""
    for kind, indent, words in rows(text):
        head = " " * min(indent, width // 2)
        under = head + "  " if words.startswith(("- ", "* ", "• ")) else head
        while len(head + words) > width:
            cut = words.rfind(" ", 0, width - len(head) + 1)
            cut = cut if cut > 0 else width - len(head)
            yield head + words[:cut].rstrip(), kind in ("title", "heading")
            words, head = words[cut:].lstrip(), under
        yield (head + words).rstrip(), kind in ("title", "heading")


def lines(blocks, width):
    result = []
    for block in blocks:
        result += [("", False)] * bool(result) + list(wrapped(block["text"], width))
    return result


def show(blocks):
    """All of it, in one go."""
    if blocks and "BROS_STUDIO_DIALOG" not in os.environ:  # Studio reads reading.json.
        print("\n" + "\n\n".join(block["text"] for block in blocks) + "\n", flush=True)


def since(seconds):
    minutes = int(seconds // 60)
    return "" if not minutes else "1 minute" if minutes == 1 else f"{minutes} minutes"


class Screen:
    """The terminal during an update. Away from a terminal every method leaves the output alone."""

    def __init__(self, blocks, log=None):
        self.log = log or state() / "update.log"
        self.live = bool(blocks) and sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
        self.rest = []
        self.label, self.began = "", time.monotonic()
        self.lock, self.done = threading.RLock(), threading.Event()
        self.quiet = False
        self.saved = self.keys = self.thread = None
        self.gap = False
        self.mentions = []
        if not self.live:
            show(blocks)
            return
        self.tty = os.dup(1)
        self.rest = lines(blocks, self.size().columns - 1)
        print(flush=True)
        self.more(first=True)

    def size(self):
        # hush() sends stdout to the log. The saved terminal still follows resizes.
        try:
            size = os.get_terminal_size(self.tty)
            if size.columns and size.lines:
                return size
        except OSError:
            pass
        return shutil.get_terminal_size((80, 24))

    def write(self, text):
        os.write(self.tty, text.encode())

    def more(self, first=False):
        """The next screenful, under the last one. Nothing already on the screen is drawn over."""
        room = max(6, self.size().lines - (5 if first else 3))
        part, self.rest = self.rest[:room], self.rest[room:]
        if len(self.rest) < 3:  # A page for two lines is a page nobody turns.
            part, self.rest = part + self.rest, []
        for line, heading in part:
            self.write((f"\033[1m{line}\033[0m" if heading else line) + "\n")
        self.gap = not part[-1][0]

    def status(self):
        words = [self.label, since(time.monotonic() - self.began)]
        if self.rest:
            words.append("Space for more of the notes")
        self.write("\r\033[K" + "  ·  ".join(filter(None, words))[:self.size().columns - 1])

    def step(self, label):
        """Say what the update is doing. The first step also sends the installer's output to the log."""
        with self.lock:
            self.label = label
            if self.live and not self.quiet and not self.done.is_set():
                if self.saved is None and not self.gap:
                    self.write("\n")
                self.hush()
            if self.quiet:
                self.status()

    def mention(self, line):
        """Something the update did that a person should know. It is said again at the end."""
        if not self.quiet:
            print(line, flush=True)
        elif line.endswith("…"):
            self.step(line)
        else:
            print(line, flush=True)  # the log
            self.mentions.append(line)

    def hush(self):
        import termios
        import tty
        sys.stdout.flush()
        sys.stderr.flush()
        output = os.open(self.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | (0 if self.saved else os.O_TRUNC), 0o600)
        self.saved = self.saved or (os.dup(1), os.dup(2))
        os.dup2(output, 1)
        os.dup2(output, 2)
        os.close(output)
        self.keys = termios.tcgetattr(0)
        tty.setcbreak(0, termios.TCSANOW)  # Ctrl+C still stops the update.
        self.quiet = True
        if self.thread is None:
            self.thread = threading.Thread(target=self.watch, daemon=True)
            self.thread.start()

    def speak(self):
        """Give the terminal back: its keys, its echo, and whatever is printed next."""
        import termios
        if not self.quiet:
            return
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(self.saved[0], 1)
        os.dup2(self.saved[1], 2)
        termios.tcsetattr(0, termios.TCSADRAIN, self.keys)
        self.write("\r\033[K")
        self.quiet = False

    @contextmanager
    def asking(self):
        """A password or a question: the terminal is the person's until it is answered."""
        with self.lock:
            hushed = self.quiet
            self.speak()
        try:
            yield
        finally:
            if hushed:
                self.step(self.label)

    def watch(self):
        while not self.done.is_set():
            ready = self.quiet and select.select([0], [], [], 1)[0]
            with self.lock:
                if not self.quiet or self.done.is_set():
                    pass
                elif ready and select.select([0], [], [], 0)[0]:
                    if os.read(0, 16) in (b" ", b"\n", b"\r", b"\x1b[B", b"\x1b[6~") and self.rest:
                        self.write("\r\033[K")
                        self.more()
                    self.status()
                else:
                    self.status()
            if not self.quiet:
                self.done.wait(0.2)

    def close(self, *, failed=False):
        """The page being read stays. Under it: what a person should know, and where the rest of the notes are."""
        with self.lock:
            if not self.live or self.done.is_set():
                return
            self.done.set()
            used = self.saved is not None
            self.speak()
            if not failed:
                more = ["The rest of the notes: bro whats new"] if self.rest else []
                self.write("".join(line + "\n" for line in self.mentions + more))
        if self.thread:
            self.thread.join(2)
        if failed and used:
            print(f"Everything the update did is in {str(self.log).replace(str(Path.home()), '~', 1)}", flush=True)
        for number in self.saved or ():
            os.close(number)
        os.close(self.tty)


# A draft, as people will read it. While `bro update preview` runs, the Updates page offers the draft as if it were a
# release. Its Install button plays an update that touches nothing.
STAGES = ((0, "Preparing the release…"), (3, "Installing the desktop…"), (14, "Setting up desktop components…"))
LENGTH = 18


def alive(pid):
    try:
        return Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()[19]
    except (OSError, ValueError, TypeError, IndexError):
        return None


def draft():
    data = read(state() / "preview.json")
    return data if data and data.get("birth") == alive(data.get("pid")) else {}


def press():
    """Install, or start over once the played update is done."""
    data = draft()
    if data:
        over = data.get("pressed") is not None and time.monotonic() - data["pressed"] >= LENGTH
        write(state() / "preview.json", data | {"pressed": None if over else time.monotonic()})


def previewed(status):
    data = draft()
    if not data:
        return status
    import finish_update
    seconds = None if data.get("pressed") is None else time.monotonic() - data["pressed"]
    label = next((words for begin, words in reversed(STAGES) if seconds is not None and seconds >= begin), "")
    over = seconds is not None and seconds >= LENGTH
    update = status["update"] | {"channel": "stable", "source": status["update"]["source"] or "https://example.org"}
    return status | {
        "available": True, "error": None, "notice": None, "tag": data["tag"], "display_name": None, "packages": [],
        "checked_at": int(time.time()), "update": update | {"result": "Preview", "summary": "Preview"},
        "reading": {"tag": data["tag"], "notes": data["notes"]},
        "finish": finish_update.words("soft", before=not over),
        "preview": {"label": "" if over else label, "seconds": seconds}}


def problems(text):
    """What would not reach people as written, in plain words."""
    written = text.splitlines()
    found = []
    if len(written) > LINES:
        found.append(f"It has {len(written)} lines. An update shows the first {LINES}.")
    if len(text.strip()) > CHARACTERS:
        found.append(f"It has {len(text.strip()):,} characters. An update shows the first {CHARACTERS:,}.")
    if "\t" in text:
        found.append(f"Tabs become {TAB} spaces. PCs on 12.5 or older drop them, so use spaces.")
    for number, (kind, _, words) in enumerate(rows("\n".join(written)), 1):
        short = TLDR.fullmatch(words)
        if short and kind != "short":
            found.append(f"Line {number}: a TL;DR line belongs right under a heading. Here it stays in the text.")
        elif short and len(short[1]) > SHORT:
            found.append(f"Line {number}: the TL;DR line has {len(short[1])} characters. Up to {SHORT} reads best in the list.")
    wide = [number for number, line in enumerate(written, 1) if len(line.expandtabs(TAB)) > COLUMNS]
    if wide:
        named = ", ".join(map(str, wide[:5])) + (f" and {len(wide) - 5} more" if len(wide) > 5 else "")
        found.append(f"Wider than {COLUMNS} characters, so an 80-column terminal wraps {'line' if len(wide) == 1 else 'lines'} {named}.")
    return found


def preview(name, installed, version, bro):
    path = Path(name).expanduser()
    try:
        written = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{path.name} is not a plain text file.") from None
    text = safe_text(written)
    if not text:
        raise ValueError(f"{path.name} is empty.")
    year, month, patch = version(installed) or (2027, 1, 0)
    tag = f"v{year}.{month}.{patch + 1}"
    print(f"{len(written.splitlines())} of {LINES} lines, {len(written.strip()):,} of {CHARACTERS:,} characters.")
    for line in problems(written):
        print(line)
    listed = sections(rows(text))
    if len(listed) > 1:
        alone = [part["heading"] for part in listed if not part["short"]]
        print(f"The TL;DR lists {len(listed)} sections." + (f" Without a short line: {', '.join(alone)}." if alone else ""))
    blocks = [{"tag": tag, "text": text}]
    place = state() / "preview.json"
    write(place, {"pid": os.getpid(), "birth": alive(os.getpid()), "tag": tag, "notes": blocks, "pressed": None})
    try:
        if os.environ.get("HYPRBRO_NO_LIVE") != "1" and os.environ.get("WAYLAND_DISPLAY"):
            subprocess.run([bro, "toggles", "updates"], stdin=subprocess.DEVNULL, check=False)
            print("Toggles shows it on the Updates page. Press Install there to play an update. Nothing is installed.")
        print("In a terminal, bro update looks like this:", flush=True)
        screen = Screen(blocks, state() / "preview.log")
        try:
            for (begin, label), end in zip(STAGES, [stage[0] for stage in STAGES[1:]] + [LENGTH], strict=True):
                screen.step(label)
                if screen.live:
                    time.sleep(end - begin)
        finally:
            screen.close()
        import finish_update
        print(finish_update.spoken("soft"))
        if screen.live:
            input("\nThat was the preview. Press Enter to end it.")
    finally:
        place.unlink(missing_ok=True)
        (state() / "preview.log").unlink(missing_ok=True)

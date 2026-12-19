"""Look up a process within one reading. No lookup here can control a process."""
import re

from lingo import grammar
from actions import Cards
import app_names
import words as w

# Product words can identify a running group in a question. They never
# establish the identity of an executable, launcher, or system service.
QUESTION_NAMES = {"gamemode": "gamemoded", "game mode": "gamemoded", "displaylink": "displaylinkmanager",
                  "llama.cpp": "llama-server", "whisper": "whisper-cli", "music player daemon": "mpd",
                  "gnupg": "gpg-agent", "cachyos": "chwd", "cachyos tools": "chwd"}


def helpers(task):
    """A detail may describe a member only when it belongs to the same group."""
    if not task.get("group", "").startswith("catalog:"):
        return
    book = app_names.catalog()
    for raw, pid in task.get("members", ()):
        alias = task.get("helpers", {}).get(pid, raw)
        member = book.member(alias)
        if member and member.group == task["group"] and member.name != task["name"]:
            yield alias, pid, member


def match(tasks, subject):
    if pid := re.fullmatch(r"(?:pid |process )?(\d{1,10})", subject):
        return [p for p in tasks if any(n == int(pid[1]) for _, n in p.get("members", ()))]
    alias = QUESTION_NAMES.get(subject)
    owner = app_names.catalog().match(alias) if alias else None
    return [p for p in tasks if (owner and p.get("group") == owner.group)
            or subject == " ".join(grammar.normalize(p["name"]))
            or any(subject == raw.casefold() for raw, _ in p.get("members", ()))
            or any(subject in (alias.casefold(), " ".join(grammar.normalize(member.name)))
                   for alias, _, member in helpers(p))]


class Processes(Cards):
    shortcuts = {}

    def __init__(self, session, size):
        super().__init__(None)
        self.session = session
        self.size = size

    def active(self):
        return None

    def intent(self, text):
        if re.fullmatch(r"(?:which app|what app|which process|what|who) (?:is )?(?:using|uses|taking up|eating) "
                        r"(?:the )?most (?:memory|ram)|(?:order|sort|rank|list|show) (?:apps|processes) by (?:memory|ram)", text):
            return "process.rank", dict(order="memory")
        if re.fullmatch(r"(?:which app|what app|which process|what|who) (?:is )?(?:using|uses) (?:the )?most cpu|"
                        r"(?:order|sort|rank|list|show) (?:apps|processes) by cpu", text):
            return "process.rank", dict(order="cpu")
        if question := re.fullmatch(r"(?:(?:what|who) (?:is|are)|explain|tell me about|show me|inspect) (.+?)"
                                     r"(?: for| doing)?|what (?:does|do) (.+?) do|why (?:is|are) (.+?) running", text):
            subject = next(value for value in question.groups() if value)
            explicit = subject.startswith(("process ", "the process ", "pid ")) or subject.endswith(" process")
            subject = subject.removeprefix("the process ").removeprefix("process ").removesuffix(" process")
            frames = self.session.readings.frames
            if explicit or (frames and match(frames[-1].get("tasks", ()), subject)):
                return "process.inspect", dict(subject=subject)

    def plan(self, name, *, subject="", order=""):
        if not self.session.readings.frames:
            return dict(title=w.HISTORY, body=w.MISSING)
        frame = self.session.readings.frames[-1]
        tasks = frame.get("tasks", ())
        if name == "process.rank":
            if order not in ("cpu", "memory"):
                raise ValueError(order)
            key = "rss" if order == "memory" else "cpu"
            rows = [p for p in tasks if p[key] is not None]
            if not rows:
                return dict(title=w.WAIT if key == "cpu" else w.NO_MEMORY)
            app = max(rows, key=lambda p: p[key])
            if not app[key]:
                return dict(title=w.QUIET if key == "cpu" else w.NO_MEMORY, processOrder=order)
            view = self.session.inspect(frame, app["pid"])
            if key == "rss":
                title = w.PROCESS_MOST_MEMORY
                report = w.MOST_MEMORY.format(app=app["name"], size=self.size(app["rss"]))
            else:
                title = w.PROCESS_MOST_CPU
                report = w.TOP.format(**app)
            return dict(view, processOrder=order, spoken=report, eyebrow=title.format(**frame))
        if subject in ("this", "that", "it", "this process", "that process"):
            if self.session.selected and self.session.selected[1] is not None:
                return self.session.inspect(*self.session.selected)
            return dict(title=w.PROCESS_PICK)
        subject = " ".join(grammar.normalize(subject))
        matches = match(tasks, subject)
        if not matches:
            return dict(title=w.PROCESS_MISSING, body=w.PROCESS_PICK)
        if len(matches) == 1:
            task = matches[0]
            view = self.session.inspect(frame, task["pid"])
            for alias, pid, member in helpers(task):
                if subject in (alias.casefold(), str(pid), f"pid {pid}", " ".join(grammar.normalize(member.name))):
                    return dict(view, title=member.name, purpose=member.what, spoken=member.what, _why=member.what,
                                eyebrow=w.PROCESS_PART.format(name=task["name"], stamp=frame["stamp"]))
            return view
        return dict(title=w.PROCESS_WHICH, choices=[
            self.button(w.PROCESS_CHOICE.format(**p), (frame, p["pid"]), "apps") for p in matches])

    def preview(self, selection):
        return self.session.inspect(*selection)

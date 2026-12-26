"""Show what the Doctor says in a window: what needs attention first, then what is fine."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from log_dialog import Gtk, reader, styles
from notice_cli import ROOT
from gi.repository import Gio, GLib

HEADLINES = {"ok": "You’re good, bro. Everything checks out.",
             "degraded": "Mostly good. A few things to look at.",
             "broken": "Something’s broken."}
NAMES = {"os": "BrOS", "config": "Settings file", "loader": "Settings", "guard": "Crash guard", "pin": "Plugin versions",
         "pacman-hook": "Plugin updates", "rig": "This computer", "executable": "The bro command", "session-path": "Finding bro",
         "graphical-session.target": "Background services", "secure-boot": "Secure Boot"}


def called(name):
    """A check's name for a person: a part of BrOS by its title, anything else in plain words."""
    part = name.removeprefix("hyprbro-").removesuffix(".service")
    try:
        return json.loads((ROOT / part / "component.json").read_text())["title"]
    except (OSError, KeyError, ValueError):
        return NAMES.get(name) or part[:1].upper() + part[1:].replace("-", " ")


def sentence(text, name=""):
    """The Doctor's words after a check's name, which they don't say again."""
    if name and text.casefold().startswith(f"{name}: ".casefold()):
        text = text[len(name) + 2:]
    first = text.split(" ", 1)[0]
    return text[:1].upper() + text[1:] if first.isalpha() and first != "bro" else text


def answer(report):
    """The Doctor's results as (text, style)."""
    yield HEADLINES[report["status"]], "day"
    checks = report["checks"]
    for state in ("broken", "degraded"):
        for check in checks:
            if check["status"] == state:
                yield called(check["name"]), "title"
                yield sentence(check["text"]) + "\n", "step"
    if fine := [check for check in checks if check["status"] == "ok"]:
        if len(fine) < len(checks):
            yield "What’s fine", "day"
        for check in fine:
            name = called(check["name"])
            yield f"{name}  ·  {sentence(check['text'], name)}", "where"


def show(app):
    if window := app.get_active_window():
        window.present()
        return
    window, details = reader(app, "BrOS Doctor")
    buffer = details.get_buffer()
    buffer.set_text("Checking every part of BrOS…")
    window.present()

    def silent():
        buffer.set_text("The Doctor didn’t answer. Run bro doctor in a terminal.")

    def done(process, result):
        try:
            _, output, _ = process.communicate_utf8_finish(result)
            lines = list(answer(json.loads(output)))
        except (KeyError, TypeError, ValueError, GLib.Error):
            silent()
            return
        buffer.set_text("")
        tags = styles(buffer)
        for text, style in lines:
            buffer.insert_with_tags(buffer.get_end_iter(), text + "\n", tags[style])

    # It finishes with 1 or 2 when something needs attention. That is an answer too.
    try:
        process = Gio.Subprocess.new([str(ROOT / "bin/bro"), "doctor", "--json"],
                                     Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        process.communicate_utf8_async(None, None, done)
    except GLib.Error:
        silent()


if __name__ == "__main__":
    app = Gtk.Application(application_id="org.hyprbro.Doctor")
    app.connect("activate", show)
    sys.exit(app.run([]))

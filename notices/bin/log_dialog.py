"""Open the local notice log in a read-only window."""

from datetime import datetime
import json
import os
from pathlib import Path
import sys

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Pango

sys.path.insert(0, str(Path(__file__).resolve().parent))
from notice_cli import ROOT, model, read_log

TAGS = {"good": "Info", "warn": "Heads-up", "bad": "Problem"}


def entries(text):
    """Each notice as (day, title, next step, when and where, original message), the newest first."""
    for line in reversed(text.splitlines()):
        try:
            data = json.loads(line)
            event = model.Event(*(data[key] for key in ("source", "severity", "raw")),
                                *(data.get(key, "") for key in ("title", "step", "detail", "who")))
            card, at = model.friendly(event), datetime.fromisoformat(data["time"])
            where = f"{at:%H:%M}  ·  {card.source}  ·  {TAGS[card.severity]}"
            raw = event.raw.strip()
            # some messages are the title itself or a code word between two BrOS parts
            yield f"{at:%A, %B} {at.day}", card.title, card.step, where, "" if raw == card.title or " " not in raw else raw
        except (KeyError, TypeError, ValueError):
            yield "", line, "", "", ""


def styles(buffer):
    look = {"day": {"scale": 1.3, "weight": Pango.Weight.SEMIBOLD, "pixels_above_lines": 6, "pixels_below_lines": 14},
            "title": {"scale": 1.1, "weight": Pango.Weight.SEMIBOLD, "pixels_below_lines": 3},
            "step": {"pixels_below_lines": 3},
            "where": {"scale": .9, "pixels_below_lines": 3},
            "raw": {"family": "monospace", "scale": .92}}
    return {name: buffer.create_tag(name, **style) for name, style in look.items()}


def fill(buffer, text):
    tags = styles(buffer)
    today = None
    for day, title, step, where, raw in entries(text):
        if day and day != today:
            buffer.insert_with_tags(buffer.get_end_iter(), day + "\n", tags["day"])
            today = day
        for words, tag in ((title, "title"), (step, "step"), (where, "where"), (raw, "raw")):
            if words:
                buffer.insert_with_tags(buffer.get_end_iter(), words + "\n", tags[tag])
        buffer.insert(buffer.get_end_iter(), "\n")


def reader(app, title):
    """A window with text to read, and its text view."""
    window = Gtk.ApplicationWindow(application=app, title=title)
    window.set_default_size(760, 480)
    header = Gtk.HeaderBar()
    window.set_titlebar(header)
    # Halfpipe's settings card opens this log or the Doctor, including when
    # the rest of the desktop cannot start. Both use the same reader.
    keeping = bool(os.getenv("BROS_HOUSE"))
    action = Gtk.Button(label="Use these shortcuts from now on" if keeping else "Start once with house settings")
    action.set_tooltip_text("Save the previous map and use this one next time." if keeping else
                            "Try a fresh desktop the next time you sign in. Your files stay in place.")

    def activate(button):
        from gi.repository import Gio, GLib
        args = [str(ROOT / "bin/bro"), "house"] + (["shortcuts"] if keeping else [])
        button.set_sensitive(False)

        def complete(process, result):
            try:
                process.wait_check_finish(result)
            except GLib.Error:
                failed()
                return
            button.set_label("Shortcuts saved" if keeping else "Ready for your next sign-in")

        def failed():
            button.set_sensitive(True)
            button.set_label("Couldn’t save. Try again.")

        try:
            process = Gio.Subprocess.new(args, Gio.SubprocessFlags.NONE)
            process.wait_check_async(None, complete)
        except GLib.Error:
            failed()

    action.connect("clicked", activate)
    header.pack_start(action)
    details = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    details.set_top_margin(24)
    details.set_bottom_margin(24)
    details.set_left_margin(24)
    details.set_right_margin(24)
    scroll = Gtk.ScrolledWindow()
    scroll.set_child(details)
    window.set_child(scroll)
    return window, details


def show_log(app):
    if window := app.get_active_window():
        window.present()
        return

    window, details = reader(app, "BrOS Notice Log")
    try:
        text = read_log()
        fill(details.get_buffer(), text) if text else details.get_buffer().set_text("No notices recorded yet.")
    except OSError as error:
        details.get_buffer().set_text(f"Couldn’t read the notice log.\n{error}")
    window.present()


if __name__ == "__main__":
    app = Gtk.Application(application_id="org.hyprbro.NoticesLog")
    app.connect("activate", show_log)
    sys.exit(app.run([]))

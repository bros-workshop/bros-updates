"""Open the local notice log in a read-only window."""

from pathlib import Path
import sys

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

sys.path.insert(0, str(Path(__file__).resolve().parent))
from notice_cli import read_log


def show_log(app):
    if window := app.get_active_window():
        window.present()
        return

    window = Gtk.ApplicationWindow(application=app, title="BrOS Notice Log")
    window.set_default_size(760, 480)
    window.set_titlebar(Gtk.HeaderBar())
    details = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    details.set_top_margin(16)
    details.set_bottom_margin(16)
    details.set_left_margin(16)
    details.set_right_margin(16)
    try:
        text = read_log()
    except OSError as error:
        text = f"Couldn’t read the notice log.\n{error}"
    details.get_buffer().set_text(text or "No notices recorded yet.")
    scroll = Gtk.ScrolledWindow()
    scroll.set_child(details)
    window.set_child(scroll)
    window.present()


if __name__ == "__main__":
    app = Gtk.Application(application_id="org.hyprbro.NoticesLog")
    app.connect("activate", show_log)
    sys.exit(app.run([]))

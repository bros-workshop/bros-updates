#!/usr/bin/python
import fcntl
import json
import os
import re
import subprocess
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

lock = (Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr-window-picker.lock").open("a")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit

def query(command):
    return json.loads(subprocess.check_output(["hyprctl", "-j", command]))

active = query("activewindow").get("address")
windows = [w for w in query("clients") if w["mapped"] and re.fullmatch(r"0x[0-9a-fA-F]+", w["address"])]
windows.sort(key=lambda w: w["focusHistoryID"] if w["focusHistoryID"] >= 0 else float("inf"))
if not windows:
    raise SystemExit

GLib.set_prgname("hypr-window-picker")
dialog = Gtk.Window(title="Switch window")
dialog.set_default_size(550, min(450, 54 * len(windows) + 60))
dialog.set_border_width(12)
outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
dialog.add(outer)
scroll = Gtk.ScrolledWindow()
scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
outer.pack_start(scroll, True, True, 0)
listing = Gtk.ListBox()
listing.set_selection_mode(Gtk.SelectionMode.SINGLE)
scroll.add(listing)
for w in windows:
    row = Gtk.Box(spacing=12)
    row.set_border_width(7)
    info = Gio.DesktopAppInfo.new(w["class"] + ".desktop") if "/" not in w["class"] else None
    icon = info.get_icon() if info else None
    row.pack_start(Gtk.Image.new_from_gicon(icon or Gio.ThemedIcon.new("application-x-executable"), Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
    title = Gtk.Label(label=w["title"] or w["class"], xalign=0)
    title.set_ellipsize(Pango.EllipsizeMode.END)
    row.pack_start(title, True, True, 0)
    row.pack_end(Gtk.Label(label="Workspace " + w["workspace"]["name"]), False, False, 0)
    listing.add(row)
outer.pack_end(Gtk.Label(label="Tab or arrows to browse   ·   Enter to switch   ·   Esc to cancel"), False, False, 0)

chosen = None
def accept(box, row):
    global chosen
    chosen = windows[row.get_index()]["address"]
    Gtk.main_quit()

def keypress(widget, event):
    key = Gdk.keyval_name(event.keyval)
    row = listing.get_selected_row()
    if key == "Escape":
        Gtk.main_quit()
    elif key in ("Return", "KP_Enter"):
        accept(listing, row)
    elif key in ("Tab", "ISO_Left_Tab", "Up", "Down", "Left", "Right"):
        backward = key in ("ISO_Left_Tab", "Up", "Left") or bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        index = (row.get_index() + (-1 if backward else 1)) % len(windows)
        target = listing.get_row_at_index(index)
        target.grab_focus()
        listing.select_row(target)
    else:
        return False
    return True

dialog.connect("key-press-event", keypress)
dialog.connect("destroy", lambda *_: Gtk.main_quit())
listing.connect("row-activated", accept)
dialog.show_all()
initial = listing.get_row_at_index(int(len(windows) > 1 and windows[0]["address"] == active))
initial.grab_focus()
listing.select_row(initial)
Gtk.main()
dialog.hide()
if chosen:
    subprocess.run(["hyprctl", "eval", f'hl.dispatch(hl.dsp.focus({{window="address:{chosen}"}}))'], check=True)

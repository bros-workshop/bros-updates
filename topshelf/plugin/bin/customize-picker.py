#!/usr/bin/env python3
"""Native GTK folder chooser and external file-drop target for Customize."""
import json
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, Gtk


def finish(app, files):
    paths = list(dict.fromkeys(path for file in files if (path := file.get_path())))
    if not paths:
        return False
    print(json.dumps(paths), flush=True)
    app.quit()
    return True


def chooser(app, window, folder=False, image=False):
    # Use a GTK-owned dialog so it opens in the same Wayland session as the panel.
    dialog = Gtk.FileChooserDialog(
        title="Choose a folder" if folder else "Choose an image" if image else "Choose files",
        application=app, transient_for=window, modal=True,
        action=Gtk.FileChooserAction.SELECT_FOLDER if folder else Gtk.FileChooserAction.OPEN,
    )
    dialog.set_select_multiple(not (folder or image))
    if image:
        images = Gtk.FileFilter()
        images.set_name("Images")
        images.add_mime_type("image/*")
        dialog.add_filter(images)
    dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dialog.add_button("Choose", Gtk.ResponseType.ACCEPT)
    dialog.set_default_response(Gtk.ResponseType.ACCEPT)

    def selected(dialog, response):
        if response == Gtk.ResponseType.ACCEPT:
            finish(app, list(dialog.get_files()))
        dialog.destroy()

    dialog.connect("response", selected)
    dialog.present()


def color_chooser(app, mode, initial):
    alpha = mode == "color-alpha"
    dialog = Gtk.ColorChooserDialog(title="Choose a color", application=app, modal=True, use_alpha=alpha)

    if initial:
        color = Gdk.RGBA()
        if color.parse(initial):
            dialog.set_rgba(color)

    def selected(dialog, response):
        if response == Gtk.ResponseType.OK:
            c = dialog.get_rgba()
            channels = [c.red, c.green, c.blue] + ([c.alpha] if alpha else [])
            print(json.dumps(["#" + "".join(f"{round(ch * 255):02x}" for ch in channels)]), flush=True)
        dialog.destroy()
        app.quit()

    dialog.connect("response", selected)
    dialog.present()


def activate(app, mode, initial):
    if mode in ("color", "color-alpha"):
        color_chooser(app, mode, initial)
        return
    if mode in ("folder", "image"):
        chooser(app, None, folder=mode == "folder", image=mode == "image")
        return

    window = Gtk.ApplicationWindow(application=app, title="Add files", default_width=420, default_height=160)
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER)
    content.set_margin_top(20)
    content.set_margin_bottom(20)
    content.append(Gtk.Label(label="Drop files or folders here"))
    button = Gtk.Button(label="Choose files…", halign=Gtk.Align.CENTER)
    button.connect("clicked", lambda *_: chooser(app, window, folder=False))
    content.append(button)
    window.set_child(content)

    target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
    target.connect("drop", lambda _target, files, _x, _y: finish(app, files.get_files()))
    window.add_controller(target)
    window.present()


if __name__ == "__main__":
    app = Gtk.Application(application_id="org.hyprbro.CustomizePicker", flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("activate", activate, sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    sys.exit(app.run([sys.argv[0]]))

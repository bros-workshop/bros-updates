"""Pad. The command line and the buttons dispatch to the same running window."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pad"), str(ROOT / "longboard/lib"), str(ROOT / "core/lib")]
from longboard import env, optin
from product_names import NAMES
from pages import Book, TextFile, export_page
from paper import Gtk, Ruling, Sheet, Turn, icon, binding, stock, edges, rgb
from gi.repository import Gdk, Gio, GLib, Pango

TITLE = NAMES["scratchpad"]
ACTIONS = ["page", "fresh", "next", "previous", "tear", "restore", "torn", "pads", "save", "open"]
ERRORS = (OSError, sqlite3.Error)


def palette():
    default = json.loads((ROOT / "longboard/decks/golden-era/deck.json").read_text())["palette"]
    try:
        colors = json.loads(env.deck_file().read_text())["palette"]
        for color in [colors["surface"], *colors["rainbow"]]:
            if len(rgb(color)) != 3:
                return default
        return colors if colors["rainbow"] else default
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return default


def bring_forward(window):
    """An open window that only asks for attention stays where it is, so go to it by its address."""
    shown = window.get_mapped()
    window.present()
    if not shown or os.environ.get("HYPRBRO_NO_LIVE") == "1" or not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return
    try:
        clients = json.loads(subprocess.run(["hyprctl", "-j", "clients"], capture_output=True, timeout=2).stdout)
        for client in clients:
            if client["pid"] == os.getpid() and client["title"] == window.get_title():
                subprocess.run(["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{client["address"]}" }})'],
                               capture_output=True, timeout=2)
                return
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass


def art(draw, *args):
    area = Gtk.DrawingArea()
    area.set_draw_func(lambda widget, c, w, h: draw(c, w, h, *args))
    return area


def row(*children, space=4):
    box = Gtk.Box(spacing=space)
    for child in children:
        box.append(child)
    return box


def button(label, picture, callback, hint):
    b = Gtk.Button(tooltip_text=hint, valign=Gtk.Align.CENTER)
    b.update_property([Gtk.AccessibleProperty.LABEL], [hint])
    box = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
    if picture and picture != "down":
        box.append(icon(picture))
    if label:
        b.caption = Gtk.Label(label=label)
        box.append(b.caption)
    if picture == "down":
        box.append(icon(picture))
    b.set_child(box)
    b.connect("clicked", lambda _: callback())
    return b


class Pad(Gtk.ApplicationWindow):
    def __init__(self, app, book):
        super().__init__(application=app, title=TITLE, decorated=False, default_width=554, default_height=684)
        self.book = book
        self.dirty = self.loading = False
        self.group = 0
        self.dialog = None
        self.add_css_class("pad")
        deck = palette()
        if getattr(app, "pad_style", None):
            Gtk.StyleContext.remove_provider_for_display(self.get_display(), app.pad_style)
        style = app.pad_style = Gtk.CssProvider()
        # Bind even pale Decks in dark cloth so the lettering stays legible.
        ground = ", ".join(str(round(255*min(.32, v*.85+.055))) for v in rgb(deck["surface"]))
        style.load_from_string((ROOT / "pad/pad.css").read_text().replace("SURFACE", ground))
        Gtk.StyleContext.add_provider_for_display(self.get_display(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.connect("close-request", self.closing)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key)
        self.add_controller(keys)

        def control(action, label, picture, hint):
            return button(label, picture, lambda: self.act(action), hint)

        close = button("", "close", self.close, "Close")
        move = Gtk.WindowHandle(hexpand=True)
        bar = Gtk.Overlay()
        bar.add_css_class("binding")
        bar.set_child(art(binding, deck))
        if book is None:
            heading = Gtk.Label(label=TITLE, margin_start=12)
            heading.add_css_class("title")
            tools = row(heading, move, close)
        else:
            self.pads = control("pads", TITLE, "down", "Show my pads")
            self.pads.add_css_class("title")
            self.torn = control("torn", "Torn", "stack", "Show torn pages")
            tools = row(self.pads, move, self.torn, close)
        tools.add_css_class("tools")
        bar.add_overlay(tools)
        bar.set_measure_overlay(tools, True)

        self.count = Gtk.Label()
        self.count.add_css_class("count")
        if book is None:
            self.count.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            self.count.set_xalign(0)
            self.count.set_hexpand(True)
            index = row(self.count)
        else:
            self.previous = control("previous", "", "previous", "Previous page")
            self.next = control("next", "", "next", "Next page")
            tear = control("tear", "Tear off", "tear", "Move this page to Torn")
            tear.add_css_class("tear")
            index = row(self.previous, self.count, self.next, Gtk.Box(hexpand=True), tear)
        index.add_css_class("index")
        self.editor = Ruling()
        self.buffer = self.editor.get_buffer()
        self.buffer.set_enable_undo(True)
        self.buffer.connect("changed", self.changed)
        self.buffer.connect("begin-user-action", self.begin)
        self.buffer.connect("end-user-action", self.end)
        scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(self.editor)
        self.sheet = Sheet()
        self.sheet.set_child(art(stock))
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.append(index)
        body.append(scroll)
        self.sheet.add_overlay(body)
        self.sheet.set_measure_overlay(body, True)

        if book is None:
            self.status = Gtk.Label(label="Saved", margin_start=8)
            footer = row(button("Save", "save", self.save, "Save changes to this file (Ctrl+S)"),
                         button("Save a copy", None, self.save_as, "Save a new UTF-8 text file"),
                         Gtk.Box(hexpand=True), self.status)
        else:
            footer = row(control("page", "New page", "plus", "Add a page"),
                         control("open", "Open", None, "Open a text file"),
                         control("fresh", "New pad", None, "Start another pad"),
                         Gtk.Box(hexpand=True), control("save", "Save text", "save", "Save this page as a text file"))
        footer.add_css_class("footer")
        footer.get_first_child().add_css_class("new")
        self.banner = Gtk.Label(wrap=True, visible=False)
        self.banner.add_css_class("error")
        self.stage = Gtk.Overlay(vexpand=True)
        self.stage.set_child(self.sheet)
        self.turn = Turn()
        self.stage.add_overlay(self.turn)
        self.stack = None
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for child in (bar, self.banner, self.stage, footer, art(edges)):
            root.append(child)
        root.get_last_child().set_content_height(12)
        self.set_child(root)
        if book is not None:
            self.load(book.view())

    def key(self, controller, key, code, state):
        if key == Gdk.KEY_Escape:
            if self.stack:
                self.dismiss()
            else:
                self.close()
            return True
        return False

    def load(self, view):
        pad, self.number, total, torn, text = view
        self.count.set_text(f"{self.number} of {total}")
        self.previous.set_sensitive(self.number > 1)
        self.next.set_sensitive(self.number < total)
        self.pads.caption.set_text(f"{TITLE} {pad}")
        self.torn.caption.set_text(f"Torn  {torn}")
        self.loading = True
        try:
            self.buffer.set_text(text)
            self.buffer.place_cursor(self.buffer.get_end_iter())
            self.editor.scroll_mark_onscreen(self.buffer.get_insert())
        finally:
            self.loading = False
        self.editor.grab_focus()

    def begin(self, buffer):
        self.group += 1

    def end(self, buffer):
        self.group -= 1
        if not self.group:
            self.flush()

    def changed(self, buffer):
        if not self.loading:
            self.dirty = True
            if not self.group:
                self.flush()

    def message(self, text=""):
        self.banner.set_text(text)
        self.banner.set_visible(bool(text))

    def text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    def flush(self):
        if self.dirty:
            try:
                self.book.save(self.text())
            except ERRORS:
                self.message("This edit is still in memory. Free some space and try again, or save a text copy.")
                return False
            self.dirty = False
            self.message()
        return True

    def closing(self, *_):
        return not self.flush()

    def dismiss(self):
        if self.stack:
            self.stage.remove_overlay(self.stack)
            self.stack = None
            self.editor.set_sensitive(True)
        self.editor.grab_focus()

    def show_stack(self, torn):
        self.stack = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.stack.add_css_class("stack")
        title = Gtk.Label(label="Torn pages" if torn else "My pads", hexpand=True, xalign=0)
        title.add_css_class("heading")
        self.stack.append(row(title, button("", "close", self.dismiss, "Back to writing")))
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        items = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for key, text in self.book.choices(torn):
            b = Gtk.Button()
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            label = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, hexpand=True)
            for line in (lines[:2] or ["Blank page"]):
                label.append(Gtk.Label(label=line, xalign=0, ellipsize=Pango.EllipsizeMode.END))
            action = Gtk.Label(label="Restore" if torn else f"{TITLE} {key}")
            action.add_css_class("link")
            b.set_child(row(label, action, space=14))
            b.connect("clicked", lambda _, k=key: self.act("restore" if torn else "pads", k))
            items.append(b)
        if not items.get_first_child():
            items.append(Gtk.Label(label="Pages you tear off will stay here.", margin_top=28))
        scroller.set_child(items)
        self.stack.append(scroller)
        self.editor.set_sensitive(False)
        self.stage.add_overlay(self.stack)
        self.stack.child_focus(Gtk.DirectionType.TAB_FORWARD)

    def save_as(self):
        chooser = Gtk.FileChooserDialog(title="Save page as text", transient_for=self, modal=True,
                                        action=Gtk.FileChooserAction.SAVE)
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        chooser.set_current_folder(Gio.File.new_for_path(str(Path.home())))
        chooser.set_current_name(f"{TITLE} {self.book.current()[0]} - Page {self.number}.txt"
                                 if self.book else f"{self.file.path.stem} copy.txt")
        chooser.set_default_response(Gtk.ResponseType.ACCEPT)
        self.dialog = chooser
        def response(dialog, result):
            if result == Gtk.ResponseType.ACCEPT:
                file = dialog.get_file()
                try:
                    if not file or not file.is_native() or not file.get_path():
                        raise OSError
                    if not self.book and Path(file.get_path()) == self.file.path:
                        self.save()  # "Replace" on the open file itself is Save.
                    else:
                        # The dialog has already asked before it hands over a name in use.
                        export_page(file.get_path(), self.text(), replace=True)
                        if not self.book:
                            self.message("Copy saved. This sheet still shows the original file.")
                except FileExistsError:
                    self.message("That name can’t be replaced. Choose a new name.")
                except OSError:
                    self.message("Couldn’t save the text copy. Try another local folder or file name.")
            dialog.destroy()
            self.dialog = None
            self.editor.grab_focus()
        chooser.connect("response", response)
        chooser.present()

    def act(self, action, target=None):
        if self.dialog:
            self.dialog.present()
            return
        self.dismiss()
        if action == "open":
            chooser = Gtk.FileChooserDialog(title="Open text file", transient_for=self, modal=True,
                                            action=Gtk.FileChooserAction.OPEN)
            chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.ACCEPT)
            self.dialog = chooser

            def response(dialog, result):
                selected = dialog.get_file()
                dialog.destroy()
                self.dialog = None
                if result == Gtk.ResponseType.ACCEPT and selected:
                    self.get_application().open_file(selected.get_path())

            chooser.connect("response", response)
            chooser.present()
            return
        if action == "save":
            if not self.dirty:
                self.message()
            self.save_as()
            return
        if not self.flush():
            return
        self.message()
        try:
            if action in ("pads", "torn") and target is None:
                self.show_stack(action == "torn")
                return
            if not action:
                return
            animate = (self.sheet.image and self.sheet.get_mapped() and not optin.less_motion()
                       and self.get_settings().get_property("gtk-enable-animations"))
            if animate:
                frame = self.sheet.image
            view = self.book.move(action, target)
            if view is None:
                return
            self.load(view)
            if animate:
                self.turn.start(self.sheet, frame, action)
            elif self.turn.tick:
                self.turn.remove_tick_callback(self.turn.tick)
                self.turn.frame = self.turn.sheet = self.turn.tick = None
                self.turn.queue_draw()
        except ERRORS:
            self.message("Couldn’t open that page. Check free space and try again.")


class FileSheet(Pad):
    def __init__(self, app, file):
        super().__init__(app, None)
        self.file = file
        self.set_title(f"{file.path.name} — {TITLE}")
        self.count.set_text(file.path.name)
        self.count.set_tooltip_text(str(file.path))
        self.loading = True
        self.buffer.set_text(file.text)
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.loading = False
        self.editor.grab_focus()

    def key(self, controller, key, code, state):
        if key == Gdk.KEY_s and state & Gdk.ModifierType.CONTROL_MASK:
            self.save()
            return True
        return super().key(controller, key, code, state)

    def flush(self):
        # File sheets require explicit Save. A notebook page autosaves here.
        if self.dirty:
            self.status.set_text("Unsaved changes")
        return True

    def save(self):
        try:
            if self.dirty:
                self.file.save(self.text())
        except ValueError as error:
            self.message(str(error))
            return False
        except OSError:
            self.message("Can’t save this file. Check its location and permissions or save a copy.")
            return False
        self.dirty = False
        self.status.set_text("Saved")
        self.message()
        return True

    def closing(self, *_):
        if not self.dirty:
            return False
        if self.dialog:
            self.dialog.present()
            return True
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, text=f"Save changes to {self.file.path.name}?")
        dialog.add_buttons("Discard", Gtk.ResponseType.REJECT, "Cancel", Gtk.ResponseType.CANCEL,
                           "Save", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        self.dialog = dialog

        def response(dialog, result):
            dialog.destroy()
            self.dialog = None
            if result == Gtk.ResponseType.REJECT or (result == Gtk.ResponseType.ACCEPT and self.save()):
                self.destroy()

        dialog.connect("response", response)
        dialog.present()
        return True


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.bros.Pad", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None

    def open_file(self, path):
        try:
            if not path:
                raise ValueError("Choose a local text file.")
            for window in self.get_windows():
                if isinstance(window, FileSheet) and window.file.path == Path(path):
                    bring_forward(window)
                    return 0
            FileSheet(self, TextFile(path)).present()
            return 0
        except (ValueError, OSError) as exc:
            error = Gtk.MessageDialog(application=self, buttons=Gtk.ButtonsType.CLOSE,
                                      text="Couldn’t open this file",
                                      secondary_text=str(exc) if isinstance(exc, ValueError) else
                                      "Choose a readable text file on this computer.")
            error.connect("response", lambda dialog, _: dialog.destroy())
            error.present()
            return 1

    def do_command_line(self, command):
        args = command.get_arguments()[1:]
        named = command.create_file_for_arg(args[0]).get_path() if len(args) == 1 and args[0] not in ACTIONS else None
        if named and (os.path.isabs(args[0]) or os.path.isfile(named)):
            return self.open_file(named)
        if len(args) == 2 and args[0] == "open":
            return self.open_file(command.create_file_for_arg(args[1]).get_path())
        if args and (len(args) != 1 or args[0] not in ACTIONS):
            return 2
        if self.window not in self.get_windows():
            try:
                book = self.window.book if self.window else Book(
                    env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro/pad")
                self.window = Pad(self, book)
            except ERRORS as exc:
                error = Gtk.MessageDialog(application=self, buttons=Gtk.ButtonsType.CLOSE,
                                          text=f"Couldn’t open {TITLE}",
                                          secondary_text=f"{exc}\nCheck for another open window or a full disk.")
                error.connect("response", lambda dialog, _: dialog.destroy())
                error.present()
                return 1
        bring_forward(self.window)
        self.window.act(args[0] if args else None)
        return 0


if __name__ == "__main__":
    os.umask(0o077)
    GLib.set_application_name(TITLE)
    sys.exit(App().run(sys.argv))

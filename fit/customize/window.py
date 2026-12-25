"""The app window on Studio's Fonts and icons page (studio/ui/Guest.qml hosts it).

A real GTK window: the fonts, icon theme, GTK theme and Fit's own color rules are the ones an app would load, changed in
this one process. It reads {"show": KEY, "value": VALUE} lines, never saves, and ends with its input.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import appearance as look
from appearance import apply, fitdeck

FOLDERS = (("Documents", "folder-documents"), ("Music", "folder-music"), ("Pictures", "folder-pictures"),
           ("Videos", "folder-videos"), ("Projects", "folder"))
APPS = (("Terminal", "utilities-terminal"), ("Files", "system-file-manager"), ("Browser", "web-browser"),
        ("Settings", "preferences-system"), ("Calculator", "accessories-calculator"))
SAMPLE = f"""{look.PANGRAM}
{look.DIGITS}  0O  1lI|  {{}}[]()  -> != >=
if phone.version == "1.0": slide(to="unlock")"""
# What each setting changes comes first, so that a short window still shows it.
FIRST = {"fit.font_mono": "text", "fit.font_mono_size": "text", "fit.gtk": "controls", "fit.color_scheme": "controls",
         "fit.colors": "controls", "fit.gtk_glass": "controls"}
# Settings about the icons themselves get them at a file window's larger size.
ICONS = ("fit.icons", "fit.icon_style", "fit.folder_glass")


def own_scheme(deck):
    """The scheme the riding Deck asks for, whatever has been chosen over it."""
    for base in (look.xdg("CONFIG", ".config") / "hyprbro/decks", look.ROOT / "longboard/decks"):
        try:
            return json.loads((base / deck["name"] / "deck.json").read_text())["fit"]["color_scheme"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return "dark"


def dressed(key, value):
    """The saved Deck with one setting changed."""
    deck = copy.deepcopy(fitdeck.load())
    if value is not None and key.startswith("fit."):
        deck["fit"][key[4:]] = own_scheme(deck) if (key, value) == ("fit.color_scheme", "deck") else value
    return deck


def main():
    old_config = look.xdg("CONFIG", ".config")
    noctalia = [old_config / "gtk-3.0" / name for name in ("noctalia.css", "noctalia-extensions.css")]
    fams = apply.families()
    with tempfile.TemporaryDirectory(prefix="fit-window-") as home:
        # The person's gtk.css and desktop settings would win over what is on show.
        config = Path(home) / "config"
        config.mkdir()
        if (old_config / "fontconfig").is_dir():
            (config / "fontconfig").symlink_to(old_config / "fontconfig")
        saved_config = os.environ.get("XDG_CONFIG_HOME")
        os.environ.update(XDG_CONFIG_HOME=str(config), GSETTINGS_BACKEND="memory", GTK_USE_PORTAL="0",
                          NO_AT_BRIDGE="1", GDK_BACKEND="wayland", GTK_OVERLAY_SCROLLING="1")
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, GLib, Gtk
        if not Gtk.init_check()[0]:
            raise ValueError("The app window needs a Wayland session")
        if saved_config is None:
            os.environ.pop("XDG_CONFIG_HOME")
        else:
            os.environ["XDG_CONFIG_HOME"] = saved_config
        Window(Gtk, Gdk, GLib, Path(home), fams, noctalia).run()
    return 0


class Window:
    def __init__(self, Gtk, Gdk, GLib, home, fams, noctalia):
        self.Gtk, self.GLib, self.home, self.fams, self.noctalia = Gtk, GLib, home, fams, noctalia
        self.settings, self.painted, self.wanted = Gtk.Settings.get_default(), {}, None
        self.css, self.words = Gtk.CssProvider(), Gtk.CssProvider()
        for provider in (self.css, self.words):
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                     Gtk.STYLE_PROVIDER_PRIORITY_USER)
        Gtk.IconTheme.get_default().prepend_search_path(str(home / "icons"))
        self.panes = {"icons": self.icons(), "text": self.text(), "controls": self.controls()}
        self.build()
        self.wear("", None)

    def box(self, vertical, spacing=0, **props):
        Gtk = self.Gtk
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                       spacing=spacing, **props)

    def icons(self):
        Gtk = self.Gtk
        flow = Gtk.FlowBox(homogeneous=True, min_children_per_line=2, max_children_per_line=5, row_spacing=8,
                           selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        self.images = []
        for name, icon in (*FOLDERS, *APPS):
            cell = self.box(True, 5)
            image = Gtk.Image(icon_name=icon, pixel_size=56)
            self.images.append(image)
            cell.add(image)
            cell.add(Gtk.Label(label=name))
            flow.add(cell)
        return flow

    def text(self):
        Gtk = self.Gtk
        view = Gtk.TextView(monospace=True, editable=False, cursor_visible=False, can_focus=False, left_margin=12,
                            right_margin=12, top_margin=9, bottom_margin=9, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.get_buffer().set_text(SAMPLE)
        frame = Gtk.Frame()
        frame.add(view)
        return frame

    def controls(self):
        Gtk = self.Gtk
        rows = self.box(True, 12)
        top, under = self.box(False, 9), self.box(False, 14)
        for label, style in (("Save", "suggested-action"), ("Cancel", None), ("Delete", "destructive-action")):
            button = Gtk.Button(label=label)
            if style:
                button.get_style_context().add_class(style)
            top.add(button)
        top.pack_start(Gtk.Entry(text="Your words", width_chars=8), True, True, 0)
        under.add(Gtk.Switch(active=True, valign=Gtk.Align.CENTER))
        under.add(Gtk.CheckButton(label="Shuffle", active=True))
        radio = Gtk.RadioButton(label="Repeat")
        under.add(radio)
        under.add(Gtk.RadioButton(group=radio, label="Once"))
        last = self.box(False, 14, homogeneous=True)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        scale.set_value(62)
        scale.set_draw_value(False)
        last.pack_start(scale, True, True, 0)
        last.pack_start(Gtk.ProgressBar(fraction=0.62, valign=Gtk.Align.CENTER), True, True, 0)
        for row in (top, under, last):
            rows.add(row)
        # Big words may run past the edge here without widening the rest of the window.
        across = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER)
        across.add(rows)
        return across

    def build(self):
        Gtk = self.Gtk
        window = self.window = Gtk.Window(title="Sample")
        window.set_default_size(640, 420)
        # Closing belongs to the page.
        self.settings.set_property("gtk-decoration-layout", ":")
        bar = Gtk.HeaderBar(title="Home", show_close_button=False)
        for icon in ("go-previous-symbolic", "go-next-symbolic"):
            bar.pack_start(Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        for icon in ("open-menu-symbolic", "system-search-symbolic"):
            bar.pack_end(Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        window.set_titlebar(bar)
        side = Gtk.ListBox()
        side.get_style_context().add_class("navigation-sidebar")
        for name, icon in (("Home", "user-home-symbolic"), ("Documents", "folder-documents-symbolic"),
                           ("Music", "folder-music-symbolic"), ("Pictures", "folder-pictures-symbolic"),
                           ("Videos", "folder-videos-symbolic"), ("Downloads", "folder-download-symbolic"),
                           ("Trash", "user-trash-symbolic")):
            row = self.box(False, 9, margin=7)
            row.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            row.add(Gtk.Label(label=name, xalign=0))
            side.add(row)
        side.select_row(side.get_row_at_index(0))
        shelf = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_width=True)
        shelf.get_style_context().add_class("sidebar")
        shelf.add(side)
        self.body = self.box(True, 16, margin=16)
        for pane in self.panes.values():
            self.body.pack_start(pane, False, False, 0)
        scroll = self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        scroll.add(self.body)
        whole = self.box(False)
        whole.add(shelf)
        whole.add(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        whole.pack_start(scroll, True, True, 0)
        window.add(whole)
        window.connect("destroy", Gtk.main_quit)

    def wear(self, key, value):
        deck = dressed(key, value)
        fit, dark = deck["fit"], apply.color_scheme(deck) == "dark"
        ui, ui_size = apply.resolve_font(fit["font_ui"], apply.UI_FALLBACKS, self.fams)
        mono, mono_size = apply.resolve_font(fit["font_mono"], apply.MONO_FALLBACKS, self.fams)
        ui_size, mono_size = fit.get("font_ui_size", ui_size), fit.get("font_mono_size", mono_size)
        gtk = fit["gtk"] if fit["gtk"] != "HyprBro" else "adw-gtk3-dark" if dark else "adw-gtk3"
        for name, wanted in (("gtk-application-prefer-dark-theme", dark), ("gtk-theme-name", gtk),
                             ("gtk-font-name", f"{ui} {apply.fmt_size(ui_size)}")):
            if self.settings.get_property(name) != wanted:
                self.settings.set_property(name, wanted)
        colors = apply.gtk_css(deck, False)
        if fit["colors"] == "noctalia":
            colors = "".join(f'@import url("{path}");\n' for path in self.noctalia if path.is_file()) + colors
        self.css.load_from_data(colors.encode())
        self.words.load_from_data(f'textview {{ font: {apply.fmt_size(mono_size)}pt "{mono}"; }}'.encode())
        size = 88 if key in ICONS else 56
        for image in self.images:
            image.set_pixel_size(size)
        first = FIRST.get(key, "icons")
        if self.body.get_children()[0] is not self.panes[first]:
            self.body.reorder_child(self.panes[first], 0)
            self.scroll.get_vadjustment().set_value(0)
        self.dress_icons(deck, key in ICONS[1:])

    def dress_icons(self, deck, candidate):
        """The installed theme, or BrOS's own icons painted in the style on show."""
        name = deck["fit"]["icons"] or "HyprBro"
        if name == "HyprBro" and (candidate or name not in look.themes("icons")):
            painted = (deck["fit"]["icon_style"], deck["fit"]["folder_glass"], json.dumps(deck["palette"], sort_keys=True))
            if painted not in self.painted:
                self.wanted = painted
                threading.Thread(target=self.paint, args=(deck, painted), daemon=True).start()
                return
            name = self.painted[painted]
        self.wanted = None
        if self.settings.get_property("gtk-icon-theme-name") != name:
            self.settings.set_property("gtk-icon-theme-name", name)

    def paint(self, deck, painted):
        name = f"BrOS-{len(self.painted)}-{abs(hash(painted))}"
        base = self.home / "icons" / name
        places = base / "112/places"
        places.mkdir(parents=True, exist_ok=True)
        for _, icon in (*FOLDERS, *APPS):
            look.bros_icon(deck, icon, 112).save(places / f"{icon}.png")
        (base / "index.theme").write_text(
            f"[Icon Theme]\nName={name}\nDirectories=112/places\nInherits=Adwaita,breeze,hicolor\n"
            "[112/places]\nSize=112\nType=Scalable\nMinSize=16\nMaxSize=256\nContext=Places\n")

        def show():
            self.painted[painted] = name
            if self.wanted == painted:
                self.wanted = None
                self.Gtk.IconTheme.get_default().rescan_if_needed()
                self.settings.set_property("gtk-icon-theme-name", name)
        self.GLib.idle_add(show)

    def hear(self, source, condition):
        data = os.read(0, 65536) if condition & self.GLib.IO_IN else b""
        if not data:
            self.Gtk.main_quit()
            return False
        *lines, self.rest = (self.rest + data).split(b"\n")
        for line in reversed(lines):
            try:
                said = json.loads(line)
                self.wear(said["show"], said["value"])
                break
            except (ValueError, KeyError, TypeError) as error:
                print(f"fit window: {error}", file=sys.stderr)
        return True

    def run(self):
        self.rest = b""
        self.GLib.io_add_watch(0, self.GLib.IO_IN | self.GLib.IO_HUP, self.hear)
        self.window.show_all()
        self.Gtk.main()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f"Fit: {error}")

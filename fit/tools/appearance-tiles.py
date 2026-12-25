#!/usr/bin/env python3
"""Draw the still pictures on Studio's Fonts and icons tiles: appearance-tiles.py OUT

Close-ups of the page's own app window (fit/customize/window.py) and of BrOS's own icons. Needs a Wayland session.
"""
import copy
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "fit/customize"))
os.environ.update(GSETTINGS_BACKEND="memory", GDK_BACKEND="wayland", NO_AT_BRIDGE="1")

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk
from PIL import Image, ImageFilter

import appearance as look
import window

SIZE = (384, 216)
WALL = ROOT / "qoopa/assets/house-stock.jpg"


class Tile(window.Window):
    def build(self):
        self.window, self.body, self.scroll = Gtk.OffscreenWindow(), self.box(True), Gtk.ScrolledWindow()
        self.window.get_style_context().add_class("background")
        for pane in self.panes.values():
            self.body.add(pane)
        rows = self.box(True, 11, margin=13, valign=Gtk.Align.CENTER)
        top, under = self.box(False, 9, homogeneous=True), self.box(False, 14)
        for label, style in (("Save", "suggested-action"), ("Cancel", None)):
            button = Gtk.Button(label=label)
            if style:
                button.get_style_context().add_class(style)
            top.pack_start(button, True, True, 0)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        scale.set_value(62)
        scale.set_draw_value(False)
        under.add(Gtk.Switch(active=True, valign=Gtk.Align.CENTER))
        under.add(Gtk.CheckButton(active=True))
        under.pack_start(scale, True, True, 0)
        rows.add(top)
        rows.add(under)
        self.window.add(rows)
        self.window.set_size_request(SIZE[0] // 2, SIZE[1] // 2)

    def shot(self, key, value):
        self.wear(key, value)
        self.window.show_all()
        end = GLib.get_monotonic_time() + 700_000
        while GLib.get_monotonic_time() < end:
            Gtk.main_iteration_do(False)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, *SIZE)
        surface.set_device_scale(2, 2)
        self.window.draw(cairo.Context(surface))
        surface.flush()
        front = Image.frombuffer("RGBA", SIZE, bytes(surface.get_data()), "raw", "BGRa", surface.get_stride(), 1)
        behind = Image.open(WALL).convert("RGB").resize((768, 432)).crop((128, 120, 512, 336))
        behind = behind.filter(ImageFilter.GaussianBlur(3)).convert("RGBA")
        behind.alpha_composite(front)
        return behind.convert("RGB")


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    pictures = {}
    config = look.xdg("CONFIG", ".config") / "gtk-3.0"
    with tempfile.TemporaryDirectory() as home:
        tile = Tile(Gtk, Gdk, GLib, Path(home), window.apply.families(),
                    [config / name for name in ("noctalia.css", "noctalia-extensions.css")])
        for name, key, value in (("dark", "fit.color_scheme", "dark"), ("light", "fit.color_scheme", "light"),
                                 ("adwaita", "fit.gtk", "Adwaita"), ("noctalia", "fit.colors", "noctalia"),
                                 ("glass", "fit.gtk_glass", True)):
            pictures[f"gtk-{name}"] = tile.shot(key, value)
    both = pictures["gtk-light"].copy()
    half = SIZE[0] // 2
    both.paste(pictures["gtk-dark"].crop((half, 0, *SIZE)), (half, 0))
    pictures["gtk-deck"] = both
    deck = copy.deepcopy(look.fitdeck.load())
    for style in ("glass", "candy"):
        deck["fit"]["icon_style"] = style
        pictures[f"icons-{style}"] = Image.open(look.icon_image("HyprBro", deck))
    for glass in ("aero", "smoked"):
        deck["fit"]["folder_glass"] = glass
        canvas = Image.new("RGBA", SIZE, "#151a23")
        for x, icon in ((14, "folder-documents"), (200, "folder-pictures")):
            canvas.alpha_composite(look.bros_icon(deck, icon, 170).convert("RGBA"), (x, 23))
        pictures[f"folders-{glass}"] = canvas.convert("RGB")
    for name, picture in pictures.items():
        picture.save(out / f"{name}.jpg", quality=90)


main(Path(sys.argv[1]))

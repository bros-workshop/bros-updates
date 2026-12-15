#!/usr/bin/env python3
"""A small 'widget factory' for Fit screenshots: icons from the active icon theme, UI + mono fonts,
suggested/destructive buttons, switches, entry, slider.  fit_demo.py 3|4  (GTK3 or GTK4 + libadwaita)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import sys

VER = sys.argv[1] if len(sys.argv) > 1 else "4"
import gi  # noqa: E402

gi.require_version("Gtk", "3.0" if VER == "3" else "4.0")
if VER == "4":
    gi.require_version("Adw", "1")
from gi.repository import Gtk  # noqa: E402

ICONS = ["utilities-terminal", "system-file-manager", "web-browser", "preferences-system", "firefox", "steam",
         "discord", "kitty", "org.mozilla.Thunderbird", "folder", "folder-documents", "folder-download",
         "user-home", "user-trash-full", "text-x-generic", "application-pdf", "image-x-generic", "package-x-generic"]


def build(add, win_title):
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    for m in ("set_margin_top", "set_margin_bottom", "set_margin_start", "set_margin_end"):
        getattr(outer, m)(18)
    title = Gtk.Label(label="The Fit — GTK %s" % VER)
    title.set_xalign(0)
    if VER == "4":
        title.add_css_class("title-1")
    else:
        title.get_style_context().add_class("title")
        title.set_markup("<span size='x-large' weight='bold'>The Fit — GTK 3</span>")
    add(outer, title)
    grid = Gtk.Grid(column_spacing=14, row_spacing=10)
    for i, name in enumerate(ICONS):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        if VER == "4":
            img = Gtk.Image.new_from_icon_name(name)
            img.set_pixel_size(48)
        else:
            img = Gtk.Image.new_from_icon_name(name, Gtk.IconSize.DIALOG)
            img.set_pixel_size(48)
        lab = Gtk.Label(label=name.split(".")[-1][:12])
        lab.set_opacity(0.75)
        add(box, img)
        add(box, lab)
        grid.attach(box, i % 9, i // 9, 1, 1)
    add(outer, grid)
    row = Gtk.Box(spacing=10)
    b1 = Gtk.Button(label="Send it")
    b2 = Gtk.Button(label="Bail")
    b3 = Gtk.Button(label="Chill")
    b4 = Gtk.Button()
    if VER == "4":
        b1.add_css_class("suggested-action")
        b2.add_css_class("destructive-action")
        b4.set_icon_name("open-menu-symbolic")
    else:
        b1.get_style_context().add_class("suggested-action")
        b2.get_style_context().add_class("destructive-action")
        b4.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
    for b in (b1, b3, b2, b4):
        add(row, b)
    sw = Gtk.Switch()
    sw.set_active(True)
    add(row, sw)
    chk = Gtk.CheckButton(label="wobbly windows")
    chk.set_active(True)
    add(row, chk)
    add(outer, row)
    ent = Gtk.Entry()
    ent.set_text("Golden era, modern glass")
    add(outer, ent)
    sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
    sc.set_value(70)
    add(outer, sc)
    mono = Gtk.Label()
    mono.set_xalign(0)
    mono.set_markup("<tt>demo@hyprbro ~ $ bro fit cursors --goofy   # 0O1lI {} =&gt; ✓</tt>")
    add(outer, mono)
    para = Gtk.Label(label="The quick brown fox jumps over the lazy dog — 0123456789 · Ünïcödé · ✨🛹")
    para.set_xalign(0)
    add(outer, para)
    return outer


if VER == "4":
    from gi.repository import Adw  # noqa: E402

    def add(box, w):
        box.append(w) if hasattr(box, "append") else box.attach(w)

    app = Adw.Application(application_id="dev.hyprbro.FitDemo4")

    def on_act(a):
        win = Adw.ApplicationWindow(application=a, title="Fit demo GTK4")
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        tv.add_top_bar(hb)
        tv.set_content(build(add, "Fit"))
        win.set_content(tv)
        win.set_default_size(980, 560)
        win.present()
    app.connect("activate", on_act)
    app.run([])
else:
    def add(box, w):
        box.pack_start(w, False, False, 0) if isinstance(box, Gtk.Box) else box.add(w)

    win = Gtk.Window(title="Fit demo GTK3")
    hb = Gtk.HeaderBar(title="Fit demo GTK3", show_close_button=True)
    win.set_titlebar(hb)
    win.add(build(add, "Fit"))
    win.set_default_size(980, 560)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()

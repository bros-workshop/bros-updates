"""The one-time heads-up window for an opt-in deck, when a ride starts without a terminal (Customize,
Welcome, a keybind). GTK4, fixed size (Hyprland floats it), neon edge on smoked glass, calm on purpose: the
deck's name is the only decorative type, everything people need to read is plain text.
Only a click (or Tab to the ride button, then Enter) says yes; Esc, closing the window or Enter on the
focused "Not now" say no. Returns True only on an explicit yes."""
from __future__ import annotations

import json
import os

from . import zalgo


def _palette(deck: dict) -> dict:
    pal = dict(deck.get("palette") or {})
    for k, v in (("bg", "#0b0d12"), ("surface", "#161a22"), ("fg", "#e8ecf4"), ("muted", "#8b93a7"),
                 ("accent", "#38d9de"), ("warn", "#ffdf44")):
        pal.setdefault(k, v)
    return pal


def ask(deck: dict, lines: list[str]) -> bool:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    import warnings
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    from gi.repository import Gdk, Gio, Gtk

    pal = _palette(deck)
    title = deck.get("title") or deck.get("name") or "this deck"
    css = f"""
    window.bro-headsup {{ background: alpha({pal['bg']}, 0.94); color: {pal['fg']};
        border: 1px solid alpha({pal['accent']}, 0.75); border-radius: 6px; }}
    .bro-h-name {{ font-size: 30px; font-weight: 800; color: {pal['accent']}; }}
    .bro-h-head {{ font-size: 17px; font-weight: 700; }}
    .bro-h-line {{ color: {pal['fg']}; font-size: 13px; }}
    .bro-h-key {{ font-family: monospace; color: {pal['warn']}; font-size: 13px; }}
    button.bro-ride {{ background: {pal['accent']}; color: {pal['bg']}; font-weight: 800; border-radius: 4px; padding: 6px 22px; }}
    button.bro-cancel {{ background: alpha({pal['fg']}, 0.08); color: {pal['fg']}; border-radius: 4px; padding: 6px 16px; }}
    """
    app = Gtk.Application(application_id="bro.longboard.headsup", flags=Gio.ApplicationFlags.NON_UNIQUE)
    result = {"yes": False}

    def activate(app_):
        prov = Gtk.CssProvider()
        prov.load_from_string(css) if hasattr(prov, "load_from_string") else prov.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win = Gtk.ApplicationWindow(application=app_, title=f"HyprBro — {title} heads-up")
        win.add_css_class("bro-headsup")
        win.set_default_size(560, 300)
        win.set_resizable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=22, margin_bottom=18,
                      margin_start=26, margin_end=26)
        name = Gtk.Label(label=zalgo.zalgo(title, "medium", seed=deck.get("name", ""), style="strike"), xalign=0)
        name.add_css_class("bro-h-name")
        box.append(name)
        head = Gtk.Label(label=lines[0], xalign=0, wrap=True)
        head.add_css_class("bro-h-head")
        box.append(head)
        for ln in lines[1:]:
            lab = Gtk.Label(label=ln, xalign=0, wrap=True, max_width_chars=60)
            lab.add_css_class("bro-h-key" if ("SUPER" in ln or "bro deck" in ln) else "bro-h-line")
            box.append(lab)
        foot = Gtk.Box(spacing=10, margin_top=12, halign=Gtk.Align.END)
        no = Gtk.Button(label="Not now")
        no.add_css_class("bro-cancel")
        yes = Gtk.Button(label=f"Ride {title}")
        yes.add_css_class("bro-ride")
        foot.append(no)
        foot.append(yes)
        box.append(foot)
        win.set_child(box)

        def answer(v: bool):
            result["yes"] = v
            win.close()
        yes.connect("clicked", lambda *_: answer(True))
        no.connect("clicked", lambda *_: answer(False))
        keys = Gtk.EventControllerKey()

        def on_key(_c, keyval, _code, _state):
            if keyval == Gdk.KEY_Escape:
                answer(False)
                return True
            return False
        keys.connect("key-pressed", on_key)
        win.add_controller(keys)
        win.present()
        no.grab_focus()                       # the safe button has focus: a stray Space never says yes

    app.connect("activate", activate)
    app.run([])
    return bool(result["yes"])


if __name__ == "__main__":            # manual check in a nested session: python3 -m longboard.optin_gui DECK.json
    import sys
    d = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else {"name": "zalgo", "title": "Zalgo", "opt_in": "glitch"}
    from . import optin
    print(ask(d, optin.headsup_lines(d, os.environ.get("CAME_FROM"))))

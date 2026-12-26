#!/usr/bin/python3 -IB
"""tools/testguard run python3 -IB hypr/test/t_search_reminders.py [EMPTY-FOLDER-FOR-PICTURES]

The real search bar on a private GTK display, with a reminder typed into it. Nothing may go to the web.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

if not shutil.which("gtk4-broadwayd"):
    print("skipped: gtk4-broadwayd is missing")
    raise SystemExit
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "hypr/scripts"), str(ROOT / "reminders/lib")]
os.environ.update({"BROS_TIMER_" + tool: "/usr/bin/true" for tool in ("SYSTEMD_RUN", "SYSTEMCTL", "NOCTALIA", "NOTIFY_SEND", "BUSCTL")})
os.environ.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=":7", GSK_RENDERER="cairo", HYPRBRO_ROOT=str(ROOT))
display = subprocess.Popen(["gtk4-broadwayd", ":7"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)

import search  # noqa: E402
from search import Adw, Gdk, GLib, Gsk, Gtk  # noqa: E402
import book  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def refuse(*_a, **_k):
    raise AssertionError("the search bar went to the web")


search.http_get = search.web_results = search.claude_overview = refuse
search.hypr = lambda *_: None
search.my_window = lambda: (None, None)


def turn(seconds=.25, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not (until and until()):
        GLib.MainContext.default().iteration(False) or time.sleep(.005)


def draw(bar, name):
    if not OUT:
        return
    bar.fit()
    turn()
    w, h = search.WIDTH, bar.height
    from gi.repository import Graphene
    content = bar.get_content()
    content.allocate(w, h, -1, None)
    shot = Gtk.Snapshot()
    for child in content:
        content.snapshot_child(child, shot)
    renderer = Gsk.CairoRenderer()
    renderer.realize_for_display(Gdk.Display.get_default())
    renderer.render_texture(shot.to_node(), Graphene.Rect().init(0, 0, w, h)).save_to_png(str(OUT / f"{name}.png"))
    renderer.unrealize()


def texts(widget):
    out, child = [], widget.get_first_child()
    while child:
        out += [child.get_label()] if isinstance(child, Gtk.Label) else texts(child)
        child = child.get_next_sibling()
    return out


def key(bar, value, state=0):
    return bar.on_key(None, value, 0, Gdk.ModifierType(state))


def checks(bar):
    def ask(words, enter=True):
        bar.entry.set_text(words)
        if enter:
            bar.on_enter()
            turn(3, lambda: bar.foot_box.get_visible())
        return texts(bar.answer)

    draw(bar, "0-empty")
    ask("remind me the day after tomorrow at 9:30 am to call Oz", enter=False)
    assert "at 9:30 AM" in bar.go.get_label(), bar.go.get_label()
    assert not book.read()
    draw(bar, "1-typing")
    said = ask("remind me the day after tomorrow at 9:30 am to call Oz")
    assert said[0].endswith("at 9:30 AM") and said[1] == "Call Oz", said
    assert bar.go.get_label() == "✓ Set", bar.go.get_label()
    assert [i.what for i in book.read()] == ["call Oz"]
    draw(bar, "2-set")
    bar.on_enter()
    turn()
    assert len(book.read()) == 1, "Enter on the card set it twice"
    assert key(bar, Gdk.KEY_z, Gdk.ModifierType.CONTROL_MASK)
    turn(3, lambda: not book.read())
    assert not book.read()

    said = ask("remind me every day at 6 to walk the dog")
    assert "Every day at 6 PM" in said and not book.read(), said
    draw(bar, "3-which")
    key(bar, Gdk.KEY_Down)
    bar.on_enter()
    turn(3, book.read)
    assert [(i.every, i.at[-5:]) for i in book.read()] == [("day", "18:00")]
    ask("remind me the day after tomorrow at 9:30 am to call Oz")
    ask("set a timer for 25 minutes for the pizza")
    turn(3, lambda: len(book.read()) == 3)
    said = ask("show my reminders")
    assert {"Walk the dog", "Call Oz", "Pizza"} <= {s.replace("The pizza", "Pizza") for s in said}, said
    draw(bar, "4-list")
    assert key(bar, Gdk.KEY_Delete)
    turn(3, lambda: len(book.read()) == 2)
    assert len(book.read()) == 2

    for words in ("best alarm clock 2026", "timer 555 circuit", "smoke alarm beeping", "wake me up when september ends", "how to make bread", "ddg remind me at 6"):
        bar.chip_engine = None
        bar.update_engine()
        bar.entry.set_text("")
        bar.entry.set_text(words)
        assert bar.reminders.plan is None, words


def start(app):
    try:
        provider = Gtk.CssProvider()
        provider.load_from_string(search.CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        bar = search.SearchBar(app)
        bar.present()
        turn()
        checks(bar)
        app.passed = True
    finally:
        app.quit()


app = Adw.Application()
app.passed = False
app.connect("activate", start)
app.register(None)
try:
    app.activate()
finally:
    display.terminate()
    display.wait()
if not app.passed:
    raise SystemExit(1)
print("search bar reminders: ok")

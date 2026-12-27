#!/usr/bin/python3 -IB
"""tools/testguard run python3 -IB hypr/test/t_search_history.py [EMPTY-FOLDER-FOR-PICTURES]

The real search bar on a private GTK display, with a local release query. Nothing may go to the web.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch


def refuse(*_a, **_k):
    raise AssertionError("the search bar went to the web")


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
    background = Gdk.RGBA()
    background.parse("#202126")
    shot.append_color(background, Graphene.Rect().init(0, 0, w, h))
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
    errors = []
    original = sys.excepthook

    def report(*args):
        errors.append(args)
        original(*args)

    sys.excepthook = report
    bar.open_url = bar.run_overview = bar.reminders.enter = refuse
    assert not search.CONFIG_PATH.exists()
    bar.entry.set_text("bros")
    assert bar.engine is bar.default
    bar.entry.set_text("?bros")
    assert bar.help_engines == [search.HISTORY]
    bar.on_enter()
    turn()
    assert bar.engine is search.HISTORY
    assert bar.go.get_label() == "Offline"
    assert not bar.entry.get_enable_undo()
    assert bar.entry.get_input_hints() & Gtk.InputHints.PRIVATE
    ctrl = Gdk.ModifierType.CONTROL_MASK
    assert key(bar, Gdk.KEY_Return, ctrl)
    assert bar.view == "list" and len(bar.list_rows) > 1
    draw(bar, "releases")
    assert key(bar, Gdk.KEY_Down) and bar.sel == 1
    assert key(bar, Gdk.KEY_Return) and bar.view == "release"
    assert key(bar, Gdk.KEY_Page_Down)
    assert key(bar, Gdk.KEY_Return) and bar.sel == 1
    assert key(bar, Gdk.KEY_BackSpace)
    assert bar.engine is bar.default and bar.entry.get_enable_undo()
    assert bar.view is None and bar.shown_for is None
    for char in "bros: Halfpipe":
        bar.entry.insert_text(char, -1)
    assert bar.engine is search.HISTORY and bar.entry.get_text().strip() == "Halfpipe", bar.entry.get_text()
    bar.entry.set_text("")
    key(bar, Gdk.KEY_BackSpace)
    bar.entry.set_text("wiki ")
    assert bar.engine.answer == "wiki"
    bar.entry.set_text(" BrOS: Halfpipe")
    assert bar.engine is search.HISTORY and bar.entry.get_text() == "Halfpipe"
    bar.on_enter()
    turn()
    import whats_new
    expected = [item["tag"][1:] for item in whats_new.history(ROOT)
                if whats_new.search_notes(item["rows"], "halfpipe")]
    got = [item["title"].removeprefix("BrOS ") for item in bar.list_ans["items"]]
    assert got == expected and len(got) == len(set(got)) > 1, got
    draw(bar, "halfpipe")
    bar.on_enter()
    turn()
    draw(bar, "notes")
    for text in ("wiki private", "?yt", "remind me at 6 to call Oz", "bros::", "bros：timer 10 minutes", "zzzz-no-match"):
        bar.entry.set_text(text)
        assert bar.engine is search.HISTORY and not bar.reminders.plan
        assert key(bar, Gdk.KEY_KP_Enter, ctrl)
        assert bar.view == "list"
    assert not bar.list_rows
    bar.on_enter()
    with patch.object(search, "release_matches", side_effect=OSError):
        bar.entry.set_text("private")
        bar.on_enter()
        assert "Couldn’t read" in texts(bar.answer)[0]
        assert key(bar, Gdk.KEY_Return, ctrl)
    bar.entry.set_text("")
    key(bar, Gdk.KEY_BackSpace)
    for query in ("bros::", "bros ：remind me at 6", "bros:".upper() + "wiki private", "bros:Halfpipe"):
        bar.entry.set_text(query)
        assert bar.engine is search.HISTORY
        assert key(bar, Gdk.KEY_Return, ctrl)
        assert bar.view == "list"
        bar.entry.set_text("")
        key(bar, Gdk.KEY_BackSpace)
    with patch.object(whats_new, "history", return_value=[
            dict(tag="v2026.12.6", preview="test", rows=[("text", 0, "<b>bro update</b>")])]):
        bar.entry.set_text("bros:")
        bar.on_enter()
        bar.on_enter()
        assert "<b>bro update</b>" in texts(bar.answer)
    assert not search.CONFIG_PATH.exists()
    bar.entry.set_text("")
    key(bar, Gdk.KEY_BackSpace)
    bar.default.prefixes.append("bros:")
    bar.entry.set_text("?bros:")
    assert search.HISTORY not in bar.help_engines
    bar.entry.set_text("bros: custom")
    assert bar.chip_engine is bar.default and bar.entry.get_text() == "custom"
    sys.excepthook = original
    assert not errors, errors


def start(app):
    try:
        provider = Gtk.CssProvider()
        provider.load_from_string(search.CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        bar = search.SearchBar(app)
        bar.present()
        turn()
        with patch.object(search.threading, "Thread", side_effect=refuse), patch.object(subprocess, "Popen", side_effect=refuse):
            checks(bar)
        app.passed = True
    finally:
        app.quit()


if __name__ == "__main__":
    if not shutil.which("gtk4-broadwayd"):
        print("skipped: gtk4-broadwayd is missing")
        raise SystemExit
    ROOT = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(ROOT / "hypr/scripts"))
    os.environ.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=":7", GSK_RENDERER="cairo", HYPRBRO_ROOT=str(ROOT))
    display = subprocess.Popen(["gtk4-broadwayd", "--unixsocket=" + os.environ["XDG_RUNTIME_DIR"] + "/history.sock", ":7"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)

    import search  # noqa: E402
    from search import Adw, Gdk, GLib, Gsk, Gtk  # noqa: E402

    OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None


    search.http_get = search.web_results = search.claude_overview = refuse
    search.hypr = lambda *_: None
    search.my_window = lambda: (None, None)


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
    print("search bar release history: ok")

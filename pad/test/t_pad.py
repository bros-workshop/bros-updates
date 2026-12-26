"""Offline GTK editing and recovery using the private test display."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from app import FileSheet, TextFile, App, Gtk, GLib, Gio, export_page

os.umask(0o077)
DB = Path(os.environ["XDG_DATA_HOME"]) / "hyprbro/pad/pages.sqlite3"
NOTE = "Collect Saturday’s tickets at noon. "


def wait(seconds=.15):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
        time.sleep(.002)


def type_until_killed():
    app = App()
    GLib.set_application_name("Pad")
    count = 0
    def type_next():
        nonlocal count
        app.window.editor.emit("insert-at-cursor", NOTE[count % len(NOTE)])
        count += 1
        print(count, flush=True)
        return True
    GLib.timeout_add(30, type_next)
    app.run(["pad"])


def press(widget, label):
    """Press a button the way a hand does. A dialog's own response skips the questions it asks."""
    if isinstance(widget, Gtk.Button) and widget.get_label() == label:
        widget.emit("clicked")
        return True
    child = widget.get_first_child()
    while child:
        if press(child, label):
            return True
        child = child.get_next_sibling()
    return False


def verify_destination(w, pasted):
    w.act("save")
    wait(.45)
    assert w.dialog.get_current_folder().get_path() == str(Path.home())
    assert w.dialog.get_current_name() == "Pad 1 - Page 1.txt"
    w.dialog.response(Gtk.ResponseType.CANCEL)
    wait()
    assert w.dialog is None
    destination = Path.home() / "Picked folder" / "chosen.txt"
    destination.parent.mkdir()
    w.act("save")
    wait(.45)
    w.dialog.set_current_folder(Gio.File.new_for_path(str(destination.parent)))
    wait(.3)
    w.dialog.set_current_name(destination.name)
    wait(.55)
    assert w.dialog.get_file().get_path() == str(destination), w.dialog.get_file().get_path()
    w.dialog.response(Gtk.ResponseType.ACCEPT)
    wait(.55)
    assert destination.read_bytes() == pasted.encode("utf-8")
    assert not (Path.home() / destination.name).exists()
    print("Save text started in Home and wrote only to the selected folder.")
    # Saving the page again over that copy: the dialog asks, and Replace has to replace.
    w.buffer.insert_at_cursor(" and more")
    edited = w.text()
    w.act("save")
    wait(.45)
    w.dialog.set_current_folder(Gio.File.new_for_path(str(destination.parent)))
    wait(.3)
    w.dialog.set_current_name(destination.name)
    wait(.55)
    assert press(w.dialog, "Save")
    wait(.55)
    question, = [t for t in Gtk.Window.get_toplevels() if isinstance(t, Gtk.MessageDialog) and t.get_visible()]
    assert press(question, "_Replace")
    wait(.55)
    assert destination.read_text() == edited, w.banner.get_text()
    assert not w.banner.get_visible() and [p.name for p in destination.parent.iterdir()] == [destination.name]
    w.buffer.undo()
    return destination


def verify_forward(w, launch):
    """Alt+N with the Pad open on another workspace has to go there."""
    log = Path.home() / "hyprctl.log"
    tool = Path.home() / "tools/hyprctl"
    tool.parent.mkdir()
    client = [{"pid": 1, "title": "Pad", "address": "0x1"}, {"pid": os.getpid(), "title": "Pad", "address": "0x2"}]
    tool.write_text(f"#!/bin/sh\necho \"$*\" >>'{log}'\n[ \"$1\" = dispatch ] || echo '{json.dumps(client)}'\n")
    tool.chmod(0o755)
    with patch.dict(os.environ, PATH=f"{tool.parent}:{os.environ['PATH']}", HYPRBRO_NO_LIVE="0",
                    HYPRLAND_INSTANCE_SIGNATURE="test"):
        launch()
    assert log.read_text().splitlines()[-1] == 'dispatch hl.dsp.focus({ window = "address:0x2" })', log.read_text()


def verify_files(app, launch, notebook):
    before = notebook.book.view()
    assert any(a.get_id() == "org.bros.Pad.desktop" for a in Gio.AppInfo.get_all_for_type("text/plain"))
    path = Path.home() / "Field notes.txt"
    for codec, mark, ending in (("utf-8", b"", "\r\n"), ("utf-8", b"\xef\xbb\xbf", "\r"),
                                ("utf-16-le", b"\xff\xfe", "\n"), ("utf-32-be", b"\0\0\xfe\xff", "\r\n"),
                                ("cp1252", b"", "\r\n")):  # the last is a readme from an older Windows program
        original = mark + ("Café" + ending + "Sunday").encode(codec)
        path.write_bytes(original)
        launch(os.path.relpath(path) if mark else str(path))  # the way a terminal names it, too
        wait()
        sheet, = [w for w in app.get_windows() if isinstance(w, FileSheet)]
        assert sheet.text() == "Café" + ending + "Sunday"
        sheet.buffer.insert_at_cursor("Start\n")
        assert sheet.dirty and path.read_bytes() == original
        with patch("os.replace", side_effect=OSError):
            assert not sheet.save() and path.read_bytes() == original and sheet.dirty
        assert sheet.save()
        assert path.read_bytes() == mark + ("Start" + ending + "Café" + ending + "Sunday").encode(codec)
        sheet.buffer.insert_at_cursor("again")
        assert sheet.save()
        if codec == "cp1252":
            saved = path.read_bytes()
            sheet.buffer.insert_at_cursor("☃")
            assert not sheet.save() and "can’t hold “☃”" in sheet.banner.get_text() and path.read_bytes() == saved
            sheet.buffer.undo()
            assert sheet.save()
        sheet.close()
        wait()
    path.write_bytes(b"Page one\n\fPage two\n")  # an old manual with page breaks
    launch("open", str(path))
    sheet, = [w for w in app.get_windows() if isinstance(w, FileSheet)]
    sheet.buffer.insert_at_cursor("x")
    assert sheet.save() and path.read_bytes() == b"xPage one\n\fPage two\n"
    sheet.close()
    wait()
    path.write_bytes(b"a\r\nb\nc\r")
    launch("open", str(path))
    sheet, = [w for w in app.get_windows() if isinstance(w, FileSheet)]
    sheet.buffer.insert_at_cursor("x")
    assert sheet.save() and path.read_bytes() == b"xa\r\nb\nc\r"
    sheet.buffer.insert_at_cursor("y")
    path.write_bytes(b"someone else")
    assert not sheet.save() and "changed on disk" in sheet.banner.get_text()
    assert path.read_bytes() == b"someone else"
    sheet.close()
    sheet.dialog.response(Gtk.ResponseType.CANCEL)
    assert sheet.dirty
    sheet.close()
    sheet.dialog.response(Gtk.ResponseType.REJECT)
    wait()
    assert notebook.book.view() == before and notebook.text() == before[-1]
    for bad in (b"bad\x00bytes", b"\x81", b"x" * (TextFile.LIMIT + 1)):
        path.write_bytes(bad)
        try:
            TextFile(path)
        except ValueError as error:
            assert str(error)
        else:
            raise AssertionError("invalid file opened")
    print("Detached files, encodings, line endings, failed saves, stale files and refusal checks passed.")


def verify():
    app = App()
    GLib.set_application_name("Pad")
    assert app.register() and not app.get_is_remote()
    # Exercise the real command-line handler, including a second launch while open.
    def launch(*args):
        with subprocess.Popen(["bin/bro", "pad", *args]) as proc:
            while proc.poll() is None:
                wait(.02)
            assert proc.returncode == 0
    launch()
    w = app.window
    wait(.35)
    text = w.text()
    assert len(text) >= 20 and (NOTE*5).startswith(text), text
    assert DB.stat().st_mode & 0o077 == 0
    assert w.book.sql("PRAGMA integrity_check").fetchone() == ("ok",)
    print("SIGKILL and restart retained", len(text), "characters.", flush=True)
    assert w.get_focus() == w.editor
    buf = w.buffer
    buf.select_range(*buf.get_bounds())
    w.editor.get_clipboard().set("Pasted note — 你好\nSecond line")
    w.editor.emit("paste-clipboard")
    wait(.45)
    pasted = w.text()
    assert pasted == "Pasted note — 你好\nSecond line", pasted
    assert buf.get_can_undo()
    buf.undo()
    assert w.text() == text, w.text()
    buf.redo()
    assert w.text() == pasted
    launch("page")
    assert not w.text() and not buf.get_can_undo()
    w.editor.emit("insert-at-cursor", "Second page")
    w.act("previous")
    assert w.text() == pasted
    wait(.6)
    w.next.emit("clicked")
    assert w.text() == "Second page"
    w.act("tear")
    assert w.text() == pasted
    w.act("tear")
    assert w.text() == "" and len(w.book.choices(True)) == 2
    w.torn.emit("clicked")
    assert w.stack
    w.stack.get_last_child().get_child().get_child().get_first_child().emit("clicked")
    assert w.text() == pasted
    w.act("restore")
    assert w.text() == "Second page" and w.number == 2
    w.act("fresh")
    assert w.text() == ""
    w.act("pads", 1)
    assert w.text() == "Second page"
    os.environ["HYPRBRO_MOTION"] = "less"
    wait(.85)
    w.act("previous")
    assert w.text() == pasted and not w.turn.tick
    verify_files(app, launch, w)
    destination = verify_destination(w, pasted)
    try:
        export_page(destination, "overwritten")
    except FileExistsError:
        pass
    else:
        raise AssertionError("overwrote an existing file")
    assert destination.read_text() == pasted + " and more"
    assert w.text() == pasted
    verify_forward(w, launch)
    w.book.sql("PRAGMA query_only=ON")
    buf.insert_at_cursor("!")
    assert w.dirty and w.closing()
    w.act("fresh")
    assert w.dirty and w.text() == pasted + "!"
    w.book.sql("PRAGMA query_only=OFF")
    assert w.flush()
    w.close()
    wait()
    assert not app.get_windows()
    print("Editing, navigation, restoration, export and failed write checks passed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["typing"]:
        type_until_killed()
    else:
        with subprocess.Popen([sys.executable, "-IB", __file__, "typing"], stdout=subprocess.PIPE) as child:
            try:
                for i in range(1, 21):
                    assert int(child.stdout.readline()) == i
            finally:
                child.kill()
            assert child.wait() == -signal.SIGKILL
        with sqlite3.connect(DB) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        verify()

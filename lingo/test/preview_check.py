#!/usr/bin/env python3
"""Studio's terminal shows a setting without saving it, and reaches Studio's small compositor. No window opens here."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import runpy
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "lingo/lib"), str(ROOT / "core/lib")]
from lingo import env, prefs, preview, welcome


def told(name: bytes) -> bytes:
    """wl_registry.global, as a compositor announces one."""
    text = name + b"\0"
    text += b"\0" * (-len(text) % 4)
    body = (7).to_bytes(4, sys.byteorder) + (len(name) + 1).to_bytes(4, sys.byteorder) + text + (1).to_bytes(4, sys.byteorder)
    return (2).to_bytes(4, sys.byteorder) + ((8 + len(body)) << 16).to_bytes(4, sys.byteorder) + body


def relay(home: Path) -> None:
    os.chdir(home)  # a socket's name has room for about a hundred letters, and the suite's folders use more
    home = Path()
    os.environ.update(XDG_RUNTIME_DIR=".", WAYLAND_DISPLAY="page")
    page = socket.socket(socket.AF_UNIX)
    page.bind(str(home / "page"))
    page.listen()
    kitty = socket.socket(socket.AF_UNIX)
    kitty.connect(preview.relay(home))
    kitty.settimeout(10)
    studio, _ = page.accept()
    first, clipboard, last = (told(n) for n in (b"wl_compositor", b"wl_data_device_manager", b"xdg_wm_base"))
    news = first + clipboard + last
    with open(home / "keymap", "w+") as keymap:
        keymap.write("keys")
        keymap.flush()
        studio.sendall(news[:len(first) + 11])  # a message can arrive in halves
        socket.send_fds(studio, [news[len(first) + 11:]], [keymap.fileno()])
        got, files = b"", []
        while len(got) < len(first + last):
            data, fds, _, _ = socket.recv_fds(kitty, 4096, 4)
            assert data, "the relay closed the connection"
            got, files = got + data, files + fds
    assert got == first + last, "the clipboard's service was not hidden, or something else was"
    assert len(files) == 1 and os.pread(files[0], 9, 0) == b"keys", "a file handed over did not arrive"
    kitty.sendall(clipboard)
    assert studio.recv(4096) == clipboard, "what kitty says must pass as it is"


def shown(home: Path) -> None:
    saved = prefs.local_file()
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text('{"welcome": "cube", "text": "rainbow"}')
    env.state_dir().mkdir(parents=True, exist_ok=True)
    (env.state_dir() / "send").write_text("full-send")
    watcher = runpy.run_path(str(ROOT / "lingo/term/kitty_watcher.py"))
    preview.calm = lambda: False
    terminal = preview.Terminal(home / "files")
    terminal.window = 90, 30, 2, 1.0

    def drawn(key, value):
        terminal.show(key, value)
        terminal.paint()
        return terminal.art.read_text()

    # Off is an empty window. Any other piece looks like itself, in the colors on show.
    assert drawn("welcome", "off") == welcome.GFX_DELETE + welcome.HEAD
    cube, sunset = drawn("welcome", "cube"), drawn("welcome", "sunset")
    assert len({cube, sunset, drawn("text", "ice"), drawn("pink_bias", 1.0)}) == 4
    assert drawn("welcome", "cube") == cube, "the same choice should keep its stars and its tip"
    # the light runs, and comes again, only with Motion on; so does the shimmer on a typed bro
    for value in (True, False):
        terminal.show("motion", value)
        assert (terminal.repeats, any(text is preview.BAND for _, text in terminal.plan)) == (value, value)
        assert watcher["_moves"]() is value, "the shimmer should follow Motion"
    assert json.loads(saved.read_text()) == {"welcome": "cube", "text": "rainbow"}, "a preview was saved"
    assert os.listdir(env.lingo_config()) and env.lingo_config().is_relative_to(home)


with tempfile.TemporaryDirectory() as tmp:
    for check in (shown, relay):
        place = Path(tmp) / check.__name__
        place.mkdir()
        check(place)
print("terminal preview: ok")

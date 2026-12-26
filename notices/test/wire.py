#!/usr/bin/env python3
"""Isolated notice receiver and wire regression checks. Pass a disposable scratch directory."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import json
import socket
import stat
import subprocess
import sys
import tempfile
import time

repo = Path(__file__).resolve().parents[2]
scratch = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(repo / "core/lib/notices"))
from model import DiagnosticLog, Event, clickable, friendly
from settings import DEFAULTS

with tempfile.TemporaryDirectory(dir=scratch, prefix="wire-") as root:
    root = Path(root)
    home = root / "home"
    run = root / "run"
    tools = root / "bin"
    state = home / "state"
    config = home / "config"
    for folder in (home, run, tools, state, config):
        folder.mkdir()
    env = dict(PATH=f"{tools}:/usr/bin:/bin", HOME=str(home), HYPRBRO_CONFIG=str(config),
               HYPRBRO_STATE=str(state), XDG_RUNTIME_DIR=str(run), HYPRLAND_INSTANCE_SIGNATURE="fixture",
               HYPRBRO_HYPR_SIG="fixture", HYPRBRO_MOTION="less")
    env["FIXTURE"] = str(root)
    def tool(name, content):
        path = tools / name
        path.write_text(content)
        path.chmod(0o755)
        return path
    tool("noctalia", '#!/bin/sh\ntest "$*" = "msg notification-dnd-status" || exit 9\ncat "$FIXTURE/dnd"\n')
    tool("hyprctl", """#!/bin/sh
case "$*" in
    "-j configerrors") cat "$FIXTURE/configerrors" ;;
    *) exit 9 ;;
esac
""")
    surface = tool("surface", """#!/usr/bin/python3
import os, struct, sys
with open(os.environ["FIXTURE"] + "/frames", "w", buffering=1) as frames:
    assert os.environ.get("BROS_NOTICES_CARD_CLICKS") == "1"
    print("ready clicks", flush=True)
    while data := sys.stdin.buffer.read(132):
        serial, w, h, anchor, scale, count, *hits = struct.unpack("=33I", data)
        if w:
            sys.stdin.buffer.read(w*h*scale*scale*4)
            print(anchor, count, *hits[::9][:count], file=frames)
            if not os.path.exists(os.environ["FIXTURE"] + "/stall"):
                print("shown", serial, flush=True)
        else:
            print("hide", file=frames)
""")
    (root / "dnd").write_text("on\n")
    (root / "configerrors").write_text("[]")
    events_path = run / "hypr/fixture/.socket2.sock"
    events_path.parent.mkdir(parents=True)
    events_listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    events_listener.bind(str(events_path))
    events_listener.listen()
    events_listener.settimeout(2)
    runner = repo / "core/libexec/bros-notices"
    sender = repo / "core/libexec/bros-notice-send"
    process = subprocess.Popen([runner, "--surface", surface], env=env)
    sock = run / "bros-notices-fixture.sock"
    log = state / "notices.jsonl"
    def send(source, severity, raw):
        return subprocess.run([sender, "--", source, severity, raw], env=env).returncode
    def said(source, severity, raw):
        # The receiver has .35 seconds for a frame. On a busy computer it asks to be told again.
        return any(send(source, severity, raw) == 0 for _ in range(8))
    def until(check, again=None):
        for turn in range(200):
            if check():
                return True
            if again and turn % 60 == 59:
                again()
            time.sleep(.025)
        return False
    def rows():
        return [json.loads(row) for row in log.read_text().splitlines()]
    def frame_rows():
        return (root / "frames").read_text().splitlines()
    try:
        events, _ = events_listener.accept()
        assert stat.S_IMODE(sock.stat().st_mode) == 0o600
        assert said("hyprland", "info", "dnd quiet fixture")
        assert any(row["raw"] == "dnd quiet fixture" for row in rows())
        assert frame_rows() == [], frame_rows()
        assert said("hyprland", "error", "No such monitor")
        assert frame_rows(), "a problem has to get through Do Not Disturb"
        (root / "dnd").write_text("off\n")
        time.sleep(.45)
        assert said("bro", "info", "normal info fixture")
        assert frame_rows()[-1].startswith("9 2 "), frame_rows()
        # The installed launcher passes core/libexec/../lib/notices on sys.path.
        # The recorder must still resolve the release root and claim the session.
        assert (events_path.parent / ".bros-reopened").is_file()
        (config / "notices.json").write_text(json.dumps({**DEFAULTS, "position": "bottom-left"}))
        assert until(lambda: frame_rows()[-1].startswith("6 2 ")), frame_rows()
        raw = "Config error in file ~/hypr/a.lua at line 42"
        (root / "configerrors").write_text(json.dumps([raw]))
        assert said("hyprland-config", "error", raw)
        assert until(lambda: frame_rows()[-1].startswith("6 3 ")), frame_rows()
        # The compositor said it. A reload that finds the same mistake adds nothing.
        events.sendall(b"configreloaded>>\n")
        assert said("hyprland-config", "error", raw)
        assert sum(row["raw"] == raw for row in rows()) == 1
        disabled_raw = "Plugin disabled: hyprbro/topshelf:island (timeouts)\nraw traceback fixture"
        assert said("noctalia", "error", disabled_raw)
        assert any(row["raw"] == disabled_raw for row in rows())
        (root / "stall").touch()
        before = time.monotonic()
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as attempt:
            attempt.settimeout(1.1)  # then Halfpipe draws the card itself
            attempt.connect(str(sock))
            attempt.send(Event("hyprland", "error", "unconfirmed fixture").packet())
            assert attempt.recv(8) == b"retry"
        assert time.monotonic() - before < 1.1
        assert not any(row["raw"] == "unconfirmed fixture" for row in rows())
        (root / "stall").unlink()
        (config / "notices.json").write_text(json.dumps({**DEFAULTS, "enabled": False}))
        assert send("hyprland", "error", "disabled fixture") == 1
        assert until(lambda: frame_rows()[-1] == "hide"), frame_rows()
        assert not any(row["raw"] == "disabled fixture" for row in rows())
        assert stat.S_IMODE(log.stat().st_mode) == 0o600
        subprocess.run([runner, "--surface", surface, "--stop"], env=env, check=True)
        assert process.wait(timeout=2) == 0
        assert not sock.exists()
        assert send("noctalia", "error", disabled_raw) == 1
        # The compositor words its own messages. The card, the log and the wire carry those words.
        worded = Event("hyprland-config", "error", raw, "BrOS couldn’t read a setting", "Fix the line.", "~/hypr/a.lua:42")
        assert Event.load(worded.packet()) == worded
        card = friendly(worded)
        assert (card.source, card.title, card.step, card.detail) == ("BrOS", worded.title, worded.step, worded.detail), card
        assert clickable(card) == card
        itself = Event("hyprland", "error", "raw", "Some desktop pictures are missing", "Run bro doctor to check what’s missing.", "", "Halfpipe")
        assert friendly(Event.load(itself.packet())).source == "Halfpipe"
        # Where a click works, nobody has to type.
        card = clickable(friendly(itself))
        assert (card.step, card.opens) == ("Click to check what’s missing.", "doctor"), card
        assert clickable(friendly(Event("doctor", "error", "x"))).step == "Click for the details."
        assert Event.load(Event("hyprland", "error", "raw", "two\nlines\u200b").packet()).title == "two lines "
        try:
            Event.load(Event("hyprland", "error", "raw", "long " * 100).packet())
        except ValueError:
            pass
        else:
            raise AssertionError("a trace was accepted as a title")
        assert "Hyprland" not in "".join(vars(friendly(Event("hyprland", "error", "Hyprland broke"))).values())
        missing = friendly(Event("bro", "error", "FileNotFoundError: [Errno 2] No such file or directory: 'save file.toml'"))
        assert "couldn’t find" in missing.title and missing.detail == "save file.toml", missing
        unsafe = friendly(Event("bro", "error", "No such file: 'fake\x1b[2J.txt'"))
        assert unsafe.detail == "", unsafe
        bounded = DiagnosticLog(state / "roll.jsonl")
        for index in range(50):
            bounded.append(Event("bro", "error", f"{index}" * 5000))
        for path in (state / "roll.jsonl", state / "roll.jsonl.1"):
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            assert path.stat().st_size <= 256 * 1024
        print("socket and log mode, DND, monitor severity, settings, config watcher/dedupe, ACK/renderer stall/disabled/absent, stop and bounded log passed")
    finally:
        events_listener.close()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=2)

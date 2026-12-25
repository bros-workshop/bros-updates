"""Offline exercise of the editor, Bindings and Lua on two simulated keyboards."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hardware"))
from lib.caps import Editor


class Caps(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.home / "controls"
        self.now = 10
        self.start()

    def start(self, fixture="normal"):
        env = dict(os.environ)
        if fixture == "reload":
            # hl.exec_cmd just records the hook's command in this Lua process.
            env["HYPRBRO_NO_LIVE"] = "0"
        proc = subprocess.Popen([shutil.which("lua5.4") or "lua", str(Path(__file__).with_suffix(".lua")),
                                 ROOT, fixture], env=env, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait, timeout=2)
        self.addCleanup(proc.stdin.close)

        def send(command):
            print(command, file=proc.stdin, flush=True)
            result = proc.stdout.readline().strip()
            self.assertTrue(result, command)
            return result

        self.send = send
        self.editor = Editor(self.folder, send, lambda: self.now)
        self.addCleanup(self.editor.close)

    def inspect(self):
        return json.loads(self.send("inspect"))

    def ask(self, op, status, **kw):
        result = self.editor.handle(dict(op=op, **kw))
        self.assertNotIn("private-", str(result))
        self.assertEqual(result["status"], status, result)
        return result

    def choose(self, choice):
        stage = self.ask("preview", "preview", choice=choice)
        result = self.ask("confirm", "applied", token=stage["token"])
        self.assertEqual((result["saved"], result["active"], result["count"]), (choice, choice, 2))
        return result["undo"]

    def test_real_registry_off_escape_and_undo_preserve_options_and_group(self):
        initial = self.inspect()
        self.assertEqual(self.ask("read", "ready")["active"], "default")
        self.ask("preview", "unchanged", choice="default")
        self.assertEqual(self.inspect(), initial)
        self.choose("off")
        self.assertEqual(self.inspect(), dict(writes=1, options="compose:ralt,caps:none",
                                              groups=[1, 1], binds=[["code:66", True]], batches=1))
        undo = self.choose("escape")
        self.assertEqual(self.inspect(), dict(writes=2, options="compose:ralt,caps:escape",
                                              groups=[1, 1], binds=[], batches=2))
        self.assertEqual(self.ask("undo", "undone", token=undo)["active"], "off")
        self.ask("undo", "stale", token=undo)
        self.choose("default")
        self.assertEqual(self.inspect(), dict(initial, writes=4, batches=4))

    def test_discard_expiry_replaced_keyboard_and_layout_during_review(self):
        for action in ("discard", "expire", "replace", "move"):
            token = self.ask("preview", "preview", choice="escape")["token"]
            if action == "discard":
                self.ask("discard", "discarded")
            elif action == "expire":
                self.now += 61
            else:
                self.send(action)
            self.ask("confirm", "stale", token=token)
        self.assertEqual(self.ask("read", "ready")["saved"], "default")
        self.assertEqual(self.inspect()["writes"], 0)

    def test_no_overwrite_of_personal_bind_map_or_device_rule(self):
        self.choose("escape")
        for fixture in ("symbol", "number", "personal", "device", "file", "locked", "mixed"):
            with self.subTest(fixture=fixture):
                self.start(fixture)
                original = self.inspect()
                status = fixture if fixture in ("mixed", "locked") else "conflict"
                self.ask("preview", status, choice="off")
                self.assertEqual(self.editor.handle({"op": "read"}, startup=True)["status"], status)
                self.assertEqual(self.inspect(), original)
        self.start("plain")
        observed = self.ask("read", "ready")
        self.assertEqual((observed["saved"], observed["active"]), ("escape", "default"))
        self.assertEqual(self.editor.handle({"op": "read"}, startup=True)["active"], "escape")
        self.assertEqual(self.inspect()["options"], "caps:escape")
        self.choose("default")
        self.assertEqual(self.inspect()["options"], "")

    def test_stale_database_revision_even_after_competing_undo(self):
        editor = self.editor
        token = self.ask("preview", "preview", choice="off")["token"]
        self.editor = Editor(self.folder, self.send)
        self.addCleanup(self.editor.close)
        self.ask("undo", "undone", token=self.choose("escape"))
        self.editor = editor
        self.ask("confirm", "stale", token=token)
        self.assertEqual(self.inspect()["writes"], 2)

    def test_changed_layout_or_personal_map_while_saving(self):
        for change, status in (("move", "stale"), ("custom", "conflict")):
            self.start()
            token = self.ask("preview", "preview", choice="escape")["token"]

            def race(command):
                result = self.send(command)
                if '"prepare"' in command:
                    self.send(change)
                return result

            self.editor.send = race
            self.ask("confirm", status, token=token)
            self.assertEqual(self.inspect()["writes"], 0)
            self.start()
            self.assertEqual(self.ask("read", "ready")["saved"], "default")

    def test_expired_reapply_and_delayed_keyboard_at_start(self):
        self.choose("off")
        self.start()
        token = self.ask("preview", "preview", choice="off")["token"]

        def expire(command):
            if '"prepare"' in command:
                self.now += 61
            return self.send(command)

        self.editor.send = expire
        self.ask("confirm", "stale", token=token)
        self.assertEqual(self.inspect()["writes"], 0)
        starting = iter([None, '{"error":"empty"}'])

        def delayed(command):
            answer = next(starting, "")
            if answer is None:
                raise FileNotFoundError
            return answer or self.send(command)

        self.editor.send = delayed
        self.assertEqual(self.editor.handle({"op": "read"}, startup=True)["active"], "off")
        self.assertEqual(self.inspect()["writes"], 1)

    def test_changed_options_and_bad_requests_do_not_edit(self):
        token = self.ask("preview", "preview", choice="off")["token"]
        self.send("custom")
        self.ask("confirm", "conflict", token=token)
        self.ask("preview", "invalid", choice='off"); error("oops')
        self.ask("preview", "invalid", choice=["off"])
        self.ask("confirm", "invalid", token=token, display="outside")
        self.assertEqual(self.inspect()["writes"], 0)

    def test_no_success_after_lost_reply_or_incomplete_map(self):
        for case in ("lost", "stuck"):
            self.start(case)
            token = self.ask("preview", "preview", choice="off")["token"]
            if case == "lost":
                def drop(command):
                    out = self.send(command)
                    if '"apply"' in command:
                        raise TimeoutError
                    return out
                self.editor.send = drop
            reply = self.ask("confirm", "unverified", token=token)
            self.assertFalse(reply["ok"])
            self.assertEqual(self.inspect()["writes"], 1)
            self.ask("confirm", "stale", token=token)
            self.assertEqual(self.inspect()["writes"], 1)
            self.start()
            self.choose("default")

    def test_session_target_and_json_process(self):
        argv = [sys.executable, "-IB", ROOT / "hardware/lib/caps.py"]
        env = dict(os.environ, HYPRBRO_STATE=str(self.home))
        subprocess.run([*argv, "--sync"], env=env, check=True)
        self.assertFalse(self.folder.exists())

        def read():
            run = subprocess.run([*argv, "--json"], input='{"op":"read"}\n', capture_output=True,
                                 env=env, timeout=3, check=True, text=True)
            return json.loads(run.stdout)

        self.assertEqual(read()["status"], "unavailable")
        directory = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / "caps_fixture"
        directory.mkdir(parents=True)
        lock = directory / "hyprland.lock"
        lock.write_text(f"{os.getpid()}\nwayland-caps\n")
        calls = []
        fixture = self

        class Simulated(socketserver.BaseRequestHandler):
            def handle(self):
                command = self.request.recv(2048).decode()
                if command:
                    calls.append(command)
                    self.request.sendall(fixture.send(command).encode())

        server = self.enterContext(socketserver.UnixStreamServer(str(directory / ".socket.sock"), Simulated))
        thread = threading.Thread(target=server.serve_forever, args=(.01,))
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(server.shutdown)
        env.update(HYPRLAND_INSTANCE_SIGNATURE="caps_fixture", WAYLAND_DISPLAY="other", HYPRBRO_NO_LIVE="0")
        self.assertEqual(read()["status"], "unavailable")
        env.update(WAYLAND_DISPLAY="wayland-caps")
        lock.write_text("999999\nwayland-caps\n")
        self.assertEqual(read()["status"], "unavailable")
        self.assertEqual(calls, [])
        self.assertFalse(self.folder.exists())
        lock.write_text(f"{os.getpid()}\nwayland-caps\n")
        self.assertEqual(read()["status"], "ready")
        self.assertTrue(calls)
        self.assertEqual(self.inspect()["writes"], 0)
        self.assertFalse(self.folder.exists())

        with subprocess.Popen([*argv, "--json"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, env=env) as proc:
            def ask(op, **fields):
                print(json.dumps(dict(op=op, **fields)), file=proc.stdin, flush=True)
                return json.loads(proc.stdout.readline())

            draft = ask("preview", choice="escape")
            self.assertEqual(ask("discard")["status"], "discarded")
            self.assertEqual(ask("confirm", token=draft["token"])["status"], "stale")
            draft = ask("preview", choice="off")
            applied = ask("confirm", token=draft["token"])
            self.assertEqual(applied["active"], "off")
            self.assertEqual(ask("undo", token=applied["undo"])["active"], "default")
            draft = ask("preview", choice="escape")
            self.assertEqual(ask("confirm", token=draft["token"])["active"], "escape")
        self.assertEqual(proc.returncode, 0)

        self.start("reload")
        observed = read()
        self.assertEqual((observed["saved"], observed["active"]), ("escape", "default"))
        self.assertTrue(observed["note"])
        command, = json.loads(self.send("load"))
        # A compositor may start without HYPRBRO_ROOT. Give the hook a
        # stub that resolves only this checkout in a disposable home.
        bro = self.home / "fake home/.local/bin/bro"
        bro.parent.mkdir(parents=True)
        bro.write_text('#!/bin/sh\ntest "$1" = --root-path && echo "$FIXTURE_ROOT"\n')
        bro.chmod(0o700)
        env.pop("HYPRBRO_ROOT", None)
        env.update(HOME=str(self.home / "fake home"), FIXTURE_ROOT=str(ROOT))
        subprocess.run(["/bin/sh", "-c", command], env=env, check=True, timeout=3)
        self.assertEqual(read()["active"], "escape")
        self.assertEqual(self.inspect()["writes"], 1)
        subprocess.run([*argv, "--sync"], env=env, check=True, timeout=3)
        self.assertEqual(self.inspect()["writes"], 1)
        self.send("ride")
        self.assertEqual(self.inspect()["options"], "compose:ralt,caps:escape")
        self.assertEqual(json.loads(self.send("load")), [command])


if __name__ == "__main__":
    unittest.main()

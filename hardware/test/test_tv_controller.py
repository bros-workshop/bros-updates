"""Display owner tests. No Wayland session or system devices required."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hardware.lib import displays, tv_controller as tv
from hardware.lib.desk_events import Follower
from hardware.lib.display_layout import Refused
from hardware.lib.tv_profiles import check_fit

BOX = dict(x=80, y=40, width=1720, height=900)
PORT = "HDMI-A-1"


class Trial(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.row = dict(name=PORT, id=1, make="Example", model="TV", serial="PRIVATE",
                        x=-1920, y=0, width=1920, height=1080, refreshRate=60, scale=1)
        self.calls = []
        self.proc = subprocess.Popen([shutil.which("lua5.4") or "lua",
                                      str(ROOT / "hardware/test/t_tv_controller.lua"), str(ROOT)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.proc.stdout.close)
        self.addCleanup(self.proc.wait, timeout=2)
        self.addCleanup(self.proc.stdin.close)

    def lua(self, cmd):
        print(cmd, file=self.proc.stdin, flush=True)
        reply = self.proc.stdout.readline().strip()
        self.assertTrue(reply, cmd)
        return reply

    def request(self, cmd):
        if cmd in ("j/monitors all", "j/monitors"):
            generation, awake, *values = self.lua("read").split()
            size = dict(width=1920, height=1080)
            cap = dict(version=1, generation=generation, available=awake == "true",
                       logical=size, physical=size, rect=None, destination=None)
            if values:
                cap["rect"] = dict(zip(BOX, map(int, values)))
                cap["destination"] = check_fit(cap["rect"], cap)
            return json.dumps([dict(self.row, tvFit=cap)])
        self.assertTrue(cmd.startswith("/repl "))
        self.assertNotIn("PRIVATE", cmd)
        self.assertNotIn("Example", cmd)
        self.calls.append(cmd)
        return self.lua(cmd[6:])

    def editor(self):
        return tv.Controller(self.request, self.folder, PORT)

    def start(self, op="try"):
        editor = self.editor()
        editor.handle(dict(op=op, token=editor.state()["token"], rect=BOX))
        self.assertEqual(editor.state()["seconds"], 15)
        return editor

    def save(self):
        editor = self.start()
        editor.handle(dict(op="keep", token=editor.ticket))
        self.assertTrue(editor.state()["kept"])
        self.assertEqual(editor.state()["offer"], BOX)

    def adjust(self):
        editor = self.editor()
        editor.handle(dict(op="adjust", token=editor.state()["token"]))
        state = editor.state()
        self.assertTrue(state["editing"])
        self.assertIsNone(state["active"])
        self.assertEqual(state["edges"], BOX)
        self.assertEqual(state["editSeconds"], 180)
        self.assertEqual(state["seconds"], 0)
        self.assertFalse(state["reset"])
        self.assertEqual(self.lua("delay"), "181000")
        return editor

    def test_other_refresh_is_only_a_manual_start(self):
        self.save()
        self.lua("swap")
        self.row["refreshRate"] = 50
        self.calls.clear()
        files = self.folder / "tv-fits"
        original, = files.iterdir()
        saved = original.read_bytes()
        tv.reconnect(self.request, self.folder, lambda: True)
        summary = displays.Editor(self.request, self.folder).state()["tvFits"][PORT]
        self.assertIsNone(summary["offer"])
        editor = self.editor()
        state = editor.state()
        self.assertEqual(state["startingEdges"], BOX)
        self.assertIsNone(state["offer"])
        self.assertIsNone(state["active"])
        self.assertFalse(self.calls)
        self.assertFalse(editor.ticket)
        editor.handle(dict(op="try", token=state["token"], rect=state["startingEdges"]))
        self.assertIsNone(editor.state()["startingEdges"])
        self.assertEqual(editor.read().active, BOX)
        editor.handle(dict(op="undo", token=editor.ticket))
        self.assertIsNone(editor.read().active)
        self.assertEqual(list(files.iterdir()), [original])
        self.start().keep()
        self.assertEqual(len(list(files.iterdir())), 2)
        self.lua("swap")
        exact = self.editor().state()
        self.assertEqual(exact["offer"], BOX)
        self.assertIsNone(exact["startingEdges"])
        tv.reconnect(self.request, self.folder, lambda: True)
        self.assertEqual(self.editor().read().active, BOX)
        reset = self.start("reset")
        self.assertIsNone(reset.state()["startingEdges"])
        reset.keep()
        self.assertIsNone(reset.state()["startingEdges"])
        self.assertEqual(list(files.iterdir()), [original])
        self.assertEqual(original.read_bytes(), saved)

    def test_adjust_to_confirmed_preview(self):
        self.assertRaises(Refused, self.adjust)
        self.save()
        e = self.adjust()
        token = e.state()["token"]
        self.assertEqual(self.lua("layout"), "busy")
        self.assertEqual(self.lua(f'HyprBroTV("keep","{e.ticket}")'), "expired")
        for op in ("keep", "reset", "adjust"):
            self.assertRaises(Refused, e.handle, dict(op=op, token=token))
        changed = dict(BOX, x=90)
        e.handle(dict(op="try", token=token, rect=changed))
        self.assertEqual(self.lua("delay"), "16000")
        self.lua("previous")
        self.assertEqual(self.lua("layout"), "busy")
        state = e.state()
        self.assertFalse(state["editing"])
        self.assertEqual(state["editSeconds"], 0)
        self.assertEqual(state["seconds"], 15)
        self.assertEqual(state["active"], changed)
        self.assertEqual(state["offer"], BOX)
        self.assertRaises(Refused, e.handle, dict(op="keep", token=token))
        e.handle(dict(op="keep", token=state["token"]))
        self.assertEqual(self.editor().state()["offer"], changed)

    def test_adjust_and_preview_abort_paths(self):
        self.save()
        for preview in (False, True):
            for event in ("undo", "removed", "reload", "lid", "expire", "eof"):
                with self.subTest(preview=preview, event=event):
                    e = self.adjust()
                    if preview:
                        e.handle(dict(op="try", token=e.state()["token"], rect=dict(BOX, y=50)))
                    if event == "undo":
                        e.handle(dict(op="undo", token=e.state()["token"]))
                    elif event == "eof":
                        with patch.object(displays, "send"), patch("sys.stdin.readline", return_value=""), \
                                patch("select.select", return_value=([sys.stdin], [], [])):
                            displays.serve(e, object(), None)
                    else:
                        self.lua(event)
                    self.assertEqual(e.state()["active"], BOX)
                    self.assertEqual(e.state()["offer"], BOX)
                    self.assertFalse(e.ticket)

    def test_adjust_deadline_does_not_extend(self):
        self.save()
        e = self.adjust()
        deadline = e.deadline
        with patch("time.monotonic", return_value=deadline-3):
            e.handle(dict(op="read"))
            self.assertEqual(e.state()["editSeconds"], 3)
            self.assertRaises(ValueError, e.handle, dict(op="try", token=e.edit_token, rect={}))
            self.assertEqual(e.deadline, deadline)
        with patch("time.monotonic", return_value=deadline):
            self.assertRaises(Refused, e.handle, dict(op="try", token=e.edit_token, rect=BOX))
        self.assertEqual(e.state()["active"], BOX)

    def test_adjust_port_reuse_and_lost_promotion_reply(self):
        self.save()
        e = self.adjust()
        def request(cmd):
            result = self.request(cmd)
            if '"promote"' in cmd:
                raise OSError("lost reply")
            return result
        e.request = request
        self.assertRaises(OSError, e.handle, dict(op="try", token=e.edit_token, rect=dict(BOX, y=50)))
        self.assertEqual(e.state()["active"], BOX)
        e = self.adjust()
        self.lua("swap")
        self.lua("removed")
        self.assertRaises(Refused, e.state)
        self.assertIsNone(self.editor().state()["active"])
        self.assertEqual(self.editor().state()["offer"], BOX)

    def test_summary_uses_one_existing_read(self):
        self.save()
        row, = json.loads(self.request("j/monitors all"))
        rows = [row, dict(row, name="DP-2", id=2, model="Other", serial=""),
                dict(row, name="DP-3", id=3, serial="off", disabled=True),
                dict(row, name="DP-4", id=4, serial="old", tvFit=None)]
        calls = []
        def request(cmd):
            calls.append(cmd)
            return json.dumps(rows)
        state = displays.Editor(request, self.folder).state()
        self.assertEqual(calls, ["j/monitors all"])
        self.assertEqual(state["tvFits"], {PORT: dict(active=BOX, offer=BOX, weak=False),
                                           "DP-2": dict(active=BOX, offer=None, weak=True)})
        self.assertNotIn("PRIVATE", json.dumps(state))
        self.assertEqual(displays.unavailable("offline")["tvFits"], {})

    def test_shared_slot_and_kept_layout(self):
        self.assertEqual(self.lua("layout"), "ok")
        self.assertRaises(Refused, self.start)
        self.assertEqual(self.lua('HyprBroDisplays("keep","layout")'), "ok")
        e = self.start()
        self.assertEqual(self.lua("layout"), "busy")
        self.assertEqual(self.lua(f'HyprBroDisplays("keep","{e.ticket}")'), "expired")
        e.keep()
        self.assertEqual(self.lua("kept"), "kept")
        self.lua("reload")
        self.assertEqual(self.editor().state()["active"], BOX)

    def test_reset_undo_timeout_and_reload_preserve_original(self):
        self.save()
        self.assertRaises(Refused, self.start)
        for event in ("reload", "expire", "lid"):
            e = self.start("reset")
            self.assertIsNone(e.state()["active"])
            self.lua(event)
            self.assertRaises(Refused, e.keep)
            self.assertEqual(self.editor().state()["active"], BOX)
            self.assertEqual(self.editor().state()["offer"], BOX)
        self.start("reset").keep()
        self.assertIsNone(self.editor().state()["active"])
        self.assertIsNone(self.editor().state()["offer"])

    def test_spent_tokens_and_old_timer(self):
        e = self.start()
        old = e.ticket
        e.handle(dict(op="undo", token=old))
        e.handle(dict(op="try", token=e.state()["token"], rect=BOX))
        self.lua("first")
        self.assertRaises(Refused, e.handle, dict(op="keep", token=old))
        self.assertEqual(e.state()["active"], BOX)
        with patch("time.monotonic", return_value=e.deadline):
            self.assertRaises(Refused, e.keep)
        self.assertIsNone(self.editor().state()["active"])
        self.assertFalse(e.profiles.folder.exists())

    def test_dpms_keep_and_undo(self):
        e = self.start()
        self.lua("sleep")
        self.assertEqual(self.lua(f'HyprBroTV("keep","{e.ticket}")'), "changed")
        self.assertRaises(Refused, self.editor)
        self.assertEqual(self.lua("read"), "plug1 false")
        self.assertEqual(self.lua('HyprBroTV("try","t","HDMI-A-1","plug1",nil,nil)'), "changed")
        self.lua("wake")
        self.save()
        self.start("reset")
        self.lua("sleep")
        self.lua("expire")
        self.lua("wake")
        self.assertEqual(self.editor().state()["active"], BOX)

    def test_port_reuse_and_changed_readback(self):
        e = self.start()
        self.lua("swap")
        self.assertRaises(Refused, e.keep)
        self.assertFalse(e.profiles.folder.exists())
        self.assertRaises(Refused, e.handle, dict(op="try", token=e.idle, rect=BOX))
        e = self.start()
        self.lua("drift")
        self.assertRaises(Refused, e.keep)
        self.assertEqual(self.editor().state()["active"]["x"], BOX["x"]+1)
        self.assertFalse(e.profiles.folder.exists())

    def test_weak_offer_only(self):
        self.row["serial"] = ""
        self.save()
        self.lua("swap")
        self.calls.clear()
        tv.reconnect(self.request, self.folder, lambda: True)
        self.assertFalse(self.calls)
        state = self.editor().state()
        self.assertTrue(state["weak"])
        self.assertEqual(state["offer"], BOX)
        self.assertIsNone(state["active"])

    def test_layout_first_and_tv_only_reload(self):
        self.save()
        self.lua("swap")
        order = []
        self.folder.joinpath("displays").mkdir()
        def layout(*args):
            order.append("layout")
        def request(cmd):
            if cmd.startswith("/repl "):
                order.append("tv")
            return self.request(cmd)
        with patch.object(displays, "reconnect", layout), patch.object(Follower, "settle") as startup:
            follower = Follower(self.folder, self.folder, request, lambda: True, None)
            self.addCleanup(follower.close)
            startup.assert_called_once()
            follower._settled(follower.token, set(), set(), set(), True)
        self.assertEqual(order, ["layout", "tv", "tv"])
        self.assertEqual(self.editor().state()["active"], BOX)
        self.folder.joinpath("displays").rmdir()
        self.assertTrue(follower.event(b"configreloaded>>"))
        self.assertIsNone(follower.visit)

    def test_new_external_event_during_layout_defers_fit(self):
        self.save()
        self.lua("swap")
        self.folder.joinpath("displays").mkdir()
        with patch.object(Follower, "settle"):
            follower = Follower(self.folder, self.folder, self.request, lambda: True, None)
            self.addCleanup(follower.close)
        with patch.object(displays, "reconnect", lambda *_: follower.event(b"monitoraddedv2>>2,DP-2,TV")):
            follower._settled(follower.token, set(), set(), set(), True)
        self.assertIsNone(self.editor().state()["active"])

    def test_stale_or_disallowed_restore(self):
        self.save()
        self.lua("swap")
        self.calls.clear()
        tv.reconnect(self.request, self.folder, lambda: False)
        self.assertFalse(self.calls)
        tv.reconnect(self.request, self.folder, lambda: not self.calls)
        self.assertIn('"undo"', self.calls[-1])
        self.assertIsNone(self.editor().state()["active"])
        self.row["serial"] = "replacement"
        tv.reconnect(self.request, self.folder, lambda: True)
        self.assertIsNone(self.editor().state()["active"])

    def test_disconnect_and_bad_input(self):
        e = self.editor()
        self.assertRaises(ValueError, e.handle, dict(op="try", token=e.idle, rect=dict(BOX, x=True)))
        self.assertFalse(self.calls)
        e = self.start()
        with patch.object(displays, "send"), \
                patch("select.select", return_value=([sys.stdin], [], [])), patch("sys.stdin.readline", return_value=""):
            displays.serve(e, object(), None)
        self.assertIsNone(self.editor().state()["active"])

    def test_lost_reply_after_try(self):
        def request(cmd):
            result = self.request(cmd)
            if cmd.startswith("/repl "):
                raise OSError("lost reply")
            return result
        editor = tv.Controller(request, self.folder, PORT)
        with self.assertRaises(OSError):
            editor.handle(dict(op="try", token=editor.idle, rect=BOX))
        self.assertFalse(editor.ticket)
        self.assertIsNone(self.editor().state()["active"])
        self.assertFalse(editor.profiles.folder.exists())

    def test_generation_changes_between_read_and_lua(self):
        e = self.editor()
        self.lua("swap")
        self.assertRaises(Refused, e.begin, BOX)
        self.assertIsNone(self.editor().state()["active"])
        self.assertFalse(e.profiles.folder.exists())

    def test_storage_warning_after_confirmed_change(self):
        e = self.start()
        with patch.object(e.profiles, "keep", side_effect=OSError()):
            self.assertIn("couldn’t be updated", e.keep())
        self.assertTrue(e.state()["kept"])
        self.assertEqual(e.state()["active"], BOX)
        self.assertIsNone(e.state()["offer"])

    def test_reconnect_rechecks_profile_and_does_not_rewrite_it(self):
        self.save()
        self.lua("swap")
        record, = (self.folder / "tv-fits").iterdir()
        inode = record.stat().st_ino
        tv.reconnect(self.request, self.folder, lambda: True)
        self.assertEqual(self.editor().state()["active"], BOX)
        self.assertEqual(record.stat().st_ino, inode)
        self.lua("swap")
        def request(cmd):
            result = self.request(cmd)
            if '"try"' in cmd:
                record.unlink()
            return result
        tv.reconnect(request, self.folder, lambda: True)
        self.assertIsNone(self.editor().state()["active"])

    def test_unsupported_halfpipe(self):
        for cap in (None, {"version": 2}):
            with self.assertRaises(Refused):
                tv.Controller(lambda _: json.dumps([dict(self.row, tvFit=cap)]), self.folder, PORT)
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()

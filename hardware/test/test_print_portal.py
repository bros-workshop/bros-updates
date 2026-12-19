"""Printing once, only for the selected queue and app."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import sys
import tempfile
import unittest
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.lib import print_preference as preference
from hardware.lib import print_document, print_portal as portal, print_window as view


class PrintTests(unittest.TestCase):
    def test_install_and_removal_preserve_other_portal_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "xdg-desktop-portal"
            folder.mkdir()
            path = folder / "hyprland-portals.conf"
            generic = folder / "portals.conf"
            base = b"[preferred]\ndefault=custom\norg.freedesktop.impl.portal.FileChooser=other"
            generic.write_bytes(base)
            preference.update(folder, False)
            preference.update(folder, False)
            self.assertEqual(path.read_bytes().count(preference.RULE), 1)
            self.assertTrue(path.read_bytes().endswith(base.split(b"\n", 1)[1]))
            preference.update(folder, True)
            self.assertFalse(path.exists())
            self.assertEqual(generic.read_bytes(), base)
            path.write_bytes(base)
            preference.update(folder, False)
            path.write_bytes(path.read_bytes() + b"\n# later edit")
            preference.update(folder, True)
            self.assertEqual(path.read_bytes(), base + b"\n# later edit")
            custom = base + b"\norg.freedesktop.impl.portal.Print=none\n"
            path.write_bytes(custom)
            preference.update(folder, False)
            preference.update(folder, True)
            self.assertEqual(path.read_bytes(), custom)

    def test_ranges_are_zero_based_and_never_overlap(self):
        self.assertEqual(view.ranges("1–3, 5"), "0-2,4-4")
        for bad in ("0", "2-1", "1,1", "1-5,4", "2,", "two"):
            with self.assertRaises(ValueError):
                view.ranges(bad)

    def test_caller_cannot_change_preview_after_handoff(self):
        fd = os.memfd_create("source")
        self.addCleanup(os.close, fd)
        os.write(fd, b"%PDF-first")
        snapshot = print_document.snapshot(os.dup(fd))
        self.addCleanup(os.close, snapshot)
        os.pwrite(fd, b"%PDF-other", 0)
        self.assertEqual(os.pread(snapshot, 10, 0), b"%PDF-first")
        with self.assertRaises(OSError):
            os.write(snapshot, b"change")

    def test_token_bound_to_app_and_connection_until_cancel(self):
        backend = portal.Portal.__new__(portal.Portal)
        backend.loop = Mock()
        backend.owner = (":1.1", ":1.2", "app")
        backend.bus = Mock()
        backend.idle = None
        backend.trusted = lambda sender: sender == ":1.1"
        backend.window = Mock(delivered=False)
        backend.token = 123

        def request(app="app", client="1_2", token=123):
            args, call = Mock(), Mock()
            args.unpack.return_value = (portal.ROOT + "/request/" + client + "/req", app,
                                        "", "private", 0, {"token": token})
            backend.receive(backend.bus, ":1.1", "", "", "Print", args, call)
            return call

        for call in (request(app="other"), request(client="1_3"), request(token=999)):
            self.assertEqual(call.return_value.call_args.args[0].unpack()[0], 2)
        fd = os.memfd_create("document")
        with patch.object(portal.threading, "Thread") as worker:
            valid = request()
            self.assertIsNone(backend.token)
            self.assertEqual(request().return_value.call_args.args[0].unpack()[0], 2)
            worker.return_value.start.assert_called_once()
            backend.received(fd)
            backend.window.preview.assert_called_once_with(fd)
        backend.close(None, ":1.1", "", "", "", None, Mock())
        self.assertEqual(valid.return_value.call_args.args[0].unpack()[0], 1)
        with self.assertRaises(OSError):
            os.fstat(fd)
        backend.loop.quit.assert_called_once()

    def test_oversize_refusal_keeps_cancel_and_discards_descriptor(self):
        fd = os.memfd_create("too-large")
        os.ftruncate(fd, print_document.LIMIT + 1)
        backend = portal.Portal.__new__(portal.Portal)
        backend.window = Mock()
        with patch.object(portal.GLib, "idle_add", side_effect=lambda fn, *a: fn(*a)):
            backend.copy(fd)
        backend.window.preview.assert_not_called()
        self.assertIn("too big", backend.window.refused.call_args.args[0])
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_slow_app_does_not_expire_between_settings_and_pdf(self):
        backend = portal.Portal.__new__(portal.Portal)
        backend.bus = Mock()
        backend.pending = Mock()
        backend.idle = None
        with patch.object(portal.GLib, "timeout_add_seconds") as schedule:
            backend.prepare({}, portal.V("a{sv}", {}))
            schedule.assert_not_called()
        self.assertTrue(backend.token)
        self.assertIsNone(backend.pending)

    def dialog(self):
        q = SimpleNamespace(state="Ready", reason="", accepting=True)
        current = SimpleNamespace(identity=("q", "device"), changed=2, view=q)
        dialog = Mock(sent=False, busy=False, fd=9, saved=None, choices={}, image=None,
                      lock=threading.Lock(), attrs={"document-format-supported": ["application/pdf"]},
                      pin=SimpleNamespace(identity=current.identity, changed=1))
        dialog.name = "Office"
        dialog.desk.observe.return_value._reading = current
        dialog.desk._connection.printFile.return_value = 8
        dialog.check.return_value = True
        dialog.copies.get_value_as_int.return_value = 2
        return dialog, current

    @patch.object(view.GLib, "timeout_add")
    def test_paper_loaded_and_changed_timestamp_do_not_block_the_job(self, timer):
        dialog, reading = self.dialog()
        reading.view.reason = "Out of paper"
        view.Window.status(dialog, reading)
        self.assertIn("wait", dialog.help.set_text.call_args.args[0])
        reading.view.reason = ""
        view.Window.status(dialog, reading)
        dialog.state.set_text.assert_called_with("Ready")
        dialog.help.set_text.assert_called_with("")
        view.Window.send(dialog)
        view.Window.send(dialog)
        dialog.desk._connection.printFile.assert_called_once_with(
            "Office", "/proc/self/fd/9", "Document", {"copies": "2"})

    @patch.object(view.GLib, "timeout_add")
    def test_no_submit_until_same_printer_accepts_again(self, timer):
        dialog, reading = self.dialog()
        reading.identity = ("q", "other")
        view.Window.send(dialog)
        self.assertIn("Nothing sent", dialog.message.call_args.args[0])
        reading.identity = dialog.pin.identity
        reading.view.accepting = False
        view.Window.send(dialog)
        dialog.desk._connection.printFile.assert_not_called()
        self.assertFalse(dialog.sent)
        reading.view.accepting = True
        view.Window.send(dialog)
        view.Window.send(dialog)
        dialog.desk._connection.printFile.assert_called_once()

    @patch.object(view, "button")
    def test_lost_spooler_reply_cannot_be_retried(self, button):
        dialog, _ = self.dialog()
        dialog.actions.get_children.return_value = []
        dialog.desk._connection.printFile.side_effect = OSError
        view.Window.send(dialog)
        view.Window.send(dialog)
        dialog.desk._connection.printFile.assert_called_once()
        self.assertIn("Hardware", dialog.message.call_args.args[0])

    def test_printer_arriving_does_not_switch_an_existing_choice(self):
        dialog = Mock(sent=False, failed=False, busy=False, preparing=True, names=(), saved=None)
        dialog.name = None
        dialog.closed.is_set.return_value = False
        view.Window.update_queue(dialog, None, (("Office",), None))
        dialog.printers.set_active_id.assert_called_once_with("Office")
        dialog.name = "Office"
        view.Window.update_queue(dialog, None, (("Office", "Other"), "Other"))
        dialog.printers.set_active_id.assert_called_once_with("Office")


if __name__ == "__main__":
    unittest.main()

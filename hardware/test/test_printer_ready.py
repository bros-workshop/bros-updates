"""Only attached printers on an unlocked seat can create a private queue."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.lib import printer_ready as ready, print_discovery, print_pack, print_queue, printer_setup, printing
from hardware.test.test_printer_setup import FakeCups, INFO

USB = "ipp://127.0.0.1:60001/ipp/print"


class Attached(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.links = self.root / "links"
        self.links.mkdir()
        self.cups = FakeCups()
        self.cups.getDefault = lambda: None
        self.cups.getPrinterAttributes = lambda *a, **kw: INFO
        self.desk = Mock(return_value=printing.PrintDesk(self.cups))
        self.seat = Mock(return_value=True, path="/session/1")
        self.show = Mock(return_value=True)
        self.link = self.links / "ipp-1-2"
        self.link.symlink_to("../bus/usb/001/002")
        self.patch(print_discovery, "_usb", return_value=[USB])
        self.patch(print_discovery.print_network, "current", side_effect=AssertionError("USB cannot scan Wi-Fi"))
        self.patch(print_discovery, "_configure", side_effect=self.add)
        self.patch(printer_setup, "_default")
        factory = printer_setup.PrinterSetup
        self.patch(printer_setup, "PrinterSetup", side_effect=lambda api, **kw:
                   factory(api, probe=lambda uri: INFO, **kw))

    def patch(self, owner, name, **kw):
        handle = patch.object(owner, name, **kw)
        self.addCleanup(handle.stop)
        return handle.start()

    def add(self, api, name, uri, moving, attrs):
        self.assertFalse(moving)
        self.cups.add(name, "bros" + uri)

    def event(self):
        ready.run(self.links, self.root, self.root / "seen", lambda: self.seat, self.desk, self.show, settle=lambda _: None)

    def test_sign_in_or_attach_then_reconnect_has_one_queue_and_notice(self):
        self.event()
        self.event()
        self.desk.assert_called_once()
        self.link.unlink()
        self.event()
        self.link.symlink_to("../bus/usb/001/005")
        self.event()
        self.assertEqual(len(self.cups.calls), 1)
        self.assertEqual(len(self.cups.rows), 1)
        self.show.assert_called_once_with("Workshop", True)

    def test_a_printer_from_before_the_engine_moves_once_when_it_is_announced_again(self):
        self.event()
        self.cups.described = '*cupsFilter2: "image/pwg-raster image/pwg-raster 0 -"'
        moves = []

        def move(api, name, uri, moving, attrs):
            moves.append((uri, moving))
            self.cups.described = print_queue.LAID_OUT
        self.patch(print_queue, "ENGINE", new=Path(__file__))
        print_discovery._configure.side_effect = move
        for _ in range(3):  # Soft Reset, sign-in or a kernel event touches the same link again.
            os.utime(self.link, follow_symlinks=False)
            self.event()
        self.assertEqual(moves, [(USB, True)])
        self.assertEqual(len(self.cups.rows), 1)
        self.show.assert_called_once_with("Workshop", True)

    def test_lock_during_discovery_defers_the_write(self):
        def locked(uri):
            self.seat.return_value = False
            return INFO

        factory = printer_setup.PrinterSetup.side_effect
        wizard = factory(self.cups)
        wizard._probe = locked
        printer_setup.PrinterSetup.side_effect = lambda *a, **kw: wizard
        self.event()
        self.assertFalse(self.cups.calls)
        self.show.assert_not_called()
        self.seat.return_value = True
        printer_setup.PrinterSetup.side_effect = factory
        self.event()
        self.assertEqual(len(self.cups.calls), 1)

    def test_late_bridge_event_finishes_the_pending_attachment(self):
        print_discovery._usb.return_value = []
        self.event()
        self.assertFalse(self.cups.calls)
        print_discovery._usb.return_value = [USB]
        self.event()
        self.assertEqual(len(self.cups.calls), 1)
        self.show.assert_called_once_with("Workshop", True)

    def test_a_printer_that_misses_a_question_is_asked_again(self):
        factory = printer_setup.PrinterSetup.side_effect
        answers = iter([INFO, printer_setup.PrintError("No answer"), INFO, INFO])  # Found, silent, then fine.

        def probe(uri):
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer

        def wizard(*a, **kw):
            made = factory(*a, **kw)
            made._probe = probe
            return made
        printer_setup.PrinterSetup.side_effect = wizard
        self.event()
        self.assertEqual(len(self.cups.calls), 1)
        self.show.assert_called_once_with("Workshop", True)

    def test_manual_queue_untouched(self):
        self.cups.rows["Personal"] = {"device-uri": USB, "printer-is-shared": True}
        self.event()
        self.assertFalse(self.cups.calls)
        self.show.assert_not_called()
        printer_setup._default.assert_not_called()

    def test_wait_for_unlock_and_skip_empty_session(self):
        self.seat.return_value = False
        self.event()
        self.desk.assert_not_called()
        self.seat.return_value = True
        self.event()
        self.assertEqual(len(self.cups.calls), 1)
        self.link.unlink()
        self.seat.reset_mock()
        self.event()
        self.seat.assert_not_called()
        self.desk.assert_called_once()

    def test_unmatched_usb_offers_setup_once_without_installing(self):
        self.link.unlink()
        (self.links / "usb-1-2").symlink_to("../bus/usb/001/003")
        print_discovery._usb.return_value = []
        self.cups.getDevices = lambda **kw: {"usb://Example/Desk": {"device-info": "Desk"}}
        connect = print_pack.connect
        self.patch(print_pack, "connect", side_effect=lambda api, active, report, fallback:
                   connect(api, active, self.root, report=report, fallback=fallback))
        self.event()
        self.event()
        self.assertFalse(self.cups.calls)
        self.show.assert_called_once_with("Desk", False)


if __name__ == "__main__":
    unittest.main()

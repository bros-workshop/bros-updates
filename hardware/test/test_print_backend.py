"""Only a positively identified printer can receive an automatic first attempt."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.pin import print_backend as backend
from hardware.lib.print_discovery import key


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker = Path(tmp.name) / "attempt"
        uid = "aa" * 16
        self.identity = key(uid)
        self.ready = {"printer-uuid": uid, "printer-is-accepting-jobs": True}
        self.send = Mock(return_value=backend.OK)

    def attempt(self, result):
        return backend.deliver(self.marker, self.identity, lambda: result, self.send)

    def test_sleep_changed_device_paper_then_wake(self):
        for attrs in (None, self.ready | {"printer-uuid": "bb" * 16},
                      self.ready | {"printer-state-reasons": ["media-empty-error"]}):
            self.assertEqual(self.attempt(attrs), backend.RETRY)
            self.assertFalse(self.marker.exists())
        self.send.assert_not_called()
        self.assertEqual(self.attempt(self.ready), backend.OK)
        self.send.assert_called_once()

    def test_loss_during_print_holds_next_attempt(self):
        self.send.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            self.attempt(self.ready)
        self.assertEqual(self.attempt(self.ready), backend.HOLD)
        self.send.assert_called_once()

    def test_backend_error_holds_only_the_job(self):
        for code in (1, 4, 6, -9):
            self.send.return_value = code
            self.assertEqual(self.attempt(self.ready), backend.HOLD)


class Notices(unittest.TestCase):
    def test_one_notice_per_fault_clears_and_returns(self):
        from hardware.lib.print_notices import Alerts
        show = Mock(return_value=7)
        close = Mock()
        state = Alerts(show, close)
        for _ in range(3):
            state.update({"private": "Out of paper"})
        show.assert_called_once()
        self.assertNotIn("private", str(show.call_args))
        state.update({})
        close.assert_called_once_with(7)
        state.update({"private": "Out of paper"})
        self.assertEqual(show.call_count, 2)
        state.dismissed(7)
        state.update({"private": "Out of paper"})
        self.assertEqual(show.call_count, 2)


class DocumentDetails(unittest.TestCase):
    def test_private_view_only(self):
        from hardware.lib.ui_printing import _Connection
        api = Mock()
        api.getJobs.return_value = {8: {"job-state": 3, "job-name": "/secret/Field trip form",
                                       "job-impressions": 3, "time-at-creation": 1780851720},
                                    9: {"job-state": 9, "job-name": "Finished"}}
        owner = _Connection(api, lambda: True, display=True)
        result = owner.getJobs(which_jobs="not-completed", my_jobs=True, requested_attributes=["job-state"])
        self.assertNotIn("job-name", result[8])
        self.assertEqual(owner.documents[8]["title"], "Field trip form")
        self.assertIn("3 pages", owner.documents[8]["info"])
        self.assertNotIn(9, owner.documents)
        self.assertTrue(api.getJobs.call_args.kwargs["my_jobs"])


class Plugged(unittest.TestCase):
    def test_a_printer_keeps_its_link_after_bind(self):
        """udev drops a link that only "add" names, and automatic setup never sees the printer."""
        source = Path(backend.__file__).with_name("printing.py").read_text()
        rules = re.findall(r'ACTION\S+(?=.*SYMLINK\+="bros-printers/)', source)
        self.assertEqual(rules, ['ACTION!="remove",'] * 3)

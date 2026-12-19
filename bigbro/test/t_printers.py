"""tools/testguard run python3 -IB bigbro/test/t_printers.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from hardware.lib import print_status, printing
from hardware.test.test_printing import Scheduler
import printers
import words as w


class Local(Scheduler):
    def __init__(self):
        super().__init__()
        self.names = ["Workshop"]
        self.selected = "Workshop"
        self.missing = set()
        self.jobs[8]["job-name"] = "private-title"

    def getDefault(self):
        return self.selected

    def getPrinters(self):
        return {n: {"device-uri": "private-uri"} for n in self.names}

    def getPrinterAttributes(self, name, *, requested_attributes):
        if name in self.missing:
            raise RuntimeError("private-error")
        return super().getPrinterAttributes("Workshop", requested_attributes=requested_attributes)


class Printers(SessionCase):
    def setUp(self):
        super().setUp()
        self.api = Local()
        self.desk = printing.PrintDesk(self.api)
        fake = patch.object(printers, "read", lambda: print_status.collect(self.desk))
        fake.start()
        self.addCleanup(fake.stop)

    def tearDown(self):
        self.assertEqual(self.api.writes, [])

    def test_plain_complaint_reason_and_real_queue_recheck(self):
        view = self.ask("The printer won't print")
        self.assertEqual(view["ability"], "printer.status")
        self.assertEqual(view["title"], "Out of paper")
        self.assertIn("Refill", view["body"])
        self.assertIn("Workshop", view["spoken"])
        self.assertNotIn("review", view)
        self.api.attrs["printer-state-reasons"] = []
        checked = self.pick(view, w.RETRY)
        self.assertEqual((checked["eyebrow"], checked["title"]), ("Workshop", w.QUEUE_READY))
        self.assertNotIn("online", checked["written"])
        self.api.attrs["printer-state"] = 5
        paused = self.ask("Is my printer ready?")
        self.assertIn(w.QUEUE_STOPPED, paused["written"])
        self.api.attrs.update({"printer-state": 3, "printer-is-accepting-jobs": False})
        self.assertIn(w.QUEUE_CLOSED, self.ask("Why isn't my printer working?")["written"])

    def test_my_pending_jobs_only_and_no_document_names(self):
        snapshot = print_status.collect(self.desk)
        self.assertEqual(snapshot["queues"][0]["jobs"], [dict(number=8, state="HELD", reason="On hold")])
        held = self.ask("What happened to my print job?")
        self.assertIn("Job 8", held["title"])
        self.assertIn("On hold", held["title"])
        self.assertIn(w.PRINT_TIPS["Out of paper"], held["body"])
        for token in ("private", "secret", "host-specific", "item-8", "Upstairs", "ipp:", "q1"):
            self.assertNotIn(token, repr((snapshot, held)))
        self.api.jobs.clear()
        info = self.ask("My printer is not printing")
        empty = self.pick(info, w.PRINT_JOBS)
        self.assertEqual(empty["title"], w.PRINT_NO_JOB)
        self.assertIn("tray", empty["body"])
        self.assertNotIn("completed", empty["written"])

    def test_default_matching_and_alternatives(self):
        self.api.names.append("Upstairs")
        self.api.selected = "Upstairs"
        answer = self.ask("Which printer will this document go to?")
        self.assertIn("Upstairs", answer["title"])
        self.assertIn("Workshop", answer["detail"])
        self.assertIn(w.OPEN_HARDWARE, answer["written"])
        self.api.selected = None
        self.assertEqual(self.pick(answer, w.RETRY)["title"], w.PRINT_NO_DEFAULT)
        self.api.selected = "gone"
        self.assertEqual(self.ask("What is the default printer?")["title"], w.PRINT_DEFAULT_UNKNOWN)
        self.api.selected = "private/uri"
        self.assertEqual(self.ask("Which printer is the default?")["title"], w.PRINT_DEFAULT_UNKNOWN)

    def test_no_queues_partial_and_lost_service(self):
        self.api.names = []
        self.assertEqual(self.ask("My printer won't print")["title"], w.PRINT_NONE)
        self.api.names = ["Workshop", "Upstairs"]
        self.api.missing = {"Upstairs"}
        info = self.ask("What happened to my print job?")
        self.assertIn(w.PRINT_PARTIAL, info["body"])
        self.assertNotIn("private-error", str(info))
        self.api.missing.add("Workshop")
        self.assertEqual(self.ask("What happened to my print job?")["title"], w.PRINT_UNKNOWN)
        with patch.object(printers, "read", return_value=None):
            self.assertEqual(self.ask("Printer")["title"], w.PRINT_OFFLINE)

    def test_pressing_check_rechecks_and_no_verb_ever_writes(self):
        self.api.names.append("Upstairs")
        info = self.ask("Show my print jobs")
        self.assertEqual(info["title"], w.PRINT_COUNT.format(number=2))
        self.assertIn("Upstairs", info["detail"])
        self.assertIn("Workshop", info["detail"])
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected call")):
            for text in ("Cancel the print job", "Print a test page", "Resume my printer",
                         "Delete the print job", "Why won't my Wi-Fi printer print?"):
                self.assertNotIn("review", self.ask(text))
            self.assertEqual(self.ask("Do not print")["title"], w.LEAVE)

    def test_scheduler_connection_is_always_the_local_socket(self):
        binding = Mock()
        binding.Connection.return_value = self.api
        with patch.object(printing, "cups", binding), patch.object(printing.Path, "is_socket", return_value=True):
            report = print_status.collect(printing.PrintDesk.local())
        self.assertTrue(report["queues"])
        binding.Connection.assert_called_once_with(host="/run/cups/cups.sock")


class Isolation(unittest.TestCase):
    def test_guard_blocks_live_calls_on_both_sides(self):
        with patch.object(subprocess, "run", side_effect=AssertionError("no owner access")):
            self.assertIsNone(printers.read())
        reply = subprocess.run([sys.executable, "-IB", str(printers.READER)],
                               capture_output=True, text=True, timeout=3)
        self.assertEqual((reply.returncode, reply.stdout, reply.stderr), (1, "", ""))


if __name__ == "__main__":
    unittest.main()

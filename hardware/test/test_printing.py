"""Print controls without a daemon or attached printer."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import printing
from lib.printing import Changed, PrintDesk, PrintError, Request, State


class Scheduler:
    def __init__(self):
        self.attrs = {
            "device-uri": "ipp://office.invalid/secret-printer",
            "printer-uuid": "q1", "printer-config-change-time": 18, "printer-state": 3,
            "printer-is-shared": True, "printer-is-accepting-jobs": True,
            "operations-supported": [2, 8, 12, 13, 16, 17],
            "document-format-supported": ["application/pdf"],
            "printer-state-reasons": ["media-empty-warning", "host-specific-data"],
        }
        self.jobs = {8: self.item(8), 14: self.item(14, "Upstairs")}
        self.writes = []
        self.respond = True
        self.purge = False
        self.error = None

    @staticmethod
    def item(n, name="Workshop", state=4):
        return {"job-id": n, "job-state": state, "job-printer-uri": "ipp://localhost/printers/"+name,
                "job-uuid": f"item-{n}", "job-state-reasons": "job-hold-until-specified"}

    def getPrinters(self):
        return {"Workshop": {"device-uri": "private"}, "../": {}, "invalid?x": {}}

    def getPrinterAttributes(self, name, *, requested_attributes):
        assert name == "Workshop" and set(requested_attributes) <= set(self.attrs)|{"printer-uuid"}
        return dict(self.attrs)

    @staticmethod
    def allowed(fields):
        assert set(fields) == {"job-id", "job-printer-uri", "job-state", "job-state-reasons", "job-uuid"}

    def getJobs(self, *, which_jobs, my_jobs, requested_attributes):
        assert my_jobs is True and which_jobs=="not-completed"
        self.allowed(requested_attributes)
        return {n:dict(value) for n,value in self.jobs.items() if value["job-state"]<7}

    def getJobAttributes(self, number, *, requested_attributes):
        self.allowed(requested_attributes)
        if self.purge:
            raise RuntimeError("secret title missing")
        return dict(self.jobs[number])

    def record(self, verb, target):
        self.writes.append((verb, target))
        if self.error:
            raise self.error
        return self.respond

    def setJobHoldUntil(self, number, how):
        if self.record(how, number):
            self.jobs[number]["job-state"] = 4 if how == "indefinite" else 3

    def cancelJob(self, number):
        if self.record("cancel", number):
            self.jobs[number]["job-state"] = 7

    def disablePrinter(self, name):
        if self.record("pause", name):
            self.attrs["printer-state"] = 5

    def enablePrinter(self, name):
        if self.record("resume", name):
            self.attrs["printer-state"] = 3

    def printFile(self, name, path, title, opts):
        assert path == "/usr/share/cups/data/default-testpage.pdf" and opts == {}
        self.record("test", name)
        self.jobs[15] = self.item(15, state=5)
        return 15


class PrintBench(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.api = Scheduler()
        self.desk = PrintDesk(self.api, clock=lambda:self.now)
        self.q = "Workshop"
        self.press = Request(self.q, "release", 8)

    def confirm(self, op, n=None):
        return self.desk.confirm(self.desk.preview(Request(self.q, op, n)).token)

    def test_read_is_quiet_and_scoped(self):
        self.assertEqual(self.desk.names(), (self.q,))
        q = self.desk.read(self.q)
        self.assertEqual(q.reason, "Out of paper")
        self.assertEqual([j.number for j in q.jobs], [8])
        self.assertEqual(q.jobs[0].actions, ("release","cancel"))
        self.assertNotIn("host-specific", repr(q))
        self.assertNotIn("secret", repr(q))
        self.assertEqual(self.api.writes, [])

    def test_no_general_commands_or_guessed_payload(self):
        for action, job in (("release",14), ("release",None), ("cancel",False),
                            ("resume",None), ("reprint",8), ("hold",8), ("pause",8),
                            ("print-file",None), ("purge",None)):
            with self.subTest(action=action, job=job), self.assertRaises(Changed):
                self.confirm(action, job)
        self.assertEqual(self.api.writes, [])

    def test_cannot_cross_queues(self):
        for target in ("Workshop", "ipp://demo/classes/Workshop", "ipp://demo/printers/Workshop%2F..",
                       "https://demo/printers/Workshop", "ipp://demo/printers/Workshop?x", None):
            self.api.jobs[8]["job-printer-uri"] = target
            with self.assertRaises(Changed):
                self.desk.preview(self.press)
        self.assertFalse(self.api.writes)

    def test_unknown_identity_and_capabilities(self):
        self.api.attrs["operations-supported"] = [16,8]
        self.assertEqual(self.desk.read(self.q).job(8).actions, ("cancel",))
        self.api.attrs.pop("printer-uuid")
        view = self.desk.read(self.q)
        self.assertFalse(view.actions)
        self.assertFalse(view.job(8).actions)
        with self.assertRaises(Changed):
            self.confirm("cancel",8)

    def test_pycups_supplies_the_job_number_as_the_mapping_key(self):
        self.api.jobs[8].pop("job-id")
        self.assertEqual(self.desk.read(self.q).job(8).actions, ("release", "cancel"))
        self.assertTrue(self.confirm("release", 8).verified)

    def test_number_without_stable_identity_only_reports_status(self):
        self.api.jobs[8].pop("job-uuid")
        view = self.desk.read(self.q)
        self.assertEqual(view.job(8).state, State.HELD)
        self.assertEqual(view.job(8).actions, ())
        with self.assertRaises(Changed):
            self.confirm("cancel", 8)
        self.assertFalse(self.api.writes)

    def test_malformed_queue_state_or_job_id_does_not_grant_controls(self):
        for code in ("3", 3.0, [3], None):
            self.api.attrs["printer-state"] = code
            self.assertEqual(self.desk.read(self.q).actions, ())
        self.api.attrs["printer-state"] = 3
        for n in (None, "8", 8.0, 7):
            self.api.jobs[8]["job-id"] = n
            self.assertIsNone(self.desk.read(self.q).job(8))
        self.assertFalse(self.api.writes)

    def test_queue_pause_survives_single_release(self):
        r = self.desk.preview(Request(self.q,"pause"))
        self.assertTrue(r.all_jobs and r.shared)
        self.assertEqual([], self.api.writes)
        self.assertTrue(self.desk.confirm(r.token).verified)
        r = self.desk.preview(self.press)
        self.assertFalse(r.all_jobs)
        result = self.desk.confirm(r.token)
        self.assertTrue(result.verified)
        self.assertEqual(result.queue.state, "Stopped")
        self.assertEqual(result.queue.job(8).state, State.WAITING)
        self.assertTrue(self.confirm("hold",8).verified)
        self.assertTrue(self.confirm("resume").verified)
        self.assertTrue(self.confirm("cancel",8).verified)
        self.assertEqual(self.api.writes,[("pause",self.q),("no-hold",8),("indefinite",8),
                                           ("resume",self.q),("cancel",8)])

    def test_new_confirmation_after_change(self):
        for key, replacement in (("printer-uuid","new"), ("printer-config-change-time",25),
                                  ("printer-is-shared",False), ("operations-supported", [])):
            old = self.api.attrs[key]
            token = self.desk.preview(self.press).token
            self.api.attrs[key] = replacement
            with self.assertRaises(Changed):
                self.desk.confirm(token)
            self.api.attrs[key] = old
        for key, replacement in (("job-uuid","new"), ("job-state",3)):
            old = self.api.jobs[8][key]
            token = self.desk.preview(self.press).token
            self.api.jobs[8][key] = replacement
            with self.assertRaises(Changed):
                self.desk.confirm(token)
            self.api.jobs[8][key] = old
        self.assertFalse(self.api.writes)

    def test_selection_pins_job_before_preview_even_if_number_and_view_match(self):
        observed = self.desk.observe(self.q)
        self.api.jobs[8]["job-uuid"] = "new-document"
        self.assertEqual(observed.view, self.desk.read(self.q))
        with self.assertRaises(Changed):
            self.desk.preview(self.press, observed=observed)
        self.assertFalse(self.api.writes)

    def test_queue_retarget_inside_one_timestamp_cancels_selection_and_receipt(self):
        before = self.desk.observe(self.q)
        approval = self.desk.preview(self.press, observed=before)
        self.assertNotIn("secret-printer", repr(self.desk._pending))
        self.assertNotIn("secret-printer", repr(before._reading))
        self.api.attrs["device-uri"] = "ipp://another.invalid/different"
        self.assertEqual(before.view, self.desk.read(self.q))
        with self.assertRaises(Changed):
            self.desk.confirm(approval.token)
        with self.assertRaises(Changed):
            self.desk.preview(self.press, observed=before)
        self.assertFalse(self.api.writes)

    def test_hold_requires_supported_release_and_known_destination_until_confirmed(self):
        self.api.jobs[8]["job-state"] = int(State.WAITING)
        request = Request(self.q, "hold", 8)
        for delta in ({"operations-supported": [8, 12]}, {"device-uri": ""}):
            with self.subTest(change=delta):
                seen = self.desk.observe(self.q)
                self.assertEqual(seen.view.job(8).actions, ("hold", "cancel"))
                token = self.desk.preview(request, observed=seen).token
                with patch.dict(self.api.attrs, delta):
                    self.assertEqual(self.desk.read(self.q).job(8).actions, ("cancel",))
                    with self.assertRaises(Changed):
                        self.desk.confirm(token)
                    with self.assertRaises(Changed):
                        self.desk.preview(request, observed=seen)
                self.assertFalse(self.api.writes)

    def test_unknown_destination_keeps_cancel_and_pause_but_never_sends_work(self):
        for missing in (None, "", 4, " ", "ipp://"):
            self.api.attrs["device-uri"] = missing
            self.api.attrs["printer-state"] = 3
            view = self.desk.read(self.q)
            self.assertEqual(view.actions, ("pause",))
            self.assertEqual(view.job(8).actions, ("cancel",))
            self.api.attrs["printer-state"] = 5
            self.assertFalse(self.desk.read(self.q).actions)
            for command, number in (("resume", None), ("release", 8), ("test", None)):
                with self.assertRaises(Changed):
                    self.confirm(command, number)
        self.assertFalse(self.api.writes)

    def test_scheduler_destination_changed_during_write_never_reports_success(self):
        submit = self.api.setJobHoldUntil

        def changed(job, value):
            submit(job, value)
            self.api.attrs["device-uri"] = "ipp://another.invalid/different"

        self.api.setJobHoldUntil = changed
        self.assertFalse(self.confirm("release", 8).verified)
        self.assertEqual(self.api.writes, [("no-hold", 8)])

    def test_same_name_queue_replacement_requires_new_selection(self):
        observed = self.desk.observe(self.q)
        self.api.attrs["printer-uuid"] = "replacement"
        self.assertEqual(observed.view, self.desk.read(self.q))
        for request in (Request(self.q, "pause"), self.press):
            with self.assertRaises(Changed):
                self.desk.preview(request, observed=observed)
        self.assertFalse(self.api.writes)

    def test_other_worker_and_unavailable_action_cannot_supply_a_selection(self):
        another = PrintDesk(self.api, clock=lambda: self.now)
        for stale in (another.observe(self.q), self.desk.read(self.q), "q1"):
            with self.assertRaises(Changed):
                self.desk.preview(self.press, observed=stale)
        self.api.attrs["operations-supported"] = []
        unavailable = self.desk.observe(self.q)
        self.api.attrs["operations-supported"] = [13]
        with self.assertRaises(Changed):
            self.desk.preview(self.press, observed=unavailable)
        self.assertFalse(self.api.writes)

    def test_stale_release_never_starts_a_paused_job_after_queue_resumes(self):
        self.api.attrs["printer-state"] = 5
        stopped = self.desk.observe(self.q)
        token = self.desk.preview(self.press, observed=stopped).token
        self.api.attrs["printer-state"] = 3
        with self.assertRaises(Changed):
            self.desk.confirm(token)
        with self.assertRaises(Changed):
            self.desk.preview(self.press, observed=stopped)
        self.assertFalse(self.api.writes)

    def test_new_selection_and_existing_direct_review_both_verify_one_job(self):
        observed = self.desk.observe(self.q)
        self.api.jobs[15] = self.api.item(15)
        result = self.desk.confirm(self.desk.preview(self.press, observed=observed).token)
        self.assertTrue(result.verified)
        self.assertEqual(result.queue.job(15).state, State.HELD)
        self.assertTrue(self.confirm("hold", 8).verified)
        self.assertEqual(self.api.writes, [("no-hold", 8), ("indefinite", 8)])

    def test_post_submit_permission_failure_is_not_a_refusal(self):
        for method in ("getJobs", "getPrinterAttributes"):
            for code in (403, 0x1000):
                with self.subTest(method=method, code=code):
                    api = Scheduler()
                    desk = PrintDesk(api)
                    receipt = desk.preview(self.press)
                    read = getattr(api, method)

                    def interrupted(*args, **kwargs):
                        if api.writes:
                            raise RuntimeError(code, "private title")
                        return read(*args, **kwargs)

                    with patch.object(api, method, interrupted):
                        with self.assertRaises(printing.Unverified) as result:
                            desk.confirm(receipt.token)
                        self.assertNotIn("private", str(result.exception))
                        with self.assertRaises(Changed):
                            desk.confirm(receipt.token)
                    self.assertEqual(api.writes, [("no-hold", 8)])
                    self.assertEqual(desk.read(self.q).job(8).state, State.WAITING)

    def test_authentication_is_typed_without_disclosing_backend_errors(self):
        for code, category in ((401, printing.Denied), (403, printing.Denied),
                               (0x403, printing.Denied), (0x1000, printing.AuthenticationCanceled)):
            self.api.error = RuntimeError(code, "private title")
            with self.assertRaises(PrintError) as denied:
                self.confirm("release", 8)
            self.assertIs(type(denied.exception), category)
            self.assertNotIn("private", str(denied.exception))

    def test_one_use_expiry_and_cancel(self):
        old = self.desk.preview(self.press)
        self.desk.discard()
        with self.assertRaises(Changed):self.desk.confirm(old.token)
        old = self.desk.preview(self.press)
        self.now += 30
        with self.assertRaises(Changed):self.desk.confirm(old.token)
        old = self.desk.preview(self.press)
        self.assertTrue(self.desk.confirm(old.token).verified)
        with self.assertRaises(Changed):self.desk.confirm(old.token)
        self.assertEqual(len(self.api.writes),1)

    def test_ambiguous_response_never_retried(self):
        self.api.respond = False
        self.assertFalse(self.confirm("release",8).verified)
        self.api.respond = self.api.purge = True
        self.assertFalse(self.confirm("cancel",8).verified)
        self.assertEqual(self.api.writes,[("no-hold",8),("cancel",8)])

    def test_permission_and_offline(self):
        for code,word in ((0x403, "permission"),(0x503, "verify")):
            self.api.error = RuntimeError(code, "private title")
            with self.assertRaisesRegex(PrintError,word) as caught:
                self.confirm("pause")
            self.assertNotIn("private",str(caught.exception))
        self.assertEqual(len(self.api.writes),2)

    @unittest.skipUnless(printing.cups, "pycups is optional")
    def test_native_policy_errors_are_safe(self):
        for error in (printing.cups.IPPError(0x403, "private"), printing.cups.IPPError(0x1000, "private"),
                      printing.cups.HTTPError(403)):
            self.api.error = error
            with self.assertRaisesRegex(PrintError, "permission") as caught:
                self.confirm("pause")
            self.assertNotIn("private", str(caught.exception))

    def test_explicit_test_page_only(self):
        with patch.object(Path, "is_file", return_value=False):
            with self.assertRaises(Changed):self.confirm("test")
        with patch.object(Path, "is_file", return_value=True):
            self.assertTrue(self.confirm("test").verified)
            self.api.attrs["printer-is-accepting-jobs"] = False
            with self.assertRaises(Changed):self.confirm("test")
        self.assertEqual(self.api.writes,[("test", self.q)])


if __name__ == "__main__":
    unittest.main()

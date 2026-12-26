"""Bro Signal's dialogs from the caller's side, with a stand-in for the dialog process (pipeup/test/standin_qs.py).

Covers accept, cancel, the card going away, failure to start, a hung start, a crash, a missing session or toolkit,
a foreign process at the socket, the terminal path, and the token's route: dialog -> pipe -> keyring stdin, never an
argv, an environment, a log or a file."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "report" / "lib"), str(ROOT / "report" / "bin"), str(ROOT / "pipeup" / "lib"),
                str(ROOT / "pipeup" / "test")]
import pipeup  # noqa: E402
import report_dialog  # noqa: E402
from standin import Session, digest  # noqa: E402

MACHINE = "023bb1e0-033e-4bf6-ab48-b20e85902df6"
TOKEN = "github_pat_" + "Zq7" * 27 + "x"


def load_bro_report():
    loader = importlib.machinery.SourceFileLoader("bro_report", str(ROOT / "report" / "bin" / "bro-report"))
    spec = importlib.util.spec_from_loader("bro_report", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class DialogTest(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.addCleanup(self.session.close)
        active = self.session.active()
        active.__enter__()
        self.addCleanup(active.__exit__, None, None, None)

    def assertTidy(self):
        self.assertEqual(self.session.leftovers(), [], "the private socket directory was left behind")

    # ------------------------------------------------------------------------------------------------ the asks
    def test_accept_returns_the_line(self):
        self.session.plan("accept", MACHINE + "\n")
        self.assertEqual(report_dialog.ask_machine_id(), MACHINE)
        seen = self.session.recorded()
        self.assertEqual(seen["request"]["kind"], "line")
        self.assertEqual(seen["request"]["source"], "Bro Signal")
        self.assertTrue(seen["request"]["mono"])
        self.assertEqual(seen["argv"][1:3], ["-p", str(ROOT / "pipeup" / "ui" / "shell.qml")])
        self.assertEqual(seen["core_limit"], [0, 0], "the dialog may hold a secret: no core dumps")
        self.assertEqual(seen["env"]["QS_DISABLE_CRASH_HANDLER"], "1")
        self.assertFalse(seen["socket_left"], "the socket must be unlinked once the dialog connects")
        self.assertTidy()

    def test_cancel_returns_none(self):
        self.session.plan("cancel")
        self.assertIsNone(report_dialog.ask_machine_id())
        self.assertTidy()

    def test_card_closed_without_answer_is_cancel(self):
        self.session.plan("vanish")
        self.assertIsNone(report_dialog.prompt_token("Paste the token."))
        self.assertTidy()

    def test_blank_accept_is_cancel(self):
        self.session.plan("accept", "   ")
        self.assertIsNone(report_dialog.ask_machine_id())

    def test_failure_to_start_is_a_clear_error(self):
        self.session.plan("fail")
        with self.assertRaises(pipeup.Unavailable) as caught:
            report_dialog.ask_machine_id()
        self.assertIn("could not open", str(caught.exception))
        self.assertIn("ui.log", str(caught.exception))
        self.assertTidy()

    def test_hung_start_does_not_hang_the_caller(self):
        self.session.plan("hang")
        started = time.monotonic()
        with patch.object(pipeup, "STARTUP_SECONDS", 1), self.assertRaises(pipeup.Unavailable) as caught:
            report_dialog.ask_machine_id()
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("did not open in time", str(caught.exception))
        self.assertTidy()

    def test_crash_is_an_error_not_a_cancel(self):
        self.session.plan("crash")
        with self.assertRaises(pipeup.Unavailable) as caught:
            report_dialog.prompt_token("Paste the token.")
        self.assertIn("stopped unexpectedly", str(caught.exception))

    def test_drawing_error_is_reported(self):
        self.session.plan("error")
        with self.assertRaises(pipeup.Unavailable) as caught:
            report_dialog.ask_machine_id()
        self.assertEqual(str(caught.exception), "The card could not be drawn here.")

    def test_no_wayland_session(self):
        self.session.plan("accept", MACHINE)
        del os.environ["WAYLAND_DISPLAY"]
        with self.assertRaises(pipeup.Unavailable) as caught:
            report_dialog.ask_machine_id()
        self.assertIn("no Wayland session", str(caught.exception))
        self.assertIsNone(self.session.recorded(), "no dialog process may start without a session")

    def test_toolkit_missing(self):
        self.session.plan("accept", MACHINE)
        os.environ["PATH"] = "/nonexistent"
        with self.assertRaises(pipeup.Unavailable) as caught:
            report_dialog.ask_machine_id()
        self.assertIn("not installed", str(caught.exception))

    def test_a_foreign_process_at_the_socket_is_refused(self):
        self.session.plan("impostor", MACHINE)
        self.assertEqual(report_dialog.ask_machine_id(), MACHINE)
        self.assertEqual(self.session.recorded()["impostor_received"], "0", "the impostor must get nothing")

    # ------------------------------------------------------------------------------------------------ the viewer
    def test_viewer_shows_the_command_output(self):
        self.session.plan("accept", "")
        with patch.object(report_dialog, "signal_output", return_value="Bro Signal report\n\nMachine ID: x"):
            self.assertEqual(report_dialog.open_dialog("preview"), 0)
        request = self.session.recorded()["request"]
        self.assertEqual((request["kind"], request["title"]), ("text", "Report preview"))
        self.assertEqual(request["text"], "Bro Signal report\n\nMachine ID: x\n")

    def test_show_asks_for_the_machine_then_reads_it(self):
        self.session.plan("accept", MACHINE)
        with patch.object(report_dialog, "signal_output", return_value="summary") as output:
            self.assertEqual(report_dialog.open_dialog("show"), 0)
        output.assert_called_once_with("show", MACHINE)

    def test_show_canceled_reads_nothing(self):
        self.session.plan("cancel")
        with patch.object(report_dialog, "signal_output") as output:
            self.assertEqual(report_dialog.open_dialog("show"), 0)
        output.assert_not_called()

    def test_viewer_unavailable_without_a_terminal_says_what_to_run(self):
        self.session.plan("fail")
        stderr = io.StringIO()
        with patch.object(report_dialog, "signal_output", return_value="text"), patch("sys.stderr", stderr), \
                patch("sys.stdout", io.StringIO()):
            self.assertEqual(report_dialog.open_dialog("preview"), 1)
        self.assertIn("Run bro signal preview in a terminal", stderr.getvalue())

    def test_viewer_unavailable_on_a_terminal_prints_the_text(self):
        self.session.plan("fail")
        stdout = io.StringIO()
        stdout.isatty = lambda: True
        with patch.object(report_dialog, "signal_output", return_value="the report"), patch("sys.stdout", stdout):
            self.assertEqual(report_dialog.open_dialog("preview"), 0)
        self.assertEqual(stdout.getvalue(), "the report\n")

    # ------------------------------------------------------------------------------------------------ the token
    def test_token_reaches_only_the_keyring(self):
        self.session.plan("accept", TOKEN)
        bro_report = load_bro_report()
        with patch("sys.stdout", io.StringIO()):
            self.assertEqual(bro_report.main(["connect", "--dialog"]), 0)
        keyring = json.loads(self.session.secret_tool_record.read_text())
        self.assertEqual(keyring["stdin_sha256"], digest(TOKEN), "the keyring must receive the token on stdin")

        dialog = self.session.recorded()
        self.assertEqual(dialog["request"]["kind"], "secret")
        children = self.session.children + [dialog, keyring]
        self.assertGreaterEqual(len(self.session.children), 2)   # the dialog and secret-tool at least
        for child in children:
            self.assertFalse(any(TOKEN in arg for arg in child["argv"]), f"token in argv of {child['argv'][0]}")
            self.assertFalse(any(TOKEN in f"{k}={v}" for k, v in child["env"].items()),
                             f"token in the environment of {child['argv'][0]}")
        self.assertNotIn(TOKEN, json.dumps(dialog["request"]))
        self.assertEqual(self.session.files_containing(TOKEN), [], "the token was written to a file")
        self.assertNotIn(TOKEN, json.dumps(dict(os.environ)))
        self.assertTidy()

    def test_token_dialog_unavailable_without_terminal_is_an_error(self):
        self.session.plan("fail")
        bro_report = load_bro_report()
        with patch("sys.stderr", io.StringIO()), self.assertRaises(ValueError) as caught:
            bro_report.main(["connect", "--dialog"])
        self.assertIn("Open a terminal and run bro signal connect", str(caught.exception))
        self.assertFalse(self.session.secret_tool_record.exists())

    def test_token_canceled_saves_nothing(self):
        self.session.plan("cancel")
        bro_report = load_bro_report()
        self.assertEqual(bro_report.main(["connect", "--dialog"]), 0)
        self.assertFalse(self.session.secret_tool_record.exists())


if __name__ == "__main__":
    unittest.main()

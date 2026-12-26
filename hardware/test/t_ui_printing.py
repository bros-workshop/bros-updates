"""The Hardware print page against a private scheduler and fake IPP owner."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "hardware"), str(ROOT / "hardware/test"), str(ROOT)]
from action_fixtures import LABELS, QUEUE, PrinterBench, Scheduler, Spool
from core.lib.product_names import NAMES
from lib import actions, inventory, printer_setup, printing, ui_inventory, ui_printing


class Fixture(ui_inventory.Page):
    def __init__(self, root):
        self.session = actions.Session()
        self.spool = Spool()

        trouble = os.environ.get("TROUBLE")
        self.spool.silent = trouble == "unverified"
        if trouble == "denied":
            self.spool.denied["release", 17] = 403
        self.held = os.environ.get("HELD_JOB") == "1"
        scheduler = Scheduler(self.spool, "a", display=self.held)
        self.lab = PrinterBench(scheduler)
        if self.held:
            # Keep the real scheduler hold (state 4) and display metadata path.
            # Only the interrupted-print scenario below supplies a retry marker.
            def describe():
                self.spool.jobs[17][1].update({"job-name": "Field trip form", "job-impressions": 3})
            describe()
            self.spool.after_write = describe
            scheduler = ui_printing._Connection(scheduler, lambda: self.session, display=True)
        desk = printing.PrintDesk(scheduler)
        setup = printer_setup.PrinterSetup(scheduler, browse=self.lab.browse, probe=self.lab.probe, add=self.lab.add)
        super().__init__(desk=lambda: desk, run=lambda *_: "", sys_root=root, udev=root, report=dict,
                         printers=lambda d: ui_printing.Printers(
                             d, lambda: self.session, setup=setup,
                             names=lambda kind, key: LABELS.get((kind, key), ui_printing.label(kind, key))))

    def request(self, message):
        # This review-only set includes disconnected equipment. Production
        # never manufactures a remembered dock without a verified dock owner.
        self.other = (
            inventory.Device("mouse", "mouse", "Travel mouse", "Detected", ("USB",), recent=True),
            inventory.Device("mic", "input", "Built-in microphone", "Default input", ("Muted", "55%"),
                             destination="mixer", built_in=True, active=True),
            inventory.Device("desk", "dock", "Desk dock", "Disconnected", attached=False),
            inventory.Device("wifi", "wifi", "Wi-Fi", "Connected", ("wlan0", "Studio"), destination="wifi"),
            inventory.Device("wired", "ethernet", "Ethernet", "No link"),
            inventory.Device("radio", "bluetooth", "Bluetooth", "Radio on", destination="bluetooth"),
        )
        result = super().request(message)
        for device in result["devices"]:
            if device["kind"] != "printer" or not device.get("queue"):
                continue
            for job in device["queue"]["jobs"]:
                if job["number"] == 17:
                    if not self.held:
                        job.update(title="Field trip form", info="3 pages, 1:02 AM", interrupted=job["state"] == "Held")
                    if job["state"] == "Waiting":
                        device.update(facts=["Out of paper"], attention=True)
                        device["queue"]["help"] = printing.HELP["Out of paper"]
        if os.environ.get("PROOF") and not self.held:
            result["devices"].append(dict(handle="hp", kind="printer", name="HP DeskJet 3700",
                state="Needs a driver", facts=["Connected by USB"], matches=1, attached=True,
                driver=dict(key="fixture", separate=False, remove=False)))
        return result


def serve():
    printing.TEST_PAGE = Path.cwd() / "test-page.pdf"
    printing.TEST_PAGE.touch()
    ui_inventory.serve(Fixture(Path.cwd() / "empty"), {k: NAMES[k] for k in ("devices", "system_controls")})


class PrintUI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.page = Fixture(self.root / "empty")
        self.addCleanup(self.page.close)
        self.state = self.page.read()["printing"]

    def pick(self, op):
        key = next(c["key"] for c in self.state["choices"] if c["op"] == "hardware." + op)
        self.state = self.page.request({"op": "select", "choice": key})["printing"]
        return self.state["review"]

    def confirm(self, review):
        self.state = self.page.request({"op": "accept", "review": review["key"]})["printing"]
        return self.state["status"]

    def test_scoped_actions(self):
        self.assertFalse(self.page.lab.calls)
        self.assertFalse(self.page.spool.calls)
        for private in ("private", "job-name", "job-uuid", "ipp://", '"job": 41'):
            self.assertNotIn(private, json.dumps(self.state))
        for operation in ("queue.pause", "job.release", "job.hold", "queue.resume", "job.cancel"):
            review = self.pick(operation)
            self.assertTrue(review["effect"]["shared"])
            self.assertEqual(review["effect"]["all_jobs"], operation.startswith("queue"))
            self.assertEqual(self.confirm(review), "verified")
            self.assertEqual(self.confirm(review), "changed")
        self.assertEqual(len(self.page.spool.calls), 5)
        self.assertEqual(self.page.spool.jobs[41][1]["job-state"], 4)

    def test_local_write_guard(self):
        self.assertIsNone(ui_printing.label("service", "private-name.local"))
        self.assertIsNone(ui_printing.label("service", "192.168.1.2"))
        scheduler = Scheduler(self.page.spool, "a")
        wrapped = ui_printing._Connection(scheduler, lambda: self.page.session)
        desk = printing.PrintDesk(wrapped)
        review = desk.preview(printing.Request(QUEUE, "pause"), observed=desk.observe(QUEUE))
        self.page.session = None
        with self.assertRaises(printing.Changed):
            desk.confirm(review.token)
        self.assertFalse(self.page.spool.calls)
        self.page.session = actions.Session()
        with patch.object(ui_printing, "Seat", return_value=lambda: self.page.session), \
                patch.object(shutil, "which", return_value=None):
            # The local page requests display details. The action protocol never sees them.
            display = Scheduler(self.page.spool, "a", display=True)
            owner = ui_printing.local(printing.PrintDesk(display))
            owner.send({"op": "read"})
            offered = {c["op"] for c in owner.state["choices"]}
            self.assertIn("hardware.job.release", offered)
            self.assertNotIn("hardware.printer.find", offered)
            self.assertEqual(set(owner.documents), {17})
            self.assertEqual(owner.documents[17]["title"], "private medical records")
            self.assertNotIn("private medical records", json.dumps(owner.state))
            owner.close()
            self.assertFalse(owner.documents)

    def test_approval_lost_or_refused(self):
        spool = self.page.spool
        draft = self.pick("job.release")
        self.page.changed()
        self.assertEqual(self.confirm(draft), "changed")
        self.assertFalse(spool.calls)
        spool.denied["release", 17] = 403
        self.assertEqual(self.confirm(self.pick("job.release")), "denied")
        spool.denied.clear()
        spool.silent = True
        self.assertEqual(self.confirm(self.pick("job.release")), "unverified")
        draft = self.pick("queue.pause")
        self.page.session = None
        self.assertEqual(self.confirm(draft), "closed")
        self.assertEqual(len(spool.calls), 2)
        self.assertFalse(spool.writes)

    def test_checked_model_replaces_anonymous_discovery_label(self):
        self.page.lab.info["printer-make-and-model"] = "Studio Color 200"
        self.confirm(self.pick("printer.find"))
        self.confirm(self.pick("printer.check"))
        self.assertEqual(self.state["checked"]["label"], "Studio Color 200")
        review = self.pick("printer.add")
        self.assertEqual(review["choice"]["subject"], "Studio Color 200")
        self.assertRegex(review["effect"]["new_queue"], r"^Studio-Color-200-bros-[a-f0-9]{24}$")
        self.assertNotIn("private-name", json.dumps(review))

    def test_explicit_setup(self):
        review = self.pick("printer.find")
        self.assertFalse(self.page.lab.calls)
        self.assertEqual(self.confirm(review), "verified")
        self.assertEqual(self.page.lab.calls, ["browse"])
        self.assertEqual(self.confirm(self.pick("printer.check")), "verified")
        self.assertTrue(self.state["checked"]["can_add"])
        self.assertEqual(self.confirm(self.pick("printer.add")), "verified")
        self.assertEqual(self.page.spool.default, QUEUE)
        self.assertFalse(self.page.spool.calls)
        self.confirm(self.pick("printer.find"))
        self.confirm(self.pick("printer.check"))
        self.assertTrue(self.state["checked"]["existing_queues"])
        self.assertFalse(self.state["choices"])

    def test_shell(self):
        self.shell()

    def test_shell_held_job_and_shared_queue(self):
        self.shell(held=True)

    def test_shell_names_a_refused_action(self):
        self.shell("denied")

    def test_shell_waits_after_an_unconfirmed_action(self):
        self.shell("unverified")

    def shell(self, trouble="", *, held=False):
        root = self.root
        shutil.copytree(ROOT / "hardware/ui", root / "hardware/ui")
        worker = root / "hardware/lib/ui_inventory.py"
        worker.parent.mkdir()
        worker.write_text(f"import sys\nsys.path.insert(0, {str(ROOT / 'hardware/test')!r})\n"
                          "from t_ui_printing import serve\nserve()\n")
        starter = root / "core/lib/run.py"
        starter.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "core/lib/run.py", starter)
        shell = root / "shell.qml"
        shutil.copyfile(Path(__file__).with_name("t_ui_printing.qml"), shell)
        env = {**os.environ, "HYPRBRO_ROOT": str(root), "QT_QPA_PLATFORM": "offscreen",
               "HELD_JOB": "1" if held else "0", "TROUBLE": trouble, "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic", "QT_SCALE_FACTOR": "1.5"}
        if PROOF:
            env["PROOF"] = PROOF
        result = subprocess.run(["qs", "-p", str(shell)], cwd=root, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=65)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("PRINT_UI_PASS", result.stdout)
        self.assertNotIn("@hardware/ui/", result.stdout)
        self.assertNotIn("TypeError", result.stdout)


PROOF = ""
if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--proof":
        PROOF = sys.argv[2]
        del sys.argv[1:3]
    unittest.main()

"""Exercise the real Hardware loader, worker and owner links offscreen."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hardware.lib import printing, ui_inventory


def tree(root):
    def place(folder, **fields):
        path = root / "sys" / folder
        path.mkdir(parents=True, exist_ok=True)
        for key, value in fields.items():
            (path / key).write_text(value)
        return path

    data = root / "run/udev/data"
    data.mkdir(parents=True)
    for idx, kind in enumerate(["keyboard", "mouse"]):
        key = f"13:{idx+1}"
        event = place(f"class/input/event{idx}", dev=key)
        node = place(f"devices/usb{idx}/input/input{idx}", name=f"<b>Long {kind}</b> " + "abc"*22)
        (event / "device").symlink_to(node)
        (data / ("c" + key)).write_text(f"E:ID_BUS=usb\nE:ID_INPUT_{kind.upper()}=1\n")
    for name in ("wired", "wireless"):
        dev = place(f"class/net/{name}", type="1", carrier="1", speed="1000")
        (dev / "device").symlink_to(place("devices/pci/" + name))
        if name == "wireless":
            (dev / "wireless").mkdir()


REPLIES = {
    "nmcli -t -f DEVICE,TYPE,STATE device status": "wired:ethernet:disconnected\nwireless:wifi:connected",
    "nmcli -t -f WIFI radio": "enabled",
    "nmcli -t -f DEVICE,IN-USE,SSID,SIGNAL device wifi list --rescan no": "wireless:*:Office:72",
    "noctalia msg bluetooth-devices": json.dumps({
        "adapter": {"powered": True}, "devices": [
            {"address": "02:00:00:01:02:03", "paired": True, "connected": False, "name": "Headset"},
            {"address": "AB:12:34:56:78:90", "name": "Nearby"}]}),
    "bro mixer state --json": json.dumps({
        "default": {"input": {"effective": "hidden-id"}},
        "devices": [{"name": "hidden-id", "kind": "input", "label": "Input", "volume": 50}],
        "apps": [{"media": "private"}]}),
}


class Queues:
    def names(self):
        return ["queue"]

    def read(self, name):
        job = printing.Job(33, printing.State.HELD, "On hold", ("release", "cancel"))
        return printing.Queue(name, "Ready", None, "", True, (job,), ("pause", "test"))


def inventory(root, calls):
    def run(*args):
        key = " ".join(args)
        calls.append(key)
        return REPLIES[key]

    return ui_inventory.Page(run=run, sys_root=root / "sys", udev=root / "run/udev/data",
                             report=lambda: {"monitors": [{"connector": "DP-2", "active": True}]},
                             desk=Queues)


class PageTest(unittest.TestCase):
    def test_an_open_card_invites_once_only_after_both_changes(self):
        from hardware.test.test_desk_events import Bench
        class Speakers:
            name = "laptop"
            explicit = True

            def read_state(self):
                return {"devices": [dict(name=n, label=n, kind="output", type="speakers") for n in ("laptop", "desk")],
                        "default": {"output": {"effective": self.name, "chosen": self.name, "chosen_set": self.explicit}}}

        root = self.enterContext(tempfile.TemporaryDirectory())
        sound = Speakers()
        bench = Bench(root, sound)
        self.addCleanup(bench.events.close)
        card = ui_inventory.DeskCard(bench.editor, bench.folder)
        page = ui_inventory.Page(setup=card, sys_root=root, udev=root, desk=lambda: None, report=dict,
                                 run=lambda cmd, *_: json.dumps(sound.read_state()) if cmd == "bro" else "")

        def seen():
            return next((d for d in page.read()["devices"] if d["kind"] == "dock"), None)
        self.assertEqual(seen()["name"], "Desk Wide")
        bench.hand(1, "DP-1")
        self.assertEqual(seen()["state"], "Connected")
        sound.name, sound.explicit = "desk", False
        self.assertEqual(seen()["state"], "Connected")
        sound.explicit = True
        self.assertEqual(seen()["state"], "Keep this setup for next time?")
        self.assertEqual(seen()["state"], "Connected")
        self.assertEqual(seen()["destination"], "dock")
        self.assertFalse(bench.writes)
        bench.unplug()
        self.assertIsNone(seen())
        bench.plug()
        self.assertEqual(seen()["state"], "Connected")
        self.assertFalse(bench.writes)

    def test_current_displays(self):
        from core.spotter import spot
        with tempfile.TemporaryDirectory() as directory, patch.object(spot, "ROOT", directory):
            drm = Path(directory) / "sys/class/drm"
            for number in (1, 2):
                connector = drm / f"card0-DP-{number}"
                connector.mkdir(parents=True)
                (connector / "status").write_text("connected")
                (connector / "modes").write_text("1920x1080")
            page = ui_inventory.Page(run=lambda *_: "", desk=lambda: None, sys_root=drm, udev=drm)
            first, second = page.read()["devices"]
            self.assertEqual(first["facts"], ("Preferred 1920x1080",))
            self.assertNotEqual(first["handle"], second["handle"])
            (connector / "status").write_text("disconnected")
            remaining, = page.read()["devices"]
            self.assertEqual(first["handle"], remaining["handle"])

    def test_release_owners(self):
        with patch.dict(os.environ, {"HYPRBRO_NOCTALIA": "/fixture/shell"}), \
                patch.object(ui_inventory.readings, "_run") as run:
            ui_inventory.owner_read("noctalia", "msg", "bluetooth-devices")
            run.assert_called_once_with("/fixture/shell", "msg", "bluetooth-devices")
            ui_inventory.owner_read("bro", "mixer", "state", "--json")
            run.assert_called_with(str(ROOT / "mixer/bin/bro-mixer"), "state", "--json")

    def test_guarded_worker_needs_seeded_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def read():
                result = subprocess.run([sys.executable, "-IB", ROOT / "hardware/lib/ui_inventory.py"],
                                        env={**os.environ, "HOME": directory, "HYPRBRO_NO_LIVE": "1"},
                                        input="", text=True, capture_output=True, timeout=20, check=True)
                snapshot = json.loads(result.stdout)
                self.assertTrue(snapshot["guarded"])
                self.assertFalse(any(snapshot[k] for k in ("scheduler", "bluetooth", "mixer", "system")))
                return sorted(d["kind"] for d in snapshot["devices"])
            self.assertEqual(read(), [])
            tree(root)
            self.assertEqual(read(), ["ethernet", "keyboard", "mouse", "wifi"])

    def test_two_requests_in_one_go_both_get_an_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = subprocess.Popen([sys.executable, "-IB", ROOT / "hardware/lib/ui_inventory.py"],
                                      env={**os.environ, "HOME": directory, "HYPRBRO_NO_LIVE": "1"},
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
            with worker:
                worker.stdin.write(b'read\n{"op": "eject", "handle": "x"}\nread\n')
                worker.stdin.flush()  # and stays open, as the page keeps it
                got = []
                try:
                    while len(got) < 4 and select.select([worker.stdout], [], [], 20)[0]:
                        got.append(json.loads(worker.stdout.readline()))
                finally:
                    worker.kill()
            self.assertEqual(sum("devices" in row for row in got), 3)
            self.assertIn("drive service", next(row["driveNotice"] for row in got if "driveNotice" in row))

    def test_device_events(self):
        change = b"add@/devices/path\x00SUBSYSTEM=input\x00"
        self.assertTrue(ui_inventory.device_event(change, (0, 1)))
        self.assertFalse(ui_inventory.device_event(change, (1234, 1)))
        self.assertFalse(ui_inventory.device_event(b"SUBSYSTEM=thermal\x00", (0, 1)))

    def test_queue_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            page = ui_inventory.Page(run=lambda *_: "", report=dict, desk=Queues,
                                     sys_root=directory, udev=directory)
            printer, = page.read()["devices"]
            self.assertIsNone(printer["attached"])
            self.assertIsNone(printer["queue"]["shared"])
            self.assertEqual(printer["queue"]["jobs"], [{"number": 33, "state": "Held", "reason": "On hold"}])
            self.assertNotIn("release", str(printer))

    def test_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree(root)
            calls = []
            page = inventory(root, calls)
            data = page.read()
            by_kind = {d["kind"]: d for d in data["devices"]}
            self.assertEqual(set(calls), set(REPLIES))
            self.assertEqual(by_kind["wifi"]["facts"], ("wireless", "Office", "Signal 72%"))
            self.assertTrue(by_kind["ethernet"]["attention"])
            self.assertEqual(by_kind["accessory"]["state"], "Paired, disconnected")
            self.assertEqual(by_kind["input"]["state"], "Default input")
            self.assertEqual(by_kind["input"]["destination"], "mixer")
            self.assertEqual(by_kind["keyboard"]["facts"], ("USB",))
            for private in ("hidden-id", "private", "02:00:00", "Nearby", str(root)):
                self.assertNotIn(private, str(data))
            original = by_kind["mouse"]["handle"]
            node = root / "sys/class/input/event1/device"
            target = node.resolve()
            node.unlink()
            self.assertNotIn(original, str(page.read()))
            node.symlink_to(target)
            mouse, = (d for d in page.read()["devices"] if d["kind"] == "mouse")
            self.assertTrue(mouse["recent"])
            self.assertEqual(mouse["handle"], original)
            duplicate = root / "sys/class/input/event2"
            duplicate.mkdir()
            (duplicate / "dev").write_text("13:2")
            node2 = root / "sys/devices/usb2/input/input2"
            node2.mkdir(parents=True)
            shutil.copy(target / "name", node2 / "name")
            (duplicate / "device").symlink_to(node2)
            mice = [d for d in page.read()["devices"] if d["kind"] == "mouse"]
            self.assertEqual([d["matches"] for d in mice], [2, 2])
            self.assertNotEqual(mice[0]["handle"], mice[1]["handle"])

    def test_device_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree(root)
            bro = root / "bin/bro"
            bro.parent.mkdir()
            bro.write_text('#!/bin/sh\necho "$@" >> "$HOME/links"\n')
            bro.chmod(0o700)
            shutil.copytree(ROOT / "hardware/ui", root / "hardware/ui")
            (root / "hardware/lib").symlink_to(ROOT / "hardware/lib")
            (root / "core").symlink_to(ROOT / "core")
            shell = root / "toggles/ui/shell.qml"
            shell.parent.mkdir(parents=True)
            shutil.copyfile(Path(__file__).with_name("t_ui_shell.qml"), shell)
            env = {**os.environ, "HOME": str(root), "HYPRBRO_ROOT": str(root),
                   "HYPRBRO_NO_LIVE": "1", "QT_QPA_PLATFORM": "offscreen",
                   "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "Basic",
                   "QT_SCALE_FACTOR": "1.5", "OWNER_REPLY": json.dumps(inventory(root, []).read())}
            run = subprocess.run(["qs", "-p", str(shell)], cwd=root, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, timeout=45)
            self.assertEqual(run.returncode, 0, run.stdout)
            self.assertIn("HARDWARE_PASS", run.stdout)
            self.assertEqual((root / "links").read_text().splitlines(), ["studio fit", "studio mouse", "bigbro desk"])
            self.assertNotIn("TypeError", run.stdout)
            self.assertNotIn("ReferenceError", run.stdout)
            self.assertNotIn("Binding loop", run.stdout)
            self.assertNotIn("@hardware/ui/", run.stdout)


if __name__ == "__main__":
    unittest.main()

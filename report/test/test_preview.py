"""Exercise support report collection with isolated paths and fake local probes."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
from datetime import datetime, timezone
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from preview import _elf_tools, build_report, render_report
import sound_chip


MACHINE = "12345678-1234-4321-8765-123456789abc"
PRIVATE = "personal-secret-255"
NOW = 1_785_000_000
LIBC_ID = "7a" * 20
INSTALLED_HYPRLAND_ID = "4c" * 20


class PreviewTest(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.state = self.root / "state/hyprbro"
        self.config = self.root / "config/hyprbro"
        self.cache = self.root / "cache"
        env = patch.dict(os.environ, {
            "HOME": str(self.root / "home"), "XDG_CONFIG_HOME": str(self.root / "config"),
            "XDG_STATE_HOME": str(self.root / "state"), "XDG_CACHE_HOME": str(self.cache),
            "XDG_DATA_HOME": str(self.root / "data"),
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
        return path

    def put(self, path, data):
        return self.write(path, json.dumps(data))

    @staticmethod
    def probe(argv, **kwargs):
        if argv[0] == "lsblk":
            return json.dumps({"blockdevices": [
                {"type": "disk", "size": 512 * 2**30, "rota": False, "tran": "nvme", "serial": PRIVATE},
                {"type": "disk", "size": 1024 * 2**30, "rota": True, "tran": PRIVATE},
            ]}).encode()
        if argv[:2] == ["journalctl", "--user"]:
            return json.dumps({"_SYSTEMD_USER_UNIT": "noctalia.service", "PRIORITY": "3",
                               "__REALTIME_TIMESTAMP": str((NOW - 5) * 10**6),
                               "MESSAGE": PRIVATE}).encode()
        if argv[0] == "c++filt":
            return b"Example::publicMethod\n"
        if argv[0] == "pacman":
            return b"hyprland 0.57.3-1\nbros-qoopa 5.6.0-1.5\n"
        if argv[0] == "journalctl":
            return json.dumps({"COREDUMP_UID": str(os.geteuid()), "COREDUMP_COMM": "noctalia",
                               "__REALTIME_TIMESTAMP": str((NOW - 2) * 10**6),
                               "COREDUMP_SIGNAL": "11", "COREDUMP_EXE": f"/home/{PRIVATE}/Hyprland",
                               "COREDUMP_PACKAGE_JSON": json.dumps(
                                   {"name": "bros-qoopa", "version": "5.6.0-1.1", "private": PRIVATE}),
                               "MESSAGE": f"Module libc.so.6 with build-id {LIBC_ID}.\n"
                                          "#0 0x7fffabcdeff0 abort (/usr/lib/libc.so.6 + 0x003b9)\n"
                                          "#1 0x7fffabcdeff1 abort (/usr/lib/libc.so.6 + 0x003b9)\n"
                                          "#2 0x7fffabcdeff2 abort (/usr/lib/libc.so.6 + 0x003ba)\n"
                                          f"#3 0x7fffabcdeff3 {PRIVATE} (/home/{PRIVATE}/Hyprland + 0x0c)" }).encode()
        return json.dumps({"status": "degraded", "checks": [
            {"name": "loader", "status": "degraded", "text": PRIVATE},
            {"name": PRIVATE, "status": "ok"}, {"name": "rig", "status": []},
        ]}).encode()

    def test_the_sound_chip_names_a_model_and_nobody(self):
        sysfs = self.root / "sys"
        device = sysfs / "devices/0000:00:1f.3"
        self.write(device / "subsystem_vendor", "0x1025\n")
        self.write(device / "subsystem_device", "0x1539\n")
        (sysfs / "card0").mkdir()
        (sysfs / "card0/device").symlink_to(device)
        for name, value in (("chip_name", "ALC295"), ("vendor_id", "0x10ec0295"), ("subsystem_id", "0x10251539"),
                            ("init_pin_configs", "0x12 0x90a60130\n0x18 0x411111f0\n0x19 0x411111f0\n0x21 0x04211020"),
                            ("driver_pin_configs", "0x19 0x03a1103c")):
            self.write(sysfs / "hwC0D0" / name, value + "\n")
        self.write(sysfs / "hwC0D2/chip_name", "Tigerlake HDMI\n")

        def port(name, there, bus="pci"):
            return {"info": {"props": {"device.bus": bus, "device.serial": PRIVATE, "device.description": PRIVATE},
                             "params": {"EnumRoute": [{"name": name, "available": there, "description": PRIVATE}]}}}

        def capture(argv, **limits):
            if argv[0] == "journalctl":
                return (f"{PRIVATE} ALC295: picked fixup alc2xx-fixup-headset-mic for PCI SSID 1025:1539\n").encode()
            return json.dumps([port("analog-output-headphones", "yes"), port("analog-input-headset-mic", "no"),
                               port(PRIVATE, "yes"), port("analog-input-mic", "yes", "usb"),
                               {"metadata": [{"key": "bros.mics", "value": {"jacks": [{"answer": "headset", "card": PRIVATE}]}}]}]).encode()
        with patch.dict(os.environ, HYPRBRO_NO_LIVE="0"):
            rows = sound_chip.read(capture, sysfs)
        self.assertEqual(rows, [{
            "chip": "ALC295", "codec_id": "0x10ec0295", "codec_model": "0x10251539", "computer_model": "1025:1539",
            "pins": "12=90a60130 21=04211020", "corrected_pins": "19=03a1103c",
            "kernel_fix": "alc2xx-fixup-headset-mic (1025:1539)",
            "sockets": "analog-output-headphones yes, analog-input-headset-mic no", "headset_answer": "headset"}])
        self.assertNotIn(PRIVATE, json.dumps(rows))
        self.assertEqual(sound_chip.read(capture, self.root / "nothing"), [])
        report = {"machine_id": MACHINE, "hardware": {"cpu": {}, "ram_mib": None, "gpus": [], "panels": [], "disks": [], "sound": rows},
                  "release": {}, "components": [], "doctor": {"status": None, "checks": []}, "left_on_read": [],
                  "crashes": {"guard": None, "recent": []}, "errors": []}
        self.assertIn("- Sound: chip ALC295, codec id 0x10ec0295", render_report(report))

    @patch("preview.time.time", return_value=NOW)
    @patch("preview._capture", side_effect=probe)
    @patch("preview._elf_tools")
    def test_allowlisted_report(self, tools, capture, clock):
        tools.return_value = ((lambda module: INSTALLED_HYPRLAND_ID if module == "Hyprland" else None),
                              (lambda module: {"_ZN7Example12publicMethodEv"} if module == "Hyprland" else set()))
        self.put(self.config / "updates/config.json", {"channel": "edge", "source": PRIVATE})
        self.put(self.state / "updates/undo-failure.json", {"time": NOW - 1, "detail":
                 f"{PRIVATE} fatal error: hyprland/src/plugins/PluginAPI.hpp: No such file or directory"})
        self.write(self.state / "send", "chill\n")
        self.write(self.state / "longboard/current", PRIVATE)
        self.write(self.state / "installed/core", f"path=/home/{PRIVATE}")
        self.write(self.state / f"installed/{PRIVATE}", "")
        self.put(self.config / "rig.json", {
            "cpu": {"model": "AMD Ryzen 7 7800X3D 8-Core Processor", "threads": 16, "serial": PRIVATE},
            "memory": {"total_mib": 32768},
            "gpus": [{"vendor": "amd", "device_id": "0x1234", "pci": PRIVATE}],
            "monitors": [{"internal": True, "name": PRIVATE, "preferred_mode": "1920x1080", "refresh_hz": 120}],
        })
        misses = [{"kind": "command", "typed": "docotr", "suggested": "doctor"}] * 2
        misses += [{"kind": "command", "typed": f"deck {PRIVATE}", "suggested": PRIVATE},
                   {"kind": "sentence", "typed": "doctor", "suggested": ""},
                   {"kind": "error", "typed": PRIVATE, "suggested": "", "error": "ValueError",
                    "time": datetime.fromtimestamp(NOW - 1, timezone.utc).isoformat()}]
        self.write(self.state / "lingo/misses.jsonl", "\n".join(map(json.dumps, misses)))
        self.put(self.state / "loader.json", {
            "guard": {"decision": "bench", "reason": PRIVATE,
                      "evidence": [{"verdict": "unclean", "epoch": NOW - 3, "why": PRIVATE}]}})
        crash = self.write(self.cache / "hyprland/hyprlandCrashReport1234.txt",
                           f"Hyprland Crash Report\nVersion: {PRIVATE}\nTag: v0.57.2\n"
                           "System info:\n"
                           f"Node name: {PRIVATE}\n\nBacktrace:\n"
                           f"\t#0 | /home/{PRIVATE}/Hyprland(_ZN7Example12publicMethodEv+0x11) [0x7fffabcdeff3]\n"
                           "\t#1 | Hyprland(+0x120) [0x7fffabcdeff4]\n"
                           "\t#2 | Hyprland(+0x124) [0x7fffabcdeff5]\n"
                           "Log tail:\n#3 | Hyprland(+0x333) [0x7fffabcdeff6]")
        os.utime(crash, (NOW - 1, NOW - 1))
        old = self.write(crash.with_name("hyprlandCrashReport4321.txt"), "")
        os.utime(old, (NOW - 8 * 86400, NOW - 8 * 86400))
        crash.with_name("hyprlandCrashReport1.txt").symlink_to(crash)

        report = build_report(MACHINE)
        self.assertIsNone(report.get("username"))
        self.assertEqual(report["components"], ["core"])
        self.assertEqual(report["release"]["deck"], "custom")
        self.assertEqual(report["release"]["channel"], "edge")
        self.assertEqual(report["release"]["send"], "chill")
        self.assertEqual(report["hardware"]["cpu"]["model"], "AMD Ryzen 7 7800X3D 8-Core Processor")
        self.assertEqual(report["hardware"]["disks"][0]["size_gib"], 512.0)
        self.assertEqual(report["doctor"]["checks"], [{"name": "loader", "status": "degraded"}])
        self.assertEqual(report["left_on_read"], [
            {"kind": "command", "typed": None, "suggested": "doctor", "count": 2},
            {"kind": "sentence", "typed": "doctor", "suggested": None, "count": 1},
        ])
        self.assertEqual([item["source"] for item in report["crashes"]["recent"]],
                         ["Hyprland crash report", "systemd coredump", "BrOS crash guard"])
        body = render_report(report)
        self.assertNotIn(PRIVATE, json.dumps(report))
        self.assertNotIn(PRIVATE, body)
        self.assertNotIn("/home/", body)
        self.assertNotIn("0x7fffabc", body)
        self.assertIn("libc.so.6 (abort) × 2 · module offset 0x3b9", body)
        self.assertIn("libc.so.6 (abort) · module offset 0x3ba", body)
        self.assertIn(f"crash-time build ID {LIBC_ID}", body)
        self.assertIn(f"installed build ID {INSTALLED_HYPRLAND_ID}", body)
        self.assertIn("Example::publicMethod) · module offset unavailable, function offset 0x11", body)
        self.assertIn("module offset 0x120", body)
        self.assertIn("module offset 0x124", body)
        self.assertNotIn("module offset 0x333", body)
        self.assertIn("Hyprland: crash-time version v0.57.2, installed version 0.57.3-1", body)
        self.assertIn("Qoopa: crash-time version bros-qoopa 5.6.0-1.1, "
                      "installed version bros-qoopa 5.6.0-1.5", body)
        self.assertIn("Hyprland: crash-time version unavailable, installed version 0.57.3-1", body)
        self.assertIn("signal 11 · ref ", body)
        self.assertIn("noctalia.service · journal error × 1", body)
        self.assertIn("Lingo · ValueError × 1", body)
        self.assertIn("Update undo · missing Hyprland plugin headers", body)
        self.assertEqual(report["crashes"]["recent"], build_report(MACHINE)["crashes"]["recent"])
        self.assertIn("suggested: bro doctor", body)
        self.assertTrue(body.endswith("\n"))

    @patch("preview._capture", return_value=b"")
    @patch("preview.socket.gethostname", return_value="doctor.example.test")
    def test_private_miss_operands_and_host_catalog_collision(self, hostname, capture):
        private = ["doctor", "tester-fixture", "/home/tester-fixture/private.txt", "private.txt",
                   "https://example.test/secret", "tester@example.test", "192.0.2.44",
                   "2001:db8::42", "github_pat_" + "X" * 25, "aa:bb:cc:dd:ee:ff"]
        rows = [{"kind": "command", "typed": word, "suggested": ""} for word in private]
        self.write(self.state / "lingo/misses.jsonl", "\n".join(map(json.dumps, rows)))
        result = build_report(MACHINE)
        self.assertEqual(result["left_on_read"], [])
        for canary in private[1:]:
            self.assertNotIn(canary, render_report(result))

    @patch("preview._capture")
    def test_elf_metadata_uses_local_allowlisted_binary(self, capture):
        binary = self.write(self.root / "test-elf", "")
        capture.side_effect = [f"    Build ID: {LIBC_ID}\n".encode(),
                               b"00000123 T usefulFunction@@VERSION_1\n00000345 D secretData\n"]
        with patch("preview._installed_elf", return_value=binary):
            build_id, symbols = _elf_tools()
            self.assertEqual(build_id("libc.so.6"), LIBC_ID)
            self.assertEqual(symbols("libc.so.6"), {"usefulFunction"})
            self.assertEqual(symbols("libc.so.6"), {"usefulFunction"})
        self.assertEqual(capture.call_count, 2)
        for command in capture.call_args_list:
            self.assertEqual(command.args[0][-1], str(binary))
            self.assertEqual(command.kwargs["env"]["DEBUGINFOD_URLS"], "")

    @patch("preview._capture", return_value=b"")
    def test_release_marker_and_mobile_intel_model(self, capture):
        runtime = self.root / "lib/release/0123456789ab"
        self.write(runtime / ".hyprbro-release", f"commit=0123456789ab\nfrom=/home/{PRIVATE}\n")
        self.write(runtime / "VERSION", "2027.1.80085 Full Send\n")
        (runtime.parent / "current").symlink_to(runtime)
        model = "11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz"
        self.put(self.config / "rig.json", {"cpu": {"model": model, "vendor": "GenuineIntel", "threads": 8}})
        with patch("preview.ROOT", runtime), patch.dict(os.environ, {"HYPRBRO_LIB": str(runtime.parent.parent)}):
            report = build_report(MACHINE)
        self.assertEqual(report["release"]["version"], "2027.1.80085")
        self.assertEqual(report["release"]["revision"], "0123456789ab")
        self.assertRegex(report["release"]["activated_utc"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
        self.assertEqual(report["hardware"]["cpu"]["model"], model)
        self.assertNotIn(PRIVATE, render_report(report))

    @patch("preview._capture", return_value=b"")
    @patch("preview.pwd.getpwuid")
    def test_explicit_username_legacy_registry_and_malformed_inputs(self, getpwuid, capture):
        getpwuid.return_value.pw_name = "local-account"
        self.put(self.state / "installed.json", {"components": f"core deck {PRIVATE}"})
        self.write(self.config / "rig.json", "{" * 1000)
        self.write(self.state / "send", "\n" + PRIVATE)
        self.assertNotIn("username", build_report(MACHINE))
        getpwuid.assert_not_called()
        report = build_report(MACHINE.replace("-", ""), include_name=True)
        self.assertEqual(report.get("username"), "local-account")
        self.assertEqual(report["components"], ["core"])
        self.assertEqual(report["doctor"]["status"], "unavailable")
        self.assertFalse(any(argv[0][0].endswith("/bin/bro") for argv, _ in capture.call_args_list))
        self.assertFalse((self.state / "installed").exists())
        self.assertNotIn(PRIVATE, render_report(report))
        with self.assertRaises(ValueError):
            build_report(PRIVATE)


if __name__ == "__main__":
    unittest.main()

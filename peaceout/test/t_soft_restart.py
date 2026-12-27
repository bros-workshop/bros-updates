#!/usr/bin/python3 -IB
"""No real system commands, power management, journal or user data."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import configparser
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "root"
sys.path.insert(0, str(ROOT))
import soft_restart as soft
sys.path.insert(0, str(ROOT.parent / "lib"))
import soft as client
sys.path.insert(0, str(ROOT.parents[1] / "dropin/lib"))
import signin_check


class Restart(unittest.TestCase):
    def test_power_sentences(self):
        sys.path.insert(0, str(ROOT.parents[1] / "lingo/lib"))
        self.addCleanup(sys.path.pop, 0)
        from lingo import catalog, env, grammar, say, term
        cat = catalog.load(use_cache=False)
        for text in ("soft reset", "soft restart", "restart softly"):
            matches, status = grammar.resolve(text, cat, fuzzy=False)
            self.assertEqual((status, matches[0].argv), ("ok", ["peace", "soft"]))
        with tempfile.TemporaryDirectory() as rt, patch.dict(os.environ, HYPRBRO_RUNTIME=rt):
            hint = Path(rt) / "peace-windows"
            for present in (False, True, False):
                if present:
                    hint.touch()
                else:
                    hint.unlink(missing_ok=True)
                self.assertEqual(env.windows_offered(), present)
                self.assertEqual(("windows" in dict(grammar.next_words(["boot"], "win", cat))), present)
                self.assertEqual("boot windows" in dict(grammar.surfaces("boot windows", cat)), present)
                lines = say.phrasebook(term.Paint(), "screens")
                self.assertEqual(any("go to windows" in x for x in lines), present)
            for text in ("restart into windows", "boot windows"):
                with patch.object(say, "run_argv", return_value=1) as check:
                    self.assertEqual(say.say(text.split()), 1)
                    check.assert_called_once_with(["peace", "--check-windows"])

    def test_network(self):
        def answer(*args):
            self.assertNotIn("--show-secrets", args)
            if args[-1] == "--active":
                return "loopback:0\n802-3-ethernet:1\n802-11-wireless:2"
            self.assertEqual(args[-1], "2")
            return ("connection.permissions:\nconnection.autoconnect:yes\n"
                    "802-11-wireless-security.key-mgmt:wpa-psk\n"
                    f"802-11-wireless-security.psk-flags:{flags}")
        with patch.object(client, "network_info", answer):
            for flags in ["1 (agent-owned)", "2", "3", "4", ""]:
                self.assertIn("cable", client.network_problem())
                if flags.startswith(("1", "3")):
                    self.assertIn("keyring", client.network_problem())
            flags = "0 (none)"
            self.assertEqual(client.network_problem(), "")
        self.assertTrue(client.wifi_problem({"connection.permissions": "user:qa", "connection.autoconnect": "yes"}))
        self.assertTrue(client.wifi_problem({"connection.autoconnect": "no"}))
        self.assertTrue(client.wifi_problem({"connection.autoconnect": "yes", "802-11-wireless-security.key-mgmt": "wpa-eap"}))

    def test_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertIn("kernel", soft.kernel_problem(path, path, 0))
            (path / "pkgbase").touch()
            (path / "bros-qoopa-5.6.0").mkdir()
            (path / "glibc-2.45").mkdir()
            self.assertFalse(soft.kernel_problem(path, path, 0))
            for name in ["linux-cachyos-7.4", "nvidia-open-dkms-2", "linux-firmware-intel-2", "evdi-dkms-1"]:
                (path / name).mkdir()
                self.assertIn("driver", soft.kernel_problem(path, path, 0))
                self.assertFalse(soft.kernel_problem(path, path, time.time()+1))
                (path / name).rmdir()

    def test_refuse_other_root(self):
        with patch.object(soft.os.path, "lexists", return_value=True), patch.object(soft, "command") as cmd:
            self.assertIn("switch", soft.reason(1000, None))
            cmd.assert_not_called()
        with patch.object(soft, "command", return_value="overlay /"):
            self.assertIn("switch", soft.reason(1000, None))

    def test_an_update_at_work_says_so(self):
        row = {"class": "user", "uid": "1000", "seat": "seat0", "session": "3"}
        with patch.multiple(soft, unsupported=lambda: "", invocation=lambda: "", reboots=lambda: 0, blocked=lambda: False,
                            sessions=lambda uid: [row], pending_kernel=lambda: "", command=lambda *args: "yes"):
            for busy in (dict(side_effect=BlockingIOError), dict(return_value=False)):  # its lock is held, or its record is open
                with patch.object(signin_check, "updates_clear", **busy):
                    self.assertEqual(soft.reason(1000, None), "A system change is still in progress. Let it finish and try again.")

    def test_shutdown_blockers(self):
        for what, mode, blocked in [
                ("shutdown", "delay", False), ("sleep", "block", False),
                ("sleep:shutdown", "block", True), ("shutdown", "block-weak", True)]:
            with self.subTest(what=what, mode=mode), patch.object(
                    soft, "command", return_value=json.dumps([{"what": what, "mode": mode}])):
                self.assertEqual(soft.blocked(), blocked)
        for value in ("{}", "not json", "[{}]"):
            with patch.object(soft, "command", return_value=value), self.assertRaises((ValueError, KeyError)):
                soft.blocked()

    def test_session_filter(self):
        rows = [{"class": name} for name in ("manager", "manager-early", "user", "background", "greeter")]
        with patch.object(soft, "command", return_value=json.dumps(rows)):
            self.assertEqual(soft.sessions(), rows[2:])
        rows = [{"class": "manager", "uid": 1001}]
        with patch.object(soft, "command", return_value=json.dumps(rows)):
            with self.assertRaisesRegex(ValueError, "Another person"):
                soft.sessions(1000)
            self.assertFalse(soft.sessions(1001))

    def test_private_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lock"
            path.touch(mode=0o644)
            real_open = os.open
            with patch.object(soft.os, "open", side_effect=lambda _, flags, mode: real_open(path, flags, mode)):
                with soft.restart_lock():
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_cancel(self):
        for answer in [b"", b"N", b"Y"]:
            with (patch.object(soft.os, "geteuid", return_value=0),
                  patch.dict(soft.os.environ, PKEXEC_UID="1000"), patch.object(soft, "restart_lock"), patch.object(soft.time, "sleep") as sleep,
                  patch.object(soft.fcntl, "flock"), patch.object(soft, "reason", return_value=""),
                  patch.object(soft.select, "select", return_value=([0], [], [])),
                  patch.object(soft.os, "read", return_value=answer),
                  patch.object(soft, "command", return_value="inactive") as cmd,
                  patch.object(sys, "stdout", io.StringIO())):
                soft.main(["request"])
                calls = [call.args for call in cmd.call_args_list]
                self.assertEqual(len(calls), 3 if answer == b"Y" else 1)
                if answer == b"Y":
                    sleep.assert_called_once_with(soft.SHUTDOWN_LIMIT)
                    self.assertEqual(calls[1], ("systemctl", "start", soft.GUARD))
                    self.assertEqual(calls[-1][-1], "soft-reboot")

    def test_no_close_before_approval(self):
        with (patch.object(client, "clients", return_value=[]),
              patch.object(client.subprocess, "Popen") as popen,
              patch.object(client, "close_apps") as close):
            helper = popen.return_value.__enter__.return_value
            helper.stdout.readline.return_value = b""
            helper.wait.return_value = 126
            client.prepare()
            close.assert_not_called()
            helper.stdout.readline.return_value = b"ready\n"
            close.side_effect = ValueError("stayed open")
            with self.assertRaisesRegex(ValueError, "stayed open"):
                client.prepare()
            helper.stdin.write.assert_not_called()
            helper.stdin.close.assert_called_once()

    def test_client_holdout(self):
        with (patch.object(client.subprocess, "check_output", return_value="ok"),
              patch.object(client, "clients", return_value=["0xfad"]),
              patch.object(client.time, "monotonic", side_effect=[0, 6])):
            with self.assertRaisesRegex(ValueError, "stayed open"):
                client.close_apps()

    def test_open_apps_warn_without_veto(self):
        row = {"address": "0x1", "class": "com.t3tools.T3Code"}
        with (patch.object(client.subprocess, "check_output", return_value=json.dumps([row, row])),
              patch.object(client, "network_problem", return_value="Wi-Fi needs your keyring.")):
            text = client.warnings()
            self.assertEqual(text.count("T3 Code is open. Its agents will stop."), 1)
            self.assertIn("Your open apps will close.", text)
            with patch.object(soft, "pending_kernel", return_value=""):
                self.assertEqual(client.preview(), "ready T3 Code is open. Its agents will stop.")
            with patch.object(soft, "pending_kernel", return_value="update"):
                self.assertEqual(client.preview(), "kernel")
            self.assertIn("keyring", text)
            self.assertEqual(client.clients(), ["0x1", "0x1"])

    def test_guard_unit(self):
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(ROOT / soft.GUARD)
        unit = ini["Unit"]
        self.assertFalse(unit.getboolean("DefaultDependencies"))
        self.assertTrue(unit.getboolean("SurviveFinalKillSignal"))
        self.assertTrue(unit.getboolean("IgnoreOnIsolate"))
        self.assertIn("reboot.target", unit["Conflicts"].split())
        self.assertEqual(unit["FailureAction"], "reboot")
        for target in ("shutdown.target", "rescue.target", "emergency.target"):
            self.assertNotIn(target, unit["Conflicts"].split())
        self.assertNotIn("Install", ini)
        self.assertFalse(list(ROOT.glob("bros-keep-*@.service")))

    def test_soft_reset_keeps_the_administrator_challenge(self):
        import xml.etree.ElementTree as ET
        action = ET.parse(ROOT / "dev.hyprbro.peaceout.soft-reset.policy").find("action")
        self.assertEqual({a.get("key").split(".")[-1]: a.text for a in action.findall("annotate")},
                         {"path": str(client.HELPER), "argv1": "request"})
        self.assertEqual([a.text for a in action.find("defaults")], ["auth_admin"] * 3)
        self.assertNotIn("/", action.findtext("message"))

    def test_devices_announced_again(self):
        """The real hook, in a sandbox: what a dock or printer started has to come back after Soft Reset."""
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            places = {name: base / name for name in ("systemd", "hyprbro", "tools")}
            for place in places.values():
                place.mkdir()
            (places["systemd"] / "system").mkdir()
            (places["tools"] / "efibootmgr").write_text("#!/bin/sh\n")
            (places["tools"] / "efibootmgr").chmod(0o755)

            def hook(*args):
                subprocess.run([
                    "bwrap", "--unshare-all", "--uid", "0", "--gid", "0", "--die-with-parent", "--ro-bind", "/", "/",
                    "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run", "--bind", temp, temp,
                    "--bind", places["systemd"], "/etc/systemd", "--bind", places["hyprbro"], "/usr/lib/hyprbro",
                    "--tmpfs", "/usr/share/polkit-1", "--tmpfs", "/usr/local/lib",
                    "--setenv", "PATH", f"{places['tools']}:/usr/bin", "--setenv", "HYPRBRO_ROOT", ROOT.parents[1],
                    ROOT.parent / "hooks/install-root", *args], check=True, capture_output=True, text=True)

            hook()
            folder = places["systemd"] / "system/systemd-udev-trigger.service.d"
            ini = configparser.ConfigParser(interpolation=None)
            ini.read(folder / "10-bros-soft-reset.conf")
            self.assertEqual(ini["Unit"]["Conflicts"], "soft-reboot.target")
            self.assertIn("systemd-soft-reboot.service", ini["Unit"]["Before"].split())
            hook()  # an update applies it again
            hook("--uninstall")
            self.assertFalse(folder.exists())

    def test_old_frame(self):
        with patch.object(soft, "command", return_value=json.dumps({"__MONOTONIC_TIMESTAMP": "123", "MESSAGE": "bros-greeter-frame"})):
            self.assertFalse(soft.drawn(123, 500))
            self.assertTrue(soft.drawn(122, 500))

    def test_embedded_theme(self):
        data = json.dumps({"__MONOTONIC_TIMESTAMP": "123", "MESSAGE": "Fallback to embedded theme"})
        for log in ("", "Message received from greeter: Connect"):
            with (patch.object(soft, "command", side_effect=[data, log]), patch.object(soft, "invocation")):
                self.assertEqual(soft.drawn(122, 500), bool(log))

    def simulate(self, rows, frame, failed=False, stalled=False, prompt=False):
        clock = [0]
        def sleep(duration):
            clock[0] += duration
        with (patch.object(soft, "LIMIT", 2), patch.object(soft, "progress"), patch.object(soft.socket, "socket"),
              patch.dict(soft.os.environ, NOTIFY_SOCKET="/test"), patch.object(soft.pwd, "getpwnam"),
              patch.object(soft.time, "sleep", side_effect=sleep),
              patch.object(soft.time, "monotonic", side_effect=lambda: clock[0]),
              patch.object(soft.os, "sync"), patch.object(soft, "sessions", return_value=rows) as sessions,
              patch.object(soft, "reboots", side_effect=lambda: int(not stalled and clock[0] >= 90)),
              patch.object(signin_check, "startup_console", return_value=False),
              patch.object(signin_check, "password_pending", side_effect=lambda: prompt and clock[0] < 130),
              patch.object(soft, "drawn", return_value=frame), patch.object(soft, "command") as cmd):
            if failed:
                cmd.side_effect = [subprocess.TimeoutExpired("stub", 4), ""]
            soft.guard()
            if stalled:
                sessions.assert_not_called()
            self.assertEqual(clock[0], (150 if stalled else (130 if prompt else 90)) + (30 if stalled else 32) * bool(cmd.call_count))
            return [call.args for call in cmd.call_args_list]

    def test_progress_screen(self):
        import recovery
        from PIL import Image
        with patch.object(Image, "open", return_value=Image.new("RGBA", (1, 1))):
            for width, height in ((800, 600), (1920, 1080)):
                frame = recovery.render((width, height), "soft", 30, (), 0)
                self.assertEqual(frame.size, (width, height))
                self.assertGreater(frame.getextrema()[1][1], 200)
        for value in (1, 30, 60):
            text = recovery.text_frame((80, 25), "soft", value, (), 0).decode()
            self.assertIn("Soft Reset", text)
            self.assertIn("sign-in screen", text)
            self.assertIn(f"BrOS restarts in {value} second", text)
            self.assertNotIn(recovery.KEYS, text)
        with (patch.object(soft, "command", side_effect=FileNotFoundError),
              patch.object(signin_check, "password_pending", return_value=False),
              patch.object(signin_check, "sessions", return_value="greeter") as users,
              patch.object(signin_check, "startup_console", return_value=True),
              patch.object(recovery, "paint", return_value=True) as paint):
            soft.wait_screen(30)
            paint.assert_not_called()
            users.return_value = "empty"
            soft.wait_screen(30)
            paint.assert_called_once()

    def test_fallback(self):
        greeter = [{"class": "greeter", "seat": "seat0"}]
        self.assertFalse(self.simulate(greeter, True))
        self.assertFalse(self.simulate(greeter, True, prompt=True))
        self.assertTrue(self.simulate([{"class": "user"}], False, stalled=True))
        self.assertFalse(self.simulate([{"class": "user"}], False))
        self.assertEqual(self.simulate(greeter, False)[0], ("systemctl", "--no-block", "reboot"))
        self.assertEqual(self.simulate([], False, True)[-1], ("systemctl", "--force", "--force", "reboot"))


if __name__ == "__main__":
    unittest.main()

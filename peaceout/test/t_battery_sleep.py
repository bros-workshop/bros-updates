#!/usr/bin/env python3
"""The battery-sleep helper stays awake on every doubt. The real knock, account and permission were tried in a guest."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import importlib.util
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("battery_sleep", Path(__file__).parents[1] / "root/battery-sleep/battery_sleep.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
PERSON = 1000
PROGRAM = ["sleep:idle", "T3 Code", "Agents are working", "block", PERSON, 42]


class BatterySleep(unittest.TestCase):
    def setUp(self):
        self.supplies = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.supply("AC", type="Mains", online="0")
        self.supply("BAT0", type="Battery", status="Discharging")
        self.supply("mouse", type="Battery", status="Charging", scope="Device")
        self.sessions = [self.session(), self.session(Class="manager", Active=False, Seat=["", "/"])]
        self.blocks = [PROGRAM, ["sleep", "NetworkManager", "", "delay", 0, 1]]
        self.slept = 0
        self.asked = []
        for name, stand_in in (("SUPPLIES", self.supplies), ("PACMAN", str(self.supplies / "db.lck")),
                               ("bus", self.bus), ("props", self.props)):
            self.enterContext(patch.object(helper, name, stand_in))

    def supply(self, name, **facts):
        (self.supplies / name).mkdir(exist_ok=True)
        for fact, value in facts.items():
            (self.supplies / name / fact).write_text(value + "\n")

    def session(self, **changes):
        return {"User": [PERSON, "/"], "Class": "user", "Active": True, "Seat": ["seat0", "/"], "LockedHint": True,
                "Remote": False} | changes

    def bus(self, *args):
        if "ListSessions" in args:
            return [[[str(n), PERSON, "someone", "seat0", n] for n in range(len(self.sessions))]]
        if "ListInhibitors" in args:
            return [self.blocks]
        self.asked.append(args[4:])

    def props(self, service, path, interface):
        if service == helper.LOGIN:
            return self.sessions[path]
        return {"ActiveState": "inactive", "InactiveEnterTimestampMonotonic": self.slept}

    def stays_awake(self, why):
        with self.assertRaisesRegex(helper.No, why):
            helper.look()

    def test_a_locked_laptop_on_battery_past_a_program(self):
        with (patch.object(helper.os, "getuid", return_value=helper.DYNAMIC[0]),
              patch.object(helper.os, "geteuid", return_value=helper.DYNAMIC[0]),
              patch.object(helper.pwd, "getpwuid", side_effect=lambda uid: type("Row", (), {
                  "pw_name": helper.NAME, "pw_dir": str(self.supplies)}))):
            helper.main()
        self.assertEqual(self.asked, [("SuspendWithFlags", "t", "16")])

    def test_only_as_its_own_account(self):
        with self.assertRaisesRegex(helper.No, "own account"):
            helper.main()
        self.assertEqual(self.asked, [])

    def test_power(self):
        for change in ({"AC": {"online": "1"}}, {"BAT0": {"status": "Charging"}}, {"BAT0": {"status": "Full"}}):
            with self.subTest(change):
                self.supply("AC", online="0")
                self.supply("BAT0", status="Discharging")
                for name, facts in change.items():
                    self.supply(name, **facts)
                self.stays_awake("power|battery")

    def test_people(self):
        away = self.session(User=[1001, "/"], Active=False)
        for sessions, why in (([self.session(LockedHint=False)], "not locked"), ([], "one person"),
                              ([self.session(), away], "one person"), ([self.session(Remote=True)], "not locked"),
                              ([self.session(User=[120, "/"])], "system account")):
            with self.subTest(why):
                self.sessions = sessions
                self.stays_awake(why)

    def test_holds(self):
        for block, why in ((["sleep", "x", "y", "block", 0, 1], "the system"), (["idle", "x", "y", "block", 1001, 1], "another account"),
                           (["idle", "noctalia", "Caffeine", "block", PERSON, 1], "Caffeine"),
                           (["sleep", "Big Bro", "Backup", "block", PERSON, 1], "copied")):
            with self.subTest(why):
                self.blocks = [PROGRAM, block]
                self.stays_awake(why)
        self.blocks = [["idle", "a program", "", "block", PERSON, 1]]
        self.stays_awake("ordinary sleep")

    def test_an_update_locks_the_home_folder_on_its_own_disk(self):
        proc, home = self.supplies / "proc", self.supplies / "a home"
        home.mkdir()
        (proc / "self").mkdir(parents=True)
        at = str(home).replace(" ", "\\040")
        (proc / "self/mountinfo").write_text(
            f"1 0 8:2 / / rw - ext4 /dev/x rw\n2 1 0:74 /@home {at} rw - btrfs /dev/y rw\n3 1 0:9 / {at}2 rw - tmpfs t rw\n")
        self.enterContext(patch.object(helper, "PROC", proc))
        self.enterContext(patch.object(helper.pwd, "getpwuid", return_value=type("Row", (), {"pw_dir": str(home)})))
        number = home.stat().st_ino
        for disk, kind, updating in (("00:4a", "FLOCK", True), ("00:09", "FLOCK", False), ("08:02", "FLOCK", False),
                                     ("00:4a", "POSIX", False)):
            with self.subTest(disk=disk, kind=kind):
                (proc / "locks").write_text(f"1: {kind}  ADVISORY  WRITE 42 {disk}:{number} 0 EOF\n")
                self.stays_awake("updating") if updating else helper.look()

    def test_work_in_progress_and_a_recent_sleep(self):
        (self.supplies / "db.lck").symlink_to("nowhere")
        self.stays_awake("installed")
        (self.supplies / "db.lck").unlink()
        self.slept = int((time.clock_gettime(time.CLOCK_MONOTONIC) - 5) * 1e6)
        self.enterContext(patch.object(helper, "nothing_is_installing"))
        self.stays_awake("a moment ago")


if __name__ == "__main__":
    unittest.main()

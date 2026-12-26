"""tools/testguard run python3 -IB reminders/test/t_due.py: set, ring, answer, and what survives a restart."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
os.environ.update(HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1", TZ="America/Los_Angeles")
time.tzset()
sys.path[:0] = [str(ROOT / "reminders"), str(ROOT / "reminders/lib")]
import book, clockwork, due, remind, say, when  # noqa: E401, E402

STAND_IN = """#!/bin/sh
printf '%s' "${0##*/}" >>"$LOG"
printf '\\t%s' "$@" >>"$LOG"
echo >>"$LOG"
case "${0##*/} $*" in
    "noctalia msg notification-quiet") echo "{\\"on\\": ${QUIET:-false}, \\"until\\": 0, \\"revision\\": 1}" ;;
    "noctalia msg plugin"*) exit "${NO_BAR:-0}" ;;
    "systemd-run "*WakeSystem*) exit "${NO_WAKE:-0}" ;;
    "systemd-run "*) exit "${REFUSE:-0}" ;;
    "systemctl --user --quiet is-active "*) exit "${GONE:-0}" ;;
esac
"""


class Reminders(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.log = self.home / "log"
        names = {}
        for tool in ("systemd-run", "systemctl", "noctalia", "notify-send", "busctl", "pw-play"):
            stub = self.home / tool
            stub.write_text(STAND_IN)
            stub.chmod(0o755)
            names["BROS_TIMER_" + tool.upper().replace("-", "_")] = str(stub)
        self.power = self.home / "power"
        (self.power / "BAT0").mkdir(parents=True)
        (self.power / "BAT0/type").write_text("Battery")
        (self.power / "AC").mkdir()
        (self.power / "AC/type").write_text("Mains")
        (self.power / "AC/online").write_text("1")
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=str(self.home / "data"), XDG_RUNTIME_DIR=str(self.home / "run"),
                                     HYPRBRO_STATE=str(self.home / "state"), LOG=str(self.log), BROS_TIMER_POWER=str(self.power), **names))
        os.environ.pop("HYPRBRO_NOCTALIA", None)
        self.now = datetime.now().replace(microsecond=0)

    def calls(self, start=""):
        rows = [line.split("\t") for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return [row for row in rows if " ".join(row).startswith(start)]

    def set(self, what="call Oz", ago=None, **more):
        """One in the file, as if set earlier; `ago` seconds past its time."""
        at = more.pop("at", None) or book.stamp(self.now - timedelta(seconds=ago if ago is not None else -3600))
        item = book.Item(what=what, at="" if more.get("on") else at, **more)
        with book.change() as items:
            items.append(item)
        self.log.unlink(missing_ok=True)
        return item.id

    def get(self, ident):
        return next((i for i in book.read() if i.id == ident), None)

    def say(self, words):
        return say.do(say.hear(words))

    def test_one_is_a_unit_and_a_row(self):
        answer = self.say("remind me the day after tomorrow at 6 pm to call Oz")
        (row,) = json.loads(book.path().read_text())["reminders"]
        day = self.now + timedelta(days=2)
        self.assertEqual((row["what"], row["at"]), ("call Oz", f"{day:%Y-%m-%d} 18:00"))
        (call,) = self.calls("systemd-run")
        self.assertIn(f"--on-calendar={day:%Y-%m-%d} 18:00:00", call)       # no zone: 6 on the wall
        self.assertNotIn("--timer-property=WakeSystem=yes", call)
        self.assertEqual(call[-2:], ["remind", "@ring"])
        self.assertEqual(book.path().stat().st_mode & 0o777, 0o600)
        self.assertIn("6 PM: call Oz.", answer.text)

    def test_a_length_is_a_moment(self):
        self.say("set a timer for ten minutes")
        self.assertTrue(any(a.startswith("--on-calendar=") and a.endswith(" UTC") for a in self.calls("systemd-run")[0]))

    def test_nothing_is_kept_when_systemd_refuses(self):
        with patch.dict(os.environ, REFUSE="1"), self.assertRaises(book.NotSet):
            self.say("remind me the day after tomorrow at 6 pm to call Oz")
        self.assertEqual(book.read(), [])
        ident = self.set()
        with patch.dict(os.environ, REFUSE="1"), self.assertRaises(book.NotSet):
            due.again([ident], self.now + timedelta(days=2))
        self.assertEqual(self.get(ident).at, book.stamp(self.now + timedelta(hours=1)))

    def test_it_stays_until_it_is_answered(self):
        ident = self.set(ago=5)
        self.assertEqual(due.ring(), [ident])
        self.assertEqual(due.ring(), [])                    # it rings once
        self.assertFalse(self.get(ident).late)
        self.assertEqual(self.calls("notify-send"), [])     # the bar has the card
        self.assertEqual([c[-1] for c in self.calls("systemd-run") if "@sound" in c], [ident])
        due.done([ident])
        self.assertFalse(book.path().exists())

    def test_due_while_the_pc_was_off(self):
        ident = self.set(ago=7200)
        with patch.dict(os.environ, GONE="0"):
            due.catch_up()
        self.assertTrue(self.get(ident).late)
        self.assertIn("It was due", due.when_due(self.get(ident), self.now))

    def test_sign_in_sets_the_waiting_ones_again(self):
        ident = self.set()
        unit = self.get(ident).unit
        due.catch_up()
        self.assertEqual(self.calls("systemd-run"), [])     # still there
        real = clockwork.running
        with patch.object(clockwork, "running", lambda name: name != unit and real(name)):
            due.catch_up()
        self.assertEqual(len(self.calls("systemd-run")), 1)
        self.assertNotEqual(self.get(ident).unit, unit)

    def test_a_repeating_one_rings_once_for_all_it_missed(self):
        start = self.now - timedelta(days=20)
        ident = self.set(at=book.stamp(start), every="day")
        self.assertEqual(due.ring(), [ident])
        item = self.get(ident)
        self.assertGreater(item.next(), self.now)
        self.assertLessEqual(item.next() - self.now, timedelta(days=1))
        self.assertLess(self.now - item.rang(), timedelta(days=1))
        due.done([ident])
        self.assertEqual((self.get(ident).due, self.get(ident).every), ("", "day"))

    def test_later_keeps_the_series(self):
        ident = self.set(at=book.stamp(self.now - timedelta(minutes=1)), every="day")
        due.ring()
        (more,) = due.again([ident], when.moment(self.now, 600))
        self.assertEqual((more.every, more.what, len(book.read())), ("", "call Oz", 2))
        self.assertEqual(self.get(ident).due, "")
        self.say("undo the reminder")

    def test_do_not_disturb_holds_it_and_a_loud_one_comes_through(self):
        soft, loud, timer = self.set(ago=5), self.set("leave", ago=5, loud=True), self.set("pizza", ago=5, kind="timer")
        with patch.dict(os.environ, QUIET="true"):
            self.assertEqual(sorted(due.ring()), sorted([loud, timer]))
        self.assertTrue(self.get(soft).held)
        with book.change() as items:
            next(i for i in items if i.id == soft).held = int(time.time())
        self.assertEqual(due.ring(), [soft])                # Do Not Disturb is over
        self.assertFalse(self.get(soft).held)

    def test_an_alarm_may_wake_the_pc(self):
        self.say("wake me at 7 am")
        self.assertIn("--timer-property=WakeSystem=yes", self.calls("systemd-run")[0])
        with patch.dict(os.environ, NO_WAKE="1"):
            self.say("wake me at 8 am")                     # it still rings when the PC is awake
        self.assertEqual(len(book.read()), 2)

    def test_when_i_get_back(self):
        ident = self.set(on="back")
        lock = clockwork.runtime() / "bouncer.sock"
        due.start("back")
        self.assertFalse(self.get(ident).due)               # not before the person left
        lock.touch()
        due.start("back")
        self.assertFalse(self.get(ident).due)
        lock.unlink()
        self.assertEqual(due.start("back"), [ident])
        self.assertTrue(self.get(ident).due)

    def test_when_im_plugged_in(self):
        ident = self.set(on="power")
        self.assertEqual(due.start("power"), [])
        (self.power / "AC/online").write_text("0")
        due.start("power")
        (self.power / "AC/online").write_text("1")
        self.assertEqual(due.start("power"), [ident])

    def test_without_a_bar_it_is_an_ordinary_notice(self):
        self.set(ago=5)
        with patch.dict(os.environ, NO_BAR="1"):
            due.ring()
        self.assertIn("Call Oz", self.calls("notify-send")[0])

    def test_the_lock_screen_hears_no_words(self):
        self.set(ago=5)
        (clockwork.runtime() / "bouncer.sock").touch()
        due.ring()
        (call,) = self.calls("busctl")
        self.assertNotIn("Oz", " ".join(call))
        self.assertEqual(call[-2:], ["s", "reminder"])
        self.set("leave now", ago=5, kind="alarm")
        due.ring()
        self.assertEqual(self.calls("busctl")[-1][-1], "alarm")

    def test_sounds(self):
        clip, usual = due.sounds()[1], due.sounds
        def riding():
            return clip, *usual()[1:]
        for kind, times in (("reminder", 1), ("timer", 3)):
            ident = self.set(ago=5, kind=kind)
            due.ring()
            self.log.unlink()
            with patch.object(time, "sleep", lambda s: None), patch.object(due, "sounds", riding):
                due.sound([ident])
            self.assertEqual(len(self.calls("pw-play")), times, kind)
            due.forget([ident])
        ident = self.set(ago=5, kind="alarm")
        due.ring()
        self.log.unlink()
        def answered(_):
            if len(self.calls("pw-play")) == 7:
                due.done([ident])
        with patch.object(time, "sleep", answered):
            due.sound([ident])
        self.assertEqual(len(self.calls("pw-play")), 7)     # until somebody answers

    def test_a_file_that_does_not_read_is_set_aside(self):
        book.path().parent.mkdir(parents=True)
        for text in ("", "[]", '{"reminders": 3}', '{"reminders": [{"what": "x", "at": "someday"}]}'):
            book.path().write_text(text)
            self.assertEqual(book.read(), [])
        self.say("remind me the day after tomorrow at 6 pm to call Oz")
        self.assertEqual(len(book.read()), 1)
        self.assertTrue(list(book.path().parent.glob("reminders-unread-*.json")))

    def test_six_is_six_on_the_wall_across_the_clock_change(self):
        # Clocks go forward on March 14, 2027 at 2 AM. A time they skip becomes the next real one.
        at = datetime(2027, 3, 13, 18)
        self.assertEqual(when.following("day", at), datetime(2027, 3, 14, 18))
        self.assertEqual(clockwork.spec(datetime(2027, 3, 14, 18)), "2027-03-14 18:00:00")
        self.assertEqual(when.following("day", datetime(2027, 3, 13, 2, 30)), datetime(2027, 3, 14, 3, 30))

    def test_clearing_takes_only_what_was_named(self):
        for words, left in (("clear all my reminders", {"alarm", "timer"}), ("delete my alarms", {"reminder", "timer"}),
                            ("forget all my reminders and alarms", {"timer"}), ("clear everything on my reminders list", set()),
                            ("wipe my reminder list", set())):
            with book.change() as items:
                items.clear()
            for kind in ("reminder", "alarm", "timer"):
                self.set("a", kind=kind)
                self.set("b", kind=kind)
            self.say(words)
            self.assertEqual({i.kind for i in book.read()}, left, words)
            self.say("undo the reminders")
            self.assertEqual(len(book.read()), 6, words)

    def test_a_day_picked_in_the_calendar(self):
        day = (self.now + timedelta(days=40)).replace(hour=15, minute=0, second=0)
        remind.on_day(f"{day:%Y-%m-%d}", "dentist at 3 PM")
        self.assertEqual(book.read()[0].next(), day)
        remind.on_day(f"{day:%Y-%m-%d}", "vet in 20 minutes")
        vet = next(item for item in book.read() if item.what == "vet")
        self.assertLess(when.local(vet.next()), self.now + timedelta(days=1), "the words count more")
        self.say("remind me every Tuesday at 9 to put the bins out")
        self.say("remind me every day at 9 to stretch")
        rows = {row["title"]: row["days"] for row in remind.rows()}
        weekly = [datetime.fromisoformat(d) for d in rows["Put the bins out"]]
        self.assertGreater(len(weekly), 50)
        self.assertEqual({d.weekday() for d in weekly}, {1})
        self.assertEqual(len(rows["Stretch"]), 1)

    def test_the_bar_command(self):
        def bro(*words):
            done = subprocess.run([ROOT / "topshelf/bin/bro-shelf", "timer", *words], capture_output=True, text=True, timeout=60)
            return done.returncode, (done.stdout + done.stderr).strip()
        self.assertEqual(bro(), (0, "No timer is running."))
        self.assertRegex(bro("25m", "pizza")[1], r"^Pizza: 25 minutes, until \d+:?\d* [AP]M\.$|noon|midnight")
        self.assertRegex(bro("90")[1], r"^Timer: 1 hour 30 minutes, until ")
        code, said = bro("off")
        self.assertEqual(code, 64)
        self.assertIn("Pizza, 25 minutes left", said)
        self.assertEqual(bro("off", "pizza"), (0, "Pizza timer canceled."))
        self.assertEqual(bro("off"), (0, "Timer canceled."))
        self.assertEqual(bro("banana")[0], 1)

    def test_a_sentence_in_quotes(self):
        self.assertEqual(remind.spoken(["me the day after tomorrow at 6 pm to call Oz"]), 0)
        self.assertEqual(book.read()[0].what, "call Oz")


if __name__ == "__main__":
    unittest.main()

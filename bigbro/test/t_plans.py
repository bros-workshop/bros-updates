"""tools/testguard run python3 -IB bigbro/test/t_plans.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from dataclasses import replace
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import unittest
from threading import Event
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from t_screen import status
from t_quiet import Switch, quiet
import controls
import diagnose
import screen
import thinking
import words as w

GAME = "My game got choppy after I plugged in the charger"
LOOK = "I messed with the look and hate it, put it back how it was this morning"


class Plans(SessionCase):
    def setUp(self):
        super().setUp()
        os.environ["LINGO_PACMAN_LOG"] = os.devnull

    def test_pin_beats_a_game_but_a_newer_choice_wins(self):
        root = controls.env.state_dir()
        inputs = root / "inputs.json"
        inputs.write_text(json.dumps(dict(inputs=dict(on_ac=True, games=[{"reason": "game window", "class": "Arcade"}]))))
        with patch.dict(os.environ, HYPRBRO_DRY_SEND_INPUTS=str(inputs), HYPRBRO_IN_JAIL="1", HYPRBRO_SEND_DBUS="0"), \
             patch.object(diagnose.stats, "pressure", return_value=dict(cpu=0, io=0, memory=0)):
            self.s.readings.frames[-1].update(cpu=10, ram=None)
            self.owner("bro send auto")
            self.owner("bro send full-send")
            card = self.ask(GAME)
            self.assertIn("Locked In", card["written"])
            self.assertIn("Arcade", card["written"])
            self.assertEqual((root / "send.pin").read_text().strip(), "full-send")
            self.assertEqual(self.approve(card)["kind"], "result")
            self.assertFalse((root / "send.pin").exists())
            self.assertEqual(diagnose.state.send()["level"], "locked-in")
            self.owner("bro send chill")
            self.ask("put it back")
            self.assertEqual(diagnose.state.send()["pin"], "chill")
            self.assertEqual(self.approve(card)["title"], w.EXPIRED)

    def test_deck_at_the_start_of_today_keeps_shared_font(self):
        self.owner("bro deck ride golden-era --no-hooks")
        self.owner("bro deck set fit.font_ui_size 12 --all")
        file = controls.env.lingo_state() / "deck-history"
        file.parent.mkdir(exist_ok=True)
        now = datetime.now()
        file.write_text(f"{now - timedelta(days=1):%FT%T}\thellfire\n{now:%FT%T}\tgolden-era\n")
        card = self.ask(LOOK)
        self.assertEqual(card["target"], "Hellfire")
        self.approve(card)
        self.assertEqual(diagnose.state.deck()["name"], "hellfire")
        self.assertEqual(controls.lookup("style", "font-ui-size").read().value, 12)
        self.ask("put it back")
        self.assertEqual(diagnose.state.deck()["name"], "golden-era")
        file.write_text(f"{now:%FT%T}\tgolden-era\n")
        self.assertNotIn("review", self.ask(LOOK))

    def test_a_plan_never_borrows_the_previous_settings_receipt(self):
        self.owner("bro deck ride golden-era --no-hooks")
        self.owner("bro deck set fit.font_ui_size 9 --all")
        self.assertEqual(self.ask("Hide the battery")["changed"], "bar.show-battery")
        view = self.approve(self.ask("This screen is killing me"))
        self.assertEqual(view["changed"], "style.font-ui-size")
        row = self.s.recent.verified[-1]
        self.assertIn("13 pt", row.name)
        detail = self.pick(self.ask("What settings changed today?"), row.name)
        self.assertNotIn(w.PUT_BACK, [choice["text"] for choice in detail["choices"]])
        self.assertIsNotNone(self.s.plans.undo)
        self.assertIsNotNone(self.s.preferences.undo)

    def test_release_record_must_match_the_active_link(self):
        root = controls.env.state_dir()
        link = root / "lib/release/current"
        commit = "b" * 40
        (link.parent / commit).mkdir(parents=True)
        link.symlink_to(commit)
        record = root / "updates/releases.json"
        record.parent.mkdir()
        with patch.dict(os.environ, HYPRBRO_LIB=str(root / "lib")):
            for revision, days in ((commit, 0), ("a" * 40, 1), (commit, 1)):
                stamp = (datetime.now() - timedelta(days=days)).timestamp()
                os.utime(link, (stamp, stamp), follow_symlinks=False)
                record.write_text(json.dumps(dict(previous={"commit": "c" * 40}, current={"commit": revision, "tag": "v2027.1.80085"})))
                view = self.ask("Something's been off since yesterday")
                self.assertEqual("switched releases to v2027.1.80085" in view["title"], revision == commit and days == 1)

    def test_lingo_package_timeline_ignores_a_newer_change(self):
        log = controls.env.state_dir() / "packages"
        now = datetime.now()
        log.write_text(f"[{now - timedelta(days=1):%FT%T}] [ALPM] upgraded mesa (1 -> 2)\n"
                       f"[{now:%FT%T}] [ALPM] installed test (1)\n")
        os.environ["LINGO_PACMAN_LOG"] = str(log)
        card = self.ask("Something's been off since yesterday")
        self.assertIn("mesa", card["title"])
        self.assertNotIn("test", card["title"])

    def test_busy_reading_does_not_span_a_reused_pid(self):
        frames = self.s.readings.frames
        for tick, birth in enumerate((15, 15, 42, 42), 1):
            entry = dict(pid=31, name="Export", birth=birth, cpu=85)
            frames.append(dict(frames[-1], at=tick, stamp=f"09:40:0{tick}", tasks=[entry]))
        card = self.ask("My fan's screaming and I'm not doing anything")
        self.assertIn("since at least 09:40:03", card["body"])
        self.assertNotIn("09:40:01", card["body"])
        self.assertIn("Export", card["choices"][-1]["text"])

    def test_warmth_skips_a_replacement_timer_on_undo(self):
        st = status()
        writes = []

        def service(verb, *args):
            if verb == "afterglow-on":
                import time
                writes.append("warm")
                until = int(time.time()) + int(args[0]) * 60
                st.update(state="warming", shown={"warmth": .42}, override=dict(mode="on", until=until),
                          next_change=until, outputs=[dict(ok=True)])
            elif verb == "afterglow-resume":
                writes.append("resume")
                st.update(status())
            return st.copy()

        with patch.object(screen.afterglow, "request", service):
            for manual in (False, True):
                writes.clear()
                card = self.ask("I'm reading in bed")
                self.assertFalse(writes)
                self.approve(card)
                self.assertEqual(writes, ["warm"])
                if manual:
                    st["override"]["until"] += 60
                self.ask("put it back")
                self.assertEqual(writes, ["warm"] if manual else ["warm", "resume"])

    def test_general_advice_reads_free_space_and_only_opens_apps_on_click(self):
        self.s.readings.frames[-1]["disk"] = dict(free=17 * 2**30, total=2**36)
        view = self.ask("I play guitar and want to record a song, what do I need?")
        self.assertEqual(view["brief"], "record-a-song")
        self.assertIn("17.0 GiB", view["written"])
        self.assertIsNone(self.s.survey)
        self.assertEqual(len(view["choices"]), 1)
        with patch("preferences.subprocess.Popen") as launch:
            self.ask("first")
            launch.assert_not_called()
            self.pick(view, "Open Apps")
            launch.assert_not_called()
        view = self.ask("I want to record a song")
        with patch("preferences.subprocess.Popen") as launch:
            self.assertTrue(self.pick(view, "Open Apps")["handoff"])
            self.assertEqual(launch.call_args.args[0], [str(controls.ROOT / "bin/bro"), "apps"])

    def test_power_source_selects_the_saved_sleep_delay(self):
        data = {"ac.suspend": 0, "battery.suspend": 600}
        with patch.dict(os.environ, LINGO_SYSFS=str(self.local.parent)), \
             patch.object(diagnose, "command", return_value=json.dumps(data)):
            for plugged, expected in ((True, "Automatic sleep is off"), (False, "10 minutes")):
                with patch.object(diagnose.stats, "on_ac", return_value=plugged):
                    view = self.ask("I have to step out and this takes hours")
                    self.assertIn(expected, view["written"])
                    self.assertNotIn("review", view)

    def test_general_advice_never_reads_privacy_defaults_as_saved(self):
        def reply(running):
            return json.dumps(dict(shell_running=running, saved=dict(weather="on", pictures="off")))

        for running in (False, True):
            with patch.object(diagnose, "command", return_value=reply(running)):
                view = self.ask("Is my information private?")
                self.assertEqual(view["brief"], "is-it-private")
                self.assertEqual("weather" in view["written"], running)
                self.assertNotIn("pictures", view["written"])
                self.assertNotIn("review", view)

    def test_a_topic_alone_cannot_recommend_a_forced_shutdown(self):
        reader = self.s.plans.reader = thinking.Reader()
        with patch.object(reader, "find", return_value=[reader.finder.briefs["spilled-on-it"]]):
            answer = self.ask("What happened to my laptop?")
            self.assertNotIn("power button", answer["written"])
            self.assertNotIn("review", answer)

    def test_guided_choices_keep_their_review_through_a_menu(self):
        switch = Switch()
        reader = self.s.plans.reader = thinking.Reader()
        film = reader.finder.briefs["movie-night"]
        step = thinking.briefs.Step("quiet", "notices.quiet", "notices.resume")
        brief = replace(film, do=[step], missing=[], abilities=["notices.quiet", "notices.resume"],
                        sections={**film.sections, "Look first": "Nothing."})
        with patch.object(quiet, "_call", switch), patch.object(reader, "find", return_value=[brief]):
            for click in (False, True):
                view = self.ask("I could use an hour of peace")
                menu = self.pick(view, "quiet")
                card = self.pick(menu, "25 minutes") if click else self.ask("first")
                self.assertIn("review", card)
                self.assertFalse(switch.writes)
            self.assertEqual(self.approve(card)["kind"], "result")
            self.assertEqual(len(switch.writes), 1)

    def test_unprepared_list_never_starts_on_a_question(self):
        reader = thinking.Reader()
        self.addCleanup(reader.close)
        pair = (Path.home() / "weights", Path.home() / "server")
        for path in pair:
            path.touch()
        with patch.object(thinking, "local_model", return_value=pair), \
             patch.object(thinking, "enough_memory", return_value=True), \
             patch.object(thinking, "idle_on_power", return_value=False), \
             patch.object(thinking, "launch", side_effect=AssertionError("unexpected cold read")):
            thinking.prepare_cache()
            self.assertTrue(reader.find("my fan is screaming"))
            self.assertEqual(reader.finder.by, "words")
            slot = thinking.cache_dir() / "briefs.slot"
            slot.parent.mkdir(parents=True, exist_ok=True)
            slot.write_bytes(b"prepared")
            key = thinking.fingerprint(pair, reader.finder)
            (slot.parent / "ready").write_text(thinking.stamp(key))
            self.assertTrue(thinking.prepared(key))
            pair[0].write_bytes(b"replacement weights")
            self.assertTrue(reader.find("my fan is screaming"))
            slot.write_bytes(b"")
            self.assertFalse(thinking.prepared(key))

    def test_preparation_stops_for_input_and_resumes_only_at_idle(self):
        process, thread = Mock(), Mock()
        process.poll.return_value = None
        thread.is_alive.side_effect = [True, True, True, True, False]
        reader = thinking.Reader()
        self.addCleanup(reader.close)
        signals = []
        def start(pair, *, building):
            self.assertTrue(building)
            reader.process = process
            reader.finder.model = Mock()
            return thread

        with patch.object(thinking, "local_model", return_value=(Path(__file__),)), \
             patch.object(thinking, "enough_memory", return_value=True), \
             patch.object(thinking, "idle_on_power", side_effect=[True, False, True]), \
             patch.object(thinking, "Reader", return_value=reader), patch.object(reader, "start", start), \
             patch.object(thinking, "shutdown", return_value=True), \
             patch.object(thinking.os, "killpg", side_effect=lambda pid, sig: signals.append(sig)):
            folder = thinking.cache_dir()
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "briefs.slot").write_bytes(b"new")
            self.assertTrue(thinking.prepare_cache())
            self.assertEqual(signals, [thinking.signal.SIGSTOP, thinking.signal.SIGCONT])
            self.assertTrue((folder / "ready").exists())

    def test_damaged_list_restarts_once_while_words_answer(self):
        reader = thinking.Reader()
        group = patch.object(thinking.os, "killpg", side_effect=[None, ProcessLookupError, ProcessLookupError])
        probe = group.start()
        self.addCleanup(group.stop)
        self.addCleanup(reader.close)
        pair = ("weights", "server")
        old, new = Mock(), Mock()
        old.poll.return_value = new.poll.return_value = None
        bad, fresh = Mock(), Mock()
        bad.warm.return_value = "damaged"
        warming, resume = Event(), Event()

        def rebuild():
            warming.set()
            resume.wait(5)
            return "read"

        fresh.warm.side_effect = rebuild
        with patch.object(thinking, "launch", side_effect=[old, new]), \
             patch.object(thinking.briefs, "Chooser", side_effect=[bad, fresh]):
            thread = reader.start(pair, building=True)
            try:
                self.assertTrue(warming.wait(3))
                old.kill.assert_called_once()
                old.wait.assert_called_once()
                self.assertEqual(probe.call_count, 2)
                self.assertTrue(reader.find("my fan is screaming"))
                self.assertEqual(reader.finder.by, "words")
                self.assertIsNone(reader.finder.model)
            finally:
                resume.set()
                thread.join(3)
            self.assertIs(reader.finder.model, fresh)
            new.kill.assert_not_called()

    def test_plain_requests_bypass_the_reader_and_low_memory_uses_words(self):
        events = []
        self.s.push = events.append
        with patch.object(thinking, "local_model", return_value=("weights", "server")), \
             patch.object(thinking, "enough_memory", return_value=False), \
             patch.object(thinking, "launch", side_effect=AssertionError("low memory")):
            self.ask("Is Afterglow on?")
            self.ask("Lock the screen")
            self.assertFalse(events)
            self.assertIsNone(self.s.plans.reader)
            self.s.readings.frames[-1]["disk"] = dict(free=12 * 2**20, total=2**36)
            card = self.ask("Something’s been off since yesterday")
            self.assertIn("12 MiB", card["written"])
            self.assertEqual(card["brief"], "something-off")
            self.assertEqual(events, [dict(thinking="start"), dict(thinking="end")])


if __name__ == "__main__":
    unittest.main()

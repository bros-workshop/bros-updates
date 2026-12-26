"""tools/testguard run python3 -IB bigbro/test/t_preferences.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bigbro"))
os.environ.update(HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE="1")
import session
import put_back
import abilities
import controls
from controls import env, lookup, notices
import preferences
import words as w


class SessionCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        overrides = dict(HOME=home, XDG_CONFIG_HOME=home / ".config", XDG_STATE_HOME=home / ".local/state",
                         XDG_DATA_HOME=home / ".local/share", XDG_CACHE_HOME=home / ".cache",
                         HYPRBRO_CONFIG=home / ".config/hyprbro", HYPRBRO_STATE=home / ".local/state/hyprbro",
                         HYPRBRO_DECK=home / ".local/state/hyprbro/deck.json",
                         HYPRBRO_RIG=home / ".config/hyprbro/rig.json")
        scope = patch.dict(os.environ, {k: str(v) for k, v in overrides.items()})
        scope.start()
        self.addCleanup(scope.stop)
        env.config_dir().mkdir(parents=True)
        env.state_dir().mkdir(parents=True)
        env.deck_file().write_text(json.dumps({"name": "fixture", "topshelf": {"show_battery": True}}))
        env.rig_file().write_text('{"power":{"battery":true}}')
        self.local = env.config_dir() / "topshelf.json"
        self.toml = env.config_home() / "noctalia/topshelf.toml"
        put_back.path().unlink(missing_ok=True)  # the session folder outlives one test
        self.s = session.Session()
        self.addCleanup(self.s.jobs.clear)
        self.send("open")

    def send(self, action, **args):
        return self.s.receive(dict(type=action, **args)).get("view", {})

    def ask(self, text):
        return self.send("ask", text=text)

    def review(self, text):
        return self.ask("Review " + text)

    def pick(self, view, partial):
        choice = next(item for item in view["choices"] if partial in item["text"])
        return self.send("choose", id=choice["id"])

    def approve(self, card):
        return self.send("approve", review=card["review"])

    def owner(self, command):
        argv = shlex.split(command)
        self.assertEqual(argv[0], "bro")
        result = subprocess.run([str(ROOT / "bin/bro"), *argv[1:]], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout


class Preferences(SessionCase):
    def test_duration_choices_receipt_and_restore_absence(self):
        menu = self.send("choose", id="settings")
        choices = self.pick(menu, "easier to catch")
        self.assertLessEqual(len(choices["choices"]), 3)
        choices = self.ask("Make the notices stay longer.")
        self.assertEqual([c["duration"] for c in choices["choices"]], [125, 150, 200])
        self.assertIsNone(notices.explicit("duration"))
        card = self.review("second")
        self.assertIn("100%", card["source"])
        self.assertIn("150%", card["target"])
        self.assertIn("15 seconds", card["written"])
        self.assertIn(card["target"], card["spoken"])
        self.assertIsNone(notices.explicit("duration"))
        self.send("sample")
        saved = self.approve(card)
        self.assertEqual(saved["kind"], "result")
        self.assertEqual(notices.explicit("duration"), 150)
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        back = self.review("Put it back")
        self.assertEqual(back["command"], "bro reset notices duration")
        self.assertEqual(notices.explicit("duration"), 150)
        self.assertEqual(self.approve(back)["kind"], "result")
        self.assertIsNone(notices.explicit("duration"))
        self.assertIsNone(self.s.preferences.undo)

    def test_saved_default_is_distinct_from_inherited_and_cli_agrees(self):
        notices.save("duration", 100)
        card = self.review("Set notices duration 175")
        answer = self.ask("What’s the bro command for that?")
        self.assertEqual(answer["code"], "bro set notices duration 175")
        self.assertEqual(notices.explicit("duration"), 100)
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        receipt = self.ask(answer["code"])
        self.assertEqual(receipt["command"], answer["code"])
        self.assertIn("175", self.owner("bro get notices duration"))
        back = self.review("put it back")
        self.assertEqual(back["command"], "bro set notices duration 100")
        self.approve(back)
        self.assertEqual(notices.explicit("duration"), 100)
        self.owner(answer["code"])
        self.assertEqual(notices.explicit("duration"), 175)
        self.ask("reset notices duration")
        self.assertIsNone(notices.explicit("duration"))
        self.ask("undo that")
        self.assertEqual(notices.explicit("duration"), 175)

    def test_he_reads_and_changes_his_own_wake_phrase(self):
        import voice_setting
        for question in ("What is your wake phrase?", "What do I say to wake you?", "What is my wake word?"):
            self.assertIn("Hey Bro", self.ask(question)["title"])
        told = self.ask("What is your wake phrase?")
        self.assertEqual((told["spoken"], told["body"]), ("It’s “Hey Bro”.", w.WAKE_PHRASE_OFF))  # he isn't listening yet
        refused = self.ask("Change your wake phrase to thank you")
        self.assertIn("everyday talk", refused["body"])
        self.assertEqual(refused["spoken"], "Not that one. " + refused["body"])  # the reason, whole
        self.assertNotIn("review", refused)
        card = self.ask("Change your wake phrase to hey computer")
        self.assertEqual((card["source"], card["target"]), ("Hey Bro", "Hey Computer"))
        self.assertEqual(card["command"], "bro set bigbro wake phrase Hey Computer")
        self.assertEqual(card["spoken"], "Switch to “Hey Computer”? Press Enter.")
        self.assertEqual(voice_setting.read(), {})
        done = self.approve(card)
        self.assertEqual((done["kind"], done["spoken"]), ("result", "“Hey Computer” it is, once listening is on."))
        self.assertEqual(voice_setting.phrase(), "Hey Computer")
        self.assertIn("Hey Computer", self.owner("bro get bigbro wake phrase"))
        self.assertEqual(self.ask("Change your wake phrase to hey computer")["spoken"], "It’s “Hey Computer” already.")
        back = self.review("put it back")
        self.assertNotIn("Deck", back["body"])
        self.assertEqual(back["spoken"], "Go back to “Hey Bro”? Press Enter.")
        self.assertEqual(self.approve(back)["spoken"], "Back to “Hey Bro”.")
        self.assertEqual(voice_setting.read(), {})
        with patch.object(voice_setting, "wake_available", return_value=True):
            voice_setting.save(True, key="hey_bro")
            heard = self.approve(self.ask("Change your wake phrase to hey computer"))
            self.assertEqual((heard["spoken"], heard["body"]), ("“Hey Computer” it is.", "It works right away."))
            self.approve(self.review("put it back"))
            voice_setting.save(None, key="hey_bro")
        self.assertEqual(voice_setting.read(), {})
        # A picked example saves at once. His usual words are the default, so they leave no saved choice.
        self.assertEqual(self.pick(self.ask("Change your wake phrase"), "Hey Max")["kind"], "result")
        self.assertEqual(voice_setting.read(), {"wake_phrase": "Hey Max"})
        self.approve(self.ask("Change your wake phrase to Hey Bro"))
        self.assertEqual(voice_setting.read(), {})

    def test_notice_choices_previews_and_style(self):
        choices = self.ask("Move notices away from my subtitles.")
        self.assertEqual(len(choices["choices"]), 3)
        self.assertTrue(all(item.get("image", "").startswith(ROOT.as_uri()) for item in choices["choices"]))
        card = self.pick(choices, "Top left")
        self.assertIn("top-left", card["preview"]["image"])
        self.assertEqual(card["kind"], "result")
        self.assertEqual(notices.explicit("position"), "top-left")
        self.ask("undo")
        self.assertIsNone(notices.explicit("position"))
        style = self.review("Bring back the original notice style.")
        self.assertEqual(style["target"], "Original style")
        self.assertEqual(style["command"], "bro set notices enabled off")
        result = self.approve(style)
        self.assertIs(notices.explicit("enabled"), False)
        self.pick(result, w.PUT_BACK)
        self.assertIsNone(notices.explicit("enabled"))

    def test_preview_is_single_use_timed_and_never_approved_by_typing(self):
        for action in ("yes", "do it", "approve", "confirm", "apply", "cancel", "what is the command for that"):
            card = self.review("Set notices duration to 150%")
            self.assertNotIn("review", self.ask(action))
            self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        for event in ("home", "fold", "expire", "defer", "command"):
            card = self.review("Set notices duration 150")
            self.send(event)
            self.assertEqual(self.approve(card)["title"], w.EXPIRED)
            self.send("open")
        card = self.review("Set notices duration 150")
        with patch.object(preferences, "clock", return_value=preferences.clock() + 46):
            self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        self.assertIsNone(notices.explicit("duration"))

    def test_changed_preview_and_changed_undo_do_not_overwrite(self):
        offer = self.ask("make notices stay longer")
        notices.save("duration", 80)
        self.assertEqual(self.pick(offer, "150%")["title"], w.SETTING_STALE)
        card = self.review("set notices duration 150")
        notices.save("duration", 95)
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertEqual(notices.explicit("duration"), 95)
        result = self.ask("set notices duration 180")
        back = self.review("put it back")
        notices.save("duration", 190)
        self.assertEqual(self.approve(back)["title"], w.SETTING_STALE)
        self.assertEqual(notices.explicit("duration"), 190)

    def test_bad_owner_observation_and_false_success(self):
        card = self.review("set notices duration 150")
        with patch.object(notices, "save", return_value=None):
            self.assertEqual(self.approve(card)["title"], w.SETTING_FAILED)
        self.assertIsNone(self.s.preferences.undo)
        notices.config_file().write_text('{"duration":"100"}')
        self.assertEqual(self.ask("make the notices stay longer")["title"], w.SETTING_UNAVAILABLE)
        notices.config_file().write_text("bad")
        self.assertNotIn("review", self.ask("set notices enabled off"))
        self.assertEqual(notices.config_file().read_text(), "bad")

    def test_ability_contracts_are_typed_and_cannot_approve(self):
        for name, spec in abilities.REGISTRY.items():
            self.assertTrue(spec.needs and spec.verify)
            if name in {"screenshots.copy", "words.window", "windows.recover", "awake.lock", "t3.send", "plugged.eject",
                        "do.lock", "do.sleep", "do.shutdown", "do.reboot", "do.logout"}:
                self.assertTrue(spec.changes)
                self.assertIsNone(spec.undo)
            elif spec.changes:
                self.assertIn(spec.undo, abilities.REGISTRY)
        for name, args in (("settings.approve", {}), ("settings.restore", {"review": "yes"}),
                           ("playback.move", dict(app="a", output="b", seconds=True)),
                           ("settings.change", dict(setting="bar.show-battery", value=[])),
                           ("settings.change", dict(setting="notices.duration", value=150, approve=True))):
            with self.assertRaises(ValueError):
                self.s.plan(name, **args)
        proposal = self.s.plan("settings.change", setting="notices.duration", value=150)
        self.assertIn("review", proposal)
        self.assertIsNone(notices.explicit("duration"))
        self.s.plan("settings.read", setting="notices.duration")
        self.assertEqual(self.approve(proposal)["title"], w.EXPIRED)
        self.assertIsNone(notices.explicit("duration"))

    def test_password_updates_network_timers_and_invalid_values_never_change(self):
        with patch("subprocess.Popen", side_effect=AssertionError("no command")):
            for text in ("change my password", "change sign in", "install updates", "administrator settings",
                         "set bar viz true", "set bar weather true", "set bar peace false", "set bar extra-end ls",
                         "hide the battery for 20 minutes", "set notices duration 9999", "set notices duration nan",
                         "set bar profile $(touch danger)", "set bar show-battery false; run me",
                         "delete my largest folder", "set boot timeout 5", "set notices duration 2.5"):
                with self.subTest(text=text):
                    self.assertNotIn("review", self.ask(text))
        self.assertFalse(self.local.exists())
        self.assertFalse(notices.config_file().exists())
        with patch("subprocess.Popen") as launch:
            self.ask("change my password")
            self.ask("first")
            launch.assert_not_called()
            self.pick(self.ask("change my password"), "Open")
            self.assertEqual(launch.call_args.args[0], [str(ROOT / "bin/bro"), "studio", "password"])
            self.assertNotIn("shell", launch.call_args.kwargs)

    def test_names_the_window_a_page_opens_in(self):
        for text, title, window, opens in (
                ("change my password", "Open Passwords", "Toggles", ["password"]),
                ("administrator settings", "Open Boot", "Studio", ["boot"]),
                ("set bar peace false", "Open Top Shelf", "Toggles", ["topshelf", "peace"]),
                ("set cursor buttons left", "Open Cursor", "Toggles", ["fit", "buttons"]),
                ("set style nightlight on", "Open Toggles", "Toggles", ["longboard", "noctalia.nightlight"]),
                ("set bar weather true", "Open Top Shelf", "Studio", ["topshelf"])):
            with self.subTest(text=text):
                card = self.ask(text)
                self.assertNotIn("{", card["title"] + card["body"])
                if "Studio" in card["body"] or "Toggles" in card["body"]:
                    self.assertIn(window, card["body"])
                with patch("subprocess.Popen") as launch:
                    self.assertIn(f"I asked {window} to open", self.pick(card, title)["title"])
                self.assertEqual(launch.call_args.args[0][1:], ["studio", *opens])

    def test_battery_real_shelf_layer_and_deck_undo(self):
        question = self.ask("What's the command to hide the battery?")
        self.assertEqual(question["code"], "bro set bar show battery false")
        self.assertIsNone(self.s.preferences.review)
        self.assertFalse(self.local.exists())
        card = self.review("Hide the battery")
        self.assertEqual(card["preview"]["image"].split("/")[-1], "show_battery-false.png")
        self.assertFalse(self.local.exists())
        result = self.approve(card)
        self.assertEqual(result.get("kind"), "result", result)
        self.assertNotIn("ts_cell", self.toml.read_text())
        self.assertIs(json.loads(self.local.read_text())["show_battery"], False)
        back = self.review("put it back")
        self.assertEqual(back["command"], "bro reset bar show battery")
        self.assertEqual(self.approve(back)["kind"], "result")
        self.assertNotIn("show_battery", json.loads(self.local.read_text()))
        self.assertIn("ts_cell", self.toml.read_text())
        self.owner(question["code"])
        self.assertNotIn("ts_cell", self.toml.read_text())

    def test_claude_and_codex_usage(self):
        for line in ("Hide the Claude and Codex usage", "Show my Claude usage", "hide the usage meter"):
            self.assertNotIn("changed", self.ask(line), line)  # no T3 Code, nothing to show
        cache = Path.home() / ".t3/caches/codex.json"
        cache.parent.mkdir(parents=True)
        cache.write_text("{}")
        self.assertEqual(self.ask("Show the Claude and Codex usage").get("changed"), "bar.show-usage")
        for line in ("Hide the Claude and Codex usage", "Hide my Codex usage from the bar", "Turn off the usage meter"):
            result = self.ask(line)
            self.assertEqual(result.get("changed"), "bar.show-usage", (line, result))
            self.assertNotIn("ts_usage", self.toml.read_text())
            back = self.ask("Show the Claude and Codex usage")
            self.assertEqual(back.get("changed"), "bar.show-usage", back)
            self.assertIn("ts_usage", self.toml.read_text())
        for line in ("Don't hide the Claude usage", "How much Claude usage is left?", "hide the Claude and Codex usage if it is low"):
            self.assertNotIn("changed", self.ask(line), line)

    def test_manual_change_at_shelf_write_and_deck_change(self):
        card = self.review("Hide the battery")
        env.deck_file().write_text('{"name":"other"}')
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertFalse(self.local.exists())
        card = self.review("hide the battery")
        run = controls.run_owner

        def manual_change(*args, **kwargs):
            self.local.write_text('{"show_battery":true,"segments":9}')
            return run(*args, **kwargs)

        with patch.object(controls, "run_owner", side_effect=manual_change):
            self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertEqual(json.loads(self.local.read_text()), dict(show_battery=True, segments=9))

        def same_target(*args, **kwargs):
            self.local.write_text('{"show_battery":false,"segments":9}')
            return run(*args, **kwargs)

        with patch.object(controls, "run_owner", side_effect=same_target):
            self.assertEqual(self.ask("Hide the battery")["title"], w.SETTING_STALE)
        self.assertIs(json.loads(self.local.read_text())["show_battery"], False)
        self.assertIsNone(self.s.preferences.undo)

    def test_unknown_storage_and_no_battery(self):
        env.rig_file().write_text('{"power":{"battery":false}}')
        self.assertNotIn("review", self.ask("hide the battery"))
        self.local.write_text("broken")
        self.assertNotIn("review", self.ask("make the meters easier to read"))
        self.assertEqual(self.local.read_text(), "broken")

    def test_shelf_styles_have_real_previews_and_stay_independent(self):
        self.local.write_text(json.dumps(dict(values=False, sparklines=False)))
        caps = env.config_dir() / "caps"
        os.environ["TS_NOCTALIA_CAPS"] = str(caps)
        caps.write_text("")
        self.assertNotIn("review", self.ask("Make notifications appear without that flourish"))
        caps.write_text("prism_toast 1\nprism_controls 1\n")
        for question, partial, key, value in (
            ("Use hearts for the battery level", None, "battery_skin", "hearts"),
            ("Make the meters easier to read", "Rings", "meter_style", "ring"),
            ("Show the actual numbers next to the meters", None, "values", True),
            ("Turn on the sparklines", None, "sparklines", True),
            ("Use each app’s own icon colors", None, "app_icon_style", "original"),
            ("Make notifications appear without that flourish", None, "prism_motion", "still"),
        ):
            with self.subTest(text=question):
                response = self.ask(question)
                card = self.pick(response, partial) if partial else response
                self.assertIn("image", card["preview"])
                self.assertEqual(card.get("kind"), "result", card)
                self.assertEqual(json.loads(self.local.read_text())[key], value)
        self.assertEqual(json.loads(self.local.read_text())["meter_style"], "ring")
        self.assertTrue(json.loads(self.local.read_text())["values"])
        self.assertIn('bros_motion = "still"', self.toml.read_text())

    def test_island_popup_handback(self):
        self.local.write_text(json.dumps(dict(notify_style="island", island=True)))
        card = self.review("Stop the island from popping up")
        self.assertIn("Ordinary notices", card["body"])
        result = self.approve(card)
        self.assertEqual(result.get("kind"), "result", result)
        self.assertNotIn("[notification.filter.topshelf_island]", self.toml.read_text())
        self.assertEqual(self.ask("put it back")["kind"], "result")
        self.assertIn("[notification.filter.topshelf_island]", self.toml.read_text())

    def test_pause_meters_uses_native_readback(self):
        self.owner("bro set bar pause-fullscreen false")
        card = self.review("Stop refreshing the meters behind a fullscreen game")
        self.assertIn("review", card, card)
        result = self.approve(card)
        self.assertEqual(result.get("kind"), "result", result)
        self.assertIs(controls.shelf_read("pause_fullscreen"), True)
        self.ask("put it back")
        self.assertIs(controls.shelf_read("pause_fullscreen"), False)


if __name__ == "__main__":
    unittest.main()

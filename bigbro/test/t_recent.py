"""tools/testguard run python3 -IB bigbro/test/t_recent.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
import sys
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase, env, notices
from lingo import stats
import recent
import recent_data as data
import words as w


class Timeline(SessionCase):
    def setUp(self):
        super().setUp()
        self.now = datetime.now().replace(microsecond=0)
        self.today = self.now.replace(hour=0, minute=0, second=0)
        self.yesterday = self.today - timedelta(seconds=1)
        self.deck = env.lingo_state() / "deck-history"
        self.level = env.lingo_state() / "send-history"
        self.deck.parent.mkdir(exist_ok=True, parents=True)
        self.log = Path.home() / "packages"
        self.log.touch()
        self.rows = []
        for hook in (patch.dict(os.environ, LINGO_PACMAN_LOG=str(self.log)),
                     patch.object(data, "flatpak_events", side_effect=lambda since: self.rows),
                     patch.object(data.app_names, "desktop_names", return_value={"firefox": "Firefox",
                                                                             "org.gimp.gimp": "GIMP"})):
            hook.start()
            self.addCleanup(hook.stop)

    def write(self, path, text, when):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)
        os.utime(path, (when.timestamp(), when.timestamp()))

    def package(self, at, verb, name, version):
        with self.log.open("a") as output:
            print(f"[{at.astimezone().isoformat()}] [ALPM] {verb} {name} ({version})", file=output)

    def test_local_dates_owner_names_and_empty_day(self):
        self.assertEqual(self.ask("What changed today?")["title"], w.RECENT_NONE)
        self.deck.write_text(f"{self.yesterday.isoformat()}\tGolden Era\n")
        self.level.write_text(f"{self.today.isoformat()}\tchill\n")
        menu = self.send("choose", id="settings")
        both = self.pick(menu, w.RECENT)
        self.assertIn("Chill", both["written"])
        self.assertIn("Golden Era", both["written"])
        self.assertEqual(both["command"], "bro changes")
        today = self.ask("What changed on my computer today?")
        self.assertIn("Chill", today["written"])
        self.assertNotIn("Golden Era", today["written"])
        self.assertIn("12:00 AM", today["written"])
        yesterday = self.ask("what changed yesterday")
        self.assertIn("Golden Era", yesterday["written"])
        self.assertNotIn("Chill", yesterday["written"])
        detail = self.pick(yesterday, "Golden Era")
        self.assertIn(w.RECENT_DECKS, detail["written"])
        self.assertNotIn("review", detail)

    def test_local_settings_and_update_stamps_claim_only_what_was_recorded(self):
        updates = env.state_dir() / "updates/releases.json"
        self.write(updates, json.dumps({"current": {"tag": "v2026.12.1", "source": "DO-NOT-DISPLAY"}}), self.today)
        self.write(self.local, "PRIVATE", self.today)
        card = self.ask("What changed?")
        self.assertIn("BrOS 2026.12.1 is installed", card["written"])
        self.assertNotIn("DO-NOT-DISPLAY", str(card))
        self.assertIn("Top Shelf", card["written"])
        self.assertNotIn("PRIVATE", str(card))
        update = self.pick(card, "BrOS")
        self.assertIn(w.RECENT_RELEASE_TIP, update["written"])
        with patch("subprocess.Popen") as launch:
            self.assertTrue(self.pick(update, "Open Updates")["handoff"])
            self.assertEqual(launch.call_args.args[0][1:], ["studio", "updates"])
        card = self.ask("what settings changed today")
        self.assertNotIn("2026.12.1", card["written"])
        self.assertIn(w.RECENT_FILE_TIP, self.pick(card, "Top Shelf")["written"])
        self.write(updates, '{"current":{"tag":"v2026.12.2"},"previous":{"tag":"v2026.12.1"}}', self.today)
        self.assertIn("BrOS updated to 2026.12.2", self.ask("what changed")["written"])
        self.write(updates, '{"current":{"tag":"v2026.12.2"},"pending":{"step":"install"}}', self.today)
        pending = self.ask("what changed")
        self.assertIn(w.RECENT_GAP["updates"], pending["written"])
        self.assertNotIn("2026.12.2", pending["written"])

    def test_only_the_matching_open_receipt_can_put_a_setting_back(self):
        result = self.ask("Hide the battery")
        self.assertEqual(result["changed"], "bar.show-battery")
        card = self.ask("what did I change today")
        self.assertIn(result["title"], card["written"])
        detail = self.pick(card, result["title"])
        self.assertEqual(detail["body"], "Was Shown")
        self.assertIn(w.PUT_BACK, detail["written"])
        self.pick(detail, w.PUT_BACK)
        self.assertNotIn("show_battery", json.loads(self.local.read_text()))
        self.send("fold")
        self.send("open")
        self.assertNotIn(result["title"], self.ask("what changed")["written"])

    def test_earlier_rows_and_later_manual_changes_cannot_replay_an_undo(self):
        earlier = self.ask("Hide the battery")
        latest = self.ask("set notices duration 150")
        old = self.pick(self.ask("what settings changed today"), earlier["title"])
        self.assertNotIn(w.PUT_BACK, old["written"])
        detail = self.pick(self.ask("what settings changed today"), latest["title"])
        notices.save("duration", 190)
        self.assertEqual(self.pick(detail, w.PUT_BACK)["title"], w.SETTING_STALE)
        self.assertEqual(notices.explicit("duration"), 190)
        self.assertIs(json.loads(self.local.read_text())["show_battery"], False)

    def test_log_text_cannot_launch_or_become_an_undo(self):
        self.deck.write_text(f"{self.now.isoformat()}\tName; arbitrary text\n")
        self.level.write_text(f"{self.now.isoformat()}\t$(command)\n")
        self.package(self.now, "installed", "bad;command", "2")
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected command")):
            card = self.ask("What changed recently?")
            self.assertNotIn("$(command)", str(card))
            self.assertNotIn("bad;command", str(card))
            detail = self.pick(card, "Name;")
            self.assertNotIn(w.PUT_BACK, detail["written"])
            self.assertEqual(detail["command"], "bro changes")
            self.assertNotIn("review", detail)

    def test_flatpak_and_native_apps_are_distinct_from_packages(self):
        self.rows.extend((f"{self.now.isoformat()}\tinstall\tapp/org.gimp.GIMP/x86_64/stable",
                          f"{self.now.isoformat()}\tinstall\truntime/ignore/x86_64/stable",
                          "bad\tinstall\tapp/Ignore/x86_64/stable"))
        self.package(self.now, "installed", "firefox", "130-2")
        self.package(self.now, "upgraded", "mesa", "1 -> 2")
        self.package(self.now, "upgraded", "linux", "6.18 -> 6.19")
        card = self.ask("what apps did I install today")
        self.assertIn("GIMP installed", card["written"])
        self.assertIn("Firefox installed", card["written"])
        self.assertNotIn("ignore", card["written"].lower())
        self.assertNotIn("packages updated", card["written"])
        packages = self.pick(self.ask("What was updated?"), "2 packages updated")
        self.assertIn("linux  6.18 -> 6.19", packages["body"])
        self.assertIn("mesa  1 -> 2", packages["body"])

    def test_large_update_keeps_kernel_and_graphics_visible(self):
        for name in [f"linux-firmware-{i}" for i in range(11)] + ["linux-lts", "mesa", "vulkan-radeon"]:
            self.package(self.now, "upgraded", name, "1 -> 2")
        body = self.pick(self.ask("What was updated?"), "14 packages updated")["body"]
        self.assertIn("linux-lts  1 -> 2\nmesa  1 -> 2\nvulkan-radeon  1 -> 2\nlinux-firmware-0  1 -> 2", body)
        self.assertNotIn("linux-firmware-10", body)

    def test_old_and_future_events_missing_logs_and_blocking_special_files(self):
        self.package(self.now - timedelta(days=4), "removed", "old", "1")
        self.package(self.now + timedelta(hours=1), "installed", "tomorrow", "1")
        self.assertEqual(self.ask("what changed")["title"], w.RECENT_NONE)
        self.log.rename(self.log.with_suffix(".old"))
        os.mkfifo(self.level)
        with patch.object(data, "flatpak_events", side_effect=subprocess.TimeoutExpired("flatpak", 1)):
            view = self.ask("What changed?")
            for area in ("packages", "settings", "apps"):
                self.assertIn(w.RECENT_GAP[area], view["written"])
        self.assertNotIn("review", view)

    def test_page_boundaries_and_commands_do_not_repeat_an_action(self):
        for i in range(8):
            self.package(self.now - timedelta(minutes=i), "installed", f"test-{i}", "1")
        first = self.ask("bro what changed")
        self.assertIn("test-0", first["written"])
        page = self.pick(first, w.RECENT_MORE)
        self.assertNotIn("test-0", page["written"])
        self.assertIn("test-7", page["written"])
        self.assertIn("test-0", self.pick(page, w.RECENT_FIRST)["written"])
        self.assertEqual(self.ask("what is the command for that?")["code"], "bro changes")
        with self.assertRaises(ValueError):
            self.s.plan("changes.filter", period="2020", category="something")

    def test_cli_event_records_keep_their_text_and_undo_contract(self):
        self.deck.write_text(f"{self.now.isoformat()}\tGolden Era\n")
        self.level.write_text(f"{self.now.isoformat()}\tchill\n")
        self.package(self.now, "upgraded", "hyprland", "1 -> 2")
        events = [(what, undo) for _, what, undo in stats._events()]
        self.assertIn(("rode the **Golden Era** deck", "bro undo"), events)
        self.assertIn(("power level → **chill**", ""), events)
        self.assertIn(("package upgraded: hyprland 1 -> 2", "pkg"), events)
        self.assertTrue(any(e.name == "hyprland" and e.kind == "upgraded" for e in stats.change_records()))


if __name__ == "__main__":
    unittest.main()

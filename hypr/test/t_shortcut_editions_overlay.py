"""Guarded shortcut edition tests. No session, display, compositor or external app."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "hypr/scripts"), str(REPO / "core/test")]
import shortcuts as overlay
from t_shortcut_migrate import EMPTY_EDITION, SAMPLE_EDITIONS, V1_OVERRIDES, World, four_cases_text


class EditionTests(unittest.TestCase):
    def profile(self, editions=SAMPLE_EDITIONS, overrides=V1_OVERRIDES, edited=False):
        """A disposable 12.0 account. Use the real installed command path and the real bro dispatcher."""
        world = World(editions=editions).profile_12_0(
            overrides=overrides, binds_text=four_cases_text() if edited else None)
        self.assertEqual(world.upgrade().returncode, 0)
        shutil.copyfile(world.root / "hypr/config/shortcut-editions.json",
                        world.hypr / "config/shortcut-editions.json")
        home = world.dir / "home"
        (home / ".local/bin").mkdir(parents=True)
        (home / ".local/bin/bro").symlink_to(REPO / "bin/bro")
        env = dict(HYPRBRO_NO_LIVE="1", HYPRBRO_ROOT=str(REPO), HYPRBRO_HYPR=str(world.hypr),
                   HYPRBRO_STATE=str(world.state), HYPRBRO_CONFIG=str(home / ".config/hyprbro"),
                   HYPRBRO_LIB=str(home / ".local/lib/hyprbro"), HYPRLAND_INSTANCE_SIGNATURE="",
                   HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_STATE_HOME=str(home / ".local/state"),
                   XDG_DATA_HOME=str(home / ".local/share"), XDG_CACHE_HOME=str(home / ".cache"))
        self.enterContext(patch.dict(os.environ, env))
        return world

    @staticmethod
    def live(edition=2, newest=2, **row):
        entry = dict(slot="apps.editor", effective="SUPER + ALT + T", live=True, disabled=False)
        return dict(edition=edition, newest_edition=newest, binds=[entry | row])

    def test_unchanged_map_is_quiet(self):
        self.profile(editions=EMPTY_EDITION)
        status = overlay.shortcut_status()
        self.assertEqual(status["newest"], 1)
        self.assertIsNone(overlay.edition_report(status, self.live(1, 1)))
        self.assertFalse(overlay.switch_shortcuts(status, "old"))

    def test_new_baseline_explains_what_happened_to_my_shortcuts(self):
        self.profile(editions=None)
        status = overlay.shortcut_status()
        self.assertEqual((status["edition"], status["newest"]), (2, 2))
        self.assertTrue(status["reset_personal"])
        report = overlay.edition_report(status, self.live())
        self.assertIn("shortcuts and additions are saved", report.summary)
        self.assertIn("new shortcuts", report.title)
        self.assertIn(("Studio", "Super + Shift + X", "Super + S"), report.changes)
        self.assertIn(("Toggles", "No key", "Super + T"), report.changes)
        self.assertIn(("Big Bro", "No key", "Super + B"), report.changes)
        self.assertIn(("Pad", "No key", "Alt + N"), report.changes)
        self.assertIn(("Scratchpad", "Super + S", "No key"), report.changes)
        self.assertIn(("WordCraft", "No key", "Alt + W"), report.changes)
        self.assertIn(("Editor", "Super + T", "No key"), report.changes)
        self.assertIn(("Talk to type", "No key", "Super + E"), report.changes)
        self.assertEqual(len(report.changes), 17)
        self.assertEqual(overlay.switch_target(status), "old")
        self.assertIn("keeps your new map", overlay.switch_summary(status, "old"))
        self.assertTrue(overlay.switch_shortcuts(status, "old"))
        restored = overlay.shortcut_status()
        self.assertEqual(overlay.switch_target(restored), "new")
        self.assertIn("stay with that map", overlay.switch_summary(restored, "new"))

    def test_one_write_per_approved_direction_and_byte_exact_round_trip(self):
        world = self.profile()
        before = world.overrides.read_bytes()
        with patch.object(overlay, "shortcut_command", wraps=overlay.shortcut_command) as run:
            current = overlay.shortcut_status()
            self.assertEqual(current, json.loads(world.run("status", "--json").stdout))
            card = overlay.edition_report(current, self.live(effective="SUPER + U"))
            self.assertNotIn("moved", card.title)
            self.assertIn("Super + U", card.summary)
            self.assertIn(current["how_back"], " ".join(card.details))
            self.assertFalse(overlay.switch_shortcuts(current, "new"))
            self.assertTrue(overlay.switch_shortcuts(current, card.target))
            old = overlay.shortcut_status()
            self.assertEqual(old["edition"], 1)
            card = overlay.edition_report(old, self.live(1))
            self.assertNotIn("moved", card.title)
            self.assertEqual(card.target, "new")
            self.assertIn(old["how_forward"], " ".join(card.details))
            self.assertTrue(overlay.switch_shortcuts(old, card.target))
            self.assertEqual(overlay.shortcut_status(), current)
            self.assertEqual(world.overrides.read_bytes(), before)
            self.assertEqual(run.call_args_list, [call(arg) for arg in
                             ("--json", "--json", "old", "--json", "--json", "new", "--json")])

    def test_only_a_real_move_gets_the_moved_title(self):
        self.profile(overrides=None)
        current = overlay.shortcut_status()
        card = overlay.edition_report(current, self.live())
        self.assertIn("moved", card.title)
        self.assertIn("Super + T  →  Super + Alt + T", card.summary)
        for row in (dict(disabled=True), dict(live=False), dict(effective="ALT + Y"), dict(slot="other")):
            self.assertNotIn("moved", overlay.edition_report(current, self.live(**row)).title)
        same = dict(current["moved"][0], to=current["moved"][0]["from"])
        for change in (dict(snapshot=None), dict(moved=[]), dict(moved=[same]),
                       dict(how_back=None), dict(how_forward="also forward")):
            self.assertIsNone(overlay.edition_report(current | change, self.live()))
        self.assertEqual(overlay.Chip([{"effective": ""}]).key_text, "No key")

    def test_disabled_and_edited(self):
        self.profile(overrides=None, edited=True)
        current = overlay.shortcut_status()
        card = overlay.edition_report(current, self.live(effective="SUPER + Y"))
        self.assertNotIn("moved", card.title)
        self.assertIn("1 line skipped", card.summary)
        for text in ("Super + W turned off", "Super + Y", "carried-from-binds.lua", current["how_back"]):
            self.assertIn(text, "\n".join(card.details))

    def test_original_is_verified_plain_text_and_skips_are_explicit(self):
        world = self.profile(editions=None, edited=True)
        before = world.overrides.read_bytes()
        status = overlay.shortcut_status()
        items = status["left_for_you"]
        original = Path(items[0]["original"])
        self.assertEqual(original, world.snapshots()[0] / "config/binds.lua")
        with patch.object(overlay.subprocess, "run", side_effect=AssertionError("No opener or interpreter")):
            self.assertEqual(overlay.read_original(original), four_cases_text())
            (heading, code, why), = overlay.skipped_lines(items)
            self.assertIn("Line 6", heading)
            self.assertEqual(code, four_cases_text().splitlines()[5])
            self.assertIn("shortcut", why)
            for target in ("old", "new"):
                message = overlay.switch_summary(status, target)
                self.assertIn("won’t apply the edits below automatically", message)
                self.assertNotIn("additions will return", message)
            self.assertEqual(world.overrides.read_bytes(), before)
            copy = original.with_name("copy")
            original.rename(copy)
            original.symlink_to(copy)
            with self.assertRaises(OSError):
                overlay.read_original(original)
            with self.assertRaises(ValueError):
                overlay.read_original(copy)
            original.unlink()
            original.write_text("changed")
            with self.assertRaises(ValueError):
                overlay.read_original(original)

    def test_multiple_edits_and_unknown_baseline(self):
        text = 'hl.bind("<b>&", function() end)'
        edits = [dict(line=42, text=text, why="custom action"), dict(line=60, text="x", why="unknown")]
        rows = list(overlay.skipped_lines(edits))
        self.assertEqual([row[1] for row in rows], [text, "x"])
        self.assertIn("60", rows[1][0])
        (title, code, why), = overlay.skipped_lines([dict(line=0, text="(the whole file)", why="unknown")])
        self.assertIn("Entire", title)
        self.assertEqual(code, "")

    def test_malformed_source_metadata_cannot_start_a_switch(self):
        self.profile(editions=None)
        current = overlay.shortcut_status()
        for item in (dict(line="six"), dict(text=["a"]), dict(original={}), dict(why=3)):
            with patch.object(overlay, "shortcut_command",
                              return_value=json.dumps(current | {"left_for_you": [item]})) as run:
                self.assertIsNone(overlay.shortcut_status())
                run.assert_called_once_with("--json")

    def test_old_map_explains_the_winner_and_the_displaced_action(self):
        self.profile(editions=None, edited=True)
        self.assertTrue(overlay.switch_shortcuts(overlay.shortcut_status(), "old"))
        status = overlay.shortcut_status()
        status["displaced"] = [dict(label="Scratchpad", chord="SUPER + S", now=None,
                                    yours=dict(label="Open my notes"))]
        card = overlay.edition_report(status, self.live(1, effective="SUPER + U"))
        for text in ("Super + S", "Open my notes", "Scratchpad", "needs a key"):
            self.assertIn(text, card.summary)
        details = " ".join(card.details)
        self.assertIn("Super + U", details)
        self.assertNotIn("Super + T  →  Super + Y", details)

    def test_rapid_redo_dismisses_the_previous_result_before_approval(self):
        self.profile(editions=None)
        new = overlay.shortcut_status()
        self.assertTrue(overlay.switch_shortcuts(new, "old"))
        old = overlay.shortcut_status()
        banner = Mock(spec=overlay.EditionBanner)
        banner._dismiss_outcome = overlay.EditionBanner._dismiss_outcome.__get__(banner)
        banner.win = Mock(editing=False, editable=True)
        banner.switching = False
        banner.outcome = None

        def read(status, edition, target, completed=True):
            banner.win.data = self.live(edition)
            banner.pending = target, 2 if target == "old" else 1, completed
            overlay.EditionBanner._read(banner, banner.win.data, status)
            banner.win.toasts.add_toast.assert_called_with(banner.outcome)

        with patch.object(overlay.Adw, "Toast", side_effect=lambda **kw: Mock(**kw)), \
                patch.object(overlay.Adw, "AlertDialog") as alert:
            read(old, 1, "old")
            previous = banner.outcome
            self.assertIn("old shortcuts", previous.title)
            alert.return_value.present.side_effect = lambda *_: previous.dismiss.assert_called_once()
            overlay.EditionBanner._confirm(banner, old, banner.win.data, "new")
            alert.return_value.present.assert_called_once()
            self.assertIsNone(banner.outcome)
            read(new, 2, "new")
            self.assertIn("new shortcuts", banner.outcome.title)
            for status, edition, completed in ((new, 2, False), (new, 1, True), (old, 1, True), (None, 2, True)):
                read(status, edition, "new", completed)
                self.assertIn("Couldn’t confirm", banner.outcome.title)

    def test_displaced_with_and_without_a_fallback(self):
        self.profile(overrides=None)
        current = overlay.shortcut_status()
        for now, text in (("ALT + Y", "Use Alt + Y"), (None, "Choose another key")):
            current["displaced"] = [dict(label="Editor", chord="SUPER + ALT + T", now=now)]
            card = overlay.edition_report(current, self.live(effective=now or ""))
            self.assertIn("key conflict", card.summary)
            self.assertIn(text, " ".join(card.details))
            self.assertNotIn("moved", card.title)

    def test_failed_reload_and_broken_profile_do_not_offer_a_switch(self):
        self.profile()
        current = overlay.shortcut_status()
        for status, live in ((current, self.live(1)), (None, self.live()), (current | dict(error="failed"), self.live()),
                             (current | dict(overrides_error="broken"), self.live())):
            report = overlay.edition_report(status, live)
            self.assertTrue(report.retry)
            self.assertFalse(report.target)
            self.assertNotIn("moved", report.title)
        self.assertTrue(overlay.edition_report(current, self.live(1)).mismatch)

    def test_unavailable_or_changed_status_never_writes(self):
        self.profile()
        current = overlay.shortcut_status()
        for answer in (FileNotFoundError(), subprocess.TimeoutExpired("bro", 6), b"bad JSON", b"{}",
                       b'{"edition": true}', b"[]", json.dumps(current | {"snapshot": "another copy"})):
            with patch.object(overlay, "shortcut_command", side_effect=[answer]) as run:
                self.assertFalse(overlay.switch_shortcuts(current, "old"))
                run.assert_called_once_with("--json")
        with patch.object(overlay, "shortcut_command") as run:
            self.assertFalse(overlay.switch_shortcuts(None, "old"))
            self.assertFalse(overlay.switch_shortcuts(current, "notice"))
            run.assert_not_called()

    def test_failed_switch_is_not_retried(self):
        self.profile()
        current = overlay.shortcut_status()
        with patch.object(overlay, "shortcut_command",
                          side_effect=[json.dumps(current), subprocess.CalledProcessError(1, "bro")]) as run:
            self.assertFalse(overlay.switch_shortcuts(current, "old"))
            self.assertEqual(run.call_args_list, [call("--json"), call("old")])


if __name__ == "__main__":
    unittest.main(verbosity=2)

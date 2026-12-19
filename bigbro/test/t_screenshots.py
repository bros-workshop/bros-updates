"""tools/testguard run python3 -IB bigbro/test/t_screenshots.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import base64
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import capture_files as files
import screenshots
import words as w


class Pictures(SessionCase):
    def setUp(self):
        super().setUp()
        self.saved = screenshots.region_path()
        self.saved.mkdir(parents=True)
        self.folder = Path.home() / "Art & design"
        self.folder.mkdir()
        self.config = dict(directory=str(self.folder))
        self.calls = []
        run = subprocess.run

        def record(args, **kw):
            if args[0] in {"gio", "/usr/bin/busctl"}:
                self.calls.append(args)
                return subprocess.CompletedProcess(args, 0)
            return run(args, **kw)

        for change in (patch.object(screenshots, "settings", lambda: self.config),
                       patch.object(files, "copy_image", self.copy), patch.object(subprocess, "run", record)):
            change.start()
            self.addCleanup(change.stop)
        self.one = self.save(self.saved / "screenshot_20261216_134801-region.png")

    @staticmethod
    def save(path):
        Image.new("RGB", (1600, 1000), (41, 99, 214)).save(path)
        return path

    def copy(self, target, source):
        self.calls.append(["copy", target.mime, source.read()])
        return True

    def test_picture_actions_only_on_demand(self):
        view = self.pick(self.send("choose", id="space"), "Screenshots")
        self.assertEqual(view["ability"], "screenshots.folder")
        self.assertIn("~/Pictures/Screenshots", view["body"])
        self.assertIn("Ctrl+V", view["written"])
        self.assertEqual([item["text"] for item in view["choices"] if item.get("inline")],
                         ["Open", "Copy", "Show in folder"])
        prefix, data = view["shotImage"].split(",")
        self.assertEqual(prefix, "data:image/png;base64")
        with Image.open(io.BytesIO(base64.b64decode(data))) as preview:
            self.assertEqual(preview.size, (749, 468))
        self.assertEqual(self.ask("What's the command for that?")["code"], w.SHOT_COMMAND)
        self.assertFalse(self.calls)
        view = self.ask("Where did my screenshot go?")
        copied = self.pick(view, "Copy")
        self.assertIn("Ctrl+V", copied["written"])
        self.assertEqual(self.calls, [["copy", "image/png", self.one.read_bytes()]])
        self.assertTrue(self.pick(copied, "Show in folder")["handoff"])
        self.assertEqual(self.calls[-1][-5:], ["ShowItems", "ass", "1", self.one.as_uri(), ""])
        self.assertTrue(self.ask("Open my last screenshot")["handoff"])
        self.assertEqual(self.calls[-1], ["gio", "open", self.one.as_uri()])

    def test_print_does_not_pretend_an_old_file_is_your_clipboard(self):
        for prompt in ("I pressed Print", "What did Print Screen do?", "Where did PrtSc save my screenshot?"):
            view = self.ask(prompt)
            self.assertIn("Ctrl+V", view["written"], prompt)
            self.assertNotIn("shotImage", view)
        for prompt in ("I pressed Shift+Print", "I can't find my screenshot", "show my last screen shot",
                       "I took a screenshot and it disappeared", "Where are my screenshots?"):
            self.assertIn("shotImage", self.ask(prompt), prompt)
        self.assertNotIn("shotImage", self.ask("What does Super+Print do?"))
        self.assertFalse(self.calls)

    def test_newest_across_locations_never_a_personal_photo(self):
        photo = self.save(self.folder / "my holiday.png")
        shot = self.save(self.folder / "screenshot_20261216_134810-2.jpg")
        os.utime(self.one, (1, 1))
        os.utime(photo, (2**31, 2**31))
        view = self.ask("I lost my screenshot.")
        self.assertIn("~/Art & design", view["body"])
        self.pick(view, "Copy")
        self.assertEqual(self.calls, [["copy", "image/jpeg", shot.read_bytes()]])
        self.pick(self.ask("Where is my region screenshot?"), "Open")
        self.assertEqual(self.calls[-1], ["gio", "open", self.one.as_uri()])
        self.pick(self.ask("Where did my full screen screenshot go?"), "Show in folder")
        self.assertEqual(self.calls[-1][-2], shot.as_uri())

    def test_review_for_typed_copy_stale_replacement_and_repeat(self):
        view = self.ask("Copy my latest screenshot")
        self.assertIn("Replace", view["title"])
        self.assertIn("shotImage", view)
        self.assertFalse(self.calls)
        self.one.rename(self.saved / "earlier.png")
        self.save(self.one)
        self.assertEqual(self.approve(view)["title"], w.SHOT_GONE)
        self.assertFalse(self.calls)
        view = self.ask("Copy the last screenshot")
        self.assertEqual(self.approve(view)["title"], w.SHOT_COPIED)
        self.assertEqual(self.approve(view)["title"], w.EXPIRED)
        self.assertEqual(len(self.calls), 1)

    def test_buttons_only_refer_to_the_picture_shown(self):
        view = self.ask("Where did my screenshot go?")
        self.save(self.saved / "screenshot_20261216_154901-region.png")
        self.pick(view, "Open")
        self.assertEqual(self.calls, [["gio", "open", self.one.as_uri()]])
        self.pick(view, "Copy")
        self.assertEqual(len(self.calls), 1)
        view = self.ask("Where did my screenshot go?")
        self.saved.rename(self.saved.with_name("earlier"))
        self.saved.mkdir()
        self.pick(view, "Show in folder")
        self.assertEqual(len(self.calls), 1)

    def test_symlink_unrecognized_data_and_network_mount_never_open(self):
        self.one.rename(self.folder / "photo.png")
        self.one.symlink_to(self.folder / "photo.png")
        self.assertNotIn("shotImage", self.ask("Open my latest screenshot"))
        self.one.unlink()
        self.one.write_bytes(b"\x89PNG\r\n\x1a\n" + b"bad")
        self.assertIn(w.SHOT_UNREADABLE, self.ask("Open my latest screenshot")["written"])
        self.save(self.one)
        with patch.object(files.home_sizes, "mounts", return_value={Path("/"): "ext4", self.saved: "nfs"}):
            self.assertNotIn("shotImage", self.ask("Open my latest screenshot"))
        self.saved.rename(self.saved.with_name("outside"))
        self.saved.symlink_to(self.saved.with_name("outside"))
        self.assertNotIn("shotImage", self.ask("Open my latest screenshot"))
        self.assertFalse(self.calls)

    def test_config_changed_before_folder_handoff(self):
        view = self.ask("Where do full screen screenshots go?")
        self.config["directory"] = str(self.saved)
        self.assertEqual(self.pick(view, "Open Art")["phase"], "failed")
        self.assertFalse(self.calls)
        self.pick(self.ask("Where are screenshots saved?"), w.SHOT_WHERE)
        self.ask("Open Screenshots")
        self.assertEqual(self.calls[-1][-5:], ["ShowFolders", "ass", "1", self.saved.as_uri(), ""])

    def test_no_action_from_a_preview_negation_or_second_clause(self):
        for prompt in ("Don't copy my latest screenshot", "Open my last screenshot and mute the mic",
                       "Review open my latest screenshot", "Copy my last screenshot tomorrow",
                       "what would open my last screenshot do", "open my last screenshot ; rm -rf xyz",
                       "Open ~/Pictures/private.png", "what's the command for show my last screenshot"):
            self.ask(prompt)
            self.assertFalse(self.calls, prompt)

    def test_custom_name_and_unrecognized_pattern_still_open_the_folder(self):
        self.config["filename_pattern"] = "Desk (%Y-%m-%d) %H.%M.%S"
        shot = self.save(self.folder / "Desk (2026-12-16) 12.00.45-3-desktop.png")
        self.pick(self.ask("Show me my latest screenshot"), "Open")
        self.assertEqual(self.calls, [["gio", "open", shot.as_uri()]])
        self.config["filename_pattern"] = "%B %d"
        view = self.ask("Open my last screenshot")
        self.assertNotIn("shotImage", view)
        self.pick(view, "Open Art")
        self.assertEqual(self.calls[-1][-2], self.folder.as_uri())

    def test_unsupported_destination_and_failed_clipboard_check(self):
        for bad in ("relative", "~/../other", "$HOME/$(anything)", "file:/tmp", "//host/photos"):
            self.config["directory"] = bad
            view = self.ask("Where did my full screen screenshot go?")
            self.assertFalse(view["choices"], bad)
        with patch.object(files, "copy_image", return_value=False):
            result = self.pick(self.ask("Show my last screenshot"), "Copy")
            self.assertEqual(result["title"], w.SETTING_FAILED)
            self.assertEqual(result["phase"], "failed")
        self.assertFalse(self.calls)

    def test_long_lived_button_will_not_open_changed_bytes(self):
        view = self.ask("Show my last screenshot")
        with self.one.open("ab") as stream:
            stream.write(b"changed after the preview")
        self.assertEqual(self.pick(view, "Open")["title"], w.SHOT_GONE)
        self.assertFalse(self.calls)

    def test_read_the_running_shortcut_map_and_the_actual_capture_setting(self):
        rows = [dict(action_id=name, original=chord, effective=key, slot=name, live=bool(key))
                for name, chord, key in (("capture.region_to_clipboard", "Print", ""),
                                         ("capture.region_to_file", "SHIFT + Print", "ALT + Print"))]
        with patch.object(screenshots.keys.state, "live_shortcuts", return_value=rows):
            view = self.ask("Where screenshots go")
            self.assertNotIn("Shift+Print", view["written"])
            self.assertIn("Alt+Print", view["written"])
            self.assertNotIn("Ctrl+V", view["written"])
        self.config = dict(save_to_file=False, copy_to_clipboard=True)
        view = self.ask("Where did my full screen screenshot go?")
        self.assertIn("Ctrl+V", view["written"])
        self.assertFalse(view["choices"])
        self.assertFalse(self.calls)


class Settings(unittest.TestCase):
    def test_config_get_is_data_only_and_can_follow_xdg(self):
        raw = "directory = ''\nfilename_pattern = ''\nannotate = false\nsave_to_file = true\npipe_command = 'never run this'"
        with patch.dict(os.environ, HYPRBRO_NOCTALIA="fixture", XDG_PICTURES_DIR="$HOME/Artwork"), \
                patch.object(screenshots.afterglow, "msg", return_value=(True, raw, "")) as owner:
            self.assertEqual(screenshots.directory(screenshots.settings()), Path.home() / "Artwork")
            owner.assert_called_once_with("config-get", "shell.screenshot", timeout=2)
            for bad in ("save_to_file='no'", "directory=7", "bad", "", "filename_pattern=4"):
                owner.return_value = True, bad, ""
                self.assertIsNone(screenshots.settings())


if __name__ == "__main__":
    unittest.main()

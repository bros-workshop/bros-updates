#!/usr/bin/env python3
"""Offline checks for the release-note format, assembly and installed lookup."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from release_names import DISPLAY_NAMES_FILE, format_release, parse_display_names
import whats_new


class WhatsNew(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pending = self.root / "core/whats-new/pending"
        self.pending.mkdir(parents=True)

    def test_places_small_changes_after_features(self):
        (self.pending / "a.toml").write_text('type = "small"\ntext = "A fix."\n')
        (self.pending / "b.toml").write_text(
            'type = "feature"\nheading = "Apps"\nlines = ["Browse apps.", "Keep them current."]\nreach = "bro apps"\n'
        )
        self.assertEqual(whats_new.assemble("v2026.12.1", whats_new.load_pending(self.pending)),
                         "BrOS 2026.12.1\n\nApps\n  Browse apps.\n  Keep them current.\n    bro apps\n"
                         "\nSmaller changes and fixes\n  - A fix.\n")

    def test_a_short_line_goes_under_its_heading(self):
        entry = {"type": "feature", "heading": "Apps", "lines": ["Browse apps.", "Keep them current."], "reach": "bro apps"}
        self.assertIn("Apps\n  Browse apps.", whats_new.assemble("2026.12.1", [entry]))
        self.assertIn("Apps\n  TL;DR: All your apps.\n  Browse apps.", whats_new.assemble("2026.12.1", [entry | {"tldr": "All your apps."}]))

    def test_rejects_bad_entries(self):
        bad = self.pending / "bad.toml"
        for entry in ('type = "small"\ntext = "a\\nb"\n',
                      'type = "small"\ntext = "a"\nextra = true\n',
                      'type = "feature"\nheading = "A"\nlines = ["Only one."]\nreach = "B"\n',
                      'type = "feature"\nheading = "A"\nlines = ["One.", "Two."]\n',
                      'type = "feature"\nheading = "A"\nlines = ["One.", "Two."]\nreach = "B"\ntldr = "' + "x" * 61 + '"\n',
                      'type = "fix"', 'type = ['):
            with self.subTest(entry=entry):
                bad.write_text(entry)
                with self.assertRaisesRegex(ValueError, "bad.toml"):
                    whats_new.load_pending(self.pending)

    def test_active_version_and_missing_notes(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (releases / "2026.12.0.txt").write_text("The signed wording.\n")
        (releases / "2026.12.1.txt").write_text("Notes for another version.\n")
        (self.root / "VERSION").write_text("2026.12.0 Full Send\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(whats_new.installed([], self.root), 0)
        self.assertEqual(out.getvalue(), "The signed wording.\n")
        with self.assertRaisesRegex(ValueError, "No what's-new notes"):
            whats_new.release_text(self.root, "2026.11.3")
        with self.assertRaisesRegex(ValueError, "Invalid BrOS release version"):
            whats_new.release_text(self.root, "../2026.12.0")

    def test_a_skipped_release_is_below_the_installed_one(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        for patch in range(3):
            (releases / f"2026.12.{patch}.txt").write_text(f"Notes {patch}\n")
        (self.root / "VERSION").write_text("2026.12.2 Full Send\n")
        kept = {"tag": "v2026.12.2", "notes": [{"tag": f"v2026.12.{patch}", "text": "kept"} for patch in (2, 1)]}
        for tag, expected in (("v2026.12.2", "Notes 2\n\nNotes 1\n"), ("v2026.12.3", "Notes 2\n")):
            with (self.subTest(tag=tag), mock.patch("update_notes.kept", return_value=kept | {"tag": tag}),
                  contextlib.redirect_stdout(io.StringIO()) as out):
                self.assertEqual(whats_new.installed([], self.root), 0)
                self.assertEqual(out.getvalue(), expected)

    def test_notes_an_update_would_cut_are_refused(self):
        (self.pending / "a.toml").write_text('type = "small"\ntext = "A fix."\n')
        entries = whats_new.load_pending(self.pending)
        with self.assertRaisesRegex(ValueError, "104 lines.*shows 100 lines"):
            whats_new.assemble("v2026.12.1", entries * 101)

    def test_signed_name_changes_heading_without_renaming_notes_or_version(self):
        version = "2027.1.0"
        mapping = self.root / DISPLAY_NAMES_FILE
        mapping.parent.mkdir()
        mapping.write_text('{"v2027.1.0": "1.69"}\n')
        text = whats_new.assemble(f"v{version}", [{"type": "small", "text": "A fix."}], root=self.root)
        self.assertTrue(text.startswith(f"BrOS 1.69 (v{version})\n"))
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (releases / f"{version}.txt").write_text(text)
        (self.root / "VERSION").write_text(f"{version} Full Send\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(whats_new.installed([], self.root), 0)
        self.assertEqual(out.getvalue(), text)
        self.assertEqual((self.root / "VERSION").read_text(), f"{version} Full Send\n")

    def test_reads_notes_archived_with_a_padded_month(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (releases / "2027.01.0.txt").write_text("Previously signed wording.\n")
        self.assertEqual(whats_new.release_text(self.root, "v2027.1.0"), "Previously signed wording.\n")
        self.assertEqual(whats_new.release_text(self.root, "2027.01.0"), "Previously signed wording.\n")

    def test_display_metadata_cannot_add_control_characters_or_noncanonical_tags(self):
        for data in ('{"v2027.01.0": "1.69"}', '{"v2027.1.0": "Bad\\u001b[31m"}',
                     '{"v2027.1.0": "First", "v2027.1.0": "Again"}'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_display_names(data)
        self.assertEqual(format_release("v2027.1.0", "Bad\x1b[31m"), "v2027.1.0")


if __name__ == "__main__":
    unittest.main()

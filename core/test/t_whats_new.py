#!/usr/bin/env python3
"""Offline checks for the release-note format, assembly and installed lookup."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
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

    def test_rejects_bad_entries(self):
        bad = self.pending / "bad.toml"
        for entry in ('type = "small"\ntext = "a\\nb"\n',
                      'type = "small"\ntext = "a"\nextra = true\n',
                      'type = "feature"\nheading = "A"\nlines = ["Only one."]\nreach = "B"\n',
                      'type = "feature"\nheading = "A"\nlines = ["One.", "Two."]\n',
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


if __name__ == "__main__":
    unittest.main()

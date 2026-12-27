#!/usr/bin/env python3
"""Offline checks for the release-note format, assembly and installed lookup."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from release_names import DISPLAY_NAMES_FILE, format_release, parse_display_names
import update_notes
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

    def test_older_updater_only_kept_the_latest_notes(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        for patch in range(4, 8):
            (releases / f"2026.12.{patch}.txt").write_text(f"BrOS 2026.12.{patch}\n")
        (self.root / "VERSION").write_text("2026.12.7 Full Send\n")
        latest = {"tag": "v2026.12.7", "text": "cached"}
        self.enterContext(mock.patch.object(whats_new, "previous_version", return_value="v2026.12.4"))
        for reading in ({}, {"tag": latest["tag"], "notes": [latest]}, {"tag": "v2026.12.8", "notes": []}):
            with (self.subTest(reading=reading), mock.patch("update_notes.kept", return_value=reading),
                  contextlib.redirect_stdout(io.StringIO()) as out):
                self.assertEqual(whats_new.installed([], self.root), 0)
                self.assertEqual(out.getvalue(), "BrOS 2026.12.7\n\nBrOS 2026.12.6\n\nBrOS 2026.12.5\n")
                blocks = whats_new.installed_notes(self.root, "v2026.12.7")
                self.assertEqual([b["tag"] for b in blocks], ["v2026.12.7", "v2026.12.6", "v2026.12.5"])
        # A damaged archive must not hide the installed notes or invent a partial comparison.
        (releases / "2026.12.6.txt").unlink()
        with mock.patch("update_notes.kept", return_value={}):
            self.assertEqual(whats_new.installed_notes(self.root, "2026.12.7"),
                             [{"tag": "v2026.12.7", "text": "BrOS 2026.12.7\n"}])

    def test_history_indexes_only_published_notes_in_numeric_order(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (releases / "2026.12.9.txt").write_text("The first paragraph.\n")
        (releases / "2026.12.10.txt").write_text("Title\n\nOne\n  A line.\n\nTwo\n  A line.\n")
        (releases / "2027.01.0.txt").write_text("Padded.\n")
        signed = "Original.\n\n  Keep the spaces.\n"
        (releases / "2027.1.0.txt").write_text(signed)
        (releases / "2027.13.0.txt").write_text("Invalid.\n")
        (releases / "2027.1.1.txt").symlink_to(releases / "2027.1.0.txt")
        (releases / "draft.txt").write_text("Draft.\n")
        mapping = self.root / DISPLAY_NAMES_FILE
        mapping.parent.mkdir()
        mapping.write_text('{"v2027.1.0":"First light"}')
        with mock.patch("update_notes.kept", side_effect=AssertionError("history read update state")):
            items = whats_new.history(self.root)
            self.assertEqual([item["tag"] for item in items], ["v2027.1.0", "v2026.12.10", "v2026.12.9"])
            self.assertIn("First light", items[0]["preview"])
            self.assertEqual(items[1]["preview"], "One  ·  Two")
            self.assertEqual(items[2]["preview"], "The first paragraph.")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(whats_new.installed(["history"], self.root), 0)
            self.assertIn("2026.12.10", out.getvalue())
            for args in (["v2027.1.0"], ["2027.01.0"], ["in", "2027.1.0"]):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(whats_new.installed(args, self.root), 0)
                self.assertEqual(out.getvalue(), signed)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(whats_new.installed(["2027.1.1"], self.root), 1)

    def test_since_uses_the_installed_ceiling_and_exact_archive_text(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (self.root / "VERSION").write_text("2027.1.420 Full Send\n")
        for number in ("2026.12.9", "2026.12.10", "2027.01.69", "2027.1.69", "2027.1.420", "2027.1.80085"):
            (releases / f"{number}.txt").write_text(f"BrOS {number}\n\n  Original line.\n")
        (releases / "2026.12.10.txt").write_text("An old note without a title.\n")
        expected = ("BrOS 2027.1.420\n\n  Original line.\n\nBrOS 2027.1.69\n\n  Original line.\n\n"
                    "BrOS 2026.12.10\n\nAn old note without a title.\n")
        with mock.patch("update_notes.kept", side_effect=AssertionError("read update state")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(whats_new.installed(["since", "v2026.12.9"], self.root), 0)
            self.assertEqual(out.getvalue(), expected)
            self.assertEqual(whats_new.since(self.root, "2027.01.69", "2027.1.420"), "BrOS 2027.1.420\n\n  Original line.\n")
            self.assertIn("already on", whats_new.since(self.root, "2027.01.420", "2027.1.420"))

    def test_since_refuses_incomplete_or_unknown_ranges_without_partial_output(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (self.root / "VERSION").write_text("2026.12.6 Full Send\n")
        for patch in (4, 6):
            (releases / f"2026.12.{patch}.txt").write_text("Do not print me.\n")
        def refused(args, message):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertNotEqual(whats_new.installed(["since", *args], self.root), 0)
            self.assertEqual(out.getvalue(), "")
            self.assertIn(message, err.getvalue())
        refused([], "Try bro")
        refused(["bad"], "Invalid")
        refused(["2026.12.7"], "newer")
        refused(["2026.12.2"], "No archived notes")
        refused(["2026.12.4"], "Missing release notes for BrOS 2026.12.5")
        for data in (b"  ", b"\xff"):
            (releases / "2026.12.5.txt").write_bytes(data)
            refused(["2026.12.4"], "2026.12.5")
        (releases / "2026.12.6.txt").unlink()
        refused(["2026.12.4"], "2026.12.6")

    def test_topic_summary_beats_an_incidental_mention_only_in_comparisons(self):
        rows = update_notes.rows("Restart for Halfpipe.\n\nHalfpipe uses less graphics time\n"
                                 "  TL;DR: Less work as you scroll.\n  Details here.")
        self.assertEqual(whats_new.search_notes(rows, "Halfpipe"), "Restart for Halfpipe.")
        self.assertEqual(whats_new.search_notes(rows, "Halfpipe", prefer_summary=True),
                         "Halfpipe uses less graphics time — Less work as you scroll.")

    def test_topic_since_checks_the_entire_range_before_filtering(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (self.root / "VERSION").write_text("2026.12.6 Full Send\n")
        for patch in (4, 5, 6, 7):
            (releases / f"2026.12.{patch}.txt").write_text(f"Little Bro {patch} on Wi-Fi.\n")
        with mock.patch("whats_new.previous_version", side_effect=AssertionError("read update state")):
            answer = whats_new.topic_since(self.root, ["Little Bro since v2026.12.4"])
        self.assertEqual(answer.splitlines()[1:3],
                         ["2026.12.6   Little Bro 6 on Wi-Fi.", "2026.12.5   Little Bro 5 on Wi-Fi."])
        self.assertNotIn("Little Bro 4", answer)
        self.assertNotIn("Little Bro 7", answer)
        with mock.patch("whats_new.previous_version", return_value="v2026.12.4"):
            self.assertEqual(whats_new.topic_since(self.root, "wifi since my last update".split()), answer)
        for topic in ("absent", "BrOS 2026.12.5"):
            self.assertIn("No matching notes", whats_new.topic_since(self.root, [topic, "since", "2026.12.4"]))
        (releases / "2026.12.5.txt").unlink()
        for words in ("wifi since 2026.12.4", "since 2026.12.4", "wifi since", "wifi",
                      "wifi since 2026.12.5 since 2026.12.6", "wifi since 2026.12.4 or 2026.12.6"):
            with self.subTest(words=words), contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertNotEqual(whats_new.installed(["for", words], self.root), 0)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("bro show release history", err.getvalue())

    def test_between_uses_only_the_requested_archive_span(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        for patch in (4, 5, 6, 7):
            (releases / f"2026.12.{patch}.txt").write_text(f"BrOS 2026.12.{patch}\n  Note {patch}.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(whats_new.installed(["between", "v2026.12.4", "and", "2026.12.6"], self.root), 0)
        self.assertEqual(out.getvalue(), "BrOS 2026.12.6\n  Note 6.\n\nBrOS 2026.12.5\n  Note 5.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(whats_new.installed(["between", "2026.12.4", "and", "v2026.12.4"], self.root), 0)
        self.assertIn("no changes", out.getvalue())

    def test_between_rejects_bad_ranges_before_printing_notes(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        for patch in (4, 6):
            (releases / f"2026.12.{patch}.txt").write_text("Do not print me.\n")
        for words, message in (
            ("2026.12.4 and", "Try bro"),
            ("2026.12.4 to 2026.12.6", "Try bro"),
            ("bad and 2026.12.6", "Invalid"),
            ("2026.12.6 and 2026.12.4", "older release first"),
            ("2026.12.3 and 2026.12.4", "No archived notes for BrOS 2026.12.3"),
            ("2026.12.6 and 2026.12.7", "No archived notes for BrOS 2026.12.7"),
            ("2026.12.7 and 2026.12.7", "No archived notes for BrOS 2026.12.7"),
            ("2026.12.4 and 2026.12.6", "Missing release notes for BrOS 2026.12.5"),
        ):
            with self.subTest(words=words), contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertNotEqual(whats_new.installed(["between", *words.split()], self.root), 0)
                self.assertEqual(out.getvalue(), "")
                self.assertIn(message, err.getvalue())

    def test_last_update_requires_consistent_local_release_evidence(self):
        store = self.root / "lib/release"
        updates = self.root / "state/updates"
        updates.mkdir(parents=True)
        current, old = store / ("b" * 40), store / ("a" * 12)
        old.mkdir(parents=True)
        notes = current / "core/whats-new/releases"
        notes.mkdir(parents=True)
        (store / "current").symlink_to(current.name)
        (store / "previous").write_text(old.name + "\n")
        (current / "VERSION").write_text("2026.12.6 Full Send\n")
        (old / "VERSION").write_text("2026.12.4 Full Send\n")
        for patch in (4, 5, 6):
            (notes / f"2026.12.{patch}.txt").write_text(f"BrOS 2026.12.{patch}\n")
        self.enterContext(mock.patch.dict(os.environ, HYPRBRO_LIB=str(store.parent), HYPRBRO_STATE=str(updates.parent)))
        self.enterContext(mock.patch("update_notes.kept", side_effect=AssertionError("read an offer")))
        record = updates / "releases.json"
        new = dict(id=current.name, commit=current.name, tag="v2026.12.6")
        previous = dict(id=old.name, commit="a" * 40, tag="v2026.12.4")
        done = dict(current=new, previous=previous)

        def compare(ok=False):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = whats_new.installed(["since", "last"], current)
            self.assertEqual(code, 0 if ok else 1)
            self.assertEqual(out.getvalue(), "BrOS 2026.12.6\n\nBrOS 2026.12.5\n" if ok else "")
            if not ok:
                self.assertIn("bro show release history", err.getvalue())

        compare()
        for change in (done, done | {"previous": previous | {"tag": None}}):
            record.write_text(json.dumps(change))
            compare(ok=True)
        for change in ({"current": new, "undone": new["commit"]}, done | {"pending": {}},
                       done | {"current": new | {"tag": "v2026.12.5"}},
                       done | {"previous": previous | {"tag": "v2026.12.3"}},
                       done | {"previous": previous | {"workbench": True}},
                       done | {"previous": previous | {"commit": new["commit"]}},
                       done | {"previous": None}):
            record.write_text(json.dumps(change))
            compare()
        record.write_text("{")
        compare()
        record.write_text(json.dumps(done))
        (old / "VERSION").unlink()
        compare()
        (old / "VERSION").write_text("2026.12.4 Full Send\n")
        with mock.patch("release_store.read_json", side_effect=[done, done, {"current": new}]):
            compare()
        record.write_text(json.dumps(done))
        (updates / "route.json").write_text("{}")
        compare()
        (updates / "route.json").unlink()
        (store / "previous").write_text(current.name)
        compare()

    def test_search_keeps_the_command_and_shows_one_original_line_per_release(self):
        releases = self.pending.with_name("releases")
        releases.mkdir()
        (releases / "2027.1.2.txt").write_text("BrOS 2027.1.2\n\nBro ride\n  Say bro ride sakura.\n  Or bro ride totality.\n")
        (releases / "2027.1.1.txt").write_text("The first ride today.\n")
        (releases / "2027.1.0.txt").write_text("Try bro ride golden era.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(whats_new.installed(["search", "BRO", "ride"], self.root), 0)
        self.assertEqual(out.getvalue().splitlines()[:2], ["2027.1.2   Say bro ride sakura.",
                                                          "2027.1.0   Try bro ride golden era."])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(whats_new.installed(["search", ".*"], self.root), 0)
        self.assertIn("No matching release notes", out.getvalue())

    def test_search_crosses_wrapped_commands_but_not_list_items_or_sections(self):
        rows = [["text", 2, "Say bro"], ["text", 2, "ride Moonshine."],
                ["text", 2, "- Try another Deck."], ["gap", 0, ""],
                ["heading", 0, "Windows"], ["text", 2, "Open a window."]]
        self.assertEqual(whats_new.search_notes(rows, "bro ride moonshine"), "Say bro ride Moonshine.")
        self.assertIsNone(whats_new.search_notes(rows, "moonshine. - try"))
        self.assertIsNone(whats_new.search_notes(rows, "windows open"))

    def test_topic_spellings_keep_the_original_excerpt_and_other_punctuation(self):
        spellings = ("Wi-Fi", "WiFi", "Wi Fi", "Wi‑Fi", "Wi‐Fi")
        for original in spellings:
            line = f"Home {original} won’t change the sign‑in shortcut."
            for query in spellings:
                self.assertEqual(whats_new.search_notes([["text", 2, line]], f"home {query} won't"), line)
            self.assertEqual(whats_new.search_notes([["text", 2, line]], "sign-in"), line)
        rows = [["text", 2, "Super+G opens Wi"], ["text", 2, "Fi on 2026.12.6."],
                ["text", 2, "- Wi-Fi settings."], ["text", 2, "- Other changes."]]
        self.assertEqual(whats_new.search_notes(rows, "super+g opens wifi on 2026.12.6"),
                         "Super+G opens Wi Fi on 2026.12.6.")
        for query in ("super g", "superg", "2026 12 6", "2026126", "wifi settings. - other", "wi.fi"):
            self.assertIsNone(whats_new.search_notes(rows, query))
        for text in ("Kiwi fields", "Wi fingerprint", "Wi/Fi", "Wi+Fi"):
            self.assertIsNone(whats_new.search_notes([["text", 2, text]], "wifi"))

    def test_search_shows_context_around_a_wrapped_match(self):
        rows = [["heading", 0, "The Decks"], ["text", 2, "The first one stays."],
                ["text", 2, "On the second Deck, the"], ["text", 2, "pointer sheds fairy dust. Say bro"],
                ["text", 2, "ride moonshine."], ["text", 2, "Keep your own bar."]]
        for query in ("fairy dust", "bro ride", "moonshine", "second deck"):
            self.assertEqual(whats_new.search_notes(rows, query),
                             "On the second Deck, the pointer sheds fairy dust. Say bro ride moonshine.")
        self.assertEqual(whats_new.search_notes(rows, "decks"), "The Decks")

    def test_search_context_stays_in_one_item_and_bounds_long_runs(self):
        rows = [["text", 2, "- Check the clock"], ["text", 2, "- Set the"],
                ["text", 4, "time zone"], ["text", 2, "• Choose a city"]]
        self.assertEqual(whats_new.search_notes(rows, "time zone"), "- Set the time zone")
        self.assertEqual(whats_new.search_notes(rows, "clock"), "- Check the clock")
        long = [["text", 2, "word " * 15] for _ in range(24)]
        long[12][2] = "matching words"
        found = whats_new.search_notes(long, "matching")
        self.assertIn("matching words", found)
        self.assertLessEqual(len(found), 240)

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

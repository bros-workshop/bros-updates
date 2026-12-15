"""Exercise preview evidence without running a renderer or owner setter."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import sys
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check


class PreviewEvidence(TestCase):
    source = check.ROOT / "longboard/customize/longboard.json"
    still = check.ROOT / "longboard/decks/golden-era/preview.webp"

    def test_each_static_choice_needs_evidence(self):
        self.assertTrue(self.still.is_file())
        choices = [
            {"value": "real", "preview": {"image": str(self.still)}},
            {"value": "glyph", "preview": {"glyph": "photo"}},
            {"value": "missing", "preview": {"image": "missing.jpg"}},
            {"value": "blank", "preview": "none:  "},
            {"value": "exempt", "preview": "none: The rig picks its scene at runtime."},
        ]
        option = {"try": ["bro", "lock", "preview"], "choices": choices}
        self.assertEqual(check.preview_gaps(option, self.source), choices[1:4])
        with_option_media = {**option, "preview": {"image": str(self.still)}}
        self.assertEqual(check.preview_gaps(with_option_media, self.source), choices[1:4])
        self.assertEqual(check.preview_gaps(option, self.source, "none: No visual effect."), [])
        self.assertEqual(check.preview_gaps({**option, "preview": "none: No visual effect."}, self.source), [])

    def test_non_choices_need_asset_or_reason(self):
        self.assertEqual(check.preview_gaps({"preview": {"image": str(self.still)}}, self.source), [])
        self.assertEqual(check.preview_gaps({"preview": "none: Changes when data is saved."}, self.source), [])
        self.assertEqual(check.preview_gaps({"preview": "Changes when data is saved."}, self.source), [None])

    def test_each_dynamic_choice_needs_existing_media(self):
        option = {"choices_from": {"argv": ["bro", "deck", "list", "--json"], "value": "name",
                                   "image": "{dir}/preview.webp"}}
        rows = [
            {"name": "missing", "path": "/no/such/deck.json"},
            {"name": "golden-era", "path": str(self.still.with_name("deck.json"))},
        ]
        with patch.object(check, "query_provider", return_value=rows):
            gaps = check.preview_gaps(option, self.source)
            self.assertEqual([choice["value"] for choice in gaps], ["missing"])
        with patch.object(check, "query_provider", return_value=[]):
            self.assertEqual(check.preview_gaps(option, self.source), [None])

    def test_changed_capture_does_not_keep_its_verification(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shots = root / "studio/shots"
            shots.mkdir(parents=True)
            identity = ("windows", "window.rounding", "null")
            row = {"page": identity[0], "key": identity[1], "value": None,
                   "observed": "Synthetic rounded-window checker fixture", "captures": {}}
            for width, height in ((1280, 720), (900, 600)):
                image = shots / f"r2-{width}x{height}-fixture.webp"
                Image.new("RGB", (width, height), "#284052").save(image, lossless=True)
                row["captures"][image.name] = hashlib.sha256(image.read_bytes()).hexdigest()
            with patch.object(check, "ROOT", root):
                self.assertEqual(check.runtime_evidence(), {})
                (shots.parent / "preview-evidence.json").write_text(json.dumps([row]))
                self.assertIn(identity, check.runtime_evidence())
                image.write_bytes(b"replacement")
                self.assertNotIn(identity, check.runtime_evidence())
                image.unlink()
                self.assertNotIn(identity, check.runtime_evidence())

    def test_sound_pair_requires_matching_inputs_outputs_and_held_pixels(self):
        owner_asset = "packs/glass/login.wav"
        owner_digest = hashlib.sha256((check.ROOT / "boombox" / owner_asset).read_bytes()).hexdigest()
        columns = ["key", "value", "owner_asset", "input_sha256", "stage_file_sha256",
                   "duration_ms", "held_ms", "ready_ms", "window_crop_sha256", "pixel_error_fraction"]
        with tempfile.TemporaryDirectory() as temp:
            paths = []
            for size in ("1280x720", "900x600"):
                row = ["welcome_chime", "glass", owner_asset, owner_digest, "a"*64, 100, 3200, 40,
                       hashlib.sha256(size.encode()).hexdigest(), 0.01]
                sample = {"method": "owner-pcm-window-v1", "active_pack": "off",
                          "size": size, "columns": columns, "rows": [row]}
                path = Path(temp) / f"r2-{size}-sound-evidence.json"
                path.write_text(json.dumps(sample))
                paths.append(path)
            identity = ("boombox", "welcome_chime", json.dumps("glass"))
            self.assertIn(identity, check.sound_capture_pair(paths))
            for column, other in (("value", "arcade"), ("stage_file_sha256", "0"*64),
                                  ("input_sha256", "1"*64), ("window_crop_sha256", ""),
                                  ("held_ms", 250), ("pixel_error_fraction", .99)):
                i = columns.index(column)
                prior, row[i] = row[i], other
                path.write_text(json.dumps(sample))
                self.assertNotIn(identity, check.sound_capture_pair(paths), column)
                row[i] = prior

    def test_sound_control_evidence_requires_all_states_at_both_sizes(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = []
            for size in ("1280x720", "900x600"):
                records = [{"key": "volume", "value": value, "caption": f"Volume {value}",
                            "play": False, "observed_ms": 800,
                            "crop": hashlib.sha256(f"{size}:{value}".encode()).hexdigest()}
                           for value in (20, 0, 25, 50, 100)]
                report = {"method": "boombox-control-window-v1", "size": size, "records": records}
                path = Path(temp) / f"r2-{size}-sound-controls.json"
                path.write_text(json.dumps(report))
                paths.append(path)
            key = ("boombox", "volume", "null")
            self.assertIn(key, check.sound_control_pair(paths))
            records.pop()
            path.write_text(json.dumps(report))
            self.assertNotIn(key, check.sound_control_pair(paths))

    def test_only_read_only_sound_provider_forms_run(self):
        check.query_provider.cache_clear()
        with patch.object(check.subprocess, "run") as run:
            run.return_value.stdout = '[{"value":"glass"}]'
            for args in [("list", "--welcome-chimes"), ("list", "--sounds", "power-menu")]:
                self.assertEqual(check.query_provider(("bro", "boombox", *args)), [{"value": "glass"}])
            self.assertEqual(run.call_count, 2)
            for args in [("preview", "pack", "glass"), ("list", "--sounds", "--help"),
                         ("list", "--welcome-chimes", "--play"), ("list", "--sounds", "../x")]:
                self.assertEqual(check.query_provider(("bro", "boombox", *args)), [])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.kwargs["env"]["HYPRBRO_NO_LIVE"], "1")
        check.query_provider.cache_clear()

    def test_cli_reconciles_individual_subjects_and_keeps_actionable_findings(self):
        run = subprocess.run([sys.executable, "-IB", str(check.ROOT / "studio/check.py"), "--json"],
                             capture_output=True, text=True, timeout=120)
        self.assertIn(run.returncode, (0, 1), run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(run.returncode, int(bool(report["findings"])))
        self.assertEqual(report["count"], len(report["findings"]))
        rows = report["previews"]
        subject = {r["subject"]: r for r in rows}
        self.assertEqual(subject["title"]["status"], "deck_authoring")
        self.assertIn("bouncer.clock_format", subject["bouncer.clock"]["reason"])
        self.assertEqual(subject["wallpaper"]["status"], "linked_controls")
        welcome = {r["value"]: r for r in rows
                   if r["page"] == "boombox" and r["control"] == "welcome_chime"}
        evidence = check.runtime_evidence()
        if not evidence:
            self.assertIn("No matching two-size runtime captures", report["preview_scope"])
        for row in [subject["boombox.import-directory"], *(welcome[value] for value in
                    ("jazz-entrance", "jazz-curtain-up", "glass"))]:
            matched = (row["page"], row["control"], json.dumps(row["value"])) in evidence
            self.assertEqual(row["status"] == "verified_runtime", matched)
            if matched:
                self.assertEqual(len(row["captures"]), 2)
            elif row["source_media"]:
                self.assertEqual(row["status"], "shipped_media")
            else:
                self.assertEqual(row["status"], "unverified_runtime")
                self.assertTrue(any(row["subject"] in finding["detail"] for finding in report["findings"]))
        self.assertTrue(any(r["status"] == "intentional_nonvisual" and r["reason"] for r in rows))
        self.assertTrue(any(r["status"] == "shipped_media" and "captures" not in r for r in rows))
        self.assertTrue(any(r["page"] == "boombox" and r["control"] == "sound-login"
                            and r["value"] == "glass" for r in rows))

    def test_missing_volume_evidence_creates_an_actionable_finding(self):
        evidence = check.runtime_evidence()
        evidence.pop(("boombox", "volume", "null"), None)
        pages = check.source_pages()
        # Volume also ships a poster. Exercise the gap with both sources absent.
        for _, page in pages:
            if page["id"] == "boombox":
                for option in check.raw_options(page):
                    if option["key"] == "volume":
                        option.pop("preview", None)
        rows = []
        with (patch.object(check, "runtime_evidence", return_value=evidence),
              patch.object(check, "source_pages", return_value=pages)):
            _, findings = check.audit(rows)
        row = next(r for r in rows if r["subject"] == "boombox.volume")
        self.assertEqual(row["status"], "unverified_runtime")
        self.assertTrue(any(row["subject"] in detail for _, _, _, detail in findings))

    def test_bouncer_choices_come_from_active_generator(self):
        fallback = check.read(check.ROOT / "welcome/data/pages/bouncer.json")
        source, page = check.bouncer_page(fallback)
        background = next(opt for opt in check.raw_options(page) if opt["key"] == "background")
        self.assertIn("nightmarket", {choice["value"] for choice in background["choices"]})
        self.assertIn("Rig's call", {choice["label"] for choice in check.preview_gaps(background, source)})


if __name__ == "__main__":
    main()

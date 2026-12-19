"""Check that Studio previews the same effect and settings the owner command will use."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import copy
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import mouse


class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.cat = mouse.catalog()
        self.st = {"effect": "plasma", "params": {"dryice": {"color": "white"}, "hackerman": {"density": 0.8}}}
        self.deck = {"name": "golden-era"}
        self.enterContext(patch.object(mouse, "deck", return_value=self.deck))
        self.enterContext(patch.object(mouse, "save_state"))
        self.enterContext(patch.object(mouse, "apply", return_value="simulated"))
        self.enterContext(redirect_stdout(io.StringIO()))

    def candidate(self, draft, key, value):
        return mouse.live_candidate(self.cat, self.st, self.deck, draft, key, value)

    def test_preset_matches_the_setter_and_replaces_only_one_group(self):
        cases = {"dryice": "whisper", "hellfire": "hearth", "adhd": "slices", "zalgo": "steady"}
        before = copy.deepcopy(self.st)
        for family, preset in cases.items():
            with self.subTest(family=family):
                key = family + ".preset"
                # A previous draft value must not survive a preset omitting that parameter.
                draft = {"hackerman.density": 0.3, family + ".unused": 10}
                name, over, drafted = self.candidate(draft, key, preset)
                self.assertEqual(name, family)
                self.assertNotIn(family + ".unused", drafted)
                self.assertEqual(drafted["hackerman.density"], 0.3)
                applied = copy.deepcopy(self.st)
                mouse.cmd_set(self.cat, applied, self.deck, key, preset)
                self.assertEqual(over, mouse.values(self.cat, applied, family))
                self.assertEqual(draft[family + ".unused"], 10)
        self.assertEqual(self.st, before)

    def test_renamed_preset_preserves_its_id_and_accepts_the_words_in_studio(self):
        subject = self.cat["adhd"]
        renamed = next(p for p in subject["preset"] if p["name"] == "afterglow")
        # Use the same test before and after a preset receives its public label.
        renamed["label"] = "High Noon"
        expected = self.candidate({}, "adhd.preset", "afterglow")
        for name in ("High Noon", "high-noon", "high_noon", "HighNoon", " AFTERGLOW "):
            with self.subTest(spelling=name):
                self.assertEqual(self.candidate({}, "adhd.preset", name), expected)
        self.enterContext(patch.object(mouse, "catalog", return_value=self.cat))
        self.enterContext(patch.object(mouse, "load_state", return_value=self.st))
        with redirect_stdout(io.StringIO()) as message:
            self.assertEqual(mouse.main(["set", "adhd.preset", "high", "noon"]), 0)
        self.assertIn("High Noon", message.getvalue())
        self.assertNotIn("afterglow", message.getvalue().lower())
        self.assertEqual(mouse.preset_in_use(self.cat, self.st, "adhd"), "afterglow")
        self.assertEqual(self.st["effect"], "plasma")
        with patch.object(mouse, "cmd_preview", return_value=0) as draw:
            self.assertEqual(mouse.main(["preview", "adhd.preset", "high", "noon", "--output", "art"]), 0)
            self.assertEqual(draw.call_args.args[-3:], ("adhd.preset", "high noon", "art"))

    def test_unrecognized_or_ambiguous_preset_does_not_persist(self):
        effect = self.cat["adhd"]
        first, second = effect["preset"][:2]
        first["label"], second["label"] = "Look Here", "Look-Here"
        for value in ("look here", "lookhere", " - ", "does not exist"):
            with self.assertRaises(mouse.Problem):
                mouse.cmd_set(self.cat, self.st, self.deck, "adhd.preset", value)
        self.assertIs(mouse.preset_named(effect, first["name"]), first)
        mouse.save_state.assert_not_called()
        mouse.apply.assert_not_called()

    def test_interrupted_session_record_starts_a_clean_preview(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(mouse, "live_dir", return_value=path))
        (path / "S1").mkdir()
        record = path / "S1/candidate.json"
        for value in ("{", "null", '{"effect": []}'):
            record.write_text(value)
            self.assertEqual(mouse.cmd_live(self.cat, self.st, self.deck, ["S1", "effect", '"none"']), 0)
            self.assertEqual(json.loads(record.read_text()), {"effect": "none"})
        mouse.save_state.assert_not_called()

    def test_switch_effects_and_update_after_preset(self):
        _, _, draft = self.candidate({}, "dryice.preset", "whisper")
        _, new, draft = self.candidate(draft, "dryice.amount", 0.9)
        self.assertEqual(new["amount"], 0.9)
        self.assertEqual(new["color"], "rainbow")
        name, change, draft = self.candidate(draft, "hackerman.density", 0.3)
        self.assertEqual((name, change), ("hackerman", {"density": 0.3}))
        with self.assertRaises(mouse.Problem):
            self.candidate(draft, "dryice.amount", 999)
        with self.assertRaises(mouse.Problem):
            self.candidate(draft, "hackerman.preset", "invented")
        name, again, _ = self.candidate(draft, "effect", "dryice")
        self.assertEqual((name, again), ("dryice", new))

    def test_explicit_default_beats_a_deck_start_until_reset(self):
        self.deck["name"] = "hyperborea"
        mouse.cmd_set(self.cat, self.st, self.deck, "dryice.color", "rainbow")
        self.assertEqual(mouse.values(self.cat, self.st, "dryice")["color"], "rainbow")
        mouse.cmd_reset(self.cat, self.st, self.deck, "dryice.color")
        self.assertEqual(mouse.values(self.cat, self.st, "dryice")["color"], "aurora")

    def test_current_preset_uses_the_same_readback_as_the_effect_page(self):
        for effect, preset in (("dryice", "whisper"), ("adhd", "slices"), ("zalgo", "steady")):
            self.st["effect"] = effect
            mouse.cmd_set(self.cat, self.st, self.deck, "preset", preset)
            for key in ("preset", effect + ".preset"):
                with redirect_stdout(io.StringIO()) as printed:
                    self.assertEqual(mouse.cmd_get(self.cat, self.st, self.deck, key), 0)
                self.assertEqual(printed.getvalue().strip(), preset)

    def test_quiet_backdrop_and_cursor_on_a_particle_effect(self):
        before = copy.deepcopy(self.deck)
        image = self.enterContext(patch.object(mouse, "preview_bg", return_value=Path("background")))
        self.enterContext(patch.object(mouse, "pass_effects", return_value={"adhd", "zalgo"}))
        self.enterContext(patch.object(mouse, "preview_cursor", return_value=Path("arrow")))
        call = self.enterContext(patch.object(mouse.subprocess, "run"))
        mouse.preview_run(["fxbook", "dryice"], "dryice", self.deck, 384, 216, 10)
        image.assert_called_once_with({"name": "business"}, 384, 216, dim=True)
        self.assertEqual(call.call_args.kwargs["env"]["CF_CURSOR_SHAPE"], "arrow")
        self.assertIn("--pass", call.call_args.args[0])
        self.assertEqual(self.deck, before)

    def test_bad_still_is_not_a_silent_copy_of_plasma(self):
        for key, value in (("effect", "missing"), ("wrong.preset", "whisper"), ("adhd.mistake", "0")):
            with self.assertRaises(mouse.Problem):
                mouse.cmd_preview(self.cat, self.st, self.deck, key, value, "unused")
        self.deck["mouse"] = {"effect": "dryice"}
        self.assertEqual(self.candidate({"effect": "adhd"}, "effect", "default")[0], "dryice")

    def test_failed_render_keeps_the_last_good_candidate(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(mouse, "live_dir", return_value=path))
        mouse.cmd_live(self.cat, self.st, self.deck, ["S1", "effect", '"none"'])
        saved = path / "S1/candidate.json"
        self.enterContext(patch.object(mouse, "fxbook", return_value="fxbook"))
        render = self.enterContext(patch.object(mouse, "preview_run"))
        for code in (1, 0):
            render.return_value = mouse.subprocess.CompletedProcess([], code, "", "failed")
            with redirect_stdout(io.StringIO()) as printed:
                mouse.cmd_live(self.cat, self.st, self.deck, ["S1", "adhd.preset", '"slices"', "--replay"])
            self.assertFalse(json.loads(printed.getvalue())["ok"])
            self.assertEqual(json.loads(saved.read_text())["effect"], "none")
            self.assertFalse(list(saved.parent.glob("r-*")))

    def test_refusal_keeps_the_last_good_candidate(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(mouse, "live_dir", return_value=path))
        self.assertEqual(mouse.cmd_live(self.cat, self.st, self.deck, ["S1", "effect", '"plasma"']), 0)
        saved = path / "S1/candidate.json"
        before = saved.read_bytes()
        self.assertEqual(json.loads(before)["effect"], "plasma")
        mouse.cmd_live(self.cat, self.st, self.deck, ["S1", "hackerman.speed", "999"])
        self.assertEqual(before, saved.read_bytes())
        self.assertNotEqual(mouse.cmd_live(self.cat, self.st, self.deck, [".", "--close"]), 0)
        self.assertTrue(saved.exists())
        mouse.cmd_live(self.cat, self.st, self.deck, ["S1", "--close"])
        self.assertFalse(saved.exists())


if __name__ == "__main__":
    unittest.main()

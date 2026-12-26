"""Changing the keyboard layout: what people call one, what is kept, and what comes back. The desktop is a dictionary here."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import bro_keyboard as keyboard
import shortcut_migrate

NAMES = keyboard.layouts()


class Keyboard(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ.get("HYPRBRO_TEST_SANDBOX"))
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        self.worn, self.live = [], {"layout": "us", "variant": ""}
        for change in (patch.dict(os.environ, {"XDG_CONFIG_HOME": str(home / "config"), "HYPRBRO_STATE": str(home / "state")}),
                       patch.object(keyboard, "hyprctl", self.hyprctl), patch.object(keyboard.signal, "signal")):
            change.start()
            self.addCleanup(change.stop)

    def hyprctl(self, *args):
        if args == ("-j", "devices"):
            return json.dumps({"keyboards": [{"main": False, "layout": "xx", "variant": ""}, {"main": True, **self.live}]})
        layout, variant = re.search(r'kb_layout = "(.*?)", kb_variant = "(.*?)"', args[1]).groups()
        self.live = {"layout": layout, "variant": variant}
        self.worn.append(keyboard.join(layout, variant))
        return "ok"

    def say(self, *words, answer=True):
        """Run the command; the answer is what the person does in the window that asks."""
        ask = patch.object(keyboard, "types_right", side_effect=answer if isinstance(answer, BaseException) else [answer])
        with ask as self.asked, contextlib.redirect_stdout(io.StringIO()) as out:
            keyboard.main(list(words))
        return out.getvalue()

    def test_names(self):
        for words, want in (("German", "de"), ("the German keyboard", "de"), ("swiss french", "ch(fr)"), ("Dvorak", "us(dvorak)"),
                            ("uk", "gb"), ("us(intl)", "us(intl)"), ("German without dead keys", "de(nodeadkeys)"),
                            ("AZERTY", "fr"), ("Klingon", None)):
            self.assertEqual(keyboard.named(words.split(), NAMES), want, words)

    def test_a_layout_must_type_passwords(self):
        for code, whole in (("us", True), ("de", True), ("fr", True), ("us(dvorak)", True), ("gr", False), ("ru", False), ("zz", False)):
            self.assertEqual(keyboard.types_everything(code), whole, code)
        with self.assertRaisesRegex(keyboard.Refused, "every letter and digit"):
            self.say("use", "Greek")
        self.assertEqual(self.worn, [])

    def test_keep_and_go_back(self):
        self.assertIn("German", self.say("use", "German"))
        self.asked.assert_called_once_with("German", "English (US)")
        self.assertEqual(self.worn, ["de"])
        self.assertEqual(keyboard.config().read_text(), 'hl.config({input = {kb_layout = "de", kb_variant = ""}})\n')
        self.assertTrue(shortcut_migrate.installer_keyboard(keyboard.config()))
        self.say("use", "Dvorak")
        self.assertIn("Before that it was German.", self.say("status"))
        self.say("back")
        self.asked.assert_not_called()
        self.assertEqual((keyboard.on_now(), keyboard.before()), ("de", "us(dvorak)"))
        self.assertIn('"de"', keyboard.config().read_text())

    def test_nothing_is_saved_unless_it_types(self):
        for answer in (False, keyboard.Refused("no window"), SystemExit(1), KeyboardInterrupt()):
            self.worn.clear()
            with self.subTest(answer), self.assertRaises((keyboard.Refused, SystemExit, KeyboardInterrupt)):
                self.say("use", "French", answer=answer)
            self.assertEqual(self.worn, ["fr", "us"])
            self.assertFalse(keyboard.config().exists() or keyboard.memory().exists())

    def test_the_old_one_returns_after_a_minute(self):
        import signal
        import time
        import types
        slow = types.SimpleNamespace(ask_line=lambda *a, **k: time.sleep(5), Unavailable=type("Unavailable", (Exception,), {}))
        patch.stopall()
        with patch.dict(sys.modules, pipeup=slow), patch.object(keyboard, "TRY", 1):
            start = time.monotonic()
            self.assertFalse(keyboard.types_right("French", "German"))
        self.assertLess(time.monotonic() - start, 4)
        self.assertEqual(signal.alarm(0), 0)

    def test_a_personal_file_decides(self):
        mine = keyboard.config().with_name("mine.lua")
        mine.parent.mkdir(parents=True)
        mine.write_text('-- kb_layout is below\nhl.config({input = {kb_layout = "us,de"}})\n')
        with self.assertRaisesRegex(keyboard.Refused, "mine.lua"):
            self.say("use", "German")
        mine.write_text('-- kb_layout = "us"\n')
        self.say("use", "German")

    def test_the_list_starts_with_yours(self):
        self.say("use", "Dvorak")
        rows = json.loads(self.say("choices"))
        self.assertEqual([(row["value"], row["current"]) for row in rows[:2]], [("us(dvorak)", True), ("us", False)])
        values = [row["value"] for row in rows]
        self.assertEqual(len(values), len(set(values)))
        self.assertLessEqual({"de", "fr", "gb", "es", "us(colemak)"}, set(values))
        self.assertFalse({"gr", "ru"} & set(values))
        self.assertEqual(json.loads(self.say("get")), {"keyboard": {"layout": "us(dvorak)"}})


if __name__ == "__main__":
    unittest.main()

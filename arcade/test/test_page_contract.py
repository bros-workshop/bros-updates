"""Every public Arcade option round-trips through Studio and spoken commands."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "studio"), str(ROOT / "welcome/lib")]
import check
import model
from welcome.customize import read_pages, substitute

PAGE = json.loads((ROOT / "arcade/customize/arcade.json").read_text())
OPTIONS = [opt for opt in model.options(PAGE) if opt["type"] != "action"]


class ArcadeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.conf = self.home / "private.conf"
        self.env = dict(HOME=str(self.home), HYPRBRO_NO_LIVE="1", PATH="/usr/bin:/bin",
                        HYPRBRO_ROOT=str(ROOT), ARCADE_CONFIG=str(self.conf))

    def bro(self, *words, ok=True):
        run = subprocess.run([ROOT / "bin/bro", *words], env=self.env, text=True,
                             capture_output=True, timeout=10)
        self.assertEqual(run.returncode == 0, ok, (words, run.stdout, run.stderr))
        return run.stdout.strip()

    def test_cartridges_action(self):
        actions = [o["argv"] for o in model.options(PAGE) if o["type"] == "action"]
        self.assertEqual(actions, [["bro", "arcade", "cartridges"]])

    def test_arcade_sound_group_round_trip(self):
        # Inheriting and explicitly choosing the current default are different.
        names = ("sound", "survivors.sound", "cartridges.sound")
        keep = "# keep\nvolume = 1\ncartridges.volume = 4\nmusic = 2\nkey.up = Up,W\n"

        def encoded(state):
            return keep + "".join(f"{key} = {'on' if flag == '1' else 'off'}\n"
                                  for key, flag in zip(names, state) if flag != "-")

        for choices in product("-01", repeat=3):
            prior = "".join(choices)
            for target, command in (("111", ("set", "sound", "on")),
                                    ("000", ("set", "sound", "off")),
                                    ("---", ("unset", "sound"))):
                with self.subTest(prior=prior, target=target):
                    self.conf.write_text(encoded(prior))
                    self.bro("arcade", *command, "--expect-sound", prior)
                    self.assertEqual(self.conf.read_text(), encoded(target))
                    self.bro("arcade", "--restore-sound", target, prior)
                    self.assertEqual(self.conf.read_text(), encoded(prior))

    def test_rejects_changed_or_invalid_sound_group_without_editing(self):
        self.conf.write_text("sound = off\nsurvivors.sound = off\ncartridges.sound = on\n")
        saved = self.conf.read_bytes()
        for stale in ("101", "011", "000", "-01", "0-1", "00-", "01", "0001", "0x1"):
            for command in (("set", "sound", "on", "--expect-sound", stale),
                            ("unset", "sound", "--expect-sound", stale),
                            ("--restore-sound", stale, "---")):
                with self.subTest(command=command):
                    self.bro("arcade", *command, ok=False)
                    self.assertEqual(self.conf.read_bytes(), saved)
        for command in (("--restore-sound", "001", "-X-"),
                        ("set", "cartridges.sound", "off", "--expect-sound", "001"),
                        ("unset", "survivors.sound", "--expect-sound", "001")):
            self.bro("arcade", *command, ok=False)
            self.assertEqual(self.conf.read_bytes(), saved)

    def test_cartridge_and_survivors_controls_are_independent(self):
        self.bro("arcade", "set", "sound", "off")
        self.bro("arcade", "set", "cartridges.sound", "on")
        self.bro("set", "arcade", "cartridges.volume", "5")
        self.bro("arcade", "set", "volume", "1")
        self.bro("arcade", "set", "music", "0")
        self.assertEqual(self.bro("arcade", "get", "sound"), "off")
        self.assertEqual(self.bro("arcade", "get", "survivors.sound"), "off")
        self.assertEqual(self.bro("get", "arcade", "cartridges.sound"), "true")
        self.assertEqual(self.bro("arcade", "get", "cartridges.sound"), "on")
        self.assertEqual(self.bro("arcade", "get", "cartridges.volume"), "5")
        self.bro("reset", "arcade", "survivors.sound")
        self.bro("arcade", "unset", "cartridges.volume")
        self.assertEqual(self.bro("arcade", "get", "survivors.sound"), "on")
        self.assertEqual(self.bro("arcade", "get", "cartridges.volume"), "3")
        self.assertEqual(self.bro("arcade", "get", "volume"), "1")
        self.assertEqual(self.bro("arcade", "get", "music"), "0")

    @unittest.skipUnless(os.environ.get("ARCADE_TEST_BIN"), "set ARCADE_TEST_BIN to the test build")
    def test_native_sound_json_agrees_with_nested_cli_settings(self):
        binary = self.home / ".local/lib/hyprbro/arcade/hyprbro-arcade"
        binary.parent.mkdir(parents=True)
        binary.symlink_to(Path(os.environ["ARCADE_TEST_BIN"]).resolve(strict=True))

        def verify(master, survivors, cartridges, level):
            values = json.loads(self.bro("arcade", "get", "--json"))["arcade"]
            self.assertIs(values["sound"], master)
            self.assertIs(values["survivors"]["sound"], survivors)
            self.assertIs(values["cartridges"]["sound"], cartridges)
            self.assertEqual(values["cartridges"]["volume"], level)

        verify(False, True, True, 3)
        self.bro("arcade", "set", "survivors.sound", "off")
        self.bro("arcade", "set", "cartridges.volume", "5")
        verify(False, False, True, 5)
        self.bro("arcade", "set", "sound", "on", "--expect-sound", "-0-")
        verify(True, True, True, 5)
        self.bro("arcade", "--restore-sound", "111", "-0-")
        verify(False, False, True, 5)

    def test_a_second_start_brings_the_open_arcade_forward(self):
        binary = self.home / ".local/lib/hyprbro/arcade/hyprbro-arcade"
        binary.parent.mkdir(parents=True)
        tools = self.home / "tools"
        tools.mkdir()
        # hyprctl answers "ok" only to a dispatch the desktop understands
        for path, body in ((binary, "echo second window"), (tools / "pgrep", "exit 0"),
                           (tools / "hyprctl", """case "$2" in 'hl.dsp.focus({ window = '*) echo ok ;; *) echo error; exit 1 ;; esac""")):
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)
        env = self.env | {"PATH": f"{tools}:{self.env['PATH']}", "HYPRBRO_NO_LIVE": "0",
                          "WAYLAND_DISPLAY": "a-stand-in"}
        result = subprocess.run([ROOT / "arcade/bin/bro-arcade"], env=env, text=True, capture_output=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_defaults_values_and_owner_commands(self):
        defaults = dict(line.split() for line in self.bro("arcade", "get").splitlines())
        self.assertEqual(set(defaults), {o["key"].removeprefix("arcade.") for o in OPTIONS})
        for opt in OPTIONS:
            key = opt["key"]
            name = key.removeprefix("arcade.")
            with self.subTest(name=name):
                if opt["type"] == "toggle":
                    allowed = [True, False]
                elif opt["type"] == "slider":
                    allowed = list(range(opt["min"], opt["max"] + 1, opt["step"]))
                else:
                    allowed = [c["value"] for c in opt["choices"]]
                def saved(value):
                    if isinstance(value, bool):
                        return "on" if value else "off"
                    return str(value)
                self.assertEqual(saved(opt["default"]), defaults[name])
                # The executable's diagnostic comes from its validator.
                result = subprocess.run([ROOT / "arcade/bin/bro-arcade", "set", name, "invalid"],
                                        env=self.env, text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 2)
                self.assertCountEqual(result.stderr.split("takes: ")[1].split(), list(map(saved, allowed)))
                value = next(v for v in allowed if v != opt["default"])
                self.bro(*substitute(opt["set"], key, value)[1:])
                self.assertEqual(self.bro("arcade", "get", name), saved(value))
                with patch.dict(os.environ, self.env):
                    cat = model.Catalog()
                    self.assertEqual(cat.value(PAGE, opt, {}, {key: opt["default"]}), (value, "local"))
                self.bro(*substitute(model.unset_template(PAGE, opt), key, None)[1:])
                self.assertEqual(self.bro("arcade", "get", name), defaults[name])
                self.assertEqual(self.conf.read_text(), "")
                # An undo after a new save should remove the line, even when the game returns its default.
                with patch.dict(os.environ, self.env):
                    active = model.Catalog().presented_value(PAGE, opt, {}, {key: opt["default"]})
                self.assertEqual(active["source"], "default")
                self.assertTrue(active["inherited_default"])

    def test_spoken_and_studio_defaults(self):
        self.assertIn("already", self.bro("arcade", "unset", "crt"))
        self.assertFalse(self.conf.exists())
        self.conf.write_text("# keep this line without its newline")
        self.assertIn("already", self.bro("arcade", "unset", "crt"))
        self.assertEqual(self.conf.read_text(), "# keep this line without its newline")
        self.conf.write_text("")
        self.bro("set", "arcade", "crt", "full")
        self.assertEqual(self.bro("get", "arcade", "crt"), "full")
        self.bro("reset", "arcade", "crt")
        self.assertEqual(self.bro("get", "arcade", "crt"), "subtle")
        self.assertEqual(self.conf.read_text(), "")
        self.bro("set", "arcade", "sound", "on")
        self.assertEqual(self.bro("arcade", "get", "sound"), "on")
        self.bro("set", "arcade", "volume", "6", ok=False)
        self.assertEqual(self.bro("get", "arcade", "volume"), "2")
        for number in range(1, 6):
            self.bro("set", "arcade", "volume", str(number))
            self.assertEqual(self.bro("get", "arcade", "volume"), str(number))

    def test_preserves_other_lines(self):
        other = "# My keys\nkey.up = Up,W\ncrt.method = private\n"
        self.conf.write_text("crt=medium\n" + other + "  crt = full\n")
        self.bro("arcade", "unset", "missing", ok=False)
        self.bro("reset", "arcade", "crt")
        self.assertEqual(self.conf.read_text(), other)

    def test_machine_defaults_resets_only_saved_arcade_options(self):
        keep = "# Arcade settings\nkey.left = Left,A\n"
        self.conf.write_text(keep + "sound = off\ncrt = full\n")
        def apply(argv, label):
            self.bro(*argv[1:])
        with patch.dict(os.environ, self.env), patch.object(model, "apply", apply):
            result = model.Catalog().defaults(PAGE)
        self.assertCountEqual(result["changed"], ["arcade.sound", "arcade.crt"])
        self.assertEqual(self.conf.read_text(), keep)

    def test_versioned_readers(self):
        for component, name in (("arcade", "arcade"), ("dropin", "boot")):
            source = ROOT / component / "customize" / f"{name}.json"
            (self.home / source.name).write_bytes(source.read_bytes())
        expected = {"boot": 1, "arcade": 2}
        self.assertEqual({name: page["contract"] for name, (page, _) in read_pages([self.home]).items()}, expected)
        self.assertEqual({page["id"]: page["contract"] for _, page in check.source_pages()
                          if page["id"] in expected}, expected)
        tool = ROOT / "topshelf/plugin/bin/customize-model.py"
        raw = subprocess.check_output([sys.executable, "-IB", tool, "index", "--assets", self.home,
                                       "--installed", self.home], env=self.env, text=True, timeout=10)
        self.assertEqual({p["id"] for p in json.loads(raw)["pages"]}, set(expected))


if __name__ == "__main__":
    unittest.main()

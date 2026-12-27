"""Cut the start before publication and the repair on both sides of the rename."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/session"))
import house


class Start(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.home())))
        c, s = base / ".config", base / ".local/state"
        self.enterContext(patch.dict(os.environ, HOME=str(base), HYPRBRO_ROOT=str(ROOT),
                                     XDG_DATA_HOME=str(base / ".local/share"), XDG_CACHE_HOME=str(base / ".cache"),
                                     XDG_CONFIG_HOME=str(c), XDG_STATE_HOME=str(s)))
        self.enterContext(patch.multiple(house, CONFIG=c, STATE=s, BASE=s / "bros-house", NEXT=s / "bros-house/next"))
        self.original = c / "hypr" / house.keys.OVERRIDES
        self.files = [self.original, c / "hypr/hyprland.lua", c / "hypr/local/broken.lua",
                      c / "hyprbro/deck-overrides.json", c / "hyprbro/topshelf.json",
                      s / "hyprbro/deck.json", s / "hyprbro/updates/releases.json",
                      s / "noctalia/settings.toml", s / "noctalia/storage.key",
                      c / "noctalia/config.toml", c / "app/profile", base / "Documents/work"]
        for path in self.files:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"bad personal settings")
        installed = s / "hyprbro/installed"
        installed.mkdir()
        for name in ("core", "longboard", "topshelf", "notices", "drip", "kickflip", "fit"):
            (installed / name).touch()

    def intact(self):
        for path in self.files:
            self.assertEqual(path.read_bytes(), b"bad personal settings", path)

    def cut(self, module, function, call):
        pid = os.fork()
        if not pid:
            run = getattr(module, function)

            def interrupt(*args, **kwargs):
                run(*args, **kwargs)
                os.kill(os.getpid(), signal.SIGKILL)

            try:
                with patch.object(module, function, interrupt):
                    call()
            finally:
                os._exit(1)
        self.assertEqual(os.waitpid(pid, 0)[1], signal.SIGKILL)

    def test_cuts(self):
        for stage in ("claim", "setup", "compositor", "desktop", "prepare"):
            with self.subTest(stage=stage):
                house.request()
                self.cut(house, stage, lambda: house.prepare("", "boot"))
                self.intact()
                self.assertIsNone(house.prepare("", "boot"))

    def test_menu_and_request_together(self):
        house.request()
        first = house.claim(house.FLAG, "first")
        self.assertIsNotNone(first)
        self.assertIsNone(house.claim(house.FLAG, "first"))
        self.assertIsNone(house.claim("", "second"))
        self.assertIsNone(house.claim("x" + house.FLAG, "second"))
        self.assertNotEqual(first, house.claim(house.FLAG, "second"))

    def test_only_retired_house_starts_are_removed(self):
        first = house.claim(house.FLAG, "one")
        history = first / ".local/state/noctalia"
        history.mkdir(parents=True)
        (history / "storage.key").write_text("private")
        (first / "updates").symlink_to(house.STATE / "hyprbro/updates")
        unrelated = house.BASE / "start-personal"
        unrelated.mkdir(mode=0o700)
        (unrelated / "ready").touch()
        marker = first / ".house-start"
        (unrelated / marker.name).write_bytes(marker.read_bytes())
        link = house.BASE / "start-link"
        link.symlink_to(unrelated)
        self.assertIsNone(house.claim("", "two"))
        self.assertTrue(history.exists())
        # The real shell supervisor holds the lock for as long as the shell runs.
        fake = Path.home() / "noctalia"
        fake.write_text('#!/bin/sh\necho ready\nread finish\n')
        fake.chmod(0o755)
        env = dict(os.environ, BROS_HOUSE=str(first), PATH=f"{fake.parent}:/usr/bin", WAYLAND_DISPLAY="")
        with subprocess.Popen(["bash", ROOT / "core/session/shell.sh"], env=env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as shell:
            self.assertEqual(shell.stdout.readline(), "ready\n")
            second = house.claim(house.FLAG, "two")
            self.assertTrue(history.exists())
            shell.communicate("done\n", timeout=5)
            self.assertEqual(shell.returncode, 0)
        with patch.dict(os.environ, BROS_HOUSE=str(second)):
            third = house.claim(house.FLAG, "three")
        self.assertFalse(first.exists())
        self.assertTrue(second.is_dir() and third.is_dir())
        self.assertTrue((unrelated / "ready").is_file() and link.is_symlink())
        self.intact()

    def test_sign_in_and_repair(self):
        with self.assertRaises(ValueError):
            house.keep()
        house.request()
        output = subprocess.check_output(["sh", "-ec", """
            bros_root=$HYPRBRO_ROOT
            . "$bros_root/core/session/house-env"
            test -s "$HYPRLAND_CONFIG" && test -f "$BROS_SESSION_GUARD"
            test -f "$BROS_WALLPAPER"
            test "$BROS_WALLPAPER" = "$HYPRBRO_ROOT/longboard/decks/golden-era/wallpaper.jpg"
            printf '%s\\n' "$BROS_HOUSE" "$HYPRBRO_HYPR" "$NOCTALIA_STATE_HOME" "$XDG_CONFIG_HOME"
            . "$bros_root/core/session/house-env"
            test -z "${BROS_HOUSE:-}${HYPRLAND_CONFIG:-}${NOCTALIA_STATE_HOME:-}"
        """], text=True)
        folder, hypr, state, config = map(Path, output.splitlines())
        self.assertEqual(config, house.CONFIG)
        self.assertEqual(hypr, folder / ".config/hypr")
        self.assertEqual(json.loads((state / "hyprbro/deck.json").read_text())["name"], "golden-era")
        self.assertTrue((state / "hyprbro/updates/releases.json").samefile(house.STATE / "hyprbro/updates/releases.json"))
        self.assertFalse((state / "hyprbro/installed/fit").exists())
        self.assertFalse(list((hypr / "local").iterdir()))
        self.assertTrue((folder / ".config/noctalia/topshelf.toml").stat().st_size)
        for name in ("60-drip", "50-kickflip", "60-topshelf", "20-longboard"):
            self.assertTrue((hypr / "hyprbro" / (name + ".lua")).is_file(), name)
        self.intact()
        layer = tomllib.loads((folder / ".config/noctalia/zz-house.toml").read_text())
        self.assertEqual(layer["theme"]["templates"]["builtin_ids"], [])
        self.assertEqual(Path(layer["storage"]["key_file"]).parent, state / "noctalia")
        os.environ.update(BROS_HOUSE=str(folder), HYPRBRO_HYPR=str(hypr), HYPRBRO_STATE=str(state / "hyprbro"))
        import bro_keyboard
        from longboard import store
        self.assertEqual(bro_keyboard.config(), hypr / "local/keyboard.lua")
        self.assertTrue(store.root().is_relative_to(folder))
        repaired = hypr / house.keys.OVERRIDES
        good = repaired.read_bytes()
        repaired.write_text("invalid Lua")
        with self.assertRaises(ValueError):
            house.keep()
        repaired.write_bytes(good)
        self.cut(house, "sync", house.keep)
        self.intact()
        self.cut(os, "replace", house.keep)
        self.assertEqual(self.original.read_bytes(), good)
        copies = list(self.original.parent.glob("*.before-house-*"))
        self.assertTrue(copies)
        self.assertTrue(all(path.read_bytes() == b"bad personal settings" for path in copies))
        self.files.remove(self.original)
        self.intact()


if __name__ == "__main__":
    unittest.main()

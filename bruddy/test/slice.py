"""Offline slice checks. No compositor, bus, or commands against the desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import actor
import desktop
import bruddy_settings as settings

MON = {"id": 1, "name": "DP-1", "width": 1920, "height": 1080, "scale": 1.5,
       "x": 20, "y": 30, "focused": True, "activeWorkspace": {"id": 3}}
APP = {"at": [20, 30], "size": [1270, 710], "monitor": 1,
       "workspace": {"id": 3}, "address": "0x1", "mapped": True}


class Slice(unittest.TestCase):
    def test_berths(self):
        for size in (64, 72, 80):
            berth = desktop.choose([MON], [], {}, None, size)
            self.assertEqual((berth.width, berth.height), actor.bounds(size))
            self.assertEqual((berth.output, berth.scale), ("DP-1", 180))
            self.assertEqual(berth.y + berth.height, 720 - desktop.EDGE)
        top = {"x": 20, "y": 30, "w": 1280, "h": 36, "namespace": "noctalia-bar-main"}
        bottom = {**top, "y": 714}
        self.assertEqual(desktop.choose([MON], [], {"DP-1": {"levels": {"2": [bottom]}}}, None, 72).y,
                         bottom["y"]-MON["y"]-actor.bounds(72)[1])
        self.assertEqual(desktop.choose([MON], [], {"DP-1": {"levels": {"2": [top]}}}, None, 72).y,
                         desktop.choose([MON], [], {}, None, 72).y)
        self.assertIsNone(desktop.choose([MON], [APP], {}, "0x1", 72))
        self.assertIsNone(desktop.choose([MON], [{**APP, "fullscreen": 2, "size": [90, 90]}], {}, None, 72))
        floating = {**APP, "size": [180, 180]}
        self.assertEqual(desktop.choose([MON], [floating], {}, "0x1", 72).gaze, "left")
        self.assertIsNone(desktop.choose([MON], [], {"DP-1": {"levels": {"3": [
            {**top, "namespace": "hyprbro-zone"}]}}}, None, 72))

    def test_local_settings_and_send(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cfg = root / "bruddy.json"
            self.assertEqual(settings.settings(cfg), settings.DEFAULTS)
            settings.save(cfg, {"enabled": "on", "height": "300", "extra": "ignore"})
            self.assertEqual(settings.settings(cfg), {**settings.DEFAULTS, "enabled": "on"})
            self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
            self.assertEqual(desktop.send_policy(root), "full-send")
            (root / "send").write_text("chill")
            self.assertEqual(desktop.send_policy(root), "chill")
            settings.save(root / "send.json", {"mode": "pinned", "inputs": {"games": [{}]}})
            self.assertEqual(desktop.send_policy(root), "locked-in")
            (root / "bailed").touch()
            (root / "send.json").unlink()
            self.assertEqual(desktop.send_policy(root), "locked-in")

    def test_poses_and_deck_heads(self):
        decks = ROOT.parent / "longboard/decks"
        for name in actor.heads.HEADS["decks"]:
            data = json.loads((decks/name/"deck.json").read_text())
            data["name"] = name
            for pose in ("standing", "left", "eye_right", "sleep", "rising", "held", "idle_36"):
                with self.subTest(deck=name, pose=pose):
                    sprite = actor.render(data, 80, pose)
                    image = actor.draw.surface_to_pil(sprite)
                    self.assertIsNotNone(image.getbbox())
                    self.assertEqual(image.size, actor.bounds(80))
        deck = {"name": "golden-era", "motif": "ring"}
        def bottom(pose):
            return actor.draw.surface_to_pil(actor.render(deck, 72, pose)).getbbox()[3]
        self.assertGreaterEqual(bottom("standing") - bottom("held"), 14)


if __name__ == "__main__":
    unittest.main()

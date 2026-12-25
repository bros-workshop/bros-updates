"""What Studio's Boot page draws with comes from the boot screens' own code."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Stage(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"PATH": os.environ["PATH"], "HOME": home.name, "HYPRBRO_ROOT": str(ROOT),
                    "HYPRBRO_DECK": str(ROOT / "longboard/decks/golden-era/deck.json")}

    def say(self, kind, *asks):
        done = subprocess.run([sys.executable, "-B", ROOT / "dropin/lib/studio_stage.py", kind], env=self.env, text=True,
                              input="".join(json.dumps(ask) + "\n" for ask in asks), capture_output=True, check=True)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def test_shader(self):
        subprocess.run([sys.executable, "-B", ROOT / "dropin/tools/entrance-shader.py", "--check"], check=True)

    def test_menu_follows_its_settings(self):
        ask = {"style": "minimal", "branding": "BrOS", "wallpaper": False, "wordmark": True}
        images = [Path(answer["image"]).read_bytes() for answer in
                  self.say("menu", ask, ask | {"branding": "Night Shift"}, ask | {"style": "neon"})]
        self.assertEqual(len(set(images)), 3)

    def test_entrance_and_splash(self):
        self.assertTrue(Path(self.say("entrance")[0]["wordmark"]).is_file())
        made = self.say("splash")[0]
        script = (Path(made["dir"]) / "hyprbro.script").read_text()
        self.assertTrue(set(re.findall(r'Image\("([^"+]+\.png)"\)', script)) <= set(made["sizes"]))


if __name__ == "__main__":
    unittest.main()

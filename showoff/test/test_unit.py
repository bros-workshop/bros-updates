"""Show Off unit tests: the reel planner, the refusals, the CLI, and the `bro show …` sentence routing.

    python3 -I showoff/test/test_unit.py        (no compositor, no display; runs in a throwaway HOME)
"""

import fcntl
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

COMP = Path(__file__).resolve().parents[1]
ROOT = COMP.parent
SANDBOX = tempfile.mkdtemp(prefix="showoff-unit-")
# a sandbox before anything imports: the planner reads the motion preference and Send level from these dirs
for k in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "HYPRBRO_STATE", "HYPRBRO_CONFIG",
          "HYPRBRO_DECK", "HYPRBRO_SEND", "HYPRBRO_MOTION", "HYPRBRO_RIG"):
    os.environ.pop(k, None)
os.environ["HOME"] = SANDBOX
os.environ["HYPRBRO_ROOT"] = str(ROOT)
os.environ["XDG_RUNTIME_DIR"] = SANDBOX
sys.path.insert(0, str(COMP / "lib"))

from showoff import cli, director, env, reel  # noqa: E402


def decks():
    return [reel.deck_card(n) for n in reel.deck_names()]


def window_story(plan):
    """Replay open/close cues: every close needs an open window, every open a closed one; all closed at the end."""
    state = {w: False for w in plan["windows"]}
    for c in plan["cues"]:
        if c["do"] == "open":
            assert not state[c["win"]], f"{c['win']} opened twice at {c['t']}"
            state[c["win"]] = True
        elif c["do"] == "close":
            assert state[c["win"]], f"{c['win']} closed while closed at {c['t']}"
            state[c["win"]] = False
    return state


class Reel(unittest.TestCase):
    def setUp(self):
        self.decks = decks()

    def plans(self):
        for motion, length, level, tier, drip, kick in itertools.product(
                ("full", "less"), ("full", "short"), ("full-send", "chill"), ("solid", "potato"), (True, False), (True, False)):
            yield (motion, length, level, tier, drip, kick), reel.build(
                motion=motion, length=length, level=level, tier=tier, decks=self.decks,
                has={"drip": drip, "kickflip": kick}, runtimes={"zone": "/x/zone", "bouncer": "/x/bouncer"})

    def test_every_combination_is_sane(self):
        n = 0
        for key, p in self.plans():
            n += 1
            motion, length = key[0], key[1]
            with self.subTest(key=key):
                ts = [c["t"] for c in p["cues"]]
                self.assertEqual(ts, sorted(ts))
                self.assertTrue(all(0 <= t <= p["total"] for t in ts))
                self.assertEqual(p["cues"][-1]["do"], "end")
                self.assertEqual(p["acts"][0]["id"], "open")
                self.assertEqual(p["acts"][-1]["id"], "outro")
                starts = [a["start"] for a in p["acts"]]
                self.assertEqual(starts, sorted(starts))
                self.assertAlmostEqual(p["acts"][-1]["start"] + p["acts"][-1]["dur"], p["total"], places=1)
                self.assertLessEqual(p["total"], 95 if length == "full" else 45)
                self.assertGreaterEqual(p["total"], 20)
                left = window_story(p)
                self.assertFalse(any(left.values()), f"windows left open: {left}")
                for a in p["acts"]:
                    self.assertTrue(a["title"] and a["kicker"], a)
                    self.assertLessEqual(len(a.get("line", "")), 160)
        self.assertEqual(n, 64)

    def test_glitch_never_plays(self):
        for key, p in self.plans():
            blob = json.dumps({"cues": p["cues"], "acts": p["acts"]})
            self.assertNotIn("glitch", blob, key)
            self.assertNotIn("zalgo", p["decks"], key)

    def test_less_motion_is_still(self):
        for key, p in self.plans():
            if key[0] != "less":
                continue
            with self.subTest(key=key):
                dos = {c["do"] for c in p["cues"]}
                self.assertNotIn("workspace", dos)                       # no cube
                self.assertNotIn("spawn", dos)                           # no moving saver, no CRT lock preview
                self.assertNotIn("fire", dos)
                self.assertTrue(all(c.get("fx", "none") == "none" for c in p["cues"] if c["do"] == "open"))
                self.assertTrue(all(c.get("close") == "none" for c in p["cues"] if c["do"] == "close"))
                self.assertNotIn("cube", [a["id"] for a in p["acts"]])
                for c in p["cues"]:
                    if c["do"] == "gallery":
                        self.assertGreaterEqual(c["every"], 2.5)         # stills hold, no flicker

    def test_full_motion_uses_the_real_runtimes(self):
        p = reel.build(motion="full", decks=self.decks, has={"drip": True, "kickflip": True},
                       runtimes={"zone": "/x/zone", "bouncer": "/x/bouncer"})
        ids = [a["id"] for a in p["acts"]]
        self.assertEqual(ids, ["open", "decks", "drip", "cube", "zone", "lock", "outro"])
        fx = {c["fx"] for c in p["cues"] if c["do"] == "open"}
        self.assertEqual(fx, set(reel.SAFE_OPEN))
        self.assertIn("scatter", {c.get("close") for c in p["cues"] if c["do"] == "close"})
        self.assertEqual([c["ws"] for c in p["cues"] if c["do"] == "workspace"], [2, 3, 4, 1])
        spawned = [c for c in p["cues"] if c["do"] == "spawn"]
        self.assertEqual([c["id"] for c in spawned], ["saver", "lock"])
        self.assertEqual(spawned[1]["argv"], ["/x/bouncer", "preview", "--size", "1920x1080"])   # a preview never locks
        self.assertIn("--size", spawned[0]["argv"])
        killed = [c["id"] for c in p["cues"] if c["do"] == "kill"]
        self.assertEqual(killed, ["saver", "lock"])
        self.assertEqual(len([c for c in p["cues"] if c["do"] == "deck"]), 4)

    def test_missing_runtime_drops_to_stills(self):
        p = reel.build(motion="full", decks=self.decks, has={"drip": False, "kickflip": False}, runtimes={})
        dos = [c["do"] for c in p["cues"]]
        self.assertNotIn("spawn", dos)
        self.assertNotIn("workspace", dos)
        self.assertIn("gallery", dos)
        for c in p["cues"]:
            if c["do"] == "gallery":
                for it in c["items"]:
                    self.assertTrue(Path(it["src"]).is_file(), it)

    def test_only(self):
        p = reel.build(motion="full", decks=self.decks, has={"drip": True, "kickflip": True}, only=["cube"])
        self.assertEqual([a["id"] for a in p["acts"]], ["open", "cube", "outro"])
        window_story(p)

    def test_chill_is_cheaper(self):
        p = reel.build(motion="full", level="chill", decks=self.decks, has={"drip": True, "kickflip": True},
                       runtimes={"zone": "/z"})
        self.assertTrue(p["chill"])
        saver = [c for c in p["cues"] if c["do"] == "spawn"][0]
        self.assertEqual(saver["argv"][2], "starfield")

    def test_deck_order_and_opt_in(self):
        names = reel.deck_names()
        self.assertNotIn("zalgo", names)
        self.assertEqual(names[0], "golden-era")
        self.assertEqual(reel.deck_names("hellfire")[0], "hellfire")
        self.assertEqual(reel.deck_names("zalgo")[0], "golden-era")           # an opt-in riding deck isn't shown
        for d in self.decks:
            self.assertTrue(d["palette"]["rainbow"], d["name"])
            self.assertTrue(Path(d["wallpaper"]).is_file(), d["name"])

    def test_per_app_rules_match_window_titles(self):
        rules = reel.per_app_rules()
        parsed = []
        for r in rules.split(" ; "):
            m, _, settings = r.partition(" => ")
            parsed.append((re.compile(m.removeprefix("title:")), settings))
        qml = (COMP / "ui" / "SampleWin.qml").read_text()
        self.assertIn('title: "bro-showoff-" + kind + "-" + openFx + "-" + closeFx', qml)
        for w in reel.WINDOWS:
            for o in reel.SAFE_OPEN + ("none",):
                for c in reel.SAFE_CLOSE + ("none",):
                    title = f"bro-showoff-{w}-{o}-{c}"
                    hit = next(s for rx, s in parsed if rx.search(title))
                    self.assertEqual(hit, f"open={o} close={c}", title)

    def test_write_assets(self):
        p = reel.build(motion="full", decks=self.decks[:2], has={"drip": True})
        d = Path(tempfile.mkdtemp(dir=SANDBOX))
        reel.write_assets(p, d)
        plan = json.loads((d / "plan.json").read_text())
        for name, card in plan["decks"].items():
            frag = Path(card["fragment"]).read_text()
            self.assertIn("general.col.active_border", frag)
            self.assertEqual(json.loads(Path(card["deckfile"]).read_text())["name"], name)


class Refusals(unittest.TestCase):
    def setUp(self):
        self.state = Path(SANDBOX) / ".local/state/hyprbro"
        self.state.mkdir(parents=True, exist_ok=True)
        for f in ("bailed", "send"):
            (self.state / f).unlink(missing_ok=True)
        env.run_file().unlink(missing_ok=True)

    def test_bailed(self):
        (self.state / "bailed").write_text("")
        with self.assertRaises(director.Refused):
            director.Show(quiet=True).preflight()

    def test_locked_in(self):
        (self.state / "send").write_text("locked-in\n")
        with self.assertRaises(director.Refused):
            director.Show(quiet=True).preflight()

    def test_already_on(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "showoff"])
        try:
            env.run_file().write_text(json.dumps({"pid": p.pid}))
            with self.assertRaises(director.Refused):
                director.Show(quiet=True).preflight()
            self.assertTrue(director.stop_running(timeout=3))
            p.wait(timeout=3)
        finally:
            p.kill()
            env.run_file().unlink(missing_ok=True)

    def test_stale_run_file(self):
        env.run_file().write_text(json.dumps({"pid": 2 ** 22 + 7}))
        self.assertIsNone(director.running())
        director.Show(quiet=True).preflight()

    def test_start_lock_protects_the_stage_before_a_run_record_exists(self):
        with (env.runtime_dir() / "hyprbro-showoff.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertFalse(env.run_file().exists())
            with self.assertRaisesRegex(director.Refused, "already starting or running"):
                director.Show(quiet=True, headless=(640, 360)).run()

    def test_custom_log_directory_preserves_existing_files(self):
        with tempfile.TemporaryDirectory(dir=SANDBOX) as files:
            folder = Path(files)
            witness = folder / "keep.txt"
            witness.write_text("previous data")
            with mock.patch.object(director.shutil, "which", return_value="/bin/true"):
                with self.assertRaisesRegex(director.Refused, "new or empty"):
                    director.Show(quiet=True, headless=(640, 360), log_dir=folder).run()
            self.assertEqual(witness.read_text(), "previous data")

    def test_motion_preference(self):
        w = self.state / "welcome"
        w.mkdir(parents=True, exist_ok=True)
        (w / "preferences.json").write_text('{"motion": "less"}')
        try:
            self.assertEqual(director.Show(quiet=True).motion, "less")
            self.assertEqual(director.Show(quiet=True, motion="full").motion, "full")
            os.environ["HYPRBRO_MOTION"] = "full"
            self.assertEqual(director.Show(quiet=True).motion, "full")
        finally:
            os.environ.pop("HYPRBRO_MOTION", None)
            (w / "preferences.json").unlink()


class Cli(unittest.TestCase):
    def run_cli(self, *argv):
        return subprocess.run([str(COMP / "bin" / "bro-show"), *argv], capture_output=True, text=True, timeout=30,
                              env={"HOME": SANDBOX, "PATH": "/usr/bin:/bin", "HYPRBRO_ROOT": str(ROOT),
                                   "XDG_RUNTIME_DIR": SANDBOX, "LANG": "C.UTF-8"})

    def test_plan(self):
        r = self.run_cli("off", "--plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("LongBoard", r.stdout)
        r = self.run_cli("off", "--plan", "--json", "--motion", "less", "--short")
        plan = json.loads(r.stdout)
        self.assertEqual(plan["motion"], "less")
        self.assertEqual(plan["length"], "short")

    def test_bad_act(self):
        r = self.run_cli("off", "--only", "nope", "--plan")
        self.assertEqual(r.returncode, 64)

    def test_stop_and_status_without_a_show(self):
        self.assertEqual(self.run_cli("off", "stop").returncode, 0)
        self.assertEqual(self.run_cli("status").returncode, 1)

    def test_sentences_go_to_bro_say(self):
        fake = Path(tempfile.mkdtemp(dir=SANDBOX))
        (fake / "lingo" / "bin").mkdir(parents=True)
        say = fake / "lingo" / "bin" / "bro-say"
        say.write_text('#!/bin/sh\necho "SAY $*"\n')
        say.chmod(0o755)
        envd = {"HOME": SANDBOX, "PATH": "/usr/bin:/bin", "HYPRBRO_ROOT": str(fake), "XDG_RUNTIME_DIR": SANDBOX}
        for argv, routed in ((["off", "the", "plasma"], True), (["me", "around"], True), (["off", "--plan"], False),
                             (["off", "--motion", "less", "--plan"], False)):
            r = subprocess.run([str(COMP / "bin" / "bro-show"), *argv], capture_output=True, text=True, env=envd, timeout=30)
            self.assertEqual(r.stdout.startswith("SAY show "), routed, (argv, r.stdout, r.stderr))

    def test_parser_is_documented(self):
        import tomllib
        cat = tomllib.loads((COMP / "lingo.toml").read_text())
        paths = {c["path"] for c in cat["command"]}
        for sub in ("show", "show off", "show stop", "show status"):
            self.assertIn(sub, paths)
        p = cli.build_parser()
        self.assertTrue(p.parse_args(["off", "--short", "--motion", "less"]).short)


if __name__ == "__main__":
    unittest.main(verbosity=1)

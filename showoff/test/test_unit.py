"""Show Off unit tests: the reel planner, the refusals, the CLI, the run-time assets, and the `bro show …` sentence
routing.

    python3 -I showoff/test/test_unit.py        (no compositor, no display; runs in a throwaway HOME)
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import fcntl
import hashlib
import itertools
import json
import os
import re
import shutil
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
          "HYPRBRO_DECK", "HYPRBRO_SEND", "HYPRBRO_MOTION", "HYPRBRO_RIG", "HYPRBRO_SHOWOFF_ASSETS"):
    os.environ.pop(k, None)
os.environ["HOME"] = SANDBOX
os.environ["HYPRBRO_ROOT"] = str(ROOT)
os.environ["XDG_RUNTIME_DIR"] = SANDBOX
sys.path.insert(0, str(COMP / "lib"))

from showoff import assets, cli, director, env, reel  # noqa: E402


def decks():
    return [reel.deck_card(n) for n in reel.deck_names(showcase=True)]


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
                self.assertLessEqual(p["total"], 100 if length == "full" else 55)
                self.assertGreaterEqual(p["total"], 20)
                left = window_story(p)
                self.assertFalse(any(left.values()), f"windows left open: {left}")
                for a in p["acts"]:
                    self.assertTrue(a["title"] and a["kicker"], a)
                    self.assertLessEqual(len(a.get("line", "")), 160)
        self.assertEqual(n, 64)

    def test_zalgo_showcase_is_last_and_scopes_glitch(self):
        for key, plan in self.plans():
            showcase, outro = plan["acts"][-2:]
            with self.subTest(key=key):
                self.assertEqual(showcase["id"], "zalgo")
                if key[0] == "less":
                    self.assertIn("Skipping", showcase["line"])
                    self.assertNotIn("zalgo", plan["decks"])
                    continue
                self.assertIn("Glitch stays opt-in.", showcase["line"])
                self.assertEqual(showcase["say"], "bro ride the zalgo deck")
                deck_cues = [c for c in plan["cues"] if c["do"] == "deck"]
                self.assertEqual(deck_cues[-2], {"t": showcase["start"], "do": "deck", "deck": "zalgo"})
                self.assertEqual(deck_cues[-1], dict(deck_cues[-3], t=outro["start"]))
                glitch_cues = [c for c in plan["cues"]
                               if c.get("fx") == "glitch" or c.get("close") == "glitch-out"]
                self.assertEqual(len(glitch_cues), 2 if key[4] else 0)
                self.assertTrue(all(showcase["start"] <= c["t"] < outro["start"] for c in glitch_cues))

    def test_retired_reassurance_is_absent(self):
        retired = re.compile(
            r"nothing you set (?:changes|(?:is|was) touched)|desktop (?:is untouched|is just how you left it|comes back as it was)",
            re.I,
        )
        for _, plan in self.plans():
            self.assertNotRegex(json.dumps(plan), retired)
            self.assertEqual(plan["acts"][-1]["line"], "Everything here is yours to change.")
        for path in ("README.md", "lingo.toml", "lib/showoff/cli.py", "lib/showoff/director.py"):
            self.assertNotRegex((COMP / path).read_text(), retired, path)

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
        self.assertEqual(ids, ["open", "decks", "drip", "cube", "zone", "lock", "zalgo", "outro"])
        fx = {c["fx"] for c in p["cues"] if c["do"] == "open"}
        self.assertEqual(fx, {*reel.SAFE_OPEN, "glitch"})
        self.assertIn("scatter", {c.get("close") for c in p["cues"] if c["do"] == "close"})
        self.assertEqual([c["ws"] for c in p["cues"] if c["do"] == "workspace"], [2, 3, 4, 1])
        spawned = [c for c in p["cues"] if c["do"] == "spawn"]
        self.assertEqual([c["id"] for c in spawned], ["saver", "lock"])
        self.assertEqual(spawned[1]["argv"], ["/x/bouncer", "preview", "--size", "1920x1080",
            "--background", "nightmarket", "--nightmarket-walk", "true", "--nightmarket-props", "true"])   # a preview never locks
        self.assertIn("--size", spawned[0]["argv"])
        killed = [c["id"] for c in p["cues"] if c["do"] == "kill"]
        self.assertEqual(killed, ["saver", "lock"])
        self.assertEqual(len([c for c in p["cues"] if c["do"] == "deck"]), 6)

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
        self.assertEqual(reel.deck_names("zalgo", showcase=True), [*names, "zalgo"])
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
        for title, expected in (("bro-showoff-term-stardust-glitch-out", "close=glitch-out"),
                                ("bro-showoff-term-glitch-none", "open=glitch close=none")):
            self.assertEqual(next(s for rx, s in parsed if rx.search(title)), expected)

    def test_write_assets(self):
        p = reel.build(motion="full", decks=self.decks, has={"drip": True})
        d = Path(tempfile.mkdtemp(dir=SANDBOX))
        reel.write_assets(p, d)
        plan = json.loads((d / "plan.json").read_text())
        for name, card in plan["decks"].items():
            frag = Path(card["fragment"]).read_text()
            self.assertIn("general.col.active_border", frag)
            resolved = json.loads(Path(card["deckfile"]).read_text())
            self.assertEqual(resolved["name"], name)
            if name == "zalgo":
                self.assertEqual(resolved["opt_in"], "glitch")
                self.assertEqual(resolved["bouncer"]["slide_effect"], "zalgo")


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
            # Popen can return a moment before the new command line is readable.
            while b"showoff" not in Path(f"/proc/{p.pid}/cmdline").read_bytes():
                self.assertIsNone(p.poll())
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


class Assets(unittest.TestCase):
    FILES = {"clips/boot-terminal.mp4": bytes(range(256)) * 400, "score.opus": b"OggS" + b"\x01" * 5000,
             "spectrum.json": b'{"bars": [1, 2, 3]}\n'}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=SANDBOX)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.src = self.tmp / "src"
        for name, data in self.FILES.items():
            (self.src / name).parent.mkdir(parents=True, exist_ok=True)
            (self.src / name).write_bytes(data)
        self.listing = self.tmp / "assets.manifest"
        assets.write_manifest(self.src, self.listing)

    def check(self, base, *a, **kw):
        return assets.check(*a, base=base, manifest_path=self.listing, **kw)

    def test_write_manifest(self):
        lines = [l for l in self.listing.read_text().splitlines() if not l.startswith("#")]
        self.assertEqual(lines, [f"{hashlib.sha256(d).hexdigest()}  {len(d)}  {n}" for n, d in sorted(self.FILES.items())])
        self.assertEqual(assets.manifest(self.listing),
                         {n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in self.FILES.items()})
        os.symlink("score.opus", self.src / "again.opus")
        with self.assertRaisesRegex(assets.Bad, "again.opus is a symlink"):
            assets.write_manifest(self.src, self.listing)
        os.unlink(self.src / "again.opus")
        with self.assertRaisesRegex(assets.Bad, "inside the folder"):
            assets.write_manifest(self.src, self.src / "assets.manifest")

    def test_bad_manifest_lines_are_refused(self):
        h = "a" * 64
        self.listing.write_text(f"# a comment\n\n{h}  3  clips/a.mp4\n{h}  0  two words.txt\n")
        self.assertEqual(list(assets.manifest(self.listing)), ["clips/a.mp4", "two words.txt"])
        for bad in (f"{h[:-1]}  3  a", f"{h.upper()}  3  a", f"{h} 3 a", f"{h}  -3  a", f"{h}  03  a", f"{h}  3",
                    "nonsense", f"{h}  3  /etc/passwd", f"{h}  3  ../a", f"{h}  3  a/../b", f"{h}  3  ./a",
                    f"{h}  3  a//b", f"{h}  3  a/", f"{h}  3  a\\b", f"{h}  3  a\tb", f"{h}  3  a\x1b[2J",
                    f"{h}  3  a\r", f"{h}  3  a ", f"{h}  3   a", f"{h}  3  a\n{h}  3  a", f"{h}  3  a\n{h}  3  a/b"):
            with self.subTest(bad=bad):
                self.listing.write_text(bad + "\n")
                with self.assertRaises(assets.Bad) as caught:
                    assets.manifest(self.listing)
                self.assertTrue(str(caught.exception).isprintable(), repr(str(caught.exception)))
        self.listing.write_bytes(b"\xff\xfe\n")
        with self.assertRaisesRegex(assets.Bad, "not UTF-8"):
            assets.manifest(self.listing)
        with self.assertRaisesRegex(assets.Bad, "cannot be read"):
            assets.manifest(self.tmp / "nowhere")

    def test_tracked_manifest_parses(self):
        self.assertEqual(assets.MANIFEST, COMP / "assets.manifest")
        assets.manifest()

    def test_root_and_path(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "data")}):
            self.assertEqual(assets.root(), COMP / "media")
            os.environ["HYPRBRO_SHOWOFF_ASSETS"] = "relative/ignored"
            self.assertEqual(assets.root(), COMP / "media")
            os.environ["HYPRBRO_SHOWOFF_ASSETS"] = str(self.src)
            self.assertEqual(assets.root(), self.src)
            self.assertEqual(assets.path("score.opus", manifest_path=self.listing), self.src / "score.opus")
            self.assertEqual(assets.check(manifest_path=self.listing), [])
            for name in ("other.opus", "../src/score.opus", "/etc/passwd"):
                with self.assertRaisesRegex(assets.Bad, "not in the asset manifest"):
                    assets.path(name, manifest_path=self.listing)
        self.assertEqual(assets.root(), COMP / "media")

    def test_check_says_what_is_wrong(self):
        self.assertEqual(self.check(self.src), [])
        score = self.src / "score.opus"
        data = score.read_bytes()
        score.write_bytes(data[:12])
        self.assertEqual(self.check(self.src), [f"score.opus is 12 bytes, the manifest says {len(data)}"])
        self.assertEqual(self.check(self.src, deep=False), self.check(self.src))
        score.write_bytes(data[:-1] + b"\x02")
        self.assertEqual(self.check(self.src), ["score.opus does not match the manifest (sha256)"])
        self.assertEqual(self.check(self.src, deep=False), [])
        self.assertEqual(self.check(self.src, ["spectrum.json"]), [])
        score.unlink()
        self.assertEqual(self.check(self.src), ["score.opus is missing"])
        os.mkfifo(score)
        self.assertEqual(self.check(self.src), ["score.opus is not a regular file"])
        score.unlink()
        (self.tmp / "real.opus").write_bytes(data)
        os.symlink(self.tmp / "real.opus", score)
        self.assertEqual(self.check(self.src), ["score.opus is a symlink, which is not accepted"])
        score.unlink()
        score.write_bytes(data)
        os.rename(self.src / "clips", self.tmp / "clips-elsewhere")
        self.assertEqual(self.check(self.src), ["clips/boot-terminal.mp4 is missing"])
        os.symlink(self.tmp / "clips-elsewhere", self.src / "clips")
        self.assertEqual(self.check(self.src), ["clips is a symlink, which is not accepted"])
        self.assertEqual(self.check(self.src, ["no.such"]), ["no.such is not in the asset manifest"])
        self.assertEqual(len(self.check(self.tmp / "nowhere")), len(self.FILES))
        os.symlink(self.src, self.tmp / "moved")                           # the whole folder may live elsewhere
        self.assertEqual(self.check(self.tmp / "moved", ["score.opus"]), [])

    def test_command(self):
        comp = self.tmp / "component"                       # a copy, so `manifest` rewrites the copy's manifest
        shutil.copytree(COMP / "lib", comp / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(COMP / "bin", comp / "bin")

        def run(*argv):
            return subprocess.run([str(comp / "bin" / "showoff-assets"), *argv], capture_output=True, text=True, timeout=30,
                                  env={"HOME": str(self.tmp / "home"), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})

        r = run("manifest", str(self.src))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((comp / "assets.manifest").read_text(), self.listing.read_text())
        self.assertEqual(run("check").returncode, 1)
        shutil.copytree(self.src, comp / "media")
        for command in ("pack", "unpack", "release"):
            self.assertEqual(run(command, "a", "b").returncode, 64)
        for argv in (("check",), ("check", str(self.src))):
            r = run(*argv)
            self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stderr)
        for argv in ((), ("pack", "x"), ("check", "a", "b"), ("burn",)):
            self.assertEqual(run(*argv).returncode, 64, argv)


class NewShowFiles(unittest.TestCase):
    """When does the new show play, and what is said when the classic reel stands in (lib/showoff/live.py)."""

    def setUp(self):
        from showoff import assets, live
        self.assets, self.live = assets, live
        self.tmp = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        self.root = self.tmp / "installed"
        self.src = self.tmp / "src"
        (self.src / "clips").mkdir(parents=True)
        (self.src / "clips" / "a.mp4").write_bytes(b"a" * 1000)
        (self.src / "score.opus").write_bytes(b"s" * 500)
        self.man = self.tmp / "manifest"
        assets.write_manifest(self.src, self.man)
        self.old = {k: os.environ.get(k) for k in ("HYPRBRO_SHOWOFF_ASSETS", "HYPRBRO_SHOWOFF_MANIFEST", "HYPRLAND_INSTANCE_SIGNATURE")}
        os.environ["HYPRBRO_SHOWOFF_ASSETS"] = str(self.root)
        os.environ["HYPRBRO_SHOWOFF_MANIFEST"] = str(self.man)
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)

    def tearDown(self):
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_nothing_installed(self):
        bad = self.live.problems()
        self.assertTrue(bad)
        self.assertFalse(self.live.installed())
        self.assertEqual(self.live.stand_in_line(bad), "the new show's files aren't here yet, so here's the classic reel.")

    def test_installed_and_matching(self):
        shutil.copytree(self.src, self.root)
        self.assertEqual(self.live.problems(), [])

    def test_a_file_missing_or_wrong(self):
        shutil.copytree(self.src, self.root)
        (self.root / "score.opus").write_bytes(b"x" * 500)
        bad = self.live.problems()
        self.assertEqual(len(bad), 1)
        self.assertIn("score.opus", bad[0])
        line = self.live.stand_in_line(bad)
        self.assertTrue(line.startswith("the new show's files don't match (") and line.endswith("so here's the classic reel."))
        self.assertNotIn("\n", line)
        (self.root / "clips" / "a.mp4").unlink()
        self.assertEqual(len(self.live.problems()), 2)

    def test_the_screensaver_waits_for_the_show(self):
        player = self.live.LiveShow.__new__(self.live.LiveShow)
        player.host_socket = "/nowhere"
        player.stage = mock.Mock(runtime=self.tmp, wl="wayland-1", run_dir=self.tmp)
        with mock.patch.object(self.live, "presenter_tools", return_value=["/usr/bin/true"]), \
                mock.patch.object(self.live.director, "focused_monitor", return_value=None), \
                mock.patch.object(self.live.director, "host_json", return_value=[]), \
                mock.patch.object(self.live.director, "host_ctl", return_value="ok") as ctl, \
                self.assertRaises(self.live.PresenterFailed):
            player._start_presenter(None)
        player.presenter.wait()
        rule = ctl.call_args.args[1]
        self.assertIn('class = "^bro-showoff$"', rule)
        self.assertIn('idle_inhibit = "focus"', rule)

    def _cli(self, *argv, **extra):
        e = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(self.tmp / "home"), "XDG_RUNTIME_DIR": str(self.tmp),
             "HYPRBRO_SHOWOFF_ASSETS": str(self.root), "HYPRBRO_SHOWOFF_MANIFEST": str(self.man), "HYPRBRO_MOTION": "full", **extra}
        return subprocess.run([str(COMP / "bin" / "bro-show"), *argv], capture_output=True, text=True, env=e, timeout=30)

    def test_plan_and_status_say_which_show_and_why(self):
        r = self._cli("off", "--plan")                       # nothing installed: the classic reel, and the reason
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the classic reel", r.stdout.splitlines()[0])
        self.assertIn("why the classic reel: the new show's files aren't here yet", r.stdout)
        self.assertEqual(json.loads(self._cli("off", "--plan", "--json").stdout)["show"], "classic")
        r = self._cli("status")
        self.assertEqual(r.returncode, 1)
        self.assertIn("would play the classic reel: the new show's files aren't here yet", r.stdout)
        shutil.copytree(self.src, self.root)                 # installed and matching: the new show
        r = self._cli("off", "--plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the new show", r.stdout.splitlines()[0])
        self.assertIn("Cold open", r.stdout)
        self.assertIn("Golden Era", r.stdout)
        j = json.loads(self._cli("off", "--plan", "--json").stdout)
        sys.path.insert(0, str(COMP / "film"))
        import timeline
        self.assertEqual((j["show"], j["bars"]), ("new", 62))
        self.assertNotIn("zalgo", json.dumps(j).lower())
        self.assertIn("would play the new show", self._cli("status").stdout)
        r = self._cli("off", "--plan", HYPRBRO_MOTION="less")    # less motion: the classic reel, and it says so
        self.assertIn("the classic reel", r.stdout.splitlines()[0])
        self.assertIn("less motion", r.stdout)
        self.assertNotIn("why the classic reel", self._cli("off", "--short", "--plan").stdout)   # asked for by name

    def test_zalgo_track_is_plain_outside_the_player(self):
        decks = json.loads((COMP / "film" / "names.json").read_text())["decks"]
        self.assertEqual([(d["id"], d["track"]) for d in decks if d.get("track_glitch")],
                         [("zalgo", "Zalgo (glitch Remix)")])

    def test_beat_sheet_is_whole(self):
        """With every combination of Bruddy's switches: shots tile the show with no gap or overlap, sections tile whole
        bars, every cue sits in a shot of its deck, and Pass off is six bars shorter on the other score."""
        sys.path.insert(0, str(COMP / "film"))
        import sheet
        names = {x["id"] for x in json.loads((COMP / "film" / "names.json").read_text())["decks"]}
        full = sheet.load({"pass": True, "campfire": True, "roulette": True})
        for combo in itertools.product((True, False), repeat=3):
            sw = dict(zip(("pass", "campfire", "roulette"), combo))
            d = sheet.load(sw)
            t = 1.0
            for s in d["shots"]:
                self.assertAlmostEqual(s["bar"], t, places=6, msg=f"{sw} {s}")
                t = s["bar"] + s["bars"]
            self.assertAlmostEqual(t, d["bars"] + 1, places=6)
            t = 1
            for sec in d["sections"]:
                self.assertEqual(sec["bar"], t, msg=f"{sw} {sec}")
                t += sec["bars"]
            self.assertEqual(t, d["bars"] + 1)
            self.assertEqual(d["bars"], full["bars"] - (0 if sw["pass"] else 6))
            self.assertEqual(sheet.score_name(d), "score" if sw["pass"] else f"score-{d['bars']}")
            self.assertEqual(any(s.get("clip") == "bruddy-pass" for s in d["shots"]), sw["pass"])
            self.assertEqual(any(s.get("as_clip") == "hellfire-campfire" for s in d["shots"]), sw["campfire"])
            self.assertEqual([s.get("as_clip") for s in d["sections"] if s["id"] == "roulette"],
                             ["roulette-bruddy" if sw["roulette"] else "roulette"])
            for s in d["shots"]:
                if s["kind"] == "desk":
                    self.assertIn(s["deck"], names)
            for c in d["cues"]:
                host = [s for s in d["shots"] if s["bar"] <= c["bar"] < s["bar"] + s["bars"]]
                self.assertTrue(host and host[0].get("deck") == c["deck"], msg=f"{sw}: cue {c} is not inside a shot of its deck")
            for v in d.get("voice", []):
                self.assertTrue(1 <= v["bar"] <= d["bars"] and 1 <= v["beat"] < 5 and 0 <= v["gain"] <= 1 and v["take"] in ("dry", "big"))


class Cli(unittest.TestCase):
    def run_cli(self, *argv):
        return subprocess.run([str(COMP / "bin" / "bro-show"), *argv], capture_output=True, text=True, timeout=30,
                              env={"HOME": SANDBOX, "PATH": "/usr/bin:/bin", "HYPRBRO_ROOT": str(ROOT),
                                   "XDG_RUNTIME_DIR": SANDBOX, "LANG": "C.UTF-8"})

    def test_plan(self):
        r = self.run_cli("off", "--plan")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("the new show", r.stdout)
        total = json.loads(self.run_cli("off", "--plan", "--json").stdout)["total"]
        self.assertIn(f"about {({1: 'a minute', 2: 'two minutes', 3: 'three minutes'})[round(total / 60)]}", self.run_cli().stdout)
        for flags in (("--motion", "less"), ("--short",)):
            r = self.run_cli("off", "--plan", *flags)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("LongBoard: Zalgo", r.stdout)
        r = self.run_cli("off", "--plan", "--json", "--motion", "less", "--short")
        plan = json.loads(r.stdout)
        self.assertEqual(plan["motion"], "less")
        self.assertEqual(plan["length"], "short")
        self.assertNotEqual(plan["acts"][-2]["id"], "zalgo")
        self.assertNotIn("zalgo", plan["decks"])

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


class OfflineMedia(unittest.TestCase):
    def test_little_bro_plays_on_every_deck_of_the_roulette(self):
        sys.path[:0] = [str(COMP / "film"), str(COMP / "film/bar")]
        import show
        import timeline
        for glitch in (False, True):
            bars = timeline.plan(glitch)
            decks = [mock.Mock(spec=["action"]) for _ in range(2)]
            tricks = {}
            for b in bars:
                if b.music in ("business", "roulette"):
                    for offset, label, ask, args in show.beats(mock.Mock(bars=bars, decks=decks), decks[b.stage], b, 0):
                        if label == "sack away":
                            self.assertEqual((b.index, args), (2, ("nod",)))
                            continue
                        self.assertEqual(label, "trick")
                        tricks.setdefault(b.number + (offset > 1), set()).add((decks.index(next(d for d in decks if d.action is ask)), args[0]))
            wanted = {b.number: {(b.stage, "hacky sack" if b.index < 3 else "longboard")}
                      for b in bars if b.music == "roulette"}
            self.assertEqual(tricks, wanted)

    def test_the_cube_comes_home(self):
        """The swipe ends within reach of the first workspace, at a speed that can't carry it past."""
        sys.path[:0] = [str(COMP / "film"), str(COMP / "film/bar")]
        from desktops import Deck
        deck = Deck.__new__(Deck)
        deck.cube, deck.show, deck.st = True, mock.Mock(), mock.Mock(**{"ctl.return_value": "ok"})
        deck.spin()
        parts = [tuple(map(float, p[1:].split(":"))) for p in deck.st.ctl.call_args.args[-1].split(",")]
        faces = sum(dx for dx, _ in parts)/300
        dx, ms = parts[-1]
        self.assertEqual((round(faces), round(faces+.12*2*dx/300/ms*1000)), (4, 4))

    def test_live_timeline(self):
        sys.path.insert(0, str(COMP / "film"))
        import timeline
        for glitch, roulette, length in [(False, True, 62), (True, True, 67), (False, False, 56), (True, False, 60)]:
            bars = timeline.plan(glitch, roulette)
            self.assertEqual(len(bars), length)
            self.assertEqual(sum(b.deck == "zalgo" for b in bars), (4+roulette)*glitch)
            self.assertEqual(bars[-1].deck, "golden-era")
            self.assertEqual([b.stage for b in bars if b.cut], [i%2 for i in range(sum(bool(b.cut) for b in bars))])
            self.assertEqual([b.number for b in bars if b.gate], [7,21,27,33,39,45,49]+([53] if glitch else []))
        for glitch, length in [(False, 66), (True, 71)]:
            bars = timeline.plan(glitch, market=True)
            self.assertEqual(len(bars), length)
            self.assertEqual(bars[48].gate, "E6n")
            self.assertEqual(bars[52].music, "zalgo" if glitch else "business")
            timeline.insert(bars, 52, 1, True, True)
            self.assertEqual((bars[52].fill, bars[52].music), ("V5", "H-nightmarket"))
        self.assertFalse(timeline.prefer_short([]))
        self.assertFalse(timeline.prefer_short([1.41, .44, .53, .47, .31]))     # one hiccup
        self.assertTrue(timeline.prefer_short([.97, .58, .92, .96, .44]))       # four late Decks in this finale
        bars = timeline.plan(False)
        for n, expected in enumerate(["V1", "V2", "V3", "V1"], 1):
            timeline.insert(bars, 25+n, n, True, True)
            self.assertEqual(bars[25+n].fill, expected)
            self.assertEqual(bars[25+n].music, "H-gamergirl")
        self.assertEqual(bars[30].gate, "E3")

    def test_the_film_still_fits_this_studio(self):
        # The film makes a few edits to its own copy of Studio. This says so when Studio's side of one has moved.
        sys.path[:0] = [str(COMP / "film"), str(COMP / "film/bar")]
        import desktops
        with tempfile.TemporaryDirectory(dir=SANDBOX) as home:
            shell = desktops.private_studio(Path(home) / "studio", Path(home) / "spots.json")
            self.assertIn("FILM Studio painted", shell.read_text())
            self.assertNotIn("stage.py", (shell.parent / "stages/LittleBro.qml").read_text())

    def test_the_close_up_changes_size_and_scale_together(self):
        sys.path[:0] = [str(COMP / "film"), str(COMP / "film/bar")]
        import desktops
        done = []
        deck = desktops.Deck.__new__(desktops.Deck)
        deck.addr = "0x1"
        deck.st = mock.Mock(eval=lambda lua: done.append(("desktop", lua)) or "ok")
        outer = mock.Mock(dispatch=lambda lua: done.append(("window", lua)) or "ok")
        deck.show = mock.Mock(outer=outer, deck_pixels=(1920, 1200), sharp=1.5)
        with mock.patch.object(desktops, "wait_for", lambda *a, **k: (1, 3840, 2400)):
            deck.closeup(True)
        # The window first would shrink the desktop into a corner until its scale caught up.
        self.assertEqual([who for who, _ in done], ["desktop", "window"])
        self.assertIn('mode="3840x2400", scale=3.0', done[0][1])

    def test_simultaneous_stage_actions_keep_separate_temp_files(self):
        sys.path[:0] = [str(COMP / "film"), str(COMP / "film/bar")]
        from desktops import publish
        a, b = (Path(SANDBOX) / ("bruddy-action." + sig) for sig in "AB")
        replace = Path.replace

        def interleave(tmp, target):
            if target == a:
                publish(b, "B")
            return replace(tmp, target)

        with mock.patch.object(Path, "replace", interleave):
            publish(a, "A")
        self.assertEqual([json.loads(p.read_text()) for p in (a, b)], ["A", "B"])

    def test_interrupt_during_warmup_cannot_leave_a_late_helper(self):
        sys.path.insert(0, str(COMP / "film"))
        import rig
        with tempfile.TemporaryDirectory(dir=SANDBOX) as home:
            stage = rig.FilmStage(name="deck-B", size=(1280, 720), run_dir=Path(home))
            stage.stop()
            with mock.patch("subprocess.Popen") as spawn:
                with self.assertRaises(rig.stagemod.StageError):
                    stage.spawn(["qs"])
                spawn.assert_not_called()

    def test_stage_start_only_extends_the_startup_timeout(self):
        sys.path[:0] = [str(COMP / "film"), str(COMP / "film/bar")]
        from desktops import Deck
        deck = object.__new__(Deck)
        deck.id, deck.show, deck.st = "B", mock.Mock(), mock.Mock(control_timeout=4.)
        def slow_load():
            self.assertGreater(deck.st.control_timeout, 4.)
            raise TimeoutError("cold plugin")
        deck._start = slow_load
        deck.start()
        self.assertTrue(deck.start_finished)
        self.assertEqual(deck.st.control_timeout, 4.)
        deck.show.say.assert_called_once_with("stage B startup: cold plugin")

    def test_slow_outro_ride_only_starts_once(self):
        sys.path.insert(0, str(COMP / "film"))
        sys.path.insert(0, str(COMP / "film/bar"))
        from desktops import Deck
        import timeline
        deck = object.__new__(Deck)
        deck.show, deck.ride, deck.park = mock.Mock(), mock.Mock(), mock.Mock()
        deck.pending = None
        for market in (True, False):
            deck.request(timeline.plan(False, False, market)[-6])
        deck.show.worker.assert_called_once()
        deck.show.worker.call_args.args[0]()
        deck.ride.assert_called_once()
        self.assertIsNone(deck.pending)

    def test_score_routes(self):
        sys.path.insert(0, str(COMP / "film"))
        import soundtrack
        import timeline
        media = COMP / "media"
        cues = json.loads((media / "score/cues.json").read_text())
        for route, keys in cues["paths"].items():
            bars = timeline.plan("zalgo" in keys, any(k.startswith("roulette") for k in keys), "nightmarket" in keys)
            actual = [soundtrack.Score.key(b) for b in bars if b.index == 0]
            self.assertEqual(actual, keys)
            self.assertEqual([cues["segments"][k]["bars"] for k in keys], [b.count for b in bars if b.index == 0])
        bars = timeline.plan(True, market=timeline.has_market(media))
        score = soundtrack.Score(media, bars, {}, bool(shutil.which("ffmpeg")), self.fail)
        for i in reversed([i for i, b in enumerate(bars) if b.gate]):
            timeline.insert(bars, i, 1, True, True)
        for b in bars:
            if score.enabled:
                self.assertEqual(len(score.render(b)), soundtrack.FRAMES * 4)
            levels, peaks = score.spectrum(b, 0)
            self.assertEqual(len(levels), 24)
            self.assertEqual(len(peaks), 24)
            self.assertEqual(levels, score.spec[score.key(b)]["frames"][120*b.index])

    def test_workbench_media(self):
        from showoff import live
        self.assertEqual(live.assets_root(), COMP / "media")
        self.assertEqual(live.problems(), [])
        self.assertFalse((COMP / "assets.release").exists())
        self.assertNotIn("fetch", (COMP / "hooks/install").read_text())
        self.assertNotIn("fetch", (COMP / "lib/showoff/cli.py").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=1)

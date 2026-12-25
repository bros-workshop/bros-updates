"""Show Off unit tests: the reel planner, the refusals, the CLI, the run-time assets, and the `bro show …` sentence
routing.

    python3 -I showoff/test/test_unit.py        (no compositor, no display; runs in a throwaway HOME)
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import fcntl
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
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
        self.assertEqual([c["id"] for c in spawned], ["saver", "lock", "zalgo-lock"])
        self.assertEqual(spawned[1]["argv"], ["/x/bouncer", "preview", "--size", "1920x1080"])   # a preview never locks
        self.assertIn("--size", spawned[0]["argv"])
        killed = [c["id"] for c in p["cues"] if c["do"] == "kill"]
        self.assertEqual(killed, ["saver", "lock", "zalgo-lock"])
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


def tree(top):
    """Everything under `top`, symlinks not followed: {relative name: bytes | "-> target" | "dir"}."""
    seen = {}
    for folder, dirs, files in os.walk(top):
        for name in dirs + files:
            p = Path(folder) / name
            key = str(p.relative_to(top))
            seen[key] = "-> " + os.readlink(p) if p.is_symlink() else "dir" if p.is_dir() else p.read_bytes()
    return seen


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

    def pack(self, name="a.tar"):
        return assets.pack(self.src, self.tmp / name, manifest_path=self.listing)

    def unpack(self, archive, dest):
        assets.unpack(archive, dest, manifest_path=self.listing)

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
            self.assertEqual(assets.root(), self.tmp / "data" / "hyprbro" / "showoff")
            os.environ["HYPRBRO_SHOWOFF_ASSETS"] = "relative/ignored"
            self.assertEqual(assets.root(), self.tmp / "data" / "hyprbro" / "showoff")
            os.environ["HYPRBRO_SHOWOFF_ASSETS"] = str(self.src)
            self.assertEqual(assets.root(), self.src)
            self.assertEqual(assets.path("score.opus", manifest_path=self.listing), self.src / "score.opus")
            self.assertEqual(assets.check(manifest_path=self.listing), [])
            for name in ("other.opus", "../src/score.opus", "/etc/passwd"):
                with self.assertRaisesRegex(assets.Bad, "not in the asset manifest"):
                    assets.path(name, manifest_path=self.listing)
        self.assertEqual(assets.root(), Path(SANDBOX) / ".local/share/hyprbro/showoff")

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

    def test_pack_is_reproducible_and_unpacks_byte_identical(self):
        first = self.pack("one.tar")
        for name in self.FILES:                                              # nothing about the files but their bytes
            os.utime(self.src / name, (1, 1))
            (self.src / name).chmod(0o600)
        (self.src / "an-empty-folder").mkdir()
        second = self.pack("two.tar")
        one, two = (self.tmp / "one.tar").read_bytes(), (self.tmp / "two.tar").read_bytes()
        self.assertEqual(one, two)
        self.assertEqual(first, second)
        self.assertEqual(first, hashlib.sha256(one).hexdigest())
        with tarfile.open(self.tmp / "one.tar", "r:") as tar:
            members = tar.getmembers()
        self.assertEqual([m.name for m in members], sorted(self.FILES))
        for m in members:
            self.assertEqual((m.isreg(), m.mtime, m.uid, m.gid, m.uname, m.gname, m.mode), (True, 0, 0, 0, "", "", 0o644))
        dest = self.tmp / "deep" / "installed"
        for _ in range(2):                                                    # a fresh install, then over itself
            self.unpack(self.tmp / "one.tar", dest)
            self.assertEqual(self.check(dest), [])
            self.assertEqual({k: v for k, v in tree(dest).items() if v != "dir"}, self.FILES)
        (dest / "score.opus").write_bytes(b"damaged")
        self.unpack(self.tmp / "one.tar", dest)
        self.assertEqual(self.check(dest), [])
        self.assertEqual(self.pack("three.tar"), first)
        again = assets.pack(dest, self.tmp / "four.tar", manifest_path=self.listing)
        self.assertEqual(again, first)

    def test_pack_wants_exactly_the_manifest(self):
        out = self.tmp / "a.tar"
        (self.src / "extra.bin").write_bytes(b"x")
        with self.assertRaisesRegex(assets.Bad, "extra.bin is in .* but not in the asset manifest"):
            self.pack()
        (self.src / "extra.bin").unlink()
        (self.src / "spectrum.json").unlink()
        with self.assertRaisesRegex(assets.Bad, "spectrum.json is missing"):
            self.pack()
        os.symlink("score.opus", self.src / "spectrum.json")
        with self.assertRaisesRegex(assets.Bad, "spectrum.json is a symlink"):
            self.pack()
        (self.src / "spectrum.json").unlink()
        (self.src / "spectrum.json").write_bytes(b"other")
        with self.assertRaisesRegex(assets.Bad, "spectrum.json is 5 bytes"):
            self.pack()
        (self.src / "spectrum.json").write_bytes(self.FILES["spectrum.json"])
        self.assertFalse(out.exists())
        with self.assertRaisesRegex(assets.Bad, "inside the folder"):
            assets.pack(self.src, self.src / "a.tar", manifest_path=self.listing)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["assets.manifest", "src"])

    def archive(self, members):
        """A hand-made archive: [(name, bytes) | TarInfo]."""
        path = self.tmp / "hostile.tar"
        with tarfile.open(path, "w:", format=tarfile.PAX_FORMAT) as tar:
            for m in members:
                if isinstance(m, tarfile.TarInfo):
                    tar.addfile(m)
                    continue
                info = tarfile.TarInfo(m[0])
                info.size = len(m[1])
                tar.addfile(info, io.BytesIO(m[1]))
        return path

    def special(self, name, kind, target=""):
        info = tarfile.TarInfo(name)
        info.type, info.linkname = kind, target
        return info

    def hostile(self):
        """(label, make the archive, what the refusal says)."""
        good = sorted(self.FILES.items())
        clip, score, spec = good
        self.pack("good.tar")
        packed = (self.tmp / "good.tar").read_bytes()
        with tarfile.open(self.tmp / "good.tar", "r:") as tar:
            last = tar.getmembers()[-1]
            middle = tar.getmember("score.opus")

        def raw(data):
            (self.tmp / "hostile.tar").write_bytes(data)
            return self.tmp / "hostile.tar"

        def flipped():
            data = bytearray(packed)
            data[last.offset_data + 3] ^= 1
            return raw(bytes(data))

        yield "tampered byte", flipped, "does not match the manifest"
        yield "archive cut inside a file", lambda: raw(packed[:middle.offset_data + 100]), "cannot unpack"
        yield "archive cut between files", lambda: raw(packed[:middle.offset]), "lacks score.opus"
        yield "truncated file", lambda: self.archive([clip, (score[0], score[1][:-7]), spec]), "the manifest says"
        yield "missing member", lambda: self.archive([clip, score]), "lacks spectrum.json"
        yield "extra member", lambda: self.archive([*good, ("extra.bin", b"x")]), "not in the asset manifest"
        yield "dot-dot member", lambda: self.archive([clip, ("../x", b"x"), score, spec]), r"\.\. part"
        yield "dot-dot inside", lambda: self.archive([("clips/../../x", b"x"), *good]), r"\.\. part"
        yield "absolute member", lambda: self.archive([clip, (str(self.tmp / "x"), b"x")]), "absolute path"
        yield "duplicate member", lambda: self.archive([*good, spec]), "twice"
        yield ("symlink member", lambda: self.archive([clip, self.special("score.opus", tarfile.SYMTYPE, "../x"), spec]),
               "not a plain file")
        yield ("hard link member", lambda: self.archive([*good[:2], self.special("spectrum.json", tarfile.LNKTYPE, "score.opus")]),
               "not a plain file")
        yield "device member", lambda: self.archive([clip, self.special("score.opus", tarfile.CHRTYPE)]), "not a plain file"
        yield "fifo member", lambda: self.archive([clip, self.special("score.opus", tarfile.FIFOTYPE)]), "not a plain file"
        yield "folder member", lambda: self.archive([self.special("clips", tarfile.DIRTYPE), *good]), "not a plain file"
        yield "not a tar", lambda: raw(b"hello, this is not a tar file" * 100), "cannot unpack"
        yield "no archive", lambda: self.tmp / "nowhere.tar", "cannot unpack"

    def test_hostile_archives_install_nothing(self):
        cases = list(self.hostile())
        dest = self.tmp / "dest"
        for installed in (False, True):
            if installed:                       # a good install, one file of it stale: all of it must stay as it was
                self.unpack(self.tmp / "good.tar", dest)
                (dest / "spectrum.json").write_bytes(b"an older, previously installed file")
            for label, make, why in cases:
                with self.subTest(label, installed=installed):
                    archive = make()
                    before = tree(self.tmp)
                    with self.assertRaisesRegex(assets.Bad, why) as caught:
                        self.unpack(archive, dest)
                    self.assertTrue(str(caught.exception).isprintable())
                    self.assertEqual(tree(self.tmp), before)       # inside the destination and outside: nothing moved
                    self.assertEqual(dest.exists(), installed)

    def test_unpack_never_writes_through_a_link_in_the_destination(self):
        self.pack("good.tar")
        dest, outside = self.tmp / "dest", self.tmp / "outside"
        dest.mkdir()
        outside.mkdir()
        os.symlink(outside, dest / "clips")
        before = tree(self.tmp)
        with self.assertRaisesRegex(assets.Bad, "clips in the destination is a symlink"):
            self.unpack(self.tmp / "good.tar", dest)
        self.assertEqual(tree(self.tmp), before)
        (dest / "clips").unlink()
        (outside / "score").write_bytes(b"mine")
        os.symlink(outside / "score", dest / "score.opus")          # a link where a file goes is replaced, not followed
        self.unpack(self.tmp / "good.tar", dest)
        self.assertEqual((outside / "score").read_bytes(), b"mine")
        self.assertFalse((dest / "score.opus").is_symlink())
        self.assertEqual(self.check(dest), [])
        (dest / "spectrum.json").unlink()
        (dest / "spectrum.json").mkdir()
        before = tree(self.tmp)
        with self.assertRaisesRegex(assets.Bad, "spectrum.json in the destination is a folder"):
            self.unpack(self.tmp / "good.tar", dest)
        self.assertEqual(tree(self.tmp), before)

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
        r = run("pack", str(self.src), str(self.tmp / "release.tar"))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = (self.tmp / "release.tar").read_bytes()
        self.assertEqual(r.stdout.split()[:2], [hashlib.sha256(data).hexdigest(), str(len(data))])
        r = run("check")
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, "spectrum.json is missing"))
        r = run("unpack", str(self.tmp / "release.tar"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.tmp / "home/.local/share/hyprbro/showoff/score.opus").is_file())
        self.assertEqual(run("check").returncode, 1)  # a legacy install cannot override the checkout
        shutil.copytree(self.src, comp / "media")
        self.assertNotEqual(run("release", "RELEASE_TAG", str(self.tmp)).returncode, 0)
        result = run("release", "v2026.12.0", str(self.tmp))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()).read_bytes(), data)
        self.assertIn("/download/v2026.12.0/", (comp / "assets.release").read_text())
        for argv in (("check",), ("check", str(self.src))):
            r = run(*argv)
            self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stderr)
        r = run("unpack", str(self.tmp / "nowhere.tar"), str(self.tmp / "d"))
        self.assertEqual((r.returncode, len(r.stderr.splitlines())), (1, 1), r.stderr)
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
        import sheet
        now = sheet.load()                                   # the sheet as Bruddy's switches stand today
        self.assertEqual((j["show"], j["bars"]), ("new", now["bars"]))
        pet = json.loads((ROOT / "core/product-names.json").read_text())["desktop_pet"]
        self.assertEqual(f"{pet}: Pass" in self._cli("off", "--plan").stdout, bool(now["bruddy"]["pass"]))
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
            self.assertIn("LongBoard: Zalgo", r.stdout)
        r = self.run_cli("off", "--plan", "--json", "--motion", "less", "--short")
        plan = json.loads(r.stdout)
        self.assertEqual(plan["motion"], "less")
        self.assertEqual(plan["length"], "short")
        self.assertEqual(plan["acts"][-2]["id"], "zalgo")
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
    def test_live_timeline(self):
        from types import SimpleNamespace
        with mock.patch.object(sys, "path", [str(COMP / "film"), *sys.path]):
            import show
            import previews
        with tempfile.TemporaryDirectory() as work:
            film = show.Show(SimpleNamespace(out=Path(work)/"run", lazy=True, shoot_clips=False,
                                             both_live=True, score=COMP/"media"))
            self.addCleanup(film._log.close)
            film.deck_size = (2560, 1600)
            clips = previews.playlist(film, 0, 172)
            for cue in clips:
                if "command" not in cue:
                    continue
                cmd = cue["command"]
                width, height = map(int, cmd[cmd.index("--size") + 1].split("x"))
                self.assertEqual(width * 5, height * 8)
                self.assertLessEqual(width, 800)
            self.assertEqual([(c["name"], c["at"], c["seconds"]) for c in clips
                              if c["name"].startswith("arcade-")][-2:],
                             [("arcade-night", 82, 1.5), ("arcade-survivors", 83.5, .5)])
            self.assertEqual([c["name"] for c in clips if "file" in c], ["boot"])
            self.assertEqual([c["at"] for c in clips if "nightmarket-decks" in c["name"]],
                             [104, 105, 106, 107])
            self.assertTrue(all(":film:" in c["command"] for c in clips if "command" in c))
            events = film.events(0, 172)
            self.assertFalse({"lock", "drag", "password"} & {kind for _, kind, _ in events})
            self.assertEqual(sum(kind == "toast" for _, kind, _ in events), 2)
            # The renderer intervals and real desks must cover each beat exactly once.
            spans = [(c["at"], c["at"]+c["seconds"]) for c in clips]
            for shot in film.shots["shots"]:
                if film.is_live(shot) or shot["kind"] == "ui":
                    start = show.bar_t(shot["bar"])
                    spans.append((start, start + shot["bars"]*2))
            end = 0
            for start, stop in sorted(spans):
                self.assertEqual(start, end)
                end = stop
            self.assertEqual(end, 172)


    def test_workbench_and_compatibility_pin(self):
        from showoff import live
        self.assertEqual(live.assets_root(), COMP / "media")
        self.assertEqual(live.problems(), [])
        lines = (COMP / "assets.release").read_text().splitlines()
        pin, size, url = next(x.split() for x in lines if x and not x.startswith("#"))
        with tempfile.TemporaryDirectory() as work:
            archive = Path(work) / "showoff.tar"
            self.assertEqual(assets.pack(COMP / "media", archive), pin)
            self.assertEqual(archive.stat().st_size, int(size))
            self.assertLess(int(size), 9_000_000)
        self.assertTrue(url.endswith(f"/showoff-assets-{pin[:12]}.tar"))
        self.assertNotIn("fetch", (COMP / "hooks/install").read_text())
        self.assertNotIn("fetch", (COMP / "lib/showoff/cli.py").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=1)

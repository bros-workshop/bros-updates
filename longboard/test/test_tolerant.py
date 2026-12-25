"""A saved setting this release cannot accept never stops a ride or a later save (rule from the lead designer).
Sandboxed `bro deck` runs: throwaway HOME and XDG dirs, stubs for every system tool, and the stub log stays empty."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STUBS = ("hyprctl", "systemctl", "loginctl", "pkexec", "pacman", "reboot", "poweroff", "shutdown", "notify-send", "sudo")


class Tolerant(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="lbt-tolerant-"))
        stubs = self.home / "stubs"
        stubs.mkdir()
        for name in STUBS:
            (stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{self.home}/stub.log"\nexit {1 if name == "sudo" else 0}\n')
            (stubs / name).chmod(0o755)
        h = self.home
        self.env = {"HOME": str(h), "XDG_CONFIG_HOME": str(h / ".config"), "XDG_STATE_HOME": str(h / ".local/state"),
                    "XDG_CACHE_HOME": str(h / ".cache"), "XDG_DATA_HOME": str(h / ".local/share"),
                    "PATH": f"{stubs}:/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1", "LC_ALL": "C.UTF-8"}
        self.overrides = h / ".config/hyprbro/deck-overrides.json"
        self.state = h / ".local/state/hyprbro"

    def tearDown(self):
        self.assertFalse((self.home / "stub.log").exists(), "a system tool was reached")
        shutil.rmtree(self.home, ignore_errors=True)

    def bro(self, *argv):
        return subprocess.run([ROOT / "bin/bro", *argv], cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=120)

    def save(self, data):
        self.overrides.parent.mkdir(parents=True, exist_ok=True)
        self.overrides.write_text(json.dumps(data, indent=2) + "\n")
        return self.overrides.read_bytes()

    def ride(self, deck="golden-era"):
        r = self.bro("deck", "ride", deck, "--no-hooks")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        return r, json.loads((self.state / "deck.json").read_text())

    def test_a_unknown_enum_value(self):
        before = self.save({"version": 1, "all": {"window": {"blur_variant": "nebula"}},
                            "decks": {"golden-era": {"cursor": {"look": "plaid"}}}})
        r, deck = self.ride()
        self.assertEqual(deck["window"]["blur_variant"], "kawase")
        self.assertEqual(deck["cursor"]["look"], "rainbow")
        for key in ("window.blur_variant", "cursor.look"):
            self.assertIn(f"your saved {key}", r.stderr)
        self.assertEqual(r.stderr.count("nothing was deleted"), 2, r.stderr)
        self.assertEqual(len(deck["_resolved"]["set_aside"]), 2)
        self.assertEqual(self.overrides.read_bytes(), before)

    def test_b_number_out_of_range(self):
        before = self.save({"version": 1, "all": {"cursor": {"size": 200}}, "decks": {}})
        r, deck = self.ride()
        self.assertEqual(deck["cursor"]["size"], 128)
        self.assertIn("your saved cursor.size 200", r.stderr)
        self.assertIn("using 128", r.stderr)
        self.assertIn("nothing was deleted", r.stderr)
        self.assertEqual(self.overrides.read_bytes(), before)
        low = self.save({"version": 1, "all": {"cursor": {"size": 4}}, "decks": {}})
        r, deck = self.ride()
        self.assertEqual(deck["cursor"]["size"], 16)
        self.assertEqual(self.overrides.read_bytes(), low)

    def test_c_unknown_key_in_a_closed_object(self):
        before = self.save({"version": 1, "all": {"palette": {"terminal": {"nebula": "#fff"}},
                                                   "brand_new_section": {"x": 1}}, "decks": {}})
        r, deck = self.ride()
        self.assertIn("your saved palette.terminal.nebula", r.stderr)
        self.assertIn("a setting this release does not know", r.stderr)
        self.assertIn("nothing was deleted", r.stderr)
        self.assertNotIn("nebula", json.dumps(deck["palette"]))
        self.assertEqual(deck["brand_new_section"], {"x": 1})  # an open schema keeps what it does not list
        self.assertEqual(self.overrides.read_bytes(), before)

    def test_d_missing_current_deck(self):
        before = self.save({"version": 1, "all": {"cursor": {"size": 200}}, "decks": {"nosuchdeck": {"window": {"border": 3}}}})
        (self.state / "longboard").mkdir(parents=True)
        (self.state / "longboard/current").write_text("nosuchdeck\n")
        cur = self.bro("deck", "get", "cursor.size")
        self.assertEqual(cur.returncode, 0, cur)
        for argv in (("deck", "ride", "current", "--no-hooks"), ("deck", "reapply")):
            (self.state / "longboard/current").write_text("nosuchdeck\n")
            r = self.bro(*argv)
            self.assertEqual(r.returncode, 0, (argv, r.stdout, r.stderr))
            self.assertIn("the deck you were riding (nosuchdeck) is not in this release; riding Golden Era instead "
                          "(your settings for it are kept)", r.stderr)
            self.assertEqual(json.loads((self.state / "deck.json").read_text())["name"], "golden-era")
        self.assertEqual(self.overrides.read_bytes(), before)
        (self.state / "longboard/current").write_text("nosuchdeck\n")
        self.assertEqual(self.bro("deck", "doctor").returncode, 1)

    def test_e_strictness_kept(self):
        r = self.bro("deck", "set", "cursor.size", "200", "--all")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cursor.size: 200 > maximum 128", r.stderr)
        self.assertIn("cursor.size 200 doesn't work here: cursor.size: 200 > maximum 128; nothing was saved", r.stderr)
        self.assertNotIn("override not saved", r.stderr)
        self.assertFalse(self.overrides.exists())
        # an authored deck with an invalid value still refuses to ride
        mine = self.home / ".config/hyprbro/decks/mine"
        mine.mkdir(parents=True)
        (mine / "deck.json").write_text(json.dumps({"name": "mine", "title": "Mine", "blurb": "x", "extends": "golden-era",
                                                    "cursor": {"size": 999}}))
        r = self.bro("deck", "ride", "mine", "--no-hooks")
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("your deck file ~/.config/hyprbro/decks/mine/deck.json has a problem (above), so Mine can't ride; "
                      "fix that line, or ride another deck: bro ride golden era", r.stderr)
        self.assertNotIn("bro deck lint", r.stderr)
        self.assertNotIn("not riding", r.stderr)
        self.assertEqual(self.bro("deck", "lint", "mine").returncode, 1)
        # a stored bad value does not block a save of another key, and stays in the file
        self.save({"version": 1, "all": {"cursor": {"size": 200}}, "decks": {}})
        self.ride()
        r = self.bro("deck", "set", "cursor.lean", "20", "--all")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        saved = json.loads(self.overrides.read_text())
        self.assertEqual(saved["all"]["cursor"], {"size": 200, "lean": 20})
        # the new value on the same key is still checked strictly
        self.assertNotEqual(self.bro("deck", "set", "cursor.size", "300", "--all").returncode, 0)
        self.assertEqual(json.loads(self.overrides.read_text())["all"]["cursor"]["size"], 200)
        self.assertEqual(self.bro("deck", "unset", "cursor.lean", "--all").returncode, 0)
        self.assertEqual(json.loads(self.overrides.read_text())["all"]["cursor"], {"size": 200})

    def test_f_lint_reports_deck_files_not_saved_values(self):
        self.save({"version": 1, "all": {"cursor": {"size": 200, "look": "plaid"}}, "decks": {}})
        r = self.bro("deck", "lint", "golden-era")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("warning: your saved cursor.size 200", r.stdout)
        self.assertEqual(self.bro("deck", "lint", "--all").returncode, 0)

    # ---- parking (CONTRACT.md "LongBoard side"): a missing deck and unacceptable leaves wait in parked.json
    GONE = "mooncrash"  # a deck this tree does not have (gamergirl ships in this tree, so it cannot play the missing deck)

    def parked(self):
        p = self.state / "longboard/parked.json"
        return p, (json.loads(p.read_text()) if p.exists() else None)

    def hook(self):
        """The install hook the way the installer runs it (core/libexec/bro-install user_hook)."""
        env = dict(self.env, HYPRBRO_COMPONENT="longboard", HYPRBRO_COMPONENT_DIR=str(ROOT / "longboard"), HYPRBRO_ROOT=str(ROOT))
        return subprocess.run(["bash", ROOT / "longboard/hooks/install"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)

    def lose_deck(self):
        (self.state / "longboard").mkdir(parents=True, exist_ok=True)
        (self.state / "longboard/current").write_text(self.GONE + "\n")
        (self.state / "deck.json").write_text(json.dumps({"name": self.GONE}))

    def test_g_park_on_install_hook_then_restore(self):
        before = self.save({"version": 1, "all": {}, "decks": {self.GONE: {"window": {"border": 3}}}})
        self.lose_deck()
        r = self.hook()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertIn(f"the deck you were riding ({self.GONE}) is not in this release; riding Golden Era instead "
                      "(your settings for it are kept)", r.stderr)
        self.assertEqual(json.loads((self.state / "deck.json").read_text())["name"], "golden-era")
        p, rec = self.parked()
        self.assertEqual((rec["deck"], rec["by"]), (self.GONE, "longboard"))
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        self.assertEqual(rec["release"], (ROOT / "VERSION").read_text().split()[0])
        self.assertEqual(self.overrides.read_bytes(), before)
        # a second fallback keeps the first parked deck
        self.assertEqual(self.bro("deck", "reapply").returncode, 0)
        self.assertEqual(self.parked()[1]["deck"], self.GONE)
        # T-restore: a tree that has the deck again
        mine = self.home / ".config/hyprbro/decks" / self.GONE
        mine.mkdir(parents=True)
        (mine / "deck.json").write_text(json.dumps({"name": self.GONE, "title": "Moon Crash", "blurb": "x", "extends": "golden-era"}))
        r = self.bro("deck", "ride", "current", "--no-hooks")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertIn("Moon Crash is back in this release; riding it again", r.stdout)
        self.assertEqual(json.loads((self.state / "deck.json").read_text())["name"], self.GONE)
        self.assertFalse(self.parked()[0].exists())

    def test_h_explicit_ride_clears_only_the_deck_choice(self):
        self.lose_deck()
        self.assertEqual(self.bro("deck", "reapply").returncode, 0)
        self.assertEqual(self.parked()[1]["deck"], self.GONE)
        self.ride("hellfire")
        self.assertFalse(self.parked()[0].exists())
        # parked settings stay until restored
        self.lose_deck()
        self.assertEqual(self.bro("deck", "reapply").returncode, 0)
        p, rec = self.parked()
        rec["overrides"] = [{"layer": "all", "path": "cursor.look", "value": "plaid"}]
        p.write_text(json.dumps(rec))
        self.ride("hellfire")
        rec = self.parked()[1]
        self.assertNotIn("deck", rec)
        self.assertEqual(rec["overrides"], [{"layer": "all", "path": "cursor.look", "value": "plaid"}])

    def test_legacy_parking_respects_a_different_current_deck(self):
        directory = self.state / "longboard"
        directory.mkdir(parents=True)
        for current, expected in (("golden-era", "gamergirl"), ("hellfire", "hellfire"),
                                  ("root-access", "hackerman")):
            with self.subTest(current=current):
                (directory / "current").write_text(current + "\n")
                (directory / "parked.json").write_text(json.dumps({"deck": "gamergirl", "by": "update"}))
                _, deck = self.ride("current")
                self.assertEqual(deck["name"], expected)
                self.assertFalse(self.parked()[0].exists())

    def test_i_crosstalk_case_with_a_look_this_tree_lacks(self):
        # the guest case: this tree knows crosstalk, so a made-up look ("plaid") plays the value an older tree lacks
        before = self.save({"version": 1, "all": {"cursor": {"look": "plaid"}}, "decks": {}})
        r = self.hook()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertIn('your saved cursor.look "plaid"', r.stderr)
        self.assertNotIn("bro deck lint", r.stderr)
        r, deck = self.ride()
        self.assertIn('your saved cursor.look "plaid"', r.stderr)
        self.assertEqual(deck["cursor"]["look"], "rainbow")
        self.assertEqual(self.overrides.read_bytes(), before)

    def test_j_leaf_restore(self):
        self.save({"version": 1, "all": {"cursor": {"lean": 7}}, "decks": {}})
        self.ride()
        p, _ = self.parked()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"deck": None, "parked_at": "2026-12-13T00:00:00", "by": "update", "release": "x", "overrides": [
            {"layer": "all", "path": "cursor.look", "value": "neon"},       # accepted, place empty: goes back
            {"layer": "all", "path": "cursor.lean", "value": 30},           # accepted, but the person set it since: stays
            {"layer": "all", "path": "cursor.size", "value": 4000},         # not accepted here: stays
            {"layer": "decks.hellfire", "path": "cursor.look", "value": "ice"}]}))  # a deck layer that does not exist yet
        r = self.bro("deck", "ride", "current", "--no-hooks")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        saved = json.loads(self.overrides.read_text())
        self.assertEqual(saved["all"]["cursor"], {"lean": 7, "look": "neon"})
        self.assertEqual(saved["decks"]["hellfire"]["cursor"], {"look": "ice"})
        left = self.parked()[1]["overrides"]
        self.assertEqual([(x["path"], x["value"]) for x in left], [("cursor.lean", 30), ("cursor.size", 4000)])


if __name__ == "__main__":
    unittest.main()

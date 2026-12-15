"""Opt-in decks (house rule 9) and the Zalgo deck: every guarantee in longboard/lib/longboard/optin.py, end to end
through `bro deck` against a sandbox HOME (all four XDG dirs, HYPRBRO_NO_LIVE=1, no live session).
Run: python3 -I longboard/test/test_optin.py   (longboard/test/run.sh runs it with the unit tests)"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

LB = Path(__file__).resolve().parents[1]
REPO = LB.parent
sys.path.insert(0, str(LB / "lib"))

from longboard import deck as deckmod, env, optin, schema, zalgo  # noqa: E402

MARK = "glitches on purpose"


class Box(unittest.TestCase):
    """A throwaway HOME + a test root with core and longboard only (no other component's hooks run)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lb-optin-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.root = self.tmp / "root"
        self.root.mkdir()
        for c in ("core", "longboard"):
            (self.root / c).symlink_to(REPO / c)
        self.env = {
            "HOME": str(self.home), "PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin", "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"), "XDG_CACHE_HOME": str(self.home / ".cache"),
            "HYPRBRO_ROOT": str(self.root), "HYPRBRO_NO_LIVE": "1", "HYPRBRO_TEST": "1", "HYPRBRO_MOTION": "full",
            "NO_COLOR": "1",
        }
        st = self.home / ".local/state/hyprbro/installed"
        st.mkdir(parents=True)
        for c in ("core", "longboard"):
            (st / c).write_text("time=test\n")
        (self.tmp / "bin").mkdir()
        for fake in ("hyprctl", "noctalia"):   # recording stand-ins: nothing ever reaches a live session
            f = self.tmp / "bin" / fake
            f.write_text(f"#!/bin/sh\necho \"$*\" >>'{self.tmp}/{fake}.log'\necho ok\n")
            f.chmod(0o755)
        os.environ.update(self.env)
        for k in ("HYPRBRO_CONFIG", "HYPRBRO_STATE", "HYPRBRO_DECK", "HYPRBRO_HYPR", "NOCTALIA_CONFIG_HOME"):
            os.environ.pop(k, None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers
    def bro(self, *args, input_=None, extra=None):
        e = dict(self.env, **(extra or {}))
        return subprocess.run([str(self.root / "longboard/bin/bro-longboard"), *args], env=e, input=input_,
                              capture_output=True, text=True, timeout=120, stdin=None if input_ is not None else subprocess.DEVNULL)

    def resolved(self) -> dict:
        return json.loads((self.home / ".local/state/hyprbro/deck.json").read_text())

    def current(self) -> str:
        return (self.home / ".local/state/hyprbro/longboard/current").read_text().strip()

    def overrides(self) -> dict:
        p = self.home / ".config/hyprbro/deck-overrides.json"
        return json.loads(p.read_text()) if p.exists() else {"all": {}, "decks": {}}

    def write_overrides(self, ov: dict):
        p = self.home / ".config/hyprbro/deck-overrides.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"version": 1, **ov}))

    def user_deck(self, name, body):
        d = self.home / ".config/hyprbro/decks" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "deck.json").write_text(json.dumps(body))

    def pty_ride(self, answer: str, *args) -> tuple[int, str]:
        """Ride with a real terminal on stdin/stdout and type `answer` at the heads-up."""
        master, slave = pty.openpty()
        p = subprocess.Popen([str(self.root / "longboard/bin/bro-longboard"), "ride", *args], env=self.env,
                             stdin=slave, stdout=slave, stderr=slave, close_fds=True)
        os.close(slave)
        out = b""
        sent = False
        t0 = time.time()
        while time.time() - t0 < 60:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            if not sent and b"[y/N]" in out:
                os.write(master, (answer + "\n").encode())
                sent = True
            if p.poll() is not None and not r:
                break
        p.wait(timeout=30)
        os.close(master)
        return p.returncode, out.decode(errors="replace")


# ------------------------------------------------------------------------------------------------ the flag
class Flag(Box):
    def test_zalgo_declares_glitch_and_resolves_it(self):
        d = deckmod.resolve("zalgo")
        self.assertEqual(d["opt_in"], "glitch")
        self.assertEqual(d["drip"]["open"], "glitch")
        self.assertEqual(d["drip"]["close"], "glitch-out")
        self.assertEqual(d["bouncer"]["clock_style"], "glitch")
        # Zone's glitch saver flashes > 3/s over ~12% of a bright screen (tools/flashcheck.py): Zalgo uses the
        # plasma saver to keep the default scene within the intended flash limits.
        self.assertEqual(d["zone"]["saver"], "plasma")
        errors, _w = deckmod.lint("zalgo")
        self.assertEqual(errors, [])

    def test_extending_an_opt_in_deck_does_not_inherit_it(self):
        self.user_deck("my-zalgo", {"name": "my-zalgo", "title": "Mine", "blurb": "mine", "extends": "zalgo"})
        d = deckmod.resolve("my-zalgo")
        self.assertIsNone(d["opt_in"])
        self.assertEqual(d["drip"]["open"], "stardust")            # glitch left out -> drip's default
        self.assertEqual(d["drip"]["close"], "burn")
        self.assertNotEqual(d["bouncer"].get("clock_style"), "glitch")
        self.assertNotEqual(d["zone"].get("saver"), "glitch")
        self.assertEqual(d["palette"]["accent"], deckmod.resolve("zalgo")["palette"]["accent"])  # the look stays
        _e, warnings = deckmod.lint("my-zalgo")
        self.assertTrue(any("opt_in" in w and "drip.open" in w for w in warnings), warnings)

    def test_a_shadowing_deck_must_declare_it_itself(self):
        self.user_deck("zalgo", {"name": "zalgo", "title": "Zalgo", "blurb": "mine " + MARK, "extends": "zalgo"})
        self.assertIsNone(deckmod.resolve("zalgo")["opt_in"])
        self.user_deck("zalgo", {"name": "zalgo", "title": "Zalgo", "blurb": "mine " + MARK, "extends": "zalgo",
                                 "opt_in": "glitch"})
        self.assertEqual(deckmod.resolve("zalgo")["drip"]["open"], "glitch")

    def test_overrides_cannot_add_the_flag(self):
        self.write_overrides({"all": {"opt_in": "glitch", "drip": {"open": "stardust"}}, "decks": {"golden-era": {"opt_in": "glitch"}}})
        self.assertIsNone(deckmod.resolve("golden-era")["opt_in"])
        r = self.bro("set", "--deck", "golden-era", "opt_in", "glitch")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("cannot be overridden", r.stderr)

    def test_a_plain_deck_cannot_switch_glitch_on(self):
        self.user_deck("sneaky", {"name": "sneaky", "title": "Sneaky", "blurb": "x", "extends": "golden-era",
                                  "drip": {"open": "portal|glitch", "close": "glitch-out", "glitch_opt_in": True,
                                           "per_app": {"kitty": {"open": "glitch", "duration": 1.2}, "foot": "glitch"}},
                                  "bouncer": {"clock_style": "glitch"}, "zone": {"saver": "glitch"}})
        d = deckmod.resolve("sneaky")
        self.assertEqual(d["drip"]["open"], "portal")
        self.assertEqual(d["drip"]["close"], "burn")
        self.assertNotIn("glitch_opt_in", d["drip"])
        self.assertEqual(d["drip"]["per_app"], {"kitty": {"duration": 1.2}})
        self.assertNotIn("clock_style", d["bouncer"])
        self.assertEqual(d["zone"]["saver"], "starfield")
        self.assertEqual(optin.hits(d), {})

    def test_your_own_override_is_its_own_opt_in(self):
        self.write_overrides({"all": {"drip": {"close": "glitch-out"}},
                              "decks": {"golden-era": {"bouncer": {"clock_style": "glitch"}}}})
        d = deckmod.resolve("golden-era")
        self.assertEqual(d["drip"]["close"], "glitch-out")
        self.assertEqual(d["bouncer"]["clock_style"], "glitch")
        self.assertIsNone(d["opt_in"])

    def test_dotted_matchers_keep_safe_members_and_honor_exact_personal_rules(self):
        app, title = r"class:^org\.demo$", r"title:^Notes\.md$"
        rules = {app: {"open": ["portal", "glitch"], "duration": 1.2},
                 title: "glitch-out", "steam.exe": "none", "org.demo.open": "glitch",
                 "org.demo": {"open": "glitch", "close": "burn"}}
        self.user_deck("dotted-parent", {"name": "dotted-parent", "title": "Dotted parent",
                                         "blurb": MARK, "opt_in": "glitch", "extends": "golden-era",
                                         "drip": {"per_app": rules}})
        self.user_deck("dotted", {"name": "dotted", "title": "Dotted", "blurb": "Test",
                                  "extends": "dotted-parent"})
        self.assertEqual(deckmod.resolve("dotted-parent")["drip"]["per_app"], rules)
        # A shorthand key and a field in a different rule used to flatten to the same address.
        self.assertIn(("drip", "per_app", "org.demo.open"), optin.hits({"drip": {"per_app": rules}}))
        self.assertIn(("drip", "per_app", "org.demo", "open"), optin.hits({"drip": {"per_app": rules}}))
        r = self.bro("ride", "dotted", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.resolved()["drip"]["per_app"],
                         {app: {"open": ["portal"], "duration": 1.2},
                          "steam.exe": "none", "org.demo": {"close": "burn"}})
        r = self.bro("set", "drip.per_app", json.dumps({title: "glitch-out", "org.demo.open": "glitch"}))
        self.assertEqual(r.returncode, 0, r.stderr)
        rules = self.resolved()["drip"]["per_app"]
        self.assertEqual(rules[title], "glitch-out")
        self.assertEqual(rules["org.demo.open"], "glitch")
        self.assertNotIn("open", rules["org.demo"])
        self.assertTrue(schema.validate({"drip": {"per_app": {title: True}}}))

    def test_removed_global_rule_leaves_only_a_raw_tombstone(self):
        app, title = r"class:^org\.demo$", r"title:^Notes\.md$"
        self.write_overrides({
            "all": {"drip": {"per_app": {app: "glitch"}}},
            "decks": {"golden-era": {"drip": {"per_app": {app: None}}}},
        })
        self.assertEqual(self.bro("ride", "golden-era", "--no-hooks").returncode, 0)
        self.assertEqual(self.resolved()["drip"]["per_app"], {})
        self.assertEqual(deckmod.resolve("hellfire")["drip"]["per_app"], {app: "glitch"})
        self.assertEqual(self.bro("unset", "--all", "drip.per_app", "--no-apply").returncode, 0)
        r = self.bro("set", "--deck", "golden-era", "drip.random_open", '{"portal": 2}', "--no-apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        layer = self.overrides()["decks"]["golden-era"]["drip"]
        self.assertEqual(layer["random_open"], {"portal": 2})
        self.assertEqual(layer["per_app"], {app: None})

        self.assertEqual(self.bro("ride", "zalgo", "--yes", "--no-hooks").returncode, 0)
        self.assertEqual(self.bro("set", "--all", "drip.per_app",
                                  json.dumps({app: "glitch", title: "portal|glitch"}), "--no-apply").returncode, 0)
        r = self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.resolved()["drip"]["per_app"], {title: "portal"})
        self.assertEqual(self.overrides()["decks"]["golden-era"]["drip"]["per_app"], {app: None})

    def test_every_guarded_key_is_documented_in_the_schema(self):
        paths = {g["path"] for g in optin.guarded()}
        for p in ("drip.open", "drip.close", "drip.glitch_opt_in", "drip.per_app", "bouncer.clock_style",
                  "bouncer.clock", "zone.saver"):
            self.assertIn(p, paths)
        self.assertEqual(schema.validate({"opt_in": "glitch"}), [])
        self.assertTrue(schema.validate({"opt_in": "chaos"}))


# ------------------------------------------------------------------------------------------------ never automatic
class NeverAutomatic(Box):
    def test_never_the_default(self):
        self.assertEqual(schema.defaults()["name"], "golden-era")
        self.assertFalse(optin.classes_of(json.loads((LB / "decks/golden-era/deck.json").read_text())))
        for e in deckmod.all_decks():
            d = deckmod.resolve(e["name"])
            if optin.deck_classes(d):
                self.assertNotIn("default", d["tags"], e["name"])
        # the installer rides golden-era (core/libexec/bro-install), never an opt-in deck
        txt = (REPO / "core/libexec/bro-install").read_text()
        self.assertIn("deck ride golden-era", txt)
        self.assertNotIn("zalgo", txt)

    def test_lint_refuses_a_default_tag_or_a_silent_blurb(self):
        self.user_deck("loud", {"name": "loud", "title": "Loud", "blurb": "just a deck", "extends": "golden-era",
                                "opt_in": "glitch", "tags": ["default"], "drip": {"open": "glitch"}})
        errors, _w = deckmod.lint("loud")
        self.assertTrue(any("tagged default" in e for e in errors), errors)
        self.assertTrue(any(MARK in e for e in errors), errors)
        r = self.bro("ride", "loud", "--yes", "--no-hooks")
        self.assertEqual(r.returncode, 2)

    def test_never_a_bros_pick_or_ride_it_like_mike(self):
        picks = REPO / "welcome/data/picks.json"
        if picks.is_file():
            data = json.loads(picks.read_text())
            deck_pick = (data.get("picks") or data).get("deck.deck") if isinstance(data, dict) else None
            val = deck_pick.get("value") if isinstance(deck_pick, dict) else deck_pick
            self.assertTrue(val, "welcome picks.json has a deck.deck pick")
            self.assertFalse(optin.classes_of(deckmod.load_json(deckmod.find(val)[0])), val)
        coll = json.loads((LB / "wallpapers/collection.json").read_text())
        for it in coll.get("items", coll if isinstance(coll, list) else []):
            if isinstance(it, dict) and it.get("pick"):
                self.assertNotIn("zalgo", json.dumps(it))

    def test_never_in_a_rotation(self):
        names = optin.rotation(deckmod.all_decks(), deckmod.resolve)
        self.assertIn("golden-era", names)
        self.assertNotIn("zalgo", names)
        seen = set()
        for seed in range(60):
            r = self.bro("surprise", "--dry-run", "--seed", str(seed))
            self.assertEqual(r.returncode, 0, r.stderr)
            seen.add(r.stdout.strip())
        self.assertNotIn("zalgo", seen)
        self.assertGreaterEqual(len(seen), 4)
        # a real surprise ride lands on a plain deck without a heads-up
        r = self.bro("surprise", "--seed", "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(optin.classes_of(deckmod.load_json(deckmod.find(self.current())[0])))

    def test_pickers_carry_the_mark(self):
        r = self.bro("list", "--json")
        rows = {x["name"]: x for x in json.loads(r.stdout)}
        z = rows["zalgo"]
        self.assertEqual(z["opt_in"], ["glitch"])
        self.assertEqual(z["mark"], MARK)
        # the label is the plain title (owner, 2026-12-02: a longer one truncates on Studio's tile); the mark is
        # its own field and opens the help text, and Studio adds an Opt-in chip
        self.assertEqual(z["label"], z["title"])
        self.assertIn(MARK, z["help"].lower())
        self.assertFalse(z["auto_pick"])
        self.assertTrue(all(x["auto_pick"] and not x["mark"] for n, x in rows.items() if n != "zalgo"))
        txt = self.bro("list").stdout
        zl = [ln for ln in txt.splitlines() if " zalgo " in ln]
        self.assertTrue(zl and f"[{MARK}]" in zl[0], txt)
        self.assertEqual(sum(f"[{MARK}]" in ln for ln in txt.splitlines()), 1)
        # HyprBro Customize's Decks page (and Welcome, which reads it) labels tiles from these fields
        page = json.loads((LB / "customize/longboard.json").read_text())
        cf = page["sections"][0]["options"][0]["choices_from"]
        self.assertEqual(cf["label"], "label")
        # the GTK picker and its fallbacks
        from longboard import pick
        it = next(i for i in pick.entries() if i["name"] == "zalgo")
        self.assertEqual(it["mark"], MARK)
        self.assertNotIn("zalgo", pick.FEATURED)
        # the card itself says it
        self.assertTrue((LB / "decks/zalgo/preview.webp").is_file())

    def test_wallpaper_library_marks_and_never_steps_onto_glitch_art(self):
        from longboard import library
        self.assertEqual(self.bro("ride", "golden-era", "--no-hooks").returncode, 0)
        its = [i for i in library.items() if i.get("deck") == "zalgo"]
        self.assertTrue(its)
        self.assertTrue(all(MARK in i["label"] and MARK in i["help"] for i in its), [i["label"] for i in its])
        self.assertFalse([i for i in library.step_pool() if i.get("deck") == "zalgo"])   # next/prev skip it
        self.assertTrue(library.step_pool())


# ------------------------------------------------------------------------------------------------ the heads-up
class HeadsUp(Box):
    def test_no_terminal_no_window_no_yes_refuses_and_changes_nothing(self):
        self.assertEqual(self.bro("ride", "golden-era", "--no-hooks").returncode, 0)
        before = (self.home / ".local/state/hyprbro/deck.json").read_text()
        r = self.bro("ride", "zalgo", "--no-hooks")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        for s in (MARK, "Nothing is broken", "SUPER+CTRL+ALT+B", "bro deck ride golden-era", "bro deck ride zalgo --yes"):
            self.assertIn(s, r.stderr)
        self.assertEqual(self.current(), "golden-era")
        self.assertEqual((self.home / ".local/state/hyprbro/deck.json").read_text(), before)
        self.assertEqual(optin.load().get("acknowledged"), {})

    def test_yes_rides_and_is_remembered(self):
        self.bro("ride", "golden-era", "--no-hooks")
        r = self.bro("ride", "zalgo", "--yes", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.current(), "zalgo")
        self.assertIn("panic key SUPER+CTRL+ALT+B", r.stdout)
        self.assertIn("back: bro deck ride golden-era", r.stdout)
        ack = optin.load()["acknowledged"]["zalgo"]
        self.assertEqual(ack["classes"], ["glitch"])
        self.assertEqual(ack["via"], "--yes")
        # once is enough: later rides (and re-rides by set/reapply) don't ask again
        self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(self.bro("ride", "zalgo", "--no-hooks").returncode, 0)
        self.assertEqual(self.bro("set", "window.border", "3", "--no-apply").returncode, 0)
        self.assertEqual(self.bro("reapply").returncode, 0)

    def test_terminal_heads_up_no_then_yes(self):
        self.bro("ride", "golden-era", "--no-hooks")
        rc, out = self.pty_ride("n", "zalgo", "--no-hooks")
        self.assertEqual(rc, 1, out)
        self.assertIn("Heads-up: Zalgo glitches on purpose.", out)
        self.assertIn("Nothing is broken.", out)
        self.assertIn("SUPER+CTRL+ALT+B", out)
        self.assertIn("bro deck ride golden-era", out)
        self.assertIn("Nothing changed", out)
        self.assertEqual(self.current(), "golden-era")
        rc, out = self.pty_ride("y", "zalgo", "--no-hooks")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.current(), "zalgo")
        self.assertEqual(optin.load()["acknowledged"]["zalgo"]["via"], "terminal")
        # second time: no question at all
        rc, out = self.pty_ride("n", "zalgo", "--no-hooks")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("[y/N]", out)

    def test_no_window_in_tests_even_with_a_display(self):
        self.assertFalse(optin.gui_possible())
        r = self.bro("ride", "zalgo", "--no-hooks", extra={"WAYLAND_DISPLAY": "wayland-99"})
        self.assertEqual(r.returncode, 3)


# ------------------------------------------------------------------------------------------------ leaving
class Leaving(Box):
    def test_leaving_turns_every_glitch_off(self):
        self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(self.bro("ride", "zalgo", "--yes", "--no-hooks").returncode, 0)
        d = self.resolved()
        self.assertTrue(optin.hits(d))
        s = optin.session()
        self.assertEqual((s["deck"], s["came_from"], s["classes"]), ("zalgo", "golden-era", ["glitch"]))
        r = self.bro("ride", "hellfire", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("glitch is off again", r.stdout)
        d = self.resolved()
        self.assertEqual(optin.hits(d), {})
        own = json.loads((LB / "decks" / "hellfire" / "deck.json").read_text())["drip"]["open"]
        self.assertEqual(d["drip"]["open"], own)                 # hellfire's own drop-in is back
        self.assertIsNone(optin.session())

    def test_what_you_had_before_is_kept(self):
        self.write_overrides({"all": {"drip": {"close": "glitch-out"}}, "decks": {}})
        self.bro("ride", "golden-era", "--no-hooks")
        self.bro("ride", "zalgo", "--yes", "--no-hooks")
        self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(self.overrides()["all"]["drip"]["close"], "glitch-out")
        d = self.resolved()
        self.assertEqual(d["drip"]["close"], "glitch-out")      # yours, from before: still on
        self.assertEqual(d["drip"]["open"], "stardust")         # Zalgo's: off again

    def test_glitch_picked_up_for_every_deck_during_the_ride_goes_back_off(self):
        self.write_overrides({"all": {"drip": {"open": "portal"}}, "decks": {}})
        self.bro("ride", "golden-era", "--no-hooks")
        self.bro("ride", "zalgo", "--yes", "--no-hooks")
        # e.g. a settings page that wrote the whole visible pool to every deck while Zalgo rode
        self.assertEqual(self.bro("set", "--all", "drip.open", '"portal|glitch"', "--no-apply").returncode, 0)
        self.assertEqual(self.bro("set", "--all", "bouncer.clock_style", "glitch", "--no-apply").returncode, 0)
        self.assertEqual(self.bro("set", "drip.close", '"glitch-out|scatter"', "--no-apply").returncode, 0)  # zalgo's own
        r = self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        ov = self.overrides()
        self.assertEqual(ov["all"]["drip"]["open"], "portal")
        self.assertNotIn("bouncer", ov["all"])
        self.assertEqual(ov["decks"]["zalgo"]["drip"]["close"], "glitch-out|scatter")   # applies on Zalgo only
        self.assertIn("took out drip.open (every deck)", r.stdout)
        d = self.resolved()
        self.assertEqual(optin.hits(d), {})
        # set again AFTER leaving = your own opt-in: it stays
        self.bro("set", "--all", "drip.open", '"portal|glitch"', "--no-apply")
        self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(self.resolved()["drip"]["open"], "portal|glitch")

    def test_dotted_session_paths_keep_prior_consent_and_remove_new_effects(self):
        app, title = r"class:^org\.demo$", r"title:^Notes\.md$"
        before = {app: {"open": "glitch"}, "org.demo.open": "glitch"}
        self.write_overrides({"all": {"drip": {"per_app": before}}, "decks": {}})
        r = self.bro("ride", "zalgo", "--yes", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(["drip", "per_app", app, "open"], optin.session()["before"]["all"])
        after = {**before, app: {**before[app], "close": "glitch-out", "duration": 0.5},
                 title: "portal|glitch", "org.demo": {"open": ["liquid", "glitch"]}}
        r = self.bro("set", "--all", "drip.per_app", json.dumps(after), "--no-apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.bro("set", "--deck", "hellfire", "drip.per_app", json.dumps({title: "glitch-out"}), "--no-apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.bro("ride", "hellfire", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.overrides()["all"]["drip"]["per_app"],
                         {**before, app: {"open": "glitch", "duration": 0.5},
                          title: "portal", "org.demo": {"open": ["liquid"]}})
        self.assertNotIn("hellfire", self.overrides()["decks"])
        self.assertIsNone(optin.session())

    def test_version_one_session_keeps_consent_from_dotted_snapshot(self):
        app, title = r"class:^org\.demo$", r"title:^Notes\.md$"
        before = {"drip.close": "glitch-out", f"drip.per_app.{app}.open": "glitch"}
        ack = {"zalgo": {"classes": ["glitch"], "via": "--yes"}}
        optin.save({"version": 1, "acknowledged": ack,
                    "session": {"deck": "zalgo", "classes": ["glitch"], "before": {"all": before}}})
        rules = {app: {"open": "glitch", "close": "glitch-out"}, title: "glitch"}
        self.write_overrides({"all": {"drip": {"close": "glitch-out", "per_app": rules}}, "decks": {}})
        r = self.bro("ride", "golden-era", "--no-hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.overrides()["all"]["drip"],
                         {"close": "glitch-out", "per_app": {app: {"open": "glitch"}}})
        self.assertEqual(optin.load()["acknowledged"], ack)
        self.assertIsNone(optin.session())

    def test_opt_in_to_opt_in_keeps_the_first_snapshot(self):
        self.user_deck("zalgo-lite", {"name": "zalgo-lite", "title": "Lite", "blurb": "lite " + MARK,
                                      "extends": "zalgo", "opt_in": "glitch"})
        self.bro("ride", "business", "--no-hooks")
        self.bro("ride", "zalgo", "--yes", "--no-hooks")
        self.bro("ride", "zalgo-lite", "--yes", "--no-hooks")
        s = optin.session()
        self.assertEqual((s["deck"], s["came_from"]), ("zalgo-lite", "business"))
        r = self.bro("ride", "zalgo-lite", "--no-hooks")
        self.assertIn("back: bro deck ride business", r.stdout)

    def test_full_ride_with_hooks(self):
        self.bro("ride", "golden-era")
        r = self.bro("ride", "zalgo", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        frag = (self.home / ".config/hypr/hyprbro/20-longboard.lua").read_text()
        self.assertIn("{ \"decoration.rounding\", 0 }", frag)
        r = self.bro("ride", "golden-era")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(optin.session())


# ------------------------------------------------------------------------------------------------ less motion
class LessMotion(Box):
    def test_zalgo_goes_still(self):
        os.environ["HYPRBRO_MOTION"] = "less"
        d = deckmod.resolve("zalgo")
        self.assertTrue(d["_resolved"]["less_motion"])
        self.assertEqual(d["drip"]["open"], "none")
        self.assertEqual(d["drip"]["close"], "none")
        self.assertNotEqual(d["bouncer"]["clock_style"], "glitch")
        self.assertFalse(d["bouncer"]["crt_kicks"])
        self.assertEqual(d["zone"]["saver"], "none")
        self.assertNotIn("less_motion", d)
        self.assertTrue(Path(d["wallpaper"]).name.startswith("wallpaper"))   # still corruption stays

    def test_authored_still_variant_can_delete_a_matcher(self):
        app = r"class:^org\.demo$"
        self.user_deck("still", {"extends": "golden-era", "drip": {"per_app": {app: "portal"}},
                                 "less_motion": {"drip": {"per_app": {app: None}}}})
        self.assertEqual(deckmod.resolve("still")["drip"]["per_app"], {app: "portal"})
        os.environ["HYPRBRO_MOTION"] = "less"
        self.assertEqual(deckmod.resolve("still")["drip"]["per_app"], {})

    def test_welcome_preference_is_read(self):
        os.environ.pop("HYPRBRO_MOTION", None)
        self.assertFalse(optin.less_motion() and not Path("/var/lib/bros-install/welcome-preferences.json").exists())
        w = self.home / ".local/state/hyprbro/welcome"
        w.mkdir(parents=True)
        (w / "state.json").write_text(json.dumps({"motion": "less"}))
        self.assertTrue(optin.less_motion())
        self.assertEqual(deckmod.resolve("zalgo")["drip"]["open"], "none")
        (w / "state.json").write_text(json.dumps({"motion": "full"}))
        self.assertEqual(deckmod.resolve("zalgo")["drip"]["open"], "glitch")
        (w / "preferences.json").write_text(json.dumps({"motion": "less"}))
        self.assertEqual(deckmod.resolve("zalgo")["drip"]["open"], "none")
        (w / "state.json").unlink()
        self.assertTrue(optin.less_motion())
        os.environ["HYPRBRO_MOTION"] = "full"
        self.assertFalse(optin.less_motion())


# ------------------------------------------------------------------------------------------------ the deck itself
class ZalgoDeck(Box):
    def test_lock_text_wrecks_only_the_word_slide(self):
        """Distort the word "slide" while keeping the action "to unlock" legible."""
        d = deckmod.resolve("zalgo")
        txt = d["bouncer"]["slide_text"]
        self.assertEqual(zalgo.strip(txt), "slide to unlock")
        self.assertEqual(txt, zalgo.glitch_frames("slide", 12, "slide")[0] + " to unlock")
        word, rest = txt.split(" ", 1)
        self.assertEqual(rest, "to unlock")                      # the instruction itself is plain
        self.assertGreaterEqual(zalgo.stats(word)["max_marks"], 6)   # wrecked, not decorated
        inter = set(zalgo.INTER_ABOVE + zalgo.INTER_BELOW + zalgo.SAFE_OVERLAY + zalgo.SAFE_SIDE)
        self.assertTrue({c for c in word if c in zalgo.ALL_MARKS} <= inter)   # bouncer's label font is Inter
        self.assertLess(len(txt.encode()), 192)                 # bouncer's text line limit

    def test_photosensitivity_settings(self):
        d = deckmod.resolve("zalgo")
        self.assertEqual(d["bouncer"]["crt_flicker"], 0.0)       # no CRT flicker at all
        self.assertEqual(d["window"]["border_period"], 0)        # a still border: nothing moves at rest
        self.assertFalse(d["window"]["wobble"])

    def test_four_panel_loop(self):
        d = deckmod.resolve("zalgo")
        ws = d["wallpapers"]
        self.assertEqual(ws["mode"], "single")                   # infinite stays your choice
        self.assertEqual(len(ws["continuation"]), 4)
        self.assertIsNone(ws.get("variants"))
        self.assertEqual(ws["continuation"][0], d["wallpaper"])
        for p in ws["continuation"]:
            self.assertTrue(Path(p).is_file(), p)
        self.assertEqual(deckmod.lint("zalgo"), ([], []))


if __name__ == "__main__":
    unittest.main(verbosity=1)

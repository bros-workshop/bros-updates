"""Send unit tests: decisions, keep lists, config, game detection, sysfs power, Hyprland scaling, D-Bus
marshaling. Run: send/test/run.sh (sets a sandbox HOME)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

from send import choice, config as configmod, dbus, detect, env, hyprfx, levels, state  # noqa: E402


def cfg(**over):
    c = configmod._merge(configmod.DEFAULTS, over)
    return c


class PowerTimer(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        paths = patch.dict(os.environ, XDG_RUNTIME_DIR=place.name, HYPRBRO_STATE=place.name)
        paths.start()
        self.addCleanup(paths.stop)

    def test_a_failed_save_leaves_the_selection_alone(self):
        state.write_pin("full-send")
        before = choice.current()
        with patch.object(env, "atomic_write", side_effect=OSError):
            self.assertRaises(OSError, choice.save, "chill", expected=before)
        self.assertEqual(choice.current(), before)
        with patch.object(state, "store_pin", side_effect=OSError):
            self.assertRaises(OSError, choice.save, "chill", expected=before)
        self.assertEqual(choice.current(), before)

    def test_sleeping_past_the_deadline_picks_up_the_new_power_source(self):
        with patch.object(choice.time, "time", return_value=500):
            held = choice.save(None, held="locked-in", until=600)
            self.assertEqual(choice.current(), held)
            self.assertEqual(held.decide(cfg(), {"on_ac": True})["level"], "locked-in")
        with patch.object(choice.time, "time", return_value=601):
            after = choice.current()
            self.assertIsNone(after.held)
            self.assertEqual(after.decide(cfg(), {"on_ac": False})["level"], "chill")
            self.assertRaises(choice.Changed, choice.save, "full-send", expected=held)

    def test_repeating_auto_invalidates_a_proposal_even_without_a_pin_file(self):
        state.write_pin(None)
        before = choice.current()
        state.write_pin(None)
        self.assertRaises(choice.Changed, choice.save, "chill", expected=before)
        self.assertFalse(state.pin_file().exists())
        with patch.object(choice.time, "time", return_value=10):
            for level, until in [("unknown", 20), ("chill", 0), ("chill", True), ("chill", 90000)]:
                self.assertRaises(ValueError, choice.save, None, held=level, until=until)


class Decide(unittest.TestCase):
    def test_ac_full_send(self):
        d = levels.decide(cfg(), {"on_ac": True})
        self.assertEqual(d["level"], "full-send")
        self.assertEqual(d["mode"], "auto")

    def test_battery_chill(self):
        self.assertEqual(levels.decide(cfg(), {"on_ac": False})["level"], "chill")

    def test_unknown_power_is_ac(self):
        d = levels.decide(cfg(), {"on_ac": None})
        self.assertEqual(d["level"], "full-send")
        self.assertIn("unknown", d["reasons"][0])

    def test_game_beats_power(self):
        g = [{"class": "steam_app_42", "reason": "window class matches"}]
        self.assertEqual(levels.decide(cfg(), {"on_ac": True, "games": g})["level"], "locked-in")
        self.assertEqual(levels.decide(cfg(), {"on_ac": False, "games": g})["level"], "locked-in")

    def test_pin_beats_everything(self):
        g = [{"class": "steam_app_42", "reason": "x"}]
        d = levels.decide(cfg(), {"on_ac": False, "games": g}, pin="full-send")
        self.assertEqual((d["level"], d["mode"]), ("full-send", "pinned"))

    def test_power_saver(self):
        self.assertEqual(levels.decide(cfg(), {"on_ac": True, "ppd": "power-saver"})["level"], "chill")
        c = cfg(power={"follow_ppd": False})
        self.assertEqual(levels.decide(c, {"on_ac": True, "ppd": "power-saver"})["level"], "full-send")
        c = cfg(auto={"power_saver": ""})
        self.assertEqual(levels.decide(c, {"on_ac": True, "ppd": "power-saver"})["level"], "full-send")

    def test_remap(self):
        c = cfg(auto={"on_battery": "full-send"})
        self.assertEqual(levels.decide(c, {"on_ac": False})["level"], "full-send")


class Thermal(unittest.TestCase):
    def test_hot_steps_full_send_down_only_when_enabled(self):
        c = cfg(thermal={"enabled": True})
        d = levels.decide(c, {"on_ac": True, "hot": True, "temp_c": 93})
        self.assertEqual(d["level"], "chill")
        self.assertIn("93", d["reasons"][0])
        self.assertEqual(levels.decide(cfg(), {"on_ac": True, "hot": True})["level"], "full-send")   # opt-in

    def test_hot_state_with_temporarily_unavailable_sensor(self):
        c = cfg(thermal={"enabled": True})
        d = levels.decide(c, {"on_ac": True, "hot": True, "temp_c": None})
        self.assertEqual(d["level"], "chill")
        self.assertIn("temperature unavailable", d["reasons"][0])

    def test_never_raises_and_games_win(self):
        c = cfg(thermal={"enabled": True})
        self.assertEqual(levels.decide(c, {"on_ac": False, "hot": True})["level"], "chill")
        g = [{"class": "steam_app_1", "reason": "x"}]
        self.assertEqual(levels.decide(c, {"on_ac": True, "hot": True, "games": g})["level"], "locked-in")
        self.assertEqual(levels.decide(c, {"on_ac": True, "hot": True}, pin="full-send")["level"], "full-send")

    def test_sensor_parse(self):
        import tempfile
        f = tempfile.NamedTemporaryFile("w", delete=False)
        f.write("93500\n"); f.close()
        self.assertEqual(detect.cpu_temp(Path(f.name)), 93.5)
        os.unlink(f.name)


class Keep(unittest.TestCase):
    def test_keep_fire_on_battery(self):
        c = cfg(chill={"keep": ["drip"]})
        self.assertEqual(levels.level_for(c, "drip", "chill", "chill"), "full-send")
        self.assertEqual(levels.level_for(c, "kickflip", "chill", "chill"), "chill")

    def test_keep_in_locked_in_falls_to_power_level(self):
        c = cfg(**{"locked-in": {"keep": ["fluid"]}})
        self.assertEqual(levels.level_for(c, "fluid", "locked-in", "chill"), "chill")
        self.assertEqual(levels.level_for(c, "fluid", "locked-in", "full-send"), "full-send")
        c = cfg(**{"locked-in": {"keep": ["fluid"]}, "chill": {"keep": ["fluid"]}})
        self.assertEqual(levels.level_for(c, "fluid", "locked-in", "chill"), "full-send")

    def test_hypr_alias(self):
        c = cfg(chill={"keep": ["hypr"]})
        self.assertEqual(levels.level_for(c, "send", "chill", "chill"), "full-send")


class Effects(unittest.TestCase):
    """The Energy page says what each level does to each effect."""
    def at(self, conf, level, plevel="full-send", **more):
        return {e["key"]: e["at"][level]["now"] for e in levels.effects(conf, plevel, **more)}

    def test_levels_and_keep_rules(self):
        self.assertEqual(set(self.at(cfg(), "full-send").values()), {"full"})
        chill = self.at(cfg(chill={"keep": ["fluid"]}), "chill")
        self.assertEqual((chill["fluid"], chill["drip"], chill["rain"], chill["boombox"]), ("full", "lighter", "paused", "full"))
        self.assertEqual(self.at(cfg(), "chill", skip_saver=True)["zone"], "paused")
        game = cfg(**{"locked-in": {"keep": ["drip"]}})
        self.assertEqual(self.at(game, "locked-in")["drip"], "full")
        self.assertEqual(self.at(game, "locked-in", plevel="chill")["drip"], "lighter", "a game keeps the level around it")
        self.assertEqual(set(self.at(cfg(chill={"keep": ["*"]}), "chill").values()), {"full"})

    def test_each_named_effect_answers_to_a_level(self):
        root = LIB.parents[1]
        for comp in set(levels.STEPS) - {"hypr", "peaceout"}:
            self.assertTrue((root / comp / "hooks/send").is_file(), comp)
        self.assertIn("BRO_LOCKEDIN", (root / "peaceout/src/ui.c").read_text())


class Config(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HYPRBRO_CONFIG"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("HYPRBRO_CONFIG", None)
        self.tmp.cleanup()

    def write(self, text, name="send.toml"):
        Path(self.tmp.name, name).write_text(text)

    def test_defaults_without_file(self):
        c, problems = configmod.load()
        self.assertEqual(problems, [])
        self.assertEqual(c["auto"]["on_battery"], "chill")

    def test_saved_policy_distinguishes_an_explicit_default(self):
        saved = {"auto": {"on_battery": "chill"}, "chill": {"keep": []}, "thermal": {"enabled": False}}
        self.write(json.dumps(saved), "send.json")
        self.assertEqual(configmod.load_with_overrides()[2], saved)
        self.write('[auto]\non_battery = "chill"\n[chill]\nkeep = []\n[thermal]\nenabled = false\n')
        cfg, problems, raw = configmod.load_with_overrides()
        self.assertEqual(problems, [])
        self.assertEqual(raw, saved)
        self.assertEqual(cfg["auto"]["on_ac"], "full-send")
        self.assertNotIn("on_ac", raw["auto"])
        cfg["chill"]["keep"].append("drip")
        self.assertEqual(raw["chill"]["keep"], [])

    def test_toml_keep_and_knobs(self):
        self.write('[chill]\nkeep = ["drip"]\n[chill.hypr]\nblur_passes = 3\nmotion_blur = "keep"\n')
        c, problems = configmod.load()
        self.assertEqual(problems, [])
        self.assertEqual(c["chill"]["keep"], ["drip"])
        self.assertEqual(c["chill"]["hypr"]["blur_passes"], 3)

    def test_bad_values_fall_back(self):
        self.write('[auto]\non_battery = "turbo"\n[games]\nclasses = ["(unclosed"]\n[chill.hypr]\nsparkles = 1\n')
        c, problems = configmod.load()
        self.assertEqual(c["auto"]["on_battery"], "chill")
        self.assertEqual(c["games"]["classes"], [])
        self.assertTrue(any("turbo" in p for p in problems))
        self.assertTrue(any("sparkles" in p for p in problems))

    def test_broken_toml(self):
        self.write("[chill\nkeep=")
        c, problems = configmod.load()
        self.assertEqual(c["auto"]["on_ac"], "full-send")
        self.assertEqual(len(problems), 1)

    def test_json_variant(self):
        self.write(json.dumps({"chill": {"keep": ["drip"]}}), "send.json")
        c, _ = configmod.load()
        self.assertEqual(c["chill"]["keep"], ["drip"])


def client(cls, **kw):
    c = {"class": cls, "title": "t", "mapped": True, "pid": -1, "fullscreen": 0, "contentType": "none",
         "tearingHint": False, "workspace": {"id": 1, "name": "1"}}
    c.update(kw)
    return c


class Games(unittest.TestCase):
    g = configmod.DEFAULTS["games"]

    def find(self, clients, **kw):
        g = dict(self.g, **kw)
        return detect.find_games(clients, g, env_check=lambda pid: pid == 4242)

    def test_classes(self):
        self.assertEqual(len(self.find([client("steam_app_1091500")])), 1)
        self.assertEqual(len(self.find([client("gamescope")])), 1)
        self.assertEqual(len(self.find([client("Game.exe")])), 1)
        self.assertEqual(self.find([client("kitty"), client("firefox")]), [])

    def test_steam_client_is_not_a_game(self):
        self.assertEqual(self.find([client("steam", pid=4242)]), [])

    def test_content_type(self):
        r = self.find([client("whatever", contentType="game")])
        self.assertEqual(r[0]["reason"], "content type 'game'")
        self.assertEqual(self.find([client("whatever", contentType="game")], content_type=False), [])

    def test_steam_env(self):
        r = self.find([client("SomeNativeGame", pid=4242)])
        self.assertEqual(r[0]["reason"], "started by Steam")
        self.assertEqual(self.find([client("SomeNativeGame", pid=4242)], steam_env=False), [])

    def test_fullscreen_modes(self):
        fs = client("mpv", fullscreen=2)
        fst = client("Unknown", fullscreen=2, tearingHint=True)
        self.assertEqual(self.find([fs]), [])
        self.assertEqual(len(self.find([fst])), 1)
        self.assertEqual(len(self.find([fs], fullscreen="any")), 1)
        self.assertEqual(self.find([fst], fullscreen="off"), [])
        self.assertEqual(self.find([client("x", fullscreen=1)], fullscreen="any"), [])  # maximized

    def test_workspace(self):
        c = client("launcher", workspace={"id": 9, "name": "gaming"})
        self.assertEqual(self.find([c]), [])
        self.assertEqual(len(self.find([c], workspaces=["gaming"])), 1)

    def test_gamemode(self):
        r = detect.find_games([], self.g, env_check=lambda p: False, gamemode_clients=2)
        self.assertEqual(r[0]["class"], "(gamemode)")

    def test_zone_can_find_the_window(self):
        self.assertEqual(self.find([client("steam_app_1", address="0x5a")])[0]["address"], "0x5a")

    def test_unmapped_ignored(self):
        self.assertEqual(self.find([client("steam_app_1", mapped=False)]), [])


class Power(unittest.TestCase):
    def tree(self, spec):
        t = tempfile.mkdtemp()
        for name, files in spec.items():
            p = Path(t, name)
            p.mkdir()
            for k, v in files.items():
                (p / k).write_text(v + "\n")
        return Path(t)

    def test_laptop_battery(self):
        r = self.tree({"ADP0": {"type": "Mains", "online": "0"}, "BAT0": {"type": "Battery", "status": "Discharging"}})
        self.assertIs(detect.sysfs_on_ac(r)[0], False)

    def test_how_full(self):
        bat = {"type": "Battery", "status": "Discharging"}
        self.assertEqual(detect.battery(self.tree({"BAT0": {**bat, "capacity": "71"}, "BAT1": {**bat, "capacity": "74"},
                                                   "mouse": {**bat, "scope": "Device", "capacity": "3"}})), 72)
        self.assertIsNone(detect.battery(self.tree({"ADP0": {"type": "Mains", "online": "1"}})))

    def test_laptop_ac(self):
        r = self.tree({"ADP0": {"type": "Mains", "online": "1"}, "BAT0": {"type": "Battery", "status": "Charging"}})
        self.assertIs(detect.sysfs_on_ac(r)[0], True)

    def test_usb_c_pd(self):
        r = self.tree({"ucsi-source-psy-USBC000:001": {"type": "USB", "online": "1"},
                       "BAT0": {"type": "Battery", "status": "Charging"}})
        self.assertIs(detect.sysfs_on_ac(r)[0], True)

    def test_device_batteries_ignored(self):
        r = self.tree({"hidpp_battery_0": {"type": "Battery", "status": "Discharging", "scope": "Device"}})
        self.assertIsNone(detect.sysfs_on_ac(r)[0])

    def test_desktop(self):
        self.assertIsNone(detect.sysfs_on_ac(self.tree({}))[0])


DECK = {"name": "t", "window": {"blur": True, "blur_passes": 4, "blur_size": 5, "blur_variant": "haze",
                                "blur_special": True, "blur_popups": False, "glow": True, "glow_range": 14,
                                "shadow": True, "shadow_range": 6, "motion_blur": True, "wobble": True,
                                "opacity_active": 0.8, "opacity_inactive": 0.6, "border_period": 8.0},
        "animations": {"preset": "golden", "speed": 1.0}}


class Scaling(unittest.TestCase):
    def test_full_send_is_the_deck(self):
        v, _ = hyprfx.values(DECK, "full-send", cfg())
        for k, val in DECK["window"].items():
            self.assertEqual(v[k], val, k)
        self.assertEqual(v["animations"], "deck")

    def test_chill_only_reduces(self):
        v, _ = hyprfx.values(DECK, "chill", cfg())
        # passes capped at 3 (send-knobs "chill-5x3"), size and the static haze variant stay the deck's
        self.assertEqual((v["blur_passes"], v["blur_size"], v["blur_variant"]), (3, 5, "haze"))
        # no measured saving -> kept at the deck's values
        self.assertEqual((v["glow"], v["glow_range"], v["motion_blur"], v["wobble"]), (True, 14, True, True))
        self.assertEqual((v["shadow"], v["shadow_range"], v["opacity_active"]), (True, 6, 0.8))
        self.assertEqual((v["blur_special"], v["animations"]), (False, "trimmed"))
        small = {"name": "s", "window": dict(DECK["window"], blur_passes=1, glow_range=4)}
        v, _ = hyprfx.values(small, "chill", cfg())
        self.assertEqual((v["blur_passes"], v["glow_range"]), (1, 4))  # never raises a cheap deck
        for var in sorted(hyprfx.COSTLY_VARIANTS):
            v, _ = hyprfx.values({"name": "c", "window": dict(DECK["window"], blur_variant=var)}, "chill", cfg())
            self.assertEqual(v["blur_variant"], "kawase", var)

    def test_locked_in_off(self):
        v, _ = hyprfx.values(DECK, "locked-in", cfg())
        self.assertEqual([v[k] for k in ("blur", "glow", "shadow", "motion_blur", "wobble")], [False] * 5)
        self.assertEqual((v["opacity_active"], v["animations"], v["border_period"]), (1.0, "off", 0.0))

    def test_user_overrides(self):
        c = cfg(chill={"hypr": {"blur_passes": 2, "motion_blur": False, "glow_range": "lots", "blur_special": "keep"}})
        v, notes = hyprfx.values(DECK, "chill", c)
        self.assertEqual((v["blur_passes"], v["motion_blur"], v["glow_range"], v["blur_special"]), (2, False, 14, True))
        self.assertTrue(any("bad value" in n for n in notes))

    def test_fragment_parses(self):
        import shutil
        import subprocess
        luac = shutil.which("luac5.5") or shutil.which("luac")
        for lv in ("full-send", "chill", "locked-in"):
            text = hyprfx.fragment(DECK, lv, cfg())
            self.assertIn('"decoration.blur.passes"', text)
            if lv == "locked-in":
                self.assertIn('{ "animations.enabled", false }', text)
                self.assertNotIn("hl.animation(", text)
            if luac:
                with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as f:
                    f.write(text)
                r = subprocess.run([luac, "-p", f.name], capture_output=True, text=True)
                os.unlink(f.name)
                self.assertEqual(r.returncode, 0, r.stderr)


REPO = Path(__file__).resolve().parents[2]
KNOBS_DOC = REPO / "docs" / "perf" / "send-knobs.md"


def real_decks() -> dict:
    sys.path.insert(0, str(REPO / "longboard" / "lib"))
    from longboard import deck as deckmod  # noqa: E402
    names = sorted(d.name for d in (REPO / "longboard" / "decks").iterdir() if (d / "deck.json").is_file())
    return {n: deckmod.resolve(n, use_overrides=False) for n in names}


class ChillFromMeasurements(unittest.TestCase):
    """chill = docs/perf/send-knobs.md "chill-5x3": only knobs with a measured saving change."""

    @classmethod
    def setUpClass(cls):
        cls.decks = real_decks()

    def test_golden_era_is_5x3(self):
        v, _ = hyprfx.values(self.decks["golden-era"], "chill", cfg())
        self.assertEqual((v["blur"], v["blur_size"], v["blur_passes"], v["blur_variant"]), (True, 5, 3, "kawase"))
        keys = {k for k, *_ in hyprfx.level_diff(self.decks["golden-era"], "chill", cfg())}
        self.assertEqual(keys, {"blur_passes", "blur_special", "animations"})

    def test_every_deck_sane(self):
        self.assertIn("golden-era", self.decks)
        for name, d in self.decks.items():
            full, _ = hyprfx.values(d, "full-send", cfg())
            ch, _ = hyprfx.values(d, "chill", cfg())
            self.assertLessEqual(ch["blur_passes"], min(3, full["blur_passes"]), name)
            self.assertEqual(ch["blur"], full["blur"], name)                    # still glass
            self.assertEqual(ch["blur_size"], full["blur_size"], name)          # size is the look
            for k in ("glow", "glow_range", "shadow", "shadow_range", "motion_blur", "wobble",
                      "opacity_active", "opacity_inactive", "border_period"):
                self.assertEqual(ch[k], full[k], f"{name}: {k} has no measured saving, chill keeps it")
            want_var = "kawase" if full["blur_variant"] in hyprfx.COSTLY_VARIANTS else full["blur_variant"]
            self.assertEqual(ch["blur_variant"], want_var, name)
            self.assertEqual(ch["animations"], "trimmed", name)
            wf, wc = (hyprfx.blur_width(x["blur_size"], x["blur_passes"]) for x in (full, ch))
            if full["blur_passes"] <= 3:
                self.assertEqual(wc, wf, f"{name}: already in chill's cost class, blur kept")
            else:
                self.assertGreater(wc, 8.5, f"{name}: still frosted (old chill 4x2 was 8.5 px)")
        biz = {k for k, *_ in hyprfx.level_diff(self.decks["business"], "chill", cfg())}
        self.assertEqual(biz, {"animations"})  # already cheap: only the trimmed animations

    def test_fluid_covered_fps_cap_holds(self):
        """cursor-fluid's opacity scaling needs blur size >= 5 and passes >= 4; below it the plasma behind windows
        costs up to +87..+90 ms/s unless fluid's chill caps covered_fps at 20 (send-knobs). Chill lowers golden-era
        to 5x3, so fluid's chill config must keep that cap."""
        below_gate = [n for n, d in self.decks.items()
                      if (lambda v: v["blur"] and not (v["blur_size"] >= 5 and v["blur_passes"] >= 4))(
                          hyprfx.values(d, "chill", cfg())[0])]
        self.assertIn("golden-era", below_gate)
        hook = REPO / "fluid" / "hooks" / "send"
        if not hook.is_file():
            self.skipTest("fluid not in this tree")
        import re
        text = hook.read_text()
        m = re.search(r"\bcovered_fps\s*=\s*(\d+)", text)
        self.assertIsNotNone(m, "fluid/hooks/send no longer writes covered_fps for chill")
        self.assertLessEqual(int(m.group(1)), 20)
        self.assertRegex(text, r'\[ "\$1" = chill \] && want=')  # ... and it is the chill branch that writes it

    def test_citations_match_send_knobs(self):
        if not KNOBS_DOC.is_file():
            self.skipTest("docs/perf/send-knobs.md not in this tree")
        import re
        doc = KNOBS_DOC.read_text()
        for k in hyprfx.POLICY["chill"]:
            self.assertIn(k, hyprfx.CHILL_WHY, f"{k}: every chill change says why")
        for text in list(hyprfx.CHILL_WHY.values()) + list(hyprfx.CHILL_KEEPS.values()):
            for num in re.findall(r"[−+]\d+(?:…[−+]\d+)?", text):
                self.assertIn(num, doc, f"cited {num} is not in send-knobs.md")
        self.assertAlmostEqual(hyprfx.blur_width(5, 4), 42.8, places=1)  # deck 43
        self.assertAlmostEqual(hyprfx.blur_width(5, 3), 21.4, places=1)  # chill 21


class ConfigEdit(unittest.TestCase):
    def setUp(self):
        from send import configedit
        self.ce = configedit

    def test_edit_keeps_comments_and_layout(self):
        text = "# my send\n[auto]\non_battery = \"chill\"   # battery\n\n[timing]\nmin_dwell_s = 3.0\n"
        out = self.ce.edit_text(text, "auto", "on_battery", "full-send")
        self.assertEqual(out, "# my send\n[auto]\non_battery = \"full-send\"   # battery\n\n[timing]\nmin_dwell_s = 3.0\n")
        out = self.ce.edit_text(out, "auto", "gaming", "chill")
        self.assertIn('on_battery = "full-send"   # battery\ngaming = "chill"\n\n[timing]', out)
        out = self.ce.edit_text(out, "thermal", "enabled", True)
        self.assertTrue(out.endswith("[thermal]\nenabled = true\n"))
        out = self.ce.edit_text(out, "auto", "gaming", None)
        self.assertNotIn("gaming", out)
        import tomllib
        tomllib.loads(out)

    def test_multiline_arrays(self):
        text = '[games]\nclasses = [\n  "^a$",  # one\n  "^b$",\n]\nsteam_env = true\n'
        out = self.ce.edit_text(text, "games", "classes", ["^x$"])
        self.assertEqual(out, '[games]\nclasses = ["^x$"]\nsteam_env = true\n')
        out = self.ce.edit_text(text, "games", "classes", None)
        self.assertEqual(out, "[games]\nsteam_env = true\n")

    def test_level_sections(self):
        out = self.ce.edit_text("", "chill.hypr", "blur_passes", 2)
        self.assertEqual(out, "[chill.hypr]\nblur_passes = 2\n")
        self.assertEqual(self.ce.split("chill.hypr.blur-passes"), ("chill.hypr", "blur_passes"))
        self.assertEqual(self.ce.split("locked-in.keep"), ("locked-in", "keep"))

    def test_check(self):
        c = self.ce.check
        self.assertEqual(c("thermal.hot_c", 85), [])
        self.assertTrue(c("thermal.hot_c", "warm"))
        self.assertTrue(c("thermal.enabled", 1))
        self.assertTrue(c("auto.on_moon", "chill"))
        self.assertTrue(c("warp.drive", 1))
        self.assertEqual(c("chill.hypr.blur_passes", 2), [])
        self.assertEqual(c("chill.hypr.motion_blur", "keep"), [])
        self.assertTrue(c("chill.hypr.blur_passes", 99))
        self.assertTrue(c("chill.hypr.sparkle", True))
        self.assertTrue(c("chill.keep", "drip"))
        self.assertEqual(c("chill.keep", ["drip"]), [])
        self.assertEqual(self.ce.parse_cli("on"), True)
        self.assertEqual(self.ce.parse_cli("85"), 85)
        self.assertEqual(self.ce.parse_cli("full-send"), "full-send")


class DBusWire(unittest.TestCase):
    def test_roundtrip(self):
        body = ("org.freedesktop.UPower", {"OnBattery": ("b", True), "Percentage": ("d", 42.5)}, ["x", "y"])
        raw = dbus.encode(dbus.SIGNAL, 7, path="/org/freedesktop/UPower", interface="org.freedesktop.DBus.Properties",
                          member="PropertiesChanged", signature="sa{sv}as", body=body)
        m, n = dbus.decode(raw + b"tail")
        self.assertEqual(n, len(raw))
        self.assertEqual(m["member"], "PropertiesChanged")
        self.assertEqual(m["body"][0], "org.freedesktop.UPower")
        self.assertEqual(m["body"][1], {"OnBattery": True, "Percentage": 42.5})
        self.assertEqual(m["body"][2], ["x", "y"])

    def test_incomplete(self):
        raw = dbus.encode(dbus.METHOD_CALL, 1, path="/", member="Hello", destination="org.freedesktop.DBus")
        self.assertEqual(dbus.decode(raw[:-1]), (None, 0))

    def test_split_sig(self):
        self.assertEqual(dbus._split_sig("sa{sv}as(ii)y"), ["s", "a{sv}", "as", "(ii)", "y"])


if __name__ == "__main__":
    unittest.main(verbosity=1)

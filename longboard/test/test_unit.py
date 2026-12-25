"""LongBoard unit tests: schema, resolver, overrides, lint, Hyprland fragment, Noctalia palette, archives.
Run through longboard/test/run.sh (sandbox HOME)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

from longboard import archive, colors, deck as deckmod, env, hypr, noctalia, schema  # noqa: E402

# A published release carries the shell's source as a file beside it, not in the tree.
with_shell_source = unittest.skipUnless((Path(__file__).resolve().parents[2] / "qoopa/src").is_dir(), "no shell source here")

BUILTIN = ["golden-era", "vaporwave", "hellfire", "hyperborea", "hackerman", "business"]
LUAC = shutil.which("luac5.5") or shutil.which("luac")


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lbt-")
        os.environ["HOME"] = self.tmp
        for k in ("HYPRBRO_CONFIG", "HYPRBRO_STATE", "HYPRBRO_DECK", "HYPRBRO_HYPR", "NOCTALIA_CONFIG_HOME"):
            os.environ.pop(k, None)
        for k, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"),
                       ("XDG_STATE_HOME", ".local/state"), ("XDG_CACHE_HOME", ".cache")):
            os.environ[k] = os.path.join(self.tmp, sub)
        os.environ["HYPRBRO_NO_LIVE"] = "1"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def user_deck(self, name, body):
        d = env.user_decks_dir() / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "deck.json").write_text(json.dumps(body))
        return d


class Schema(Sandbox):
    def test_defaults_validate(self):
        self.assertEqual(schema.validate(schema.defaults()), [])

    def test_defaults_are_golden_era(self):
        d = schema.defaults()
        self.assertEqual(d["window"]["rounding"], 14)
        self.assertEqual(d["palette"]["rainbow"][0], "#ff4545")
        self.assertEqual(d["animations"]["preset"], "golden")

    def test_errors(self):
        bad = {"palette": {"accent": "red"}, "motif": "blob", "window": {"rounding": 500, "blur": "yes"}}
        errs = schema.validate(bad)
        self.assertTrue(any("palette.accent" in e for e in errs), errs)
        self.assertTrue(any("motif" in e for e in errs))
        self.assertTrue(any("window.rounding" in e and "maximum" in e for e in errs))
        self.assertTrue(any("window.blur" in e and "boolean" in e for e in errs))

    def test_nullable_colors(self):
        self.assertEqual(schema.validate({"window": {"border_colors": None}}), [])
        self.assertTrue(schema.validate({"window": {"border_colors": ["#12"]}}))

    def test_bouncer_monitor_scenes(self):
        self.assertNotIn("outputs", schema.defaults()["bouncer"])
        scenes = {"DP-1.2": {"background": "wallpaper"}, "eDP-1": {"ambient": "mirror"}}
        self.assertEqual(schema.validate({"bouncer": {"outputs": scenes}}), [])
        for invalid in ([], {"DP-1.2": "mirror"}, {"DP-1.2": {"ambient": False}}):
            with self.subTest(invalid=invalid):
                self.assertTrue(schema.validate({"bouncer": {"outputs": invalid}}))

    def test_unknown_owned_key_warns(self):
        w = schema.unknown_owned_keys({"window": {"roundng": 3}})
        self.assertTrue(any("roundng" in x for x in w))


class Fonts(Sandbox):
    def test_a_spoken_font_name_finds_the_installed_font(self):
        from unittest import mock
        from longboard import cli
        listed = mock.Mock(stdout="Noto Sans\nInter,Inter Medium\n")
        with mock.patch.object(cli.subprocess, "run", return_value=listed):
            for said, want in (("noto sans", "Noto Sans"), ("inter medium 12", "Inter Medium 12"), ("Inter", "Inter")):
                self.assertEqual(cli.validate_preference("fit.font_ui", said), want)
            with self.assertRaisesRegex(deckmod.DeckError, "bigger"):
                cli.validate_preference("fit.font_ui", "bigger")


class ReviewedChanges(Sandbox):
    def test_late_write_leaves_newer_layer_alone(self):
        before = deckmod.review_id()
        newer = {"version": 1, "all": {"cursor": {"size": 48}}, "decks": {}}
        deckmod.write_overrides(newer)
        os.environ["HYPRBRO_LONGBOARD_EXPECT_OVERRIDES"] = before
        with self.assertRaises(deckmod.DeckError):
            deckmod.write_overrides({"all": {"cursor": {"size": 64}}})
        self.assertEqual(deckmod.read_overrides(), newer)
        os.environ["HYPRBRO_LONGBOARD_EXPECT_OVERRIDES"] = deckmod.review_id()
        deckmod.write_overrides({"all": {"cursor": {"size": 64}}})
        self.assertEqual(deckmod.read_overrides()["all"]["cursor"]["size"], 64)

    def test_newer_ride_invalidates_both_kinds_of_review(self):
        from longboard import cli
        cli.write_current(deckmod.resolve("golden-era"))
        before = deckmod.review_id()
        cli.write_current(deckmod.resolve("business"))
        os.environ["HYPRBRO_LONGBOARD_EXPECT_OVERRIDES"] = before
        with self.assertRaises(deckmod.DeckError):
            deckmod.write_overrides({"all": {"cursor": {"size": 64}}})
        self.assertFalse(env.overrides_file().exists())
        os.environ["HYPRBRO_LONGBOARD_EXPECT_RIDE"] = before
        with self.assertRaises(deckmod.DeckError):
            cli.write_current(deckmod.resolve("vaporwave"))
        self.assertEqual(cli.current_name(), "business")
        self.assertEqual(json.loads(env.deck_file().read_text())["name"], "business")


class Resolve(Sandbox):
    def test_builtins_resolve_and_lint(self):
        for n in BUILTIN:
            d = deckmod.resolve(n)
            errors, _w = deckmod.lint_resolved(d)
            self.assertEqual(errors, [], n)
            self.assertEqual(d["name"], n)
            self.assertTrue(os.path.isabs(d["wallpaper"]), n)
            self.assertEqual(d["_resolved"]["chain"][-1], n)

    def test_every_default_key_present(self):
        def keys(x, p=""):
            out = set()
            for k, v in x.items():
                out.add(p + k)
                if isinstance(v, dict) and k not in ("blur_tuning", "per_app", "groupbar", "terminal"):
                    out |= keys(v, p + k + ".")
            return out
        want = keys(schema.defaults()) - {"extends"}
        for n in BUILTIN:
            self.assertTrue(want <= keys(deckmod.resolve(n)), (n, want - keys(deckmod.resolve(n))))

    def test_merge_rules(self):
        m = deckmod.merge({"a": {"x": 1, "y": 2}, "l": [1, 2], "z": 3}, {"a": {"x": 9}, "l": [7], "z": None})
        self.assertEqual(m, {"a": {"x": 9, "y": 2}, "l": [7]})

    def test_merge_deletes_nested_keys_under_missing_and_scalar_ancestors(self):
        over = {"missing": {"class:org.demo": None},
                "scalar": {"open": None, "close": "burn"}, "list": ["portal"]}
        self.assertEqual(deckmod.merge({"scalar": "glitch", "list": ["glitch", "none"]}, over),
                         {"missing": {}, "scalar": {"close": "burn"}, "list": ["portal"]})
        self.assertIsNone(over["missing"]["class:org.demo"])

    def test_extends_and_null_resets_to_default(self):
        self.user_deck("mine", {"name": "mine", "extends": "hellfire", "window": {"rounding": 30, "glow_colors": None}})
        d = deckmod.resolve("mine")
        self.assertEqual(d["window"]["rounding"], 30)
        self.assertIsNone(d["window"]["glow_colors"])           # back to default (= border colors)
        self.assertEqual(d["palette"]["accent"], "#ff3b1f")       # inherited from hellfire
        self.assertEqual(d["_resolved"]["chain"], ["golden-era", "hellfire", "mine"])
        self.assertTrue(d["wallpaper"].endswith("hellfire/wallpaper.jpg"))

    def test_shadowing_deck_extends_builtin(self):
        self.user_deck("golden-era", {"name": "golden-era", "extends": "golden-era", "window": {"rounding": 2}})
        d = deckmod.resolve("golden-era")
        self.assertEqual(d["window"]["rounding"], 2)
        self.assertEqual(d["_resolved"]["origin"], "user")
        self.assertEqual(d["palette"]["accent"], "#38d9de")

    def test_loop_detected(self):
        self.user_deck("a", {"extends": "b"})
        self.user_deck("b", {"extends": "a"})
        with self.assertRaises(deckmod.DeckError):
            deckmod.resolve("a")

    def test_missing_deck(self):
        with self.assertRaises(deckmod.DeckError):
            deckmod.resolve("nope")
        with self.assertRaises(deckmod.DeckError):
            deckmod.find("../etc")

    def test_renamed_decks_answer_to_their_old_ids(self):
        # longboard/aliases.json: sunset-cruise is vaporwave, root-access is hackerman
        for old, new in deckmod.aliases().items():
            d = deckmod.resolve(old, use_overrides=False)
            self.assertEqual(d["name"], new)
            self.assertEqual(d, deckmod.resolve(new, use_overrides=False))
            self.assertNotIn(old, [x["name"] for x in deckmod.all_decks()])
        self.assertEqual(deckmod.canonical("sunset-cruise"), "vaporwave")
        self.assertEqual(deckmod.canonical("golden-era"), "golden-era")
        self.assertEqual(deckmod.canonical("nope"), "nope")
        # a deck of your own that extends a retired id still finds its base
        self.user_deck("mine", {"extends": "root-access", "window": {"rounding": 3}})
        d = deckmod.resolve("mine")
        self.assertEqual(d["_resolved"]["chain"], ["golden-era", "hackerman", "mine"])
        # what you changed on a deck before the rename still applies, and what is saved under the new id wins
        ov = {"version": 1, "all": {}, "decks": {"sunset-cruise": {"window": {"rounding": 7, "border": 6}},
                                                 "vaporwave": {"window": {"border": 2}}}}
        env.overrides_file().parent.mkdir(parents=True, exist_ok=True)
        env.overrides_file().write_text(json.dumps(ov))
        self.assertEqual(sorted(deckmod.read_overrides()["decks"]), ["vaporwave"])
        d = deckmod.resolve("sunset-cruise")
        self.assertEqual((d["name"], d["window"]["rounding"], d["window"]["border"]), ("vaporwave", 7, 2))

    def test_your_own_deck_keeps_a_retired_id(self):
        self.user_deck("root-access", {"name": "root-access", "extends": "golden-era", "window": {"rounding": 1}})
        d = deckmod.resolve("root-access")
        self.assertEqual((d["name"], d["_resolved"]["origin"], d["window"]["rounding"]), ("root-access", "user", 1))

    def test_native_multiword_refs_share_the_same_override(self):
        from longboard import cli
        for words in (["gamer", "girl"], ["gamer girl"], ["gamer-girl"], ["gamergirl"]):
            self.assertEqual(cli.main(["set", "--deck", *words, "window.border", "4", "--no-apply"]), 0)
            self.assertEqual(set(deckmod.read_overrides()["decks"]), {"gamergirl"})
            self.assertEqual(deckmod.resolve("gamergirl")["window"]["border"], 4)
        self.assertEqual(cli.main(["unset", "window.border", "--deck", "gamer", "girl", "--no-apply"]), 0)
        self.assertEqual(deckmod.read_overrides()["decks"], {})
        for words in (["golden", "era"], ["golden era"], ["golden-era"], ["goldenera"]):
            self.assertEqual(cli.main(["lint", "--strict", *words]), 0)

    def test_gamer_girl_wallpaper_families(self):
        from longboard import library
        pastel = deckmod.resolve("gamergirl", use_overrides=False)["wallpapers"]["variants"]
        neon = next(item for item in library.collection() if item["id"] == "bros:gamer-girl-neon")
        self.assertEqual(neon["kind"], "set")
        self.assertEqual(len(neon["files"]), 2)
        self.assertTrue(all(Path(name).is_file() for name in pastel + neon["files"]))
        self.assertTrue(set(pastel).isdisjoint(neon["files"]))

    def test_overrides_precedence(self):
        ov = {"version": 1, "all": {"window": {"rounding": 5, "border": 4}},
              "decks": {"hellfire": {"window": {"rounding": 9}, "wallpaper": "~/w.png"}}}
        env.overrides_file().parent.mkdir(parents=True, exist_ok=True)
        env.overrides_file().write_text(json.dumps(ov))
        d = deckmod.resolve("hellfire")
        self.assertEqual((d["window"]["rounding"], d["window"]["border"]), (9, 4))
        self.assertEqual(d["wallpaper"], str(env.home() / "w.png"))
        self.assertEqual(d["_resolved"]["overrides"], ["all", "hellfire"])
        g = deckmod.resolve("golden-era")
        self.assertEqual(g["window"]["rounding"], 5)
        self.assertEqual(deckmod.resolve("hellfire", use_overrides=False)["window"]["rounding"], 6)

    def test_path_helpers(self):
        d = {}
        deckmod.set_path(d, "window.rounding", 3)
        deckmod.set_path(d, "window.blur", False)
        self.assertEqual(deckmod.get_path(d, "window.rounding"), 3)
        self.assertTrue(deckmod.unset_path(d, "window.rounding"))
        self.assertTrue(deckmod.unset_path(d, "window.blur"))
        self.assertEqual(d, {})
        self.assertEqual(deckmod.parse_value("20"), 20)
        self.assertEqual(deckmod.parse_value("true"), True)
        self.assertEqual(deckmod.parse_value("#ff0000"), "#ff0000")
        self.assertEqual(deckmod.parse_value('["#111111"]'), ["#111111"])


class Lint(Sandbox):
    def test_business_is_color_neutral(self):
        self.assertEqual(deckmod.neutral_problems(deckmod.resolve("business")), [])

    def test_british_tag_still_enforced(self):
        legacy = next(t for t in deckmod.NEUTRAL_TAGS if t != "color-neutral")
        self.user_deck("biz3", {"extends": "business", "tags": [legacy], "palette": {"accent": "#38d9de"}})
        errors, _ = deckmod.lint("biz3")
        self.assertTrue(any("palette.accent" in e for e in errors))

    def test_neutral_violations_caught(self):
        self.user_deck("biz2", {"extends": "business", "tags": ["color-neutral"],
                                "palette": {"accent": "#38d9de"}, "window": {"opacity_active": 0.9}, "plasma": {"enabled": True}})
        errors, _ = deckmod.lint("biz2")
        self.assertTrue(any("palette.accent" in e for e in errors))
        self.assertTrue(any("opacity" in e for e in errors))
        self.assertTrue(any("plasma" in e for e in errors))

    def test_your_own_colors_and_glass_stay_on_business(self):
        from longboard import cli
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["set", "--all", "palette.accent", "#38d9de", "--no-apply"]), 0)
            self.assertEqual(cli.main(["set", "--deck", "business", "window.opacity_active", "0.8", "--no-apply"]), 0)
        d, errors, _, left_out = deckmod.resolve_for_ride("business")
        self.assertEqual((errors, left_out, d["palette"]["accent"], d["window"]["opacity_active"]), ([], [], "#38d9de", 0.8))
        self.assertEqual(deckmod.lint("business")[0], [])

    def test_contrast_and_animated_blur_warn(self):
        self.user_deck("ugly", {"extends": "golden-era", "palette": {"fg": "#20222a"}, "window": {"blur_variant": "water"}})
        errors, warnings = deckmod.lint("ugly")
        self.assertEqual(errors, [])
        self.assertTrue(any("contrast" in w for w in warnings))
        self.assertTrue(any("animates" in w for w in warnings))

    def test_bad_raw_value_is_an_error(self):
        self.user_deck("broken", {"extends": "golden-era", "window": {"rounding": "big"}})
        errors, _ = deckmod.lint("broken")
        self.assertTrue(errors)


class Fragment(Sandbox):
    def test_fragments_parse_and_carry_values(self):
        for n in BUILTIN:
            d = deckmod.resolve(n)
            text = hypr.fragment(d)
            self.assertEqual(dict(hypr.settings(d))["misc.background_color"], hypr.colors.hypr(d["palette"]["bg"]))
            self.assertIn('"decoration.rounding", %d' % d["window"]["rounding"], text)
            self.assertIn("hl.get_config(kv[1]) ~= nil", text)
            self.assertNotIn("borderangle", text)  # never re-enable the 20 W loop
            if LUAC:
                p = Path(self.tmp) / f"{n}.lua"
                p.write_text(text)
                r = subprocess.run([LUAC, "-p", str(p)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, (n, r.stderr))

    def test_single_color_border_is_flat(self):
        text = hypr.fragment(deckmod.resolve("business"))
        self.assertIn('{ "general.col.active_border", "rgba(9a9a9aff)" }', text)

    def test_lua_string_escaping(self):
        self.assertEqual(hypr.lua_str('a"b\\c\n'), '"a\\"b\\\\c\\n"')
        self.assertEqual(hypr.lua({"x y": 1, "ok": True}), '{ ok = true, ["x y"] = 1 }')

    def test_golden_era_matches_live_config(self):
        """golden-era must reproduce ~/.config/hypr/config/decorations.lua + animations.lua."""
        s = dict(hypr.settings(deckmod.resolve("golden-era")))
        self.assertEqual(s["decoration.blur.passes"], 4)
        self.assertEqual(s["decoration.blur.size"], 5)
        self.assertEqual(s["decoration.active_opacity"], 0.7)
        self.assertEqual(s["decoration.inactive_opacity"], 0.5)
        self.assertEqual(s["decoration.glow.range"], 14)
        self.assertEqual(s["decoration.glow.render_power"], 2)
        self.assertEqual(s["decoration.motion_blur.samples"], 7)
        self.assertEqual(s["general.col.active_border"]["colors"][0], "rgba(ff4545ff)")
        self.assertEqual(s["general.col.active_border"]["angle"], 45.0)
        self.assertEqual(s["group.groupbar.col.active"], "rgba(82dcccff)")
        _c, anims = hypr.animations(deckmod.resolve("golden-era"))
        a = {x["leaf"]: x for x in anims}
        self.assertEqual((a["windowsIn"]["speed"], a["windowsIn"]["style"], a["windowsIn"]["spring"]), (4.0, "popin 70%", "bro_pop"))
        self.assertEqual(a["workspaces"]["speed"], 5.0)


class Noctalia(Sandbox):
    def test_palette_format(self):
        for n in BUILTIN:
            p = noctalia.palette_json(deckmod.resolve(n))
            self.assertEqual(p["version"], 2)
            dark = p["dark"]
            for k in ("primary", "on_primary", "secondary", "on_secondary", "tertiary", "on_tertiary", "error", "on_error",
                      "surface", "on_surface", "surface_container", "on_surface_variant", "outline_variant", "shadow", "hover", "on_hover"):
                self.assertRegex(dark[k], r"^#[0-9a-f]{6}$", (n, k))
            t = dark["terminal"]
            self.assertEqual(len(t["normal"]), 8)
            self.assertEqual(len(t["bright"]), 8)
            # readable primary text
            self.assertGreaterEqual(colors.contrast(dark["on_primary"], dark["primary"]), 3.0, n)

    def test_terminal_red_is_red_even_on_monochrome(self):
        t = noctalia.terminal(deckmod.resolve("business"))
        r, g, b, _ = colors.parse(t["normal"]["red"])
        self.assertGreater(r, g + 0.1)

    def test_dropin_is_valid_toml(self):
        for n in BUILTIN:
            d = deckmod.resolve(n)
            data = tomllib.loads(noctalia.dropin_text(d))
            self.assertIs(data["theme"]["sync_color_scheme"], False)   # light and dark apps are Fit's to say
            if d["noctalia"]["palette"] == "deck":
                self.assertEqual(data["theme"]["source"], "custom")
                self.assertEqual(data["theme"]["custom_palette"], "hyprbro-" + n)
            if Path(d["wallpaper"]).is_file():
                self.assertEqual(data["wallpaper"]["default"]["path"], d["wallpaper"])
        biz = tomllib.loads(noctalia.dropin_text(deckmod.resolve("business")))
        self.assertEqual(biz["nightlight"], {"held_by": "Business in the Front", "held_mode": "off"})
        ge = tomllib.loads(noctalia.dropin_text(deckmod.resolve("golden-era")))
        self.assertEqual((ge["theme"]["source"], ge["theme"]["wallpaper_scheme"]), ("wallpaper", "m3-tonal-spot"))

    def test_a_ride_ends_the_color_hold_of_a_wallpaper_preview(self):
        from longboard import cli
        noctalia.hold_colors()
        self.assertTrue(noctalia.held())
        with contextlib.redirect_stdout(io.StringIO()):
            cli.do_ride("business", hooks=False, explicit=True)
        self.assertFalse(noctalia.held())

    def test_deck_holds_leave_the_schedule_alone(self):
        from unittest.mock import patch

        for mode in ("off", "on"):
            d = deckmod.resolve("business")
            d["noctalia"]["nightlight"] = mode
            hold = noctalia.wanted(d)["nightlight"]
            self.assertEqual(hold, {"held_by": d["title"], "held_mode": mode})
            replies = [(True, '{"held_by":""}'), (True, "ok"), (True, json.dumps(hold))]
            with patch.object(noctalia, "msg", side_effect=replies) as send:
                self.assertTrue(noctalia.sync_afterglow(hold, []))
            self.assertEqual([c.args for c in send.call_args_list],
                             [("afterglow-status",), ("config-reload",), ("afterglow-status",)])
            self.assertFalse(noctalia.nightlight_state_file().exists())
        d = deckmod.resolve("golden-era")
        self.assertNotIn("nightlight", noctalia.wanted(d))
        replies = [(True, json.dumps(hold)), (True, "ok"), (True, '{"held_by":""}')]
        with patch.object(noctalia, "msg", side_effect=replies) as send:
            self.assertTrue(noctalia.sync_afterglow(None, []))
        self.assertFalse(any(c.args[0] == "config-set" for c in send.call_args_list))

    def test_afterglow_migrates_only_after_readback(self):
        from unittest.mock import patch

        saved = noctalia.nightlight_state_file()
        env.atomic_write(saved, "true\n")
        self.assertTrue(saved.is_file())
        fresh = (True, '{"held_by":""}')
        for replies in ([(False, "socket unavailable")], [(True, "not JSON")],
                        [fresh, (False, "disk error")], [fresh, (True, "ok"), (True, "false")]):
            with patch.object(noctalia, "msg", side_effect=replies):
                self.assertFalse(noctalia.sync_afterglow(None, []))
            self.assertEqual(saved.read_text(), "true\n")
        with patch.object(noctalia, "msg", side_effect=[fresh, (True, "ok"), (True, "true"), fresh]) as send:
            self.assertTrue(noctalia.sync_afterglow(None, []))
            self.assertFalse(saved.exists())
            self.assertTrue(noctalia.sync_afterglow(None, []))
            self.assertEqual([c.args for c in send.call_args_list if c.args[0] == "config-set"],
                             [("config-set", "nightlight.enabled", "true")])

    def test_afterglow_old_shell_and_uncertain_reply(self):
        from unittest.mock import patch

        saved = noctalia.nightlight_state_file()
        hold = noctalia.wanted(deckmod.resolve("business"))["nightlight"]
        old = (False, "error: unknown command (try: noctalia msg --help)")
        with patch.object(noctalia, "msg", return_value=(False, "timeout")) as send:
            self.assertFalse(noctalia.sync_afterglow(hold, []))
            send.assert_called_once_with("afterglow-status")
            self.assertFalse(saved.exists())
        with patch.object(noctalia, "msg", side_effect=[old, (True, "true"), (True, "ok"), (True, "false")]):
            self.assertTrue(noctalia.sync_afterglow(hold, []))
            self.assertEqual(saved.read_text(), "true\n")
        with patch.object(noctalia, "msg", side_effect=[old, (True, "ok"), (True, "true")]):
            self.assertTrue(noctalia.sync_afterglow(None, []))
            self.assertFalse(saved.exists())

    def test_a_ride_does_not_wait_for_the_colors(self):
        from unittest.mock import patch

        d = deckmod.resolve("hellfire")
        with patch.object(noctalia, "running", return_value=True), \
                patch.object(noctalia, "ipc_ok", return_value=(True, "")), \
                patch.object(env, "live_allowed", return_value=True), \
                patch.object(noctalia, "sync_afterglow", return_value=True), \
                patch.object(noctalia, "_in_turn"), \
                patch.object(noctalia, "_send_along") as along, \
                patch.object(noctalia, "msg", return_value=(True, "ok")) as send:
            def sent():
                names = [c.args[0] for c in send.call_args_list if c.args[0] != "config-get"]
                send.reset_mock()
                return names
            noctalia.apply(d, part="paint")
            self.assertEqual(sent(), ["wallpaper-set"])
            self.assertEqual([c[0] for c in along.call_args.args[0]], ["theme-mode-set", "color-scheme-set"])
            self.assertTrue(noctalia.pending())
            noctalia.apply(d, part="finish")
            self.assertEqual(set(sent()), {"config-set"})
            self.assertFalse(noctalia.pending())
            noctalia._remember_pending("missed")   # the shell did not take the colors: once more, all of it
            noctalia.apply(d, part="finish")
            self.assertIn("color-scheme-set", sent())
            self.assertFalse(noctalia.pending())

    def test_setting_edits_leave_the_live_wallpaper_and_colors_alone(self):
        from unittest.mock import patch

        d = deckmod.resolve("hellfire")
        with patch.object(noctalia, "running", return_value=True), \
                patch.object(noctalia, "sync_afterglow", return_value=True), \
                patch.object(noctalia, "msg", return_value=(True, "ok")) as send:
            noctalia.apply(d)
            baseline = env.noctalia_config_dir() / noctalia.DROPIN
            stamp = baseline.stat().st_mtime_ns
            send.reset_mock()
            d["window"]["rounding"] += 1
            noctalia.apply(d, incremental=True)
            send.assert_not_called()
            self.assertEqual(baseline.stat().st_mtime_ns, stamp)
            d["palette"]["accent"] = "#abc123"
            noctalia.apply(d, incremental=True)
            self.assertTrue(send.called)
            send.reset_mock()
            noctalia._remember_pending("later")
            noctalia.apply(d, incremental=True)
            self.assertTrue(send.called)
            self.assertFalse(noctalia.pending())
            send.reset_mock()
            noctalia.apply(d)
            self.assertTrue(send.called)

    def test_the_crossfade_choice_outlives_every_ride(self):
        from unittest.mock import patch
        from longboard import library, wallcli

        key = "wallpaper.transition_duration"
        shell = {key: "1500.0"}

        def msg(*call, **_):
            if call[0] == "config-set":
                shell[call[1]] = call[2]
            return True, shell.get(call[1], "") if call[0] == "config-get" else "ok"

        single, panels = deckmod.resolve("hellfire"), deckmod.resolve("hellfire")
        panels["wallpapers"]["mode"] = "continuation"
        self.assertTrue(noctalia.multi(panels))
        with patch.object(noctalia, "running", return_value=True), \
                patch.object(noctalia, "sync_afterglow", return_value=True), \
                patch.object(noctalia, "_send_along"), \
                patch.object(wallcli, "say"), patch.object(wallcli, "warn"), \
                patch.object(noctalia, "msg", side_effect=msg) as send:
            def ride(deck):
                noctalia._apply_rest(deck, [])
                return shell[key]

            ride(single)
            self.assertNotIn(("config-set", key, "1500.0"), [c.args for c in send.call_args_list])
            env.atomic_write(env.deck_file(), json.dumps(single))
            self.assertEqual(wallcli.main(["crossfade", "fast"]), 0)
            self.assertEqual((library.crossfade(), shell[key]), ("quick", "600.0"))
            self.assertEqual([ride(d) for d in (single, panels, single)], ["600.0", "300.0", "600.0"])
            self.assertEqual(wallcli.main(["crossfade", "instant"]), 2)
            self.assertEqual((library.crossfade(), shell[key]), ("quick", "600.0"))
            # changed while a Deck with panels rides: its own fade stays, the choice comes back after it
            env.atomic_write(env.deck_file(), json.dumps(panels))
            ride(panels)
            self.assertEqual(wallcli.main(["crossfade", "default"]), 0)
            self.assertEqual((library.crossfade(), shell[key]), (None, "300.0"))
            self.assertEqual(ride(single), "1500.0")
        # no shell to tell: it hears at the next sign-in
        noctalia._remember_pending("")
        env.atomic_write(env.deck_file(), json.dumps(single))
        with patch.object(noctalia, "running", return_value=False), patch.object(wallcli, "say"):
            self.assertEqual(wallcli.main(["crossfade", "quick"]), 0)
        self.assertTrue(noctalia.pending())
        noctalia._remember_pending("")
        library.cfg_path().unlink()

    def test_wallpaper_colors_reuse_each_picture_and_scheme(self):
        from unittest.mock import patch

        def generate(argv, **kwargs):
            Path(argv[-1]).write_text(json.dumps({"primary": "#112233"}))
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(noctalia, "noctalia_bin", return_value=sys.executable), \
                patch.object(subprocess, "run", side_effect=generate) as command:
            a, b = [deckmod.resolve(name)["wallpaper"] for name in ("hellfire", "golden-era")]
            for picture, scheme in ((a, "one"), (b, "one"), (a, "one"), (a, "two")):
                self.assertEqual(noctalia.frozen_palette(picture, scheme)["dark"]["primary"], "#112233")
            self.assertEqual(command.call_count, 3)

    def test_apply_offline_writes_baseline_only(self):
        d = deckmod.resolve("hellfire")
        notes = noctalia.apply(d)
        cfg = env.noctalia_config_dir()
        self.assertTrue((cfg / "hyprbro.toml").is_file())
        self.assertTrue((cfg / "palettes" / "hyprbro-hellfire.json").is_file())
        self.assertTrue(any("not reachable" in n for n in notes))
        self.assertTrue(noctalia.pending())


class IpcGuard(unittest.TestCase):
    """Incident 2026-11-25 07:29: `noctalia msg` from a sandboxed test reached the live shell. A message may only go
    to a Noctalia whose own HOME is ours. Fakes: a process named `noctalia` (a symlink to python) listening on
    $XDG_RUNTIME_DIR/noctalia-<display>.sock with a chosen HOME."""

    def run_guard(self, owner_home: str | None, our_home: str, extra: dict | None = None) -> str:
        # The runner's TMPDIR can already be longer than a Unix socket address.
        with tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_RUNTIME"]) as td:
            t = Path(td)
            (t / "bin").mkdir()
            (t / "bin" / "noctalia").symlink_to(sys.executable)
            (t / "run").mkdir(mode=0o700)
            sock = t / "run" / "noctalia-wl-test.sock"
            srv = None
            if owner_home is not None:
                srv = subprocess.Popen([str(t / "bin" / "noctalia"), "-I", "-c",
                                        "import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(1); "
                                        "print('up', flush=True); time.sleep(30)", str(sock)],
                                       env={"HOME": owner_home, "PATH": "/usr/bin"}, stdout=subprocess.PIPE, text=True)
                self.assertEqual(srv.stdout.readline().strip(), "up")
            e = {"PATH": f"{t / 'bin'}:/usr/bin", "HOME": our_home, "XDG_RUNTIME_DIR": str(t / "run"),
                 "WAYLAND_DISPLAY": "wl-test", "HYPRBRO_HYPR_SIG": "nested_sig", **(extra or {})}
            try:
                r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                                    "from longboard import noctalia; ok, why = noctalia.ipc_ok(); print(ok, why)", str(LIB)],
                                   env=e, capture_output=True, text=True, timeout=20)
            finally:
                if srv:
                    srv.kill()
                    srv.wait()
            return r.stdout.strip() + r.stderr.strip()

    def test_someone_elses_noctalia_is_refused(self):
        with tempfile.TemporaryDirectory() as ours:
            out = self.run_guard("/somebody/else", ours)
            self.assertTrue(out.startswith("False"), out)
            self.assertIn("belongs to HOME=/somebody/else", out)

    def test_own_noctalia_is_allowed(self):
        with tempfile.TemporaryDirectory() as ours:
            out = self.run_guard(ours, ours)
            self.assertTrue(out.startswith("True pid"), out)

    def test_no_socket_no_message(self):
        with tempfile.TemporaryDirectory() as ours:
            self.assertTrue(self.run_guard(None, ours).startswith("False no Noctalia"))

    def test_jail_and_no_live_refuse_even_their_own(self):
        with tempfile.TemporaryDirectory() as ours:
            self.assertIn("jail", self.run_guard(ours, ours, {"HYPRBRO_IN_JAIL": "1"}))
            self.assertIn("HYPRBRO_NO_LIVE", self.run_guard(ours, ours, {"HYPRBRO_NO_LIVE": "1"}))

    def test_msg_does_not_run_the_client_when_refused(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "calls"
            fake = Path(td) / "client"
            fake.write_text(f"#!/bin/sh\necho \"$*\" >>{log}\n")
            fake.chmod(0o755)
            real = shutil.which("noctalia")
            if not real:
                self.skipTest("no noctalia client to impersonate")
            # HYPRBRO_NOCTALIA = the real client: no stand-in exemption; sandbox HOME, nothing listening
            r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                                "from longboard import noctalia; print(noctalia.msg('wallpaper-set', '/x.jpg'))", str(LIB)],
                               env={"PATH": "/usr/bin", "HOME": td, "HYPRBRO_NOCTALIA": real, "HYPRBRO_HYPR_SIG": "s",
                                    "XDG_RUNTIME_DIR": td, "WAYLAND_DISPLAY": "wl-none"}, capture_output=True, text=True)
            self.assertIn("not sent", r.stdout)


class Store(Sandbox):
    def setUp(self):
        super().setUp()
        from longboard import store
        store._reset()
        self.store = store
        self.pic = Path(self.tmp) / "a.jpg"
        self.pic.write_bytes(b"\xff\xd8not really a jpeg" * 100)

    def test_put_is_content_addressed_and_idempotent(self):
        a = self.store.put(self.pic)
        self.assertTrue(a.is_file() and a.parent == self.store.root() / "files")
        self.assertEqual(a.stem, self.store.digest(self.pic))
        copy = Path(self.tmp) / "b.jpg"
        shutil.copy(self.pic, copy)
        self.assertEqual(self.store.put(copy), a)            # same bytes, same file
        self.assertEqual(self.store.put(a), a)               # a store path stays itself
        self.pic.unlink()
        self.assertTrue(a.is_file())                         # outlives its source

    def test_stabilize_deck_records_sources(self):
        d = {"wallpaper": str(self.pic), "wallpapers": {"mode": "continuation", "continuation": [str(self.pic)],
             "active": [str(self.pic)]}, "_resolved": {}}
        out = self.store.stabilize_deck(d)
        s_ = str(self.store.put(self.pic))
        self.assertEqual((out["wallpaper"], out["wallpapers"]["active"]), (s_, [s_]))
        self.assertEqual(out["_resolved"]["wallpaper_sources"][s_], str(self.pic))
        self.assertEqual(self.store.stable("/no/such.jpg"), "/no/such.jpg")   # never fails a ride


class Picks(Sandbox):
    """Precedence: your pick for this deck > your pick for every deck > the deck's own art."""

    def setUp(self):
        super().setUp()
        from longboard import library, store
        store._reset()
        self.lib = library
        self.pic = Path(self.tmp) / "mine.jpg"
        self.pic.write_bytes(b"mine" * 64)

    def pick(self, ov, it, follow):
        return self.lib.pick_overrides(ov, it, "golden-era", follow)

    def test_follow_on_writes_this_deck(self):
        it = {"id": "yours:x", "kind": "picture", "file": str(self.pic)}
        ov = self.pick({"all": {}, "decks": {}}, it, True)
        self.assertEqual(ov["decks"]["golden-era"]["wallpapers"]["mode"], "single")
        self.assertTrue(ov["decks"]["golden-era"]["wallpaper"].startswith(str(self.lib.store.root())))
        self.assertEqual(ov["all"], {})

    def test_follow_off_writes_every_deck_and_clears_this_decks_pick(self):
        it = {"id": "yours:x", "kind": "picture", "file": str(self.pic)}
        ov = {"all": {}, "decks": {"golden-era": {"wallpaper": "/old.png", "wallpapers": {"mode": "continuation"}, "glow": 3}}}
        ov = self.pick(ov, it, False)
        self.assertIn("wallpaper", ov["all"])
        self.assertEqual(ov["decks"]["golden-era"], {"glow": 3})      # only its wallpaper keys went

    def test_the_decks_own_picture_is_no_pick(self):
        ov = {"all": {}, "decks": {"golden-era": {"wallpaper": "/old.png"}}}
        ov = self.pick(ov, {"id": "deck:golden-era", "kind": "picture", "file": str(self.pic)}, True)
        self.assertNotIn("wallpaper", ov["decks"].get("golden-era", {}))
        ov = self.pick(ov, {"id": "deck:golden-era", "kind": "picture", "file": str(self.pic)}, False)
        self.assertIn("wallpaper", ov["all"])          # for every Deck it is one: theirs would show instead

    def test_a_copy_of_a_deck_does_not_hide_its_picture(self):
        self.user_deck("hawk", {"name": "hawk", "title": "Hawk", "extends": "hellfire"})
        self.assertEqual(self.lib.find("hellfire")["title"], "Hellfire")
        env.write_if_changed(env.state_dir() / "longboard" / "current", "hawk\n")
        self.assertEqual(self.lib.find("hellfire")["title"], "Hawk")

    def test_sets(self):
        own = {"id": "deck:golden-era:continuation", "kind": "set", "mode": "continuation", "deck": "golden-era", "files": [str(self.pic)] * 3}
        ov = self.pick({"all": {}, "decks": {"golden-era": {"wallpapers": {"continuation": ["/x"]}}}}, own, True)
        self.assertEqual(ov["decks"]["golden-era"]["wallpapers"], {"mode": "continuation"})   # the deck's own list
        other = dict(own, id="deck:hellfire:variants", mode="variants", deck="hellfire")
        ov = self.pick({"all": {}, "decks": {}}, other, True)
        w = ov["decks"]["golden-era"]["wallpapers"]
        self.assertEqual((w["mode"], len(w["variants"])), ("variants", 3))

    def test_resolve_marks_your_picture(self):
        deckmod.write_overrides({"version": 1, "all": {}, "decks": {"golden-era": {"wallpaper": str(self.pic)}}})
        d = deckmod.resolve("golden-era")
        self.assertTrue(d["_resolved"]["wallpaper_pick"])
        self.assertFalse(deckmod.resolve("hellfire")["_resolved"]["wallpaper_pick"])


class Walls(Sandbox):
    def test_every_builtin_has_a_three_panel_set(self):
        for n in BUILTIN:
            d = deckmod.resolve(n)
            ws = d["wallpapers"]
            self.assertEqual(ws["mode"], "single", n)              # opt-in: single by default
            sets = [k for k in ("continuation", "variants") if ws.get(k)]
            self.assertIn(len(sets), (1, 2), n)                    # hellfire: the triptych + its acts
            for k in sets:
                self.assertEqual(len(ws[k]), 3, (n, k))
                self.assertEqual(ws[k][0], d["wallpaper"], (n, k))  # panel 1 = the deck's wallpaper
                self.assertTrue(all(os.path.isabs(p) for p in ws[k]), (n, k))
            self.assertEqual(ws["active"], [d["wallpaper"]], n)    # single mode: one image

    def test_mode_switch_and_rule(self):
        from longboard import walls
        env.overrides_file().parent.mkdir(parents=True, exist_ok=True)
        env.overrides_file().write_text(json.dumps({"version": 1, "all": {}, "decks": {"hellfire": {"wallpapers": {"mode": "variants"}}}}))
        d = deckmod.resolve("hellfire")
        self.assertEqual(len(d["wallpapers"]["active"]), 3)
        st = walls.build(d)
        self.assertEqual(st["mode"], "variants")
        c = st["cycle"]
        self.assertEqual([st["by_workspace"][str(k)] for k in (1, 2, 3, 4, 7)], [c[0], c[1], c[2], c[0], c[0]])
        self.assertIsNone(walls.panel_for(st, -98))
        self.assertIsNone(walls.panel_for(st, "special:x"))
        mons = [{"name": "eDP-1", "activeWorkspace": {"id": 2}}, {"name": "DVI-I-1", "activeWorkspace": {"id": 6}},
                {"name": "DVI-I-2", "activeWorkspace": {"id": -99}}]
        self.assertEqual(walls.desired(st, mons), {"eDP-1": c[1], "DVI-I-1": c[2]})
        st["rule"] = "first"
        self.assertEqual(walls.panel_for(st, 5), c[0])
        st["mode"] = "single"
        self.assertEqual(walls.desired(st, mons), {})

    def test_mode_without_set_falls_back_and_warns(self):
        self.user_deck("plain", {"extends": "golden-era", "wallpapers": {"mode": "variants"}})
        d = deckmod.resolve("plain")
        self.assertEqual(d["wallpapers"]["active"], [d["wallpaper"]])
        _e, w = deckmod.lint("plain")
        self.assertTrue(any("no such set" in x for x in w))

    def test_noctalia_multi_mode_freezes_the_wallpaper_palette(self):
        env.overrides_file().parent.mkdir(parents=True, exist_ok=True)
        env.overrides_file().write_text(json.dumps({"version": 1, "all": {}, "decks": {"golden-era": {"wallpapers": {"mode": "continuation"}}}}))
        d = deckmod.resolve("golden-era")
        want = noctalia.wanted(d)
        self.assertEqual(want["theme"], {"source": "custom", "custom_palette": "hyprbro-golden-era-frozen", "mode": "dark",
                                         "sync_color_scheme": False})
        self.assertEqual(want["wallpaper"]["transition"], ["fade"])
        self.assertEqual(want["wallpaper"]["transition_duration"], 300.0)
        single = noctalia.wanted(deckmod.resolve("hellfire"))
        self.assertNotIn("transition_duration", single.get("wallpaper", {}))


class StudioStage(Sandbox):
    def test_the_wallpapers_page_plays_two_pictures_and_two_panels(self):
        from longboard import wallcli
        for name, mode in (("golden-era", "single"), ("hellfire", "continuation")):
            deckmod.write_overrides({"decks": {name: {"wallpapers": {"mode": mode}}}})
            d = deckmod.resolve(name)
            said = wallcli.stage(d)
            now, after = said["pictures"]
            self.assertEqual(now["file"], str(d["wallpaper"]))
            self.assertNotEqual(now["file"], after["file"])
            self.assertEqual(len(said["panels"]), 2)
            for p in said["pictures"] + said["panels"]:
                self.assertTrue(Path(p["file"]).is_file() and p["width"] > 0 and p["height"] > 0, p)
            if mode != "single":
                self.assertEqual([p["file"] for p in said["panels"]], [str(p) for p in deckmod.wallpaper_set(d)[:2]])
            self.assertEqual((said["fill"], said["screens"]), ("crop", []))

    @with_shell_source
    def test_a_deck_that_names_no_transition_shows_the_ones_the_shell_uses(self):
        root = Path(__file__).resolve().parents[2]
        page = json.loads((root / "longboard/customize/wallpapers.json").read_text())
        shown = next(o for s in page["sections"] for o in s["options"] if o["key"] == "noctalia.wallpaper_transition")
        config = (root / "qoopa/src/config/config_types.h").read_text()
        used = re.search(r"WallpaperTransition> transitions = \{([^}]*)\}", config)[1]
        self.assertEqual(shown["inherited_choices"], [name.lower() for name in re.findall(r"::(\w+)", used)])

    @with_shell_source
    def test_its_shader_is_the_shells(self):
        tool = Path(__file__).resolve().parents[1] / "tools/wallpaper-shader.py"
        out = subprocess.run([sys.executable, str(tool), "--check"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)


class Shades(Sandbox):
    def test_a_color_being_picked_reaches_every_part(self):
        from longboard import shades
        look = deckmod.resolve("golden-era", use_overrides=False)
        look["noctalia"] = {"palette": "deck"}
        look["palette"]["accent"] = "#12ab34"
        seen = shades.look(look)
        self.assertEqual([seen["windows"]["accent"], seen["bar"]["dark"]["accent"]], ["#12ab34"] * 2)
        self.assertEqual([len(seen["terminal"][k]) for k in ("normal", "bright")], [8, 8])

    @with_shell_source
    def test_built_in_palettes_are_current(self):
        tool = Path(__file__).resolve().parents[1] / "tools/color-plates.py"
        subprocess.run([sys.executable, "-B", tool, "--check"], check=True)


class Archive(Sandbox):
    def test_roundtrip(self):
        out = archive.export("hellfire", Path(self.tmp))
        self.assertTrue(out.name.endswith(".deck"))
        name, dest, _w = archive.import_(out, as_name="hellfire-copy")
        self.assertEqual(name, "hellfire-copy")
        d = deckmod.resolve("hellfire-copy")
        self.assertEqual(d["palette"], deckmod.resolve("hellfire", use_overrides=False)["palette"])
        self.assertEqual(d["_resolved"]["chain"], ["hellfire-copy"])         # flattened
        if Path(deckmod.resolve("hellfire")["wallpaper"]).is_file():
            self.assertTrue(Path(d["wallpaper"]).is_file())
            self.assertEqual(Path(d["wallpaper"]).parent, dest)
        panels = d["wallpapers"]["continuation"]          # Infinite and Variations travel with it, not this home's paths
        self.assertEqual((len(panels), {Path(p).parent for p in panels}), (3, {dest}))
        self.assertTrue(all(Path(p).is_file() for p in panels + d["wallpapers"]["variants"]))
        with self.assertRaises(archive.ImportError_):
            archive.import_(out, as_name="hellfire-copy")                     # exists
        archive.import_(out, as_name="hellfire-copy", force=True)

    def test_import_never_takes_the_place_of_our_deck(self):
        out = archive.export("hellfire", Path(self.tmp))
        with self.assertRaisesRegex(archive.ImportError_, "Hellfire is a BrOS Deck"):
            archive.import_(out)
        self.assertEqual(deckmod.find("hellfire")[2], "builtin")

    def test_new_deck_never_takes_the_name_of_ours(self):
        from longboard import cli
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["new", "hellfire"]), 1)
        self.assertIn("Hellfire is a BrOS Deck. Give yours another name.", err.getvalue())
        self.assertEqual(deckmod.find("hellfire")[2], "builtin")

    def evil(self, members):
        p = Path(self.tmp) / "evil.deck"
        with tarfile.open(p, "w:gz") as tf:
            for name, data, kind in members:
                ti = tarfile.TarInfo(name)
                if kind == "sym":
                    ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
                    tf.addfile(ti)
                else:
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))
        return p

    def test_rejects_hostile_archives(self):
        ok = json.dumps({"name": "x", "palette": {"accent": "#ffffff"}}).encode()
        cases = [
            [("../x/deck.json", ok, "f")],
            [("/abs/deck.json", ok, "f")],
            [("x/deck.json", ok, "f"), ("x/run.sh", b"rm -rf ~", "f")],
            [("x/deck.json", ok, "f"), ("x/wallpaper.jpg", b"", "sym")],
            [("x/deck.json", ok, "f"), ("y/deck.json", ok, "f")],
            [("x/deck.json", json.dumps({"name": "x", "wallpaper": "../../.bashrc"}).encode(), "f")],
            [("x/deck.json", json.dumps({"name": "x", "palette": {"accent": "pink"}}).encode(), "f")],
            [("x/deck.json", ok, "f"), ("x/MANIFEST.json", json.dumps({"format": "hyprbro-deck", "files": {"deck.json": "0" * 64}}).encode(), "f")],
        ]
        for i, c in enumerate(cases):
            with self.assertRaises(archive.ImportError_, msg=str(i)):
                archive.import_(self.evil(c))
        self.assertFalse((env.user_decks_dir() / "x").exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)

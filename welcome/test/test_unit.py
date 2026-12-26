"""Welcome unit tests. Run by test/run.sh inside an `env -i` sandbox (HOME and all XDG dirs in a temp dir, HYPRBRO_ROOT
= a test root, WELCOME_BRO = test/fakebro.py, which runs the real LongBoard for deck/wallpaper commands).

    tools/testguard run python3 -I welcome/test/test_unit.py
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import tempfile
import threading
import runpy
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
# The direct guarded entry point needs the same installed pages, ride, and
# recording owners as run.sh. Never run setter tests against the real owners.
if __name__ == "__main__" and not os.environ.get("WELCOME_BRO"):
    with tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_SANDBOX"]) as world:
        script = """
            set -e
            source "$1/world.sh"
            world_setup "$2"
            shift 2
            wenv HYPRBRO_NO_LIVE=1 python3 -IB "$TR/welcome/test/test_unit.py" "$@"
        """
        sys.exit(subprocess.call(["bash", "-c", script, "unit", str(HERE), world, *sys.argv[1:]]))

sys.path.insert(0, str(HERE.parent / "lib"))

from welcome import apps, check, customize, env, from_windows, journal, model, owned, picks, runner, serve, state  # noqa: E402

HOME = Path(os.environ["HOME"])


def overrides():
    return env.read_json(env.overrides_file(), {}) or {}


def norm(o):
    """Overrides by meaning: LongBoard may leave an empty skeleton ({"version": 1, "all": {}, "decks": {}})."""
    return json.dumps({k: v for k, v in journal.flatten(o).items() if k != ("version",)}, sort_keys=True, default=str)


def deck_get(key):
    return model._dig(model.deck(), key)


def reset_world():
    for p in (env.overrides_file(), env.shelf_file(), HOME / ".local/state/fakebro.json", HOME / ".local/state/fakebro.log"):
        Path(p).unlink(missing_ok=True)
    shutil.rmtree(env.wstate(), ignore_errors=True)
    r = runner.run(["bro", "deck", "ride", "golden-era", "--no-hooks"])
    assert r.ok, r.err


class Launcher(unittest.TestCase):
    def test_teach_only_live_launcher(self):
        row = dict(slot="launcher.open", effective="ALT + F3", live=True)
        with patch.object(env, "live_allowed", return_value=True), patch.object(runner, "run") as run:
            for disabled, expected in ((False, "ALT + F3"), (True, "")):
                row["disabled"] = disabled
                run.return_value = runner.Result(0, json.dumps({"binds": [row]}), "")
                self.assertEqual(runner.launcher_key(), expected)
            run.return_value = runner.Result(0, "unavailable", "")
            self.assertEqual(runner.launcher_key(), "")


class Drift(unittest.TestCase):
    """Every option maps to a real command, page choice, deck key, LongBoard mapping and pick (bro welcome check)."""

    def test_model_has_no_drift(self):
        probs = check.validate_model() + check.apps_problems() + check.contribution_problems()
        self.assertEqual(probs, [], "\n".join(probs))

    def test_customize_sources_before_and_after_install(self):
        with patch.object(model, "_PAGES", None):
            with patch.object(env, "data_home", return_value=HOME / "empty-first-run-data"):
                problems = check.validate_model()
                self.assertEqual(problems, [], "\n".join(problems))
                self.assertEqual(model.pages()["fit"][1], env.ROOT / "fit/customize/fit.json")
                page, source = model.pages()["welcome"]
                for section in page["sections"]:
                    for option in section["options"]:
                        for choice in option["choices"]:
                            image = choice["preview"]["image"]
                            self.assertTrue(customize.resolve_image(image, source.parent, "welcome"), image)
            installed = env.data_home() / "hyprbro/customize/fit.json"
            self.assertEqual(model.pages(reload=True)["fit"][1], installed)

    def test_waiting_options_are_listed(self):
        w = check.waiting()
        self.assertFalse(any("zone set" in x for x in w), w)

    def test_drift_is_caught(self):
        data = model.chapters()
        bad = json.loads(json.dumps(data))
        ch = next(c for c in bad["chapters"] if c["id"] == "glass")
        ch["options"][1]["preview"]["hypr"] = "decoration.inactive_opacity"      # wrong Hyprland option
        ch2 = next(c for c in bad["chapters"] if c["id"] == "cube")
        ch2["options"][2]["only"] = ["sideways"]                                  # flick: not a page choice
        orig = model.chapters
        model.chapters = lambda: bad
        try:
            probs = check.validate_model()
        finally:
            model.chapters = orig
        self.assertTrue(any("preview targets" in p for p in probs), probs)
        self.assertTrue(any("only lists 'sideways'" in p for p in probs), probs)

    def test_argv_validation(self):
        self.assertEqual(check.validate_argv(["bro", "deck", "set", "window.border", "2", "--all"], "t"), [])
        self.assertTrue(check.validate_argv(["bro", "deck", "sett", "x"], "t"))
        self.assertTrue(check.validate_argv(["bro", "fit", "cursors", "--wobbly"], "t"))
        self.assertEqual(check.validate_argv(["bro", "zone", "set", "ac.idle", "300"], "t"), [])
        self.assertEqual(check.validate_argv(["bro", "shelf", "profile", "hud"], "t"), [])    # alias shelf -> bar

    def test_preview_lua(self):
        self.assertEqual(model.preview_lua("glass", "opacity_active", 0.85),
                         "hl.config({ decoration = { active_opacity = 0.850 } })")
        self.assertEqual(model.preview_lua("borders", "width", 3), "hl.config({ general = { border_size = 3 } })")
        self.assertIsNone(model.preview_lua("borders", "turn", 8))

    def test_values_outside_the_offer_are_refused(self):
        with self.assertRaises(ValueError):
            model.set_commands("borders", "width", 9)
        with self.assertRaises(ValueError):
            model.set_commands("glass", "opacity_active", 0.2)


class Commands(unittest.TestCase):
    def test_effect_picks_round_trip_through_current_owner_pools(self):
        reset_world()
        self.addCleanup(reset_world)
        bro = str(env.ROOT / "bin" / "bro")
        for option, effect, mix in (("open", "portal", ["stardust", "liquid", "portal"]),
                                    ("close", "scatter", ["burn", "scatter"])):
            with self.subTest(option=option), patch.dict(os.environ, WELCOME_BRO=bro):
                for selection, expected in ((effect, [effect]), ("shuffle", mix), ("none", [])):
                    _, commands, _ = model.set_commands("effects", option, selection)
                    if selection == effect:
                        self.assertEqual(commands, [["bro", "fx", "set", option, "only", effect]])
                    for command in commands:
                        result = runner.run(command)
                        self.assertTrue(result.ok, result.err)
                    result = runner.run(["bro", "fx", "get", option + "_pool"])
                    self.assertEqual(json.loads(result.out), expected)
                    chapter = model.resolve_chapter("effects", {})
                    row = next(o for o in chapter["options"] if o["id"] == option)
                    self.assertEqual(row["current"], selection)
                    for tile in row["choices"]:
                        self.assertTrue(tile["label"])
                        for field in ("image", "anim"):
                            if tile.get(field):
                                self.assertTrue(Path(tile[field]).is_file(), tile[field])
                        if tile["value"].startswith("glitch"):
                            self.assertTrue(tile["opt_in"])

    def test_effect_media_in_source_only_install(self):
        # The same choice must work with an excluded preview and with an installed one.
        data = model.chapters()
        option = next(o for o in model.chapter("effects", data)["options"] if o["id"] == "open")
        with tempfile.TemporaryDirectory() as folder:
            still = Path(folder) / "fixture.jpg"
            anim = Path(folder) / "fixture.webp"
            option["choices"] = [{"value": "portal", "label": "Portal", "image": str(still)}]
            option["anims"]["portal"] = str(anim)

            def portal():
                row = next(o for o in model.resolve_chapter("effects", {}, data)["options"] if o["id"] == "open")
                return next(c for c in row["choices"] if c["value"] == "portal")

            missing = portal()
            self.assertTrue(missing["label"])
            self.assertNotIn("image", missing)
            self.assertNotIn("anim", missing)
            still.touch()
            anim.touch()
            found = portal()
            self.assertEqual((found["image"], found["anim"]), (str(still), str(anim)))

    def test_set_commands_shapes(self):
        k, cmds, _ = model.set_commands("glass", "opacity_active", 0.85)
        self.assertEqual((k, cmds), ("deck", [["bro", "deck", "set", "window.opacity_active", "0.85"]]))
        k, cmds, _ = model.set_commands("glass", "frost", "soft")
        self.assertEqual(cmds[-1][-1], "2")                      # the last one applies (no --no-apply)
        self.assertTrue(all(c[-1] == "--no-apply" for c in cmds[:-1]))
        k, cmds, _ = model.set_commands("cube", "wrap", True)
        self.assertEqual(cmds, [["bro", "deck", "set", "kickflip.wrap", "true", "--all"]])
        k, cmds, _ = model.set_commands("plasma", "enabled", False)
        self.assertEqual((k, cmds), ("deck", [["bro", "deck", "set", "plasma.enabled", "false", "--all"]]))
        k, cmds, _ = model.set_commands("bar", "profile", "hud")
        self.assertEqual((k, cmds), ("shelf", [["bro", "shelf", "set", "profile", '"hud"']]))
        k, cmds, _ = model.set_commands("lock", "background", "prism")
        self.assertEqual(cmds, [["bro", "lock", "set", "background", "prism"]])
        k, cmds, _ = model.set_commands("cursor", "stance", "goofy")
        self.assertEqual(cmds, [["bro", "cursor", "stance", "goofy"]])
        k, cmds, extra = model.set_commands("power", "keep_fire", True)
        self.assertEqual((k, cmds), ("value", [["bro", "send", "keep", "drip"]]))
        self.assertIn("setter", extra)
        k, cmds, _ = model.set_commands("hello", "guide", "plain")
        self.assertEqual(k, "local")
        k, cmds, _ = model.set_commands("deck", "deck", "hellfire")
        self.assertEqual((k, cmds), ("deck-name", [["bro", "deck", "ride", "hellfire"]]))

    def test_try_commands(self):
        self.assertEqual(model.try_command("lock", "background", "prism"), ["bro", "lock", "preview", "--background", "prism"])
        self.assertEqual(model.try_command("saver", "saver", "plasma"), ["bro", "zone", "preview", "plasma"])
        self.assertEqual(model.try_command("wallpaper", "picture", "bros:mikes-shot"), ["bro", "wallpaper", "try", "bros:mikes-shot"])


class Journal(unittest.TestCase):
    def test_restore_commands_leaf_diff(self):
        before = {"version": 1, "all": {}, "decks": {"golden-era": {"window": {"rounding": 9}}}}
        after = {"version": 1, "all": {"kickflip": {"wrap": True}},
                 "decks": {"golden-era": {"window": {"rounding": 9, "opacity_active": 0.85}}}}
        cmds = journal.restore_commands("deck", before, after, after)
        self.assertIn(["bro", "deck", "unset", "kickflip.wrap", "--all", "--no-apply"], cmds)
        self.assertIn(["bro", "deck", "unset", "window.opacity_active", "--deck", "golden-era", "--no-apply"], cmds)
        self.assertEqual(len(cmds), 2)

    def test_restore_skips_leaves_changed_since(self):
        before = {"all": {"cursor": {"size": 48}}}
        after = {"all": {"cursor": {"size": 64}}}
        now = {"all": {"cursor": {"size": 72}}}                    # someone changed it after this chapter
        self.assertEqual(journal.restore_commands("deck", before, after, now), [])
        self.assertEqual(journal.restore_commands("deck", before, after, after),
                         [["bro", "deck", "set", "cursor.size", "48", "--all", "--no-apply"]])

    def test_shelf_restore(self):
        self.assertEqual(journal.restore_commands("shelf", {}, {"profile": "hud"}, {"profile": "hud"}),
                         [["bro", "shelf", "unset", "profile"]])
        self.assertEqual(journal.restore_commands("shelf", {"profile": "island"}, {"profile": "hud"}, {"profile": "hud"}),
                         [["bro", "shelf", "set", "profile", '"island"']])


class EndToEnd(unittest.TestCase):
    """The engine against the real LongBoard (sandbox HOME) and the stand-ins: apply, then put back."""

    def setUp(self):
        reset_world()
        self.eng = serve.Engine()

    def test_glass_apply_and_undo(self):
        base = norm(overrides())
        self.eng.do_set({"chapter": "glass", "option": "opacity_active", "value": 0.85})
        self.assertAlmostEqual(deck_get("window.opacity_active"), 0.85)
        self.eng.do_set({"chapter": "glass", "option": "frost", "value": "heavy"})
        self.assertEqual(deck_get("window.blur_passes"), 5)
        r = self.eng.do_undo_chapter({"chapter": "glass"})
        self.assertEqual(r["problems"], [])
        self.assertEqual(norm(overrides()), base)
        self.assertAlmostEqual(deck_get("window.opacity_active"), 0.7)

    def test_undo_leaves_a_later_hand_edit_alone(self):
        self.eng.do_set({"chapter": "borders", "option": "width", "value": 3})
        runner.run(["bro", "deck", "set", "window.border", "4"])          # the user changes it by hand afterwards
        self.eng.do_undo_chapter({"chapter": "borders"})
        self.assertEqual(deck_get("window.border"), 4)

    def test_shelf_send_cube_and_undo_all(self):
        base_o = norm(overrides())
        self.eng.do_set({"chapter": "bar", "option": "profile", "value": "hud"})
        self.assertEqual(env.read_json(env.shelf_file(), {}).get("profile"), "hud")
        self.eng.do_set({"chapter": "power", "option": "keep_fire", "value": True})
        self.eng.do_set({"chapter": "cube", "option": "wrap", "value": True})
        self.assertIs(overrides()["all"]["kickflip"]["wrap"], True)
        self.eng.do_set({"chapter": "deck", "option": "deck", "value": "hellfire"})
        self.assertEqual(journal.current_deck(), "hellfire")
        r = self.eng.do_undo_all({})
        self.assertEqual(r["problems"], [], r)
        self.assertEqual(journal.current_deck(), "golden-era")
        self.assertEqual(norm(overrides()), base_o)
        self.assertNotIn("profile", env.read_json(env.shelf_file(), {}))
        fb = json.loads((HOME / ".local/state/fakebro.json").read_text())
        self.assertEqual(fb["send"]["chill.keep"], [])

    def test_ride_it_like_mike_then_put_it_all_back(self):
        base_o = norm(overrides())
        res = self.eng.do_picks_apply({})
        self.assertIn("cube.wrap", res["applied"])
        self.assertIs(overrides()["all"]["kickflip"]["wrap"], True)
        self.assertEqual(res["problems"], [], res)
        self.eng.do_undo_all({})
        self.assertEqual(norm(overrides()), base_o)

    def test_failed_owner_command_is_reported_not_journaled_as_done(self):
        os.environ["FAKEBRO_FAIL"] = "lock"
        try:
            with self.assertRaises(RuntimeError):
                self.eng._apply("lock", "crt", "full")
        finally:
            os.environ.pop("FAKEBRO_FAIL")

    def test_resolve_every_chapter(self):
        st = state.load()
        for ch in model.chapters()["chapters"]:
            r = model.resolve_chapter(ch["id"], st)
            for o in r["options"]:
                if o["type"] != "action" and o["available"] and o["choices"] and o["current"] is not None and ch["id"] not in ("wallpaper",):
                    vals = [c["value"] for c in o["choices"]]
                    if o["type"] != "toggle":
                        self.assertTrue(any(model._eq(o["current"], v) for v in vals) or o.get("text"),
                                        f"{ch['id']}.{o['id']}: current {o['current']!r} not among {vals}")


class Resume(unittest.TestCase):
    def setUp(self):
        reset_world()

    def test_studio_preferences_match_the_tour(self):
        page, _ = model.pages()["welcome"]
        options = {o["key"]: o for sec in page["sections"] for o in sec["options"]}
        hello = {o["id"]: o for o in model.chapter("hello")["options"]}
        self.assertEqual(set(options), set(state.PREFERENCES))
        for key, values in state.PREFERENCES.items():
            with self.subTest(key=key):
                choices = options[key]["choices"]
                self.assertEqual([c["value"] for c in choices], list(values))
                self.assertEqual([c["value"] for c in hello[key]["choices"]], list(values))
                for choice in choices:
                    for media in choice["preview"].values():
                        self.assertTrue(customize.expand_path(media).is_file(), media)

    def test_external_preferences_preserve_live_progress(self):
        owner = str(env.WELCOME_DIR / "bin" / "bro-welcome")
        def command(*args):
            return subprocess.run([owner, *args], capture_output=True, text=True, check=True).stdout.strip()

        prefs = env.wstate().parent / "installer-test.json"
        env.write_json(prefs, {"text_size": "big", "motion": "less"})
        self.addCleanup(prefs.unlink)
        with patch.dict(os.environ, WELCOME_INSTALLER_PREFS=str(prefs)):
            self.assertEqual(json.loads(command("get")), {"guide": "lilbro", "route": "quick",
                                                          "text_size": "big", "motion": "less"})
            engine = serve.Engine()
            command("set", "guide", "plain")
            self.assertFalse(state.exists())
            self.assertTrue(state.should_autostart())
            engine.st.update(chapter="deck", finished="yesterday", auto_opened="once",
                             local={"answer": 7}, chapters={"glass": "done"})
            engine.op_move({"step": "panic"})
            before = state.path().read_bytes()
            processes = [subprocess.Popen([owner, "set", k, v]) for k, v in
                         (("route", "quick"), ("text_size", "normal"), ("motion", "full"))]
            self.assertEqual([p.wait() for p in processes], [0, 0, 0])
            self.assertEqual(state.path().read_bytes(), before)
            self.assertFalse((env.wstate() / "request.json").exists())
            with self.assertRaises(subprocess.CalledProcessError):
                command("set", "motion", "desktop")
            engine.op_move({"step": "swipe"})
            self.assertEqual(json.loads(command("get")), {"guide": "plain", "route": "quick",
                                                          "text_size": "normal", "motion": "full"})
            engine.op_local({"key": "route", "value": "skip"})
            self.assertEqual(command("get", "route"), "skip")
            command("unset", "route")
            self.assertEqual(command("get", "route"), "quick")
            command("unset")
            resumed = serve.Engine().st
            self.assertEqual({k: resumed[k] for k in state.PREFERENCES}, json.loads(command("get")))
            self.assertEqual((resumed["guide"], resumed["motion"], resumed["text_size"]), ("lilbro", "less", "big"))
            self.assertEqual((resumed["chapter"], resumed["finished"], resumed["auto_opened"], resumed["local"],
                              resumed["chapters"]), ("deck", "yesterday", "once", {"answer": 7}, {"glass": "done"}))
            self.assertFalse(state.should_autostart())
            self.assertEqual(resumed["launches"], 0)

    def test_motion_refreshes_only_installed_drip_after_persistence(self):
        owner = str(env.WELCOME_DIR / "bin" / "bro-welcome")
        fragment = env.config_home() / "hypr/hyprbro/60-drip.lua"
        registered = env.hb_state() / "installed/drip"
        before_deck = env.deck_file().read_bytes()
        engine = serve.Engine()

        def change(value):
            engine.op_local({"key": "motion", "value": value})

        with patch.dict(os.environ, HYPRBRO_NO_LIVE="1", HYPRBRO_MOTION=""):
            change("less")
            self.assertFalse(fragment.exists())
            registered.touch()
            self.addCleanup(registered.unlink)
            self.addCleanup(fragment.unlink, missing_ok=True)
            change("full")
            self.assertIn("less_motion = false", fragment.read_text())
            progress = state.path().read_bytes()
            subprocess.run([owner, "set", "motion", "less"], check=True)
            self.assertIn("less_motion = true", fragment.read_text())
            self.assertEqual(state.path().read_bytes(), progress)
            pref_file = env.wstate() / "preferences.json"
            stamp = pref_file.stat().st_mtime_ns
            with patch.object(state, "_refresh_drip") as refresh:
                change("less")  # the open tour catches up to Studio
                change("less")
                refresh.assert_not_called()
            self.assertEqual(pref_file.stat().st_mtime_ns, stamp)
            with patch.dict(os.environ, HYPRBRO_MOTION="less"):
                subprocess.run([owner, "unset", "motion"], check=True)
            self.assertIn("less_motion = true", fragment.read_text())
            self.assertEqual(state.load()["motion"], "full")
            with patch.object(state, "_refresh_drip", side_effect=OSError("refresh failed")):
                with self.assertRaisesRegex(OSError, "refresh failed"):
                    change("less")
            self.assertEqual(state.load()["motion"], "full")
            change("less")
            subprocess.run([owner, "unset"], check=True)
            self.assertIn("less_motion = false", fragment.read_text())
            self.assertEqual(env.deck_file().read_bytes(), before_deck)

    def test_motion_reaches_a_floppy_pointer_only(self):
        deck = json.loads(env.deck_file().read_text())
        with tempfile.TemporaryDirectory() as folder:
            root, home = Path(folder) / "root", Path(folder) / "deck.json"
            command = root / "fit/lib/cursorcli"
            command.parent.mkdir(parents=True)
            command.write_text('#!/bin/sh\necho "$@" >>"$HYPRBRO_ROOT/asked"\n')
            command.chmod(0o755)
            with patch.object(env, "ROOT", root), patch.object(env, "deck_file", lambda: home):
                for cursor in ({"pointer": "hand"}, {"floppy": False}, {"floppy": True}):
                    home.write_text(json.dumps(deck | {"cursor": cursor}))
                    state._refresh_pointer()
                    self.assertEqual((root / "asked").exists(), cursor.get("floppy") is True, cursor)
            self.assertEqual((root / "asked").read_text(), "apply\n")

    def test_switch_and_continue(self):
        e = serve.Engine()
        self.assertEqual(e.st["route"], "quick")
        route = e.op_chapter({"chapter": "hello"})["chapter"]["options"][0]
        for name in ("quick", "full"):
            self.assertEqual(route["paths"][name], e.data["routes"][name][1:-1])
        for cid in e.data["routes"]["quick"][:-1]:
            e.op_goto({"chapter": cid})
            e.op_mark({"chapter": cid, "status": "done"})
        e.op_goto({"chapter": "done"})
        e.op_local({"key": "route", "value": "full"})
        extra = [c for c in e.data["routes"]["full"][1:-1]
                 if c not in e.data["routes"]["quick"] or c in e.st["quick_covered"]]
        self.assertIn("sound", extra)
        self.assertNotIn("deck", extra)
        for cid in extra:
            self.assertEqual(state.next_stop(e.st, e.data), cid)
            e.op_goto({"chapter": cid})
            e.op_mark({"chapter": cid, "status": "done"})
        self.assertEqual(state.next_stop(e.st, e.data), "done")

    def test_quick_limits_and_more_here(self):
        e = serve.Engine()
        route = e.op_chapter({"chapter": "hello"})["chapter"]["options"][0]
        quick = route["paths"]["quick"]
        self.assertTrue(6 <= len(quick) <= 9)
        self.assertNotIn("moves", quick)
        self.assertTrue({"deck", "wallpaper", "motion", "cursor", "lock"} <= set(quick))
        for cid in quick:
            ids = state.quick_options(e.data, cid)
            self.assertTrue(1 <= len(ids) <= 2, cid)
            self.assertEqual(set(ids), set(e.data["quick_options"][cid]))
        self.assertLessEqual(2 + len(quick) + route["counts"]["quick"], 30)
        e.op_goto({"chapter": "glass"})
        def options(more=False):
            return [o["id"] for o in e.op_chapter({"chapter": "glass", "more": more})["chapter"]["options"]]
        self.assertEqual(options(), ["preset", "frost"])
        all_options = ["preset", "opacity_active", "opacity_inactive", "frost"]
        self.assertEqual(options(True), all_options)
        e.do_set({"chapter": "glass", "option": "opacity_active", "value": 0.85})
        e.op_mark({"chapter": "glass", "status": "done"})
        e.op_goto({"chapter": "done"})
        e.op_local({"key": "route", "value": "full"})
        e = serve.Engine()
        self.assertEqual(options(), ["opacity_inactive"])
        self.assertEqual(state.progress(e.st, e.data)["status"]["glass"], "todo")
        e.op_mark({"chapter": "glass", "status": "done"})
        self.assertEqual(options(), all_options)

    def test_old_full_save_and_switch_in_place(self):
        for saved in ({"route": "full"}, {}):
            state.save(dict(state.fresh(), chapter="borders", chapters={"borders": "seen"}) | saved)
            if not saved:
                st = state.load()
                del st["route"]
                state.save(st)
            e = serve.Engine()
            self.assertEqual(e.st["route"], "full")
            self.assertEqual(state.resume_at(e.st, e.data), "borders")
        e.op_local({"key": "route", "value": "quick"})
        self.assertEqual(state.resume_at(state.load(), e.data), "borders")
        self.assertEqual(state.next_stop(e.st, e.data), "motion")
        e.op_local({"key": "route", "value": "full"})
        self.assertEqual(state.next_stop(e.st, e.data), "motion")

    def test_resume_route_and_marks(self):
        data = model.chapters()
        st = state.fresh()
        st["route"] = "full"
        self.assertEqual(state.resume_at(st, data), "hello")
        for c in ("hello", "apps", "deck", "sound", "wallpaper"):
            state.mark(st, c, "done")
        st["chapter"] = "wallpaper"
        self.assertEqual(state.resume_at(st, data), "glass")
        state.mark(st, "glass", "skipped")
        self.assertEqual(state.resume_at(st, data), "borders")
        state.mark(st, "deck", "skipped")                 # done stays done
        self.assertEqual(st["chapters"]["deck"], "done")
        st["route"] = "quick"
        self.assertEqual(state.route_ids(st, data)[:5], ["hello", "deck", "sound", "wallpaper", "glass"])
        self.assertEqual(state.resume_at(st, data), "motion")

    def test_state_survives_a_restart_of_the_engine(self):
        e = serve.Engine()
        e.op_goto({"chapter": "cube"})
        e.op_mark({"chapter": "deck", "status": "done"})
        e.op_local({"key": "guide", "value": "plain"})
        e2 = serve.Engine()
        self.assertEqual(e2.st["chapter"], "cube")
        self.assertEqual(e2.st["guide"], "plain")
        self.assertEqual(state.resume_at(e2.st, e2.data), "cube")

    def _open(self, *args, extra=None):
        envv = dict(os.environ)
        envv.update(extra or {})
        envv.pop("WAYLAND_DISPLAY", None)
        envv["WAYLAND_DISPLAY"] = "wayland-test-none"
        envv["PATH"] = "/nonexistent"                    # no qs: --first-login must decide before that matters
        return subprocess.run([sys.executable, "-I", str(HERE.parent / "lib/welcome/__main__.py"), *args],
                              capture_output=True, text=True, env=envv, stdin=subprocess.DEVNULL)

    def test_first_login_rules(self):
        """Open once on first login, with the skip-next-time control selected."""
        # bailed: nothing, and nothing recorded (it tries again at the next login)
        (env.hb_state()).mkdir(parents=True, exist_ok=True)
        (env.hb_state() / "bailed").write_text("")
        self._open("--first-login")
        self.assertFalse(state.exists())
        (env.hb_state() / "bailed").unlink()
        # the first login, on any machine (no install marker involved): it opens, recorded before anything shows
        self.assertTrue(state.should_autostart())
        r = self._open("--first-login")
        self.assertTrue(state.exists(), r.stdout + r.stderr)
        st = state.load()
        self.assertTrue(st["auto_opened"])
        self.assertFalse(st["show_again"])                    # the box starts checked
        n = st["launches"]
        # closed without touching the box: never again by itself
        self._open("--first-login")
        self.assertEqual(state.load()["launches"], n)
        # unchecked: back at every login
        subprocess.run([sys.executable, "-I", str(HERE.parent / "lib/welcome/__main__.py"), "autostart", "on"], check=True,
                       capture_output=True)
        self._open("--first-login")
        self._open("--first-login")
        self.assertEqual(state.load()["launches"], n + 2)
        # checked again (the box, or `bro welcome autostart off`)
        e = serve.Engine()
        e.op_local({"key": "dont_show_again", "value": True})
        self._open("--first-login")
        self.assertEqual(state.load()["launches"], n + 2)
        self.assertTrue(e.op_state({})["state"]["dont_show_again"])

    def test_manual_open_first_still_gets_the_one_auto_open(self):
        self._open("--chapter", "deck")                       # Open a chapter manually before the automatic launch
        self.assertTrue(state.should_autostart())
        self._open("--first-login")
        self.assertFalse(state.should_autostart())

    def test_installer_preferences_seed_a_fresh_state(self):
        f = HOME / "prefs.json"
        f.write_text('{"text_size": "big", "motion": "less"}')
        os.environ["WELCOME_INSTALLER_PREFS"] = str(f)
        try:
            st = state.fresh()
        finally:
            os.environ.pop("WELCOME_INSTALLER_PREFS")
        self.assertEqual((st["text_size"], st["motion"]), ("big", "less"))
        self.assertEqual(state.fresh()["text_size"], "normal")

    def test_panic_lesson_survives_bail(self):
        env.wstate().mkdir(parents=True, exist_ok=True)
        (env.wstate() / "lesson-panic-done").write_text("")
        self._open("--chapter", "moves")
        self.assertEqual(state.load()["moves"].get("panic"), "done")
        self.assertFalse((env.wstate() / "lesson-panic-done").exists())


class WordCraft(unittest.TestCase):
    def test_shortcut(self):
        self.enterContext(patch.object(shutil, "which", return_value=None))
        self.enterContext(patch.object(apps, "backend_name", return_value="real"))
        queue = self.enterContext(patch.object(apps, "_aq"))
        offer = self.enterContext(patch.object(apps, "_offer_wordcraft"))
        pad = self.enterContext(patch.object(os, "execlp"))
        launch = self.enterContext(patch.object(os, "execl", side_effect=SystemExit))
        queue.return_value = {}
        apps.open_wordcraft()
        pad.assert_called_once_with("bro", "bro", "pad")
        offer.assert_not_called()
        available = {"wordcraft": {"where": "stick"}}
        queue.return_value = available
        offer.return_value = None
        apps.open_wordcraft()
        queue.assert_called_with("catalog")
        self.assertEqual(pad.call_count, 1)
        offer.return_value = 1
        queue.side_effect = [available, {"items": {"wordcraft": {"state": "done"}}}]
        with self.assertRaises(SystemExit):
            apps.open_wordcraft()
        queue.assert_called_with("queue", "wordcraft")
        self.assertEqual(launch.call_args.args[0], HOME / ".local/bin/wordcraft")
        with patch.object(shutil, "which", return_value="/bin/wordcraft"), self.assertRaises(SystemExit):
            apps.open_wordcraft()
        launch.assert_called_with("/bin/wordcraft", "/bin/wordcraft")


class Apps(unittest.TestCase):
    def setUp(self):
        reset_world()

    def test_catalog_and_stub_queue(self):
        self.enterContext(patch.dict(os.environ, {"WELCOME_APPS_BACKEND": "stub"}))
        cat = apps.catalog()
        ids = [it["id"] for b in cat["bundles"] for it in b["items"]]
        self.assertIn("steam", ids)
        self.assertTrue(any(it.get("pick") for b in cat["bundles"] for it in b["items"]))
        self.assertNotIn("firefox", ids)
        self.assertNotIn("flathub", ids)
        st = apps.queue(["steam"])
        self.assertEqual(list(st["items"]), ["steam"])
        self.assertTrue(st["demo"])
        with self.assertRaises(ValueError):
            apps.queue(["not-an-app"])
        apps.STUB_MBPS = 1e6
        apps.STUB_INSTALL_S = 0.01
        time.sleep(0.1)
        self.assertEqual(apps.status()["done"], 1)


class FromWindows(unittest.TestCase):
    """The apps setup found in Windows, added through a stand-in for bro-apps."""

    def setUp(self):
        reset_world()
        self.enterContext(patch.dict(os.environ, {"WELCOME_APPS_BACKEND": "stub"}))
        self.tree = HOME / "tree"
        self.addCleanup(shutil.rmtree, self.tree, True)
        (self.tree / "apps/bin").mkdir(parents=True, exist_ok=True)
        self.list = env.hb_config() / "from-windows.json"
        self.list.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(self.list.unlink, True)

    def had(self, *names):
        self.list.write_text(json.dumps({"version": 1, "apps": names}))

    def stand_in(self, body):
        tool = self.tree / "apps/bin/bro-apps"
        tool.write_text("#!/bin/bash\n" + body)
        tool.chmod(0o755)

    def test_nothing_to_offer_without_windows(self):
        self.assertNotIn("from-windows", [b["id"] for b in apps.catalog()["bundles"]])
        self.had("no-such-app", "../etc")
        self.assertNotIn("from-windows", [b["id"] for b in apps.catalog()["bundles"]])
        self.assertEqual(apps.status()["items"], {})

    def test_known_ones_come_first_and_chosen(self):
        self.had("spotify", "discord", "no-such-app")
        first = apps.catalog()["bundles"][0]
        self.assertEqual([(it["id"], it["chosen"], it["installed"]) for it in first["items"]], [("discord", True, False), ("spotify", True, False)])
        (env.data_home() / "flatpak/app/com.spotify.Client").mkdir(parents=True)
        self.addCleanup(shutil.rmtree, env.data_home() / "flatpak")
        self.assertTrue(apps.catalog()["bundles"][0]["items"][1]["installed"])

    def test_they_install_one_after_another(self):
        self.had("discord", "spotify")
        log = self.tree / "calls"
        self.stand_in(f'''echo "$*" >>{log}
[[ $* == *spotify* ]] && {{ echo '{{"message": "There is no room.", "error": true}}'; exit 1; }}
echo '{{"message": "", "percent": 40}}'; sleep .3''')
        with patch.object(env, "ROOT", self.tree):
            for app in ("discord", "spotify"):
                from_windows._update(app)
            ready, started = os.pipe()
            os.close(ready)
            from_windows.work(started)
        self.assertEqual(log.read_text().splitlines(), ["add --json -- com.discordapp.Discord", "add --json -- com.spotify.Client"])
        st = apps.status()
        self.assertEqual((st["items"]["discord"]["state"], st["items"]["spotify"]["state"], st["items"]["spotify"]["why"]),
                         ("done", "failed", "There is no room."))
        self.assertEqual((st["total"], st["done"]), (2, 1))

    def test_one_left_halfway_can_be_chosen_again(self):
        self.had("discord")
        from_windows._update("discord", state="downloading", progress=.4)
        self.assertEqual(apps.status()["items"]["discord"]["state"], "failed")
        with from_windows._lock("work"):
            self.assertEqual(apps.status()["items"]["discord"]["state"], "downloading")

    def test_queue_returns_with_the_worker_running(self):
        self.had("discord")
        with patch.object(from_windows.subprocess, "Popen") as started:
            state = apps.queue(["discord"])
        self.assertEqual(started.call_count, 1)
        self.assertIn("discord", state["items"])
        with self.assertRaises(ValueError), patch.object(from_windows, "queue") as asked:
            apps.queue(["discord", "firefox"])
        asked.assert_not_called()


class RealBackend(unittest.TestCase):
    """The installer's app-queue interface (installer/apps/app-queue), through a stand-in with the same shapes."""

    def setUp(self):
        reset_world()
        self.aq = HOME / ".local/state/fake-aq"
        shutil.rmtree(self.aq, ignore_errors=True)
        os.environ["WELCOME_APP_QUEUE"] = str(HERE / "fake-app-queue.py")
        os.environ.pop("WELCOME_APPS_BACKEND", None)

    def tearDown(self):
        for k in ("WELCOME_APP_QUEUE", "FAKE_AQ_FAIL", "FAKE_AQ_STEAM"):
            os.environ.pop(k, None)
        (HOME / ".local/share/Steam/config/loginusers.vdf").unlink(missing_ok=True)

    def test_detected_and_merged(self):
        self.assertEqual(apps.backend_name(), "real")
        cat = apps.catalog()
        steam = next(it for b in cat["bundles"] for it in b["items"] if it["id"] == "steam")
        self.assertEqual((steam["where"], steam["installed"]), ("release", True))
        self.assertEqual(cat["backend"], "real")

    def test_queue_status_and_steam_block(self):
        with self.assertRaisesRegex(ValueError, "Open Apps"):
            apps.queue(["steam", "firefox"])
        with self.assertRaisesRegex(ValueError, "Open Apps"):
            apps.queue(["flathub"])
        self.assertFalse((self.aq / "calls.log").exists())
        with self.assertRaisesRegex(ValueError, "sign-in"):
            apps.queue(["steam"])
        st = apps.queue(["wordcraft"])
        self.assertEqual(st["backend"], "real")
        self.assertEqual(set(st["items"]), {"wordcraft"})
        self.assertEqual(st["steam"]["prewarm"], "started")
        self.assertEqual(st["steam"]["client_phase"], "ready")
        self.assertFalse(st["steam"]["signed_in"])
        vdf = HOME / ".local/share/Steam/config/loginusers.vdf"
        vdf.parent.mkdir(parents=True, exist_ok=True)
        vdf.write_text('"users"\n{\n "1" { "AccountName" "sample-player" }\n}\n')
        self.assertTrue(apps.status()["steam"]["signed_in"])

    def test_sign_in_is_steams_own_window(self):
        r = apps.sign_in()
        self.assertEqual(r["opened"], "app-queue")
        self.assertTrue((self.aq / "signed-in-window").exists())
        calls = (self.aq / "calls.log").read_text().split()
        self.assertIn("sign-in", calls)
        self.assertNotIn("password", " ".join(calls).lower())

    def test_backend_errors_reach_the_user(self):
        os.environ["FAKE_AQ_FAIL"] = "sign-in"
        with self.assertRaises(RuntimeError) as cm:
            apps.sign_in()
        self.assertIn("Steam is not installed", str(cm.exception))

    def test_needs_network(self):
        os.environ["FAKE_AQ_STEAM"] = "needs-network"
        self.assertEqual(apps.status()["steam"]["prewarm"], "needs-network")

    def test_steam_unavailable_ignores_stale_login_and_path_client(self):
        os.environ["FAKE_AQ_STEAM"] = "unavailable"
        vdf = HOME / ".local/share/Steam/config/loginusers.vdf"
        vdf.parent.mkdir(parents=True, exist_ok=True)
        vdf.write_text('"AccountName" "sample-player"')
        with patch.object(runner, "which", return_value="/some/other/steam"):
            steam = apps.status()["steam"]
            self.assertFalse(steam["installed"])
            self.assertFalse(steam["signed_in"])
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                apps.sign_in()
            with self.assertRaisesRegex(ValueError, "unavailable"):
                apps.queue(["steam"])
        self.assertNotIn("sign-in", (self.aq / "calls.log").read_text())
        self.assertEqual(apps.queue(["gridcraft"])["items"]["gridcraft"]["state"], "done")

    def test_missing_backend_is_unavailable(self):
        os.environ["WELCOME_APP_QUEUE"] = str(self.aq / "missing")
        self.assertFalse(apps.status()["steam"]["installed"])
        self.assertFalse(apps.catalog()["bundles"][0]["items"][0]["available"])
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            apps.sign_in()



class Flow(unittest.TestCase):
    def test_hello_can_open_each_optional_tour_without_finishing(self):
        engine = serve.Engine()
        data = engine.data
        owner = json.loads((HERE.parents[1] / "walkthrough/welcome.json").read_text())
        model.merge_contribution(data, "walkthrough", owner)
        before = dict(engine.st)
        with patch.object(model, "command_exists", return_value=True), patch.object(runner, "spawn", return_value=21) as launch:
            tours = engine.op_chapter({"chapter": "hello"})["chapter"]["tours"]
            self.assertEqual(tours, ["house", "tutorial"])
            for name in tours:
                self.assertEqual(engine.do_action({"chapter": "done", "option": name}), {"pid": 21})
                launch.assert_called_with(["bro", "tutorial"] + (["house"] if name == "house" else []))
        self.assertEqual(before, engine.st)

    def test_apps_come_before_the_look(self):
        r = model.chapters()["routes"]
        self.assertNotIn("apps", r["quick"])
        for name in ("full", "mike"):
            self.assertEqual(r[name][1], "apps", name)
        self.assertEqual(len(json.loads((env.DATA / "chapters.json").read_text())["routes"]["full"]), 19)

    def test_star_on_ride_it_like_mike(self):
        ch = model.resolve_chapter("hello", state.fresh())
        route = next(o for o in ch["options"] if o["id"] == "route")
        starred = [c["value"] for c in route["choices"] if c.get("pick")]
        self.assertEqual(starred, ["mike"])

    def test_lil_bro_is_on_by_default(self):
        self.assertEqual(state.fresh()["guide"], "lilbro")


class Picks(unittest.TestCase):
    def test_picks_merge_collection(self):
        m = picks.merged()
        self.assertEqual(m["picks"]["deck.deck"], "golden-era")
        self.assertIn("bros:mikes-shot", m["picks"]["wallpaper.collection"])

    def test_personal_only_settings_are_not_picks(self):
        self.assertNotIn("saver.suspend", picks.load()["picks"])


FAKE_HYPRCTL = r"""#!/usr/bin/env python3
# A stand-in hyprctl for the owned-surfaces tests: clients/monitors/activeworkspace from $FAKE_HYPR, dispatches logged;
# a window close removes that address.
import json, os, re, sys
st = os.environ["FAKE_HYPR"]
d = json.load(open(st))
a = sys.argv[1:]
if a[:1] == ["-i"]:
    a = a[2:]
with open(st + ".log", "a") as fh:
    fh.write(" ".join(a) + "\n")
if a[:2] == ["-j", "clients"]:
    print(json.dumps(d["clients"]))
elif a[:2] == ["-j", "monitors"]:
    print(json.dumps([{"id": 0, "name": "WLC", "x": 0, "y": 0}]))
elif a[:2] == ["-j", "activeworkspace"]:
    print(json.dumps({"id": d.get("ws", 1)}))
elif a[:1] == ["dispatch"]:
    m = re.search(r'address:(0x[0-9a-f]+)', a[1])
    if m and "window.close" in a[1]:
        d["clients"] = [c for c in d["clients"] if c["address"] != m.group(1)]
    m = re.search(r'workspace = (\d+)', a[1])
    if m:
        d["ws"] = int(m.group(1))
    with open(st + ".new", "w") as f:  # the test reads it meanwhile
        json.dump(d, f)
    os.replace(st + ".new", st)
    print("ok")
"""


def client(addr, pid, cls):
    return {"address": addr, "pid": pid, "class": cls, "title": cls, "at": [100, 50], "size": [640, 56], "monitor": 0}


class Owned(unittest.TestCase):
    """What Welcome opened goes away again, and nothing else ever does (owned.py)."""

    def setUp(self):
        shutil.rmtree(env.wstate(), ignore_errors=True)
        self.dir = HOME / "fakehypr"
        self.dir.mkdir(exist_ok=True)
        self.st = self.dir / "state.json"
        (self.dir / "hyprctl").write_text(FAKE_HYPRCTL)
        (self.dir / "hyprctl").chmod(0o755)
        (self.dir / "state.json.log").unlink(missing_ok=True)
        self.env = {k: os.environ.get(k) for k in ("HYPRBRO_HYPRCTL", "HYPRBRO_HYPR_SIG", "HYPRBRO_NO_LIVE", "FAKE_HYPR")}
        os.environ.update(HYPRBRO_HYPRCTL=str(self.dir / "hyprctl"), HYPRBRO_HYPR_SIG="fake", HYPRBRO_NO_LIVE="0", FAKE_HYPR=str(self.st))

    def tearDown(self):
        owned.release("")
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def world(self, clients, ws=2):
        self.st.write_text(json.dumps({"clients": clients, "ws": ws}))

    def addrs(self):
        # The fake hyprctl rewrites this file in place, so a read can land between its truncate and its write.
        for _ in range(50):
            try:
                return [c["address"] for c in json.loads(self.st.read_text())["clients"]]
            except json.JSONDecodeError:
                time.sleep(0.02)
        self.fail("The fake desktop's state never became readable.")

    def test_closes_only_the_window_the_step_got(self):
        self.world([client("0xa1", 10, "hypr-search"), client("0xb2", 11, "hypr-search")])
        rec = owned.own_window("a1", "moves:search")                 # the address an openwindow event gave
        self.assertEqual(rec["pid"], 10)
        self.assertEqual(rec["rect"], {"x": 100, "y": 50, "w": 640, "h": 56, "fullscreen": False})
        done = owned.release("moves:search")
        self.assertEqual([r["result"] for r in done], ["closed"])
        self.assertEqual(self.addrs(), ["0xb2"], "the same class opened by someone else stays")
        self.assertEqual(owned.load(), [])

    def test_a_reused_address_is_left_alone(self):
        self.world([client("0xa1", 10, "hyprbro-term")])
        owned.own_window("0xa1", "moves:talk")
        self.world([client("0xa1", 99, "firefox")])                  # Hyprland handed the address to another window
        done = owned.release("moves:")
        self.assertIn("left alone", done[0]["result"])
        self.assertEqual(self.addrs(), ["0xa1"])

    def test_workspace_goes_back_after_the_cube(self):
        self.world([], ws=2)
        owned.own_workspace(2, "moves:cube")
        self.world([], ws=3)
        owned.release("moves:cube")
        self.assertEqual(json.loads(self.st.read_text())["ws"], 2)

    def test_demo_processes_one_per_scope_and_pid_checked(self):
        p1 = owned.spawn_demo(["sleep", "30"], "chapter:lock")
        p2 = owned.spawn_demo(["sleep", "30"], "chapter:lock")      # a second "try it" replaces the first
        time.sleep(0.3)
        self.assertFalse(Path(f"/proc/{p1}").exists() and "sleep" in Path(f"/proc/{p1}/cmdline").read_text(errors="ignore")
                         and Path(f"/proc/{p1}/stat").read_text().split()[2] != "Z", "the first preview is gone")
        self.assertEqual([r["pid"] for r in owned.load() if r["kind"] == "proc"], [p2])
        owned.release("chapter:lock")
        time.sleep(0.2)
        self.assertEqual(owned.load(), [])
        # a recorded pid that now belongs to another process (start time differs) is never signaled
        owned._add({"kind": "proc", "pid": os.getpid(), "start": "1", "argv": ["x"], "scope": "chapter:x"})
        done = owned.release("chapter:x")
        self.assertIn("left alone", done[0]["result"])

    def test_the_janitor_cleans_up_after_a_crash(self):
        self.world([client("0xc3", 12, "hyprbro-term")])
        eng = subprocess.Popen([sys.executable, "-I", str(env.WELCOME_DIR / "lib/welcome/__main__.py"), "serve"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.assertIn("ready", eng.stdout.readline())
        eng.stdin.write(json.dumps({"id": 1, "op": "own", "kind": "window", "address": "c3", "scope": "moves:talk"}) + "\n")
        eng.stdin.flush()
        self.assertTrue(json.loads(eng.stdout.readline())["owned"])
        eng.kill()                                                  # SIGKILL: no cleanup of its own
        eng.wait()
        for _ in range(50):
            if "0xc3" not in self.addrs():
                break
            time.sleep(0.1)
        self.assertNotIn("0xc3", self.addrs())

    def test_the_shelf_never_reaches_the_real_noctalia_in_a_test(self):
        os.environ.pop("WELCOME_SHELF_CLOSE", None)
        os.environ["HYPRBRO_TEST"] = "1"
        argv = owned.shelf_close_argv()
        self.assertTrue(argv is None or argv[:3] == ["bro", "shelf", "close"], argv)


class Bouncer(unittest.TestCase):
    """Settings exposed in the lock screen chapter."""

    def lock(self):
        return model.resolve_chapter("lock", state.fresh())

    def test_on_the_quick_route_too(self):
        self.assertIn("lock", model.chapters()["routes"]["quick"])

    def test_covers_scene_tube_clock_words_and_try(self):
        ch = self.lock()
        ids = [o["id"] for o in ch["options"]]
        for want in ("background", "preset", "ambient", "crt", "clock_style", "seconds", "fonts", "glitch_clock",
                     "slide_text", "welcome_line", "copy", "try"):
            self.assertIn(want, ids)
        self.assertEqual(sorted({o["tab"] for o in ch["options"] if o.get("tab")}), ["Behind the glass", "Clock + type", "The tube", "Words"])
        bg = next(o for o in ch["options"] if o["id"] == "background")
        self.assertTrue(all(c.get("label") and (not c.get("image") or Path(c["image"]).is_file()) for c in bg["choices"]), "each scene has a label and any offered image exists")
        tr = next(o for o in ch["options"] if o["id"] == "try")
        self.assertTrue(tr["footer"])
        raw = next(o for o in model.chapter("lock")["options"] if o["id"] == "try")
        self.assertEqual(raw["run"], ["bro", "lock", "preview"])
        self.assertTrue(raw["demo"], "the preview is Welcome's to put away")
        self.assertEqual({o["id"] for o in ch["options"] if o["try"]}, {"welcome_line"})
        self.assertEqual(model.try_command("lock", "welcome_line", "hello"),
                         ["bro", "lock", "preview", "--text.success", "hello"])

    def test_glitch_is_never_the_default_or_the_pick(self):
        ch = self.lock()
        cs = next(o for o in ch["options"] if o["id"] == "clock_style")
        self.assertNotIn("glitch", [c["value"] for c in cs["choices"]])
        g = next(o for o in ch["options"] if o["id"] == "glitch_clock")
        self.assertTrue(g["opt_in"])
        self.assertEqual(g["pick"], "no")
        self.assertEqual(model.chapter("lock")["options"][[o["id"] for o in model.chapter("lock")["options"]].index("glitch_clock")]["default"], "no")
        self.assertNotIn("glitch", json.dumps([v["value"] for v in picks.load()["picks"].values()]))
        self.assertEqual(model.set_commands("lock", "glitch_clock", "yes")[1], [["bro", "lock", "set", "clock_style", "glitch"]])
        self.assertEqual(model.set_commands("lock", "glitch_clock", "no")[1], [["bro", "lock", "unset", "clock_style"]])
        self.assertEqual(model.parse_get("glitch\n", "is:glitch", {}), "yes")
        self.assertEqual(model.parse_get("neon\n", "is:glitch", {}), "no")

    def test_picks_are_bouncers_defaults(self):
        page = json.loads((env.DATA / "pages" / "bouncer.json").read_text())
        defaults = {o["key"]: o.get("default") for sec in page["sections"] for o in sec["options"]}
        pk = picks.load()["picks"]
        for oid in ("preset", "crt", "ambient", "fonts", "copy", "slide_text"):
            self.assertEqual(pk[f"lock.{oid}"]["value"], defaults[oid], oid)
        self.assertEqual(pk["lock.seconds"]["value"], False)
        self.assertEqual(pk["lock.background"]["value"], "monolith")    # The synthetic laptop profile resolves auto to monolith
        self.assertEqual(pk["lock.welcome_line"]["value"], "welcome home, bro")

    def test_free_text_runs_bouncers_own_setter(self):
        self.assertEqual(model.set_commands("lock", "slide_text", "say the word")[1], [["bro", "lock", "set", "slide_text", "say the word"]])
        self.assertEqual(model.set_commands("lock", "welcome_line", "home sweet home")[1], [["bro", "lock", "set", "text_success", "home sweet home"]])
        with self.assertRaises(ValueError):
            model.set_commands("lock", "crt", "very")


class Contributions(unittest.TestCase):
    """The seam for owner components: `<comp>/welcome.json` adds a chapter or options without touching welcome/."""

    def setUp(self):
        self.orig = model.contributions

    def tearDown(self):
        model.contributions = self.orig

    def test_a_component_chapter_and_options_land_in_place(self):
        sound = {"contract": 1,
                 "chapters": [{"id": "jukebox", "kicker": "THE DETAILS", "stage": "desktop",
                               "title": {"bro": "Turn it up.", "plain": "Sounds"}, "sub": "", "lilbro": "",
                               "place": {"after": "cursor", "routes": ["full", "quick"]},
                               "options": [{"id": "pack", "type": "choice", "layout": "chips", "journal": "deck",
                                            "needs": {"command": "jukebox pack"}, "set": ["bro", "jukebox", "pack", "{value}"],
                                            "choices": [{"value": "arcade", "label": "Arcade"}, {"value": "off", "label": "Off"}]}]}],
                 "extend": {"cursor": {"options": [{"id": "trail", "type": "toggle", "deck_key": "cursor.trail", "journal": "deck",
                                                    "label": {"bro": "Trail", "plain": "Trail"}}]}},
                 "picks": {"jukebox.pack": {"value": "arcade", "source": "set-by-mike"}}}
        model.contributions = lambda: [("sound", sound)]
        d = model.chapters()
        ids = [c["id"] for c in d["chapters"]]
        self.assertEqual(ids[ids.index("cursor") + 1], "jukebox")
        for r in ("full", "quick"):
            self.assertEqual(d["routes"][r][d["routes"][r].index("cursor") + 1], "jukebox", r)
        self.assertNotIn("jukebox", d["routes"]["mike"])
        cur = next(c for c in d["chapters"] if c["id"] == "cursor")
        self.assertEqual(cur["options"][-1]["id"], "trail")
        self.assertEqual(cur["options"][-1]["owner"], "sound")
        self.assertEqual(next(c for c in d["chapters"] if c["id"] == "jukebox")["owner"], "sound")
        self.assertEqual(picks.load()["picks"]["jukebox.pack"]["value"], "arcade")
        ch = model.resolve_chapter("jukebox", state.fresh(), d)
        self.assertFalse(ch["options"][0]["available"])                 # "coming soon" until `bro sound pack` exists
        self.assertIn("coming soon", ch["options"][0]["why"])

    def test_bad_contributions_are_reported(self):
        model.contributions = lambda: [("x", {"contract": 1, "chapters": [{"id": "lock", "title": {"bro": "a", "plain": "b"}}],
                                              "extend": {"nope": {"options": []}}})]
        probs = check.contribution_problems()
        self.assertTrue(any("already exists" in p for p in probs), probs)
        self.assertTrue(any("unknown chapter 'nope'" in p for p in probs), probs)


class Sound(unittest.TestCase):
    """Boombox's chapter (boombox/REQUESTS.md: after the deck, Glass ★, play and select apart, volume, four cues)."""

    def test_after_the_deck_on_full_and_quick(self):
        r = model.chapters()["routes"]
        for name in ("full", "quick"):
            self.assertEqual(r[name][r[name].index("deck") + 1], "sound", name)

    def test_tiles_cues_and_commands(self):
        ch = model.resolve_chapter("sound", state.fresh())
        pack = next(o for o in ch["options"] if o["id"] == "pack")
        shipped = runpy.run_path(str(env.ROOT / "boombox/events.py"))["PACKS"]
        self.assertEqual([c["value"] for c in pack["choices"]], [*shipped, "off"])
        self.assertEqual([c["value"] for c in pack["choices"] if c.get("pick")], ["glass"])
        self.assertEqual(pack["current"], "off", "an untouched machine stays silent")
        self.assertEqual(pack["try_kind"], "sound")
        self.assertEqual(model.try_command("sound", "pack", "arcade"), ["bro", "boombox", "try", "pack", "arcade"])
        self.assertEqual(model.set_commands("sound", "pack", "arcade")[1], [["bro", "boombox", "set", "pack", "arcade"]])
        self.assertEqual(model.set_commands("sound", "volume", 35)[1], [["bro", "boombox", "set", "volume", "35"]])
        self.assertEqual(model.set_commands("sound", "cue_window_close", True)[1], [["bro", "boombox", "set", "window-close", "on"]])
        cues = {o["id"]: o["current"] for o in ch["options"] if o["id"].startswith("cue_")}
        page, _ = model.pages()["boombox"]
        # Each event has its own sound picker. The master switch and
        # Bruddy sound groups are toggles too, but they are not events.
        options = {o["key"]: o for sec in page["sections"] for o in sec["options"]}
        defaults = {"cue_" + key.replace("-", "_"): o["default"]
                    for key, o in options.items()
                    if o["type"] == "toggle" and "sound-" + key in options}
        self.assertEqual(cues, defaults)

    def test_an_old_process_number_is_not_welcome(self):
        # The file stays after Welcome closes. Quit and the tutorial once closed whatever program had the number next.
        from welcome import cli
        env.wstate().mkdir(parents=True, exist_ok=True)
        for name, found in (("something else", False), ("/release/welcome/ui/shell.qml", True)):
            with subprocess.Popen([name, "60"], executable="/usr/bin/sleep") as program:
                (env.wstate() / "ui.pid").write_text(f"{program.pid}\n")
                time.sleep(.2)
                self.assertEqual(cli.ui_pid(), program.pid if found else None)
                program.kill()

    def test_cube_teaches_keys_without_a_touchpad(self):
        for gestures, words in ((True, "three fingers"), (False, "SUPER + CTRL")):
            with patch.object(env, "rig_get", lambda path, default=None: gestures if path == "caps.gestures" else default):
                self.assertIn(words, model.resolve_chapter("cube", state.fresh(), only=set())["sub"])

    def test_rows_are_about_what_the_pc_has(self):
        def rows(chapter, battery, windows):
            with patch.object(env, "rig_get", lambda path, default=None: battery if path == "caps.battery" else default), \
                    patch.object(env, "windows_here", lambda: windows), \
                    patch.object(runner, "run", lambda *a, **k: runner.Result(0, "off", "")):
                return {row["id"] for row in model.resolve_chapter(chapter, state.fresh())["options"]}
        charger = {"cue_charger_in", "cue_charger_out", "cue_low_battery", "sound-charger-in", "custom-low-battery"}
        self.assertFalse(charger & rows("sound", False, False))
        self.assertLessEqual(charger, rows("sound", True, False))
        self.assertNotIn("keep_fire", rows("power", False, False))
        self.assertIn("keep_fire", rows("power", True, False))
        self.assertNotIn("move_in", rows("done", False, False))
        self.assertIn("move_in", rows("done", False, True))

    def test_owners_are_asked_side_by_side(self):
        # A hundred commands one after another left Next looking dead on the Full tour.
        together = threading.Barrier(2, timeout=5)

        def run(argv, timeout=0, quiet=False):
            together.wait()
            return runner.Result(0, "[]" if "list" in argv else "off", "")
        with patch.object(runner, "run", run):
            ch = model.resolve_chapter("sound", state.fresh(), only={"cue_lock", "cue_unlock"})
        self.assertEqual([o["id"] for o in ch["options"]], ["cue_lock", "cue_unlock"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Exercise desktop service policy using a fake systemd user manager."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import fcntl
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
import service_readiness as readiness


class ServiceReadiness(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.state = base / "state"
        self.config = base / "config"
        self.runtime = base / "run"
        for path in (self.state / "installed", self.config, self.runtime):
            path.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.runtime)}, clear=True))
        self.clock = 0
        self.enterContext(patch.object(readiness.time, "monotonic", side_effect=lambda: self.clock))
        self.enterContext(patch.object(readiness.time, "sleep", side_effect=self.sleep))
        self.calls = []
        self.units = {readiness.GRAPHICAL: {
            "LoadState": "loaded", "ActiveState": "active", "ActiveEnterTimestampMonotonic": "42"}}
        self.start_failures = set()
        self.enterContext(patch.object(readiness, "manager", side_effect=self.manager))

    def sleep(self, seconds):
        self.clock += seconds

    def register(self, *components):
        for component in components:
            (self.state / "installed" / component).touch()

    def unit(self, name, *, active=False, enabled="enabled", **extra):
        self.units[name] = {
            "LoadState": "loaded", "Type": "simple", "UnitFileState": enabled,
            "ActiveState": "active" if active else "inactive",
            "SubState": "running" if active else "dead",
        } | extra

    def manager(self, action, *args, **kwargs):
        name = args[-1] if args else ""
        self.calls.append((action, name))
        if action == "show":
            fields = self.units.get(name, {"LoadState": "not-found"})
            return "\n".join(f"{key}={value}" for key, value in fields.items()), ""
        if action == "daemon-reload":
            return "", ""
        if action in {"start", "try-restart"}:
            if name in self.start_failures:
                self.units[name].update(ActiveState="failed", SubState="failed", Result="exit-code")
                return "", "process exited"
            self.units[name].update(ActiveState="active", SubState="running")
            return "", ""
        self.fail(f"Unexpected manager action {action}")

    def check(self, **kwargs):
        return readiness.check(ROOT, self.state, self.config, **kwargs)

    def test_promotion_keeps_both_possible_legacy_lock_owners_alive(self):
        self.register("zone", "bouncer", "fluid")
        watchers = ["hyprbro-bouncer-watch.service", "hyprbro-zone.service"]
        for name in watchers + [readiness.FLUID]:
            self.unit(name, active=True)
        marker = self.runtime / "hyprbro/bouncer.lock"
        marker.parent.mkdir()
        with marker.open("wb") as owner:
            fcntl.flock(owner, fcntl.LOCK_EX)
            rows = self.check(repair=True, restart=True)
            self.assertTrue(all(status == 0 for status, _, _ in rows), rows)
            self.assertIn(("try-restart", readiness.FLUID), self.calls)
            for name in watchers:
                self.assertNotIn(("try-restart", name), self.calls)
        self.check(repair=True, restart=True)
        for name in watchers:
            self.assertIn(("try-restart", name), self.calls)

    def test_doctor_reports_inactive_without_mutations_and_update_repairs_it(self):
        self.register("fluid")
        self.unit(readiness.FLUID)
        self.assertEqual(self.check(), [(1, readiness.FLUID, "expected active, found inactive/dead")])
        self.assertEqual({action for action, _ in self.calls}, {"show"})
        self.assertEqual(list(self.runtime.iterdir()), [])
        self.assertEqual(self.check(repair=True), [(0, readiness.FLUID, "started")])
        self.assertLess(self.calls.index(("daemon-reload", "")), self.calls.index(("start", readiness.FLUID)))

    def test_failed_start_reports_the_unit_and_the_final_state(self):
        self.register("fluid")
        self.unit(readiness.FLUID)
        self.start_failures.add(readiness.FLUID)
        rows = self.check(repair=True)
        self.assertEqual({(status, unit) for status, unit, _ in rows}, {(1, readiness.FLUID)})
        self.assertIn("failed/failed (exit-code)", rows[0][2])
        self.assertIn("process exited", rows[1][2])
        self.assertEqual(self.clock, readiness.SETTLE_SECONDS)

    def test_a_service_in_auto_restart_can_settle_without_a_second_start(self):
        self.register("fluid")
        self.unit(readiness.FLUID, ActiveState="activating", SubState="auto-restart")

        def advance(seconds):
            self.sleep(seconds)
            if self.clock >= 2:
                self.unit(readiness.FLUID, active=True)

        with patch.object(readiness.time, "sleep", side_effect=advance):
            self.assertEqual(self.check(repair=True), [(0, readiness.FLUID, "active")])
        self.assertLess(self.clock, readiness.SETTLE_SECONDS)
        self.assertNotIn(("start", readiness.FLUID), self.calls)

    def test_fluid_suppression_and_new_login(self):
        self.register("fluid")
        self.unit(readiness.FLUID)
        paths = {
            self.config / "rig.json": (json.dumps({"tier": "potato"}), "off for a lighter desktop"),
            self.state / "deck.json": (json.dumps({"plasma": {"enabled": False}}), "off in this deck"),
            self.state / "send": ("locked-in", "paused by Send"),
            self.state / "lift/restore.json": (json.dumps({"services": [readiness.FLUID]}), "paused by Lift"),
            self.runtime / "hyprbro-fluid.off": ("42", "turned off for this session"),
            self.state / "hold/fluid": ("by=user", "on hold"),
            self.state / "bailed": ("", "paused by Bail"),
        }
        for path, (contents, result) in paths.items():
            with self.subTest(path=path.name):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(contents)
                self.assertEqual(self.check(repair=True, restart=True), [(0, readiness.FLUID, result)])
                path.unlink()
        self.assertNotIn(("start", readiness.FLUID), self.calls)
        (self.runtime / "hyprbro-fluid.off").write_text("41")
        (self.state / "fluid.stopped-by-send").touch()
        self.assertEqual(self.check(repair=True), [(0, readiness.FLUID, "started")])

    def test_adopted_disabled_and_masked_choices_are_preserved(self):
        self.register("fluid")
        self.unit(readiness.FLUID, enabled="disabled")
        self.assertEqual(self.check(repair=True)[0][0], 1)
        (self.config / "env").write_text("adopted=1\n")
        self.assertEqual(self.check(repair=True), [(0, readiness.FLUID, "autostart disabled in systemd")])
        self.unit(readiness.FLUID, enabled="masked", LoadState="masked")
        self.assertEqual(self.check(repair=True), [(0, readiness.FLUID, "masked in systemd")])
        self.assertNotIn(("start", readiness.FLUID), self.calls)

    def test_the_decks_are_drawn_again_only_where_the_release_has_that_service(self):
        (self.state / "fit").mkdir()
        (self.state / "fit/unready").touch()
        ready, older = "hyprbro-fit-ready.service", self.state / "older-release"
        self.unit(ready, enabled="static")
        for tree, started in ((older, False), (ROOT, True)):
            self.calls.clear()
            readiness.report_after_update(tree, self.state, self.config, restart=True, quiet=True)
            self.assertEqual(("start", ready) in self.calls, started, self.calls)

    def test_no_live_and_removed_components_never_use_the_manager(self):
        self.register("fluid")
        for flag in ("HYPRBRO_NO_LIVE", "HYPRBRO_DRY_RUN", "HYPRBRO_NO_SYSTEMCTL"):
            with patch.dict(os.environ, {flag: "1"}):
                self.check(repair=True)
        (self.state / "removed").mkdir()
        (self.state / "removed/fluid").touch()
        self.assertEqual(self.check(repair=True), [])
        self.assertEqual(self.calls, [])

    def test_no_graphical_session_skips_desktop_but_repairs_opted_in_timer(self):
        self.register("core", "fluid")
        self.units[readiness.GRAPHICAL]["ActiveState"] = "inactive"
        (self.config / "updates").mkdir()
        (self.config / "updates/config.json").write_text('{"auto":true}')
        timer = "hyprbro-update.timer"
        self.unit(timer, Type="")
        self.assertIn((0, timer, "started"), self.check(repair=True))
        self.assertNotIn(("show", readiness.FLUID), self.calls)
        self.assertNotIn(("start", "hyprbro-update.service"), self.calls)
        self.assertNotIn(("start", "hyprbro-workbench.timer"), self.calls)

    def test_graphical_caller_with_inactive_target_names_skipped_checks(self):
        self.register("fluid", "zone")
        self.units[readiness.GRAPHICAL]["ActiveState"] = "inactive"
        for flag in ("WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "HYPRBRO_HYPR_SIG"):
            with self.subTest(flag=flag), patch.dict(os.environ, {flag: "fixture"}):
                self.assertEqual(self.check(repair=True), [
                    (1, readiness.GRAPHICAL,
                     "inactive. skipped desktop readiness checks for cursor-fluid.service, hyprbro-zone.service")
                ])
        self.assertEqual(self.check()[0][0], 0)
        self.assertEqual({action for action, _ in self.calls}, {"show"})

    def test_rain_watcher_is_distinct_from_renderer_and_roam_respects_off(self):
        self.register("rain", "roam")
        rain = "hyprbro-fx-rain.service"
        self.unit(rain)
        self.assertIn((0, rain, "still picture in this deck"), self.check())
        (self.state / "deck.json").write_text('{"live": {"wallpaper": "rain"}}')
        (self.state / "rain-choice.json").write_text('{"rain_choice": "still"}')
        (self.state / "roam.off").touch()
        self.assertEqual(self.check(repair=True), [
            (0, rain, "started"), (0, "hyprbro-roam.service", "turned off")])
        (self.state / "rain.level").write_text("chill")
        self.assertIn((0, rain, "paused by Send"), self.check())

    def test_units_with_a_start_condition_are_kept_from_older_updaters(self):
        # 12.4's updater ended "The release is installed. See bro doctor for the desktop service problems
        # above." on every still-picture Deck, because the new rain unit rightly did not start.
        for metadata in sorted(ROOT.glob("*/component.json")):
            hook = metadata.parent / "hooks/install"
            if hook.is_file() and "\nExecCondition=" in hook.read_text():
                self.assertEqual(json.loads(metadata.read_text()).get("services", []), [], metadata.parent.name)
        self.register("rain")
        self.assertIn(("rain", "hyprbro-fx-rain.service", True, None),
                      list(readiness.declared_units(ROOT, self.state, self.config)))

    def test_boombox_resumes_without_a_session_chime(self):
        self.register("boombox")
        unit = "hyprbro-fx-boombox.service"
        self.unit(unit, enabled="static")
        self.pack = "off"

        def boombox(*args):
            if args[-2:] == ("get", "pack"):
                return self.pack, ""
            self.assertEqual(args[-1], "@resume")
            return self.manager("start", "--", unit)

        with patch.object(readiness, "boombox", side_effect=boombox) as cli:
            self.assertEqual(self.check(repair=True), [(0, unit, "sound pack off")])
            self.pack = "glass"
            self.assertEqual(self.check(repair=True), [(0, unit, "started")])
            self.assertIn("@resume", [entry.args[-1] for entry in cli.call_args_list])


if __name__ == "__main__":
    unittest.main()

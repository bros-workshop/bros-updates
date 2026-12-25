"""Settings, release assets and event-policy tests with no audio."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import contextlib
import hashlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import daemon
from boombox_cli import preview
from daemon import Watcher
from events import CHIMES, EVENTS, MEDLEY, PACKS, RECORDED_PACKS
from first_boot import Arrival, consume, eligible
from sources import volume_changed
from settings import CONFIG_FILE, GOOD_CONFIG, STATE, PlaybackSettings, config_status, cue, import_pack, load, named_chime, pack_directory, pack_medley, pack_preview, preview_choice, selected, set_value, validate_wav
from tools.render import RATE, join_cues, synth, true_peak

import numpy as np


class StartupTests(unittest.TestCase):
    def test_systemd_hears_that_startup_is_over(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temporary, socket.socket(
            socket.AF_UNIX, socket.SOCK_DGRAM
        ) as manager:
            manager.bind(temporary + "/notify")
            manager.setblocking(False)
            with patch.dict("os.environ", NOTIFY_SOCKET=temporary + "/notify"):
                for status in (0, 75, 1):
                    with patch("daemon.serve", return_value=status):
                        self.assertEqual(daemon.main(), status)
            self.assertEqual(manager.recv(16), b"READY=1")  # Off on purpose. A failure stays a failure.
            with self.assertRaises(BlockingIOError):
                manager.recv(16)


class SettingsTests(unittest.TestCase):
    def tearDown(self):
        CONFIG_FILE.unlink(missing_ok=True)

    def test_factory_assets(self):
        self.assertEqual(len(EVENTS), 25)
        self.assertLessEqual(RECORDED_PACKS, PACKS.keys())
        for pack in PACKS:
            channels = 2 if pack == "kalimba" else 1
            cues = set()
            medley = {}
            for event in EVENTS:
                path = cue(pack, event)
                validate_wav(path, event)
                with wave.open(str(path), "rb") as clip:
                    self.assertEqual((clip.getnchannels(), clip.getsampwidth(), clip.getframerate()), (channels, 2, RATE))
                    length = clip.getnframes() / RATE
                    limit = {"login": 2.5, "logout": 2.5, "reboot": 3, "shutdown": 3, "welcome": 5,
                             "volume-tick": .149, "workspace": .149, "window-open": .149, "window-close": .149}
                    self.assertLessEqual(length, limit.get(event, 1.25))
                    data = clip.readframes(clip.getnframes())
                self.assertNotIn(data, cues)
                cues.add(data)
                samples = np.frombuffer(data, dtype="<i2")
                if channels > 1:
                    samples = samples.reshape(-1, channels)
                    self.assertFalse(np.array_equal(samples[:, 0], samples[:, 1]))
                self.assertLess(true_peak(samples / 32768), 10 ** (-6 / 20))
                if pack in RECORDED_PACKS:  # The WAV is the source; synthesized packs must match their score.
                    if event in MEDLEY:
                        medley[event] = samples
                else:
                    self.assertEqual(hashlib.sha256(data).digest(), hashlib.sha256(synth(pack, event).tobytes()).digest())
            if pack in RECORDED_PACKS:
                with wave.open(str(pack_medley(pack)), "rb") as clip:
                    self.assertEqual(clip.readframes(clip.getnframes()), join_cues([medley[e] for e in MEDLEY], .20).tobytes())

    def test_named_chimes_and_independent_sound_source(self):
        for event in ("welcome", "login"):
            self.assertEqual(len({named_chime(name, event).read_bytes() for name in CHIMES}), len(CHIMES))
        set_value("pack", "glass")
        self.assertEqual(pack_medley("glass").name, "medley.wav")
        set_value("welcome_chime", "console")
        self.assertEqual(selected(load(), "welcome"), cue("console", "welcome"))
        set_value("welcome", "off")
        self.assertIsNone(selected(load(), "welcome"))
        self.assertEqual(preview_choice(load(), "welcome_chime", "strings"), named_chime("strings", "welcome"))
        set_value("lock", "arcade:unlock")
        set_value("lock", "off")
        self.assertIsNone(selected(load(), "lock"))
        self.assertEqual(selected(load(), "lock", preview=True), cue("arcade", "unlock"))
        set_value("lock", "on")
        self.assertEqual(selected(load(), "lock"), cue("arcade", "unlock"))
        set_value("sound-lock", "jazz")
        self.assertEqual(selected(load(), "lock"), cue("jazz", "lock"))
        local = Path.home() / "local cue.wav"
        local.write_bytes(cue("crt", "lock").read_bytes())
        set_value("custom-lock", str(local))
        self.assertEqual(selected(load(), "lock"), local)
        set_value("lock", "off")
        self.assertEqual(preview_choice(load(), "sound-lock", "custom"), local)
        local.unlink()
        self.assertIsNone(preview_choice(load(), "sound-lock", "custom"))
        set_value("sound-lock", "default")
        self.assertEqual(preview_choice(load(), "sound-lock", "pack"), cue("glass", "lock"))

    def test_jazz_welcome_choices(self):
        set_value("pack", "jazz")
        curtain = named_chime("jazz-curtain-up", "welcome")
        self.assertEqual(selected(load(), "welcome"), curtain)
        self.assertEqual(preview_choice(load(), "welcome_chime", "pack"), curtain)
        self.assertEqual(preview_choice(load(), "sound-welcome", "pack"), curtain)
        self.assertEqual(selected(load(), "login"), cue("jazz", "login"))
        for name in ("jazz-entrance", "jazz-curtain-up"):
            with self.subTest(name=name):
                path = preview_choice(load(), "welcome_chime", name)
                self.assertTrue(path.is_file())
                set_value("welcome_chime", name)
                self.assertEqual(load()["welcome_chime"], name)
                self.assertEqual(selected(load(), "welcome"), path)
                with self.assertRaises(ValueError):
                    set_value("login_chime", name)
        set_value("welcome_chime", "default")
        self.assertEqual(selected(load(), "welcome"), curtain)
        set_value("sound-welcome", "crt")
        self.assertEqual(selected(load(), "welcome"), cue("crt", "welcome"))
        self.assertEqual(preview_choice(load(), "welcome_chime", "pack"), cue("crt", "welcome"))
        set_value("sound-welcome", "default")
        set_value("pack", "glass")
        self.assertEqual(selected(load(), "welcome"), cue("glass", "welcome"))
        with self.assertRaises(ValueError):
            set_value("welcome_chime", "jazz-call-and-answer")

    def test_off_and_mix(self):
        self.assertIsNone(selected(load(), "deck"))
        self.assertEqual(selected(load(), "unlock", preview=True), cue("glass", "unlock"))
        set_value("pack", "crt")
        set_value("volume", "37")
        set_value("lock", "glass:lock")
        set_value("unlock", "off")
        self.assertEqual(load()["volume"], 37)
        self.assertEqual(selected(load(), "lock"), cue("glass", "lock"))
        self.assertIsNone(selected(load(), "unlock"))
        self.assertIsNone(selected(load(), "window-open"))
        set_value("pack", "off")
        self.assertIsNone(selected(load(), "lock"))
        self.assertEqual(selected(load(), "lock", preview=True), cue("glass", "lock"))

    def test_invalid_settings_do_not_replace_file(self):
        set_value("volume", "19")
        before = CONFIG_FILE.read_bytes()
        for key, value in (("volume", "101"), ("volume", "½"), ("pack", "../glass"),
                           ("deck", "glass:../lock"), ("login", "off:login")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                set_value(key, value)
        self.assertEqual(CONFIG_FILE.read_bytes(), before)

    def test_old_reader_and_bad_edit(self):
        set_value("pack", "glass")
        GOOD_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        original = CONFIG_FILE.read_text()
        CONFIG_FILE.write_text('future_flag = true\n' + original.replace('[events]', '[events]\nfuture_cue = "off"'))
        watcher = PlaybackSettings()
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            self.assertEqual(watcher.reload()["pack"], "glass")
            watcher.reload()
            self.assertEqual(log.getvalue().count("ignoring unknown keys"), 1)
            self.assertIn("events.future_cue", log.getvalue())
            CONFIG_FILE.write_text("pack = [")
            self.assertEqual(watcher.reload()["pack"], "glass")
            self.assertEqual(PlaybackSettings().reload()["pack"], "glass")
        self.assertIn("using last valid settings", config_status()[1])
        GOOD_CONFIG.unlink()

    def test_import(self):
        source = Path.home() / "demo"
        source.mkdir()
        (source / "pack.toml").write_text('name = "demo"\ndescription = "Small test pack"\n')
        (source / "lock.wav").write_bytes(cue("glass", "lock").read_bytes())
        (source / "unlock.wav").symlink_to(cue("glass", "unlock"))
        with self.assertRaises(ValueError):
            import_pack(source)
        (source / "unlock.wav").unlink()
        self.assertEqual(import_pack(source), "demo")
        self.assertEqual(cue("demo", "lock").read_bytes(), cue("glass", "lock").read_bytes())
        self.assertIsNone(cue("demo", "unlock"))
        self.assertEqual(pack_preview("demo"), cue("demo", "lock"))
        with self.assertRaises(ValueError):
            import_pack(source)
        # Its folder deleted while it plays: glass takes over and every setting still works.
        set_value("pack", "demo")
        shutil.rmtree(pack_directory("demo"))
        self.assertEqual(load()["pack"], "glass")
        self.assertIn("demo (its folder is gone", config_status()[1])
        set_value("volume", "30")
        set_value("enabled", "off")
        self.assertEqual((load()["pack"], load()["volume"]), ("off", 30))


class PolicyTests(unittest.TestCase):
    def test_source_transitions(self):
        watch = Watcher.__new__(Watcher)
        watch.session = "/test"
        watch.locked = False
        watch.player = None
        watch.watchdog = None
        watch.foley_policy = watch.wheel_fd = watch.wheel_writer = None
        watch.foley_cue = watch.wheel = None
        watch.ac = False
        watch.battery = {"Type": 2, "IsPresent": True, "Percentage": 16}
        with patch.object(watch, "play") as play:
            watch.lock_change("/other", ("", {"LockedHint": True}, ()))
            play.assert_not_called()
            watch.lock_change("/test", ("", {"LockedHint": True}, ()))
            watch.lock_change("/test", ("", {"LockedHint": True}, ()))
            watch.lock_change("/test", ("", {"LockedHint": False}, ()))
            watch.power_change("", ("", {"OnBattery": True}, ()))
            watch.battery_change("", ("", {"Percentage": 15}, ()))
            watch.battery_change("", ("", {"Percentage": 14}, ()))
            watch.power_change("", ("", {"OnBattery": False}, ()))
            watch.sleep("", (True,))
            watch.shutdown("", (True, {"type": "power-off"}))
            watch.shutdown("", (True, {"type": "reboot"}))
            self.assertEqual([call.args[0] for call in play.call_args_list],
                             ["lock", "unlock", "charger-out", "low-battery", "charger-in",
                              "sleep", "shutdown", "reboot"])

    def test_policy_gates_avoid_player_and_dnd(self):
        watch = Watcher.__new__(Watcher)
        watch.player = None
        watch.watchdog = None
        watch.foley_policy = watch.wheel_fd = watch.wheel_writer = None
        watch.foley_cue = watch.wheel = None
        watch.cooldown = 0
        set_value("pack", "glass")
        watch.settings = PlaybackSettings()
        watch.settings.reload()
        STATE.mkdir(parents=True, exist_ok=True)
        with patch("daemon.dnd_clear") as dnd:
            watch.locked = True
            watch.play("deck")
            watch.locked = False
            watch.play("window-open")  # off by default
            (STATE / "send.json").write_text(json.dumps({"level": "locked-in", "components": {}}))
            watch.play("deck")
            (STATE / "send.json").unlink()
            dnd.assert_not_called()


class AuditionTests(unittest.TestCase):
    """A press on play makes sound or says why. PATH holds stand-ins; nothing reaches audio."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name)
        environment = patch.dict(os.environ, {"PATH": str(self.bin), "HYPRBRO_BOOMBOX_LIVE": "1",
                                              "HYPRBRO_NO_LIVE": "0"})
        environment.start()
        self.addCleanup(environment.stop)
        runtime = patch("boombox_cli.RUNTIME", self.bin)
        runtime.start()
        self.addCleanup(runtime.stop)
        set_value("pack", "glass")
        self.addCleanup(CONFIG_FILE.unlink, missing_ok=True)

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def test_gates_on_automatic_cues_do_not_apply(self):
        self.stub("wpctl", "echo 'Volume: 0.40'")
        self.stub("pw-play", f'printf "%s\\n" "$@" > "{self.bin}/argv"')
        set_value("pack", "off")
        set_value("lock", "off")
        STATE.mkdir(parents=True, exist_ok=True)
        for name in ("bailed", "send"):
            (STATE / name).write_text("locked-in\n")
            self.addCleanup((STATE / name).unlink, missing_ok=True)
        preview(load(), "lock", None)
        argv = (self.bin / "argv").read_text().splitlines()
        self.assertEqual(argv[-1], str(cue("glass", "lock")))
        self.assertIn("state.restore-props = false", argv[1])

    def test_every_silence_has_one_plain_reason(self):
        def reason(expected):
            with self.assertRaisesRegex(ValueError, expected) as caught:
                preview(load(), "lock", None)
            self.assertNotIn("\n", str(caught.exception))

        reason("could not check output")
        self.stub("wpctl", "echo 'Volume: 0.40'")
        reason("pw-play is missing")
        self.stub("pw-play", "echo 'noise' >&2; echo 'error: host is down' >&2; exit 1")
        reason("the sample could not play: error: host is down")
        self.stub("wpctl", "echo 'Volume: 0.40 [MUTED]'")
        reason("sound output is muted")
        self.stub("wpctl", "echo 'Volume: 0.00'")
        reason("system volume is at zero")
        for level in ("0", "0.0", "0.000"):
            self.stub("wpctl", f"echo 'Volume: {level}'")
            reason("system volume is at zero")
        for level in ("", "NaN", "-1", "0.5 unknown"):
            self.stub("wpctl", f"echo 'Volume: {level}'")
            reason("could not read output")
        self.stub("wpctl", "exit 3")
        reason("no sound output")
        set_value("volume", "0")
        reason("Boombox volume is zero")
        with self.assertRaisesRegex(ValueError, "Off has no sample"):
            preview(load(), "pack", "off")


class FirstWelcomeTests(unittest.TestCase):
    def test_reveal_and_sink_deadline(self):
        arrival = Arrival(now=0)
        now = 0.6
        def clock():
            return now

        claim_count = []
        def claim():
            claim_count.append(1)
            return True

        welcome = {"bro-welcome"}
        def step(layers=welcome, sink=lambda: None):
            return arrival.step(layers, sink, clock=clock, claim=claim)

        self.assertEqual(step(welcome | {"hyprbro-entrance"}), "wait")
        self.assertEqual(step(), "wait")
        now = .80
        self.assertEqual(step(), "wait")
        self.assertEqual(claim_count, [1])
        now = 3.81
        self.assertEqual(step(sink=lambda: True), "skip")
        self.assertEqual(claim_count, [1])

    def test_success_and_muted(self):
        for ready, outcome in ((True, "play"), (False, "skip")):
            arrival = Arrival(now=0)
            arrival.presented = True
            self.assertEqual(arrival.step(None, lambda: ready, clock=lambda: 1, claim=lambda: True), outcome)

    def test_durable_marker_and_adopt_guard(self):
        from settings import WELCOME_MARKER, WELCOME_TICKET
        WELCOME_TICKET.parent.mkdir(parents=True, exist_ok=True)
        WELCOME_TICKET.touch()
        registry = STATE / "installed"
        registry.mkdir(parents=True)
        (registry / "welcome").touch()
        component = registry / "boombox"
        component.write_text("adopt=1\n")
        self.assertFalse(eligible())
        component.write_text("adopt=0\n")
        self.assertTrue(eligible())
        self.assertTrue(consume())
        self.assertTrue(WELCOME_MARKER.is_file())
        self.assertFalse(consume())
        self.assertFalse(eligible())
        WELCOME_MARKER.unlink()


class ShellSourcesTests(unittest.TestCase):
    def test_sink_snapshot_policy(self):
        last = (5, "main", False, (100, 100))
        self.assertFalse(volume_changed(last, (6, "new", False, (98, 98))))
        self.assertFalse(volume_changed(last, (5, "main", True, (98, 98))))
        self.assertFalse(volume_changed(last, last))
        self.assertFalse(volume_changed(None, last))
        self.assertTrue(volume_changed(last, (5, "main", False, (99, 99))))


if __name__ == "__main__":
    unittest.main()

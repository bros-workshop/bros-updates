"""Settings, release assets and event-policy tests with no audio."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import contextlib
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import daemon
import desktop
import own_sound
import settings
from boombox_cli import preview
from daemon import Watcher
from events import CHIMES, EVENTS, MEDLEY, PACKS, RECORDED_PACKS
from first_boot import Arrival, consume, eligible
from sources import volume_changed
from settings import CONFIG_FILE, GOOD_CONFIG, STATE, PlaybackSettings, config_status, cue, import_pack, load, long_version, named_chime, pack_directory, pack_medley, pack_preview, preview_choice, selected, set_value, validate_wav
from tools.long_tail import GONE, ring_on
from tools.render import RATE, join_cues, synth, true_peak

import numpy as np


class OwnSoundTests(unittest.TestCase):
    """Any ordinary sound file becomes a cue at the level of the house sounds. Nothing here plays."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        # 30 quiet seconds with a loud hit at 7.3 that rings out.
        at = np.arange(30 * 44100) / 44100
        song = .02 * np.sin(2 * np.pi * 220 * at) + np.where(at >= 7.3, .7 * np.exp(-.8 * (at - 7.3)), 0) * np.sin(2 * np.pi * 330 * at)
        cls.song = cls.write("song.wav", song)

    def tearDown(self):
        CONFIG_FILE.unlink(missing_ok=True)

    @classmethod
    def write(cls, name, samples, rate=44100):
        path = Path(cls.folder.name, name)
        with wave.open(str(path), "wb") as clip:
            clip.setnchannels(1), clip.setsampwidth(2), clip.setframerate(rate)
            clip.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        return path

    @classmethod
    def encode(cls, source, name, *options):
        path = Path(cls.folder.name, name)
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", source, *options, path], check=True)
        return path

    def cue(self, value, event):
        made = Path(self.folder.name, "cue.wav")
        note = own_sound.convert(str(value), event, made)
        validate_wav(made, event)
        with wave.open(str(made), "rb") as clip:
            samples = np.frombuffer(clip.readframes(clip.getnframes()), "<i2").reshape(-1, clip.getnchannels())[:, 0] / 32768
        return samples, note, own_sound.loudness(made)

    def test_every_ordinary_kind_plays_the_picked_part_and_ends_in_silence(self):
        for name, options in (("song.mp3", ("-q:a", "5")), ("song.m4a", ("-c:a", "aac")), ("song.ogg", ()), ("song.flac", ()),
                              ("song.opus", ("-c:a", "libopus")), ("floats.wav", ("-c:a", "pcm_f32le"))):
            with self.subTest(name):
                samples, note, level = self.cue(f"{self.encode(self.song, name, *options)}#t=7.2", "login")
                self.assertIsNone(note)
                self.assertAlmostEqual(np.argmax(abs(samples) > .05) / 48000, .1, delta=.03)
                self.assertLess(abs(samples[-48:]).max(), .002)
                self.assertAlmostEqual(level, own_sound.house("login"), delta=1.5)

    def test_quiet_and_loud_files_land_at_the_level_of_the_house_sounds(self):
        at = np.arange(44100) / 44100
        for loudness in (.004, .99):
            for event in ("notification", "window-open"):
                _, _, level = self.cue(self.write("tone.wav", loudness * np.sin(2 * np.pi * 440 * at)), event)
                self.assertAlmostEqual(level, own_sound.house(event), delta=1.5)

    def test_a_long_file_starts_at_its_loud_part_and_the_command_says_it_takes_the_first(self):
        song = self.encode(self.song, "song.mp3")
        look = own_sound.look(str(song), "login")
        self.assertTrue(look["cut"])
        self.assertAlmostEqual(look["from"], 7.3, delta=.05)
        self.assertEqual((look["limit"], len(look["outline"])), (2.5, round(look["seconds"] * 100)))
        self.assertEqual([own_sound.picked(look, start)["from"] for start in (12.5, None)], [12.5, look["from"]])
        self.assertAlmostEqual(own_sound.picked(look, 29.9)["from"], look["seconds"] - 2.5)
        said = []
        set_value("custom-login", str(song), tell=said.append)
        self.assertEqual(said, ["song.mp3 is 30.0 seconds long, so its first 2.5 seconds play. "
                                "Open Sounds in Toggles to pick another part."])

    def test_a_short_file_plays_whole_without_the_silence_around_it(self):
        silence = np.zeros(22050)
        hit = .5 * np.sin(2 * np.pi * 440 * np.arange(8820) / 44100)
        path = self.encode(self.write("ding.wav", np.concatenate((silence, hit, silence))), "ding.mp3")
        self.assertFalse(own_sound.look(str(path), "screenshot")["cut"])
        samples, note, _ = self.cue(path, "screenshot")
        self.assertIsNone(note)
        self.assertAlmostEqual(len(samples) / 48000, .22, delta=.04)

    def test_the_kept_copy_outlives_the_file_and_comes_back_with_undo(self):
        song = self.encode(self.song, "gone.mp3")
        first, second = f"{song}#t=7.2", f"{song}#t=9"
        set_value("pack", "glass")
        set_value("custom-lock", first)
        kept = selected(load(), "lock")
        set_value("custom-lock", second)
        song.unlink()
        self.assertEqual(selected(load(), "lock").parent, kept.parent)
        self.assertEqual(settings.look_at_sound(second, "lock")["name"], "gone.mp3")
        set_value("custom-lock", first)
        self.assertEqual((load()["custom"]["lock"], selected(load(), "lock")), (first, kept))
        with self.assertRaisesRegex(ValueError, "gone.mp3 is not there any more"):
            set_value("custom-lock", f"{song}#t=11")

    def test_files_that_are_not_sound_are_refused_in_words(self):
        folder = Path(self.folder.name)
        (folder / "notes.mp3").write_text("not a song\n" * 40)
        # A playlist must not lead ffmpeg to other files or to the network.
        (folder / "list.mp3").write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:9\n#EXTINF:9,\nfile://{self.song}\n#EXT-X-ENDLIST\n")
        (folder / "list.ogg").write_text(f"ffconcat version 1.0\nfile '{self.song}'\n")
        with open(folder / "huge.mp3", "wb") as huge:
            huge.truncate(own_sound.LARGEST + 1)
        self.write("silent.wav", np.zeros(44100))
        for name, reason in (("notes.mp3", "no sound that plays here"), ("list.mp3", "no sound that plays here"),
                             ("list.ogg", "no sound that plays here"), ("huge.mp3", "too big"),
                             ("silent.wav", "has no sound in it"), ("missing.mp3", "not there any more")):
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"{name}.* ?{reason}"):
                own_sound.convert(str(folder / name), "notification", folder / "cue.wav")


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

    def test_charger_rings_on(self):
        def pcm(path):
            with wave.open(str(path), "rb") as clip:
                self.assertEqual((clip.getsampwidth(), clip.getframerate()), (2, RATE))
                data = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2")
                return data.reshape(-1, 2) if clip.getnchannels() == 2 else data

        for pack in PACKS:
            with self.subTest(pack=pack):
                short, long = pcm(cue(pack, "charger-in")), pcm(long_version(cue(pack, "charger-in")))
                np.testing.assert_array_equal(long, ring_on(pack, short, true_peak))
                self.assertEqual((len(long), long.ndim), (round(GONE * RATE), short.ndim))
                start = round(.45 * len(short))
                np.testing.assert_array_equal(long[:start], short[:start])
                self.assertLess(true_peak(long / 32768), 10 ** (-6 / 20))
                # Only ever quieter after the cue itself, and silent at the end.
                tail = long[len(short):].astype(float)
                quarters = [np.mean(tail[i:i + RATE // 4] ** 2) for i in range(0, len(tail) - RATE // 4, RATE // 4)]
                self.assertEqual(quarters, sorted(quarters, reverse=True))
                self.assertLessEqual(np.abs(long[-RATE // 100:]).max(), 1)
        self.assertIsNone(long_version(cue("glass", "charger-out")))
        self.assertIsNone(long_version(Path.home() / "charger-in.wav"))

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
        kept = selected(load(), "lock")
        self.assertEqual(kept.parent, settings.OWN_SOUNDS)
        set_value("lock", "off")
        local.unlink()
        self.assertEqual(preview_choice(load(), "sound-lock", "custom"), kept)
        kept.unlink()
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
        set_value("sound-lock", "demo")
        set_value("unlock", "demo:lock")
        set_value("pack", "demo")
        shutil.rmtree(pack_directory("demo"))
        self.assertEqual(load()["pack"], "glass")
        self.assertIn("demo (its folder is gone", config_status()[1])
        for event in ("lock", "unlock"):
            self.assertEqual(selected(load(), event), cue("glass", event))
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

    def test_charger_out_again_lets_the_long_cue_go(self):
        watch = Watcher.__new__(Watcher)
        watch.ac = False
        watch.cooldown = 99.0
        watch.long = long = Mock()
        with patch.object(watch, "play") as play:
            watch.power_change("", ("", {"OnBattery": True}, ()))
            long.let_go.assert_called_once()
            self.assertEqual((watch.long, watch.cooldown), (None, 0.0))
            play.assert_called_once_with("charger-out")

    def test_long_cue_reaches_the_player_whole_or_fades(self):
        from daemon import GLib, LongCue
        path = long_version(cue("glass", "charger-in"))
        with wave.open(str(path), "rb") as clip:
            source = np.frombuffer(clip.readframes(clip.getnframes()), dtype="<i2").astype(int)
        with tempfile.TemporaryDirectory() as temporary:
            heard = Path(temporary) / "heard"
            player = Path(temporary) / "pw-play"
            # Takes 24,000 samples, waits, and takes the rest.
            player.write_text(f'#!/bin/sh\n/usr/bin/head -c 48000 > "{heard}"\n/usr/bin/sleep .4\n/usr/bin/cat >> "{heard}"\n')
            player.chmod(0o755)
            with patch.dict(os.environ, PATH=temporary):
                for out_again in (False, True):
                    heard.unlink(missing_ok=True)      # or the second round takes the first one's for its own
                    loop = GLib.MainLoop()
                    long = LongCue(path, 20, lambda _cue: loop.quit())
                    if out_again:
                        GLib.timeout_add(20, lambda: heard.exists() and heard.stat().st_size >= 48000
                                         and long.let_go() or not long.fading)
                    loop.run()
                    self.assertEqual((long.writer, long.limit), (None, None))
                    got = np.frombuffer(heard.read_bytes(), dtype="<i2").astype(int)
                    if not out_again:
                        np.testing.assert_array_equal(got, source)
                        continue
                    # Whole up to where it was let go, then down to nothing in an eighth of a second, with no step.
                    np.testing.assert_array_equal(got[:24000], source[:24000])
                    self.assertLess(len(got), 24000 + RATE * .35)
                    self.assertLessEqual(np.abs(got[-10:]).max(), 2)
                    rest = np.abs(np.diff(got[23900:]))
                    self.assertLessEqual(rest.max(), np.abs(np.diff(source[23900:len(got)])).max() + 2)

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

    def test_a_charger_waits_for_a_busy_shell(self):
        """The shell draws the Low HP edges as the charger goes in or out, and its first answer comes late."""
        answers = {b"config-get audio.enable_sounds": b"true", b"notification-dnd-status": b"off"}
        # Far apart on purpose, for a busy PC: a volume sound gives up after 70 ms, a charger waits longer than either shell.
        for event, waits, late in (("power", True, .09), ("volume", False, 1)):
            with self.subTest(event), tempfile.TemporaryDirectory(dir="/tmp") as temporary, socket.socket(
                socket.AF_UNIX, socket.SOCK_STREAM
            ) as shell, patch("desktop.RUNTIME", Path(temporary)), patch("desktop.CHARGER_PATIENCE", 3):
                (Path(temporary) / "hyprland.lock").write_text("1\nwayland-9\n")
                shell.bind(f"{temporary}/noctalia-wayland-9.sock")
                shell.listen()

                def serve(shell=shell, late=late):  # its own socket: a slow first thread must not answer the second round
                    with contextlib.suppress(OSError):
                        time.sleep(late)
                        while True:
                            with shell.accept()[0] as request:
                                request.sendall(answers.get(request.recv(200), b"false"))

                server = threading.Thread(target=serve, daemon=True)
                server.start()
                self.assertIs(desktop.shell_sound(Path(temporary), event), not waits)
                if waits:
                    self.assertTrue(desktop.dnd_clear(Path(temporary), desktop.CHARGER_PATIENCE))


if __name__ == "__main__":
    unittest.main()

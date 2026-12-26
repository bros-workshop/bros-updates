"""Simulate held keys and logind events without opening an audio device."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from array import array
import io
import math
import random
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import talk
import speech
import handsfree
import wake
import voice_setting
import parakeet
import jean


class Preparation(unittest.TestCase):
    def test_prime_once_even_with_existing_unpacked_kit(self):
        kit = Path.home() / "kit"
        (kit / "runtime").mkdir(parents=True)
        (kit / "runtime/pocket-tts-wheels.tar").touch()
        power = Mock()
        self.enterContext(patch.dict(sys.modules, thinking=power))
        self.enterContext(patch.object(sys, "path", sys.path.copy()))
        self.enterContext(patch.object(jean, "DATA", kit))
        self.enterContext(patch.object(jean, "CACHE", kit))
        self.enterContext(patch.object(jean.shutil, "disk_usage", return_value=Mock(free=4 * 1024**3)))
        runtime = self.enterContext(patch.object(jean, "runtime"))
        for idle, memory in ((False, True), (True, False)):
            power.idle_on_power.return_value = idle
            power.enough_memory.return_value = memory
            jean.prepare_idle()
        runtime.assert_not_called()
        power.enough_memory.return_value = True
        before = sys.dont_write_bytecode
        runtime.side_effect = ImportError
        with self.assertRaises(ImportError):
            jean.prepare_idle()
        self.assertEqual(sys.dont_write_bytecode, before)
        runtime.side_effect = lambda: self.assertFalse(sys.dont_write_bytecode)
        jean.prepare_idle()
        jean.prepare_idle()
        self.assertEqual(runtime.call_count, 2)
        self.assertEqual(sys.dont_write_bytecode, before)


class Kit(unittest.TestCase):
    def test_kit_leaves_out_what_speech_never_opens_and_older_releases_keep_theirs(self):
        import zipfile
        names = ("scipy/a.py", "hf_xet/a/b.py", "torch/a.py", "torch/bin/test_api", "torch/bin/torch_shm_manager")
        kept = ["torch/a.py", "torch/bin/torch_shm_manager"]
        kit, wheel = Path.home() / "trimmed", Path.home() / "kit.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            for name in names:
                archive.writestr(name, "")
        found = lambda: sorted(str(p.relative_to(kit)) for p in kit.rglob("*") if p.is_file())
        jean.unpack(wheel, kit)
        self.assertEqual(found(), kept)
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(kit)
        with patch.object(jean, "CACHE", kit):
            jean.trim()
        self.assertEqual(found(), ["scipy/a.py", *kept])


class IncomingSpeech(unittest.TestCase):
    def test_quiet_voice_gets_a_modest_lift_with_extra_presence(self):
        import numpy as np

        def gain(hz):
            tone = (.1 * np.sin(2 * np.pi * hz * np.arange(1920) / 24000)).astype(np.float32)
            out = jean.InboxAudio().process(tone)
            return 20 * math.log10(np.linalg.norm(out) / np.linalg.norm(tone))

        voice = gain(250)
        self.assertTrue(3 < voice < 5)
        self.assertTrue(1 < gain(3000) - voice < 2)
        self.assertLess(gain(8000), voice + .5)

    def test_peak_headroom_and_chunk_boundaries(self):
        import numpy as np
        audio = jean.InboxAudio()
        quiet = np.full(32, .05, dtype=np.float32)
        loud = np.repeat(np.array([.4, .5, 1, -1], dtype=np.float32), 8)
        samples = np.concatenate((quiet, loud, quiet))
        whole = audio.process(samples)
        self.assertLess(np.max(np.abs(whole)), .85)
        # Sample the end of each plateau, after the filter settles.
        low, mid, high, negative = whole[len(quiet):-len(quiet)].reshape(-1, 8)[:, -1]
        self.assertTrue(.6 < low < mid < high)
        self.assertAlmostEqual(high, -negative)
        # A loud word must not duck the next one.
        np.testing.assert_array_equal(whole[8:32], whole[-24:])
        stream = jean.InboxAudio()
        parts = np.split(samples, [0, 1, 30, 32, 33, 59, 64, 65])
        np.testing.assert_allclose(np.concatenate([stream.process(p) for p in parts]), whole, atol=1e-6)
        np.testing.assert_array_equal(jean.InboxAudio().process(np.zeros(32)), np.zeros(32))


class Hold(unittest.TestCase):
    def setUp(self):
        self.emit = Mock()
        self.talk = talk.Talk(self.emit)
        self.talk.allowed = lambda: True
        self.key = Path.home() / "key"
        self.enterContext(patch.object(talk, "KEY", self.key))
        self.launch = self.enterContext(patch.object(talk, "launch", side_effect=AssertionError("audio")))
        self.enterContext(patch.object(voice_setting, "kit", return_value=True))

    def mark(self, value):
        self.key.write_text(value)
        self.talk.key_changed()

    def test_classic_escape_only_writes_an_enabled_marker(self):
        script = """
        local escape
        HyprShortcuts = { replaces_slots = false }
        hl = { layer_rule = function() end, __shortcuts_raw = {
            bind = function(key, action, opts)
                assert(key == "Escape" and opts.non_consuming)
                escape = action
            end
        } }
        dofile("bigbro/hyprland/bigbro.lua")
        local marker = os.getenv("XDG_RUNTIME_DIR") .. "/bro-t3-escape"
        escape()
        assert(not io.open(marker))
        assert(io.open(marker, "w")):close()
        escape()
        local handle = assert(io.open(marker))
        assert(handle:read("*a") == "stop")
        handle:close()
        os.remove(marker)
        """
        subprocess.run(["lua5.4", "-"], input=script, text=True, check=True, cwd=Path(__file__).resolve().parents[2])

    def test_shortcut_release_cancels_delayed_callback(self):
        script = """
        local down, up, tick, escape, launches = nil, nil, nil, nil, 0
        local slot = { effective = "SUPER + B", kb = true }
        HyprShortcuts = { replaces_slots = true, by_id = { ["bigbro.open"] = slot,
            ["window.kill_picker"] = { effective = "SUPER + Escape", kb = true, dispatcher = true } } }
        hl = { layer_rule = function() end, dsp = { exec_cmd = function() return true end },
               bind = function(key, action) if key == "SUPER + B" then down = action else escape = action end end,
               dispatch = function() launches = launches + 1 end,
               timer = function(cb, opts)
                   assert(opts.timeout == 300)
                   tick = cb
                   return { set_enabled = function() end }
               end,
               __shortcuts_raw = { bind = function(key, action, opts)
                   if key == "Escape" then assert(opts.non_consuming); return true end
                   assert(opts.release and opts.locked)
                   up = action
                   return true
               end } }
        dofile("bigbro/hyprland/bigbro.lua")
        local function state()
            local f = assert(io.open(os.getenv("XDG_RUNTIME_DIR") .. "/bro-bigbro-key"))
            local value = f:read("*a")
            f:close()
            return value
        end
        down(); up(); tick(); assert(launches == 1 and state() == "tap")
        down(); tick(); assert(state() == "hold"); up(); assert(state() == "up")
        escape(); assert(launches == 3)
        down(); tick(); escape(); up(); assert(state() == "cancel" and launches == 4)
        slot.effective = "SUPER + F"
        down(); assert(launches == 5 and state() == "cancel")
        """
        subprocess.run(["lua5.4", "-"], input=script, text=True, check=True, cwd=Path(__file__).resolve().parents[2])

    def test_tap_and_late_start(self):
        with patch.object(self.talk, "prefetch") as warm:
            self.mark("down")
            warm.assert_called_once()
        self.mark("up")
        self.assertFalse(self.talk.held)
        self.mark("hold")
        turn = self.talk.turn
        self.mark("up")
        self.talk.start(turn)
        self.launch.assert_not_called()
        self.emit.assert_called_with(idle=True)

    def test_tap_on_cold_start_and_interrupted_followup(self):
        a = self.talk
        with patch.object(a, "prepare") as prepare:
            self.mark("tap")
            self.assertTrue(a.automatic)
            self.assertFalse(a.require_wake)
            a.key_changed()
            prepare.assert_called_once()
            previous = a.turn
            self.mark("hold")
            a.follow(previous)
            self.assertTrue(a.held)
            self.assertFalse(a.automatic)
            prepare.assert_called_once()

    def test_followup_drops_old_audio_and_keeps_new_words(self):
        a = self.talk
        a.turn = 4
        a.automatic = True
        with patch.object(a, "prepare"), patch.object(talk, "kill"):
            a.follow(4)
            a.event('{"turn":4,"answer":{"title":"Late"}}')
            self.launch.assert_not_called()
            a.gate = Mock(source=42)
            a.wake(42)
            a.record = Mock(pid=92)
            a.asr = Mock()
            a.transcript(a.asr, {"endpoint": True})
            self.emit.assert_called_with(processing=True)
            a.transcript(a.asr, dict(final=True, text="Another question"))
            self.emit.assert_called_with(final="Another question", turn=a.turn)

    def test_no_microphone_error_on_empty_final_or_timeout(self):
        a = self.talk
        with patch.object(talk, "kill"):
            a.asr = Mock()
            a.transcript(a.asr, dict(final=True, text=""))
            self.emit.assert_called_with(idle=True)
            a.record = Mock()
            a.timeout(a.turn)
            self.emit.assert_called_with(idle=True)
            self.assertIsNone(a.record)

    def test_receipt_speaks_the_saved_switch_and_never_interrupts_a_new_turn(self):
        a = self.talk
        a.jean = Mock()
        line = "Read new T3 messages aloud is now On."
        event = json.dumps({"receipt": {"spoken": line}})
        with patch.object(a, "expire_after"), patch.object(a, "send") as send:
            a.event(event)
            send.assert_called_once_with([a.turn, line])
            self.assertTrue(a.speaking)
            a.stop()
            send.reset_mock()
            a.gate = Mock()
            a.event(event)
            send.assert_not_called()

    def test_locked_before_start(self):
        self.mark("hold")
        self.talk.allowed = lambda: False
        self.talk.start(self.talk.turn)
        self.emit.assert_called_with(close=True)
        self.launch.assert_not_called()

    def sleeper(self):
        child = talk.subprocess.Popen([sys.executable, "-IB", "-c", "import time; time.sleep(5)"],
                                      start_new_session=True)
        self.addCleanup(child.wait)
        self.addCleanup(talk.kill, child)
        return child

    def test_release_keeps_decoder_until_final(self):
        self.mark("hold")
        mic = self.talk.record = self.sleeper()
        decoder = self.talk.asr = self.sleeper()
        self.talk.transcript(decoder, dict(final=False, text="Tell website"))
        self.emit.assert_called_with(partial="Tell website")
        self.mark("up")
        mic.wait(timeout=.2)
        self.assertIsNone(decoder.poll())
        self.talk.transcript(decoder, dict(final=True, text="Tell website hello"))
        self.emit.assert_called_with(final="Tell website hello", turn=self.talk.turn)

    def test_escape_lock_suspend_and_interruption(self):
        for reason in ("escape", "cancel", "Lock", "PrepareForSleep", "PropertiesChanged", "down"):
            with self.subTest(reason=reason):
                self.mark("hold")
                a = self.talk
                mic = a.record = self.sleeper()
                decoder = a.asr = self.sleeper()
                player = a.cue = self.sleeper()
                model = a.jean = Mock()
                model.poll.return_value = 0
                a.speaking = True
                turn = a.turn
                start = time.monotonic()
                if reason == "escape":
                    a.event('{"stop":true}')
                elif reason in ("down", "cancel"):
                    self.mark(reason)
                else:
                    args = Mock()
                    args.unpack.return_value = ("", {"LockedHint": True}, [])
                    a.changed(None, None, None, None, reason, args)
                model.stdin.write.assert_called_once_with(b"null\n")
                if reason in ("escape", "down"):
                    self.assertIs(a.jean, model)
                else:
                    self.assertIsNone(a.jean)
                for child in (mic, decoder, player):
                    child.wait(timeout=1)
                self.assertLess(time.monotonic() - start, 1)
                self.emit.reset_mock()
                a.transcript(decoder, dict(final=True, text="Send it."))
                a.event(json.dumps(dict(answer={}, turn=turn)))
                self.emit.assert_not_called()

    def test_old_completion_cannot_end_new_answer(self):
        a = self.talk
        a.jean = self.sleeper()
        a.turn = 4
        a.speaking = True
        a.finished(a.jean, b"3")
        self.assertTrue(a.speaking)
        self.assertTrue(a.expire())
        a.finished(a.jean, b"4")
        self.assertFalse(a.speaking)
        child = a.jean
        self.assertFalse(a.expire())
        child.wait(timeout=.2)

    def test_dashboard_hold_can_interrupt_and_release_before_first_frame(self):
        a = self.talk
        a.automatic = True
        a.record = self.sleeper()
        a.event('{"hold":true}')
        self.assertFalse(a.automatic)
        self.assertTrue(a.held)
        self.emit.assert_called_with(arm=a.turn)
        old = a.turn
        a.event('{"release":true}')
        a.start(old)
        self.assertFalse(a.held)
        self.launch.assert_not_called()

    def test_follow_after_drain_only_and_cancel_during_pause(self):
        a = self.talk
        a.jean = Mock()
        a.speaking = a.automatic = a.require_wake = True
        a.turn = 9
        with patch.object(a, "listen") as listen, patch.object(talk.GLib, "timeout_add") as timer:
            a.finished(a.jean, b"8")
            timer.assert_not_called()
            a.finished(a.jean, b"9")
            listen.assert_not_called()
            delay, callback, *turn = timer.call_args.args
            self.assertGreater(delay, 0)
            callback(*turn)
            listen.assert_called_once_with(True)
            self.assertTrue(a.heard["follow"], "nobody said Hey Bro again, and the session is told so")
            a.stop()
            callback(*turn)
            listen.assert_called_once()

    def test_silence_stops_without_submitting(self):
        events = []
        with patch.object(parakeet, "recognize", return_value=lambda _: ""):
            source = io.BytesIO(bytes(32000 * 10))
            parakeet.listen(source, events.append, parakeet.Endpoint())
        self.assertEqual(source.tell(), 32000 * 8)
        self.assertEqual(events[-1], {"quiet": True})
        self.assertFalse(any(e.get("final") for e in events))
        a = self.talk
        a.automatic = True
        a.record = self.sleeper()
        a.asr = self.sleeper()
        a.transcript(a.asr, events[-1])
        self.assertFalse(a.record or a.asr or a.automatic)
        self.emit.assert_called_once_with(idle=True)

    def test_speech_repairs_keep_payloads_numbers_and_polarity(self):
        self.assertGreaterEqual(len(speech.examples()), 200)
        for line in ("Hey Bro, um whats fillin my disc?", "What’s filing my disk?"):
            self.assertEqual(speech.request(line)["text"], "What’s filling my disk")
        for line in ("Tell Art, whats filling my disc.", "Reply, T three and twenty five minutes."):
            self.assertEqual(speech.request(line)["text"], line)
        self.assertIn("25 minutes", speech.request("Quiet notifications for twenty five minutes.")["text"])
        self.assertEqual(speech.request("Set the volume to twenty five.")["text"], "Set the volume to 25")
        self.assertIn("T3", speech.request("Read my latest tea three messages.")["text"])
        self.assertIn("on", speech.request("Turn on the blur behind windows.")["text"])
        self.assertNotIn("review", speech.request("Hey Bro, send it.", "token"))
        for heard, meant in (("Set the brightness to thirty per cent.", "Set the brightness to 30 percent"), ("Turn on Haybro.", "Turn on Hey Bro"),
                             ("You start a 45 second timer.", "start a 45 second timer"), ("You are loud.", "You are loud"),
                             ("Haypro, switch to the vapor wave Deck.", "switch to the Vaporwave Deck"), ("Tell Art, thirty per cent.", "Tell Art, thirty per cent.")):
            self.assertEqual(speech.request(heard)["text"], meant)
        self.assertTrue(speech.only_wake("Haybro.") and speech.only_wake("Hey, bro") and not speech.only_wake("Haybro, stop"))
        self.assertEqual(speech.request("Why is it lo?")["type"], "clarify")

    def test_standalone_confirmation_and_code(self):
        for line in ("Don't send it.", "Tell art send it.", "Send it please.", "Send it. Wait."):
            self.assertNotEqual(speech.request(line, "token")["type"], "approve")
        self.assertIsNone(speech.request("Send it."))
        for line in ("git status", "sudo foo", "```python", "/tmp/note", "def hello():"):
            self.assertFalse(speech.plain(line))


class Wake(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(handsfree, "notify_bar"))
        self.enterContext(patch.object(voice_setting, "kit", return_value=True))
        self.listener = handsfree.Listener(Mock())
        self.listener.emit = Mock()
        self.listener.allowed = lambda: True
        self.listener.bus = Mock()
        self.gate = self.listener.gate
        self.enterContext(patch.object(handsfree, "STATE", Path.home()))
        self.power = Path.home() / "send-desktop.json"
        self.power.write_text('{"level":"normal","game":false}')
        self.enterContext(patch.object(handsfree.GLib, "timeout_add"))
        self.enterContext(patch.object(talk, "kill"))
        self.enterContext(patch.object(talk, "launch", side_effect=AssertionError("no audio")))
        self.login = self.enterContext(patch.object(talk.desktop, "properties",
                                                   return_value={"PreparingForSleep": False}))
        voice_setting.save(True, key="hey_bro")
        self.gate.update([
            {"id": 1, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
             "metadata": [{"subject": 0, "key": "default.audio.source", "value": {"name": "mic"}}]},
            self.node("Audio/Source", 2, **{"node.name": "mic", "object.serial": 42})])
        self.assertTrue(self.gate.allowed())

    def node(self, kind, number=3, **props):
        return {"id": number, "type": "PipeWire:Interface:Node",
                "info": {"props": {"media.class": kind, **props}, "params": {"Props": [{"mute": False}]}}}

    def test_off_missing_model_and_reset(self):
        voice_setting.save(True)
        voice_setting.set_wake(None)
        self.assertNotIn("hey_bro", voice_setting.read())
        self.assertTrue(voice_setting.enabled())
        self.assertFalse(self.gate.allowed())
        with self.assertRaisesRegex(SystemExit, "until the full speech kit is here"):
            voice_setting.set_wake(True)
        self.assertNotIn("hey_bro", voice_setting.read())

    def test_no_start_without_current_badge_and_unlocked_session(self):
        with patch.object(talk, "recorder") as record:
            a = self.listener
            a.detector = Mock()
            a.message(a.detector, b"ready")
            self.enterContext(patch.object(handsfree, "bar_visible", return_value=True))
            stamp = time.time_ns() // 1_000_000
            handsfree.FRAME.write_text(f"old {stamp} eDP-1")
            a.check_frame(a.token)
            handsfree.FRAME.write_text(f"{a.token} {stamp - 900} eDP-1")
            a.check_frame(a.token)
            handsfree.FRAME.write_text(f"{a.token} {stamp} eDP-1")
            self.login.return_value = {}
            a.check_frame(a.token)
            self.login.return_value = {"PreparingForSleep": True}
            a.check_frame(a.token)
            record.assert_not_called()
            self.login.return_value = {"PreparingForSleep": False}
            a.check_frame(a.token)
            record.assert_called_once_with(a.detector.stdin, 42)
            handsfree.FRAME.unlink()
            self.assertFalse(a.check_frame(a.token))
            self.assertIsNone(a.record)
            self.assertIsNone(a.detector)

    def test_dot_check_takes_a_frame_that_lands_mid_check_and_rarely_rewrites(self):
        clock = [5_000_000_000]

        def tick():
            clock[0] += 2_000_000
            return clock[0]
        self.enterContext(patch.object(handsfree, "bar_visible", return_value=True))
        self.enterContext(patch.object(handsfree, "asked", (None, 0)))
        self.enterContext(patch.object(handsfree, "framed", (None, "0", "")))
        with patch.object(handsfree.time, "time_ns", side_effect=tick):
            handsfree.FRAME.write_text("a 5003 eDP-1")
            self.assertTrue(handsfree.pulse("a"))
            first = handsfree.REQUEST.read_text()
            clock[0] += 200_000_000
            handsfree.FRAME.write_text("")  # The shell is halfway through writing it.
            self.assertTrue(handsfree.pulse("a"))
            self.assertEqual(handsfree.REQUEST.read_text(), first)
            clock[0] += 100_000_000
            handsfree.pulse("a")
            self.assertNotEqual(handsfree.REQUEST.read_text(), first)
            clock[0] += 800_000_000
            self.assertFalse(handsfree.pulse("a"))

    def test_own_wake_phrase(self):
        import wake_phrase
        self.assertEqual(wake_phrase.check("  hey computer! "), "Hey Computer")
        for refused in ("Bro", "thank you", "Agent 9", "Hey there my good old friend Big Bro", "ハロー", ""):
            with self.assertRaises(wake_phrase.Refused):
                wake_phrase.check(refused)
        self.gate.changed = Mock()
        voice_setting.set_phrase("okay jarvis")
        self.gate.refresh()
        self.gate.changed.assert_called_once()
        self.assertEqual(voice_setting.phrase(), "Okay Jarvis")
        self.assertEqual(speech.request("Okay Jarvis, whats fillin my disc?")["text"], "What’s filling my disk")
        with self.assertRaisesRegex(SystemExit, "everyday talk"):
            voice_setting.set_phrase("Thank you")
        self.assertEqual(voice_setting.phrase(), "Okay Jarvis")
        voice_setting.set_phrase("Hey Bro")
        self.assertNotIn("wake_phrase", voice_setting.read())

    def test_hidden_bar_wrong_output_and_dead_shell(self):
        workspace = {"hasfullscreen": False}
        monitor = dict(name="eDP-1", focused=True, dpmsStatus=True, reserved=[0, 36, 0, 0])
        with patch.object(talk.desktop, "compositor", return_value=Path.home()), \
             patch.object(talk.desktop, "noctalia_query") as shell, \
             patch.object(talk.desktop, "hypr_query", side_effect=lambda _, req, size: "\n\n\n".join(
                 json.dumps(workspace if part == "j/activeworkspace" else [monitor])
                 for part in req.decode().removeprefix("[[BATCH]]").split(";")).encode()):
            shell.return_value = b'{"barVisible":true,"locked":false}'
            self.assertTrue(handsfree.bar_visible("eDP-1"))
            self.assertFalse(handsfree.bar_visible("HDMI-1"))
            workspace["hasfullscreen"] = True
            self.assertFalse(handsfree.bar_visible("eDP-1"))
            workspace["hasfullscreen"] = False
            monitor["reserved"][1] = 0
            self.assertFalse(handsfree.bar_visible("eDP-1"))
            monitor["reserved"][1] = 36
            shell.return_value = b'{"barVisible":false,"locked":false}'
            self.assertFalse(handsfree.bar_visible("eDP-1"))
            shell.return_value = None
            self.assertFalse(handsfree.bar_visible("eDP-1"))

    def test_call_recording_game_mute_lock_and_sleep(self):
        a = self.listener
        a.record = Mock(pid=92)
        self.gate.update([{"type": "PipeWire:Interface:Client", "id": 8,
                           "info": {"props": {"application.process.id": 92}}},
                          self.node("Stream/Input/Audio", **{"client.id": 8})])
        self.assertTrue(self.gate.allowed())
        self.gate.update([self.node("Stream/Input/Audio", 4, **{"application.process.id": 89})])
        self.assertIsNone(a.record)
        self.assertFalse(self.gate.allowed())
        self.gate.update([{"id": 3, "info": None}, {"id": 4, "info": None}])
        self.assertTrue(self.gate.allowed())
        for role in ("Communication", "Phone", "Game"):
            self.gate.update([self.node("Stream/Output/Audio", **{"media.role": role})])
            self.assertFalse(self.gate.allowed())
            self.gate.update([{"id": 3, "info": None}])
        for reason in ("Lock", "PrepareForSleep"):
            a.record = Mock()
            a.changed(None, None, None, None, reason, Mock(unpack=lambda: (True,)))
            self.assertIsNone(a.record)
        self.power.write_text('{"game":true}')
        self.assertFalse(self.gate.allowed())
        self.power.unlink()
        self.assertFalse(self.gate.allowed())
        self.power.write_text('{"game":false}')
        self.gate.objects[2]["info"]["params"]["Props"][0]["mute"] = True
        self.assertFalse(self.gate.allowed())

    def test_one_hit_opens_one_dashboard(self):
        a = self.listener
        child = a.detector = Mock()
        a.record = Mock(pid=88)
        with patch.object(handsfree.subprocess, "Popen") as start, patch.object(handsfree.GLib, "child_watch_add"):
            a.message(child, b"hit")
            self.assertIsNone(a.record)
            a.message(child, b"hit")
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0], [str(talk.HERE.parent / "bin/bro"), "bigbro"])

    def test_blocked_request_drops_final_and_releases_input(self):
        app = talk.Talk(Mock())
        app.allowed = lambda: True
        gate = app.gate = Mock(source=42)
        app.wake(42)
        app.emit.assert_called_once_with(arm=1, handsfree=True, wake=False)
        decoder = app.asr = Mock()
        app.record = Mock()
        gate.allowed.return_value = False
        app.transcript(decoder, {"endpoint": True})
        self.assertIsNone(app.record)
        gate.close.assert_called_once()
        app.emit.reset_mock()
        app.transcript(decoder, {"final": True, "text": "Send it"})
        app.emit.assert_not_called()

    def test_manual_mode_ignores_only_the_wake_preference(self):
        voice_setting.save(False, key="hey_bro")
        self.assertFalse(self.gate.allowed())
        self.gate.require_wake = False
        self.assertTrue(self.gate.allowed())
        self.gate.update([self.node("Stream/Output/Audio", **{"application.name": "BigBroVoice"})])
        self.assertFalse(self.gate.allowed())
        self.gate.update([self.node("Stream/Output/Audio", **{"media.role": "Phone"})])
        self.assertFalse(self.gate.allowed())
        self.gate.update([{"id": 3, "info": None}])
        self.power.write_text('{"game":true}')
        self.assertFalse(self.gate.allowed())

    def test_mixer_switch_blocks_taps_holds_and_followups_with_recovery(self):
        off = Path.home() / "mixer/microphone-off"
        off.parent.mkdir(exist_ok=True)
        off.touch()
        self.addCleanup(off.unlink, missing_ok=True)
        self.gate.require_wake = False
        self.assertFalse(self.gate.allowed())
        app = talk.Talk(Mock())
        app.allowed = lambda: True
        app.key_changed = Mock()
        for mode in ("tap", "hold", "follow"):
            if mode == "tap":
                app.event('{"listen":true}')
            elif mode == "hold":
                app.event('{"hold":true}')
                self.assertFalse(app.held)
            else:
                app.automatic = app.require_wake = True
                app.follow(app.turn)
            error = app.emit.call_args.kwargs["error"]
            self.assertIn("Microphone is off", error)
            self.assertIn("Top Shelf", error)
            self.assertIsNone(app.record)
            app.emit.reset_mock()

    def test_followup_owns_dot_until_release_and_stops_on_lost_frame(self):
        app = talk.Talk(Mock())
        app.allowed = lambda: True
        app.key_changed = Mock()
        app.capture = Mock(side_effect=lambda turn: setattr(app, "record", Mock(pid=92)))
        app.gate = Mock(source=42)
        app.require_wake = app.automatic = True
        app.wake(42)
        with patch.object(handsfree, "bar_visible", return_value=True):
            app.start(app.turn)
            app.capture.assert_not_called()
            token = app.dot
            self.assertEqual(handsfree.REQUEST.read_text().split()[0], token)
            handsfree.FRAME.write_text(f"{token} {time.time_ns() // 1_000_000} eDP-1")
            self.assertTrue(app.refresh_dot(token))
            app.capture.assert_called_once()
            self.assertTrue(app.refresh_dot(token))
            handsfree.FRAME.unlink()
            self.assertFalse(app.refresh_dot(token))
            self.assertIsNone(app.record)
            self.assertFalse(handsfree.REQUEST.exists())
            self.assertFalse(app.refresh_dot(token))

    def test_next_hit_goes_to_existing_window(self):
        a = self.listener
        a.record = Mock(pid=88)
        a.detector = Mock()
        with patch.object(talk, "window_open", return_value=True), patch.object(talk.subprocess, "Popen") as launch:
            a.message(a.detector, b"hit")
            launch.assert_not_called()
            app = talk.Talk(Mock())
            with patch.object(app, "listen") as listen:
                app.hit()
                app.hit()
                listen.assert_called_once_with(True)

    def test_stub_and_endpoint(self):
        # No decoder, recorder or output device. Discard the last incomplete frame.
        fixture = io.BytesIO(bytes(2560 * 3 + 7))
        detect = Mock(side_effect=[False, True])
        self.assertTrue(wake.listen(fixture, detect))
        self.assertEqual(fixture.tell(), 5120)
        self.assertFalse(wake.listen(fixture, lambda _: False))


class Room(unittest.TestCase):
    @staticmethod
    def recording(fan=0, music=0, voice=2000, words=((15, 38), (44, 66))):
        rng = random.Random(99)
        for frame in range(210):
            speaking = any(left <= frame < right for left, right in words)
            amplitude = voice * (.8 + .2 * math.sin(frame)) if speaking else 0
            beat = music * (1 + .18 * math.cos(frame * .44))
            pitch = 220 if frame % 20 < 10 else 330
            block = array("h")
            for i in range(640):
                t = (640 * frame + i) * math.tau / 16000
                sample = (fan * rng.uniform(-1, 1) + beat * (math.sin(pitch*t) + .4*math.sin(660*t))
                          + amplitude * (math.sin(155*t) + .35*math.sin(310*t)))
                block.append(max(-32768, min(32767, round(sample))))
            yield block.tobytes()

    def test_pause_after_last_word(self):
        for name, options in (("quiet", {}), ("fan", dict(fan=1800, voice=6200)),
                              ("music", dict(music=950, voice=5300)),
                              ("high", dict(fan=3500, voice=29000)), ("low", dict(fan=8, voice=92)),
                              ("gap", dict(words=((10, 26), (51, 66)))),
                              ("immediate", dict(words=((0, 66),)))):
            with self.subTest(room=name):
                endpoint = parakeet.Endpoint()
                end = next((i for i, block in enumerate(self.recording(**options), 1) if endpoint.feed(block)), 0)
                self.assertEqual((end - 66) * 40, 1200)

    def test_ignore_short_cough_and_room(self):
        for options in (dict(words=((15, 19),)), dict(words=(), fan=1800), dict(words=(), music=950)):
            with self.subTest(options=options):
                source = io.BytesIO(b"".join(self.recording(**options)))
                events = []
                with patch.object(parakeet, "recognize", return_value=lambda _: ""):
                    parakeet.listen(source, events.append, parakeet.Endpoint())
                self.assertEqual(source.tell(), 32000 * 8)
                self.assertEqual(events[-1], {"quiet": True})


if __name__ == "__main__":
    unittest.main()

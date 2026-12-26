#!/usr/bin/env python3
"""Simulate sign-in timing, late logins and safe fallback. No system calls to a session."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, mock_open, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dropin/lib"))
import signin_check as s

sys.path.insert(0, str(ROOT / "core/lib/notices"))
from model import Event, friendly

LAUNCH = "Display server starting...\nRunning: /usr/bin/X -seat seat0 vt2 -noreset -displayfd 16"
HUNG = s.Sample("stalled", "a" * 32, 90, 1)
SECOND = s.Sample("stalled", "b" * 32, 91, 20)
FAILED = s.Sample("failed", "a" * 32, 0, 1)
READY = s.Sample("ready")
USER = s.Sample("signed")
UNKNOWN = s.Sample("unknown")
PROMPT = s.Sample("prompt")
GOOD = dict(snapshot=14, boot="earlier", entry="proven", volume="41")
RESTORED = dict(GOOD, boot="boot")
PROPS = dict(LoadState="loaded", ActiveState="active", SubState="running", ControlGroup="/system.slice/sddm.service",
             InvocationID=HUNG.invocation, ExecMainStartTimestampMonotonic="1000000", MainPID="90",
             FreezerState="running")


class Base(unittest.TestCase):
    def stub(self, obj, name, **kwargs):
        change = patch.object(obj, name, **kwargs)
        self.addCleanup(change.stop)
        return change.start()

    def setUp(self):
        self.now = 1
        self.execute = self.stub(s, "command", side_effect=AssertionError("Unexpected command"))
        self.stub(s.time, "monotonic", side_effect=lambda: self.now)
        self.sleep = self.stub(s.time, "sleep", side_effect=self.tick)
        self.say = self.stub(s, "tell")
        self.clear = self.stub(s, "clear_start")
        self.stub(s.recovery, "hide_retry_cursor")
        self.frame = self.stub(s, "frame", return_value=None)
        self.pending = self.stub(s, "password_pending", return_value=False)
        self.processes = self.stub(s, "processes", return_value={90: "sddm", 100: "Xorg"})
        self.proof = self.stub(s.boot_target, "current_target", return_value=None)
        self.choose = self.stub(s.boot_target, "choose_target", return_value=GOOD)
        self.qualified = self.stub(s.boot_target, "rescue_supported", return_value=True)
        self.arm = self.stub(s.boot_target, "arm_once", return_value=True)
        self.cancel = self.stub(s.boot_target, "disarm_owned")

    def tick(self, duration):
        self.now += duration


class Observations(Base):
    def setUp(self):
        super().setUp()
        self.terminal = self.stub(s, "startup_console", return_value=True)
        self.log = LAUNCH
        self.props = PROPS.copy()
        self.rows = [{"class": "manager", "seat": None}]
        self.details = "Class=user\nType=wayland\nService=sddm\nSeat=seat0\nActive=yes\nState=active\n"
        self.execute.side_effect = self.cmd

    def cmd(self, *args):
        if args[0] == "journalctl":
            self.assertIn("_SYSTEMD_INVOCATION_ID=" + HUNG.invocation, args)
            self.assertIn("_PID=90", args)
            return self.log
        if args[:2] == ("loginctl", "list-sessions"):
            return json.dumps(self.rows)
        if args[:2] == ("loginctl", "show-session"):
            return self.details
        if args[:2] == ("systemctl", "show"):
            return "\n".join(f"{k}={v}" for k, v in self.props.items())
        self.fail(str(args))

    def test_display_launch_hung_and_greeter(self):
        self.assertEqual(s.sample(), HUNG)
        self.rows.append(dict(seat="seat0", **{"class": "greeter"}))
        self.assertEqual(s.sample().kind, "busy")
        self.log += "\nMessage received from greeter: Connect"
        self.assertEqual(s.sample(), READY)
        self.rows = []
        self.assertEqual(s.sample().kind, "busy")

    def test_prior_login_or_helper_vetoes_repair(self):
        for line in ("Display server started.", "Greeter starting...", "Authentication", "Autologin"):
            self.log = LAUNCH + "\n" + line
            self.assertEqual(s.sample().kind, "busy")
        self.log = LAUNCH
        self.processes.return_value[110] = "sddm-helper"
        self.assertEqual(s.sample().kind, "busy")

    def test_real_failed_service_requires_empty_group(self):
        self.props.update(ActiveState="failed", SubState="failed", MainPID="0")
        self.assertFalse(s.sample().failed)
        self.processes.return_value = {}
        self.assertEqual(s.sample(), FAILED)

    def test_fast_x_exit_needs_terminal_failure_and_no_helpers(self):
        self.processes.return_value = {90: "sddm"}
        self.assertFalse(s.sample().failed)
        self.log += "\nCould not start Display server on vt 2"
        self.assertEqual(s.sample(), HUNG)
        self.processes.return_value[103] = "sddm-helper"
        self.assertFalse(s.sample().failed)

    def test_console_prompt_before_login_prevents_action(self):
        self.terminal.return_value = False
        self.assertEqual(s.sample().kind, "busy")
        self.processes.assert_not_called()

    def test_password_and_session_preempt_all_other_probes(self):
        self.pending.return_value = True
        self.assertEqual(s.sample(), PROMPT)
        self.execute.assert_not_called()
        self.pending.return_value = False
        for seat, cls, expected in [(None, "user", "occupied"), ("seat1", "user", "occupied"),
                                    ("seat0", "user-early", "signed"), ("seat0", "user", "signed"),
                                    ("seat0", "lock-screen", "occupied")]:
            self.rows = [{"class": cls, "seat": seat}]
            self.assertEqual(s.sample().kind, expected)
        self.processes.assert_not_called()

    def test_only_authenticated_active_graphical_session_proves_a_snapshot(self):
        self.rows = [{"class": "user", "seat": "seat0", "session": "2"}]
        self.assertTrue(s.graphical_login())
        original = self.details
        for before, after in [("wayland", "tty"), ("sddm", "login"), ("yes", "no"),
                              ("active", "closing"), ("seat0", "seat1")]:
            self.details = original.replace(before, after)
            self.assertFalse(s.graphical_login())

    def test_stale_or_incomplete_evidence_is_never_a_hang(self):
        for log in ("", "Running: /usr/bin/X -displayfd 8", "Display server starting...\nRunning: compositor"):
            self.log = log
            self.assertEqual(s.sample(), UNKNOWN)
        self.log = LAUNCH
        self.props["InvocationID"] = "0" * 32
        self.assertEqual(s.sample(), UNKNOWN)
        self.execute.side_effect = subprocess.TimeoutExpired(["loginctl"], 1)
        self.assertEqual(s.sample(), UNKNOWN)
        self.assertFalse(s.graphical_login())


class Timing(Base):
    def test_text_choices_offer_a_next_step_without_retry_diagnostics(self):
        r = s.recovery
        entries = self.stub(s.boot_target, "menu_choices", return_value=(True, True))
        message = s.recovery_text(2)
        for expected in (r.SAFE, "Ctrl+Alt+Delete once", "Spare BrOS", "Ctrl+Alt+F2", r.LOG):
            self.assertIn(expected, message)
        self.assertLessEqual(max(map(len, message.splitlines())), 78)
        entries.return_value = False, True
        self.assertIn(r.SNAPSHOT + "\n    \n", s.recovery_text(3))
        self.assertNotIn("tested", s.recovery_text(3))
        entries.return_value = False, False
        short = s.recovery_text(0)
        for omitted in ("Ctrl+Alt+F", "Snapshots", "Spare BrOS", "cachyos"):
            self.assertNotIn(omitted, short)
        self.assertIn("Press Ctrl+Alt+Delete", short)
        for reason in ("twice", "incomplete", "manual", "previous"):
            self.assertEqual(r.page("more", reason, (False, True))[1], [r.HELP, r.LOG, r.QUIT])
            self.assertEqual(r.page("blocked", reason, (False, True))[1], [r.BLOCKED])
        self.assertIn(r.BLOCKED, s.recovery_text(0, False))
        self.assertIn("Sign in with text", r.BLOCKED)

    def test_shared_keyboard_menu_only_offers_real_choices(self):
        r = s.recovery
        for choices in [(False, False), (True, False), (False, True), (True, True)]:
            actions = r.page("home", "twice", choices)[2]
            self.assertEqual(actions, ["restart", "other", "more"] if any(choices) else ["restart", "more"])
            for index, action in enumerate(actions):
                frame = r.text_frame((80, 25), "home", "twice", choices, index).decode()
                for phrase in (r.SAFE, r.TITLE, r.GUIDE, r.KEYS, f"> {index+1}   {r.LABELS[action]}"):
                    self.assertIn(phrase, frame)
                for hidden in ("journalctl", "linux-", "Snapshots", "CachyOS"):
                    self.assertNotIn(hidden, frame)
            if any(choices):
                lines = r.page("other", "twice", choices)[1]
                self.assertEqual(lines, [r.MENU, r.LTS if choices[0] else r.SNAPSHOT])
        self.assertNotIn("twice", r.text_frame((80, 25), "more", "manual", choices, 0).decode())

    def test_repeated_failure_only_recommends_an_available_alternative(self):
        r = s.recovery
        for choices in ((False, False), (True, False), (False, True)):
            guide = r.AGAIN if any(choices) else r.NO_OTHER
            self.assertEqual(r.page("home", "manual", choices)[1], [r.SAFE, guide])
            self.assertEqual(r.page("hold", "manual", choices)[1], [r.SAFE, r.WAIT])
            for size in ((80, 25), (120, 33)):
                for view in ("home", "more", "other", "hold", "blocked"):
                    frame = r.text_frame(size, view, "manual", choices, 1).decode()
                    columns = re.findall(r"\x1b\[\d+;(\d+)H", frame)
                    self.assertEqual(set(columns), {"5"})
                    if view == "home":
                        self.assertIn(guide, frame)
                        self.assertIn("> 2   " + r.LABELS["other" if any(choices) else "more"], frame)
            self.assertTrue(r.greeting(2, choices, True).endswith(
                "    " + r.QUIT + "\n    \n    " + r.LOGIN + "\n\n"))

    def test_card_focus_is_a_chamfered_edge_over_the_same_dark_fill(self):
        from PIL import Image
        art = Image.new("RGBA", (1, 1))
        with patch.object(Image, "open", return_value=art):
            for w, h in ((1280, 800), (1920, 1080)):
                scale = h / 800
                x, y = w // 2 - round(317*scale), h // 2 + round(3*scale)
                first, second = [s.recovery.render((w, h), "home", "manual", (False, True), index)
                                 for index in (0, 1)]
                self.assertEqual(first.getpixel((w//2, y+round(40*scale))),
                                 second.getpixel((w//2, y+round(40*scale))))
                self.assertGreater(first.getpixel((w//2, y))[1], 220)
                self.assertLess(second.getpixel((w//2, y))[1], 90)
                self.assertLess(first.getpixel((x, y))[1], 90)

    def test_deferred_fbcon_binding_needs_idle_vt_output_and_a_confirmed_map(self):
        r = s.recovery
        terminal, fb = Mock(), Mock()
        valid = Mock(return_value=True)
        startup = self.stub(r, "startup_tty", return_value=True)
        mapping = self.stub(r, "console_map", side_effect=[(1, -1), (1, -1), (1, 0)])
        r.require_framebuffer(terminal, fb, valid)
        valid.assert_called_once_with()
        startup.assert_called_once_with(terminal)
        terminal.write.assert_called_once()
        self.assertIn(r.CONSOLE.encode(), terminal.write.call_args.args[0])
        self.assertEqual(self.sleep.call_count, 2)
        terminal.reset_mock()
        self.sleep.reset_mock()
        mapping.side_effect = None
        mapping.return_value = (1, 0)
        r.require_framebuffer(terminal, fb, valid)
        for current, safe, idle in [((1, 1), True, True), ((2, 0), True, True),
                                    ((1, -1), False, True), ((1, -1), True, False)]:
            mapping.return_value = current
            valid.return_value, startup.return_value = safe, idle
            with self.assertRaises(ValueError):
                r.require_framebuffer(terminal, fb, valid)
        terminal.write.assert_not_called()
        self.sleep.assert_not_called()
        valid.return_value = startup.return_value = True
        with self.assertRaises(ValueError):
            r.require_framebuffer(terminal, fb, valid)
        self.assertEqual(self.sleep.call_count, 8)
        terminal.write.assert_called_once()

    def test_mapping_is_signed_and_a_late_remap_prevents_frame_write(self):
        r = s.recovery
        ioctl = self.stub(r.fcntl, "ioctl", return_value=struct.pack("II", 1, 0xffffffff))
        self.assertEqual(r.console_map(9), (1, -1))
        ioctl.side_effect = [struct.pack("ii", 1, 0), struct.pack("ii", 1, 1)]
        self.stub(r, "startup_tty", return_value=True)
        self.stub(r, "geometry", return_value=(1280, 800, 5120))
        self.stub(r, "render")
        with patch("builtins.open", mock_open()) as file:
            with self.assertRaises(ValueError):
                r.paint(lambda: True, "home", "manual", (False, True), 1)
            file.return_value.write.assert_not_called()

    def test_only_supported_console_memory_layouts_are_painted(self):
        r = s.recovery
        ioctl = self.stub(r.fcntl, "ioctl")
        var = [1280, 800, 1280, 800, 0, 0, 32, 0, 16, 8, 0, 8, 8, 0, 0, 8, 0] + [0] * 23
        fixed = bytearray(128)
        struct.pack_into("4I", fixed, 24, 5184 * 800, 0, 0, 2)
        struct.pack_into("I", fixed, 48, 5184)
        ioctl.side_effect = [struct.pack("40I", *var), fixed]
        self.assertEqual(r.geometry(8), (1280, 800, 5184))
        for offset, value in [(4, 1), (6, 16), (8, 0), (34, 1), (0, 1297), (1, 801)]:
            unsupported = var.copy()
            unsupported[offset] = value
            ioctl.side_effect = [struct.pack("40I", *unsupported), fixed]
            with self.assertRaises(ValueError):
                r.geometry(8)

    def test_number_keys_arrows_enter_and_back_match_the_visible_rows(self):
        r = s.recovery
        frames = []
        def draw(terminal, view, selected):
            frames.append((view, selected))
            return True
        key = self.stub(r, "keypress")
        self.stub(r, "startup_tty", return_value=True)
        self.stub(r.select, "select", return_value=([10], [], []))
        self.stub(r.tty, "setcbreak")
        self.stub(r.termios, "tcgetattr", return_value="original")
        restore = self.stub(r.termios, "tcsetattr")
        with patch("builtins.open", mock_open()) as file:
            file.return_value.fileno.return_value = 10
            key.side_effect = [b"\x1b[A", b"\n", b"1", b"2", b"\x1b", b"3", b"2"]
            self.assertEqual(r.menu(lambda: True, draw, "twice", (False, True)), "text")
            self.assertEqual(frames, [("home", 0), ("home", 2), ("more", 0), ("home", 0),
                                      ("other", 0), ("home", 0), ("more", 0)])
            restore.assert_called_once_with(10, r.termios.TCSANOW, "original")
            key.side_effect = [b"\n", b"2"]
            self.assertEqual(r.menu(lambda: True, draw, "manual", (False, False)), "text")
            self.assertEqual(frames[-2:], [("home", 1), ("more", 0)])
            key.side_effect = [b"\n", b"\n"]
            self.assertEqual(r.menu(lambda: True, draw, "manual", (False, True)), "boot")
            self.assertEqual(frames[-2:], [("home", 1), ("other", 0)])
            key.side_effect = [b"\n", b"2"]
            self.assertEqual(r.menu(lambda: True, draw, "twice", (True, True), "hold"), "text")
            self.assertEqual(frames[-2:], [("hold", 2), ("more", 0)])

    def test_console_ownership_and_missing_active_terminal(self):
        self.execute.side_effect = None
        self.execute.return_value = "inactive"
        with patch.object(Path, "read_text") as active:
            for terminal, ok in (("tty2", True), ("tty3", False), ("tty1", True), ("", False)):
                active.return_value = terminal
                self.assertEqual(s.startup_console("Using VT 2\n" + LAUNCH), ok)
            self.execute.return_value = "active"
            active.return_value = "tty1"
            self.assertFalse(s.startup_console(LAUNCH))

    def test_slow_stop_preserves_grace_for_replacement(self):
        self.stub(s, "sample", side_effect=lambda: HUNG if self.now < 20 else SECOND)
        self.assertEqual(s.wait_for_result(previous=HUNG.invocation), SECOND)
        self.assertGreaterEqual(self.now, 35)
        self.frame.assert_called_once_with(SECOND, "retry")

    def test_two_observations_and_start_relative_deadline(self):
        self.stub(s, "sample", return_value=HUNG)
        self.assertEqual(s.wait_for_result(), HUNG)
        self.assertGreaterEqual(self.now, 16)
        self.now = 25
        self.assertEqual(s.wait_for_result(), HUNG)
        self.assertGreaterEqual(self.now, 26)

    def test_no_action_on_slow_gpu_if_ready_at_deadline(self):
        self.stub(s, "sample", side_effect=lambda: HUNG if self.now < 16 else READY)
        self.assertEqual(s.wait_for_result(), READY)

    def test_password_pause_and_stability_restart(self):
        self.stub(s, "sample", side_effect=lambda: PROMPT if 8 < self.now < 41 else HUNG)
        self.assertEqual(s.wait_for_result(), HUNG)
        self.assertGreaterEqual(self.now, 55)

    def test_continued_prompt_or_missing_data_stops(self):
        self.stub(s, "sample", return_value=PROMPT)
        self.assertEqual(s.wait_for_result(), PROMPT)
        self.assertLess(self.now, 130)

    def test_replaced_invocation_required(self):
        self.stub(s, "sample", return_value=HUNG)
        self.assertEqual(s.wait_for_result(previous=HUNG.invocation), UNKNOWN)


class UpdateGuard(Base):
    def setUp(self):
        super().setUp()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state = Path(root.name)
        self.stub(s, "UPDATES", new=self.state)
        self.execute.side_effect = None
        self.execute.return_value = "running"
        self.stub(s, "sessions", return_value="empty")
        self.busy = set()
        real = s.present
        self.stub(s, "present", side_effect=lambda p: real(p) if p.is_relative_to(self.state) else p in self.busy)
        self.auth = dict(channel="stable", tag="v2026.12.0", commit="a"*40, sequence=4,
                         selected=["steam", "welcome"], recovery="b"*64, pacman_conf_sha256="c"*64,
                         factory="d"*40, predecessor="e"*40)
        self.plan = dict(snapshot="7", uid=1000, recovery=self.auth["recovery"], predecessor="e"*40)
        self.controller = dict(snapshot="7", uid=1000, complete=True, predecessor="e"*40, factory="d"*40)
        self.journal = dict(phase="active", authorization=self.auth)
        for lock in ("legacy-activate.lock", "apply.lock"):
            (self.state / lock).touch(mode=0o600)
        self.record("journal", self.journal)
        self.record("pending", self.auth)
        self.record("recovery-plan", self.plan)
        self.record("legacy-controller", self.controller)

    def record(self, name, data):
        s.write(self.state / (name + ".json"), json.dumps(data))

    def test_retained_finished_legacy_marker_only(self):
        for phase in ("active", "restored"):
            self.record("journal", dict(self.journal, phase=phase))
            self.assertTrue(s.can_restart_machine())
        for phase in ("prepared", "packages-applied", "restoring", "staged", None):
            self.record("journal", dict(self.journal, phase=phase))
            self.assertFalse(s.can_restart_machine())
        (self.state / "journal.json").unlink()
        self.assertFalse(s.can_restart_machine())
        (self.state / "pending.json").unlink()
        self.assertTrue(s.can_restart_machine())

    def test_active_before_desktop_completion_and_unfinished_factory_veto(self):
        self.record("legacy-controller", dict(self.controller, complete=False))
        self.assertFalse(s.can_restart_machine())
        (self.state / "legacy-controller.json").unlink()
        self.assertFalse(s.can_restart_machine())
        (self.state / "pending.json").unlink()
        self.assertTrue(s.can_restart_machine())

    def test_unmatched_transaction_or_recovery_plan_veto(self):
        for key, other in (("tag", "v2026.12.1"), ("commit", "f"*40), ("recovery", "1"*64),
                           ("sequence", 5), ("selected", ["welcome"]), ("factory", "1"*40)):
            self.record("pending", dict(self.auth, **{key: other}))
            self.assertFalse(s.can_restart_machine(), key)
        self.record("pending", self.auth)
        for key, other in (("snapshot", "8"), ("predecessor", "3"*40), ("uid", 1001), ("recovery", "4"*64)):
            self.record("recovery-plan", dict(self.plan, **{key: other}))
            self.assertFalse(s.can_restart_machine(), key)

    def test_malformed_and_untrusted_records_veto(self):
        for name in ("journal", "legacy-controller", "pending", "recovery-plan"):
            path = self.state / (name + ".json")
            good = path.read_text()
            duplicate = json.dumps({next(iter(json.loads(good))): "bad"})[:-1] + "," + good[1:]
            for bad in ("{", "null", "{}", duplicate):
                s.write(path, bad)
                self.assertFalse(s.can_restart_machine(), name)
            s.write(path, good, public=True)
            self.assertFalse(s.can_restart_machine())
            s.write(path, good)
        self.assertTrue(s.can_restart_machine())

    def test_live_locks_and_shutdown_still_win(self):
        for name in ("legacy-activate.lock", "apply.lock"):
            with (self.state / name).open("rb") as stream:
                s.fcntl.flock(stream, s.fcntl.LOCK_EX)
                self.assertFalse(s.can_restart_machine())
        for path in ("/var/lib/pacman/db.lck", "/run/systemd/shutdown/scheduled"):
            self.busy = {Path(path)}
            self.assertFalse(s.can_restart_machine())
        self.busy.clear()
        self.record("promotion", {})
        self.assertFalse(s.can_restart_machine())

    def test_a_finished_update_may_start_softly_but_never_restarts_by_itself(self):
        self.record("promotion", {})
        for code, allowed in ((0, True), (1, False)):
            with patch.object(s.subprocess, "run", return_value=subprocess.CompletedProcess([], code)) as ask, s.ExitStack() as locks:
                self.assertEqual(s.updates_clear(locks, first_start=True), allowed)
                self.assertIn("promotion-runtime", str(ask.call_args.args[0][2]))
                self.assertFalse(s.updates_clear(locks))
        # The journal still has to agree.
        with patch.object(s.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)), s.ExitStack() as locks:
            self.record("journal", {"phase": "applying"})
            self.assertFalse(s.updates_clear(locks, first_start=True))


class Actions(Base):
    def setUp(self):
        super().setUp()
        self.observation = self.stub(s, "sample", return_value=HUNG)
        self.execute.side_effect = None
        self.props = self.stub(s, "unit", side_effect=[PROPS, dict(PROPS, ActiveState="deactivating")])
        self.empty = self.stub(s, "sessions", return_value="empty")
        self.handle = self.stub(s.os, "pidfd_open", return_value=600)
        self.signals = self.stub(s.signal, "pidfd_send_signal")
        self.proc = self.stub(s, "process_state", side_effect=["S", "T", "T"])
        self.close = self.stub(s.os, "close")

    def test_stall_only_restarts_display_manager(self):
        self.assertTrue(s.retry(HUNG))
        self.assertEqual(self.execute.call_args_list, [
            call("plymouth", "quit"), call("systemctl", "--no-block", "restart", s.UNIT)])
        self.handle.assert_called_once_with(HUNG.pid)
        self.assertEqual(self.signals.call_args_list, [
            call(600, s.signal.SIGSTOP), call(600, s.signal.SIGCONT)])
        self.close.assert_called_once_with(600)

    def test_user_wins_every_late_race(self):
        for index, event in enumerate([USER, PROMPT, UNKNOWN, USER]):
            self.observation.side_effect = [HUNG] * index + [event]
            self.props.side_effect = [PROPS]
            self.proc.side_effect = ["S", "T", "T"]
            self.assertFalse(s.retry(HUNG))
        self.assertFalse(any("restart" in c.args for c in self.execute.call_args_list))
        self.assertEqual(self.signals.call_args_list[-1], call(600, s.signal.SIGCONT))

    def test_dont_thaw_another_services_freeze(self):
        self.props.side_effect = [dict(PROPS, FreezerState="frozen")]
        self.assertFalse(s.retry(HUNG))
        self.execute.assert_not_called()
        self.signals.assert_not_called()

    def test_pending_signal_timeout_cannot_restart(self):
        self.proc.side_effect = ["S"] * 11
        self.assertFalse(s.retry(HUNG))
        self.execute.assert_not_called()
        self.assertEqual(self.signals.call_args_list[-1], call(600, s.signal.SIGCONT))

    def test_pid_replaced_before_hold(self):
        self.props.side_effect = [dict(PROPS, MainPID="201")]
        self.assertFalse(s.retry(HUNG))
        self.signals.assert_not_called()

    def test_restart_error_releases_our_hold(self):
        self.execute.side_effect = [None, subprocess.TimeoutExpired("systemctl", 2)]
        with self.assertRaises(subprocess.TimeoutExpired):
            s.retry(HUNG)
        self.assertEqual(self.signals.call_args_list[-1], call(600, s.signal.SIGCONT))

    def test_failed_unit_starts_without_restart(self):
        self.stub(s, "startup_console", return_value=True)
        self.observation.return_value = FAILED
        self.props.side_effect = [dict(PROPS, ActiveState="inactive")]
        self.assertTrue(s.retry(FAILED))
        self.assertEqual(self.execute.call_args_list[-1], call("systemctl", "--no-block", "start", s.UNIT))

    def test_previous_sddm_crash_cannot_spend_the_one_retry(self):
        self.props.side_effect = [dict(PROPS, NRestarts="1"), dict(PROPS, ActiveState="deactivating")]
        self.assertTrue(s.retry(HUNG))
        self.assertEqual(self.execute.call_args_list[-2], call("systemctl", "reset-failed", s.UNIT))

    def test_tty3_and_late_login(self):
        self.stub(s, "show_menu", return_value=False)
        self.execute.return_value = "active"
        self.observation.side_effect = [HUNG] * 4 + [USER]
        s.console(HUNG)
        self.assertEqual(self.execute.call_args_list[-1], call("systemctl", "--no-block", "start", "getty@tty3.service"))
        self.observation.side_effect = None
        s.console(HUNG)
        self.assertEqual(self.execute.call_args_list[-1], call("chvt", "3"))

    def test_user_reboot_only_on_fresh_failure_and_unoccupied_console(self):
        menu = self.stub(s.recovery, "menu", return_value="restart")
        self.stub(s.boot_target, "menu_choices", return_value=(False, True))
        safe = self.stub(s, "can_restart_machine", return_value=True)
        with patch.object(Path, "read_text", return_value="tty1"):
            for late in (USER, READY, PROMPT, UNKNOWN):
                self.observation.side_effect = [HUNG, late, late]
                self.assertTrue(s.show_menu(HUNG, "twice"))
                self.execute.assert_not_called()
            self.observation.side_effect = None
            safe.return_value = False
            menu.side_effect = ["restart", "text"]
            self.assertFalse(s.show_menu(HUNG, "twice"))
            self.execute.assert_not_called()
            menu.side_effect = ["restart"]
            safe.return_value = True
            self.assertTrue(s.show_menu(HUNG, "twice"))
            self.execute.assert_called_once_with("systemctl", "--no-block", "--check-inhibitors=yes", "reboot", timeout=4)
            self.arm.assert_not_called()

    def test_bad_renderer_keeps_keyboard_menu_in_text_until_exit(self):
        r = s.recovery
        self.stub(s.boot_target, "menu_choices", return_value=(False, False))
        self.stub(s, "can_restart_machine", return_value=False)
        self.stub(r, "startup_tty", return_value=True)
        self.stub(s.os, "get_terminal_size", return_value=(80, 25))
        font = self.stub(s, "larger_font")
        renderer = self.stub(s, "draw_frame", side_effect=OSError("missing framebuffer"))
        terminal = Mock()
        def navigate(valid, draw, reason, choices, view):
            self.assertEqual(view, "hold")
            self.assertTrue(draw(terminal, view, 1))
            self.assertIn(r.WAIT.encode(), terminal.write.call_args.args[0])
            self.assertTrue(draw(terminal, "more", 0))
            self.assertIn(r.LOG.encode(), terminal.write.call_args.args[0])
            return "text"
        self.stub(r, "menu", side_effect=navigate)
        with patch.object(Path, "read_text", return_value="tty1"):
            self.assertFalse(s.show_menu(HUNG, "twice"))
        font.assert_called_once_with("1")
        renderer.assert_called_once()
        self.assertNotIn(r.REBOOT, s.recovery_text(0, False))

    def test_renderer_timeout_kills_only_child_and_falls_back(self):
        self.frame.return_value = 123
        self.stub(s.select, "select", return_value=([], [], []))
        kill = self.stub(s.os, "kill")
        wait = self.stub(s.os, "waitpid")
        self.assertFalse(s.draw_frame(HUNG, "home"))
        kill.assert_called_once_with(123, s.signal.SIGKILL)
        wait.assert_called_once_with(123, s.os.WNOHANG)


class Decision(Base):
    def setUp(self):
        super().setUp()
        self.wait = self.stub(s, "wait_for_result", side_effect=[HUNG, SECOND])
        self.retry = self.stub(s, "retry", return_value=True)
        self.console = self.stub(s, "console")
        self.observation = self.stub(s, "sample", return_value=SECOND)
        self.shutdown = self.stub(s, "can_restart_machine", return_value=True)
        self.login = self.stub(s, "graphical_login", return_value=False)
        self.saved = []
        self.report = Mock()
        self.state = {"good": [GOOD]}

    def check(self):
        return s.check("boot", self.state, lambda value: self.saved.append(deepcopy(value)), self.report)

    def test_the_start_is_cleared_only_once_sign_in_works(self):
        for seen, cleared in (([READY], True), ([HUNG, READY], True), ([HUNG, SECOND], False), ([UNKNOWN], False)):
            self.clear.reset_mock()
            self.state = {}
            self.wait.side_effect = seen
            self.check()
            self.assertEqual(self.clear.mock_calls, [call(True)] if cleared else [])

    def test_no_replay_this_boot(self):
        self.state["boot"] = "boot"
        self.assertEqual(self.check(), "already-checked")
        self.wait.assert_not_called()

    def test_soft_restart_begins_a_new_check(self):
        state = {"boot": "boot"}
        self.wait.side_effect = [READY]
        self.assertEqual(s.check("boot", state, state.update, self.report, 1), "ready")
        self.assertEqual(state["boot"], "boot")
        self.assertEqual(state["soft_count"], 1)
        self.assertEqual(s.check("boot", state, state.update, self.report, 1), "already-checked")
        self.wait.assert_called_once()

    def test_single_retry_and_visible_result(self):
        self.wait.side_effect = [HUNG, READY]
        self.assertEqual(self.check(), "retried")
        self.report.assert_called_once_with("retried")
        self.retry.assert_called_once_with(HUNG)
        self.wait.assert_called_with(previous=HUNG.invocation)
        self.assertEqual([p["phase"] for p in self.saved], ["pending", "retry", "ready"])
        self.choose.assert_not_called()

    def test_login_during_retry_aborts_escalation(self):
        self.retry.return_value = False
        self.observation.return_value = USER
        self.assertEqual(self.check(), "signed")
        self.report.assert_not_called()
        self.choose.assert_not_called()
        self.console.assert_not_called()

    def test_signed_graphical_user_after_one_retry(self):
        self.wait.side_effect = [HUNG, USER]
        self.login.return_value = True
        self.assertEqual(self.check(), "retried")
        self.report.assert_called_once_with("retried")

    def test_last_sample_from_new_invocation_cannot_cut_grace_short(self):
        self.wait.side_effect = [HUNG, UNKNOWN]
        self.observation.return_value = SECOND
        self.assertEqual(self.check(), "unknown")
        self.console.assert_not_called()
        self.arm.assert_not_called()

    def test_missing_or_unqualified_fallback_offers_choices(self):
        self.qualified.return_value = False
        self.assertEqual(self.check(), "choices")
        self.arm.assert_not_called()
        self.console.assert_called_once_with(SECOND)
        self.assertIsNone(self.saved[-1]["target"])

    def test_restart_from_choices_cannot_rearm_retry(self):
        self.state["good"] = []
        self.console.side_effect = lambda *_: self.assertTrue(self.saved[-1]["retry_spent"])
        self.assertEqual(self.check(), "choices")
        self.wait.side_effect = [HUNG, UNKNOWN, HUNG, READY]
        for boot in ("next", "uncertain", "again", "working"):
            s.check(boot, self.saved[-1], lambda data: self.saved.append(deepcopy(data)), self.report)
        self.retry.assert_called_once_with(HUNG)
        self.console.assert_called_with(HUNG, "manual")
        self.assertNotIn("retry_spent", self.saved[-1])
        self.arm.assert_not_called()

    def test_no_target_never_mutates_firmware(self):
        self.state["good"] = []
        self.assertEqual(self.check(), "choices")
        self.choose.assert_not_called()
        self.qualified.assert_not_called()
        self.arm.assert_not_called()

    def test_one_measured_route_with_persistent_budget_precedes_reboot(self):
        def armed(target):
            self.assertEqual(self.saved[-1]["phase"], "trying-previous")
            self.assertEqual(self.saved[-1]["target"], target)
            return True
        self.arm.side_effect = armed
        self.execute.side_effect = None
        self.assertEqual(self.check(), "trying-previous")
        self.execute.assert_called_once_with("systemctl", "--no-block", "--check-inhibitors=yes", "reboot", timeout=4)
        self.cancel.assert_not_called()

    def test_late_session_cancels_previous_boot(self):
        self.shutdown.side_effect = [True, False]
        self.assertEqual(self.check(), "choices")
        self.cancel.assert_called_once_with(GOOD)
        self.execute.assert_not_called()

    def test_update_or_inhibitor_wins(self):
        self.shutdown.return_value = False
        self.assertEqual(self.check(), "choices")
        self.arm.assert_not_called()

    def test_failed_reboot_cancels_owned_request(self):
        self.execute.side_effect = subprocess.CalledProcessError(1, "reboot")
        self.assertEqual(self.check(), "choices")
        self.cancel.assert_called_once_with(GOOD)

    def test_after_attempt_no_second_reboot_even_on_wrong_root(self):
        self.state.update(phase="trying-previous", target=GOOD)
        self.assertEqual(self.check(), "choices")
        self.console.assert_called_once_with(HUNG, "previous")
        self.retry.assert_not_called()
        self.arm.assert_not_called()

    def test_previous_snapshot_report_and_authentication(self):
        self.state.update(phase="trying-previous", target=GOOD)
        self.proof.return_value = RESTORED
        self.wait.side_effect = [READY]
        self.login.side_effect = [False, True]
        self.assertEqual(self.check(), "previous")
        self.assertEqual(self.saved[-1]["good"], [RESTORED])
        self.assertEqual(self.saved[-1]["target"], GOOD)
        self.report.assert_called_once_with("previous")
        self.wait.side_effect = [HUNG, SECOND]
        self.assertEqual(s.check("next", self.saved[-1], Mock(), self.report), "choices")
        self.arm.assert_not_called()
        self.retry.assert_not_called()

    def test_only_the_same_verified_normal_desktop_resets_a_rescue(self):
        target = dict(GOOD, machine="m", fs="disk", esp="boot-disk")
        normal = dict(target, entry="main", snapshot=None, boot="boot")
        self.state.update(phase="ready", target=target)
        for proof, login, remaining in [
                (None, True, target), (normal, False, target),
                (dict(normal, machine="different"), True, target),
                (dict(normal, fs="different"), True, target),
                (dict(normal, esp="different"), True, target),
                (dict(normal, boot="stale"), True, target),
                (normal, True, None)]:
            with self.subTest(proof=proof, login=login):
                self.proof.return_value = proof
                self.wait.side_effect = [READY]
                self.login.return_value = login
                self.assertEqual(self.check(), "manual")
                self.assertEqual(self.saved[-1]["target"], remaining)
        self.arm.assert_not_called()

    def test_greeter_alone_cannot_qualify_snapshot(self):
        self.proof.return_value = RESTORED
        self.wait.side_effect = [READY]
        self.assertEqual(self.check(), "ready")
        self.assertEqual(self.saved[-1]["good"], [GOOD])
        self.report.assert_not_called()

    def test_previous_incomplete_or_manual_notice(self):
        for phase, message in [("choices", "manual"), ("pending", "interrupted")]:
            self.state.update(phase=phase)
            self.wait.side_effect = [READY]
            self.assertEqual(self.check(), message)
            self.report.assert_called_with(message)

    def test_unknown_occupied_and_prompt_leave_everything_alone(self):
        for kind in ("unknown", "occupied", "prompt", "busy"):
            self.wait.side_effect = [s.Sample(kind)]
            self.assertEqual(self.check(), kind)
        self.retry.assert_not_called()
        self.console.assert_not_called()
        self.arm.assert_not_called()

    def test_stuck_restart_job_cannot_escalate(self):
        self.wait.side_effect = [HUNG, UNKNOWN]
        self.observation.return_value = HUNG
        self.assertEqual(self.check(), "choices")
        self.console.assert_called_once_with(HUNG, "incomplete")
        self.choose.assert_not_called()

    def test_notice_wording_and_bounded_public_result(self):
        for key, phrase in [("retried", "second try"), ("previous", "one boot"),
                            ("manual", "last try"), ("interrupted", "last startup")]:
            card = friendly(Event("sign-in", "info", key))
            self.assertEqual(card.source, "Sign-in")
            self.assertIn(phrase, card.title + card.step)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "result"
            s.write(path, "retried\n", public=True)
            self.assertEqual(path.read_text(), "retried\n")
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            self.assertEqual(list(path.parent.iterdir()), [path])


class LastPicture(unittest.TestCase):
    """The kernel's own picture memory holds an old frame of the splash. It showed after sign-in on 2026-12-24."""
    def clear(self, graphics, printed, text):
        r = s.recovery
        with tempfile.TemporaryDirectory() as temp:
            top, opened = Path(temp), []
            for name in ("dev", "consoles/vtcon0", "consoles/vtcon1", "screens/fb0"):
                (top / name).mkdir(parents=True)
            (top / "consoles/vtcon0/name").write_text("(S) dummy device\n")
            (top / "consoles/vtcon1/name").write_text("(M) frame buffer device\n" if printed else "(S) dummy device\n")
            (top / "screens/fb0/stride").write_text("64\n")
            (top / "screens/fb0/virtual_size").write_text("16,32\n")
            (top / "dev/fb0").write_bytes(b"\x20" * 64 * 32)
            (top / "dev/tty0").touch()
            (top / "dev/tty1").write_bytes(b"")
            real = os.open

            def note(path, flags, *rest, **kwargs):
                opened.append((Path(path).name, flags))
                return real(path, flags, *rest, **kwargs)
            with patch.object(r, "DEVICES", top / "dev"), patch.object(r, "CONSOLES", top / "consoles"), \
                    patch.object(r, "SCREENS", top / "screens"), patch.object(r.os, "open", side_effect=note), \
                    patch.object(r.fcntl, "ioctl", return_value=struct.pack("i", graphics)):
                r.clear_start(text)
            for name, flags in opened:
                self.assertTrue(flags & os.O_NOCTTY, name + " would become the service's own, and sign-in would fail")
            return not any((top / "dev/fb0").read_bytes()), (top / "dev/tty1").read_bytes()

    def test_a_quiet_start_leaves_no_picture(self):
        self.assertEqual(self.clear(graphics=0, printed=False, text=False), (True, b""))

    def test_words_someone_may_be_reading_stay(self):
        self.assertEqual(self.clear(graphics=0, printed=True, text=True), (False, b""))

    def test_sign_in_empties_the_console_and_hides_its_cursor(self):
        for printed in (False, True):
            black, wrote = self.clear(graphics=1, printed=printed, text=True)
            self.assertTrue(black)
            self.assertEqual(wrote, b"\033[?25l\033[H\033[2J\033[3J")


class PowerCut(Exception):
    pass


class StartRecord(unittest.TestCase):
    """What puts the loader's count of missed starts back to 0. Logins are a script of (seconds, desktop up)."""

    def run_start(self, count, *, counted=True, ready=True, logins=(), stop=None, cut=None, cmdline="rw quiet",
                  newest=None, point=None, unproven=False):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            starts, seen = temp / "BrOSStart", temp / "BrOSStartCounted"
            if count is not None:
                starts.write_bytes(b"\x07\0\0\0" + bytes([count]) + (struct.pack("<I", point) if point is not None else b""))
            if unproven:
                (temp / s.UNPROVEN).touch()
            if counted:
                seen.write_bytes(b"\6\0\0\0" + bytes([counted]))
            clock = [0.0]
            script = list(logins)

            def up():
                return next((state for at, state in reversed(script) if clock[0] >= at), False)

            def wait(readers, _w, _x, limit):
                changes = [at for at, _ in script if at > clock[0]]
                moments = changes + [at for at in (stop, cut) if at is not None] + ([clock[0] + limit] if limit else [])
                self.assertTrue(moments, "waits forever with nothing left to happen")
                clock[0] = min(moments)
                if clock[0] == cut:
                    raise PowerCut
                if clock[0] == stop:
                    return [readers[0]], [], []
                return ([readers[1]] if clock[0] in changes else []), [], []

            real = Path.read_text
            whole = lambda path, flags, *mode: opened(path, flags | (os.O_TRUNC if flags & os.O_CREAT else 0), *mode)
            opened = os.open
            with patch.object(s, "STARTS", starts), patch.object(s, "COUNTED", seen), patch.object(s, "LOG", temp), \
                    patch.object(s.os, "open", whole), contextlib.suppress(PowerCut), \
                    patch.object(s, "graphical_login", side_effect=up), \
                    patch.object(s, "session_events", return_value=99), patch.object(s.os, "read"), \
                    patch.object(s.time, "monotonic", side_effect=lambda: clock[0]), patch.object(s.time, "sleep"), \
                    patch.object(s.select, "select", side_effect=wait), patch.object(s.fcntl, "ioctl"), \
                    patch.object(s.Path, "read_text", lambda p, *a, **k: cmdline if str(p) == "/proc/cmdline" else real(p, *a, **k)):
                s.start_record(ready, newest)
            self.record = starts.read_bytes()[4:] if starts.exists() else None
            self.unproven = (temp / s.UNPROVEN).exists()
            return self.record[0] if self.record else None, clock[0]

    def test_a_desktop_that_stays_a_minute_clears_the_count(self):
        self.assertEqual(self.run_start(1, logins=[(5, True)]), (0, 65))
        self.assertEqual(self.run_start(3, ready=False, logins=[(500, True)]), (0, 560))

    def test_the_first_good_start_creates_the_record(self):
        self.assertEqual(self.run_start(None, counted=False, logins=[(5, True)]), (0, 65))

    def test_an_orderly_shutdown_counts_as_good(self):
        self.assertEqual(self.run_start(1, stop=300)[0], 0)
        self.assertEqual(self.run_start(1, logins=[(5, True)], stop=20)[0], 0)
        self.assertEqual(self.run_start(1, logins=[(5, True), (30, False)], stop=31)[0], 0)

    def test_a_desktop_that_falls_back_to_sign_in_does_not(self):
        self.assertEqual(self.run_start(1, logins=[(5, True), (9, False)], stop=60)[0], 1)
        self.assertEqual(self.run_start(1, ready=False, stop=60)[0], 1)
        self.assertEqual(self.run_start(1, logins=[(5, True), (9, False), (20, True)])[0], 0)

    def test_only_the_counted_normal_start_is_judged(self):
        self.assertEqual(self.run_start(0), (0, 0))
        self.assertEqual(self.run_start(2, counted=False), (2, 0))
        self.assertEqual(self.run_start(None, counted=False, cmdline="rootflags=subvol=/@/.snapshots/9/snapshot"), (None, 0))

    def test_a_good_start_names_the_newest_restore_point_for_a_loader_that_reads_it(self):
        self.run_start(1, counted=2, newest=56, logins=[(5, True)])
        self.assertEqual(self.record, b"\0\x38\0\0\0")
        self.run_start(1, counted=1, newest=56, logins=[(5, True)])
        self.assertEqual(self.record, b"\0")
        self.run_start(1, counted=2, newest=None, logins=[(5, True)])
        self.assertEqual(self.record, b"\0")
        self.run_start(1, counted=2, newest=56, ready=False, stop=60)
        self.assertEqual(self.record, b"\1")

    def test_a_cut_of_power_after_sign_in_is_forgiven_once_in_a_row(self):
        for logins, cut in (((), 3600), ([(5, True)], 30)):
            with self.subTest(cut=cut):
                changed = dict(counted=2, point=56, newest=58, logins=logins, cut=cut)
                self.run_start(1, **changed)
                self.assertEqual((self.record, self.unproven), (b"\0\x38\0\0\0", True), "the number must not move")
                self.run_start(1, unproven=True, **changed)
                self.assertEqual((self.record, self.unproven), (b"\2\x38\0\0\0", True), "both count now")
        self.run_start(1, counted=2, point=56, newest=58, unproven=True, logins=[(5, True)])
        self.assertEqual((self.record, self.unproven), (b"\0\x3a\0\0\0", False))

    def test_an_update_makes_its_first_start_count(self):
        for before, after in ((None, b"\0\x38\0\0\0"), (b"\0", b"\0\x38\0\0\0"), (b"\2", b"\0\x38\0\0\0"),
                              (b"\0\x20\0\0\0", b"\0\x20\0\0\0")):
            with self.subTest(before=before), tempfile.TemporaryDirectory() as temp:
                starts, opened = Path(temp) / "BrOSStart", os.open
                if before is not None:
                    starts.write_bytes(b"\7\0\0\0" + before)
                whole = lambda path, flags, *mode: opened(path, flags | (os.O_TRUNC if flags & os.O_CREAT else 0), *mode)
                with patch.object(s, "STARTS", starts), patch.object(s, "COUNTED", Path(temp) / "none"), \
                        patch.object(s.os, "open", whole), patch.object(s.os, "geteuid", return_value=0), \
                        patch.object(s.fcntl, "ioctl"), patch.object(s.sys, "argv", ["check", "updated", "57"]):
                    self.assertEqual(s.main(), 0)
                self.assertEqual(starts.read_bytes(), b"\7\0\0\0" + after)

    def test_a_cut_of_power_before_sign_in_is_not_forgiven(self):
        self.run_start(1, counted=2, point=56, newest=58, ready=False, cut=30)
        self.assertEqual((self.record, self.unproven), (b"\1\x38\0\0\0", False))

    def test_a_desktop_that_ends_at_once_is_a_failed_start_at_once(self):
        self.run_start(1, counted=2, point=56, newest=58, logins=[(5, True), (9, False)], cut=300)
        self.assertEqual(self.record, b"\1\x38\0\0\0")

    def test_only_a_desktop_that_stays_moves_the_number(self):
        for logins in ((), [(5, True)]):
            self.run_start(1, counted=2, point=56, newest=58, logins=logins, stop=30)
            self.assertEqual((self.record, self.unproven), (b"\0\x38\0\0\0", False))

    def test_the_newest_restore_point(self):
        with tempfile.TemporaryDirectory() as temp:
            points = Path(temp)
            with patch.object(s, "RESTORE_POINTS", points):
                self.assertEqual(s.newest_restore_point(), 0)
                for name in ("9", "10", "2", "notes", "11.old"):
                    (points / name).mkdir()
                self.assertEqual(s.newest_restore_point(), 10)
            with patch.object(s, "RESTORE_POINTS", points / "none"):
                self.assertIsNone(s.newest_restore_point())

    def test_the_number_is_read_before_anyone_can_change_the_system(self):
        order = []
        for soft, expected in (("0", 57), ("1", 41)):
            with tempfile.TemporaryDirectory() as temp, patch.object(s.os, "geteuid", return_value=0), \
                    patch.object(s.sys, "argv", ["check"]), patch.object(s, "command", return_value=soft), \
                    patch.object(s, "RUNTIME", Path(temp)), patch.object(s, "LOG", Path(temp) / "log"), \
                    patch.object(s, "private_directory", lambda path, mode: path.mkdir(exist_ok=True)), \
                    patch.object(s, "newest_restore_point", side_effect=lambda: order.append("read") or 57), \
                    patch.object(s, "recorded_restore_point", return_value=41), \
                    patch.object(s, "check", side_effect=lambda *a: order.append("check") or "ready"), \
                    patch.object(s, "start_record") as recorded, patch("builtins.print"), \
                    patch.object(s, "clear_start") as cleared:
                self.assertEqual(s.main(), 0)
                cleared.assert_called_once_with()
                recorded.assert_called_once_with(True, expected)
        self.assertEqual(order, ["read", "check", "check"])

    def test_keeping_a_copy_ends_the_recovery(self):
        for before, after in ((b"\1", b"\0"), (b"\0\x38\0\0\0", b"\0"), (None, None)):
            with tempfile.TemporaryDirectory() as temp:
                starts = Path(temp) / "BrOSStart"
                if before:
                    starts.write_bytes(b"\7\0\0\0" + before)
                written = []
                with patch.object(s.os, "geteuid", return_value=0), patch.object(s.sys, "argv", ["check", "kept"]), \
                        patch.object(s, "STARTS", starts), patch.object(s, "COUNTED", Path(temp) / "none"), \
                        patch.object(s, "LOG", Path(temp)), \
                        patch.object(s.fcntl, "ioctl"), patch("builtins.print"), \
                        patch.object(s.os, "write", side_effect=lambda fd, data: written.append(data)):
                    self.assertEqual(s.main(), 0)
                self.assertEqual(written, [b"\7\0\0\0" + after] if after else [])

    def test_a_second_try_is_reported(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(s, "TRIED", Path(temp) / "BrOSStartTried"):
            self.assertFalse(s.second_try())
            for value, expected in ((1, False), (2, True)):
                s.TRIED.write_bytes(b"\6\0\0\0" + bytes([value]))
                self.assertEqual(s.second_try(), expected)

    def test_a_new_login_wakes_the_watch(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(s, "SESSIONS", Path(temp)), s.ExitStack() as scope:
            events = s.session_events(scope)
            self.assertFalse(s.select.select([events], [], [], 0)[0])
            (Path(temp) / ".tmp").touch()
            (Path(temp) / ".tmp").rename(Path(temp) / "3")
            self.assertTrue(s.select.select([events], [], [], 5)[0])


if __name__ == "__main__":
    unittest.main()

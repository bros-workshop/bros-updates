"""The presenter's guards: it shows a Show Off stage on your desktop, and can never take one for the other.

    python3 -I showoff/test/test_presenter.py     (builds the tool in a temp dir; no compositor, no display)

Both "compositors" are bare AF_UNIX listeners in temp directories, and every case asks the listeners whether anything
connected to them. Nothing here looks for, names or goes near a real session: the tool gets an empty environment, and
the one rule about /run/user/<uid> is proved on a test build that has a stand-in directory for /run/user. What the
tool does on a real stage and a real desktop is tried in the sealed rig, not here.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
import re
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

COMP = Path(__file__).resolve().parents[1]
SOURCE = COMP / "tools" / "presenter.c"
HEADER = COMP / "tools" / "stage_guard.h"
MARKER = ".bro-showoff-stage"
REFUSED = 64
CANNOT = 3


def missing_tool() -> str:
    for tool in ("make", "cc", "wayland-scanner", "pkg-config"):
        if not shutil.which(tool):
            return f"{tool} is not here"
    for lib in ("wayland-client", "gbm", "libdrm"):
        if subprocess.run(["pkg-config", "--exists", lib]).returncode:
            return f"the {lib} development files are not here"
    return ""


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="presenter-")
        cls.addClassCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve()
        build = top / "build"
        cls.make("presenter", f"BUILD={build}")
        cls.tool = build / "presenter"
        cls.fake_run_user = top / "run-user"
        cls.fake_run_user.mkdir()
        other = top / "build-stand-in"
        cls.make("presenter", f"BUILD={other}",
                 "TOOL_CFLAGS=-O1 " + shlex.quote(f'-DPRESENTER_SESSION_ROOT="{cls.fake_run_user}"'))
        cls.stand_in = other / "presenter"

    @staticmethod
    def make(*args):
        r = subprocess.run(["make", "-s", "-C", str(COMP), *args], capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise AssertionError(f"the presenter did not build:\n{r.stdout}{r.stderr}")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="presenter-case-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.listeners = []

    def folder(self, name, *, marked=False) -> Path:
        d = self.tmp / name
        d.mkdir(parents=True, mode=0o700)
        if marked:
            (d / MARKER).touch()
        return d

    def listener(self, folder: Path, name="wayland-1") -> socket.socket:
        s = socket.socket(socket.AF_UNIX)
        self.addCleanup(s.close)
        fd = os.open(folder, os.O_PATH | os.O_DIRECTORY)            # bind through the folder: any length of path
        try:
            s.bind(f"/proc/self/fd/{fd}/{name}")
        finally:
            os.close(fd)
        s.listen(8)
        self.listeners.append(s)
        return s

    def pair(self):
        """A stage and a desktop as they should be: (stage socket, desktop socket, stage listener, desktop listener)."""
        stage, desktop = self.folder("stage", marked=True), self.folder("desktop")
        return stage / "wayland-1", desktop / "wayland-1", self.listener(stage), self.listener(desktop)

    def run_tool(self, *argv, env=None, cwd=None, tool=None):
        """Run the tool; (exit status, stdout, stderr, {listener: connections it saw}). Each connection is hung up on."""
        p = subprocess.Popen([str(tool or self.tool), *map(str, argv)], env=env or {}, cwd=cwd or self.tmp,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        seen = dict.fromkeys(self.listeners, 0)
        deadline = time.monotonic() + 20
        try:
            while True:
                done = p.poll() is not None
                ready = select.select(self.listeners, [], [], 0 if done else 0.02)[0]
                for s in ready:                       # (it connects to both before it says a word to either)
                    s.accept()[0].close()
                    seen[s] += 1
                if done and not ready:
                    break
                self.assertLess(time.monotonic(), deadline, "the presenter did not finish")
        finally:
            p.kill()
            out, err = p.communicate()
        return p.returncode, out, err, seen

    def assertRefused(self, result, why):
        rc, out, err, seen = result
        self.assertEqual(rc, REFUSED, err)
        self.assertEqual(out, "")
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertRegex(err, r"^presenter: refused: ")
        self.assertRegex(err, why)
        self.assertEqual(sum(seen.values()), 0, "a refusal made a connection")

    def assertConnectedToBoth(self, result, stage, desktop):
        rc, out, err, seen = result
        self.assertNotEqual(rc, REFUSED, err)
        self.assertEqual((seen[stage], seen[desktop], sum(seen.values())), (1, 1, 2), err)
        self.assertEqual(rc, CANNOT, err)                        # the listeners hung up: no compositor there
        self.assertEqual(out, "")
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertRegex(err, r"^presenter: cannot present \(.+\)$")

    # ---------------------------------------------------------------- what is allowed: proof the guards do the refusing
    def test_a_right_pair_is_connected_to(self):
        stage, desktop, s, d = self.pair()
        self.assertConnectedToBoth(self.run_tool(stage, "SHOWOFF", desktop), s, d)
        log = self.tmp / "frames.log"
        self.assertConnectedToBoth(self.run_tool(stage, "SHOWOFF", desktop, "--monitor", "DP-1", "--log", log), s, d)
        self.assertIn("cannot present", log.read_text())

    def test_marked_runtime_dir_named_through_a_descriptor_is_allowed(self):
        stage, desktop, s, d = self.pair()
        fd = os.open(stage.parent, os.O_RDONLY)               # film/rig.py and live.py name the stage's dir this way
        self.addCleanup(os.close, fd)
        via = f"/proc/{os.getpid()}/fd/{fd}"
        for xdg in (str(stage.parent), via):
            with self.subTest(xdg=xdg):
                self.assertConnectedToBoth(self.run_tool(f"{via}/wayland-1", "SHOWOFF", desktop, env={"XDG_RUNTIME_DIR": xdg}), s, d)

    def test_paths_too_long_for_a_socket_address(self):
        deep = self.folder("deep/" + "a" * 60 + "/" + "b" * 60, marked=True)
        far = self.folder("far/" + "c" * 60 + "/" + "d" * 60)
        s, d = self.listener(deep), self.listener(far)
        self.assertGreater(len(str(deep / "wayland-1")), 108)
        self.assertConnectedToBoth(self.run_tool(deep / "wayland-1", "SHOWOFF", far / "wayland-1"), s, d)
        (deep / MARKER).unlink()
        self.assertRefused(self.run_tool(deep / "wayland-1", "SHOWOFF", far / "wayland-1"), "marker")

    # ---------------------------------------------------------------- the stage's socket: stagehand's refusals
    def test_stage_without_a_marker(self):
        _, desktop, _, _ = self.pair()
        other = self.folder("session")
        self.listener(other)
        self.assertRefused(self.run_tool(other / "wayland-1", "SHOWOFF", desktop), f"has no {re.escape(MARKER)} marker")

    def test_stage_marker_must_be_a_regular_file_not_a_link(self):
        _, desktop, _, _ = self.pair()
        d = self.folder("session")
        self.listener(d)
        real = self.tmp / "a-real-file"
        real.touch()
        os.symlink(real, d / MARKER)
        self.assertRefused(self.run_tool(d / "wayland-1", "SHOWOFF", desktop), "not a regular file")
        (d / MARKER).unlink()
        (d / MARKER).mkdir()
        self.assertRefused(self.run_tool(d / "wayland-1", "SHOWOFF", desktop), "not a regular file")

    def test_stage_relative_path(self):
        stage, desktop, _, _ = self.pair()
        for given in ("wayland-1", "./wayland-1", "../stage/wayland-1", ""):
            with self.subTest(given=given):
                self.assertRefused(self.run_tool(given, "SHOWOFF", desktop, cwd=stage.parent, env={"XDG_RUNTIME_DIR": str(stage.parent)}),
                                   "stage's socket must be given as an absolute path")

    def test_stage_only_a_socket(self):
        stage, desktop, _, _ = self.pair()
        d = stage.parent
        (d / "plain").touch()
        self.assertRefused(self.run_tool(d / "plain", "SHOWOFF", desktop), "not a socket")
        self.assertRefused(self.run_tool(d, "SHOWOFF", desktop), "not a socket")
        self.assertRefused(self.run_tool(d / "nothing", "SHOWOFF", desktop), "cannot resolve")
        self.assertRefused(self.run_tool(f"{d}/no\nthing", "SHOWOFF", desktop), "cannot resolve")

    def test_stage_xdg_runtime_dir_without_a_marker(self):
        _, desktop, _, _ = self.pair()
        d = self.folder("session")
        self.listener(d)
        os.symlink(d, self.tmp / "alias")
        for xdg in (str(d), str(d) + "/", str(self.tmp / "alias")):
            with self.subTest(xdg=xdg):
                self.assertRefused(self.run_tool(d / "wayland-1", "SHOWOFF", desktop, env={"XDG_RUNTIME_DIR": xdg}),
                                   "XDG_RUNTIME_DIR and has no")

    def test_stage_links_are_followed_before_the_marker_is_looked_for(self):
        stage, desktop, _, _ = self.pair()
        theirs = self.folder("session")
        self.listener(theirs)
        os.symlink(theirs / "wayland-1", stage.parent / "wayland-7")      # a link in a stage that leads out of it
        self.assertRefused(self.run_tool(stage.parent / "wayland-7", "SHOWOFF", desktop), f"{re.escape(str(theirs))} has no")
        os.symlink(theirs, stage.parent / "inner")
        self.assertRefused(self.run_tool(stage.parent / "inner" / "wayland-1", "SHOWOFF", desktop), "marker")
        self.assertRefused(self.run_tool(f"{stage.parent}/../session/wayland-1", "SHOWOFF", desktop), "marker")

    def test_stage_in_the_sessions_runtime_dir_is_refused_even_with_a_marker(self):
        _, desktop, _, _ = self.pair()
        session = self.fake_run_user / str(os.getuid())
        session.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, session)
        (session / MARKER).touch()
        self.listener(session)
        os.symlink(session, self.tmp / "alias")
        for given in (session / "wayland-1", self.tmp / "alias" / "wayland-1"):
            for env in ({}, {"XDG_RUNTIME_DIR": str(session)}):
                with self.subTest(given=given, env=env):
                    self.assertRefused(self.run_tool(given, "SHOWOFF", desktop, env=env, tool=self.stand_in), "session's own runtime")
        private = session / "show"                     # the show's own directory inside it is a stage like any other
        private.mkdir()
        (private / MARKER).touch()
        s = self.listener(private)
        d = self.listeners[1]
        self.assertConnectedToBoth(self.run_tool(private / "wayland-1", "SHOWOFF", desktop, tool=self.stand_in), s, d)

    # ---------------------------------------------------------------- the desktop's socket
    def test_the_two_sockets_swapped_are_refused(self):
        stage, desktop, _, _ = self.pair()
        self.assertRefused(self.run_tool(desktop, "SHOWOFF", stage), "marker")
        self.assertRefused(self.run_tool(stage, "SHOWOFF", stage), "is a Show Off stage and not your desktop")

    def test_desktop_relative_path(self):
        stage, desktop, _, _ = self.pair()
        for given in ("wayland-1", "./wayland-1", "../desktop/wayland-1", ""):
            with self.subTest(given=given):
                self.assertRefused(self.run_tool(stage, "SHOWOFF", given, cwd=desktop.parent,
                                                 env={"XDG_RUNTIME_DIR": str(desktop.parent), "WAYLAND_DISPLAY": "wayland-1"}),
                                   "desktop's socket must be given as an absolute path")

    def test_desktop_only_a_socket(self):
        stage, desktop, _, _ = self.pair()
        d = desktop.parent
        (d / "plain").touch()
        self.assertRefused(self.run_tool(stage, "SHOWOFF", d / "plain"), "not a socket")
        self.assertRefused(self.run_tool(stage, "SHOWOFF", d), "not a socket")
        self.assertRefused(self.run_tool(stage, "SHOWOFF", d / "nothing"), "cannot resolve")

    def test_desktop_may_not_carry_a_marker_of_any_kind_or_lead_into_a_stage(self):
        stage, desktop, _, _ = self.pair()
        marker = desktop.parent / MARKER
        for kind in ("file", "link", "dangling", "directory"):
            with self.subTest(kind=kind):
                if kind == "file":
                    marker.touch()
                elif kind == "link":
                    os.symlink(stage.parent / MARKER, marker)
                elif kind == "dangling":
                    os.symlink(self.tmp / "gone", marker)
                else:
                    marker.mkdir()
                self.assertRefused(self.run_tool(stage, "SHOWOFF", desktop), "is a Show Off stage and not your desktop")
                marker.rmdir() if kind == "directory" else marker.unlink()
        clean = self.folder("clean")
        os.symlink(stage, clean / "wayland-3")
        self.assertRefused(self.run_tool(stage, "SHOWOFF", clean / "wayland-3"), "is a Show Off stage and not your desktop")

    def test_desktop_in_the_sessions_runtime_dir_is_the_ordinary_case(self):
        stage = self.folder("stage", marked=True)
        session = self.fake_run_user / str(os.getuid())
        session.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, session)
        s, d = self.listener(stage), self.listener(session)
        self.assertConnectedToBoth(self.run_tool(stage / "wayland-1", "SHOWOFF", session / "wayland-1",
                                                 env={"XDG_RUNTIME_DIR": str(session)}, tool=self.stand_in), s, d)

    # ---------------------------------------------------------------- the environment, the usage, the ways out
    def test_the_environment_is_never_where_a_socket_comes_from(self):
        stage, desktop, s, d = self.pair()
        theirs = self.folder("theirs")
        named = self.listener(theirs)
        for display in ("wayland-1", str(theirs / "wayland-1")):
            with self.subTest(display=display):
                env = {"WAYLAND_DISPLAY": display, "XDG_RUNTIME_DIR": str(theirs), "WAYLAND_SOCKET": "0",
                       "HYPRLAND_INSTANCE_SIGNATURE": "abc"}
                result = self.run_tool(stage, "SHOWOFF", desktop, env=env)
                self.assertEqual(result[3][named], 0, result[2])
                self.assertConnectedToBoth(result, s, d)
                self.assertRefused(self.run_tool(stage, "SHOWOFF", "wayland-1", env=env), "absolute path")

    def test_a_bad_command_line_never_connects(self):
        stage, desktop, _, _ = self.pair()
        good = (stage, "SHOWOFF", desktop)
        for argv in ((), (stage,), (stage, "SHOWOFF"), ("--monitor", "X", *good), (stage, "--log", desktop),
                     (*good, "--monitor"), (*good, "--log"), (*good, "extra"), (*good, "--bogus", "x"),
                     (*good, "--monitor", "a", "--monitor", "b"), (*good, "--log", self.tmp / "a", "--log", self.tmp / "b")):
            with self.subTest(argv=argv):
                self.assertRefused(self.run_tool(*argv), "usage")
        self.assertRefused(self.run_tool(*good, "--log", self.tmp / "no" / "such" / "dir"), "cannot write the log")

    def start_unanswered(self):
        """Running against a pair that takes the connections and never says a word."""
        stage, desktop, _, _ = self.pair()
        p = subprocess.Popen([str(self.tool), str(stage), "SHOWOFF", str(desktop)], env={}, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        time.sleep(0.4)
        self.assertIsNone(p.poll())
        return p

    def test_told_to_stop_it_exits_0(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig=sig.name):
                self.listeners.clear()
                shutil.rmtree(self.tmp / "stage", ignore_errors=True)
                shutil.rmtree(self.tmp / "desktop", ignore_errors=True)
                p = self.start_unanswered()
                p.send_signal(sig)
                out, err = p.communicate(timeout=3)
                self.assertEqual((p.returncode, out, err), (0, "", ""))

    def test_a_compositor_that_never_answers_is_given_up_on(self):
        p = self.start_unanswered()
        t = time.monotonic()
        out, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, out), (CANNOT, ""), err)
        self.assertEqual(err, "presenter: cannot present (a compositor did not answer in time)\n")
        self.assertLess(time.monotonic() - t, 12)

    def test_it_dies_with_its_parent(self):
        stage, desktop, _, _ = self.pair()
        parent = ("import subprocess, sys, time, os\n"
                  "p = subprocess.Popen(sys.argv[1:], env={}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                  "time.sleep(0.5)\n"
                  "print(p.pid, p.poll(), flush=True)\n"
                  "os._exit(0)\n")
        r = subprocess.run([sys.executable, "-I", "-c", parent, str(self.tool), str(stage), "SHOWOFF", str(desktop)],
                           capture_output=True, text=True, timeout=20)
        pid, state = r.stdout.split()
        self.assertEqual(state, "None", "it was not running when its parent left")
        deadline = time.monotonic() + 3          # (well inside the 8 s it would otherwise wait for an answer)
        while time.monotonic() < deadline:
            try:
                if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    return
            except OSError:
                return
            time.sleep(0.02)
        os.kill(int(pid), signal.SIGKILL)
        self.fail("it outlived its parent")

    def test_the_source_never_looks_for_a_compositor(self):
        code = re.sub(r"//[^\n]*", "", SOURCE.read_text())
        shared = re.sub(r"//[^\n]*", "", HEADER.read_text())
        self.assertEqual(re.findall(r"\bwl_display_connect\w*", code + shared), ["wl_display_connect_to_fd"] * 2)
        self.assertEqual(re.findall(r"getenv\s*\(([^)]*)\)", code + shared), ['"XDG_RUNTIME_DIR"'])
        self.assertNotIn("environ[", code + shared)
        for never in ("data_device", "data_control", "primary_selection", "clipboard", "virtual_keyboard", "virtual_pointer"):
            self.assertNotIn(never, code)
        desktop = code[code.index("static void host_global("):code.index("static const struct wl_registry_listener host_registry")]
        self.assertEqual(sorted(set(re.findall(r"\b(\w+)_interface\b", desktop))),      # all it ever binds on your desktop
                         ["wl_compositor", "wl_output", "wl_seat", "wp_presentation", "wp_viewporter", "xdg_wm_base",
                          "zwp_linux_dmabuf_v1"])
        self.assertIn("frames && !presentation", desktop)               # presentation timing: only when a log is asked for
        self.assertEqual(code.count("wl_compositor_create_surface"), 1)
        self.assertEqual(code.count("zwlr_screencopy_manager_v1_capture_output"), 1)
        self.assertIn("capture_output(scm, 0, source->o)", code)        # the stage's manager, the stage's output
        self.assertNotIn("PRESENTER_SESSION_ROOT", (COMP / "Makefile").read_text())


if __name__ == "__main__":
    why = missing_tool()
    if why:
        print(f"presenter tests skipped: {why}")
        sys.exit(0)
    unittest.main(verbosity=1)

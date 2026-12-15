"""stagehand's guard: the show's hand can only be put on a Show Off stage.

    python3 -I showoff/test/test_stagehand.py        (builds the tool in a temp dir; no compositor, no display)

The "stage" here is a bare AF_UNIX listener in a temp directory, and every case asks the listeners whether anything
connected to them. Nothing here looks for, names or goes near a real session: the tool gets an empty environment, and
the one rule about /run/user/<uid> is proved on a test build that has a stand-in directory for /run/user.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

COMP = Path(__file__).resolve().parents[1]
SOURCE = COMP / "tools" / "stagehand.c"
MARKER = ".bro-showoff-stage"
REFUSED = 64


def missing_tool() -> str:
    for tool in ("make", "cc", "wayland-scanner", "pkg-config"):
        if not shutil.which(tool):
            return f"{tool} is not here"
    if subprocess.run(["pkg-config", "--exists", "wayland-client"]).returncode:
        return "the wayland-client development files are not here"
    return ""


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="stagehand-")
        cls.addClassCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve()
        build = top / "build"
        cls.make("tools", f"BUILD={build}")
        cls.tool = build / "stagehand"
        cls.fake_run_user = top / "run-user"
        cls.fake_run_user.mkdir()
        other = top / "build-stand-in"
        cls.make("tools", f"BUILD={other}",
                 "TOOL_CFLAGS=-O1 " + shlex.quote(f'-DSTAGEHAND_SESSION_ROOT="{cls.fake_run_user}"'))
        cls.stand_in = other / "stagehand"

    @staticmethod
    def make(*args):
        r = subprocess.run(["make", "-s", "-C", str(COMP), *args], capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise AssertionError(f"stagehand did not build:\n{r.stdout}{r.stderr}")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="stagehand-case-")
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

    def hand(self, *argv, env=None, cwd=None, tool=None):
        """Run the tool; (exit status, stderr, {listener: connections it saw}). Each connection is hung up on."""
        p = subprocess.Popen([str(tool or self.tool), *map(str, argv)], env=env or {}, cwd=cwd or self.tmp,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        seen = dict.fromkeys(self.listeners, 0)
        deadline = time.monotonic() + 20
        try:
            while True:
                done = p.poll() is not None
                ready = select.select(self.listeners, [], [], 0 if done else 0.02)[0]
                for s in ready:
                    s.accept()[0].close()
                    seen[s] += 1
                if done and not ready:
                    break
                self.assertLess(time.monotonic(), deadline, "stagehand did not finish")
        finally:
            p.kill()
            err = p.communicate()[1]
        return p.returncode, err, seen

    def assertRefused(self, result, why):
        rc, err, seen = result
        self.assertEqual(rc, REFUSED, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertRegex(err, r"^stagehand: refused: ")
        self.assertRegex(err, why)
        self.assertEqual(sum(seen.values()), 0, "a refusal made a connection")

    def assertConnected(self, result, listener):
        rc, err, seen = result
        self.assertNotEqual(rc, REFUSED, err)
        self.assertEqual(seen[listener], 1, err)
        self.assertEqual(sum(seen.values()), 1, err)
        self.assertEqual(rc, 1, err)                         # the listener hung up: no compositor there

    # ---------------------------------------------------------------- what is allowed: proof the guard does the refusing
    def test_marked_stage_is_connected_to(self):
        d = self.folder("stage", marked=True)
        s = self.listener(d)
        self.assertConnected(self.hand(d / "wayland-1", "move:0.5,0.5"), s)
        self.assertConnected(self.hand(d / "wayland-1", "--output", "WAYLAND-1", "sleep:5", "down", "up"), s)

    def test_marked_runtime_dir_of_the_film_rig_is_allowed(self):
        d = self.folder("rt", marked=True)
        s = self.listener(d)
        fd = os.open(d, os.O_RDONLY)                          # film/rig.py names its runtime dir through an fd
        self.addCleanup(os.close, fd)
        via = f"/proc/{os.getpid()}/fd/{fd}"
        for xdg in (str(d), via):
            with self.subTest(xdg=xdg):
                self.assertConnected(self.hand(f"{via}/wayland-1", "up", env={"XDG_RUNTIME_DIR": xdg}), s)

    def test_a_path_too_long_for_a_socket_address(self):
        d = self.folder("deep/" + "a" * 60 + "/" + "b" * 60, marked=True)
        s = self.listener(d)
        self.assertGreater(len(str(d / "wayland-1")), 108)
        self.assertConnected(self.hand(d / "wayland-1", "up"), s)
        (d / MARKER).unlink()
        self.assertRefused(self.hand(d / "wayland-1", "up"), "marker")

    # ---------------------------------------------------------------- the refusals
    def test_no_marker(self):
        d = self.folder("session")
        self.listener(d)
        self.assertRefused(self.hand(d / "wayland-1", "move:0.5,0.5"), f"has no {re.escape(MARKER)} marker")

    def test_marker_must_be_a_regular_file_not_a_link(self):
        d = self.folder("session")
        self.listener(d)
        real = self.tmp / "a-real-file"
        real.touch()
        os.symlink(real, d / MARKER)
        self.assertRefused(self.hand(d / "wayland-1", "up"), "not a regular file")
        (d / MARKER).unlink()
        (d / MARKER).mkdir()
        self.assertRefused(self.hand(d / "wayland-1", "up"), "not a regular file")

    def test_relative_socket_path(self):
        d = self.folder("stage", marked=True)
        self.listener(d)
        for given in ("wayland-1", "./wayland-1", "../stage/wayland-1", ""):
            with self.subTest(given=given):
                self.assertRefused(self.hand(given, "up", cwd=d, env={"XDG_RUNTIME_DIR": str(d)}), "absolute path")

    def test_only_a_socket(self):
        d = self.folder("stage", marked=True)
        self.listener(d)
        (d / "plain").touch()
        self.assertRefused(self.hand(d / "plain", "up"), "not a socket")
        self.assertRefused(self.hand(d, "up"), "not a socket")
        self.assertRefused(self.hand(d / "nothing", "up"), "cannot resolve")
        self.assertRefused(self.hand(f"{d}/no\nthing", "up"), "cannot resolve")

    def test_the_environment_is_never_where_the_socket_comes_from(self):
        for marked in (False, True):                          # however tempting the environment's compositor looks
            with self.subTest(marked=marked):
                self.listeners.clear()
                theirs = self.folder(f"theirs-{marked}", marked=marked)
                named = self.listener(theirs)
                elsewhere = self.folder(f"elsewhere-{marked}")
                self.listener(elsewhere, "wayland-9")
                env = {"WAYLAND_DISPLAY": "wayland-1", "XDG_RUNTIME_DIR": str(theirs),
                       "HYPRLAND_INSTANCE_SIGNATURE": "abc", "WAYLAND_SOCKET": "0"}
                self.assertRefused(self.hand(elsewhere / "wayland-9", "move:0.5,0.5", env=env), "marker")
                env["WAYLAND_DISPLAY"] = str(theirs / "wayland-1")
                self.assertRefused(self.hand(elsewhere / "wayland-9", "up", env=env), "marker")
                self.assertRefused(self.hand("wayland-1", "up", env=env), "absolute path")
                stage = self.folder(f"stage-{marked}", marked=True)          # allowed: it goes where it was told only
                told = self.listener(stage)
                rc, err, seen = self.hand(stage / "wayland-1", "up", env=env)
                self.assertEqual((rc, seen[told], seen[named]), (1, 1, 0), err)

    def test_xdg_runtime_dir_without_a_marker(self):
        d = self.folder("session")
        self.listener(d)
        os.symlink(d, self.tmp / "alias")
        for xdg in (str(d), str(d) + "/", str(self.tmp / "alias")):
            with self.subTest(xdg=xdg):
                self.assertRefused(self.hand(d / "wayland-1", "up", env={"XDG_RUNTIME_DIR": xdg}),
                                   "XDG_RUNTIME_DIR and has no")

    def test_links_are_followed_before_the_marker_is_looked_for(self):
        theirs, stage = self.folder("session"), self.folder("stage", marked=True)
        self.listener(theirs)
        os.symlink(theirs / "wayland-1", stage / "wayland-7")          # a link in a stage that leads out of it
        self.assertRefused(self.hand(stage / "wayland-7", "up"), f"{re.escape(str(theirs))} has no")
        os.symlink(theirs, stage / "inner")
        self.assertRefused(self.hand(stage / "inner" / "wayland-1", "up"), "marker")
        self.assertRefused(self.hand(f"{stage}/../session/wayland-1", "up"), "marker")

    def test_the_sessions_runtime_dir_is_refused_even_with_a_marker(self):
        session = self.fake_run_user / str(os.getuid())
        session.mkdir(mode=0o700)
        self.addCleanup(shutil.rmtree, session)
        (session / MARKER).touch()
        self.listener(session)
        os.symlink(session, self.tmp / "alias")
        for given in (session / "wayland-1", self.tmp / "alias" / "wayland-1"):
            for env in ({}, {"XDG_RUNTIME_DIR": str(session)}):
                with self.subTest(given=given, env=env):
                    self.assertRefused(self.hand(given, "up", env=env, tool=self.stand_in), "session's own runtime")
        private = session / "show"                     # the show's own directory inside it is a stage like any other
        private.mkdir()
        (private / MARKER).touch()
        s = self.listener(private)
        self.assertConnected(self.hand(private / "wayland-1", "up", tool=self.stand_in), s)

    def test_a_bad_script_never_connects(self):
        d = self.folder("stage", marked=True)
        self.listener(d)
        sock = d / "wayland-1"
        for argv in ((), (sock,), (sock, "--output"), (sock, "--output", "X"), (sock, "type:hi"), (sock, "key:Return"),
                     (sock, "up", "move:0.5"), (sock, "move:0.5,0.5,1"), (sock, "move:nan,0"), (sock, "move:,"),
                     (sock, "sleep:-1"), (sock, "sleep:"), (sock, "sleep:inf"), (sock, "sleep:5ms"), (sock, "downx")):
            with self.subTest(argv=argv):
                self.assertRefused(self.hand(*argv), "usage")

    def test_the_source_never_looks_for_a_compositor(self):
        code = re.sub(r"//[^\n]*", "", SOURCE.read_text())
        self.assertEqual(re.findall(r"\bwl_display_connect\w*", code), ["wl_display_connect_to_fd"])
        self.assertEqual(re.findall(r"getenv\s*\(([^)]*)\)", code), ['"XDG_RUNTIME_DIR"'])
        self.assertNotIn("environ[", code)
        self.assertNotIn("keyboard", code.lower())
        self.assertNotIn("STAGEHAND_SESSION_ROOT", (COMP / "Makefile").read_text())


if __name__ == "__main__":
    why = missing_tool()
    if why:
        print(f"stagehand tests skipped: {why}")
        sys.exit(0)
    unittest.main(verbosity=1)

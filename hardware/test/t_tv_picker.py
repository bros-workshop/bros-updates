"""tools/testguard run python3 -IB hardware/test/t_tv_picker.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def worker(which):
    """Use the real controller and trial slot on the Lua test TV. No desktop IPC."""
    from hardware.test.test_tv_controller import Trial, BOX, PORT
    from hardware.lib import displays
    case = os.environ["TV_CASE"]
    fake = Trial()
    fake.setUp()
    try:
        if which == "displays":
            assert sys.argv[2:] == ["panel", ""]
            row, = json.loads(fake.request("j/monitors all"))
            rows = [dict(row, name="eDP-1", id=0, model="Laptop"), row]
            if case == "multiple":
                rows.append(dict(row, name="DP-1", id=2, model="Office"))
            if case == "offline":
                row["tvFit"]["available"] = False
            owner = displays.Editor(lambda _: json.dumps(rows), fake.folder)
            displays.send(owner.state())
            sys.stdin.readline()
            return
        assert sys.argv[2:] == [PORT]
        fake.save()
        if case.startswith("start"):
            fake.calls.clear()
            fake.lua("swap")
            fake.row["refreshRate"] = 50
        owner = fake.editor()
        a, b = socket.socketpair()
        with a, b:
            displays.serve(owner, a, None)
        after = fake.editor().state()
        wanted = dict(BOX, x=BOX["x"]+1, width=BOX["width"]-1) if case == "keep" else BOX
        if case == "start-reset":
            wanted = None
            assert not fake.calls
        assert not owner.ticket and after["active"] == after["offer"] == wanted
        Path(os.environ["TV_DONE"]).touch()
    finally:
        fake.doCleanups()


class Picker(unittest.TestCase):
    def test_routes(self):
        sys.path[:0] = [str(ROOT / "lingo/lib"), str(ROOT / "studio")]
        import system_controls
        from lingo import complete, grammar
        for phrase in ("fit my tv", "fit the desktop to my television", "fix overscan"):
            matches, status = grammar.resolve(phrase, fuzzy=False)
            self.assertEqual(status, "ok")
            self.assertEqual(list(matches[0].argv), ["hardware", "fit-tv"])
        pairs = complete.generate("routes").splitlines()
        self.assertIn("pair fit my", pairs)
        self.assertNotIn("pair fit icons", pairs)
        self.assertNotIn("pair fit cursors", pairs)
        with patch.dict(os.environ), patch.object(os, "execvp") as launch:
            system_controls.route("hardware", "fit-tv")
            self.assertEqual(launch.call_args.args[0], "qs")
            self.assertEqual(os.environ["HARDWARE_PAGE"], "display-fit-tv")

    @unittest.skipUnless(shutil.which("qs"), "Quickshell unavailable")
    def test_picker(self):
        for case in ("offline", "single", "multiple", "undo", "keep", "close", "start-keep", "start-reset"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=Path.home()) as directory:
                base = Path(directory)
                folder = base / "hardware/lib"
                folder.mkdir(parents=True)
                (base / "core").symlink_to(ROOT / "core")
                (base / "hardware/ui").symlink_to(ROOT / "hardware/ui")
                for name in ("displays", "tv_controller"):
                    (folder / f"{name}.py").write_text(
                        f"import os,sys\nos.execv(sys.executable,[sys.executable,'-IB',{str(Path(__file__).resolve())!r},"
                        f"'{name}',*sys.argv[1:]])\n")
                done = base / "restored"
                env = dict(os.environ, HYPRBRO_ROOT=str(base), HYPRBRO_NO_LIVE="1",
                           QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                           QT_QUICK_CONTROLS_STYLE="Basic", TV_CASE=case, TV_DONE=str(done))
                process = subprocess.run(["qs", "-p", str(ROOT / "hardware/test/t_tv_picker.qml")],
                                         env=env, text=True, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, timeout=12)
                self.assertEqual(process.returncode, 0, process.stdout)
                self.assertIn("TV PASS", process.stdout)
                self.assertNotIn("TV ERROR", process.stdout)
                if case in ("keep", "undo", "close", "start-keep", "start-reset"):
                    self.assertTrue(done.exists(), process.stdout)


if __name__ == "__main__":
    if sys.argv[1:2] in (["displays"], ["tv_controller"]):
        worker(sys.argv[1])
    else:
        unittest.main()

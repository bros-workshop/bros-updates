#!/usr/bin/python3 -IB
"""Pick up where you left off. Disposable files and compositor, no viewer, network or sound device."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_reopen import Base, bring_back, desk, reopen, settings, work
import viewers


class Viewers(Base):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_SANDBOX"])
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.pdf = self.folder/"Secret $notes (draft).PDF"
        self.pdf.write_bytes(b"%PDF-1.7\n")
        self.film = self.folder/"Secret 'film';.mp4"
        self.film.write_bytes(b"\x00\x00\x00\x18ftypisom")
        self.pipe = self.desktop({"eDP-1": "1"})
        self.pipe.open(viewers.PDF, self.pdf.name, pid=42)
        self.pipe.open(viewers.FILM, self.film.name, pid=43)
        self.memory = reopen.Memory()

    def snapshot(self):
        def current(app, pid):
            path = self.pdf if app == viewers.PDF else self.film
            with viewers.checked(app, str(path)) as (_, _, identity):
                return {"file": str(path), "identity": identity}
        with patch.object(viewers, "current", current):
            self.memory.save()
        return desk.check(self.record())

    def test_default_off_then_forget_without_losing_other_apps(self):
        self.pipe.open("gimp", "drawing", pid=44)
        with patch.object(viewers, "current") as inspect:
            self.memory.save()
            inspect.assert_not_called()
        self.assertNotIn("Secret", json.dumps(self.record()))
        settings.main("set", "filenames", "true")
        record = self.snapshot()
        self.assertEqual([w["file"] for w in record["windows"][:2]], [str(self.pdf), str(self.film)])
        self.assertEqual((work.state()/"windows").stat().st_mode & 0o777, 0o600)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            settings.main("get", "--json")
        self.assertIs(json.loads(output.getvalue())["peaceout.filenames"], True)
        self.assertNotIn("Secret", output.getvalue())
        settings.main("set", "filenames", "false")
        clean = desk.check(self.record())
        self.assertEqual([w["app"] for w in clean["windows"]], ["gimp"])
        self.assertEqual(clean["desks"][0]["tiles"], "0")
        self.assertNotIn("Secret", json.dumps(clean))
        work.filenames("on")
        self.assertEqual([j["app"] for j in bring_back.Bring(record).jobs], ["gimp"])
        work.choose("off")
        self.assertFalse((work.state()/"windows").exists())
        with self.assertRaises(ValueError):
            work.filenames("on")
        work.choose("on")
        self.assertIsNone(work.consent())

    def test_disable_during_save_and_while_waiting_to_launch(self):
        work.filenames("on")
        record = self.snapshot()
        restore = bring_back.Bring(record)
        restore.look()
        work.filenames("off")
        with patch.object(viewers, "launch") as launch:
            self.assertTrue(restore.step(0))
            launch.assert_not_called()
        self.assertNotIn("Secret", str(self.pipe.log))
        work.filenames("on")
        def revoke(*args, **kwargs):
            work.filenames("off")
            work.filenames("on")
            return picture(*args, **kwargs)
        picture = desk.picture
        with patch.object(desk, "picture", revoke):
            self.snapshot()
        self.assertNotIn("Secret", json.dumps(self.record()))

    def test_regular_local_files_only(self):
        alias = self.folder/"alias.pdf"
        alias.symlink_to(self.pdf)
        folder = self.folder/"link"
        folder.symlink_to(self.folder)
        fifo = self.folder/"stream.mp4"
        os.mkfifo(fifo)
        playlist = self.folder/"pretend.mp4"
        playlist.write_bytes(b"#EXTM3U\nhttps://example.invalid/")
        for name in ("relative.pdf", "--script=run.mp4", "https://example.invalid/video.mp4", self.pdf.as_uri(),
                     "/proc/self/fd/1", "/dev/null", str(self.folder)+"/../other.pdf", "bad\nfile.pdf", None, 8,
                     str(alias), str(folder/self.pdf.name), str(fifo), str(playlist), str(self.folder/"missing.pdf")):
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                with viewers.checked(viewers.PDF if str(name).lower().endswith(".pdf") else viewers.FILM, name):
                    self.fail("accepted a non-local, redirected or unsupported file")
        with patch.object(Path, "read_text", return_value="1 0 0:1 / / rw - ext4 disk rw\n2 1 0:3 / /media/a\\040b rw - nfs remote rw"):
            self.assertFalse(viewers.local(Path("/media/a b/a.pdf")))
            self.assertTrue(viewers.local(Path("/media/a b2/a.pdf")))

    def test_current_uses_only_an_unambiguous_open_file_of_the_right_process(self):
        with self.pdf.open("rb"):
            self.assertIsNone(viewers.current(viewers.PDF, os.getpid()))
            with patch.dict(viewers.PROGRAMS, {viewers.PDF: os.readlink("/proc/self/exe")}):
                self.assertEqual(viewers.current(viewers.PDF, os.getpid())["file"], str(self.pdf))
                another = self.folder/"another.pdf"
                another.write_bytes(b"%PDF-1.7\n")
                with another.open("rb"):
                    self.assertIsNone(viewers.current(viewers.PDF, os.getpid()))

    def test_closed_pdf_or_unavailable_viewer_stays_closed(self):
        with self.pdf.open("rb") as handle, patch.dict(viewers.PROGRAMS, {viewers.PDF: os.readlink("/proc/self/exe")}):
            os.set_blocking(handle.fileno(), False)
            self.assertIsNone(viewers.current(viewers.PDF, os.getpid()))
            with self.pdf.open("rb"):
                self.assertEqual(viewers.current(viewers.PDF, os.getpid())["file"], str(self.pdf))
        work.filenames("on")
        row = self.snapshot()["windows"][0]
        with patch.object(viewers, "pdf_available", return_value=False), self.assertRaises(ValueError):
            viewers.launch(row)

    def test_missing_drive_changed_file_and_untrusted_record_cannot_start_viewer(self):
        work.filenames("on")
        record = self.snapshot()
        self.pdf.unlink()
        self.film.write_bytes(b"\x00\x00\x00\x18ftypnew film")
        with patch.object(subprocess, "Popen") as start:
            restore = bring_back.Bring(record)
            restore.look()
            self.assertTrue(restore.step(0))
            start.assert_not_called()
            self.assertFalse(any(rule["on"] for rule in self.pipe.rules.values()))
            for row in record["windows"]:
                row["app"] = "gimp"
            self.assertFalse(bring_back.Bring(record).jobs)
        self.assertNotIn("Secret", str(self.pipe.log))

    def test_no_names_or_original_arguments_reach_command_or_logs(self):
        work.filenames("on")
        rows = self.snapshot()["windows"]
        for row in rows:
            def opened(argv, **options):
                fd, = options["pass_fds"]
                self.assertEqual(os.readlink(f"/proc/self/fd/{fd}"), row["file"])
                self.assertEqual(argv[0], viewers.PROGRAMS[row["app"]])
                self.assertNotIn("Secret", str((argv, options)))
                self.assertEqual(options["stderr"], subprocess.DEVNULL)
                self.assertEqual(options["stdout"], subprocess.DEVNULL)
                if row["app"] == viewers.FILM:
                    for flag in ("--pause=yes", "--no-config", "--no-resume-playback", "--no-access-references"):
                        self.assertIn(flag, argv)
            with patch.object(viewers, "pdf_available", return_value=True), patch.object(subprocess, "Popen", opened):
                viewers.launch(row)


if __name__ == "__main__":
    unittest.main()

"""The release folder: what an update leaves behind, what cleaning up must never touch, and what is not installed."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
import release_store

OLD, BEFORE, NOW = "1" * 40, "2" * 40, "3" * 40
LONG_AGO = time.time() - 3 * release_store.DAY


def age(path):
    os.utime(path, (LONG_AGO, LONG_AGO), follow_symlinks=False)


class Tidy(unittest.TestCase):
    """A PC that came straight from 12.0, with what the updates in between left."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("HYPRBRO_LIB", "HYPRBRO_STATE", "HYPRBRO_CONFIG", "HYPRBRO_HYPR", "XDG_CONFIG_HOME",
                     "XDG_DATA_HOME", "XDG_CACHE_HOME", "HYPRBRO_INSTALL_LOCKED"):
            self.enterContext(patch.dict(os.environ))
            os.environ.pop(name, None)
        self.enterContext(patch.dict(os.environ, HOME=str(self.home)))
        self.repo = self.home / "checkout"
        self.repo.mkdir()
        self.store = release_store.Store(self.repo)
        self.updates = self.store.updates
        for folder in (self.updates, self.store.release, self.store.cache, self.home / ".config"):
            folder.mkdir(parents=True)
        for name in (OLD, BEFORE, NOW, "0123456789ab"):
            tree = self.store.release / name
            tree.mkdir()
            (tree / ".hyprbro-release").write_text(f"commit={name}\n")
            (tree / "file").write_text("x" * 9000)
        (self.store.release / "current").symlink_to(NOW)
        (self.store.release / "previous").write_text(BEFORE + "\n")
        self.record = {"current": {"id": NOW, "commit": NOW}, "previous": {"id": BEFORE, "commit": BEFORE}}
        self.save()

    def save(self, **more):
        (self.updates / "releases.json").write_text(json.dumps(self.record | more))

    def names(self):
        return {path.name for path in self.store.release.iterdir()}

    def test_keeps_the_running_release_and_the_one_before(self):
        self.assertTrue(self.store.tidy(locked=False))
        self.assertEqual(self.names(), {"current", "previous", NOW, BEFORE})

    def test_saved_programs_go_with_their_release(self):
        for name in (OLD, BEFORE):
            folder = self.store.release / name / ".built/arcade"
            folder.mkdir(parents=True)
            (folder / "hyprbro-arcade").write_text("program")
        self.assertTrue(self.store.tidy(locked=False))
        self.assertEqual(list(self.store.release.rglob("hyprbro-arcade")),
                         [self.store.release / BEFORE / ".built/arcade/hyprbro-arcade"])

    def test_an_unfinished_update_keeps_everything(self):
        before = self.names()
        self.save(pending={"old": {"id": OLD}})
        self.assertFalse(self.store.tidy(locked=False))
        self.save()
        (self.updates / "undo-source.json").write_text("{}")
        self.assertFalse(self.store.tidy(locked=False))
        self.assertEqual(self.names(), before)

    def test_a_program_still_running_from_an_old_release_keeps_it(self):
        program = subprocess.Popen(["sleep", "60"], cwd=self.store.release / OLD)
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        self.store.tidy(locked=False)
        self.assertIn(OLD, self.names())
        self.assertNotIn("0123456789ab", self.names())

    def test_power_cuts_are_finished_and_links_and_other_folders_stay(self):
        release = self.store.release
        for name in (f".gone.{OLD}.1", ".new.77", ".promotion-abcd1234", "my notes"):
            (release / name / "deep").mkdir(parents=True)
        keepsake = self.home / "keepsake"
        keepsake.mkdir()
        (keepsake / "photo").write_text("mine")
        (release / ("4" * 40)).symlink_to(keepsake)
        self.store.tidy(locked=False)
        self.assertEqual(self.names(), {"current", "previous", NOW, BEFORE, "my notes", "4" * 40})
        self.assertEqual((keepsake / "photo").read_text(), "mine")

    def test_working_folders_go_only_when_old_and_ours(self):
        build, tmp = self.store.cache / "build/outline", self.store.cache / "tmp"
        source = self.store.cache / "pin/snapshot"
        ours = [self.updates / "fetch-abcd_123", self.updates / "media-git-abcd1234", build / f"{OLD}.4194305",
                tmp / "outline.Ab3dE6gH", source]
        theirs = [self.updates / "ship-releases", self.updates / "signing", self.updates / "fetch-notes",
                  build / "mine", tmp / "outline.keep", self.store.cache / "migrate"]
        for path in ours + theirs:
            path.mkdir(parents=True)
        (source / "core/libexec").mkdir(parents=True)
        (source / "core/libexec/bro-pin").touch()
        fresh = self.updates / "fetch-fresh123"
        fresh.mkdir()
        stale, live = (self.updates / f"fixed-desktop-{one}-{two}-1.json" for one, two in ((OLD, BEFORE), (BEFORE, NOW)))
        stale.touch()
        live.touch()
        for path in ours + theirs:
            age(path)
        self.store.tidy(locked=False)
        self.assertEqual([path for path in ours + [stale] if path.exists()], [])
        self.assertEqual([path for path in theirs + [fresh, live] if not path.exists()], [])

    def test_old_show_films_go_when_both_releases_carry_their_own(self):
        show = self.home / ".local/share/hyprbro/showoff"
        (show / "clips").mkdir(parents=True)
        films = [show / "clips/roulette.mp4", show / "score-86.opus"]
        for path in films:
            path.touch()
        for name, own in ((NOW, "score/cues.json"), (BEFORE, "boot.mp4")):
            self.assertTrue(self.store.tidy(locked=False))
            self.assertTrue(films[0].exists())
            media = self.store.release / name / "showoff/media" / own
            media.parent.mkdir(parents=True)
            media.touch()
        (show / "clips/mine.mp4").touch()
        self.store.tidy(locked=False)
        self.assertEqual([str(path.relative_to(show)) for path in show.rglob("*")], ["clips", "clips/mine.mp4"])

    def test_plugins_keep_the_current_one_and_one_for_each_other_hyprland(self):
        folder = self.store.lib / "outline"
        folder.mkdir()
        files, rows = [], []
        for number, hyprland in enumerate("aabbcdd"):
            content = f"plugin {number}".encode()
            path = folder / f"hypr-outline-{hashlib.sha256(content).hexdigest()[:12]}.so"
            path.write_bytes(content)
            files.append(path)
            rows.append(f"{path.name}\t{hyprland}\t0.57\t{number}\n")
        (folder / "builds").write_text("".join(rows))
        (folder / "current").write_text(files[6].name + "\n")
        other = folder / "hypr-outline-000000000000.so"
        other.write_text("not made by BrOS")
        self.store.tidy(locked=False)
        self.assertEqual([path.exists() for path in files], [False, False, False, True, True, False, True])
        self.assertTrue(other.exists())
        self.assertEqual((folder / "builds").read_text(), rows[3] + rows[4] + rows[6])

    def test_sharing_changes_no_file(self):
        now, before = self.store.release / NOW, self.store.release / BEFORE
        (before / "file").write_text("y" * 9000)
        for tree in (now, before):
            (tree / "same").write_bytes(b"z" * 300_000)
        release_store.share(release_store.same_places(now, before))
        self.assertEqual((before / "file").read_text(), "y" * 9000)
        self.assertEqual((before / "same").read_bytes(), b"z" * 300_000)


class NotInstalled(unittest.TestCase):
    # These run from a checkout, never from an installed release.
    CHECKOUT = re.compile(r"(?:.*/)?Makefile|core/lib/(?:ship|daily)\.py|core/spelling-allow\.txt|tools/.*|docs/.*|qoopa/.*"
                          r"|installer/(?:factory|secureboot)/.*|core/tools/.*|afterglow/tools/.*|.*/tests?/.*"
                          r"|longboard/tools/(?:wallpaper-shader|color-plates)\.py")

    def test_nothing_installed_reads_what_is_left_out(self):
        lines = [line for line in (ROOT / release_store.LEFT_OUT).read_text().splitlines()
                 if line and not line.startswith("#")]
        if (ROOT / "tools/public-manifest.tsv").exists():  # the public copy leaves some of these out already
            self.assertEqual([line for line in lines if not (ROOT / line).exists()], [])
        named = re.compile("|".join(rf"[\"'/]{re.escape(line)}(?![\w-])" for line in lines))
        found = []
        for folder, folders, files in os.walk(ROOT):
            folders[:] = [name for name in folders if name not in {".git", "build", "__pycache__", "shots"}]
            for name in files:
                path = Path(folder, name)
                relative = str(path.relative_to(ROOT))
                left_out = any(relative == line or relative.startswith(line + "/") for line in lines)
                if (left_out or self.CHECKOUT.fullmatch(relative) or path.is_symlink()
                        or path.suffix in {".md", ".svg", ".patch"} or path.stat().st_size > 1 << 20):
                    continue
                try:
                    text = path.read_text()
                except UnicodeDecodeError:
                    continue
                if any(line in text for line in lines):
                    found += [f"{relative}: {row.strip()}" for row in text.splitlines()
                              if named.search(row) and not row.lstrip().startswith(("#", "//", "--"))]
        self.assertEqual(found, [])


class Bytecode(unittest.TestCase):
    def test_a_program_starts_from_the_copy_its_release_compiled(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        program = folder / "program.py"
        program.write_text("import sys; print('compiled', sys.argv[1:], __name__, __file__)")
        age(program)
        subprocess.run([sys.executable, "-IB", "-m", "compileall", "-qq", folder], check=True)
        # Same size and time, so only a start that reads the source would notice.
        program.write_text(program.read_text().replace("compiled", "parsed  "))
        age(program)

        def start():
            return subprocess.run([sys.executable, "-IB", ROOT / "core/lib/run.py", program, "a b"], check=True,
                                  text=True, stdout=subprocess.PIPE).stdout
        self.assertEqual(start(), f"compiled ['a b'] __main__ {program}\n")
        program.write_text("print('edited since')")
        self.assertEqual(start(), "edited since\n")
        self.assertEqual([path.name for path in folder.iterdir() if path.suffix], ["program.py"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""The desktop keeps to the release of the system that starts: a restore point, the normal start after it, a kept copy."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import redirect_stderr, redirect_stdout
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import traceback
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update

DEEPER, OLD, NEW = "v2026.12.4", "v2026.12.5", "v2026.12.6"
CUT = 99


class FollowSystem(unittest.TestCase):
    def setUp(self):
        self.home = home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="follow-system-", dir="/tmp"))).resolve()
        self.repo, self.release = home / ".local/src/hyprbro", home / ".local/lib/hyprbro/release"
        self.state, self.config = home / ".local/state/hyprbro", home / ".config"
        self.identity = home / "bros-identity.conf"
        self.stays = False
        self.cut = self.steps = 0
        for path in (self.repo, self.release, self.state / "installed", self.config / "hyprbro/updates"):
            path.mkdir(parents=True)
        for name in list(os.environ):
            if name.startswith(("HYPRBRO_", "XDG_", "GIT_")) and name not in {"HYPRBRO_NO_LIVE", "HYPRBRO_TEST_SANDBOX"}:
                self.enterContext(patch.dict(os.environ))
                del os.environ[name]
        os.environ.update(HOME=str(home), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        values = {"HOME": home, "REPO": self.repo, "RELEASE": self.release, "STATE": self.state / "updates",
                  "CONFIG": self.config / "hyprbro/updates", "STATUS": self.state / "updates/status.json",
                  "RECORD": self.state / "updates/releases.json", "FOLLOW": self.state / "updates/follow.json",
                  "FOUND": self.state / "updates/found-before-update", "SYSTEM_RELEASE": self.identity,
                  "FIXED_STATE": home / "none", "system_stays": lambda: self.stays}
        for name, value in values.items():
            self.enterContext(patch.object(update, name, value))
        for name in ("refresh", "require_ready_services", "check_hyprland", "set_newer_settings_aside", "flush"):
            self.enterContext(patch.object(update, name))
        self.finish = self.enterContext(patch.object(update, "print_finish"))
        self.enterContext(patch.object(os, "fsync"))  # the order of the writes counts here, not the disk
        self.git("init", "-q", "-b", "main")
        self.commits = {}
        for tag, components in ((DEEPER, ("core", "alpha")), (OLD, ("core", "alpha")),
                                (NEW, ("core", "alpha", "added", "chosen"))):
            for name in components:
                hook = self.repo / name / "hooks/install"
                hook.parent.mkdir(parents=True, exist_ok=True)
                hook.write_text("#!/bin/sh\n")
                hook.chmod(0o755)
                (self.repo / name / "text").write_text(f"{name} of {tag}\n")
            (self.repo / "core/update").mkdir(exist_ok=True)
            (self.repo / "core/update/protocol").write_text("1\n")
            (self.repo / "VERSION").write_text(tag[1:] + " Name\n")
            self.git("add", "-A")
            self.git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", tag)
            self.commits[tag] = self.git("rev-parse", "HEAD")
            if tag != DEEPER:
                self.unpack(self.commits[tag])
        # A PC that went 12.4, 12.5, 12.6. One component came with 12.6, and the person added another one after it.
        for name in ("core", "alpha", "added", "chosen"):
            update.write(self.state / "installed" / name, f"installed\ninstance={name}-1\n")
        self.git("switch", "-q", "--detach", self.commits[NEW])
        (self.release / "current").symlink_to(self.commits[NEW])
        update.write(self.release / "previous", self.commits[OLD] + "\n")
        self.real_install(self.commits[NEW], ["core", "alpha", "added", "chosen"])
        entry = {tag: {"id": oid, "commit": oid, "tag": tag} for tag, oid in self.commits.items()}
        self.record = {
            "current": entry[NEW] | {"managed": update.managed_paths(update.installed_components()),
                                     "component_additions": ["added"],
                                     "component_addition_instances": {"added": "added-1"}},
            "previous": entry[OLD] | {"managed": update.managed_paths(["core", "alpha"]), "history": entry[DEEPER]},
            "snapshots": {"successful": "57"}}
        update.save(update.RECORD, self.record)
        self.own = self.config / "mine.txt"
        self.own.write_text("mine\n")
        for name in ("save", "write", "checkout", "switch_promotion_pointer", "install", "remove_components"):
            real = {"install": self.real_install, "remove_components": self.real_remove}.get(name, getattr(update, name))
            self.enterContext(patch.object(update, name, self.counted(real)))
        self.enterContext(patch.object(update, "stage", self.unpack))

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def unpack(self, commit, controller=None):
        tree = self.release / commit
        data = subprocess.run(["git", "-C", self.repo, "archive", commit], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(tree, filter="data")
        (tree / ".hyprbro-release").write_text(f"commit={commit}\n")
        return commit

    def counted(self, call):
        """Every write is a place where power can go: once before it, and once in the middle of an install."""
        def step(*args, **kwargs):
            self.steps += 1
            if self.steps == self.cut:
                os._exit(CUT)
            return call(*args, **kwargs)
        return step

    def real_install(self, ident, components, *, user_only=True, extra=None):
        self.assertTrue(user_only)
        for name in components:
            self.steps += 1
            if self.steps == self.cut:
                os._exit(CUT)
            text = (self.release / ident / name / "text").read_text()
            if name == "alpha":  # as if its hook compiled one
                update.write(self.release.parent / "arcade/hyprbro-arcade", f"program of {ident}\n")
            path = self.config / f"{name}.conf"
            path.write_text(text)
            manifest = self.state / "manifest" / f"{name}.tsv"
            manifest.parent.mkdir(exist_ok=True)
            manifest.write_text(f"{hashlib.sha256(text.encode()).hexdigest()}\tfile\t{path}\n")
            row = self.state / "installed" / name
            instance = [line for line in row.read_text().splitlines() if line.startswith("instance=")] if row.exists() else []
            row.write_text("\n".join([f"from={ident}", *instance]) + "\n")

    def real_remove(self, names):
        for name in names:
            update.remove_additions([name], ())
            (self.state / "manifest" / f"{name}.tsv").unlink(missing_ok=True)
            (self.state / "installed" / name).unlink(missing_ok=True)

    # ------------------------------------------------------------------------------------------------ one start

    def start(self, tag, *, stays, sign_in=True, cut=0, session_only=False):
        """Start the system of TAG. False when the power went in the middle of it."""
        self.identity.write_text(f"# x\nBROS_VERSION={tag[1:]}\n")
        self.stays, self.cut, self.steps = stays, cut, 0
        child = os.fork()
        if not child:
            code = 1
            with open(self.home / "log", "a") as log, redirect_stdout(log), redirect_stderr(log):
                try:
                    self.run_start(tag, sign_in, session_only)
                    code = 0
                except BaseException:
                    traceback.print_exc()
            os._exit(code)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, CUT), f"a start of {tag} failed\n" + (self.home / "log").read_text())
        return code == 0

    def run_start(self, tag, sign_in, session_only):
        if session_only:
            update.match_system()
        elif update.follow_system(tag, self.commits[tag], boot=True) and sign_in:
            pending = update.read(update.RECORD, {})["pending"]
            undo = "fixed_undo" in pending
            left = pending["fixed_undo" if undo else "generation_request"]
            with patch.object(update, "verify_promotion_login"):
                update.recover_promotion_desktop(pending["snapshot"], "undo" if undo else "apply",
                                                 pending["old"]["commit"], left["commit"], left["tag"])
        if not session_only:
            self.finish.assert_not_called()  # back or forward, the start itself was the restart

    def desktop(self):
        """What a person would find: pointer, checkout and every installed file."""
        files = {path.name: path.read_text() for path in sorted(self.config.glob("*.conf"))}
        rows = {name: update.component_instance(name) for name in update.installed_components()}
        return os.readlink(self.release / "current"), update.local_head(), files, rows

    def check(self, tag, *, away=False):
        names = ("core", "alpha", "added", "chosen") if tag == NEW else ("core", "alpha")
        commit = self.commits[tag]
        self.assertEqual(self.desktop(), (commit, commit, {f"{name}.conf": f"{name} of {tag}\n" for name in sorted(names)},
                                          {name: f"{name}-1" for name in sorted(names)}))
        record = update.read(update.RECORD, {})
        self.assertNotIn("pending", record)
        self.assertEqual((record["current"]["tag"], update.FOLLOW.exists()), (tag, away))
        previous = self.release / "previous"
        kept = previous.read_text().strip() if previous.exists() else ""
        if tag == NEW:
            self.assertEqual((record, kept), (self.record, self.commits[OLD]))
        else:
            self.assertEqual((record["undone"], "previous" in record), (commit, False))
            self.assertEqual(kept, self.commits[NEW] if away else "")
        self.assertEqual(self.own.read_text(), "mine\n")

    def snapshot(self):
        return {str(path): (path.lstat().st_mtime_ns, path.lstat().st_ino) for path in self.home.rglob("*")
                if path not in (self.identity, self.home / "log")}

    # ---------------------------------------------------------------------------------------------------- cases

    def test_back_with_the_restore_point_and_forward_with_the_normal_start(self):
        self.start(OLD, stays=False)
        self.check(OLD, away=True)
        self.start(OLD, stays=False)
        self.check(OLD, away=True)
        self.start(NEW, stays=True)
        self.check(NEW)
        self.start(OLD, stays=False)
        self.start(NEW, stays=True)
        self.check(NEW)

    def test_the_programs_of_the_newer_release_wait_for_the_way_forward(self):
        kept = self.release / self.commits[NEW] / ".built/arcade/hyprbro-arcade"
        for cut in range(1, 40):  # wherever the power goes, never the older release's
            done = self.start(OLD, stays=False, cut=cut)
            self.start(OLD, stays=False)
            self.assertEqual(kept.read_text(), f"program of {self.commits[NEW]}\n", cut)
            self.start(NEW, stays=True)
            self.assertFalse(kept.exists())
            if done:
                return
        self.fail("a start with 40 writes")

    def test_before_sign_in_only_the_pointer_and_the_checkout_move(self):
        files = self.desktop()[2]
        self.start(OLD, stays=False, sign_in=False)
        self.assertEqual(self.desktop()[:3], (self.commits[OLD], self.commits[OLD], files))
        self.start(OLD, stays=False)
        self.check(OLD, away=True)

    def test_a_kept_copy_is_the_ordinary_older_release(self):
        self.start(OLD, stays=False)
        self.start(OLD, stays=True)
        self.check(OLD)
        # bro update offers the newer release again, and undo has nothing left to do.
        self.assertTrue(update.newer({"commit": self.commits[NEW], "tag": NEW}, {"channel": "stable"}))
        with self.assertRaisesRegex(update.UpdateError, "already gone back"):
            update.undo_candidate(update.read(update.RECORD, {}), self.commits[OLD], False)

    def test_restoring_without_starting_the_restore_point_first(self):
        self.start(OLD, stays=True)
        self.check(OLD)

    def test_the_release_a_pc_was_installed_with_has_no_tag_in_the_record(self):
        self.record["previous"]["tag"] = None
        update.save(update.RECORD, self.record)
        for session_only in (False, True):
            self.start(OLD, stays=False, session_only=session_only)
            self.check(OLD, away=True)
            self.start(NEW, stays=True, session_only=session_only)
            self.check(NEW)

    def test_a_restore_point_of_the_same_release_leaves_the_home_folder_alone(self):
        before = self.snapshot()
        self.start(NEW, stays=False)
        self.start(NEW, stays=False, session_only=True)
        self.start(NEW, stays=True)
        self.assertEqual(self.snapshot(), before)

    def test_an_update_after_a_kept_copy_ends_the_visit(self):
        # An older release than this one does not know the file, so it can still be there after its next update.
        self.start(OLD, stays=False)
        self.start(OLD, stays=False)
        left = update.FOLLOW.read_bytes()
        self.start(OLD, stays=True)
        update.FOLLOW.write_bytes(left)
        self.git("switch", "-q", "--detach", self.commits[NEW])
        update.switch_promotion_pointer(self.commits[NEW])
        for name in ("added", "chosen"):
            update.write(self.state / "installed" / name, f"installed\ninstance={name}-1\n")
        self.real_install(self.commits[NEW], ["core", "alpha", "added", "chosen"])
        again = copy.deepcopy(self.record) | {"snapshots": {"successful": "61"}}
        self.record = again
        update.save(update.RECORD, again)
        update.write(self.release / "previous", self.commits[OLD] + "\n")
        self.assertEqual(update.left_behind(again), {})
        self.start(OLD, stays=False)
        self.check(OLD, away=True)
        self.start(NEW, stays=True)
        self.check(NEW)

    def test_a_release_whose_folder_is_gone_comes_from_the_repository(self):
        self.start(DEEPER, stays=False)
        self.check(DEEPER, away=True)
        self.start(OLD, stays=False)
        self.check(OLD, away=True)
        self.start(NEW, stays=True)
        self.check(NEW)
        # Not in the record, but in the repository: the signed journal names the commit.
        del self.record["previous"]["history"]
        update.save(update.RECORD, self.record)
        shutil.rmtree(self.release / self.commits[DEEPER])
        self.start(DEEPER, stays=False)
        self.check(DEEPER, away=True)

    def test_a_removed_component_stays_removed(self):
        self.start(OLD, stays=False)
        update.write(self.state / "removed/chosen", "")
        self.start(NEW, stays=True)
        self.assertNotIn("chosen", update.installed_components())
        self.assertFalse((self.config / "chosen.conf").exists())
        self.assertTrue((self.config / "added.conf").exists())

    def test_the_session_does_it_where_the_start_could_not(self):
        self.start(OLD, stays=False, session_only=True)
        self.check(OLD, away=True)
        self.start(NEW, stays=True, session_only=True)
        self.check(NEW)

    def test_desktops_with_a_version_of_their_own_stay(self):
        for kind in ("workbench", "local_edge", "fixed_desktop", "unsigned_edge"):
            with self.subTest(kind=kind):
                record = copy.deepcopy(self.record)
                record["current"][kind] = True
                if kind in ("workbench", "local_edge"):
                    record["current"]["tag"] = None
                update.save(update.RECORD, record)
                before = self.snapshot()
                self.start(OLD, stays=False)
                self.start(OLD, stays=True, session_only=True)
                self.assertEqual(self.snapshot(), before)

    def lose_power_everywhere(self, first, *, stays):
        """Whatever starts next, and wherever the power went, the desktop ends up on that system's release."""
        pristine, middle = (self.home.parent / (self.home.name + name) for name in ("-pristine", "-middle"))
        for path in (pristine, middle):
            self.addCleanup(shutil.rmtree, path, True)
        # Hundreds of starts: a file stands in for the checkout here.
        head = self.home / "head"
        head.write_text(update.local_head())
        for name, call in (("local_head", head.read_text), ("active_commit", update.active_id),
                           ("checkout", self.counted(lambda commit, branch=None: head.write_text(commit)))):
            self.enterContext(patch.object(update, name, call))
        shutil.rmtree(self.repo)
        shutil.copytree(self.home, pristine, symlinks=True)
        # A kept copy took the newer system's place: only the older one can start.
        kept = stays and first == OLD
        cut = 1
        while not self.start(first, stays=stays, cut=cut):
            shutil.copytree(self.home, middle, symlinks=True)
            for following in (OLD,) if kept else (OLD, NEW):
                with self.subTest(cut=cut, following=following):
                    self.start(following, stays=kept or following == NEW)
                    self.check(following, away=following == OLD and not kept)
                    if following == OLD and not kept:
                        self.start(NEW, stays=True)
                        self.check(NEW)
                self.replace(middle)
            shutil.rmtree(middle)
            self.replace(pristine)
            cut += 1
        self.assertGreater(cut, 8)

    def test_power_lost_on_the_way_back(self):
        self.lose_power_everywhere(OLD, stays=False)

    def test_power_lost_in_a_kept_copy(self):
        self.lose_power_everywhere(OLD, stays=True)

    def test_power_lost_on_the_way_forward(self):
        self.start(OLD, stays=False)
        self.lose_power_everywhere(NEW, stays=True)

    def replace(self, source):
        for path in self.home.iterdir():
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        shutil.copytree(source, self.home, symlinks=True, dirs_exist_ok=True)

    # ------------------------------------------------------------------------------------- an unfinished update

    def interrupt(self):
        """The power went while 12.6 was being put in: the root helper had started, and the desktop still waits."""
        for name in ("added", "chosen"):
            (self.state / "installed" / name).unlink()
        self.real_remove(["added", "chosen"])
        self.real_install(self.commits[OLD], ["core", "alpha"])
        old = self.record["previous"]
        pending = {"old": {key: value for key, value in old.items() if key != "history"}, "branch": None,
                   "components": ["alpha", "core"], "snapshot": None, "user_only": False, "fixed_desktop": False,
                   "local_edge": False, "checkout_commit": old["commit"], "release_previous": self.commits[DEEPER],
                   "attempted_tag": NEW, "generation_request": {"commit": self.commits[NEW], "tag": NEW}}
        record = {"current": old, "pending": pending, "snapshots": {"successful": "57"}}
        update.save(update.RECORD, record)
        return record

    def test_a_visit_during_an_unfinished_update_leaves_it_to_the_normal_start(self):
        record = self.interrupt()
        self.start(OLD, stays=False)
        self.assertEqual(update.read(update.RECORD, {}), update.bound_record(copy.deepcopy(record)))
        self.assertEqual(self.desktop()[:2], (self.commits[OLD],) * 2)

    def test_a_kept_copy_ends_an_unfinished_update(self):
        self.interrupt()
        self.start(OLD, stays=False)
        self.start(OLD, stays=True)
        record = update.read(update.RECORD, {})
        self.assertNotIn("pending", record)
        self.assertEqual(record["failed_attempt"], {"from": self.commits[OLD], "tag": NEW})
        self.assertEqual(self.desktop()[2], {"alpha.conf": f"alpha of {OLD}\n", "core.conf": f"core of {OLD}\n"})
        self.start(OLD, stays=True)
        self.assertFalse(update.FOLLOW.exists())
        self.assertEqual((self.release / "previous").exists(), "previous" in record)

    def test_the_session_never_touches_an_unfinished_update(self):
        record = self.interrupt()
        self.start(OLD, stays=True, session_only=True)
        self.assertEqual(update.read(update.RECORD, {}), update.bound_record(copy.deepcopy(record)))

    def test_the_session_sees_a_desktop_the_start_missed(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
        self.addCleanup(sys.path.pop, 0)
        import startup
        request = self.home / "request.json"

        def missed(tag):
            self.identity.write_text(f"BROS_VERSION={tag[1:]}\n")
            return startup.out_of_step(self.identity, update.RECORD, request)

        self.assertEqual((missed(NEW), missed(OLD)), (False, True))
        request.touch()
        self.assertFalse(missed(OLD))
        request.unlink()
        for change in ({"tag": None}, {"fixed_desktop": True}):
            update.save(update.RECORD, self.record | {"current": self.record["current"] | change})
            self.assertFalse(missed(OLD))
        self.interrupt()
        self.assertFalse(missed(OLD))
        update.RECORD.unlink()
        self.assertFalse(missed(OLD))

    # -------------------------------------------------------------------------------------------- bro update

    def net(self, tag, config, fetched):
        self.identity.write_text(f"BROS_VERSION={tag[1:]}\n")
        self.stays = True
        with patch.object(update, "available", side_effect=fetched) as available, redirect_stdout(io.StringIO()) as said:
            moved = update.match_system(config)
        return moved, available.call_count, said.getvalue()

    def test_bro_update_first_brings_the_two_together(self):
        stable = {"channel": "stable"}
        self.assertEqual(self.net(NEW, stable, None), (False, 0, ""))
        moved, fetched, _ = self.net(OLD, stable, None)
        self.assertEqual((moved, fetched), (True, 0))
        self.check(OLD)
        # This session still runs the newer desktop, so it has to be told.
        self.finish.assert_called_once_with(self.commits[NEW], self.commits[OLD], desktop_only=True)

    def test_a_start_that_moved_the_desktop_asks_for_no_restart(self):
        self.identity.write_text(f"BROS_VERSION={OLD[1:]}\n")
        self.stays = True
        self.assertTrue(update.follow_system(OLD, self.commits[OLD], boot=True))
        with redirect_stdout(io.StringIO()):
            self.assertTrue(update.match_system())
        self.check(OLD)
        self.finish.assert_not_called()

    def test_bro_update_fetches_the_release_of_an_even_older_system(self):
        deep = "v2026.12.1"
        self.git("switch", "-q", "--orphan", "deep")
        for name in ("core", "alpha"):
            (self.repo / name / "hooks").mkdir(parents=True)
            (self.repo / name / "hooks/install").write_text("#!/bin/sh\n")
            (self.repo / name / "hooks/install").chmod(0o755)
            (self.repo / name / "text").write_text(f"{name} of {deep}\n")
        (self.repo / "core/update").mkdir()
        (self.repo / "core/update/protocol").write_text("1\n")
        (self.repo / "VERSION").write_text(deep[1:] + "\n")
        self.git("add", "-A")
        self.git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", deep)
        self.commits[deep] = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "--detach", self.commits[NEW])

        def fetch(config, target, import_commit):
            self.assertEqual((target, import_commit), (deep, True))
            return {"commit": self.commits[deep]}

        moved, fetched, said = self.net(deep, {"channel": "stable"}, fetch)
        self.assertEqual((moved, fetched), (True, 1))
        self.assertIn(f"Your system is on {deep} and your desktop is on {NEW}.", said)
        self.check(deep)


if __name__ == "__main__":
    unittest.main()

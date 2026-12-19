"""Signed Stable updates from media with local Git and simulated system actions."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import ExitStack, contextmanager, redirect_stdout
import errno
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
sys.path.insert(0, str(ROOT / "showoff/lib"))
import update
import fixed_release_trust as trust
import update_media as media
from showoff import assets


class UpdateMedia(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="update-media-test-")))
        self.home = self.scratch / "home"
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.home), "XDG_DATA_HOME": str(self.home / "data"), "HYPRBRO_NO_LIVE": "1",
            "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        }, clear=True))
        self.publisher = self.scratch / "publisher"
        self.client = self.scratch / "client"
        self.publisher.mkdir()
        self.drive = self.scratch / "update drive"
        self.other = self.scratch / "other drive"
        self.drive.mkdir()
        self.other.mkdir()
        self.signer, self.wrong = self.scratch / "signer", self.scratch / "wrong"
        for key in (self.signer, self.wrong):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
        trust = self.home / "allowed_signers"
        trust.write_text('bros namespaces="git" ' + self.signer.with_suffix(".pub").read_text())
        self.git(self.publisher, "init", "-q", "-b", "main", "--object-format=sha1")
        self.old = self.commit("v2026.12.1")
        self.git(self.publisher, "clone", "-q", ".", self.client)
        self.state = self.scratch / "state"
        record = self.state / "releases.json"
        self.config = {"channel": "stable", "source": "https://offline.invalid/updates.git"}
        self.settings = self.scratch / "config/config.json"
        update.save(self.settings, self.config)
        self.source_before = self.settings.read_bytes()
        for name, value in {
            "HOME": self.home, "STATE": self.state, "TRUST": trust, "REPO": self.client, "RECORD": record,
            "RELEASE": self.scratch / "release", "STATUS": self.state / "status.json",
            "CONFIG": self.settings.parent, "ready": lambda **kw: ("old-id", self.old),
            "active_commit": lambda: self.old, "active_version": lambda: "v2026.12.1",
            "reconcile_legacy_components": lambda record: None, "fixed_runtime_present": lambda: True,
            "installed_components": lambda: ["core", "showoff"],
        }.items():
            self.enterContext(patch.object(update, name, value))
        self.local_transport = update.available
        self.network = self.enterContext(patch.object(update, "available", side_effect=AssertionError("network used")))
        self.sudo = self.enterContext(patch.object(update, "sudo_ticket", side_effect=AssertionError("sudo used")))
        self.generation = self.enterContext(patch.object(update, "authorize_generation",
                                                        side_effect=AssertionError("generation started")))
        self.enterContext(patch.object(update, "authorize_fixed_desktop",
                                       side_effect=AssertionError("desktop authorization started")))
        self.stage = self.enterContext(patch.object(update, "stage", side_effect=AssertionError("stage used")))
        self.enterContext(patch.object(media, "mounts", side_effect=self.mounted))
        self.addCleanup(lambda: self.assertEqual(self.settings.read_bytes(), self.source_before))

    @staticmethod
    def git(repo, *args):
        return subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                               "-c", "commit.gpgSign=false", *args], check=True,
                              text=True, capture_output=True).stdout.strip()

    def mounted(self):
        for path in (self.drive, self.other):
            with media.directory(path) as fd:
                mounted = media.mount_id(fd)
            yield mounted, path

    def commit(self, tag):
        (self.publisher / "VERSION").write_text(tag[1:] + " Fixture\n")
        self.git(self.publisher, "add", ".")
        self.git(self.publisher, "commit", "-qm", tag)
        return self.git(self.publisher, "rev-parse", "HEAD")

    def publish(self, tag, drive=None, signer=None):
        target = (drive or self.drive) / f"BrOS-{tag}.bundle"
        self.git(self.publisher, "-c", "gpg.format=ssh", "-c", f"user.signingKey={signer or self.signer}",
                 "tag", "-fs", tag, "-m", "A signed update")
        self.git(self.publisher, "bundle", "create", "--version=2", target, f"refs/tags/{tag}")
        return target

    def publish_route(self, offline, *, include_waypoint=True):
        directory = self.publisher / "core/update"
        directory.mkdir(parents=True)
        library = self.publisher / "core/lib"
        library.mkdir()
        shutil.copyfile(ROOT / "core/lib/update_routes.py", library / "update_routes.py")
        manifest, route = directory / "fixed-release.json", directory / "route.json"
        waypoint, final = "v2026.12.2", "v2026.12.3"
        drive = self.drive if offline else self.scratch
        manifest.write_text(json.dumps({"sequence": 2, "minimum_base": 1}))
        route.write_text(json.dumps({"minimum": "v2026.12.0"}))
        waypoint_commit = self.commit(waypoint)
        bundle = self.publish(waypoint, drive=drive)
        if not include_waypoint:
            bundle.unlink()
        waypoint_oid = self.git(self.publisher, "rev-parse", waypoint)
        manifest.write_text(json.dumps({"sequence": 3, "minimum_base": 2}))
        route.write_text(json.dumps({"minimum": waypoint, "waypoint": {
            "tag": waypoint, "commit": waypoint_commit, "tag_object": waypoint_oid,
        }}))
        final_commit = self.commit(final)
        self.publish(final, drive=drive)
        generation = update.route_generation
        self.enterContext(patch.object(update, "route_generation", side_effect=lambda commit: (
            {"sequence": 1} if commit == self.old else generation(commit))))
        return waypoint_commit, final_commit

    def test_missing_stick_waypoint_explains_what_to_copy_before_confirmation(self):
        self.publish_route(offline=True, include_waypoint=False)
        with (patch.object(update, "confirm_route") as confirm, redirect_stdout(StringIO()),
              self.assertRaisesRegex(update.UpdateError, r"Put BrOS-v2026.12.2.bundle on the update drive")):
            update.apply(self.config, None, lock_fd=10)
        confirm.assert_not_called()
        self.generation.assert_not_called()
        self.network.assert_not_called()
        self.assertFalse(update.route_file().exists())

    def exercise_route(self, offline, *, interrupt):
        waypoint_commit, final_commit = self.publish_route(offline)
        if not offline:
            self.network.side_effect = lambda config, *args, **kw: self.local_transport(
                config | {"source": str(self.publisher)}, *args, **kw)
        running = {"tag": "v2026.12.1", "commit": self.old}
        completed = []

        def apply_hop(_config, plan, step, _staging):
            _, release, archive = step
            self.assertEqual(plan["offline"], offline)
            self.assertIsNone(archive)
            running.update(tag=release["tag"], commit=release["commit"])
            completed.append(release["commit"])

        def invoke(_fd):
            if interrupt:
                interrupt_event = first_failure.pop() if first_failure else False
                if interrupt_event:
                    return 1
            plan = update.read(update.route_file(), None)
            apply_hop(self.config, plan, update.next_route_hop(plan), None)
            return 0

        first_failure = [True]
        with (patch.object(update, "active_version", side_effect=lambda: running["tag"]),
              patch.object(update, "active_commit", side_effect=lambda: running["commit"]),
              patch.object(update, "ready", side_effect=lambda **kw: ("active", running["commit"])),
              patch.object(update, "run_route_hop", side_effect=apply_hop),
              patch.object(update, "invoke_route_hop", side_effect=invoke),
              patch.object(update, "confirm_route") as confirm, redirect_stdout(StringIO()) as output):
            if interrupt:
                with self.assertRaisesRegex(update.UpdateError, "Run bro update to continue"):
                    update.apply(self.config, None, lock_fd=10)
                self.assertEqual(completed, [waypoint_commit])
                self.assertTrue(update.route_file().exists())
                # The second launch must use the retained verified bundle refs
                # even if the source changed while the route was suspended.
                self.config["source"] = "https://moved.invalid/updates.git"
                update.save(self.settings, self.config)
                self.source_before = self.settings.read_bytes()
                for bundle in self.drive.glob("*.bundle"):
                    bundle.unlink()
            update.apply(self.config, None, lock_fd=10)
            confirm.assert_called_once()
        self.assertEqual(completed, [waypoint_commit, final_commit])
        self.assertFalse(update.route_file().exists())
        self.assertIn("Undo restores one release at a time", output.getvalue())
        if offline:
            self.network.assert_not_called()

    def test_ota_route_verifies_waypoint_and_confirms_once(self):
        self.exercise_route(offline=False, interrupt=False)

    def test_update_check_shows_the_signed_name_without_changing_the_tag(self):
        tag = "v2026.12.2"
        names = self.publisher / "core/update/display-names.json"
        names.parent.mkdir(parents=True)
        names.write_text(json.dumps({tag: "1.69"}))
        self.commit(tag)
        self.publish(tag, drive=self.scratch)
        config = self.config | {"source": str(self.publisher)}
        self.network.side_effect = self.local_transport
        with redirect_stdout(StringIO()) as output:
            update.report(config, quiet=False)
        self.assertIn("Update available: 1.69 (v2026.12.2)", output.getvalue())
        status = update.read(update.STATUS, {})
        self.assertEqual((status["tag"], status["display_name"]), (tag, "1.69"))

    def test_stick_route_resumes_without_drive_or_another_confirmation(self):
        self.exercise_route(offline=True, interrupt=True)

    def assert_refused(self, reason):
        with self.assertRaisesRegex(update.UpdateError, reason), redirect_stdout(StringIO()):
            update.apply(self.config, None)
        self.network.assert_not_called()
        self.sudo.assert_not_called()
        self.stage.assert_not_called()
        self.generation.assert_not_called()
        self.assertEqual(self.git(self.client, "for-each-ref", update.REF), "")
        self.assertEqual(list(self.state.glob("media-*")), [])

    def test_newest_signed_bundle_reaches_generation_with_local_archive(self):
        self.config |= {"source": update.PUBLIC_STABLE, "auto": True}
        update.save(self.settings, self.config)
        self.source_before = self.settings.read_bytes()
        moved = "https://updates.example.invalid/bros.git"
        old_tag, newest = "v2026.12.2", "v2026.12.10"
        self.commit(old_tag)
        self.publish(old_tag)
        pin = self.publisher / media.ASSET_PIN
        pin.parent.mkdir()
        digest = hashlib.sha256(b"clips").hexdigest()
        archive = f"showoff-assets-{digest[:12]}.tar"
        pin.write_text(f"{digest}  5  https://github.com/bros-workshop/bros-updates/releases/download/{newest}/{archive}\n")
        (self.other / archive).write_bytes(b"clips")
        manifest = self.publisher / "core/update/fixed-release.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"minimum_base": "fixture"}')
        (self.publisher / update.ORIGIN_FILE).write_text(json.dumps({"source": moved}))
        (self.publisher / update.SOURCE_MIGRATION_FILE).write_text(
            json.dumps({"from": self.config["source"], "to": moved}))
        commit = self.commit(newest)
        bundle = self.publish(newest, self.other)
        shutil.copyfile(bundle, self.drive / bundle.name)
        self.stage.side_effect = None
        self.stage.return_value = "new-id"
        self.generation.side_effect = None

        @contextmanager
        def authorize(candidate, predecessor):
            self.assertEqual((candidate["commit"], candidate["tag"], predecessor), (commit, newest, self.old))
            yield "42"

        self.generation.side_effect = authorize

        def install(ident, components, *, user_only, extra):
            self.assertEqual((ident, components, user_only), ("new-id", ["core", "showoff"], True))
            self.assertEqual(extra["HYPRBRO_UPDATE_MEDIA"], "1")
            staged = Path(extra["HYPRBRO_SHOWOFF_ARCHIVE"])
            self.assertEqual(staged.read_bytes(), b"clips")
            self.assertTrue(staged.is_relative_to(self.state))
            self.assertEqual(staged.parent.stat().st_mode & 0o777, 0o700)
            # Once authorized the install can finish with the drive removed.
            shutil.rmtree(self.other)

        active = {"commit": self.old, "tag": "v2026.12.1"}
        with ExitStack() as stubs:
            for name in ("check_tree", "managed_paths", "staged_outputs", "checkout", "refresh"):
                stubs.enter_context(patch.object(update, name, return_value=[]))
            stubs.enter_context(patch.object(update, "active_id", return_value="new-id"))
            stubs.enter_context(patch.object(update, "active_commit", side_effect=lambda: active["commit"]))
            stubs.enter_context(patch.object(update, "active_version", side_effect=lambda: active["tag"]))
            stubs.enter_context(patch.object(update, "local_head", side_effect=lambda: active["commit"]))
            stubs.enter_context(patch.object(update, "flip", side_effect=lambda *_args: active.update(
                commit=commit, tag=newest)))
            stubs.enter_context(patch.object(update, "component_plan", return_value={}))
            stubs.enter_context(patch.object(update, "install", side_effect=install))
            with redirect_stdout(StringIO()) as message:
                update.apply(self.config, None)
        self.assertIn("A signed update", message.getvalue())
        self.assertIn(moved, message.getvalue())
        self.assertEqual(message.getvalue().count(moved), 1)
        self.assertEqual(update.read(self.settings, {}), self.config | {"source": moved, "source_managed_by": commit})
        self.source_before = self.settings.read_bytes()
        self.assertEqual(self.git(self.client, "rev-parse", f"{update.REF}^{{commit}}"), commit)
        saved = update.read(update.RECORD, {})
        self.assertEqual(saved["previous"]["commit"], self.old)
        self.assertEqual(saved["current"]["tag"], newest)
        self.assertNotIn("pending", saved)
        self.assertNotIn("archive", saved["current"])
        self.assertEqual(list(self.state.glob("media-*")), [])
        self.network.assert_not_called()
        self.sudo.assert_not_called()

    def signed_source_move(self, before, after, tag):
        directory = self.publisher / "core/update"
        directory.mkdir(parents=True, exist_ok=True)
        (self.publisher / update.ORIGIN_FILE).write_text(json.dumps({"source": after}))
        (self.publisher / update.SOURCE_MIGRATION_FILE).write_text(json.dumps({"from": before, "to": after}))
        self.commit(tag)
        self.publish(tag)
        with ExitStack() as staging, redirect_stdout(StringIO()):
            candidate, _ = update.media_candidate(self.config, staging)
        return candidate

    def test_source_move_replays_after_the_config_write_and_undoes_one_hop_at_a_time(self):
        first_source = self.config["source"]
        second_source = "https://second.invalid/bros.git"
        final_source = "https://final.invalid/bros.git"
        first = self.signed_source_move(first_source, second_source, "v2026.12.2")
        last = self.signed_source_move(second_source, final_source, "v2026.12.3")

        def settle(active, receipt, *, undo=False):
            current = {"id": active[:12], "commit": active}
            record = {"current": current, "source_migration_pending": {"receipt": receipt, "undo": undo}}
            update.save(update.RECORD, record)
            with (patch.object(update, "active_id", return_value=current["id"]),
                  patch.object(update, "active_commit", return_value=active),
                  patch.object(update, "local_head", return_value=active), redirect_stdout(StringIO()) as output):
                update.settle_source_migration(record)
                update.settle_source_migration(update.read(update.RECORD, {}))
            return output.getvalue()

        # Explicit overrides and mismatching legacy settings stay user-owned.
        for setting in ({"source": first_source, "source_override": True},
                        {"source": "https://other.invalid/bros.git"}, {"source": ""}):
            update.save(self.settings, self.config | setting)
            self.assertIsNone(update.prepare_source_migration(first))
        update.save(self.settings, self.config)

        first_receipt = update.prepare_source_migration(first)
        self.assertIsNotNone(first_receipt)
        # Simulate losing power after the config write and before clearing the intent.
        update.save(self.settings, self.config | {"source": second_source, "source_managed_by": first["commit"]})
        output = settle(first["commit"], first_receipt)
        self.assertEqual(output.count(second_source), 1)
        self.assertEqual(update.read(update.RECORD, {})["current"]["source_migration"], first_receipt)

        last_receipt = update.prepare_source_migration(last)
        self.assertEqual(last_receipt["prior"], first["commit"])
        self.assertEqual(settle(last["commit"], last_receipt).count(final_source), 1)
        self.assertEqual(update.read(self.settings, {})["source"], final_source)
        self.assertEqual(settle(first["commit"], last_receipt, undo=True).count(second_source), 1)
        self.assertEqual(update.read(self.settings, {}), self.config | {
            "auto": False, "source": second_source, "source_managed_by": first["commit"],
        })
        self.assertEqual(settle(self.old, first_receipt, undo=True).count(first_source), 1)
        self.assertEqual(update.read(self.settings, {}), self.config | {"auto": False})

        # A later user choice wins even when it has the generated destination URL.
        custom = self.config | {"source": second_source, "source_override": True, "auto": True}
        update.save(self.settings, custom)
        self.assertEqual(settle(self.old, first_receipt, undo=True), "")
        self.assertEqual(update.read(self.settings, {}), custom)
        self.source_before = self.settings.read_bytes()
        self.network.assert_not_called()

    def test_signed_source_migration_rejects_an_insecure_destination(self):
        directory = self.publisher / "core/update"
        directory.mkdir(parents=True)
        (self.publisher / update.SOURCE_MIGRATION_FILE).write_text(json.dumps({
            "from": self.config["source"], "to": "http://untrusted.invalid/bros.git",
        }))
        self.commit("v2026.12.2")
        self.publish("v2026.12.2")
        self.assert_refused("source migration|anonymous HTTPS|public Git clone URL")

    def test_media_and_normal_transport_verify_the_same_candidate(self):
        tag = "v2026.12.2"
        self.commit(tag)
        self.publish(tag)
        config = self.config | {"source": str(self.publisher)}
        ordinary = self.local_transport(config, tag)
        cached = (self.state / "verified.json").read_bytes()
        with ExitStack() as staging, redirect_stdout(StringIO()):
            candidate, archive = update.media_candidate(self.config, staging)
        self.assertEqual(candidate, ordinary)
        self.assertIsNone(archive)
        self.assertEqual((self.state / "verified.json").read_bytes(), cached)

    def test_bad_highest_does_not_install_signed_lower_version(self):
        self.commit("v2026.12.2")
        self.publish("v2026.12.2")
        self.commit("v2026.12.3")
        self.publish("v2026.12.3", self.other, self.wrong)
        self.assert_refused("v2026.12.3.*no valid signature")

    def test_old_media_does_not_block_the_online_channel(self):
        (self.drive / "BrOS-v2026.12.0.bundle").write_bytes(b"outdated incomplete media")
        self.publish("v2026.12.1", self.other)
        with self.assertRaisesRegex(AssertionError, "network used"), redirect_stdout(StringIO()):
            update.apply(self.config, None)
        self.network.assert_called_once_with(self.config, None, import_commit=True)

    def test_signed_media_cannot_replace_the_installed_version_in_place(self):
        (self.publisher / "changed").write_text("different signed tree")
        self.commit("v2026.12.1")
        self.publish("v2026.12.1")
        self.assert_refused("differs from the installed release")

    def test_two_different_signed_tags_for_same_version(self):
        tag = "v2026.12.2"
        self.commit(tag)
        self.publish(tag)
        (self.publisher / "changed").touch()
        self.commit(tag)
        self.publish(tag, self.other)
        self.assert_refused("Two different signed releases")

    def test_bundle_symlink_is_refused(self):
        tag = "v2026.12.2"
        self.commit(tag)
        outside = self.publish(tag, self.scratch)
        (self.drive / outside.name).symlink_to(outside)
        self.assert_refused("regular file")

    def test_incomplete_or_disconnected_bundle_is_refused(self):
        tag = "v2026.12.2"
        self.commit(tag)
        path = self.publish(tag)
        path.write_bytes(path.read_bytes()[:-12])
        self.assert_refused("complete, valid pack")
        self.publish(tag)
        import_bundle = media.import_bundle

        def unplug(bundle, *args, **kwargs):
            path.unlink()
            return import_bundle(bundle, *args, **kwargs)

        with patch.object(media, "import_bundle", side_effect=unplug):
            self.assert_refused("drive is connected")

    def test_extra_pack_bytes_refused(self):
        tag = "v2026.12.2"
        self.commit(tag)
        path = self.publish(tag)
        with path.open("ab") as out:
            out.write(b"trailing")
        self.assert_refused("outside its Git pack|complete, valid pack")

    def test_bad_optional_archive_is_never_passed_to_install(self):
        tag = "v2026.12.2"
        pin = self.publisher / media.ASSET_PIN
        pin.parent.mkdir()
        digest = hashlib.sha256(b"clips").hexdigest()
        archive = f"showoff-assets-{digest[:12]}.tar"
        pin.write_text(f"{digest}  5  https://example.invalid/{archive}\n")
        (self.drive / archive).write_bytes(b"wrong")
        self.commit(tag)
        self.publish(tag)
        with ExitStack() as staging, redirect_stdout(StringIO()) as message:
            candidate, ready = update.media_candidate(self.config, staging)
            self.assertEqual(candidate["tag"], tag)
            self.assertIsNone(ready)
            self.assertEqual(list(self.state.glob("media-assets-*/*.tar")), [])
        self.assertIn("couldn't verify the Show Off clips", message.getvalue())

    def test_empty_media_and_explicit_target_use_normal_transport(self):
        with self.assertRaisesRegex(AssertionError, "network used"):
            update.apply(self.config, None)
        self.network.assert_called_once_with(self.config, None, import_commit=True)
        with patch.object(media, "mounts", side_effect=AssertionError("media inspected")):
            with self.assertRaisesRegex(AssertionError, "network used"):
                update.apply(self.config, "v2026.12.2")
        self.network.assert_called_with(self.config, "v2026.12.2", import_commit=True)

    def test_pending_recovery_blocks_media_and_network(self):
        update.save(update.RECORD, {"pending": {}})
        with patch.object(media, "mounts", side_effect=AssertionError("media inspected")):
            with self.assertRaisesRegex(update.UpdateError, "interrupted"):
                update.apply(self.config, None)
        self.network.assert_not_called()


class DeviceEvidence(unittest.TestCase):
    def test_usb_bridge_with_fixed_removable_bit_and_native_removable_disk(self):
        with tempfile.TemporaryDirectory(prefix="media-sysfs-") as tmp:
            sysfs = Path(tmp)
            virtual_sys = sysfs / "bus/usb"
            virtual_sys.mkdir(parents=True)
            block = sysfs / "block"
            block.mkdir()
            for num, kind, removable in [(1, "usb-bridge", "0"), (2, "internal", "0"), (3, "card", "1")]:
                path = sysfs / kind / "disk"
                part = path / "partition"
                part.mkdir(parents=True)
                (path / "removable").write_text(removable)
                (block / f"8:{num}").symlink_to(part)
            (sysfs / "usb-bridge/subsystem").symlink_to("/sys/bus/usb")
            records = sysfs / "mountinfo"
            records.write_text("11 1 8:1 / /run/media/me/Update\\040Drive rw - exfat /dev/test1 rw\n"
                               "12 1 8:2 / /run/media/me/Internal rw - ext4 /dev/test2 rw\n"
                               "13 1 8:3 / /run/media/me/Card rw - ext4 /dev/test3 rw\n"
                               "14 1 0:50 / /run/media/me/Fake rw - tmpfs /dev/test1 rw\n"
                               "15 1 8:1 /nested /run/media/me/Bind rw - exfat /dev/test1 rw\n")
            with patch.object(media, "MOUNTINFO", records), patch.object(media, "BLOCK_DEVICES", block):
                self.assertEqual(list(media.mounts()), [(11, Path("/run/media/me/Update Drive")),
                                                       (13, Path("/run/media/me/Card"))])


class DriveLimits(unittest.TestCase):
    """The drive reader and the root-bound pack have sanity ceilings, not a 256 MiB product limit."""
    OLD_LIMIT = 256 * 1024**2
    HEADER = b"# v2 git bundle\n" + b"a" * 40 + b" refs/tags/v2026.12.9\n\n"

    def setUp(self):
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="drive-limits-test-")))
        self.drive = self.scratch / "drive"
        self.drive.mkdir()
        self.volume = os.open(self.drive, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.volume)
        self.calls = []

    def bundle(self, size):
        # A sparse file: the apparent size is real to stat, nothing is written.
        path = self.drive / "BrOS-v2026.12.9.bundle"
        path.write_bytes(self.HEADER + b"PACK")
        os.truncate(path, size)
        return media.Bundle(self.volume, media.mount_id(self.volume), path.name, "v2026.12.9")

    def reader(self, fail=None):
        def read(*args, stdin=None, timeout=None):
            self.calls.append((args, timeout))
            if args[0] == "index-pack":
                if fail:
                    raise fail
                os.lseek(stdin.fileno(), 0, os.SEEK_END)
                return subprocess.CompletedProcess(args, 0, "pack\t" + "0" * 40 + "\n", "")
            return subprocess.CompletedProcess(args, 0, "", "")
        return read

    def test_bundle_over_the_old_limit_is_accepted_with_a_scaled_timeout(self):
        size = 300 * 2**20
        with patch.object(media, "free_bytes", return_value=2 * size + media.SPACE_MARGIN):
            media.import_bundle(self.bundle(size), self.reader(), "refs/x", state=self.scratch)
        self.assertGreater(size, self.OLD_LIMIT)
        self.assertEqual(self.calls[0][1], 300 + 300)
        self.assertEqual(media.index_timeout(1), 301)

    def test_ceiling_is_its_own_constant_just_under_four_gib(self):
        self.assertEqual(media.DRIVE_BUNDLE_CEILING, 4 * 1024**3 - 1)
        self.assertFalse(hasattr(media, "BUNDLE_LIMIT"))
        media.import_bundle(self.bundle(media.DRIVE_BUNDLE_CEILING), self.reader(), "refs/x")
        with self.assertRaisesRegex(media.MediaError, r"larger than BrOS can read from an update drive") as caught:
            media.import_bundle(self.bundle(media.DRIVE_BUNDLE_CEILING + 1), self.reader(), "refs/x")
        self.assertNotIn("MiB", str(caught.exception))

    def test_too_little_free_space_is_refused_plainly_before_indexing(self):
        size = 300 * 2**20
        with patch.object(media, "free_bytes", return_value=2 * size + media.SPACE_MARGIN - 1):
            with self.assertRaisesRegex(media.MediaError, r"enough free space.*Free up about 1 GB") as caught:
                media.import_bundle(self.bundle(size), self.reader(), "refs/x", state=self.scratch)
        self.assertNotIn("MiB", str(caught.exception))
        self.assertEqual(self.calls, [])

    def test_out_of_space_during_indexing_gets_the_same_message(self):
        git = subprocess.CalledProcessError(128, "git", stderr="fatal: write error: No space left on device")
        for failure in (git, OSError(errno.ENOSPC, "No space left on device")):
            with self.subTest(failure=type(failure).__name__):
                with self.assertRaisesRegex(media.MediaError, "enough free space"):
                    media.import_bundle(self.bundle(1024), self.reader(failure), "refs/x")
        with self.assertRaisesRegex(media.MediaError, "complete, valid pack"):
            media.import_bundle(self.bundle(1024), self.reader(subprocess.CalledProcessError(1, "git", stderr="bad")),
                                "refs/x")
        with self.assertRaisesRegex(media.MediaError, "took too long"):
            media.import_bundle(self.bundle(1024), self.reader(subprocess.TimeoutExpired("git", 1)), "refs/x")

    def test_root_pack_ceiling_replaces_the_fixed_256_mib(self):
        self.assertEqual(trust.STAGED_PACK_CEILING, 4 * 1024**3 - 1)
        self.assertFalse(hasattr(trust, "BUNDLE_LIMIT"))
        self.assertGreater(trust.STAGED_PACK_CEILING, self.OLD_LIMIT)

    def test_root_copy_refuses_a_full_disk_and_maps_out_of_space(self):
        staged = self.scratch / "stage"
        staged.mkdir()
        (staged / "release.bundle").write_bytes(b"x" * 1000)
        with trust.directory(staged) as fd:
            with patch.object(trust, "free_bytes", return_value=1000 + trust.SPACE_MARGIN - 1):
                with self.assertRaisesRegex(ValueError, "enough free space"):
                    trust.copy_input(fd, "release.bundle", self.scratch / "copy", limit=2000, check_space=True)
            with patch.object(trust, "free_bytes", return_value=1000 + trust.SPACE_MARGIN):
                trust.copy_input(fd, "release.bundle", self.scratch / "copy", limit=2000, check_space=True)
            full = unittest.mock.Mock()
            full.parent = self.scratch
            full.open.side_effect = OSError(errno.ENOSPC, "No space left on device")
            with self.assertRaisesRegex(ValueError, "enough free space"):
                trust.copy_input(fd, "release.bundle", full, limit=2000)

    def tag_repo(self):
        repo = self.scratch / "repo"
        repo.mkdir()
        run = lambda *args: subprocess.run(["git", "-C", repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                            "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", *args],
                                           check=True, text=True, capture_output=True).stdout.strip()
        run("init", "-q", "-b", "main")
        (repo / "VERSION").write_text("2026.12.9 Fixture\n")
        run("add", ".")
        run("commit", "-qm", "release")
        run("tag", "-a", "-m", "release", "v2026.12.9")
        candidate = {"tag": "v2026.12.9", "commit": run("rev-parse", "HEAD"),
                     "tag_object": run("rev-parse", "refs/tags/v2026.12.9")}
        return repo, candidate

    def test_pack_desktop_tag_ceiling_and_full_disk(self):
        repo, candidate = self.tag_repo()
        env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        with patch.object(update, "REPO", repo), patch.dict(os.environ, env):
            update.pack_desktop_tag(candidate, self.scratch / "ok.bundle")
            self.assertTrue((self.scratch / "ok.bundle").read_bytes().startswith(b"# v2 git bundle\n"))
            with patch.object(update, "STAGED_PACK_CEILING", 100):
                with self.assertRaisesRegex(update.UpdateError, "larger than BrOS will prepare") as caught:
                    update.pack_desktop_tag(candidate, self.scratch / "big.bundle")
                self.assertNotIn("256", str(caught.exception))
            usage = shutil._ntuple_diskusage(10**9, 10**9 - 1, 0)
            with patch.object(update.shutil, "disk_usage", return_value=usage):
                with self.assertRaisesRegex(update.UpdateError, "enough free space"):
                    update.pack_desktop_tag(candidate, self.scratch / "full.bundle")
            self.assertFalse((self.scratch / "full.bundle").exists())


class ShowOffMedia(unittest.TestCase):
    def test_install_hook_checks_the_tracked_media_and_unpacks_nothing(self):
        with tempfile.TemporaryDirectory(prefix="showoff-hook-test-") as tmp:
            scratch = Path(tmp)
            hook_lib = scratch / "core/lib"
            stub_bin = scratch / "bin"
            showoff_bin = scratch / "showoff/bin"
            for path in (hook_lib, stub_bin, showoff_bin):
                path.mkdir(parents=True)
            (hook_lib / "hooks.sh").write_text('bro_dry_run() { return 1; }\nbro_say() { printf "%s\\n" "$*"; }\n')
            (scratch / "showoff/showoff-assets.tar").touch()
            make = stub_bin / "make"
            make.write_text("#!/bin/sh\nexit 0\n")
            make.chmod(0o755)
            stub = showoff_bin / "showoff-assets"
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >>"$CALLS"\n[ "$1" = unpack-media ]\n')
            stub.chmod(0o755)
            calls = scratch / "calls"
            staged = scratch / "staged.tar"
            staged.touch()
            env = {"PATH": f"{stub_bin}:/usr/bin:/bin", "HOME": str(scratch), "TMPDIR": str(scratch),
                   "HYPRBRO_ROOT": str(scratch), "HYPRBRO_LIB": str(scratch / "lib"),
                   "HYPRBRO_UPDATE_MEDIA": "1", "HYPRBRO_NO_LIVE": "1", "CALLS": str(calls)}
            hook = ROOT / "showoff/hooks/install"
            result = subprocess.run(["bash", hook], env=env, check=True, text=True, capture_output=True)
            self.assertIn("plays the classic reel", result.stdout)
            checked = f"check {scratch}/showoff/media"
            self.assertEqual(calls.read_text().splitlines(), [checked])
            calls.unlink()
            subprocess.run(["bash", hook], env=env | {"HYPRBRO_SHOWOFF_ARCHIVE": str(staged)},
                           check=True, text=True, capture_output=True)
            self.assertEqual(calls.read_text().splitlines(), [checked])

    def test_failed_archive_and_new_manifest_leave_previous_reel_in_place(self):
        with tempfile.TemporaryDirectory(prefix="showoff-media-test-") as tmp:
            data = Path(tmp)
            old_manifest = data / "old-manifest"
            new_manifest = data / "new-manifest"
            legacy = data / "hyprbro/showoff"
            legacy.mkdir(parents=True)
            (legacy / "clip").write_text("previous clip")
            source = data / "source"
            source.mkdir()
            (source / "clip").write_text("new clip")
            assets.write_manifest(legacy, old_manifest)
            assets.write_manifest(source, new_manifest)
            archive = data / "clips.tar"
            assets.pack(source, archive, manifest_path=new_manifest)
            bad = data / "bad.tar"
            bad.write_bytes(b"truncated")
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(data)}, clear=True):
                with patch.object(assets, "MANIFEST", new_manifest):
                    with self.assertRaises(assets.Bad):
                        assets.unpack_media(bad)
                    self.assertEqual(assets.root(), legacy)
                    assets.unpack_media(archive)
                    self.assertEqual((assets.root() / "clip").read_text(), "new clip")
                    self.assertEqual(assets.check(manifest_path=new_manifest), [])
                with patch.object(assets, "MANIFEST", old_manifest):
                    self.assertEqual(assets.root(), legacy)
                    self.assertEqual((assets.root() / "clip").read_text(), "previous clip")


if __name__ == "__main__":
    unittest.main()

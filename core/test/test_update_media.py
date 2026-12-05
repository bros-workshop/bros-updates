"""Signed Stable updates from media with local Git and simulated system actions."""
from contextlib import ExitStack, contextmanager, redirect_stdout
import hashlib
from io import StringIO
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

        with ExitStack() as stubs:
            for name in ("check_tree", "managed_paths", "staged_outputs", "checkout", "flip", "refresh"):
                stubs.enter_context(patch.object(update, name, return_value=[]))
            stubs.enter_context(patch.object(update, "component_plan", return_value={}))
            stubs.enter_context(patch.object(update, "install", side_effect=install))
            with redirect_stdout(StringIO()) as message:
                update.apply(self.config, None)
        self.assertIn("A signed update", message.getvalue())
        self.assertEqual(self.git(self.client, "rev-parse", f"{update.REF}^{{commit}}"), commit)
        saved = update.read(update.RECORD, {})
        self.assertEqual(saved["previous"]["commit"], self.old)
        self.assertEqual(saved["current"]["tag"], newest)
        self.assertNotIn("pending", saved)
        self.assertNotIn("archive", saved["current"])
        self.assertEqual(list(self.state.glob("media-*")), [])
        self.network.assert_not_called()
        self.sudo.assert_not_called()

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

        def unplug(bundle, *args):
            path.unlink()
            return import_bundle(bundle, *args)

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


class ShowOffMedia(unittest.TestCase):
    def test_install_hook_uses_only_the_media_staging_path(self):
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
            self.assertEqual(calls.read_text().splitlines(), ["check"])
            calls.unlink()
            subprocess.run(["bash", hook], env=env | {"HYPRBRO_SHOWOFF_ARCHIVE": str(staged)},
                           check=True, text=True, capture_output=True)
            self.assertEqual(calls.read_text().splitlines(), ["check", f"unpack-media {staged}"])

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

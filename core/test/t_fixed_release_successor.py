"""Check the installed verifier's generation handoff with actual signed bundles."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import copy
from contextlib import redirect_stderr
from io import StringIO
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from fixed_release import (LEXAR, authenticate, check_desktop_candidate, desktop_projection, directory,
                           generation_delta, validate_successor)


class Successor(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.base / "source"
        self.repo.mkdir()
        self.signer = self.base / "signer"
        self.run_cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.signer)
        self.anchor = 'bros namespaces="git" ' + self.signer.with_suffix(".pub").read_text()
        self.git("init", "--quiet", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@invalid")
        self.manifest = self.repo / "core/update/fixed-release.json"
        self.manifest.parent.mkdir(parents=True)
        self.hook = self.repo / "dropin/hooks/install-root"
        self.hook.parent.mkdir(parents=True)
        self.hook.write_text("#!/bin/sh\nexit 0\n")
        self.hook.chmod(0o755)
        old = self.commit({"sequence": 4}, "v2026.12.1")
        self.active = {"phase": "active", "authorization": old}

    def run_cmd(self, *args):
        return subprocess.run(args, cwd=self.repo, check=True, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()

    def git(self, *args):
        return self.run_cmd("git", "-c", "core.hooksPath=/dev/null", *args)

    def commit(self, manifest, tag, key=None):
        self.manifest.write_text(json.dumps(manifest))
        (self.repo / "VERSION").write_text(tag[1:] + " Full Send\n")
        self.git("add", "--", "VERSION", self.manifest.relative_to(self.repo), self.hook.relative_to(self.repo))
        self.git("-c", "commit.gpgSign=false", "commit", "--quiet", "-m", "Fixture release")
        self.git("-c", "gpg.format=ssh", "-c", f"user.signingkey={key or self.signer}",
                 "tag", "-s", tag, "-m", "Fixture release")
        return {"channel": "stable", "tag": tag, "commit": self.git("rev-parse", "HEAD"),
                "sequence": manifest["sequence"], "selected": ["steam", "welcome"]}

    def signed_stage(self, pending):
        stage = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.base)))
        self.git("bundle", "create", stage / "release.bundle", f"refs/tags/{pending['tag']}")
        return stage

    def authorize(self, pending, scope=None):
        work = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.base)))
        stage = self.signed_stage(pending)
        if scope:
            scope(stage)
        with directory(stage) as inputs:
            signed, _ = authenticate(work, inputs, pending, self.anchor)
        return validate_successor(self.active, pending, signed)

    def test_authorizes_changed_root_tree_from_exact_active_generation(self):
        self.hook.write_text("#!/bin/sh\n# revised splash fixtures\nexit 0\n")
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2")
        self.authorize(pending)

    def test_skips_generations_if_installed_base_meets_signed_minimum(self):
        pending = self.commit({"sequence": 6, "minimum_base": 4}, "v2026.12.3")
        self.authorize(pending)

    def test_welcome_can_skip_from_december_zero_to_toolkit_generation(self):
        self.active["authorization"] = self.commit({"sequence": 1}, "v2026.12.0")
        pending = self.commit({"sequence": 5, "minimum_base": 1}, "v2026.12.3")
        self.authorize(pending)

    def test_refuses_if_installed_base_is_older_than_signed_minimum(self):
        pending = self.commit({"sequence": 6, "minimum_base": 5}, "v2026.12.3")
        with self.assertRaises(ValueError):
            self.authorize(pending)

    def test_signed_successor_cannot_change_profile_factory_or_channel(self):
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2")
        with self.assertRaises(ValueError):
            self.authorize(pending | {"selected": ["nvidia", "steam", "welcome"]})
        with self.assertRaises(ValueError):
            self.authorize(pending | {"channel": "edge"})
        self.active["authorization"]["factory"] = LEXAR
        with self.assertRaises(ValueError):
            self.authorize(pending)

    def test_new_sequence_with_older_public_tag_fails(self):
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.0")
        with self.assertRaises(ValueError):
            self.authorize(pending)

    def test_desktop_gate_uses_new_active_generation_after_handoff(self):
        self.hook.write_text("#!/bin/sh\n# revised splash fixture\nexit 0\n")
        manifest = {"sequence": 5, "minimum_base": 4}
        installed = self.commit(manifest, "v2026.12.2")
        self.authorize(installed)
        self.active = {"phase": "active", "authorization": installed,
                       "desktop_projection": desktop_projection(self.repo, installed["commit"])}
        desktop = self.commit(manifest, "v2026.12.3")
        with directory(self.signed_stage(desktop)) as inputs:
            work = self.base / "desktop-verification"
            work.mkdir()
            check_desktop_candidate(work, inputs, desktop, self.active, self.anchor)
        self.hook.write_text("#!/bin/sh\n# another root change\nexit 0\n")
        changed = self.commit(manifest, "v2026.12.4")
        with directory(self.signed_stage(changed)) as inputs:
            work = self.base / "changed-root-verification"
            work.mkdir()
            with self.assertRaisesRegex(ValueError, "require a new system generation"):
                check_desktop_candidate(work, inputs, changed, self.active, self.anchor)

    def test_valid_old_tag_cannot_be_used_against_new_active_journal(self):
        old = self.active["authorization"]
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2")
        self.authorize(pending)
        self.active["authorization"] = pending
        with self.assertRaises(ValueError):
            self.authorize(old)

    def test_refuses_successor_during_recovery(self):
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2")
        for phase in ("prepared", "packages-applied", "restoring", "restored"):
            with self.subTest(phase=phase):
                self.active["phase"] = phase
                active = copy.deepcopy(self.active)
                with self.assertRaises(ValueError):
                    self.authorize(pending)
                self.assertEqual(self.active, active)

    def test_rejects_wrong_signer_and_modified_bundle_before_policy(self):
        other = self.base / "other"
        self.run_cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", other)
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2", key=other)
        with self.assertRaisesRegex(ValueError, "verify-tag"):
            self.authorize(pending)
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.3")
        with self.assertRaises(ValueError):
            self.authorize(pending, lambda stage: (stage / "release.bundle").write_bytes(b"bad bundle"))

    def setup_installed_launcher(self):
        source = Path(__file__).resolve().parents[1]
        install = self.base / "installed"
        install.mkdir()
        for name, relative in (
            ("launcher", "libexec/bro-fixed-release.py"),
            ("fixed_release_trust", "lib/fixed_release_trust.py"),
        ):
            path = install / Path(relative).name
            shutil.copyfile(source / relative, path)
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            setattr(self, name, module)
        self.launcher.INSTALL = install
        self.state = self.base / "state"
        self.state.mkdir(mode=0o700)
        self.marker = self.base / "executed.json"
        old_policy = install / "policy_identity.py"
        old_policy.write_text("identity = 'installed policy'\n")
        self.installed_bytes = {file: file.read_bytes() for file in install.iterdir()}

        candidate = self.repo / "core/libexec/bro-fixed-release.py"
        candidate.parent.mkdir(parents=True)
        candidate.write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "_, action, workspace, tag, commit, *arguments = sys.argv\n"
            "work = Path(workspace)\n"
            "assert Path(__file__) == work / 'runtime/apply.py'\n"
            "assert work.stat().st_mode & 0o077 == 0 and (work / 'release.bundle').is_file()\n"
            "sys.path.insert(0, str(work / 'runtime/core/lib'))\n"
            "from policy_identity import identity\n"
            f"Path({str(self.marker)!r}).write_text(json.dumps("
            "[identity, action, tag, commit, arguments, os.environ['SUDO_UID']]))\n"
        )
        candidate_lib = self.repo / "core/lib/policy_identity.py"
        candidate_lib.parent.mkdir(parents=True)
        candidate_lib.write_text("identity = 'signed candidate policy'\n")
        self.git("add", "--", candidate.relative_to(self.repo), candidate_lib.relative_to(self.repo))

    def launch_installed(self, stage, pending, action, *, replace_input=False, expected=0):
        if action == "--apply-legacy":
            path = self.state / "pending.json"
            path.write_text(json.dumps(pending))
            path.chmod(0o600)
            arguments = [str(stage)]
        else:
            arguments = [action, str(stage), pending["tag"], pending["commit"], self.active["authorization"]["commit"]]

        authenticate = self.fixed_release_trust.authenticate_tag

        def verify(private, fd, request):
            authenticate(private, fd, request, self.anchor)
            if replace_input:
                original = stage / "release.bundle"
                original.unlink()
                original.write_bytes(b"Replaced after authentication")

        def fixture_path(value):
            return self.state if value == "/var/lib/bros-fixed-release" else Path(value)

        with (patch.dict(sys.modules, {"fixed_release_trust": self.fixed_release_trust}),
              patch.object(self.fixed_release_trust, "authenticate_tag", side_effect=verify),
              patch.object(self.launcher, "Path", side_effect=fixture_path),
              patch.object(sys, "path", list(sys.path)),
              patch.object(sys, "dont_write_bytecode", True),
              patch.object(sys, "argv", [self.launcher.__file__, *arguments]),
              patch.dict(os.environ, {"SUDO_UID": "1000"}),
              self.assertRaises(SystemExit) as status):
            self.launcher.main()
        self.assertEqual(status.exception.code, expected)

    def test_installed_launcher_delegates_both_entries_to_private_signed_runtime(self):
        if os.geteuid() != 0:
            self.skipTest("The installed launcher fixture runs in the root test namespace")
        self.setup_installed_launcher()
        pending = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2")
        for action in ("--apply-legacy", "--apply-generation"):
            with self.subTest(action=action):
                stage = self.signed_stage(pending)
                previous = []
                if action == "--apply-legacy":
                    protected = self.state / "legacy-stage"
                    shutil.copytree(stage, protected)
                    stage = protected
                else:
                    previous = [self.active["authorization"]["commit"]]
                self.launch_installed(stage, pending, action, replace_input=True)
                self.assertEqual(json.loads(self.marker.read_bytes()),
                                 ["signed candidate policy", action, pending["tag"], pending["commit"],
                                  previous, "1000"])
                self.marker.unlink()
        self.assertEqual({file: file.read_bytes() for file in self.launcher.INSTALL.iterdir()}, self.installed_bytes)
        self.assertEqual(list(self.state.glob("verified-*")), [])

    def test_installed_launcher_refuses_tamper_and_wrong_signer_before_execution(self):
        if os.geteuid() != 0:
            self.skipTest("The installed launcher fixture runs in the root test namespace")
        self.setup_installed_launcher()
        other = self.base / "other"
        self.run_cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", other)
        untrusted = self.commit({"sequence": 5, "minimum_base": 4}, "v2026.12.2", key=other)
        signed = self.commit({"sequence": 6, "minimum_base": 4}, "v2026.12.3")
        bad_stage = self.signed_stage(signed)
        bundle = bad_stage / "release.bundle"
        original = bundle.read_bytes()
        bundle.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        for stage, request, message in (
            (self.signed_stage(untrusted), untrusted, "verify-tag"),
            (bad_stage, signed, "fetch"),
            (self.signed_stage(signed), signed | {"commit": untrusted["commit"]}, "commit differs"),
        ):
            with self.subTest(tag=request["tag"], message=message), redirect_stderr(StringIO()) as errors:
                self.launch_installed(stage, request, "--apply-generation", expected=4)
                self.assertIn(message, errors.getvalue())
            self.assertFalse(self.marker.exists())
        self.assertEqual({file: file.read_bytes() for file in self.launcher.INSTALL.iterdir()}, self.installed_bytes)
        self.assertEqual(list(self.state.glob("verified-*")), [])


class GenerationDelta(unittest.TestCase):
    def test_computes_add_upgrade_and_remove_from_complete_inventories(self):
        before = {"bros-qoopa": ("5.6.0-1.8", "x86_64"), "linux-cachyos": ("7.3.5-2", "x86_64"),
                  "obsolete-demo": ("1-1", "any")}
        after = {"bros-qoopa": ("5.6.0-1.9", "x86_64"), "linux-cachyos": ("7.3.5-2", "x86_64"),
                 "new-demo": ("1-1", "any")}
        self.assertEqual(generation_delta(before, after),
                         ({"bros-qoopa": ("5.6.0-1.9", "x86_64"), "new-demo": ("1-1", "any")}, ["obsolete-demo"]))
        self.assertEqual(generation_delta(after, after), ({}, []))

    def test_refuses_changes_to_foundation_packages(self):
        for package in ("linux-cachyos", "linux-cachyos-headers", "limine", "limine-mkinitcpio",
                        "shim-signed", "sbctl", "nvidia-utils", "hyprland", "pacman", "glibc"):
            old, new = {package: ("1-1", "x86_64")}, {package: ("2-1", "x86_64")}
            for action, before, after in (("add", {}, new), ("remove", old, {}), ("upgrade", old, new)):
                with self.subTest(package=package, action=action):
                    with self.assertRaisesRegex(ValueError, "foundation"):
                        generation_delta(before, after)

    def test_house_loader_swap_is_the_only_foundation_change(self):
        stock, house, newer = ("12.11.3-1", "x86_64"), ("12.11.1-2", "x86_64"), ("12.11.1-3", "x86_64")
        hook = {"limine-snapper-sync": ("1.32.1-1", "x86_64")}
        self.assertEqual(generation_delta({"limine": stock} | hook, {"bros-limine": house} | hook),
                         ({"bros-limine": house}, ["limine"]))
        self.assertEqual(generation_delta({"bros-limine": house}, {"bros-limine": newer}),
                         ({"bros-limine": newer}, []))
        for before, after in (({"bros-limine": newer}, {"bros-limine": house}), ({}, {"bros-limine": house}),
                              ({"bros-limine": house}, {}),
                              ({"limine": stock}, {"limine": stock, "bros-limine": house}),
                              ({"bros-limine": house}, {"limine": stock}),
                              ({"limine": stock, "linux-cachyos": stock}, {"bros-limine": house}),
                              ({"limine": stock} | hook, {"bros-limine": house, "limine-snapper-sync": newer})):
            with self.subTest(before=sorted(before), after=sorted(after)):
                with self.assertRaisesRegex(ValueError, "foundation|downgrade"):
                    generation_delta(before, after)

    def test_house_compositor_requires_signed_swap(self):
        stock, house = ("0.57.2-2", "x86_64"), ("0.57.2-2.1", "x86_64")
        current, target = {"hyprland": stock}, {"bros-halfpipe": house}
        self.assertEqual(generation_delta(current, target, halfpipe=True), (target, ["hyprland"]))
        for old, new in ((current, current | target), ({}, target), (current | target, target), (target, current)):
            with self.assertRaisesRegex(ValueError, "exactly one"):
                generation_delta(old, new, halfpipe=True)
        with self.assertRaisesRegex(ValueError, "foundation"):
            generation_delta(current, target, repairs=current.keys() | target.keys())
        for before, after in (({"hyprland": stock}, {"bros-halfpipe": house}),
                              ({}, {"bros-halfpipe": house}), ({"bros-halfpipe": house}, {})):
            with self.subTest(before=sorted(before), after=sorted(after)):
                with self.assertRaisesRegex(ValueError, "foundation"):
                    generation_delta(before, after)
        with self.assertRaisesRegex(ValueError, "foundation"):
            generation_delta({"hyprland": stock}, {"hyprland": house})
        self.assertEqual(generation_delta({"hyprland": stock}, {"hyprland": house}, repairs={"hyprland"}),
                         ({"hyprland": house}, []))


if __name__ == "__main__":
    unittest.main()

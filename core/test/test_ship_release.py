"""Focused tests for the publisher, with no network or production signing."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import ship_release as ship
import ship as release_driver


PARENT = "a" * 40
HEAD = "b" * 40
OLD_TAG = "c" * 40
TAG = "d" * 40
NAME = "v2026.12.2"
SOURCE = "https://github.com/test/bros-updates.git"
NOTES = "BrOS 2026.12.2\n\nExample notes.\n"
ASSET = b"verified attachment\n"


class ReleaseGuardTest(unittest.TestCase):
    def test_publisher_isolation_and_nested_rehearsal(self):
        source = Path(__file__).resolve().parents[2]
        probe = ["bash", "-ec", """
            . tools/testguard.sh
            test "$HYPRBRO_NO_LIVE" = 1
            test "$LIBGL_ALWAYS_SOFTWARE" = 1
            test -z "${GH_TOKEN+x}${SSH_AUTH_SOCK+x}${HYPRBRO_TEST_ALLOW+x}"
            test -z "${GIT_DIR+x}${GIT_INDEX_FILE+x}"
            test -f /run/.hyprbro-test-jail
            "$PWD/tools/testguard" check
        """]
        for nested in (True, False):
            with self.subTest(nested=nested), tempfile.TemporaryDirectory() as home:
                parent = {"GH_TOKEN": "fixture", "SSH_AUTH_SOCK": "fixture",
                          "GIT_DIR": "fixture", "HYPRBRO_TEST_ALLOW": "net"}
                if nested:
                    for key in ("HYPRBRO_TEST_SANDBOX", "HYPRBRO_TEST_RUNTIME"):
                        parent[key] = os.environ[key]
                else:
                    parent["HYPRBRO_TEST_SCRATCH"] = home
                with patch.dict(os.environ, parent, clear=True):
                    env = release_driver.check_environment(home)
                self.assertFalse({"GH_TOKEN", "SSH_AUTH_SOCK", "GIT_DIR", "HYPRBRO_TEST_ALLOW"} & env.keys())
                command = release_driver.guarded_command(source, probe)
                result = subprocess.run(command, cwd=source, env=env, capture_output=True, text=True, timeout=45)
                self.assertEqual(0, result.returncode, result.stderr)


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.directory)
        self.plan = {"head": HEAD, "parent": PARENT, "tag": NAME, "previous_tag": "v2026.12.1",
                     "previous_oid": OLD_TAG, "signer": "SHA256:fixture", "title": f"BrOS {NAME}",
                     "slug": "test/bros-updates", "source": SOURCE, "push": SOURCE, "remote": "origin",
                     "assets": [ship.artifact("source.tar", sha256(ASSET).hexdigest(), SOURCE, NAME,
                                              len(ASSET), upload=True)]}
        (self.root / "assets").mkdir()
        (self.root / "assets/source.tar").write_bytes(ASSET)
        self.args = SimpleNamespace(remote=None, resume=True, secret_file=None)
        self.state = {}
        self.remote = {ship.BRANCH: PARENT, "refs/tags/v2026.12.1": OLD_TAG,
                       "refs/tags/v2026.12.1^{}": PARENT}
        self.release = None
        self.tag = ""
        self.preflights = 0
        self.signs = 0
        self.pushes = 0
        self.uploads = 0
        self.verifications = 0
        self.fail_push = False
        self.fail_verification = False
        for name, implementation in {
            "read_refs": lambda plan, sandbox: self.remote,
            "object_id": lambda ref: self.tag,
            "api": self.api,
            "github": self.github,
            "lookup_release": lambda plan: self.release,
            "verify_tag": lambda *args: None,
            "preflight_key": lambda plan: "checked",
            "secure_secret_path": lambda *args: None,
            "sign": self.sign,
            "run": self.push,
            "publisher_urls": lambda remote: (SOURCE, "test/bros-updates", SOURCE),
            "verify_anonymous": self.verify,
        }.items():
            self.enterContext(patch.object(ship, name, side_effect=implementation))

    def api(self, slug, suffix, *args):
        if "POST" in args:
            self.release = {"id": 1, "tag_name": NAME, "name": f"BrOS {NAME}", "body": NOTES,
                            "draft": True, "prerelease": False, "assets": []}
        if "PATCH" in args:
            self.release["draft"] = False
        return self.release

    def github(self, slug, *args):
        if args[:2] == ("release", "upload"):
            self.uploads += 1
            asset = self.plan["assets"][0]
            self.release["assets"].append({"id": 2, "name": asset["name"], "size": asset["size"],
                                          "state": "uploaded", "browser_download_url": asset["url"],
                                          "digest": f"sha256:{asset['sha256']}"})

    def sign(self, plan, notes_file, secret_file, key, spent, home):
        self.signs += 1
        spent.touch()
        self.tag = TAG

    def push(self, *args, **kwargs):
        self.pushes += 1
        self.assertIn("--atomic", args)
        self.assertIn(f"--force-with-lease={ship.BRANCH}:{PARENT}", args)
        self.assertIn(f"--force-with-lease=refs/tags/{NAME}:", args)
        self.assertEqual(args[args.index("--") + 1], self.plan["remote"])
        self.remote |= {ship.BRANCH: HEAD, f"refs/tags/{NAME}": TAG, f"refs/tags/{NAME}^{{}}": HEAD}
        if self.fail_push:
            raise subprocess.CalledProcessError(1, args, stderr="connection lost")
        return SimpleNamespace(stdout="")

    def verify(self, plan, oid, notes, sandbox):
        self.verifications += 1
        self.assertEqual(oid, TAG)
        self.assertFalse(self.release["draft"])
        if self.fail_verification:
            raise ship.UpdateError("hash mismatch")

    def preflight(self):
        self.preflights += 1

    def cut(self):
        ship.Publisher(self.plan, NOTES, self.root, self.state, self.root).cut(
            self.args, self.root / "key", self.preflight, lambda: HEAD, self.root,
        )

    def test_lost_push_reply_resumes_without_resigning_retesting_or_reuploading(self):
        self.fail_push = True
        with self.assertRaisesRegex(ship.UpdateError, "Stopped at atomically pushing"):
            self.cut()
        self.assertTrue(self.release["draft"])
        self.assertEqual(self.verifications, 0)
        self.state = ship.read(self.root / "state.json", None)
        self.cut()
        self.assertEqual((self.preflights, self.signs, self.uploads, self.pushes, self.verifications), (1, 1, 1, 1, 1))
        self.assertTrue(self.state["verified"])

    def test_unverified_anonymous_release_stops_and_retries_verification_only(self):
        self.fail_verification = True
        with self.assertRaisesRegex(ship.UpdateError, "hash mismatch"):
            self.cut()
        self.assertTrue(self.state["published"])
        self.assertNotIn("verified", self.state)
        self.fail_verification = False
        self.state = ship.read(self.root / "state.json", None)
        self.cut()
        self.assertEqual((self.preflights, self.signs, self.uploads, self.pushes, self.verifications), (1, 1, 1, 1, 2))
        self.assertTrue(self.state["verified"])

    def test_github_untagged_draft_resumes_and_requires_final_tag_url(self):
        original = self.github
        asset = self.plan["assets"][0]
        temporary = asset["url"].replace(NAME, "untagged-b7cabd6a0826880b6c9e")

        def upload(*args):
            original(*args)
            if self.uploads and self.release["draft"]:
                self.release["assets"][0]["browser_download_url"] = temporary

        with patch.object(ship, "github", side_effect=upload):
            with self.assertRaisesRegex(ship.UpdateError, "differs from the publisher plan"):
                self.cut()
        self.assertFalse(self.release["draft"])
        self.assertNotIn("verified", self.state)
        self.release["assets"][0]["browser_download_url"] = asset["url"]
        self.cut()
        self.assertEqual((self.signs, self.uploads, self.pushes, self.verifications), (1, 1, 1, 1))
        self.assertTrue(self.state["verified"])
        self.release["assets"][0]["browser_download_url"] = temporary
        with self.assertRaisesRegex(ship.UpdateError, "differs from the publisher plan"):
            self.cut()

    def test_draft_placeholder_checks_repo_name_and_digest(self):
        asset = self.plan["assets"][0]
        temporary = asset["url"].replace(NAME, "untagged-b7cabd6a0826880b6c9e")
        data = {"id": 2, "state": "uploaded", "size": asset["size"],
                "digest": "sha256:" + asset["sha256"], "browser_download_url": temporary}

        def check(**changes):
            ship.verify_draft_asset(self.plan, asset["name"], data | changes, asset, is_draft=True)

        check()
        for url in (temporary.replace("github.com", "example.org"), temporary.replace("test/", "other/"),
                    temporary.replace("source.tar", "other.tar"), temporary.replace("untagged-", "v"),
                    temporary + "?x", temporary + "/..", None):
            with self.subTest(url=url), self.assertRaises(ship.UpdateError):
                check(browser_download_url=url)
        for change in (dict(size=1), dict(digest="sha256:" + "0" * 64), dict(state="new"), dict(id=None)):
            with self.subTest(change=change), self.assertRaises(ship.UpdateError):
                check(**change)

    def test_draft_with_wrong_hash_cannot_push(self):
        original = self.github

        def upload_wrong(*args):
            original(*args)
            if self.release:
                self.release["assets"][0]["digest"] = "sha256:" + "0" * 64

        with patch.object(ship, "github", side_effect=upload_wrong):
            with self.assertRaisesRegex(ship.UpdateError, "wrong hash"):
                self.cut()
        self.assertEqual(self.pushes, 0)


class CredentialTest(unittest.TestCase):
    def test_real_signer_reads_a_fixture_file_once_and_unlinks_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, keys, state = (root / directory for directory in ("pub", "keys", "state"))
            for directory in (repo, keys, state):
                directory.mkdir()
            env = os.environ | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                                "GIT_AUTHOR_NAME": "BrOS Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                                "GIT_COMMITTER_NAME": "BrOS Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
            key = keys / "fixture"
            secret = state / "one-use"
            trust = keys / "allowed_signers"
            notes = state / "notes"
            spent = state / "used"

            def command(*args):
                return subprocess.run(args, env=env, cwd=repo, check=True, text=True, capture_output=True)

            command("git", "init", "--bare", "--quiet", "--template=")
            tree = command("git", "write-tree").stdout.strip()
            commit = command("git", "commit-tree", tree, "-m", "Fixture").stdout.strip()
            command("ssh-keygen", "-t", "ed25519", "-q", "-N", "fixture passphrase", "-f", key)
            trust.write_text("fixture " + key.with_suffix(".pub").read_text())
            secret.write_text("fixture passphrase\n")
            secret.chmod(0o600)
            notes.write_text(NOTES)
            fingerprint = command("ssh-keygen", "-lf", key.with_suffix(".pub"), "-E", "sha256").stdout.split()[1]
            with patch.dict(os.environ, env, clear=True), patch.object(ship, "REPO", repo), patch.object(ship, "TRUST", trust):
                ship.sign({"tag": NAME, "head": commit}, notes, secret, key, spent, state)
                oid = command("git", "rev-parse", NAME).stdout.strip()
                ship.verify_tag(lambda *args: command("git", *args), NAME, oid, commit, fingerprint, NOTES)
            self.assertTrue(spent.is_file())
            self.assertFalse(secret.exists())
            self.assertFalse((state / "askpass").exists())


class QualificationTest(unittest.TestCase):
    def test_hook_layout_must_ship_as_a_generation_on_both_cut_paths(self):
        import ship as legacy
        import update

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        previous, current = root / "previous", root / "current"
        hook = current / "topshelf/hooks/install-root"
        hook.parent.mkdir(parents=True)
        hook.write_text("#!/bin/sh\n")
        hook.chmod(0o755)
        with self.assertRaisesRegex(update.UpdateError, "full system update"):
            update.check_desktop_hooks(previous, current, ["topshelf"])
        update.check_desktop_hooks(previous, current, ["core"])

        old = "100755 blob " + PARENT + "\tcore/hooks/install-root\0"
        old += "100644 blob " + PARENT + "\tcore/lib/roles.py\0"
        for name in ("boot-commit", "refresh"):
            old += f"100755 blob {PARENT}\tinstaller/secureboot/target/{name}\0"
        new = "100755 blob " + HEAD + "\ttopshelf/hooks/install-root\0"
        trees = {PARENT: old, HEAD: old + new}

        def git(*args, **kwargs):
            calls = {("ls-tree", "-rz", revision): entries for revision, entries in trees.items()}
            calls.update({("tag", "--list", "v*"): "v2026.12.1\nv2026.11.9\n",
                          ("rev-parse", "--verify", "refs/tags/v2026.12.1^{commit}"): PARENT,
                          ("rev-list", "--parents", "-n", "1", HEAD): f"{HEAD} {PARENT}",
                          ("rev-parse", "--verify", f"{HEAD}^{{tree}}"): HEAD,
                          ("rev-parse", "--verify", "refs/tags/v2026.12.1"): OLD_TAG})
            return SimpleNamespace(stdout=calls[args], returncode=0)

        generation = {"root_hooks": True, "minimum_base": 1, "sequence": 3}
        manifest = {}

        def blob(commit, path, **kwargs):
            if path == "VERSION":
                return "2026.12.1"
            if path.endswith(".txt"):
                return NOTES
            self.assertEqual(path, "core/update/fixed-release.json")
            return json.dumps(manifest if commit == HEAD else {"sequence": 2})

        with (patch.object(ship, "git", side_effect=git), patch.object(legacy, "git", side_effect=git),
              patch.object(ship, "blob", side_effect=blob)):
            with self.assertRaisesRegex(ship.UpdateError, "topshelf/hooks/install-root"):
                ship.candidate_plan(None, HEAD, NAME, root)
            with self.assertRaisesRegex(ship.UpdateError, "topshelf/hooks/install-root"):
                legacy.cut(NAME, HEAD, None)
            for invalid in ({"minimum_base": True}, {"minimum_base": 3}, {"sequence": 2}, {"root_hooks": False}):
                manifest = generation | invalid
                with self.assertRaisesRegex(ship.UpdateError, "full BrOS generation"):
                    ship.check_root_hook_generation(PARENT, HEAD)
            manifest = generation
            ship.check_root_hook_generation(PARENT, HEAD)
            for name in ("boot-commit", "refresh", "roles.py"):
                # Even with unchanged component layout, a bad export must
                # fail here, before an installed PC ever sees the update.
                trees[HEAD] = old.replace(name, "omitted")
                with self.assertRaisesRegex(ship.UpdateError, name):
                    ship.check_root_hook_generation(PARENT, HEAD)
            manifest = {}
            trees[PARENT], trees[HEAD] = old + new, old
            with self.assertRaisesRegex(ship.UpdateError, "full BrOS generation"):
                ship.check_root_hook_generation(PARENT, HEAD)
            trees[HEAD] = old + new.replace("100755", "100644")
            with self.assertRaisesRegex(ship.UpdateError, "regular executable"):
                ship.check_root_hook_generation(PARENT, HEAD)
            trees[HEAD] = old + new.replace(HEAD, PARENT)
            ship.check_root_hook_generation(PARENT, HEAD)  # Body-only change, same executable layout.

    def test_desktop_and_root_must_name_the_same_oldest_release(self):
        oldest = ship.OLDEST_BASE
        for route, minimum, stop in ((oldest, 5, None), (oldest, 1, "Set minimum_base"), ("v2026.12.0", 5, "route.json")):
            def blob(commit, path, **kwargs):
                if path.endswith("route.json"):
                    return json.dumps({"minimum": route})
                return json.dumps({"sequence": 7, "minimum_base": minimum} if commit == HEAD else {"sequence": 5})

            with self.subTest(route=route, minimum=minimum), patch.object(ship, "blob", side_effect=blob):
                if stop:
                    with self.assertRaisesRegex(ship.UpdateError, stop):
                        ship.check_oldest_base(HEAD, PARENT, oldest)
                else:
                    ship.check_oldest_base(HEAD, PARENT, oldest)

    def test_house_source_requires_a_matching_attachment(self):
        package = {"name": "bros-demo", "version": "1-1", "arch": "x86_64", "origin": "bros",
                   "filename": "bros-demo-1-1-x86_64.pkg.tar.zst", "sha256": "1" * 64, "size": 10}
        source = {"name": "bros-demo-1-1-source.tar.gz", "sha256": "2" * 64, "size": 20}
        manifest = {"root_hooks": True, "house_packages": {"demo": {
            "package": package, "source": source, "fork_commit": "3" * 40,
            "builder_sha256": "4" * 64, "source_date_epoch": 1}}}
        files = {"core/update/fixed-release.json": json.dumps(manifest)}

        def blob(commit, path, **kwargs):
            return files.get(path)

        data = "core/update/fixed-release-data"
        with patch.object(ship, "blob", side_effect=blob):
            with self.assertRaisesRegex(ship.UpdateError, "matching source"):
                ship.house_artifacts(HEAD)
            files[ship.PUBLISH_PINS] = json.dumps([source | {"size": 21}])
            with self.assertRaisesRegex(ship.UpdateError, "matching source"):
                ship.house_artifacts(HEAD)
            files[ship.PUBLISH_PINS] = json.dumps([source])
            self.assertEqual(set(ship.house_artifacts(HEAD)), {f"{data}/packages/bros-demo.pkg.tar.zst"})
            pins = ship.assets_from_tree(HEAD, NAME, SOURCE, None, Path("/nonexistent"))
            self.assertEqual([(pin["name"], pin["upload"]) for pin in pins], [(source["name"], True)])

    def test_the_compositor_package_was_built_from_this_release_s_module_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, packaging, assets = root / "publisher", root / "fork/packaging", root / "assets"
            for folder in (repo / "drip/effect", packaging, assets):
                folder.mkdir(parents=True)
            env = os.environ | {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                                "GIT_AUTHOR_NAME": "BrOS Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                                "GIT_COMMITTER_NAME": "BrOS Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}

            def git(*args, check=True):
                return subprocess.run(["git", *args], cwd=repo, env=env, check=check, text=True, capture_output=True)

            def commit(**files):
                for name, text in files.items():
                    (repo / "drip/effect" / f"{name}.hpp").write_text(text)
                (repo / "README").write_text(str(files))  # not one of the package's files
                git("add", "-A")
                git("commit", "--quiet", "-m", "Fixture")
                return git("rev-parse", "HEAD").stdout.strip()

            git("init", "--quiet", "--template=")
            (packaging / "pin-modules").write_text('git -C "$1" archive --prefix=modules/ "$2" -- drip/effect'
                                                   ' | gzip -n >"$(dirname "$0")/modules.tar.gz"\n')
            first = commit(silk="one")
            subprocess.run(["bash", packaging / "pin-modules", repo, first], check=True)
            archive = assets / "halfpipe-source.tar.gz"
            subprocess.run(["tar", "-czf", archive, "-C", root, "fork"], check=True)
            pin = {"name": archive.name, "sha256": sha256(archive.read_bytes()).hexdigest(), "size": archive.stat().st_size}
            rows = {"hyprland": {"source": pin, "package": {"filename": "bros-halfpipe-1-6.pkg.tar.zst"}}}
            with (patch.object(ship, "REPO", repo), patch.object(ship, "blob", return_value="{}"),
                  patch.object(ship, "house_rows", return_value=rows)):
                ship.check_module_sources(first, (None, assets))
                for files, named in (({"silk": "two"}, "1 files differ: drip/effect/silk.hpp"),
                                     ({"silk": "one", "pour": "new"}, "1 files differ: drip/effect/pour.hpp")):
                    with self.assertRaisesRegex(ship.UpdateError, f"bros-halfpipe-1-6.*{named}"):
                        ship.check_module_sources(commit(**files), (None, assets))
                with self.assertRaisesRegex(ship.UpdateError, "Supply the pinned attachment"):
                    ship.check_module_sources(first, (None, root))
                rows.clear()
                ship.check_module_sources(first, ())

    def test_the_plan_comes_from_the_exact_tree_and_approved_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "publisher"
            repo.mkdir()
            env = os.environ | {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                                "GIT_AUTHOR_NAME": "BrOS Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                                "GIT_COMMITTER_NAME": "BrOS Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}

            def git(*args, check=True):
                return subprocess.run(["git", *args], cwd=repo, env=env, check=check, text=True,
                                      capture_output=True)

            git("init", "--quiet", "--initial-branch=main", "--template=")
            version = repo / "VERSION"
            version.write_text("2026.12.1\n")
            git("add", "VERSION")
            git("commit", "--quiet", "-m", "Before")
            parent = git("rev-parse", "HEAD").stdout.strip()
            git("tag", "-a", "-m", "Previous", "v2026.12.1")
            version.write_text("2026.12.2\n")
            release_notes = repo / "core/whats-new/releases/2026.12.2.txt"
            release_notes.parent.mkdir(parents=True)
            release_notes.write_text(NOTES)
            git("add", "VERSION", "core/whats-new/releases/2026.12.2.txt")
            git("commit", "--quiet", "-m", "Qualified")
            commit, tree = git("rev-parse", "HEAD", "HEAD^{tree}").stdout.splitlines()
            git("remote", "add", "origin", SOURCE)  # as release-compose.py names it
            receipt = root / "qualification.json"
            inputs = {"commit": commit, "tree": tree, "parent": parent, "notes_sha256": sha256(NOTES.encode()).hexdigest()}
            checks = {"commit": commit, "tree": tree, "checks": ["pinbuilds", "kickflip", "fluid"]}
            inputs["release_checks"] = checks
            receipt.write_text(json.dumps(inputs))
            args = SimpleNamespace(remote=None, assets=None, qualification=receipt)
            with (patch.object(ship, "git", side_effect=git),
                  patch.object(ship, "verify_tag"),
                  patch.object(ship, "signing_fingerprint", return_value="SHA256:fixture")):
                plan, notes = ship.derive_plan(args, commit, NAME, root, root / "fixture.pub")
                self.assertEqual(plan["head"], commit)
                self.assertEqual(plan["tree"], tree)
                self.assertEqual(plan["parent"], parent)
                self.assertEqual(plan["assets"], [])
                self.assertEqual(plan["remote"], "origin")
                self.assertEqual(notes, NOTES)
                receipt.write_text(json.dumps(inputs | {"notes_sha256": "0" * 64}))
                with self.assertRaisesRegex(ship.UpdateError, "accepted receipt must match the exact candidate"):
                    ship.derive_plan(args, commit, NAME, root, root / "fixture.pub")
                receipt.write_text(json.dumps(inputs | {"release_checks": checks | {"checks": ["pinbuilds"]}}))
                with self.assertRaisesRegex(ship.UpdateError, "approve its pinbuilds, Kickflip and Fluid checks"):
                    ship.derive_plan(args, commit, NAME, root, root / "fixture.pub")

    def test_the_remote_is_the_only_one_or_public_or_the_chosen_one(self):
        for remotes, chosen, expected in (("origin", None, "origin"), ("public", None, "public"),
                                          ("origin\npublic", None, "public"), ("origin\npublic", "origin", "origin"),
                                          ("origin\nbackup", None, None), ("origin", "public", None), ("", None, None)):
            with (self.subTest(remotes=remotes, chosen=chosen),
                  patch.object(ship, "git", return_value=SimpleNamespace(stdout=remotes))):
                if expected:
                    self.assertEqual(ship.publishing_remote(chosen), expected)
                else:
                    with self.assertRaisesRegex(ship.UpdateError, "Name the publishing one with --remote"):
                        ship.publishing_remote(chosen)

    def test_a_resumed_cut_keeps_the_remote_its_plan_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ship-releases" / NAME
            root.mkdir(parents=True)
            (root / "state.json").write_text(json.dumps({"plan": {"remote": "mirror"}}))
            args = SimpleNamespace(remote=None, resume=True, qualification=root / "receipt.json")
            with (patch.object(ship, "STATE", Path(tmp)),
                  patch.object(ship, "derive_plan", side_effect=ship.UpdateError("stop here"))):
                with self.assertRaisesRegex(ship.UpdateError, "stop here"):
                    ship.release(args, HEAD, NAME, key=None, pub=None, test_release=None, clean_head=None)
            self.assertEqual(args.remote, "mirror")


if __name__ == "__main__":
    unittest.main()

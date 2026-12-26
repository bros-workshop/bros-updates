"""Publisher-only helpers for cutting BrOS releases."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from update import (OID, REPO, STATE, TRUST, UpdateError, defaults, git, package_manifest, release_version,
                    run, trust, validate_source, write)


KEY = STATE / "signing" / "release_ed25519"
PUB = KEY.with_suffix(".pub")
SIGNERS = REPO / "core/update/allowed_signers"
RELEASE_ONLY_CHECKS = ("pinbuilds", "kickflip", "fluid")


def keygen():
    if KEY.resolve().is_relative_to(REPO.resolve()):
        raise UpdateError("Keep the private key outside the repository.")
    if not KEY.exists() and not PUB.exists():
        KEY.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        run("ssh-keygen", "-t", "ed25519", "-C", "BrOS release signing", "-f", KEY, capture=False)
    if not KEY.is_file() or not PUB.is_file():
        raise UpdateError("Signing keypair is incomplete. Restore it from your backup or rotate the key.")
    trust(PUB)
    if SIGNERS.exists() and SIGNERS.read_text() != TRUST.read_text():
        raise UpdateError("The repository ships a different public key. Review the key-rotation procedure.")
    write(SIGNERS, TRUST.read_text())
    print("Review and commit core/update/allowed_signers. Back up the private key offline, outside the repo and USB stick.")


def check_directory():
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    if not cache.is_absolute() or cache.resolve().is_relative_to("/tmp"):
        cache = Path.home() / ".cache"
    directory = (cache / "hyprbro/ship").resolve()
    if directory.is_relative_to("/tmp"):
        raise UpdateError("BrOS release checks need a cache directory outside /tmp. Set XDG_CACHE_HOME.")
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if shutil.disk_usage(directory).free < 3 * 1024**3:
        raise UpdateError(f"BrOS release checks need at least 3 GiB free on the filesystem for {directory}.")
    return directory


def check_environment(home):
    env = {key: str(Path(home) / name) for key, name in
           (("XDG_CONFIG_HOME", "config"), ("XDG_STATE_HOME", "state"),
            ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data"), ("XDG_RUNTIME_DIR", "run"))}
    env |= {"HOME": str(home), "PATH": "/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1", "LC_ALL": "C.UTF-8"}
    Path(env["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
    # A release cut runs on the publisher, while a rehearsal can already be in
    # a jail. Always have testguard validate the context before running code.
    # In particular, keep signing, Git overrides and grant switches out.
    if "HYPRBRO_TEST_SANDBOX" in os.environ:
        for key in ("HYPRBRO_TEST_SANDBOX", "HYPRBRO_TEST_RUNTIME"):
            if key in os.environ:
                env[key] = os.environ[key]
        env["TMPDIR"] = str(Path(home) / "tmp")
        Path(env["TMPDIR"]).mkdir(mode=0o700)
    elif "HYPRBRO_TEST_SCRATCH" in os.environ:
        env["HYPRBRO_TEST_SCRATCH"] = os.environ["HYPRBRO_TEST_SCRATCH"]
    return env


def guarded_command(source, command):
    # Run the archived guard for the exact release being checked. A separate
    # bubblewrap wrapper used to hide the guard's mount marker under /run.
    return ("nice", "-n", "10", source / "tools/testguard", "run", "env",
            "LIBGL_ALWAYS_SOFTWARE=1", "GIT_CONFIG_NOSYSTEM=1", "GIT_CONFIG_GLOBAL=/dev/null", *command)


def test_release(*, stop_first=False):
    directory = check_directory()
    with tempfile.TemporaryDirectory(prefix="bros-ship-", dir=directory) as home:
        env = check_environment(home)
        failures = []
        with tempfile.NamedTemporaryFile(prefix="release-", suffix=".log", dir=directory, delete=False) as log:
            core = subprocess.run(guarded_command(REPO, ["bash", REPO / "core/test/run.sh"]),
                                  cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
            if core.returncode:
                prefix = "core tests: failed suites: "
                with open(log.name, encoding="utf-8", errors="replace") as output:
                    suites = next((line.removeprefix(prefix).strip() for line in output
                                   if line.startswith(prefix)), "")
                failures.append(f"core ({suites})" if suites else "core")
            if (not stop_first or not failures) and (REPO / "lingo/bin/bro-lingo").is_file():
                lingo = subprocess.run(guarded_command(REPO, [REPO / "bin/bro", "lingo", "check"]),
                                       cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
                if lingo.returncode:
                    failures.append("lingo")
        if failures:
            raise UpdateError(f"Release checks failed in {', '.join(failures)}. See {log.name}")
        Path(log.name).unlink()


def release_check_commands(source):
    return dict(zip(RELEASE_ONLY_CHECKS, (
        ("bash", source / "core/test/run.sh", "pinbuilds"),
        ("make", "-C", source / "kickflip", "test"),
        ("make", "-C", source / "fluid", "test"),
    ), strict=True))


def qualify_release_checks(head, receipt):
    receipt = receipt.resolve()
    if receipt.is_relative_to(REPO.resolve()) or receipt.exists():
        raise UpdateError("Choose a new release-check receipt outside the publisher checkout.")
    directory = check_directory()
    tree = git("rev-parse", f"{head}^{{tree}}").stdout.strip()
    with tempfile.TemporaryDirectory(prefix="bros-qualify-", dir=directory) as scratch:
        world = Path(scratch)
        home, source = world / "home", world / "source"
        home.mkdir(mode=0o700)
        source.mkdir(mode=0o700)
        env = check_environment(home) | {"TMPDIR": scratch, "LIBGL_ALWAYS_SOFTWARE": "1",
                                       "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        with tempfile.NamedTemporaryFile(prefix="qualification-", suffix=".log", dir=directory, delete=False) as log:
            def check(label, command, *, cwd=world):
                print(f"BrOS release qualification: {label}…", flush=True)
                result = subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
                if result.returncode:
                    raise UpdateError(f"Release qualification failed in {label}. See {log.name}")

            archive = world / "source.tar"
            check("qualified commit", ("git", "--no-replace-objects", "-C", REPO, "archive", "--output", archive, head))
            check("isolated source", ("tar", "-xf", archive, "-C", source))
            archive.unlink()
            if not shutil.which("Hyprland", path=env["PATH"]) or not (source / "pacer/src").is_dir():
                raise UpdateError("Release qualification needs the pinned Hyprland installation and the Pacer source.")
            for label, command in release_check_commands(source).items():
                check(label, guarded_command(source, command), cwd=source)
    if clean_head() != head:
        raise UpdateError("The publisher changed during release qualification. Start again with the intended commit.")
    with receipt.open("x", encoding="utf-8") as output:
        json.dump({"commit": head, "tree": tree, "checks": list(RELEASE_ONLY_CHECKS)}, output, indent=2)
        output.write("\n")
    print(f"Release qualification passed. Receipt: {receipt}. Log: {log.name}")


def clean_head():
    if git("status", "--porcelain", "--untracked-files=all").stdout:
        raise UpdateError("Commit the changes and clean the checkout before shipping.")
    return git("rev-parse", "HEAD").stdout.strip()


def publish(remote, tag, head):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", remote):
        raise UpdateError("Supply a configured Git remote name, such as public.")
    source = defaults()["source"]
    validate_source(source)
    if git("remote", "get-url", remote).stdout.strip() != source:
        raise UpdateError("Set the remote's fetch URL to the configured BrOS update source.")
    branch = git("symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
    if not branch.startswith("refs/heads/"):
        raise UpdateError("Switch to your publishing branch before pushing.")
    tag_object = git("rev-parse", "--verify", f"refs/tags/{tag}").stdout.strip()
    if not OID.fullmatch(tag_object):
        raise UpdateError("Could not pin the tag object for the push.")
    if git("rev-parse", "--verify", f"{tag_object}^{{commit}}").stdout.strip() != head:
        raise UpdateError("The signed release tag must point to the current commit.")
    git("-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={SIGNERS}", "verify-tag", tag_object)
    # Push immutable object IDs so a concurrent local move cannot change what the host receives.
    # Publishing uses the configured push URL (SSH or authenticated HTTPS); fetching is anonymous HTTPS.
    run("git", "-C", REPO, "-c", "core.hooksPath=/dev/null", "push", "--atomic", "--", remote,
        f"{head}:{branch}", f"{tag_object}:refs/tags/{tag}", capture=False)


def cut(tag, head, notes_file):
    refs = git("tag", "--list", "v*").stdout.splitlines()
    earlier = [ref for ref in refs if release_version(ref)]
    if earlier and release_version(tag) <= max(map(release_version, earlier)):
        raise UpdateError("Bump VERSION above the latest local release tag and commit it first.")
    if earlier:
        from ship_release import check_delivery, check_root_hook_generation
        prior = max(earlier, key=release_version)
        parent = git("rev-parse", "--verify", f"refs/tags/{prior}^{{commit}}").stdout.strip()
        check_root_hook_generation(parent, head)
        check_delivery(head, tag, parent, prior)
    base = git("describe", "--first-parent", "--abbrev=0", "--match", "v[0-9]*", head, check=False).stdout.strip()
    log_range = f"{base}..{head}" if base else head
    entries = git("log", "--format=- %s", "--no-merges", log_range).stdout
    notes = Path(notes_file).read_text().strip() if notes_file else entries.strip()
    if not notes:
        raise UpdateError("No release notes. Pass --notes FILE with a summary and changes.")
    package_manifest(git, head)
    print("Running BrOS release checks in isolated homes…", flush=True)
    test_release()
    if clean_head() != head:
        raise UpdateError("HEAD changed during testing. Start the release again.")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as message:
        print(notes, file=message)
        message.seek(0)
        subprocess.run(["git", "-C", REPO, "-c", "gpg.format=ssh", "-c", f"user.signingkey={KEY}",
                        "tag", "-s", "-F", "-", tag, head], stdin=message, check=True)
    print(f"Signed {tag}. Review with git show {tag}.")


def build_parser():
    parser = argparse.ArgumentParser(prog="bro ship", description="Cut a signed release from a clean checkout.")
    parser.add_argument("destination", nargs="?", help="test, release, keygen, or the publishing remote name")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--local", action="store_true", help="run checks and sign without pushing")
    group.add_argument("--push", action="store_true", help="publish the existing signed tag at HEAD")
    parser.add_argument("--notes", metavar="FILE", help="plain-language release notes")
    parser.add_argument("--qualification", metavar="FILE", type=Path,
                        help="accepted publisher commit, tree, parent and approved notes receipt")
    parser.add_argument("--remote", metavar="REMOTE", help="publishing remote for release, when the checkout has several")
    parser.add_argument("--assets", metavar="DIRECTORY", type=Path, help="pinned attachment files for release")
    parser.add_argument("--secret-file", metavar="FILE", type=Path, help="one-use signing prompt file")
    parser.add_argument("--resume", action="store_true", help="resume a retained release cut")
    parser.add_argument("--plan", metavar="FILE", type=Path, help="write an unsigned release plan")
    parser.add_argument("--release-checks", metavar="FILE", type=Path, help="write a receipt for the release-only checks")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    release_options = args.qualification or args.assets or args.secret_file or args.resume or args.plan or args.remote
    if args.destination == "test":
        if args.local or args.push or args.notes or release_options:
            parser.error("use bro ship test [--release-checks FILE]")
        head = clean_head()
        if args.release_checks:
            qualify_release_checks(head, args.release_checks)
        else:
            test_release(stop_first=True)
            if clean_head() != head:
                raise UpdateError("The publisher changed during testing. Start again with the intended commit.")
            print("BrOS preflight passed.")
        return
    if args.release_checks:
        parser.error("--release-checks requires bro ship test")
    if args.destination == "release":
        if args.local or args.push or args.notes:
            parser.error("use bro ship release --qualification FILE [--assets DIRECTORY] [--secret-file FILE]")
        if args.plan and (args.qualification or args.secret_file or args.resume):
            parser.error("use bro ship release --plan FILE [--assets DIRECTORY] [--remote REMOTE]")
    elif release_options:
        parser.error("publisher plan options require bro ship release")
    if args.destination == "keygen" and not (args.local or args.push or args.notes):
        keygen()
        return
    if args.local == bool(args.destination) or args.push and args.notes:
        parser.error("use bro ship --local [--notes FILE], bro ship REMOTE, or bro ship --push REMOTE")
    head = clean_head()
    tag = "v" + (REPO / "VERSION").read_text().split()[0]
    if not release_version(tag):
        raise UpdateError("VERSION must start with a version such as 2026.11.1.")
    if args.plan:
        from ship_release import plan_release
        plan_release(args, head, tag)
        return
    if not SIGNERS.is_file() or not PUB.is_file() or SIGNERS.read_text() != TRUST.read_text():
        raise UpdateError("Run bro ship keygen and commit the public signers file first.")
    if args.destination == "release":
        from ship_release import release
        release(args, head, tag, key=KEY, pub=PUB, test_release=lambda: test_release(stop_first=True),
                clean_head=clean_head)
        return
    if not args.push:
        cut(tag, head, args.notes)
    if args.destination:
        publish(args.destination, tag, head)


if __name__ == "__main__":
    try:
        main()
    except (UpdateError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"bro ship: {error}", file=sys.stderr)
        raise SystemExit(1)

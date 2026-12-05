"""Publisher-only helpers for cutting BrOS releases."""
import argparse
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


def test_release():
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    if not cache.is_absolute() or cache.resolve().is_relative_to("/tmp"):
        cache = Path.home() / ".cache"
    directory = (cache / "hyprbro/ship").resolve()
    if directory.is_relative_to("/tmp"):
        raise UpdateError("BrOS release checks need a cache directory outside /tmp. Set XDG_CACHE_HOME.")
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    if shutil.disk_usage(directory).free < 3 * 1024**3:
        raise UpdateError(f"BrOS release checks need at least 3 GiB free on the filesystem for {directory}.")

    with tempfile.TemporaryDirectory(prefix="bros-ship-", dir=directory) as home:
        env = {key: str(Path(home) / name) for key, name in
               (("XDG_CONFIG_HOME", "config"), ("XDG_STATE_HOME", "state"),
                ("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data"), ("XDG_RUNTIME_DIR", "run"))}
        env |= {"HOME": home, "PATH": "/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1", "LC_ALL": "C.UTF-8"}
        Path(env["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
        failures = []
        with tempfile.NamedTemporaryFile(prefix="release-", suffix=".log", dir=directory, delete=False) as log:
            core = subprocess.run(["nice", "-n", "10", "bash", REPO / "core/test/run.sh"],
                                  env=env, stdout=log, stderr=subprocess.STDOUT)
            if core.returncode:
                prefix = "core tests: failed suites: "
                with open(log.name, encoding="utf-8", errors="replace") as output:
                    suites = next((line.removeprefix(prefix).strip() for line in output
                                   if line.startswith(prefix)), "")
                failures.append(f"core ({suites})" if suites else "core")
            if (REPO / "lingo/bin/bro-lingo").is_file():
                lingo = subprocess.run([REPO / "bin/bro", "lingo", "check"],
                                       env=env, stdout=log, stderr=subprocess.STDOUT)
                if lingo.returncode:
                    failures.append("lingo")
        if failures:
            raise UpdateError(f"Release checks failed in {', '.join(failures)}. See {log.name}")
        Path(log.name).unlink()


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
        raise UpdateError("Set the remote's fetch URL to the same URL as bro update set-source.")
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
    parser.add_argument("destination", nargs="?", help="keygen, or the publishing remote name")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--local", action="store_true", help="run checks and sign without pushing")
    group.add_argument("--push", action="store_true", help="publish the existing signed tag at HEAD")
    parser.add_argument("--notes", metavar="FILE", help="plain-language release notes")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.destination == "keygen" and not (args.local or args.push or args.notes):
        keygen()
        return
    if args.local == bool(args.destination) or args.push and args.notes:
        parser.error("use bro ship --local [--notes FILE], bro ship REMOTE, or bro ship --push REMOTE")
    head = clean_head()
    if not SIGNERS.is_file() or not PUB.is_file() or SIGNERS.read_text() != TRUST.read_text():
        raise UpdateError("Run bro ship keygen and commit the public signers file first.")
    tag = "v" + (REPO / "VERSION").read_text().split()[0]
    if not release_version(tag):
        raise UpdateError("VERSION must start with a version such as 2026.11.1.")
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

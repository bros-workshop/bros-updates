"""Exercise published clients against an assembled, unsigned publisher HEAD.

tools/testguard run python3 -IB core/test/test_frozen_delivery.py PUBLISHER
All refs, keys and clients are disposable. Stop before any system operation.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, "-c", "core.hooksPath=/dev/null", *args])


def libraries(repo, revision, folder):
    with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", revision, "core/lib"))) as archive:
        archive.extractall(folder, filter="data")
    sys.path.insert(0, str(folder / "core/lib"))


def client(source, tag, start):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = root / "client"
        git(root, "init", "--bare", "--template=", "-q", repo)
        ref = "refs/tags/" + start
        git(repo, "fetch", "-q", "--no-tags", "--depth=1", source, f"{ref}:{ref}")
        anchor = Path(__file__).resolve().parents[1] / "update/allowed_signers"
        git(repo, "-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={anchor}", "verify-tag", ref)
        libraries(repo, ref, root)
        import update
        import fixed_release_trust as trust

        os.environ["HYPRBRO_NO_LIVE"] = "1"
        update.REPO, update.RELEASE, update.STATE = repo, root / "release", root / "state"
        update.TRUST = root / "allowed_signers"
        update.TRUST.write_text(anchor.read_text() + (source.parent / "test-anchor").read_text())
        old = git(repo, "rev-parse", f"{ref}^{{commit}}").decode().strip()
        (update.RELEASE / old).mkdir(parents=True)
        (update.RELEASE / old / "VERSION").write_bytes(git(repo, "show", f"{old}:VERSION"))
        (update.RELEASE / "current").symlink_to(old)
        transfer = update.transfer
        wire = root / "wire.pack"

        def trace(*args, **kwargs):
            if kwargs.get("downloading"):
                with patch.dict(os.environ, {"GIT_TRACE_PACKFILE": str(wire)}):
                    return transfer(*args, **kwargs)
            return transfer(*args, **kwargs)

        with patch.object(update, "transfer", trace):
            candidate = update.available({"source": str(source)}, tag, import_commit=True)
        assert update.active_commit() == old
        stage, private = root / "stage", root / "private"
        stage.mkdir()
        private.mkdir()
        bundle = stage / "release.bundle"
        update.pack_desktop_tag(candidate, bundle)
        with trust.directory(stage) as inputs:
            trust.authenticate_tag(private, inputs, candidate, update.TRUST.read_text())
        # The installed controller hands off to the signed runtime. Intercept
        # only the entry into system operations, after the real extraction.
        launch = subprocess.Popen

        def inspect(command, **kwargs):
            if command[:2] == ["/usr/bin/python3", "-IB"]:
                assert command[2:] == [private / "runtime/apply.py", "--apply-generation",
                                      private, tag, candidate["commit"], old]
                return launch([sys.executable, "-IB", __file__, "payload", private, repo,
                               start, old, tag, candidate["commit"]])
            return launch(command, **kwargs)

        with patch.object(subprocess, "Popen", inspect):
            result = trust.run_signed_apply(private, candidate, "--apply-generation", [old], os.getuid())
        assert result == 0
        print(f"{start} -> {tag}: {wire.stat().st_size:,} downloaded, {bundle.stat().st_size:,} staged", flush=True)


def payload(repo, client_repo, start, old, tag, commit):
    """Run the incoming release's package checks from the authenticated objects."""
    sys.path.insert(0, str(repo / "runtime/core/lib"))
    import fixed_release as fixed
    from fixed_release_apply import package_archives

    prior = json.loads(git(client_repo, "show", f"{old}:core/update/fixed-release.json"))
    manifest = json.loads(git(repo, "show", f"{commit}:core/update/fixed-release.json"))
    policy = {"channel": "stable", "selected": ["welcome"]}
    previous = policy | {"tag": start, "commit": old, "sequence": prior["sequence"]}
    pending = policy | {"tag": tag, "commit": commit, "sequence": manifest["sequence"]}
    fixed.validate_successor({"phase": "active", "authorization": previous,
                              "retirements": prior.get("retirements", [])}, pending, manifest)
    profile = fixed.select_manifest(manifest, ["welcome"])
    data = fixed.HOUSE_DIRECTORY
    work = repo / "checked"
    work.mkdir()
    for name, limit in (("lock.json", 8 * 1024**2), ("bros-qoopa.pkg.tar.zst", fixed.QOOPA_LIMIT)):
        fixed.write_blob(repo, commit, f"{data}/{name}", repo / name, limit)
    with fixed.directory(repo) as inputs:
        lock, shell = fixed.read_manifest(profile, profile, inputs, work)
    rows = fixed.closure(lock, profile)
    for origin in profile["databases"]:
        path = fixed.profile_db_path(profile, origin)
        db = fixed.write_blob(repo, commit, f"{data}/{path}", work / (origin + ".db"), 16 * 1024**2)
        assert fixed.digest(db) == profile["databases"][origin]["sha256"]
        fixed.verify_database(db, origin, rows)
    database = work / "bros.db"
    fixed.inspect_payload(shell, profile["qoopa"], database)
    houses = {item["package"]["name"]: stock for stock, item in fixed.house_rows(profile).items()}
    archives = package_archives(work, repo, {"commit": commit}, rows, list(houses), shell,
                                house_packages=houses, bros_database=database)
    assert len(archives) == len(houses)
    print(f"Verified Qoopa and {len(archives)} house archives offline.")


def exercise(publisher):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, key = root / "publisher", root / "fixture"
        git(root, "clone", "--shared", "--no-checkout", "-q", publisher, source)
        tag = "v" + git(source, "show", "HEAD:VERSION").decode().split()[0]
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
        (root / "test-anchor").write_text('bros namespaces="git" ' + key.with_suffix(".pub").read_text())
        git(source, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
            "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", "-m", "Fixture", tag)
        before = "v" + git(source, "show", "HEAD^:VERSION").decode().split()[0]
        oldest = json.loads(git(source, "show", "HEAD:core/update/route.json"))["minimum"]
        for start in dict.fromkeys((oldest, before)):
            subprocess.run([sys.executable, "-IB", __file__, "client", source, tag, start], check=True)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        exercise(Path(sys.argv[1]).resolve())
    elif sys.argv[1:2] == ["client"]:
        client(Path(sys.argv[2]), *sys.argv[3:])
    elif sys.argv[1:2] == ["payload"]:
        payload(Path(sys.argv[2]), *sys.argv[3:])
    else:
        print("Pass the assembled publisher path to exercise the frozen clients.")

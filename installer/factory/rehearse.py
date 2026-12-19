#!/usr/bin/env python3
"""Make an isolated TEST ONLY factory and signed desktop from a reviewed package overlay."""
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def run(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def shell(desktop, package):
    stage = runpy.run_path(str(ROOT / "core/tools/fixed-release-stage.py"))
    update = desktop / "core/update"
    policy = update / "fixed-release.json"
    manifest = json.loads(policy.read_bytes())
    data = update / "fixed-release-data"
    lock = json.loads((data / "lock.json").read_bytes())
    metadata = stage["payload_metadata"](package)
    pin = manifest["qoopa"] = stage["pin"](package) | {
        k: metadata[v][0] for k, v in (("name", "pkgname"), ("version", "pkgver"), ("arch", "arch"))}
    shutil.copyfile(package, data / "bros-qoopa.pkg.tar.zst")
    for groups in stage["profiles"]():
        name = stage["profile_name"](groups)
        rows = stage["closure"](lock, stage["select_manifest"](manifest, list(groups)))
        db = data / name / "bros.db"
        db.unlink()
        stage["write_db"](db, {"bros-qoopa-" + pin["version"]: stage["package_desc"](rows["bros-qoopa"], metadata)})
        stage["verify_database"](db, "bros", rows)
        manifest["profiles"][name]["bros"] = stage["pin"](db) | {"cache": []}
    stage["inspect_payload"](package, rows["bros-qoopa"], db)
    policy.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")


def prepare(out, revision, overlay, package, tag):
    desktop, factory = out / "desktop", out / "factory"
    run("python3", "-IB", "tools/export-public.py", revision, desktop)
    factory.mkdir()
    with subprocess.Popen(["git", "archive", revision, "installer", "core/lib", "core/update/allowed_signers",
                           "core/libexec/bro-fixed-release-bootstrap.py", "dropin/lib", "bouncer/fonts/chakra-petch",
                           "welcome/data", "hypr/config"], stdout=subprocess.PIPE) as archive:
        subprocess.run(["tar", "-x", "-C", factory], stdin=archive.stdout, check=True)
        if archive.wait():
            raise SystemExit("Factory export failed")
    for name in ("fixed-release.json", "fixed-release-predecessors.json", "route.json", "fixed-release-data"):
        source = overlay / "core/update" / name
        (shutil.copytree if source.is_dir() else shutil.copyfile)(source, desktop / "core/update" / name)
    shell(desktop, package)
    (desktop / "VERSION").write_text(tag[1:] + " TEST ONLY\n")
    run(desktop / "showoff/bin/showoff-assets", "release", tag, out, cwd=desktop)
    key = out / "test-release"
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key)
    old = (ROOT / "core/update/allowed_signers").read_text().split()[-1]
    new = key.with_suffix(".pub").read_text().split()[1]
    fingerprint = run("ssh-keygen", "-lf", key.with_suffix(".pub")).split()[1]
    for tree in (desktop, factory):
        for name in ("core/update/allowed_signers", "core/lib/fixed_release_trust.py",
                     "core/libexec/bro-fixed-release-bootstrap.py", *(
                         ("installer/factory/stage-erase.sh", "installer/secureboot/start.html") if tree == factory else ())):
            path = tree / name
            text = path.read_text()
            changed = text.replace(old, new).replace("SHA256:p+Oq1wmk2O2q7QEQlfxt47inRU8NRDkmRlkiPbUaVnA", fingerprint)
            if changed == text:
                raise SystemExit(f"Missing expected signer in {name}")
            path.write_text(changed)


def main():
    if len(sys.argv) != 5 or not re.fullmatch(r"v20\d\d\.\d{1,2}\.\d{1,6}", sys.argv[1]):
        sys.exit("Usage: rehearse.py TAG REVIEWED_OVERLAY QOOPA_PACKAGE NEW_SCRATCH_DIRECTORY")
    tag = sys.argv[1]
    overlay, package, out = map(lambda p: Path(p).resolve(), sys.argv[2:])
    if os.getenv("HYPRBRO_TEST_SANDBOX") or out.is_relative_to(ROOT):
        sys.exit("Launch outside testguard in a separate scratch directory")
    os.umask(0o077)
    out.mkdir()
    revision = run("git", "rev-parse", "HEAD")
    key = out / "test-release"
    try:
        subprocess.run(["tools/testguard", "run", "--write-dir", out, "python3", "-IB", __file__,
                        "--prepare", out, revision, overlay, package, tag], cwd=ROOT, check=True)
        os.environ.clear()
        os.environ.update(PATH="/usr/bin", HOME=str(out), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
        for tree in (out / "factory", out / "desktop"):
            run("git", "init", "-q", "-b", "main", "--template=", cwd=tree)
            run("git", "config", "user.name", "BrOS rehearsal", cwd=tree)
            run("git", "config", "user.email", "test@example.invalid", cwd=tree)
            run("git", "add", "-f", "--", ".", cwd=tree)
            run("git", "commit", "-qm", f"TEST ONLY from {revision}", cwd=tree)
            print(tree.name, run("git", "rev-parse", "HEAD", cwd=tree))
        run("git", "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", "-m", "TEST ONLY", tag, cwd=tree)
        run("git", "-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={tree}/core/update/allowed_signers",
            "verify-tag", tag, cwd=tree)
    finally:
        key.unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--prepare"] and os.getenv("HYPRBRO_TEST_SANDBOX"):
        prepare(Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]), Path(sys.argv[5]), sys.argv[6])
    else:
        main()

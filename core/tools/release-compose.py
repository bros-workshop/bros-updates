#!/usr/bin/env python3
"""Make a release's unsigned publisher: release-compose.py RECIPE.toml NEW-DIRECTORY

The recipe is the one place that names a release's inputs (docs/FIXED-RELEASE.md, "Compose a release").
The new directory gets publisher/ (the public export of the commit with its system release, as one
unsigned commit on the previous release), assets/ (what the release attaches) and pins.json.
Nothing here signs, tags, pushes or downloads.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tomllib

ROOT = Path(__file__).resolve().parents[2]
HOUSE = "installer/factory/fixed-release/house"
SHELL_FILES = ("qoopa/PKGBUILD", "qoopa/packaging/PKGBUILD", "qoopa/SHA256SUMS", "qoopa/SOURCE-PROVENANCE.txt")
PROVENANCE = """BrOS Qoopa {version} source

The BrOS v{release} release attachment {source} contains the
source for this build. The package records the recipe hash in .BUILDINFO.
Both copies of PKGBUILD pin that archive. SHA256SUMS lists the source
and its corresponding recipe.

Package SHA-256              {package}
Source archive SHA-256       {archive}
PKGBUILD SHA-256             {recipe}

The source omits packaging files, internal review screenshots and design
notes. It includes LICENSE, LICENSES.md, CREDITS.md and third-party
notices. The package installs notices under /usr/share/licenses/bros-qoopa.
"""


def need(condition, message):
    if not condition:
        sys.exit(f"release-compose: {message}")


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.read_bytes()).hexdigest()


def run(*command, **kwargs):
    return subprocess.run([str(part) for part in command], check=True, **kwargs)


def shell_files(folder, release, target):
    """Check one shell build folder, write the files that describe it, and return its package and source."""
    packages, sources = sorted(folder.glob("bros-qoopa-*.pkg.tar.zst")), sorted(folder.glob("bros-qoopa-*.tar.gz"))
    need(len(packages) == len(sources) == 1, f"{folder} needs one shell package and one source archive")
    recipe = (folder / "PKGBUILD").read_bytes()
    archive = sha(sources[0])
    with tarfile.open(packages[0]) as package:
        info = package.extractfile(".BUILDINFO").read().decode().splitlines()
    need(archive in recipe.decode() and f"pkgbuild_sha256sum = {sha(recipe)}" in info,
         "the shell package, its recipe and its source are not from one build")
    version = next(line.partition(" = ")[2] for line in info if line.startswith("pkgver = "))
    for name in SHELL_FILES[:2]:
        (target / name).write_bytes(recipe)
    (target / SHELL_FILES[2]).write_text(f"{archive}  {sources[0].name}\n{sha(recipe)}  PKGBUILD\n")
    (target / SHELL_FILES[3]).write_text(PROVENANCE.format(
        version=version, release=release, source=sources[0].name,
        package=sha(packages[0]), archive=archive, recipe=sha(recipe)))
    return packages[0], sources[0]


def hold(source, names, patch):
    """Leave parts out: their folders go, and patch(name) takes the few words about each out of the rest of the tree."""
    for name in names:
        need((source / name / "component.json").is_file(), f"tools/held.txt names {name}, which is not a part of BrOS")
        done = subprocess.run(["git", "apply", "-"], input=patch(name), cwd=source, stderr=subprocess.PIPE,
                              env={"PATH": "/usr/bin", "GIT_CEILING_DIRECTORIES": str(source.parent)})
        need(done.returncode == 0, f"{name}/held.patch no longer fits:\n{done.stderr.decode()}")
        shutil.rmtree(source / name)
        print(f"{name} is left out of this release")


def lingo_catalog(source, scratch):
    """Bro's answers name files, and a public tree has fewer of them than the private one."""
    run("tools/testguard", "run", "--write-dir", scratch, "bash", "-euc",
        'bin/bro lingo gen routes >"$1/routes"; test -s "$1/routes"; cp "$1/routes" lingo/catalog/routes\n'
        'python3 -B lingo/tools/compile-settings.py; python3 -B lingo/tools/compile-rescue.py\n'
        'cp -a lingo/catalog "$1/"', "catalog", scratch, cwd=source, stdout=subprocess.DEVNULL)
    for made in sorted((scratch / "catalog").rglob("*")):
        name = made.relative_to(scratch / "catalog")
        kept = source / "lingo/catalog" / name
        if made.is_file() and (not kept.is_file() or kept.read_bytes() != made.read_bytes()):
            shutil.copyfile(made, kept)
            print(f"Lingo catalog: {name} made again")
    for kept in (source / "lingo/catalog/rescue").iterdir():
        if not (scratch / "catalog/rescue" / kept.name).exists():
            kept.unlink()


def main():
    need(len(sys.argv) == 3, "use release-compose.py RECIPE.toml NEW-DIRECTORY")
    recipe_file, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    recipe = tomllib.loads(recipe_file.read_text())
    base, notes = Path(recipe["base"]), Path(recipe["notes"]).read_bytes()
    release = recipe["version"].split()[0]
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "file"}

    def git(folder, *args, data=None):
        return run("git", "-C", folder, *args, input=data, stdout=subprocess.PIPE, env=env).stdout

    parent = git(base, "rev-parse", "HEAD").decode().strip()
    previous = git(base, "describe", "--exact-match", "--match", "v*", "HEAD").decode().strip()
    git(base, "-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={ROOT / 'core/update/allowed_signers'}",
        "verify-tag", previous)
    need(not git(base, "status", "--porcelain"), f"{base} has changes")
    need(notes.endswith(b"\n") and not any(line.startswith(b"#") for line in notes.splitlines()),
         "the notes need a final newline and no line that starts with #")
    commit = git(ROOT, "rev-parse", "--verify", recipe["commit"] + "^{commit}").decode().strip()

    work.mkdir(mode=0o700)
    source, inputs, assets, publisher = (work / name for name in ("source", "inputs", "assets", "publisher"))
    run("python3", "-IB", ROOT / "tools/export-public.py", commit, source, cwd=ROOT, stdout=subprocess.DEVNULL)
    hold(source, git(ROOT, "show", f"{commit}:tools/held.txt").decode().split(),
         lambda name: git(ROOT, "show", f"{commit}:{name}/held.patch"))
    inputs.mkdir()
    with subprocess.Popen(["git", "-C", ROOT, "archive", commit, "--", HOUSE], stdout=subprocess.PIPE) as archive:
        run("tar", "-x", "-C", inputs, stdin=archive.stdout)

    # The system release, made by the commit's own assembler from the previous release's.
    before = json.loads((base / "core/update/fixed-release.json").read_bytes())
    oldest = json.loads((source / "core/update/route.json").read_bytes())["minimum"]
    minimum = json.loads(git(base, "show", f"{oldest}:core/update/fixed-release.json"))["sequence"]
    stage = ["python3", "-IB", source / "core/tools/fixed-release-stage.py", "house", "--base", base,
             "--sequence", before["sequence"] + 1, "--minimum-base", minimum]
    shell_source = None
    if "shell" in recipe:
        package, shell_source = shell_files(Path(recipe["shell"]), release, source)
        stage += ["--shell", package]
    else:
        for name in SHELL_FILES:
            (source / name).write_bytes((base / name).read_bytes())
    for selection, receipt in recipe.get("house", {}).items():
        # A relative receipt is a file of the commit, under the house packages' folder.
        stage += ["--house-package", selection, inputs / HOUSE / receipt]
    if "libraries" in recipe:
        stage += ["--halfpipe-libraries", recipe["libraries"]]
    for repository, packages in recipe.get("additions", {}).items():
        for package in packages:
            stage += ["--addition", repository, package]
    for group, archives in recipe.get("include", {}).items():
        stage += ["--include-group", group, archives]
    run(*stage, work / "system")
    shutil.copytree(work / "system", source, dirs_exist_ok=True)

    # What only a release has: its version and notes. The notes replace the pending entries.
    (source / "VERSION").write_text(recipe["version"] + "\n")
    (source / f"core/whats-new/releases/{release}.txt").write_bytes(notes)
    for entry in (source / "core/whats-new/pending").glob("*.toml"):
        entry.unlink()
    (inputs / "lingo").mkdir()
    lingo_catalog(source, inputs / "lingo")

    assets.mkdir()
    rows = json.loads((source / "core/update/publish-assets.json").read_bytes())
    for row in rows:
        found = [folder / row["name"] for folder in (work / "system-sources", Path(recipe["attachments"]))
                 if (folder / row["name"]).is_file() and sha(folder / row["name"]) == row["sha256"]]
        need(found, f"the attachment {row['name']} is missing")
        shutil.copyfile(found[0], assets / row["name"])
    if shell_source is None:
        shell_source = Path(recipe["attachments"]) / (source / SHELL_FILES[2]).read_text().split()[1]
    shutil.copyfile(shell_source, assets / shell_source.name)

    # One unsigned commit on the previous release.
    publisher.mkdir(mode=0o700)
    git(publisher, "init", "-q", "--initial-branch=main", "--template=")
    for key, value in (("user.name", "BrOS Workshop"), ("user.email", "bros-workshop@users.noreply.github.com"),
                       ("gc.auto", "0")):
        git(publisher, "config", key, value)
    git(publisher, "remote", "add", "origin", git(base, "remote", "get-url", "origin").decode().strip())
    git(publisher, "fetch", "-q", "--no-write-fetch-head", base, "refs/tags/*:refs/tags/*")
    git(publisher, "update-ref", "refs/heads/main", parent)
    shutil.copytree(source, publisher, symlinks=True, dirs_exist_ok=True)
    git(publisher, "add", "--force", "--all")
    git(publisher, "commit", "--no-gpg-sign", "-q", "-m", recipe["subject"])
    need(not git(publisher, "status", "--porcelain", "-uall", "--ignored"), "the publisher has files outside its commit")
    pins = {"commit": git(publisher, "rev-parse", "HEAD").decode().strip(),
            "tree": git(publisher, "rev-parse", "HEAD^{tree}").decode().strip(),
            "parent": parent, "notes_sha256": sha(notes)}
    (work / "pins.json").write_text(json.dumps(pins, indent=2) + "\n")
    for folder in (source, inputs, work / "system", work / "system-sources"):
        shutil.rmtree(folder)
    print(json.dumps(pins | {"private": commit, "previous": previous, "attachments": len(list(assets.iterdir()))}, indent=2))


if __name__ == "__main__":
    main()
